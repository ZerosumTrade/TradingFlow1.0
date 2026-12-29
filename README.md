# TradingFlow · 交易终端

> **当前源码迭代（2026-12-29）**：产品版本仍为 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录因当前工作区路径仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 章节见 §18（含第二轮源码解耦 §18.1）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本仍为 **1.0.0**，发行基线为 **v5.2.1**；当前为 **“策略工坊 v5.3（代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png））”**。不打包、不运行程序，最终打包等待指令；`release/` 旧签名产物与旧发布说明未改。v5.3 章节见 §17。

> **因子驱动的本地量化研究与受控交易终端** — Windows 10/11 x64 · 版本 1.0.0  
> **原生改版重建（v1.0.0）**：PySide6（Qt Widgets）+ QPainter 原生桌面窗口、MT5 Light 白色终端；独立 `TradingFlow.exe`，**不依赖 Chrome/Edge/浏览器**，不加载网络字体/CDN/网页。  
> 默认 **Paper 模拟交易所 + Synthetic 合成行情**，首次启动自动运行当前方案的 seed 回测；OKX 为 2,135 个产品的全量目录（SPOT 1,260 / SWAP 573 / FUTURES 302），其中 **558 个 USDT 线性永续可交易**。**OKX 公共只读行情已通过真实公共接口实测；v3.2 真实 live 只读认证已实测（自动代理、真实 long_short 账户自动识别、只读余额/持仓成功，未下单）；真实下单/资金流、私有交易未验收**。
>
> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本仍为 **1.0.0**，发行迭代为 **v5.2.1**。本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**；按用户指令**不打包、不运行程序，最终打包等待指令**。`release/` 现有签名产物与旧 `RELEASE_NOTES` 保持不动，本文不声明新哈希或新大小。下文旧“最终重建/已发布”内容均为历史基线，不代表本轮优化已打包；本轮变更见 §16。
>
> **v2 增强**：`全部标的 2,135` 浏览器（搜索/类型筛选/动态激活，非交易品种仅行情）；设置→**交易所 API**（Paper/OKX、demo/live、掩码凭证、测试连接、保存并应用）；设置→**智能体 API** + 回测报告 **AI 分析**（OpenAI 兼容，需自备 key）；卡片可调大小 + **独立窗口**（Dock 默认 330、回测 380）；右下角 **API 延迟角标**；`TradingFlow-1.0.0-source.zip` 源码包。详见 §3.4、§9、§14。
>
> **v3 图表增强**：默认 **锁定初始区间**（`ui.chart.price_range_mode="locked"`：平移/时间缩放不再重算 Y 比例，K 线高度不变；另有 `all` 全部数据固定、`visible` 可见范围旧行为，可在指标设置切换）；左上角**悬停 OHLC 图例**（时间/开高低收/涨跌/振幅/量/指标值；**未完成 K 线不显示收盘价**，标注 `未完成 · 形成中`）；**本地计算** MA/EMA/BOLL 主图叠加 + 副图 **MACD（默认）/ RSI / KDJ / ATR / 无**；K 线右上角 **`⚙ 指标`** → `指标设置`（约 620×640，参数校验/即时重绘/保存 `ui.chart`）。详见 §3.5、§6、§9。
>
> **v3.1 OKX 持仓模式**：自动识别 **`net_mode`（单向/买卖模式）** 与 **`long_short_mode`（双向持仓）**——`exchanges.json.okx.pos_mode` 默认 **`"auto"`**，以账户 `posMode` 为准，**无需去 OKX 改设置**（未知模式才 `ExchangeNotSupportedError`）；long_short 每单必传 `posSide`、**不送 `reduceOnly`**；同标的可同时持多/空两腿，`平多`/`平空` 按腿精确平、**不自动平另一腿**；开仓风控 `position_qty` 按两腿 **gross** 合计；策略/止损止盈按 `(symbol, side)` 独立。详见 §11.1 与 [05 §3.8](docs/05-add-exchange.md#38-okx-双向持仓long_short_mode与对冲两腿v31)。
>
> **v3.2 / v3.2b 网络代理与低延迟**：`exchanges.json.okx.proxy` 默认 **`"auto"`**（显式配置 → 环境变量含 `NO_PROXY` → Windows 系统代理 → 本机常见 HTTP 代理端口 CONNECT 探测 → 直连；**无代理自动直连**；`direct`/`off` 强制直连；**不支持 SOCKS5**）；**v3.2b 并发热修**：线程安全**共享连接池**（借出/归还；同一连接同时只服务一个请求；**最多 8 条/目标**）+ `connect()` 成功后 **`warmup(count=5)` 并行预热 5 条连接**（修引擎/UI 多线程共用同一 `http.client` 连接导致的超时）；真实并发只读 **12/12 成功**（6 线程/12 请求），单请求 189.6–238.3ms、批量 `get_tickers` 6 标的 448.1ms、**首轮并发最大 448.1ms 全部 <500ms**；connect 2.04s（含 5 条预热）；默认 `UrllibTransport` 改为 `http.client` **HTTP/1.1 长连接复用**（空闲 40s 重建；GET/HEAD 断连安全重试 1 次，**POST 永不自动重试**）；本机真实 live 只读实测：连接后 `last_latency_ms=252.5ms`、`get_balance` 211.7–367.4ms（均值 244.6ms）、`get_ticker` 199.2–228.1ms（均值 212.9ms），稳态 **<500ms**（首次建连约 0.6–0.7s 正常）。详见 §11.2、[05 §3.9](docs/05-add-exchange.md)。

> **v4 AI 工作室 / 杠杆同步**：**AI 因子优化**（`AI 优化` → 提案/diff/`应用到草稿`，不自动保存/回测）；**图形化关联**（第 4 个 Tab：因子/条件节点拖拽、ALL/ANY/NOT、Inspector，实时写 `draft.signals`）；**AI 自定义指标**（`⚙ 指标`→`指标设置`→`✨ AI 自定义指标…`：自然语言 4–500 字 → 安全公式 DSL 本地计算 → 预览 → 添加到图表，`ui.chart.custom_indicators`）；**OKX 账户实际杠杆同步**（`max_leverage` 目录列 + `get_leverages`→`snapshot.live.leverage_map`，按标的/方向实际杠杆做保证金预估/风控/策略手数；真实账户只读实测 3×；Paper 仍 5×）。未配置 AI Key 时用显著标注的**本地演示/本地示例（非 AI）**。详见 §3.6、§3.7、§9、§12。
>
> **v4.1 增量**：**AI 生成自定义因子**（因子工坊 `因子定义` → `✨ AI 生成因子`；`＋ 添加因子`/编辑因子对话框也含 AI 区；新因子 `kind:"formula"` 使用**同一安全 DSL 本地计算**，参与信号/回测/图形关联；AI 只生成公式，不执行代码、不自动保存；`AI 生成`/`本地演示` 徽标）；**杠杆悬浮选择**（点击下单票 `杠杆 3× · 最大 100×` 徽标 → `选择杠杆 · BTC/USDT`：快捷倍数按最大杠杆过滤 + 自定义整数 → `POST /api/v5/account/set-leverage`（**cross 多空同时生效**）；成功即时更新 `leverage_map`/保证金；只读 Key 内联报错、不假装成功；Paper 固定 5×；**真实 set-leverage 未执行**）。**真实 AI 模型已验证**（用户自配模型成功生成 AI 自定义指标 SMC 结构区块与回测 AI 分析；lead 自配 AI 服务生成 formula 因子 `量价动量比` 并通过引擎校验/计算）；真实下单未验收。详见 §3.8、§3.9、§9、§12。
>
> **v4.2 增量**：**本地因子库**（因子工坊第 5 Tab `因子库`；`<data>/factor_library/factors.json`；AI 生成因子成功自动入库；搜索/刷新/`保存当前方案全部因子到库`/`添加到当前方案`/编辑/删除；500 条、单条≤4096B、原子写、损坏备份；库与方案互相独立）；**图形化关联多选右键**（点击因子卡片多选 → 右键 `设置因子关联`：恰好 2 个可 `上穿/下穿/>/>=/</<=` 比较，≥2 可 `同时满足 (AND)`/`任一满足 (OR)`，追加到当前信号根，可逐项改阈值）；**回测范围**（回测报告头 `回测范围` 预设 `最近 1/3/7/14/30/90/180/365 天` + `K线数量` 50–16000 + `默认` + 预计区间；结果头 `区间` 显示实际起止与根数）；**K 线倒放**（toolbar `倒放`：600ms/根·1×，0.5/1/2/4×，最少 12 根；暂停/继续/单步/退出；只读显示不改数据/回测/下单；指标按回放进度即时重算（v5.2 +300 根预热）、价格轴临时 visible、回测 B/S 标记按 cutoff 隐藏、退出恢复；回放控制条（v5.2 已移头部，不再贴底））。真实 AI 优化已实测通过（mean_reversion，3.7s，2 changes）；真实 live **武装/解除武装**已实测（`TRADINGFLOW_LIVE_CONFIRM=YES`；只读 Key；**未下任何真实订单**）；真实 set-leverage/真实下单仍未验收。详见 §3.10–§3.13、§9、§12。

> **v4.3 增量**：**回测默认同步实盘 OKX 行情**（新增内置数据源 `okx`「OKX 实盘行情（同步实盘）」；`live.adapter=okx` 且存在 okx 数据源时回测/回测图默认自动用 OKX 公共行情；`backtest.json.source` 可显式 `synthetic`/`okx`/`auto`；回测引擎用已收盘 K 线、图表含未收盘；`get_backtest_source/set_backtest_source`、`source_display_name`、`btDataSourceLabel`/`btLiveSyncBadge`「● 同步实盘」；旧 synthetic 历史仍标合成）；**K 线全部历史**（toolbar `全部历史` → `bridge.klines(sym,tf,"all")`；OKX 分页 `get_history_klines` 上限 **300,000 根**，15m 全量实测 **246,456 根**（2019-12-16T06:00Z→2026-12-26 11:45Z，最新未收盘）、1d 全量 2552 根；普通历史上限 2000→300000；badge 加载中/`全部历史 · N 根 · 起点`；加载中保留旧图、暂停 live 轮询；900s 超时/失败/空自动退出；`reset_view` 不退出；与倒放/AI 指标/回测标记同用；**首次加载可能数分钟**）。真实 OKX 公共行情已实测（回测/1d 全量/15m 分页）；未下真实订单。详见 §3.14、§3.15、§9、§12。

> **v4.4 增量**：**回测范围上限 1,000 → 16,000 根**（`K线数量` 50–16000 根、步进 100；`回测范围` 新增 `最近 90 天`/`最近 180 天`/`最近 365 天`/`16000 根（最大）`；`默认` 仍 600；`预计区间` 如 `15m × 16000 根 ≈ 近 166天16小时`；`16000` 匹配最大预设、`16001` UI clamp 16000；controller 50–16000、engine 10–16000、`16001` → `INVALID_ARGUMENT`；结果/报告 `bars=16000`、`区间 … · 16000 根`）；**16k 拉取加速**（OKX 全量分页并行阈值 20,000→**8,000**：8000 根以上且周期≤1h 时间窗并行；16000 根 15m → 8 窗×约 2000 根/约 161 次 history 请求；4h/1d 仍串行）；**真实 16k 4 标的回测实测**（`mean_reversion`、15m 16000 根、BTC/ETH/SOL/ADA、真实 OKX、**184.5s**、330 trades、ret -5.2851%、bars=16000、source=okx、warnings 13）；大范围回测首次可能约 3 分钟；1m/5m 较慢；1d 实际约 2552 根按可用；非 OKX 合成也支持 16000；**回测 16000 根与图表全部历史 300k/`backtest_chart_bars` 1500 独立**；避免并发多个大回测/全部历史（共享限速，实测并发可触发 50011，单任务正常）。详见 §3.16、§9、§12。


> **v4.5 增量（性能优化，无新截图；41 图不变）**：profile 发现旧回测 **84% 耗时为逐条同步日志 I/O**（4,000×4 根 39.7s 中约 33.5s logger；40,000+ 次调用），本轮做 CPU 侧消除瓶颈：**StructuredLogger 缓冲写盘**（按类别复用句柄、64KB 缓冲、≥64 条或 0.5s 或 ERROR 立即 flush；query/close/回测结束强制 flush；轮转/格式不变；新增 flush()/close() 幂等）→ **16k×4 引擎纯计算 124.5s→14.9s（8.3×；duration_ms 123022→13537）**；**回测行情缓存**（按 source/symbol/timeframe/bars 缓存已清洗 K 线，TTL 默认 **300s**（`backtest.history_cache_ttl_sec` 可调，0 关闭；最多 32 条）；同范围再次回测跳过网络）→ 真实 16k×4（mean_reversion 布林回归（波动收敛过滤版）6 因子、15m、BTC/ETH/SOL/ADA、真实 OKX）**首跑 88.5s、再次 20.7s（约 8×；缓存命中）**，174 笔、-3.0553%、无错误（旧 166.7/184.5s 为改动前旧方案/数据，保留对照）。**GPU 未启用**：本机 RTX 2060 6GB/驱动 591.86/CUDA 13.1，但无 CUDA/nvcc/CuPy/PyTorch，PyOpenCL 安装/驱动初始化未成功；数学/条件仅占小头，GPU/多核收益远小于日志优化，事件循环/风控/撮合须顺序；未引入 GPU 运行时。详见 §3.17、§9、§12。


> **v4.6 增量（回测输出增强；新增 `42-annualized-return.png`，41→42 图）**：**年化收益**（新 metrics `annualized_return_pct`、`period_days`；几何年化 **365 天/年**：`((final/initial)^(365/span_days)-1)×100`，`span_days=(equity_curve 首尾时间差 ms)/86400000`；**区间<1 天→null/—不年化**；final≤0→-100%；initial≤0/无效→null；NaN/溢出→null；旧结果用 `result_annualized_return_pct(result)` 从 initial/final+curve 回退）；**多仓/空仓分别盈利**（`long_profit`/`short_profit` 为该方向所有 trade `pnl` 之和，pnl 已扣手续费，两方向之和=net_profit；`long_winning_trades`/`short_winning_trades`、`long_win_rate_pct`/`short_win_rate_pct`；旧结果 `result_long_short_stats(result)` 回退；**空仓=空头持仓（short）已实现净盈亏，不是“无持仓”**，UI/tooltip 明确）；**报告指标卡 8→12 张**（累计收益/年化收益/多仓盈利/空仓盈利/最大回撤/夏普比率/胜率/利润因子/交易次数/净利润/最终权益/手续费；年化 sub 如 `按 365 天/年 · 近 1500 天`；多仓 sub `多单 28 笔 · 胜率 53.57%`、空仓 sub `空头持仓 30 笔 · 胜率 53.33%`）；年化同步进报告/AI prompt/AI 报告元信息/导出/Toast/侧栏摘要。**真实示例（`scheme_1196c9` EMA60/200 交叉离场、9000×4h、BTC+XAU、OKX）**：58 笔、总收益 **+8.7969%**（净 +8,796.95 USDT）、**年化 +2.0730%→+2.07%**、period **1499.8333 天**、多仓 28 笔 **+4,340.86**（胜率 53.57%，15 胜）、空仓 30 笔 **+4,456.09**（胜率 53.33%，16 胜），合计=net_profit；旧存结果无新字段 → 回退；截图 42。详见 §3.18、§9、§12。


> **v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）**：① Pine 代码字符数上限解除（`PINE_MAX_CODE_LEN=0`，原 20,000）、结构上限放宽、15s；② 回测页整页 Y 轴滚动/小窗（1071×367、独立窗最小 640×360、极窄横滚兜底）；③ 风控设置中心可编辑（22 项=17 滑块+17 数值输入+3 开关+2 枚举下拉；OKX 30 次/秒依据、本地每秒 1–30/推荐 24/硬顶 30；热更新/锁定）；④ 独立窗口自动最小化/关闭恢复默认（258/334、330/380、dock 34px）；⑤ 回放控制条头部化+指标即时演算+300 根预热；⑥ 回测权益曲线多空开平点+上方多空持仓线段（事件带、▲▼◆、hover 事件行；T22 10/10）；⑦ **完整 Pine v6 支持 + K 线绘图对象**：`pine_full.py`（UDT/数组/用户函数/for·while/switch/break·continue/typed decl/动态历史；`label.new`/`box.new`/`line.new`/`table.new/cell/merge_cells`/`plotshape`/`bgcolor`）+ `pine_drawings.py` 原生 K 线渲染；旧子集（`ta.supertrend`+元组/公式比较/社区 23 条）仍走旧解释器；**SMC Marks**（31,085 B/570 行/31,082 字符）**校验通过 0 错误、可加入/原生绘制**（420 bars 0.59s → labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；600 bars 0.80s → 41/6/17/1/2/600；全可视化 0.65s → 36/13/18/2(bg=420)/2；inputs 53、formulas=[]、has_drawings=true）；**仍已最终重建（2026-12-27 第 2 次）/未改 release/data，48 图不变**。当前 **pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（`test_pine_full.py` 29；`test_pine_indicators.py` 13；原 521 全过）；**T23 23/23、T24 19/19、T25 18、T26 12/12、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**；T22 10、T21 32、T18 104、T11 44；chart 165、studio 381。详见 §3.26/§4.14/§16.15 与 CHANGELOG `v5.2.1（2026-12-28 最终重建；产品 1.0.0）`。

> **v5.1 增量（Pine / 公式 DSL 增强 + 因子编辑联动；新增 48 图，47→48）**：① **Pine 官方 `ta.supertrend(factor, atrPeriod)` + 元组解构** `[st, dir] = ta.supertrend(...)`（顶层/`if` 块内；恰好 2 个不同变量；**`direction`：-1=上升趋势（等价 trend=1）、+1=下降趋势（trend=-1）**；ATR 未就绪 index<atrPeriod-1 时 st/dir 均 na；`st` 与显式 ATR bands/社区 `supertrend_atr` 逐值一致；参数 `factor` 数值/表达式/input.float，`atrPeriod` 正整数常量/input.int/整数表达式；`var [..]`/非 supertrend 元组解构仍不支持；`x = ta.supertrend(...)` 单变量接收 plot 全 None）；② **公式 DSL 支持单个比较** `> >= < <= == !=` → **1.0/0.0**（任一侧 None→None；如 `close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close`；可参与算术/嵌套；仍禁 `and/or/not`/链式 `a>b>c`/三元）；③ 因子公式页 v5.1：分栏可拖动、名称/分类/说明拆两行、函数 6 列网格、社区 SuperTrend 卡片置顶；④ AI prompt 同步 SuperTrend 官方写法与比较；⑤ **FactorEditDialog ↔ 因子公式页联动**：添加/编辑因子弹窗公式模式新增 8 个 K 线原始数据按钮、社区指标下拉、`保存到公式库`、`在因子公式页中打开…`（带入名称/公式/说明）；因子公式页新增 **`保存并添加为因子`**（校验→存公式库→加入方案→自动保存→返回因子定义），从编辑因子带入时变 **`更新当前因子`**（保留 id/启用状态/信号引用）；运算符卡补全 12 个 `+ - * / ( ) > < >= <= == !=`；⑥ `test_pine_indicators` 11、`test_formula_comparison` 4、联动/布局测试待最终；**pytest 515 passed / 92.41s**（lead clean 全量）、T1–T20 788（可能更新）、chart v7 165、studio v5.1 381/381、**48 图**（46/47 v5.1 重拍 + 新增 `48-factor-edit-link.png`；43–45 保持）。详见 `docs/CUSTOM_INDICATORS_GUIDE.md`（v5.1）。

> **发行文档（v5.1）**：[更新日志 CHANGELOG](CHANGELOG.md) · [因子 + 自定义指标 10 分钟快速指引](docs/FACTOR_CUSTOM_INDICATOR_QUICKSTART.md) · [完整编写规范](docs/CUSTOM_INDICATORS_GUIDE.md) · [发行签名与 Windows 提示](docs/RELEASE_SIGNATURE.md)
>
> **v5.0 增量（自定义指标大版本；新增 43–47 图，42→47 图）**：**自定义指标中心**——`指标` → `✨ 自定义指标中心…` / `🌐 社区指标库…` / `</> Pine / JSON 自定义…`；**Pine Script v6（完整支持 + 旧子集兼容）**（`pine_engine.py`：`//@version=6`、`indicator`、`input.*`、`var`/`:=`、历史 `[n]`、`if/else`、三元、`ta.*`、`math.*`、`nz/na`、`plot` 1–6、静态颜色；**v5.0 时点不支持 `ta.supertrend`/元组解构（v5.1 已支持，见 §3.22）**；仍不支持循环/自定义函数/`request`/`security`/对象数组等；详见新文件 **[docs/CUSTOM_INDICATORS_GUIDE.md](docs/CUSTOM_INDICATORS_GUIDE.md)**）；**JSON 指标**（formula `formulas` 或 Pine spec；单对象或 `{indicators:[...]}` 批量导入）；**社区指标库 23 条**（16 Pine + 7 JSON，5 类：趋势/动量/波动/量价/通道；SuperTrend/ADX-DMI/Ichimoku/PSAR/Keltner/Donchian/Chandelier/TTM/VWAP bands/Hull/StochRSI/TRIX/Aroon/ElderRay/QQE + 7 公式）；**内置指标 10→43 个**，图表副图新增 **CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO**（副图合计 12 项）；**AI 生成支持 Pine v6/JSON**（自动/Pine/JSON 格式选择、校验、失败修复 1 次、本地演示）；**因子公式编辑页**（因子工坊第 6 个 Tab `因子公式`：8 张原始数据卡片 + 函数/社区卡片 + 校验 + 迷你折线预览 + 保存/载入/加入方案）；**因子公式库** `data/factor_library/formulas.json`（独立于 `factors.json`；`fl_` id、≤200 条、名称≤40、公式≤300；`FactorEditDialog` 下拉快捷载入）；**因子 `community("id","output"?,args...)`** 可调用 23 条社区指标（含 `hl2/hlc3/ohlc4`；仅字面量参数）；**历史 K 线本地文件缓存 + 时间戳增量同步**（`tradingflow/klines_cache.py`；`<data>/klines_cache/<source>/<symbol>/<timeframe>.csv（+ .meta.json/.meta.bak.json/.live.csv/.live.meta.json；旧 .json 首次懒迁移后删除）`；默认开启，`sync_interval_sec=30s`，TTL 内零网络、过期仅拉增量；v5 真实本地优先回测 **9000×4h×2 冷 26.12s/热 1.40s、16000×15m×1 冷 27.19s/热 4.51s（均 <30s）**；4 标的 16k 冷启动约 65s（OKX 限速，首次不可能 <30s；真实 16k×4 热未单独实测）。v5.1 最终：pytest **515 passed / 92.41s**（lead clean 全量；509+2 Pine+4 comparison）、native shell **T1–T20 788/788**、chart **v7 165/165**、studio **v5 225/225**、**47 图**。


![TradingFlow 原生主界面](docs/images/01-terminal.png)

> **风险与验证状态（请先读）**
> - 本软件仅供**量化研究、学习与受控的模拟演示**，**不构成投资建议**，不承诺任何收益。完整风险见 **[RISK_DISCLOSURE.md](RISK_DISCLOSURE.md)**。
> - 回测、Paper 模拟与合成数据的结果**不代表未来**，通常显著偏乐观；默认方案/示例的输出仅是演示。
> - **OKX 公共只读行情已实测**（公共目录 2,135、SPOT/SWAP/FUTURES 行情/盘口/逐笔）；但 **OKX 真实 live 只读已实测（v3.2，未下单）；真实下单/私有交易未验收**（`test_exchange_connection` 仅 loopback mock）。真实下单前必须完成“只读 → 模拟盘 → 极小资金”的逐级验证。
> - **安装/卸载在本构建环境因 HKCU 受限未完成验收**；绿色版解压即用，安装版请先在测试机验证。详见 [docs/07-packaging.md](docs/07-packaging.md)。
> - 深度图/盘口来源必须看清：**OKX = 当前真实盘口**（公共只读已实测；私有交易未验收）、**Paper = 模拟盘口**、**回测 = 合成盘口**；没有历史 L2 热力或足迹重建。

## 目录

- [1. 项目概览](#1-项目概览)
- [2. 原生改版：改了什么](#2-原生改版改了什么)
- [3. 功能特性](#3-功能特性)
- [4. 系统架构](#4-系统架构)
- [5. 快速开始](#5-快速开始)
- [6. 界面截图](#6-界面截图)
- [7. 默认配置与安全默认值](#7-默认配置与安全默认值)
- [8. 目录结构](#8-目录结构)
- [9. 测试与验证状态](#9-测试与验证状态)
- [10. 构建与发布](#10-构建与发布)
- [11. 配置 OKX（只读 → 模拟盘 → 实盘）](#11-配置-okx只读--模拟盘--实盘)
- [12. 已知限制与未验证项](#12-已知限制与未验证项)
- [13. 文档索引](#13-文档索引)
- [14. 源码与二次开发](#14-源码与二次开发)
- [15. 风险提示与许可](#15-风险提示与许可)
- [16. V5.2.1 优化计划实施（代码完成，未打包）](#16-v521-优化计划实施代码完成未打包)
- [17. 策略工坊 v5.3（代码/测试/解耦完成，未打包）](#17-策略工坊-v53代码测试解耦完成未打包)
- [18. TradingFlow V5.5（更名 / Logo / Pine / 绘图 / 多图 / 响应式）](#18-tradingflow-v55更名--logo--pine--绘图--多图--响应式)

## 1. 项目概览

**它是什么**

- 一个 Windows 原生桌面程序（`TradingFlow.exe`）：**回测研究 → 因子/阈值调试 → Paper/OKX 受控交易**，单进程运行，界面由 PySide6/Qt Widgets 与 QPainter 自绘图表实现。
- 一个**可扩展的框架**：10 个内置指标、外部 Python/命令/HTTP 指标、多种 K 线数据源、Paper + OKX 适配器、外部插件热加载；方案可导入导出，配置/方案/结果落盘。
- 一个**安全默认**的交易终端：Paper 离线模拟；实盘总开关 + 确认短语 + 真实资金环境变量闸门；自动交易需逐级开启；平仓（reduce-only）未武装也可执行；完整风控与操作日志。
- 一个 **MT5 Light 风格**的看盘/交易工作台：白底、浅灰虚线网格、绿涨红跌；K 线连续无级缩放与 XY 自由平移；**K线 / 实时深度图** 一键切换（`D`）。

**它不是什么**

- 不是投资顾问、代客理财或收益产品；不提供交易信号订阅/带单/托管；**不保证盈利**。
- 不是交易所；不托管资金、不接触提现；仅在你配置后访问交易所官方 API。
- 不是 Web/浏览器应用：旧 `web/`、`desktop.py`、`orderflow.py` 已删除；原生窗口**不监听 HTTP 端口**，不依赖网络字体/CDN。`--no-open`/`--api` 只是无界面自动化 API 模式（供脚本/测试，不是产品 UI）。
- 不是真实 L2 历史热力/足迹终端：足迹与热力已移除；深度图展示的是**当前盘口累计深度**（OKX 真实 / Paper 模拟 / 回测合成），没有历史热力、逐笔足迹重建。
- 不是“开箱即用的实盘机器人”：OKX 未联网验收；安装/卸载未在本环境验收；请先完成 [docs/05-add-exchange.md](docs/05-add-exchange.md) 的验证路径。

**品牌**：深空黑蓝 + 香槟金星芒/轨道；图标与 SVG 见 `assets/`（`tradingflow.ico` 含多尺寸，用于 exe / 快捷方式 / 安装包）。原生界面采用 **MT5 Light** 色板：白底画布、浅灰虚线网格、蓝色强调、绿涨红跌。

## 2. 原生改版：改了什么

v1.0.0 是一次**原生改版重建**（版本号仍为 1.0.0；以 `tradingflow/version.py` 为准）：

| 方面 | 旧版（已废弃） | 原生版（当前） |
|---|---|---|
| 界面 | 本地 HTTP + 浏览器窗口（Chrome/Edge）静态 Web UI | **PySide6 原生窗口**（Qt Widgets），独立 exe；不依赖浏览器 |
| 图表 | Web Canvas | `MarketChart`（QPainter）：MT5 Light 白底、浅灰虚线网格、绿涨红跌 |
| 缩放/平移 | 滚轮缩放、Shift+滚轮、拖拽 | **连续无级**：绘图区滚轮缩放时间跨度（指数连续，无步进/吸附/刻度）；`Shift`+滚轮连续调蜡烛实体宽度；**鼠标在右侧价格轴上滚轮连续调 K 线高度（Y 轴比例）**；左键拖拽**同时**平移 X（时间）与 Y（价格）；双击或 `R` 重置 |
| 指标 / 价格范围（v3） | MA5/10/20 + 成交量；Y 比例随可见 K 线自适应 | **本地计算** MA/EMA/BOLL + 副图 MACD/RSI/KDJ/ATR；`⚙ 指标` 设置；**默认锁定初始区间**（打开/重置时按默认可见窗口 high/low + 8% padding 锁定，平移/时间缩放不改 K 高度；另有 `all` 全部数据固定 / `visible` 旧行为）；悬停 OHLC（未完成不显示收盘价 + `未完成 · 形成中`） |
| 持仓模式（v3.1） | 仅 `net`；`long_short_mode` 报错要求切换 | **自动识别** `net_mode` / `long_short_mode`（`okx.pos_mode="auto"`，以账户实际为准，配置不一致时自动适配+warn）；long_short 每单 `posSide`、不送 `reduceOnly`；两腿独立、**gross 风控**、按腿平仓/止损；net 行为不变 |
| 网络代理与延迟（v3.2/v3.2b） | 标准库 urllib 逐请求新连接；仅环境代理 | **`okx.proxy="auto"` 自动识别**（配置→环境→Windows 系统→本机 HTTP 代理探测→直连；`direct` 可强制直连；不支持 SOCKS5）；**线程安全共享 HTTP/1.1 连接池**（借出/归还；最多 8 条/目标；40s 空闲重建；`connect` 后 warmup 5；GET 断连重试 1 次，**POST 不重试**）；真实并发只读 **12/12**、首轮最大 448.1ms；稳态 <500ms；`health.proxy`/`proxy_source` 脱敏 |
| AI 工作室（v4） | 无 AI 因子优化/图形化关联；无 AI 自定义指标 | **`AI 优化`**（提案 diff、`应用到草稿`，不自动保存/回测）；**`图形化关联`** 第 4 Tab（拖拽节点/ALL–ANY–NOT/Inspector，实时写 signals）；**`✨ AI 自定义指标…`**（自然语言 → 安全公式 DSL → 预览/添加/启停删 → `custom_indicators`）；未配置 Key 提供 **本地演示/本地示例（非 AI，显著标注）** |
| 杠杆同步（v4） | 下单/保证金按固定/默认杠杆；标的无最大杠杆列 | **`max_leverage` 目录列**（OKX 公共数据）；**`get_leverages()` → `snapshot.live.leverage_map`**（账户 long/short 实际杠杆，约 20s 同步，30s 缓存；失败保留旧值）；保证金预估/风控/策略手数按实际杠杆；下单票 `杠杆 3× · 最大 100×`、账户区 `杠杆 3×`；**Paper 仍 5×** |
| AI 生成自定义因子（v4.1） | 自定义公式因子仅可手写 JSON/无 AI 生成；旧因子仍为指标+参数 | 因子工坊 `✨ AI 生成因子` + 添加/编辑因子 AI 区；`kind:"formula"` + 安全 DSL（本地计算）；`AI 生成`/`本地演示（非 AI）`、rationale/warnings/预览、可手改；不自动保存；参与信号/回测/图形关联；**AI 优化兼容并保留 formula 因子**；真实模型已验证（生成 `量价动量比` 等） |
| 杠杆悬浮选择（v4.1） | 只能看杠杆/改配置，无逐标的账户杠杆设置 | 点下单票杠杆徽标 → `选择杠杆` 弹层：快捷倍数（按 `max_leverage` 过滤）+ 自定义整数 → `POST /account/set-leverage`（cross 一次、多空同时生效）；成功即时刷新 `leverage_map`/保证金；失败内联报错保留弹层；只读 Key 提示需交易权限；Paper 固定 5×；**真实 set-leverage 未执行** |
| 本地因子库（v4.2） | 因子只在方案内，跨方案复用靠导入导出；AI 生成因子不自动留存 | 因子工坊第 5 Tab `因子库`：`<data>/factor_library/factors.json`（与回测 results 同目录互不影响）；AI 生成成功自动入库；搜索/批量保存当前方案因子/添加到当前方案/编辑/删除；500 条、单条≤4096B、原子写、损坏备份；库与方案独立；可存内置/外部/formula |
| 图形化关联多选右键（v4.2） | 图形化只能拖拽/Inspector 单条编辑；因子间比较需手写条件 | 点击因子卡片多选（带序号）→ 右键 `设置因子关联`：2 个因子 6 种比较（`A 上穿 B`/`下穿`/`>`/`>=`/`<`/`<=`）→ `{left:A,op,right:{factor:B}}`；≥2 因子 AND/OR → 新组（默认 `> 0` 占位，可逐项修改）；追加当前信号根、可撤销/未保存、校验通过 |
| 回测范围（v4.2） | 只能固定默认 600 根，无时间范围/根数选择 | 回测报告头 `回测范围`（最近 1/3/7/14/30/90/180/365 天 + 16000 根（最大）+ 自定义 K 线数量）、`K线数量` 50–16000、`默认` 600、预计区间提示；`run_backtest` payload `bars`；结果 `区间` 显示实际起止+根数；历史/刷新不重置选择；不影响引擎/结果格式 |
| K 线倒放（v4.2） | 只能正向看历史/回测 K 线 | 主图 toolbar `倒放`：`start_reverse_replay` 600ms/根·1×、0.5/1/2/4×、最少 12 根；暂停/继续/单步/退出 + 回放控制条（v5.2 已移头部）；只读显示不改数据源/回测/策略/下单；指标按回放进度即时重算（v5.2 +300 根预热）（无未来函数）；回测 B/S 仅显示 `time ≤ cutoff`；退出恢复全量/指标/视窗/标记；live 更新暂存退出落地 |
| 回测同步实盘 OKX（v4.3） | 回测/回测图固定 synthetic（合成演示），与实盘行情无关 | 内置数据源 `okx`「OKX 实盘行情（同步实盘）」；`live.adapter=okx` 时回测/回测图**自动同步 OKX 公共行情**（已收盘 K 线；`backtest.json.source` 可 `synthetic`/`okx`/`auto`）；`get_backtest_source/set_backtest_source`、`source_display_name`、顶栏/报告 `● 同步实盘` 徽标；旧 synthetic 历史仍标合成；不读 Key、不下单 |
| 全部历史（v4.3） | 历史仅默认 420/600 根，最多 2000；无法回看全部 | toolbar `全部历史` → `bridge.klines(sym,tf,"all")`；OKX 分页 `get_history_klines` 安全上限 **300,000 根**（15m 全量实测 **246,456 根**（2019-12-16T06:00Z→2026-12-26 11:45Z，最新未收盘）、1d 2552 根；1m/5m 截断最近 30 万（预计约 6–7 分钟，未实跑）；非 OKX all 上限 1 万）；普通上限 2000→300000；badge 加载中/`全部历史 · N 根 · 起点`；加载中保留旧图/暂停 live；900s；退出/失败/空/切标的周期模式或深度图自动退出；与倒放/AI 指标/回测标记同用 |
| 回测上限 16000 根（v4.4） | 回测 `bars` 上限仅 1000（15m 仅约 10 天）；想看更长周期只能靠合成/外部源 | `K线数量` **50–16000 根**（步进 100）；预设新增 `最近 90/180/365 天` + `16000 根（最大）`（`data=-1`）；`16000` 匹配最大预设、`16001` UI clamp 16000、后端 `16001` → `INVALID_ARGUMENT`；controller 50–16000、engine 10–16000；OKX 并行阈值 20k→**8k**（16000 根 15m 走 8 窗并行）；真实 4 标的 16k 回测 **184.5s/330 笔/-5.2851%**；1d 仅约 2552 根按可用；1m/5m 较慢；**不是图表全部历史（300k）** |
| 回测性能优化（v4.5） | 16k 回测慢（旧 4 标的 16k 参考 166.7–184.5s）；怀疑 GPU/多核 | Profile：**84% 是逐条日志 I/O**（4,000×4 根 39.7s 中约 33.5s；40,000+ 调用），数学仅小头。**①日志缓冲**（64KB/≥64 条/0.5s/ERROR 立即 flush；轮转/格式不变）→ 引擎同数据 **124.5s→14.9s（8.3×）**；**②回测行情缓存**（TTL 300s、最多 32 条、按 source/symbol/tf/bars）→ 真实 16k×4 **首跑 88.5s、再次 20.7s（约 8×；无网络）**、174 笔/-3.0553%。**GPU 未启用/未验收**（无 CUDA/nvcc/CuPy/PyTorch；PyOpenCL 未成）；CPU 日志+缓存已把瓶颈消除；41 图不变 |
| 年化收益 + 多空分别盈利（v4.6） | 回测只有总收益；不区分多仓/空仓盈利；指标卡 8 张 | 新 metrics `annualized_return_pct`/`period_days`（几何 365 天/年；<1 天不年化）；`long_profit`/`short_profit`（各自已扣费 pnl 之和，合计=net_profit）、`long/short_winning_trades`、`long/short_win_rate_pct`；**空仓=空头持仓 short，不是无持仓**；旧结果回退 `result_annualized_return_pct`/`result_long_short_stats`；**指标卡 8→12 张**（新增 年化收益/多仓盈利/空仓盈利）；报告/AI prompt/导出/Toast/侧栏同步；真实示例 9000×4h、58 笔、+8.7969%、年化 +2.07%、多仓 +4,340.86/空仓 +4,456.09；截图 42 |
| 自定义指标中心（v5.0） | 仅旧 10 内置 + 简单 JSON 公式；无 Pine/社区库，内置主流指标少 | **Pine Script v6（完整支持 + 旧子集兼容）** + **JSON 指标** + **社区指标库 23 条**（含 SuperTrend）+ **AI 生成 Pine/JSON**；指标设置 → `自定义指标中心`（AI 生成/已添加、社区指标库、Pine / JSON 编辑器）；详见 **[docs/CUSTOM_INDICATORS_GUIDE.md](docs/CUSTOM_INDICATORS_GUIDE.md)** |
| 内置指标 43 + 副图 8（v5.0） | 内置仅 10 个；副图仅 MACD/RSI/KDJ/ATR | 内置 **43 个**（旧 10 + 新 33：WMA/HMA/DEMA/TEMA/VWMA/CCI/Williams %R/Stoch/StochRSI/MFI/OBV/ADX/+DI/-DI/TRIX/AO/CMF/Aroon/Donchian/Keltner/SuperTrend/PSAR/Ichimoku…）；图表副图新增 **CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO**（合计 12 项） |
| 因子公式编辑页 / 因子公式库（v5.0） | 因子只能靠 AI/手写 formula；无公式收藏库 | 因子工坊第 6 个 Tab **`因子公式`**：8 张 K 线原始数据卡（OHLCV+hl2/hlc3/ohlc4）、函数/运算符/社区指标卡片、校验、迷你折线预览、保存/载入/删除/加入当前方案；**`data/factor_library/formulas.json`**（独立于 factors.json；≤200、name≤40、formula≤300）；`FactorEditDialog` 从公式库快捷载入；`community("id","output"?,args...)` 调用社区指标 |
| 历史 K 线缓存 / v5 性能（v5.0） | 每次回测/图表重新网络取数；回测慢 | `<data>/klines_cache/<source>/<symbol>/<timeframe>.csv（+ .meta.json/.meta.bak.json/.live.csv/.live.meta.json；旧 .json 首次懒迁移后删除）`；**时间戳增量同步**：TTL（默认 30s）内零网络、过期仅拉近期 `gap+2` 根合并；首次/更早范围走原分页并行；`history_complete`；原子写/单飞/损坏回退网络；`data_sources.klines_cache`（enabled/sync_interval_sec/max_bars/max_total_mb 256MB）；**真实本地优先回测：9000×4h×2 冷 26.12s/热 1.40s，16000×15m×1 冷 27.19s/热 4.51s（均 <30s）；4 标的 16k 冷启动受 OKX 限速约 65s（首次不可能 <30s）**；详见 §3.21 |
| 盘口/深度 | Level2 列表 + 足迹/热力叠加 | **K线 / 深度图**切换（按钮或 `D`）；**实时深度图**：OKX 真实盘口 / Paper 模拟 / 回测合成并标注；盘口可配 50 档、800ms 刷新 |
| 标的目录（v2） | 固定少量永续 | **`config/instruments.json`：2,135 个 OKX 产品**（SPOT 1,260 / SWAP 573 / FUTURES 302）；`全部标的 2,135` 浏览器（搜索/类型筛选/动态激活并入自选）；**仅 558 个 USDT 线性永续可交易**，其余仅行情（`INSTRUMENT_NOT_TRADABLE`） |
| 设置 / 凭证（v2） | 环境变量/手改 JSON | 设置 **8 页**：新增 **交易所 API**（Paper/OKX、demo/live、Key/Secret/Passphrase 掩码、测试连接、保存并应用 → `secrets.local.json`）与 **智能体 API**（OpenAI 兼容 → `ai.local.json`）；凭证不回显、不写日志、不进发布/源码包 |
| AI 分析（v2） | 无 | 回测报告 `AI 分析` → `AI 回测分析报告`（中文结构化、Markdown 安全渲染、复制/保存、缓存、未配置指引、合成数据徽标）；mock + **真实模型已验证**（v4.1：用户自配模型成功生成回测分析；输出质量因模型而异，需复核） |
| 布局 / 独立窗口（v2） | 固定 Dock 232 | **7px 分隔条**可拖并持久化；Dock 默认 **330**（回测报告 380）；四卡 + Watchlist/OrderPanel/Chart 可 `⧉ 独立窗口`（reparent/收回） |
| API 延迟（v2） | 无 | footer 最右：OKX `API 延迟 X ms`（≤300 绿 / ≤800 橙 / >800 红）、Paper `本地模拟 · X ms`、回测 `回测 · 离线`、无值 `API 延迟 —`；来自 snapshot 实测值 |
| 足迹/热力 | Footprint / Heatmap 重建 | **已删除**（无 UI、无 API、无绘制）；`tradingflow/live/depth.py` 仅保留合成盘口/逐笔兜底 |
| 下单/安全 | Web 面板 | 原生下单票 + **强制二次确认** + 实盘总开关/自动交易/模式切换/风控；逻辑与闸门沿用同一 `AppController` |
| 因子工坊/回测 | 网页版 | 原生 `FactorStudioDialog` + `BacktestTab`（权益曲线 QPainter、指标卡、交易明细） |
| 配置 | `app.json` 含 `browser*` 键、`ui.json` 含 `level2` 足迹配置 | 旧浏览器键已删除；`ui.json` 新结构：`theme / layout / chart / depth / order / hotkeys / toast_duration_ms` |
| 自动化 API | 主要接口 + 静态页面 | `/api/*` 仅作为 `--no-open`/`--api` 无界面自动化模式保留；根路径只返回 API-only JSON，**无静态网页** |
| 打包 | PyInstaller + 静态 web 资源 | PyInstaller onedir + **PySide6/Qt 运行时与 `platforms\qwindows.dll`**；Inno Setup；排除 Web/QML/3D/Charts 等未用 Addon |

**保留并延续**：因子工坊、回测、方案库、自选收藏与分组、下单、账户/持仓/委托、运行日志、设置、帮助、实盘安全闸门，以及 OKX API v5 实现细节、扩展接口（K 线数据源/交易所适配器/外部指标）、风控与数据目录设计。**未夸大**：OKX 公共只读行情已实测；v3.2 真实 live 只读认证已实测（未下单）；真实下单/私有交易仍未验收；安装/卸载未在本环境验收；AI 真实模型已验证部分路径（AI 自定义指标/回测分析/AI 生成 formula 因子），AI 优化实模已实测通过，输出质量因模型而异。

> 迁移提示：旧 `app.json` 中的 `browser` / `browser_mode` / `browser_extra_args` / `open_ui_on_start` 已不再使用并已从默认配置移除；若你的旧数据目录仍有这些键，可忽略或手工删除。旧 `ui.json` 的 `level2` 块不再使用，可删除。**没有** `--app`、Chrome 启动参数或“自动打开浏览器”行为。

## 3. 功能特性

### 3.1 原生终端（MT5 Light）

- **K 线主图**：白底 + 浅灰虚线网格（`chart.grid_dash=[4,4]`）、绿涨红跌；**MA（默认 5/10/20）、EMA（默认关 12/26）、BOLL（默认关 20×2.0）** 本地计算叠加；成交量副图 + **副图指标（默认 MACD 12/26/9，可切 RSI/KDJ/ATR/无）**；最新价线、价轴/时轴、回测买卖/信号标记；周期 `1m / 5m / 15m / 1h / 4h / 1d`。**左上角悬停 OHLC 图例**随鼠标显示时间/开高低收/涨跌/振幅/成交量/指标值；未完成 K 线不显示收盘价（`未完成 · 形成中`）；鼠标移开回到最新 bar。V5.5 新增「量叠」与顶栏数据层折叠，详见 §18。
- **连续交互**：绘图区内普通滚轮连续缩放时间跨度（`bar_spacing` 浮点范围 3.5–40.0，指数缩放，无档位感）；`Shift`+滚轮在任意区域连续调蜡烛实体宽度（`candle_width_ratio` 0.10–0.98）；**鼠标移到右侧价格轴上滚轮**连续调 K 线高度（Y 轴比例 `price_zoom` 0.10–4.0，向上拉高/向下压矮，以鼠标所在价格为锚点，HUD“K线高度连续缩放 · xx%”；不影响时间缩放/蜡烛宽度/拖拽偏移）；左键拖拽同时平移时间与价格（Y 偏移）；双击或 `R`（或重置按钮）恢复默认视图/最新行情（含 K 线高度与清 Y 偏移）。
  - **v3 价格范围锁定**：默认 `price_range_mode="locked"`（锁定初始区间，推荐）——按**打开/重置时的默认可见窗口** K 线 high/low + **8% padding** 锁定价格范围；**横向拖拽 / 时间滚轮缩放不再重算 Y 比例**（同一根 K 线高度不变；X 轴仍可自由拖动/缩放）；仅锁定后新到达/仍在形成的 bar 超出才扩展（旧历史不触发）；重置/切标的/周期/模式会重新锁定。Y 轴滚轮高度缩放、Y 拖拽、双击/`R` 重置语义不变。指标设置→`价格范围` 另可选 `all`（全部数据固定：全部已加载 K 线 high/low + 8%）或 `visible`（可见范围：按当前可见 K 线重算，旧行为）。
- **K线 / 深度图切换**：工具条按钮或热键 `D`。深度图用累计买卖深度曲线/面积 + 价量轴绘制，并**在图层内标注来源**：
  - `实时盘口`（OKX，`get_orderbook` 真实请求 `/api/v5/market/books`，`simulated=false`）；
  - `模拟盘口（Paper）`（`simulated=true`）；
  - `回测合成盘口`（`mode=backtest, method=synthetic`）。
  盘口档位默认 50（`ui.depth.default_levels`，范围 1–50），深度刷新 800ms（`ui.depth.refresh_ms`）。
- **左侧行情观察**：默认 6 个核心永续自选；**`全部标的 2,135` 按钮**打开全量标的浏览器（§3.4）；搜索当前自选、筛选（全部 / ★ 收藏 / 分组）、星标收藏与管理弹窗、类型徽标（永续/现货/交割，非交易品种另有 `仅行情`）、sparkline 缩略图（3.6s 自动刷新）；页脚显示当前行情来源（回测模式 / 模拟行情 / 实时）。
- **右侧账户 / 下单 / 持仓 / 委托**：
  - 账户权益/余额/可用/浮动盈亏/保证金/杠杆等（live 模式）；回测模式显示“回测研究环境”，不显示余额、不下单。
  - 下单票：手数（步进/快捷 0.5/1/2/5/自定义）、类型（市价/限价）、限价输入、**预估名义/保证金/手续费**、`买入开多` / `卖出开空`、`平多` / `平空`；未武装时开仓禁用、平仓仍可用（仍需确认）。
  - **二次确认强制**：每笔开/平仓弹出确认框，显示方向、手数、价格、预估、杠杆、交易环境与（真实资金时）红色警示；确认后仍经后端风控/闸门校验。
  - `持仓` / `委托` 标签：持仓可一键平仓；限价挂单可**撤单**（轻确认）；显示状态/订单号等。
- **顶栏**：品牌（TRADINGFLOW 量化终端）、模式切换（实盘模式 / 回测模式）、环境胶囊（PAPER 模拟盘 / OKX 模拟盘 / OKX 实盘 / 回测模式 · 合成研究）+ 连接点 + 时钟、自动交易开关、实盘总开关、`面板 ▾`、设置、帮助。**主图工具条**：标的/类型/来源徽标（仅行情另带 `仅行情`）、周期、K线/深度图、MA/成交量/网格、重置视图、`⧉` 图表独立窗口、刷新状态。因子工坊在底部「策略因子」或 `G`；收藏管理在左侧「行情观察」。
- **底部 Dock**：`策略因子`（当前方案因子矩阵/信号逻辑/最新信号）、`回测报告`、`深度盘口`（默认 16 档 + 30 笔逐笔，来源标注）、`运行日志`（按类别筛选）；**默认高度 330**，选回测报告自动 380；四卡各带 `⧉ 独立窗口`。
- **安全闸门**：实盘总开关确认短语（默认 `ARM LIVE TRADING`）、真实资金环境变量 `TRADINGFLOW_LIVE_CONFIRM=YES`、自动交易需 live+armed（且再次确认）、启动/切换恒 disarm、回测模式禁止下单；模式切换/风控熔断/重置均有清晰提示。
- **设置 / 帮助 / 日志**：`S` 打开设置（**8 页**：图表、交易、**交易所 API**、**智能体 API**、数据与路径、热键、风险提示、关于/退出）；`F1` 打开帮助（快速上手、快捷键、安全闸门、风险提示）；`运行日志` 可按类别查看；支持修改 `ui.json` 配色/字体/布局。

### 3.2 策略与研究

- **10 个内置指标**（sma / ema / rsi / atr / macd_hist / bb_percent_b / bb_width / vwap / volume_ratio / roc）+ 外部指标钩子（`python_worker` / `command` / `http`，JSON-RPC over JSONL）。
- **条件 DSL**：`all/any/not` 任意嵌套；`> >= < <= cross_above cross_below`；右值可为数值或另一因子；严格因果（warmup 为 `null`，交叉需两根有效 bar）。
- **内置方案**：`trend_momentum`（趋势共振）、`mean_reversion`（布林回归，默认）、`liquidity_pulse`（外部指标“资金脉冲”）；另有可导入示例 `example_ema_rsi`。
- **原生策略工坊**：方案库、新建/切换/保存/删除保护/设为当前、导入导出；因子增删改（动态参数 schema、`min/max/step` + `search_space`、启用）；`ALL/ANY` 条件编排；JSON 源码高级模式（嵌套 `all/any/not`）；策略实验室四标签；校验、`保存并回测`；当前方案/最后一套删除保护。
- **回测引擎**：事件驱动、无未来函数（bar i-1 信号 → bar i 开盘成交）、手续费/滑点、止损/止盈、反手、多标的共享资金、风控全程参与、结果持久化（每方案保留最近 20 条）。
- **回测报告**：8 个指标卡（累计收益/最大回撤/夏普比率/胜率/利润因子/交易次数/净利润/最终权益）、权益曲线（策略 vs 等权买入持有基准、回撤区间、悬停；v5.2 多/空开平点 + 上方多空持仓事件带）、交易明细表（开平时间/价格/手数/净盈亏/盈亏%/手续费/退出原因等）、历史结果切换/重跑。
- **风险控制**：单笔/持仓名义、最小名义、频率、价格偏离、保证金、最大回撤熔断、连续亏损熔断、止盈止损、reduce-only 放行；风控/安全拒绝均有日志。

### 3.3 数据与扩展

- **数据源**：`synthetic`（默认，确定性合成演示）、`jsonfile`、`sqlite`、`http`（Bearer 可选）；外部插件 `<data_dir>/plugins/datasources/*.py` 热加载。
- **交易所适配器**：`paper`（默认模拟所）、`okx`（API v5：REST + 可选公共 WS；仅 SWAP/cross；**持仓模式自动识别 net / long_short**；ctVal 张数换算、net `reduceOnly` / long_short `posSide`、错误映射）；外部插件 `<data_dir>/plugins/exchanges/*.py` 热加载（模板见 `examples/plugins/exchanges/template_exchange.py`）。
- **方案**：JSON 保存/校验/导入/导出；`id` 冲突保护（409 `SCHEME_EXISTS`，`overwrite=true` 才覆盖）；示例与用法见 `examples/schemes/`。
- **凭证**：仅环境变量或 `<data_dir>/config/secrets.local.json`；不写入模板/日志/API 响应/发布包；`verify_dist.py` 构建时扫描。
- **可观测性**：结构化 JSONL 日志（`system/market/factors/signals/orders/risk/backtest/errors`，按天/轮转）、`/api/logs`（自动化模式）、原生“运行日志”标签页；无控制台打包版顶层异常写 `fatal.log` + MessageBox。

### 3.4 v2 原生增强（全量标的 / 交易所 API / 智能体 API / 独立窗口 / 延迟）

- **全量标的目录（`config/instruments.json`）**：OKX 公共产品快照（`captured_at=2026-12-25`）共 **2,135** 个：SPOT 1,260 / SWAP 573 / FUTURES 302；**558 个 USDT 线性永续可交易**，现货/交割/非 USDT/反向永续**仅行情、不支持下单**。`全部标的 2,135` → `SymbolBrowserDialog`：搜索（symbol/币种/名称/类型）、类型筛选（全部/永续/现货/交割/自选）、虚拟化表格（★/标的/类型/交易状态/最新价）、`可交易` / `仅行情` 状态、★ 收藏、双击或 `查看 K 线` → 动态激活并入自选、切换主图/下单票/盘口；激活写入 `runtime_state.json.activated_symbols`，重启恢复；默认 6 个核心自选不变。Paper 新标的为合成行情，OKX 为真实公共行情；目录为公共只读快照，**不受 OKX 私有凭证权限影响**。非交易标的在图表工具条显示类型 + `仅行情`、下单票显示 `仅行情` 并全禁用（手数/类型/快捷/买卖/平仓），后端 `INSTRUMENT_NOT_TRADABLE`（400）兜底。
- **设置 → 交易所 API**：`交易适配器`（Paper / OKX）、`OKX 环境`（demo / live）、只读 Base URL、API Key / Secret / Passphrase（password；已保存显示掩码，留空保留；不回显、不写日志）；`测试连接`（异步，不保存/不清空；Paper 本地、OKX 私有认证校验）；`保存并应用`（确认 → 写 `<data_dir>\config\secrets.local.json` 的 `okx_demo`/`okx_live`，切换 adapter/env；**live 模式重启引擎并强制解除武装**；回测模式仅保存 `applied=False`，切回生效）。环境变量优先。Paper 测试连接已实测；**设置页 `测试连接` 的真实私有认证未验收（v3.2 直连只读已实测，未下单）**（test_exchange_connection 仅 loopback mock）。
- **设置 → 智能体 API + AI 分析**：OpenAI 兼容（默认 `https://api.deepseek.com/v1`、`deepseek-chat`、`/chat/completions`；可设超时 5–300s、温度 0–2）；key 存 `<data_dir>\config\ai.local.json`（`TRADINGFLOW_AI_API_KEY/BASE_URL/MODEL` 可覆盖；不回显/不写日志/不进包）；`测试连接` 不保存，`保存` 单独生效。回测报告头部 **`AI 分析`** 按钮（异步、loading、防重入、按 result_id 缓存）→ **`AI 回测分析报告`** 对话框（约 1020×760；`AI 生成` / `合成演示数据` / `缓存结果` 徽标，模型/耗时/生成时间/用量，Markdown 安全渲染 + 纯文本切换，`复制报告`、`保存 Markdown…`、`关闭`）；内容中文结构化（结论、收益风险归因、交易行为、问题改进、数据局限），声明不构成投资建议。**未配置**时不发请求，弹窗指引到 设置→智能体 API；错误/超时/空响应有中文提示可重试。**真实模型已验证（v4.1）**：用户自配模型成功生成回测 AI 分析；mock HTTP 也验证成功/401/超时/未配置；输出质量因模型而异、需复核。
- **卡片可调大小 + 独立窗口**：`root_splitter` / `center_splitter` **7px** 可见手柄；可拖左 Watchlist、右 OrderPanel、下 Dock 高度并持久化 `ui.layout`（默认 dock **330**，`回测报告` 自动 **380**；用户手动拖过后以用户为准；旧 232 视为 330）。Dock 四卡（策略因子/回测报告/深度盘口/运行日志）各 `⧉ 独立窗口`（回测 1360×880；其余约 1100×720–780；四卡为独立页面实例，主 Dock 保留）；Watchlist/OrderPanel/Chart 也可 `⧉`，从主窗口 **reparent** 到独立窗（关闭自动回原布局；v5.2：图表独立时主图区自动最小化、无占位条，关闭恢复默认 330/380 比例；自选/交易关闭恢复默认 258/334）；重复点击聚焦已有窗，关闭独立窗不影响主程序。
- **右下角 API 延迟角标**：footer 最右，来自 snapshot `api_latency_ms` / `api_latency_at_ms` / `api_latency_source` / `api_latency_ok`（真实请求/本地请求耗时，非固定值）：OKX `API 延迟 X ms`（≤300 绿 / ≤800 橙 / >800 红），Paper `本地模拟 · X ms`（绿，注明不代表真实网络延迟），回测 `回测 · 离线`（灰），无值 `API 延迟 —`；tooltip 显示来源与更新时间。当前 OKX 网络较慢时可能显示秒级真实值；Paper 约 0–16ms。

### 3.5 v3 图表增强（价格范围锁定 / 悬停 OHLC / 本地指标与 `⚙ 指标`）

- **价格范围（Y 轴比例锁定）**：`ui.chart.price_range_mode` 默认 `"locked"`（**锁定初始区间**，推荐）——按打开/重置时**默认可见窗口**的 K 线 high/low + **8% padding** 锁定；**横向拖拽 / 时间滚轮缩放不改 Y 比例**（K 线高度不变；X 轴仍可自由拖动/缩放），仅锁定后新到达/仍在形成的 bar 超出才扩展（旧历史不触发）；`"all"` = 全部数据固定（全部已加载 K 线 high/low + 8%，历史极值可能压缩近端 K 线）；`"visible"` = 可见范围（旧行为，按当前可见 K 线重算）。`指标设置 → 价格范围` 可切换 `锁定初始区间（推荐）` / `全部数据固定` / `可见范围（旧行为）`。Y 轴滚轮高度缩放（`price_zoom`）、Y 方向拖拽（`price_shift_px`）、双击/`R` 重置语义不变；`price_zoom` 仍是在该基准上的连续倍率。
- **左上角悬停 OHLC**：鼠标移到 K 线上时，图例随该 bar 实时显示 **时间 / 开 / 高 / 低 / 收 / 涨跌（% 与绝对值）/ 振幅 / 成交量** 及当前启用的指标值；离开图表回到最新 bar。**未完成 K 线**（live 且最后一根 `bar.time + 周期 > 当前时间`，或数据 `confirm=0` / `complete=false`）**不显示“收”字段**，改为 `未完成 · 形成中` 徽标（避免把未收盘价当收盘价）；回测 K 线全部完成，正常显示收盘价。指标数值不足周期显示 `—`。
- **本地指标（不请求第三方指标接口）**：OKX 公共 API 只提供 OHLCV，技术指标全部在本地计算。主图叠加：**MA**（默认开启 5/10/20）、**EMA**（默认关，默认 12/26）、**BOLL**（默认关，20 周期 × 2.0 倍）；副图默认 **MACD(12,26,9)**，可切换 **RSI(14)** / **KDJ(9,3,3)** / **ATR(14)** / **无**。副图有独立 header 与数值（`DIF/DEA/柱`、`RSI(14)`、`K/D/J`、`ATR(14)`），RSI 带 30/70 参考线与 50 中线、MACD 带零轴；随悬停更新；数据不足显示 `—`。公式：EMA 用首周期 SMA 作种子；BOLL 为中轨 SMA ± 倍数×总体标准差；MACD `DIF=EMA(fast)−EMA(slow)`、`DEA=EMA(DIF,signal)`、`柱=DIF−DEA`；RSI 用 Wilder 平滑；KDJ 以 50 起平滑、`J=3K−2D`；ATR 用 Wilder。
- **`⚙ 指标` → `指标设置` 对话框**（约 620×640，可滚动；主图工具条最右；紧凑模式显示“指标”，1366/1180 仍可见）：主图 **MA / EMA / BOLL** 开关与周期/倍数；**副图指标**下拉（MACD/RSI/KDJ/ATR/无）与对应参数；**价格范围**（`锁定初始区间（推荐）` / `全部数据固定` / `可见范围（旧行为）`）；底部 `恢复默认` / `取消` / `应用` / `应用并关闭`。**图表没有右键菜单**；设置入口只有工具条与 `⚙ 指标`。
  - 校验：MA/EMA 周期用逗号或空格分隔，**1–8 个互异整数，2–200**；MACD 慢线必须大于快线；BOLL 周期 5–100、倍数 0.5–4.0；RSI/KDJ/ATR 周期 2–100；非法输入显示红色错误、不关闭窗口、不丢草稿。`恢复默认` 只重置控件（MA 5/10/20、EMA 12/26 关、BOLL 20×2.0 关、MACD 12/26/9、价格范围 锁定初始区间），需点 `应用` 才写入。
  - 应用：`bridge.update_ui({"chart": ...})` 保存 `ui.chart` 并即时重绘（`应用` 保持窗口打开；`应用并关闭` 保存后关闭；`取消` 不保存）。新键：`show_ema`、`ema_periods`、`show_boll`、`boll_period`、`boll_mult`、`sub_indicator`、`rsi_period`、`macd_fast/slow/signal`、`kdj_period`、`kdj_k_period`、`kdj_d_period`、`atr_period`、`price_range_mode`。
  - **说明**：这些图表指标只用于图表显示/研究参考，**不参与策略信号、因子工坊或回测引擎**（策略仍用 `FactorEngine` 的因子/条件 DSL）；指标为本地计算，不请求第三方指标服务。

### 3.6 v4 AI 工作室（AI 因子优化 / 图形化关联 / AI 自定义指标）

> AI 能力复用 **设置 → 智能体 API**（OpenAI 兼容）。**真实 AI 模型已验证（v4.1）**：用户自配模型成功生成 AI 自定义指标（SMC 结构区块）与回测 AI 分析；lead 自配 AI 服务成功生成 formula 因子 `量价动量比` 并通过引擎校验/计算；**AI 优化真实模型已实测通过**（mean_reversion，3.7s，2 changes，`validate_scheme=[]`；真实模型质量仍以用户复核为准）；**输出质量因模型而异，需自行复核**。未配置 Key 时：AI 生成/优化会提示去配置；同时提供 **本地演示生成/优化（非 AI）** 与 **本地示例（非 AI 生成）**，界面与结果均**显著标注非真实 AI 模型**，不要当作 AI 输出。AI 是建议，不构成投资建议；发送给 AI 的不含 API 凭证。

- **AI 自定义指标**：`⚙ 指标` → `指标设置` → **`✨ AI 自定义指标…`** → `AI 自定义指标` 对话框（约 720×720，可滚动）：输入自然语言描述（**4–500 字**）→ `AI 生成`（异步）→ 预览 → `添加到图表`；已添加列表可 `启用` / `停用` / `删除`，立即写 `ui.chart.custom_indicators` 并重绘；无 AI Key 可用 **本地演示生成（非 AI）**（关键词规则、`demo=true`/`model=local-demo`/warnings 标注）或 **3 个本地示例**（EMA9、偏离度%、RSI14；`source=user`、非 AI 生成）。
  - **安全公式 DSL**（`tradingflow/indicators/custom_formula.py`，**本地求值，不执行任意代码**）：变量仅 `open/high/low/close/volume`；函数仅 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`；仅 `+ - * / %`（v5.1 起另有单个比较 `> >= < <= == !=`→1.0/0.0，见 §3.22）、一元 `±`、数字、圆括号；周期须为整数字面量（`ma/ema/std/highest/lowest/atr` 1–500、`rsi` 2–500、`ref` 0–500）；禁属性/下标/lambda/字符串/比较/逻辑/条件/关键字参数/任意代码。每指标 `1–3` 条公式、`expr≤300`、`name≤24`、公式名 1–12 且唯一、`color` 可选；`kind=overlay`（主图叠加线）或 `oscillator`（自定义副图）；`enabled`、`source`（`ai`/`user`）、`created_at_ms`。`id` 3–32 位 `[a-z0-9_]`（缺省按 name 生成，AI 结果自动去重）。
  - **图表**：overlay 用主图价格轴叠加（图例新增 `AI 自定义` 行 + 各公式值，hover 跟随、`None→—`）；oscillator 在副图区（内置副图下方；`sub_indicator=none` 时在成交量下方）新增**共享紧凑 pane**（约 40–46px），多条公式共用、按可见范围自动定标、零轴虚线、header `AI 指标 · 名称(公式 值 …)`、hover 跟随；全 None 显示数据不足。**overlay 不改 `price_range_mode=locked` 价格基准**；清空 custom 后布局/图例与旧版一致。`chart.indicator_snapshot()["custom"]` 可读当前值。
  - **边界**：自定义指标**仅用于显示/研究参考**，不参与策略信号、因子工坊、回测或下单；overlay 仅适合价格量纲（RSI 等请选 oscillator）；多个 oscillator 共用 pane 按全局 min/max 定标（混量纲会压扁小量纲）；1536 主窗同时开 overlay+osc 时价格区约 220px，400×240 极小窗会让出内置副图。
- **AI 因子优化**：因子工坊顶部 **`AI 优化`** → `AI 优化方案` 对话框（约 920×760，最小 760×560）：显示当前草稿方案；可选**优化目标**（≤500 字，留空由 AI 判断）与 `参考最近回测结果`；`开始 AI 优化` → `bridge.ai_optimize_scheme({scheme, instruction, backtest?})` → 返回 `proposal.{scheme,summary,changes,warnings}` + `base_scheme_id/model/elapsed_ms/generated_at`。界面展示**变更 diff**（对象/字段/原值→新值/理由）、摘要与 warnings；`应用到草稿` **只合并到当前草稿**（保留方案 id，**不自动保存、不自动回测、不下单**），用户核对后自行 `保存方案` 或 `保存并回测`；`放弃`/`关闭` 不改草稿。
  - 后端硬校验：**不得改方案 id**、`schema_version=1`、未知指标/因子引用/非法 op/非有限 right/参数越界等拒绝；AI 输出不合法最多重试 1 次；AI 不保存、不下单。未配置 Key 时提示去 设置→智能体 API；可点 **`本地演示优化（非 AI）`**（`demo:true`，确定性微调 RSI 周期/布林倍数/RSI 阈值，兜底仅加演示标签/说明；界面顶部 `本地演示提案（非真实 AI 模型）`，warnings 标注）。发送给 AI 的内容为方案/指标定义/回测摘要，**不含 API Key/凭证**。
- **图形化关联**：因子工坊第 4 个 Tab **`图形化关联`**（`因子定义` / `信号逻辑` / `JSON 源码` 仍为第 1–3 个；JSON 仍第 3 个；信号逻辑页有 `图形化编辑` 直达按钮）。左侧为**因子/指标节点**，右侧为信号树：4 个信号根（`多头入场`/`空头入场`/`平多`/`平空`；可单选/多选/`总览`）→ `ALL`/`ANY`/`NOT` 组 → 条件叶子（`left op right`）；叶子→因子连线（蓝实线左因子、橙虚线右因子）。拖**因子**到叶子改关联指标；拖**叶子**到组/根改归属（拖到 NOT 组替换唯一子条件）；双击 ALL/ANY 组/根切换；`＋ 添加条件`、`＋ ALL 组`、`＋ ANY 组`、`＋ NOT 组`、`删除选中`、`自动布局`、`重置视图`；右侧 **Inspector** 可编辑叶子（左因子/操作符/右值：数值或因子）、组（ALL/ANY/NOT）、根（ALL/ANY）。修改即时写 `draft.signals` 并同步信号逻辑/JSON/引用统计/图谱；保留未显示信号键与未知结构；支持任意嵌套（>24 层或 >600 节点只读截断）；**不破坏既有 JSON/保存/校验与旧信号卡高级结构提示**，保存仍走既有校验/保存流程。
- **OKX 杠杆同步**：见 §3.7。
- **AI 生成自定义因子（v4.1）**：`因子定义` → `✨ AI 生成因子` 生成 `kind:"formula"` 安全 DSL 因子；见 §3.8。

### 3.7 v4 OKX 账户实际杠杆同步（`max_leverage` + `leverage_map`）

- **`max_leverage`（标的目录，公共数据）**：`config/instruments.json` 2,135 个 OKX 产品均含 `max_leverage`（如 BTC/ETH/SOL/XRP 100×、DOGE/ADA 50×、1INCH 20×）；核心 6 标的 bootstrap meta 由 controller 补齐；`全部标的` 浏览器新增 **`最大杠杆`** 列（tooltip：来自 OKX 标的目录，实际杠杆以账户同步为准）。
- **账户实际杠杆（私有只读）**：`OkxExchange.get_leverages(symbols)` → `GET /api/v5/account/leverage-info?instId=<sym>&mgnMode=cross`（long/short 分别；30s 缓存、并发 max 4；单标的失败只记 `last_leverage_errors` 不影响其它；全部失败抛映射错误）。`LiveEngine` 约 **20s** 周期同步（启动/激活标的强制刷新）→ `snapshot.live.leverage_map[symbol] = {long, short, net, leverage, max_leverage, mgn_mode, source:"okx_account", updated_at_ms}`，以及 `snapshot.live.leverage_updated_at_ms`；失败只告警并保留旧值（不阻塞启动/交易）。
- **应用**：按标的/方向实际杠杆做保证金预估、风控与策略手数（`req.leverage=...`、risk `leverage`、`_leverage_for(symbol, side)`；side 优先 long/short，其次综合，未知回落 `risk.leverage`）。UI：下单票 `杠杆 3× · 最大 100×`、账户区 `杠杆 3×`（tooltip 含多/空、`同步自 OKX`、最大、更新时间）；保证金预估 = 预估名义 ÷ 实际杠杆；`leverage_map` 更新后即时刷新。**Paper 维持 5×（模拟）**、不产生 `leverage_map`；net/Paper 旧行为不变；回测显示 `杠杆 — · 回测研究`、仅行情品种 `不适用杠杆`。
- **杠杆悬浮选择（v4.1）**：点击下单票杠杆徽标 → `选择杠杆` 弹层 → 快捷倍数/自定义整数 → `POST /account/set-leverage`（cross 多空同时生效）；成功即时刷新、失败内联报错保留弹层；只读 Key 需交易权限；**真实 set-leverage 未执行**。详见 §3.9。
- **实测与边界**：真实 OKX live 只读实测核心标的 **3×**（long/short 均 3×；余额/持仓只读，**未下单**）；`max_leverage` 来自 OKX instruments 公共数据；账户实际杠杆以 OKX 返回为准；真实下单未验收。

### 3.8 v4.1 AI 生成自定义因子（`kind:"formula"` 公式因子）

- **入口**：因子工坊 → `因子定义` Tab → **`✨ AI 生成因子`**（新增按钮，位于 `＋ 添加因子` 左侧）→ 打开 `AI 生成因子` 对话框（`FactorEditDialog` AI 模式，约 920×960，`AI FACTOR GENERATOR`）；**`＋ 添加因子` / 编辑因子** 对话框同样带 AI 区。AI 区：描述（**4–500 字**，3 个可点击示例：`动能差值`/`RSI 动量`/`波动率占比`）、名称（可选，≤24）、`AI 生成因子`（同一 设置→智能体 API 配置）、`本地演示生成（非 AI）`（未配置/失败可用；`local-demo` 显著标注）。生成结果展示 **rationale / warnings / 公式预览** 并填入名称、输出变量 ID、公式；**可手改公式后再点 `添加因子`/`保存修改`**。
- **流程与边界**：`bridge.ai_generate_factor({description,name?,existing_factor_ids?,demo?})` → controller `generate_custom_factor` → `ai_studio.generate_factor`；返回 `{ok, factor, rationale, model, elapsed_ms, generated_at, warnings, demo}`；失败/不合规最多修复重试 **1 次**（`AI_NOT_CONFIGURED` / `AI_TIMEOUT` / `AI_REQUEST_FAILED` / `AI_INVALID_RESPONSE` / `AI_INVALID_FACTOR`）；**只返回 factor、不自动加入方案、不自动保存、不自动回测**；用户确认后仅写入 `draft.factors`，仍需 `保存方案`/`保存并回测`；未配置 AI 时**不会冒充 AI**；提示词只含描述/名称/已有因子 ID，不含 API 凭证。
- **`kind:"formula"` 因子**：`{id, name, kind:"formula", formula, description?, enabled, source}`；**无 `indicator`/`params`**。`id` 2–32 位小写字母/数字/下划线且字母开头（方案内唯一；AI 生成自动 `ai_`/`demo_` 前缀防重名）；`name`≤80（AI 建议≤24）；`formula`≤300 字符单行表达式；`source` 可为 `user` / `ai` / `local-demo`（本地演示；UI 徽标显示 `AI 生成` / `本地演示`）；`enabled` 可启停。
- **安全 DSL（与 AI 自定义指标相同的 `custom_formula` 引擎；本地计算）**：变量 `open/high/low/close/volume`；函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`；仅 `+ - * / %`、一元 `±`、数字、括号；周期须整数字面量（`ma/ema/std/highest/lowest/atr` 1–500、`rsi` 2–500、`ref` 0–500）；**禁**比较/逻辑/属性/下标/lambda/字符串/关键字参数/赋值/任意代码（白名单 AST + 自实现求值，不 `eval/exec`）；本地校验 + 保存时 `FactorEngine.validate_scheme` 后端复核。**公式全部本地计算，不是 OKX 提供计算**；warmup 不足/除零/非有限→`None`。
- **引擎与联动**：`FactorEngine` 以 `kind=="formula"`（或非空 `formula`）识别；校验/计算走 `validate_formula_expr`/`evaluate_formula_expr`，**不调用 `IndicatorService`**、无需外部指标；参与信号条件、回测、策略/风控与风控输入（与内置/外部因子同等）、图形化关联（因子节点/拖拽/Inspector 显示 `自定义公式 · 来源`）、因子卡（`自定义公式` + `AI 生成`/`本地演示` 徽标）、编辑/启停/删除/保存/回测。用户编辑原内置/外部指标因子流程不变；**AI 优化提案兼容 formula 因子**（既有 formula 因子保留并参与提案校验）。
- **真实 AI 验证（v4.1）**：用户配置的真实模型已成功生成 **AI 自定义指标（SMC 结构区块）** 与 **回测 AI 分析**；lead 另用其配置的 AI 服务（临时 data 副本）成功生成 formula 因子 **`量价动量比`**，公式 `(close-ref(close,1))/ref(close,1)*100*volume/ma(volume,20)`，通过因子引擎校验/计算。**输出质量因模型而异，需自行复核公式/参数/过拟合与样本外表现**；AI 优化真实模型已实测通过（以 mock/本地演示验证为主）；AI 只是建议，不构成投资建议。

### 3.9 v4.1 杠杆悬浮选择（`选择杠杆` 弹层 / `set-leverage`）

- **入口**：点击下单票 **`杠杆 3× · 最大 100×`** 徽标（`ticketLeverageBtn`）→ 悬浮弹层 **`选择杠杆 · BTC/USDT`**（约 400px 宽；`Esc`/`取消`/`×`/点外部关闭；再次点徽标切换开合）。账户区 `杠杆 3×` **仅显示同源实际杠杆，不绑定点击**。
- **弹层内容**：`当前 3× · 最大 100×（OKX 账户实际）`；`来源：OKX 账户 · 更新 HH:MM:SS`（多/空不同时显示 `多 X× / 空 Y×`）；`快捷倍数` `[1,2,3,5,10,20,25,50,75,100]` 按该标的 `max_leverage` 过滤（如 max 20 → `1,2,3,5,10,20`）且保证含最大值，当前杠杆高亮；`自定义（整数）` 1..max + `确定`；说明 `调整 OKX 账户杠杆（cross，多空同时生效）；Paper 模拟盘固定 5×，不支持逐标的修改；回测不适用。修改杠杆需要交易权限的 API Key（只读 Key 会失败）。`
- **确认**：`bridge.set_symbol_leverage({"symbol","leverage"})` → controller → `LiveEngine.set_symbol_leverage` → `OkxExchange.set_leverage` → **`POST /api/v5/account/set-leverage`**。`cross`（含 long_short）**合约级一次请求** `{instId, lever:"<整数>", mgnMode:"cross"}`，**不传 posSide**（多空同时生效）；`isolated + long_short` 才分 `posSide=long/short` 两次请求（isolated net 一次）；仅 SWAP 可交易标的；`leverage` 须为 1..max 的整数（非法不发请求）；需认证/交易权限，错误/日志不泄密钥。
- **成功/失败**：成功即时更新 `snapshot.live.leverage_map[symbol]`（long/short/leverage=新值，net 按模式）、`leverage_updated_at_ms`，账户区/徽标/保证金预估立刻刷新，写 system 日志（不含密钥）并关弹层；**失败保留弹层 + 内联红色错误，不改 `leverage_map`、不假装成功，可重试/取消**；只读或无交易权限 Key 会显示“修改杠杆需要交易权限的 API Key（当前 Key 可能是只读 / 无交易权限）；请到 设置 → 交易所 API 更换后重试”。
- **环境**：**Paper** 弹层固定 5×、选项禁用、**不发请求**；**回测**/仅行情不可用；OKX 未同步时显示默认/最大并可编辑；`get_leverages` 只读同步不受影响（仍 6 核心 long/short 3×）。**真实 set-leverage 未执行**（用户当前为只读 Key；避免改用户账户）；以 `FakeTransport`/`FakeBridge` 验证请求构造、成功更新、只读失败/内联错误/失败保留旧值/并发重试；真实下单与真实账户改杠杆未验收，实际以 OKX 为准。

### 3.10 v4.2 本地因子库（因子工坊第 5 个 Tab）

- **位置/存储**：因子工坊第 **5** 个 Tab **`因子库`**（索引在 `图形化关联` 后；`因子定义`/`信号逻辑`/`JSON 源码`/`图形化关联`/`因子库`；JSON 仍第 3、图形仍第 4）。文件 `<data>/factor_library/factors.json`（`paths.library_dir`；与回测 `results/` 同目录但互不影响；**非源码、非云端**）；`schema_version=1`；重启保留。库条目 = factor 定义（支持 `formula` / 内置 / 外部：`id,name,kind,formula,description?,indicator?,params?,enabled`）+ 元数据（`source`、`created_at_ms`、`updated_at_ms`、`tags`）；`source` 如 `ai`/`local-demo`/`manual`/`builtin`；不存密钥/未知字段。**最多 500 条、单条序列化≤4096B**；原子写；损坏文件**不覆盖原件**，复制 `factors.json.corrupt-<毫秒>` 备份并报可读错误；写失败内存/旧文件不变。
- **入库**：**AI 生成因子（真实与本地演示）成功后自动入库**（controller 返回 `library_saved`；demo 库 `source=local-demo`、真实 `source=ai`；生成时避开库已有 id；`library_error`/warnings 不阻止生成结果返回）。**旧方案因子不会自动入旧库**；可在 `因子库` Tab 点 **`保存当前方案全部因子到库`**（逐个 upsert，失败数提示，不影响草稿），或在 `＋ 添加因子`/`编辑因子` 对话框勾选 **`同时保存到本地因子库`**（新建/AI 默认勾选；保存失败不阻止加入方案，只提示）；AI 生成成功会显示“已自动保存到本地因子库”。
- **UI/操作**：搜索（名称/ID/公式/描述）、`刷新`、批量保存、空态/计数；卡片显示名称/ID、类型徽标（`自定义公式`/`内置`/`外部`/`AI 生成`/`本地演示`/`用户自定义`）、公式或指标+参数、描述、来源/更新时间/标签。`添加到当前方案`：同 id 且内容相同 → 显示 `已在当前方案` 禁用；同 id 不同内容 → 自动唯一后缀（提示 `ID 冲突 → 另存为 …`）；加入后刷新因子卡/图形/信号/JSON/统计并标 dirty；**不自动保存方案**；库条目可直接参与信号/图形/回测；`编辑` 打开 `FactorEditDialog` 保存回库（不改当前方案）；`删除` 需确认、只删库条目（幂等）、不影响已加入方案。**库与方案互相独立**：从库复制进方案，后续改库不自动改已保存方案。
- **校验/错误**：`id` 2–32 位（缺省按 name 生成 `lib_<slug>`/`lib_<sha1[:8]>` 唯一后缀）；`name` 1–80；formula 复用 `validate_formula_expr` + `evaluate_formula_expr`（600 根确定性合成 K 线至少产生有效值，拒绝全 None/恒零/未知函数）；builtin/external 用 `FactorEngine` 探针校验指标/参数；错误 `FACTOR_LIBRARY_INVALID` 400 / `FACTOR_LIBRARY_LIMIT` 400 / `FACTOR_LIBRARY_READ_FAILED` 500 / `FACTOR_LIBRARY_WRITE_FAILED` 500；不泄密钥。

### 3.11 v4.2 图形化关联：因子卡片多选 + 右键设置关联

- **多选**：`图形化关联` Tab 左侧因子卡片**点击即切换选中**（Ctrl 兼容；选中 accent 高亮并显示序号 1/2/3…；点空白清空；拖因子→叶子改左因子仍可用且不误触）；提示“点击多个因子卡片可同时选中，右键设置因子间关联方式”；切换信号/方案/重建清空多选。Inspector 显示“已多选 N 个因子（按选择顺序）…右键已选中的因子卡片可设置比较 / AND / OR 关联（A=先选，B=后选）”。**未实现条件叶多选**（仅因子卡片）。
- **悬浮窗**：选中 ≥2 个因子后，在**已选中的因子卡片**右键 → `设置因子关联`（`factorRelationPopup`，**无边框 `Qt.Tool` + 应用级 eventFilter**（`Esc`/外部点击关闭）；锚定鼠标/屏幕内；`Esc`/点外部/`取消` 关闭，**取消不改草稿**；右键单因子/无选中只轻提示不崩、不弹完整窗）。标题/已选因子及顺序（**A=先选，B=后选**）/说明追加到当前信号「多头入场」根条件。
  - **恰好 2 个因子**：6 个比较按钮 `A 上穿 B`→`{left:A, op:"cross_above", right:{factor:B}}`；`A 下穿 B`→`cross_below`；`A > B`/`A ≥ B`/`A < B`/`A ≤ B`→`>`/`>=`/`<`/`<=`（`right` 为 `{"factor": B}`）。
  - **≥2 个因子**：`同时满足 (AND)` / `任一满足 (OR)` → 新建 `{"all":[每因子 leaf...]}` / `{"any":[...]}`；每个叶子默认 `{"left": f.id, "op": ">", "right": 0}`（占位阈值，**可逐项在 Inspector 修改**）；3 因子时只显示 AND/OR（无比较）。
- **追加规则/联动**：追加到**当前信号根**：根为 `all/any` 且模式相同 → append 叶子（同模式展平）；否则 append 子组/包裹（`{"all":[旧, 新组]}` 等）；不改其它信号。应用后选中新节点、刷新 `draft.signals`/JSON/信号卡/统计/图形边（`factor_right` 支持）；状态“已追加因子关联：…（尚未保存）”；**不自动保存**。生成条件通过 `FactorEngine.validate_scheme` 与前端校验；不破坏旧拖拽/Inspector/JSON。禁用的因子不能用于关联（提示先在因子定义启用）。

### 3.12 v4.2 回测范围（时间范围预设 / K 线数量 / 预计区间）

- **界面**：回测报告头新增 `回测范围` 下拉（`最近 1 天`/`最近 3 天`/`最近 7 天`/`最近 14 天`/`最近 30 天`/`最近 90 天`/`最近 180 天`/`最近 365 天`/`16000 根（最大）`/`自定义 K 线数量`）、`K线数量` 数字框 **50–16000 根**（步进 100，后缀“根”）、`默认` 按钮（回 600 根）；下方提示 `预计下次回测: 15m × 600 根 ≈ 近 6 天 6 小时 · … → … · 历史结果见报告「区间」`。改 K 线数量自动切“自定义”；选预设按周期换算并写回根数；运行中控件禁用，结束恢复；切历史结果/刷新不重置选择；切 scheme/timeframe 时预设按新周期重算（自定义保持数值）。
- **换算**：`bars = clamp(round(days × 1440 / tf_min), 50, 16000)`（预设 1/3/7/14/30/90/180/365 天：15m→[96,288,672,1344,2880,8640,16000,16000]；1h→[50,72,168,336,720,2160,4320,8760]；1d→[50,50,50,50,50,90,180,365]；`16000 根（最大）`→16000）；上限/下限会在提示/tooltip 注明；未选默认 `config.backtest.bars=600`。
- **执行/结果**：`run_backtest` payload 加 `bars`（后端既有 50–16000 校验）；结果 `bars` 与选择一致；报告头方案行 `区间` 显示**实际** K 线起止时间并补 `· N 根`（如 `12-19 19:00 → 12-26 19:15 · 672 根`；历史结果也显示各自实际区间，不按当前选择虚报）；回测引擎/风控/结果格式/费用等不变；没有方案/空结果不崩。

### 3.13 v4.2 K 线倒放（图表回放；回测中也可开启）

- **入口**：主图 toolbar（`网格` 与 `重置视图` 之间）**`倒放`** 按钮（`chartReplayBtn`，checkable；倒放中 checked；tooltip；深度图模式点击提示先切回 K 线）；`chart.replayStateChanged(bool)` 同步按钮；`toggle_reverse_replay()` 开/关。公共 API：`replay_active`、`replay_progress -> (当前显示根数, 总根数)`、`start_reverse_replay(*, speed=1.0)`、`stop_replay()`、`toggle_reverse_replay()`、`pause_replay()`、`resume_replay()`、`step_replay(direction=-1)`、`set_replay_speed(speed)`；只读 `replay_speed`/`replay_paused`。
- **播放**：开启时快照当前 K 线（初始显示全部），从最新一根起逐步隐藏最近 bar；**1×=600ms/根**，0.5×/2×/4×=1200/600/300/150ms；**最少保留 12 根**；到最早自动暂停并显示 `已到最早`；暂停/继续；手动单步 `-1`（少一根）/`+1`（多一根）自动暂停；不循环。**只读显示态**：只切片内存 `_klines`，不写 bar、不改数据源/回测引擎/策略/下单；**回放指标即时演算**（v5.2：每次前进/回退/自动 tick 都重算全部内置指标；**自动回放中不评估自定义/Pine（暂停/手动单步/拖动松手后后台重算；自动回放期间 SMC 暂不显示；退出恢复）**；开始时向旧方向异步预热 300 根 K 线；只截尾 n 根对齐可见；非复用预计算、非未来函数）。
- **指标/价格/标记**：每步按回放进度即时重算全部内置指标（MA/EMA/BOLL/MACD/RSI/KDJ/ATR/CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO）与自定义/Pine 指标（无未来函数；上下文=300 根预热+当前可见，只截尾 n 根；退出恢复全量）、HUD/最新价/时间轴为 cutoff；倒放中价格轴临时按可见窗口自适应（`visible` 语义），退出恢复原 `locked` 基准/视窗/全量指标/标记。**回测 B/S 等标记只显示 `time ≤ 当前回放最后一根 time`** 的（600→547 时 3/6；`_markers` 不删，退出恢复 6/6）；回测 badge/kline_meta 保留。倒放中 live/Paper 新数据**仅暂存**，退出后落地最新；`reset_view`（R/双击）、切 symbol/timeframe/mode、切深度图、`Esc`、`退出倒放` 均恢复全量/指标/原视窗/基准/标记。
- **回放控制条（v5.2 头部化）**：位于图表头部、标的物数据右侧（头部预留右侧列，图例自动收窄不重叠）；窄窗（约 <720 或条过宽）→ 图例下方独占一行、右对齐，不遮挡主图/成交量/副图/时间轴；不再贴底浮层。紧凑文案（⏸/▶、◀/▶、1×/2×/4×、退出+状态；≥1500 才完整文字）。对象名 `replayOverlay`/`replayPauseBtn`/`replayStepBackBtn`/`replayStepFwdBtn`/`replaySpeedBtn1/2/4`/`replayExitBtn`/`replayStatusLbl`）：`⏸ 暂停`/`▶ 继续`、`◀ 上一步`、`▶ 下一步`、`1×/2×/4×`（当前高亮）、`退出倒放` + 状态 `倒放中 · 420 / 600 根 · 12-24 21:45`（暂停/`已到最早`有对应文案）+ HUD `倒放中 · 回溯 420 / 600 根`；非倒放隐藏；窄窗不遮挡（v5.2 T21 回放 14 项验证）。
- **验证**：`v5_replay_checks` **153/153**（API/信号/自动递减/暂停恢复/单步/速度/最早端/回测标记 cutoff/切片指标/价格 visible/退出恢复/pending live/auto-exit/浮层/窄窗）；旧 v4 130/130、v3 197/197、run 206/206、edge 100/100、QA14 14/14、QA17 17/17。

### 3.14 v4.3 回测同步实盘数据（OKX 实盘行情数据源）

- **新增数据源**：内置 `okx`，显示名 **`OKX 实盘行情（同步实盘）`**，`is_demo=False`；用 OKX **公共行情**（`/api/v5/market/candles` + `/history-candles` + `/public/instruments`），**无需 API Key、不读/打印 Key**；复用 `exchanges.json` OKX 的 environment/proxy/端点；`config/data_sources.json` 新增 `okx` 块（`source_id/display_name/description/environment/proxy/is_demo`；root + 用户 data 模板）；`registry.list_sources()` 顺序 `synthetic,jsonfile,sqlite,http,okx`。
- **默认自动同步**：`live.adapter=okx` 且存在 okx 数据源时，**回测与回测模式 K 线图默认自动用 OKX 实盘行情**（`backtest.json.source` 为空 → auto；不再跟随 `data_sources.active=synthetic`）。显式 `backtest.json.source`（如 `"synthetic"` / `"okx"`）优先；`source="auto"` 清空恢复自动。**非 OKX 适配器（Paper 等）回退 `data_sources.active`（synthetic）**，离线测试/Paper 仍合成。
- **混合口径**：回测引擎用**已收盘 K 线**（`get_historical` 剔除最新未收盘；普通 limit=N 在最新未收盘时最多 N-1 根已收盘（如 16000→15999））；回测图表 `get_realtime`（含当前未收盘，与实盘图一致）；`end_time` 简单过滤；成交量按 OKX 合约规格 `ctVal` 换算（`get_instruments()` best-effort，失败回退 meta/1.0）。
- **API/字段**：`controller.get_backtest_source()` → `{source,display_name,is_demo,live_sync,auto,reason,adapter_id,options}`；`set_backtest_source({"source":"synthetic"|"okx"|"auto"})`；`bridge` 同名；`bootstrap["backtest_source"]`；`BacktestEngine` result 新字段 **`source_display_name`**（如 `OKX 实盘行情（同步实盘）`）、`source="okx"`、`source_is_demo=False`；`ai_analysis` prompt 非 demo 用 display_name（`数据源：OKX 实盘行情（同步实盘）（source_is_demo=false，实盘公共行情已收盘 K 线…）`），非 demo 不再出现合成/仅功能验证。
- **UI**：`BacktestTab` 新增 `回测数据源：OKX 实盘行情（同步实盘）` 状态（`btDataSourceLabel` + `btLiveSyncBadge`「● 同步实盘」；tooltip：图表与回测自动读取 OKX 公共行情、已收盘 K 线）；合成时为 `合成演示数据`；历史结果按各 result source 切换；报告 meta/AI 报告/导出 source 行按 `result.source_display_name`；demo badge/note 仅 demo（旧 synthetic 历史仍显示合成）。顶栏 pill `回测模式 · OKX 实盘同步`、页脚 `回测研究 · OKX 实盘同步` + `数据源 OKX 实盘行情（同步实盘）`、dock note、popout 标题/tooltip/确认框文案随回测源（`widgets.env_state` 读 `bootstrap.backtest_source`；非 OKX 仍原合成）；下单侧栏回测徽标同步；`回测研究环境` 标题不变；深度图仍为回测模拟盘口（保留“回测合成盘口”标签，非实盘深度）；`run_backtest` payload 带 `source`。
- **真实结果（只读公共 API；未下单）**：`get_backtest_source` → source okx / display `OKX 实盘行情（同步实盘）` / is_demo false / live_sync true / auto true；回测模式 `get_klines(15m,30)` → source okx、last close 49245.7（与实盘一致）、2.0s；1500 根 4.842s；**1d 全量 2552 根（2020-01-01→2026-12-26）9.933s（串行）**；真实 `run_backtest(trend_momentum,15m,bars=200)` 3.18s → source okx / display / is_demo false / 200 根 / 15 trades / 收益 -0.53%；native-shell 另测 200 根/15m、39 trades。**仅公共行情，真实下单未执行/未验收**。

### 3.15 v4.3 K 线全部历史（`all` 分页 / `chartAllHistoryBtn` / 最高 300,000 根）

- **入口/请求**：主窗 toolbar 新增 **`全部历史`** 按钮（`chartAllHistoryBtn`，checkable；`网格`/`倒放`/`重置视图` 附近；深度图提示；加载中 checked；`chart.allHistoryStateChanged` 同步）+ `chart.toggle_all_history()`。点击向 `bridge.klines(sym,tf,"all")` 请求全部历史（controller `limit="all"/"*"`；普通数值 limit 上限 **1000→300000**；负数/0 仍 400）。
- **OKX 全量分页**：`OkxExchange.get_history_klines(symbol,timeframe,limit=None,max_bars=300000)`：最新 300 根 + `/history-candles` 用 `after` 向更早，每页≤100、升序去重、含最新未收盘；限速≤18–20 req/2s；支持 cancel/progress；DS 回测历史再剔除未收盘。**安全上限 300,000 根**：15m BTC 全历史实测 246,456 根（<30 万，可全部）；1m/5m 超限取最近 30 万（预计约 6–7 分钟，未实跑）；**非 OKX 数据源 all 上限 10,000**。15m 全量原始串行估算约 15.7 分钟 → 3.1× 加速；实测并行 **301.278 秒（5 分 01 秒）**（16 时间窗/8 worker/2,475 次 history 请求/0 限频错误）；1m/5m 截断 30 万预计约 6–7 分钟（未实跑）；1h 全量未实跑（按 16 窗估算约 1 分钟量级）；**图内超时 900s**（`_all_history_timeout_ms`；原 600s 已提高）；1d 全量 2552 根 9.933s（串行）；15m 1500 根 4.842s。
- **Chart API/状态**：`all_history_active`、`all_history_progress_text`（加载中提示 / `全部历史 · N 根 · 起点 YYYY-MM-DD`）、`all_history_loading`；`set_all_history(enabled)->bool`、`toggle_all_history()->bool`；进入立即 emit True；关闭/失败/空/超时/切 symbol·tf·mode·depth 自动退出 emit False；`reset_view` **不退出**（只复位视窗/重算锁定区间）；`refresh_now` 重拉 all。
- **行为**：加载中图内右上黄色 badge `allHistoryBadge`：`全部历史加载中… 首次读取 OKX 全量历史可能需数分钟`（保留旧图）；完成后蓝色 `全部历史 · N 根 · 起点 YYYY-MM-DD`；加载/全部历史期间**暂停 live 周期轮询**（保留旧图）；失败/空/900s 超时自动退出 + 既有错误显示 + 可重试（晚到旧响应丢弃）；关闭强制按普通 limit 重拉（420）；普通 `history_bars`/`backtest_chart_bars` clamp 上限 2000→300000；**用户 data 可设 1500（新装默认仍 420/600）**；全部历史不截断（5000/12345 已实测）；指标/自定义指标/回测标记/倒放按全量，**与倒放同用**（5000→4200→最少 12→退出恢复 5000；badge 保持）；**不会自动把 30 万根塞满屏幕**（默认仍最新窗口约 88 根；拖拽/滚轮/缩小间距回看；超大历史一次性指标/倒放每步 O(n) 可能较慢）；深度图不支持（进入自动退出）。
- **验证**：chart **v6 all-history 90/90**（limit="all"、5000/12345、加载中/已加载 badge、暂停 live、失败/空/超时/晚到/重试、切 tf/symbol/mode/depth、倒放兼容、420/1500/300000 限制）；+ 旧 v5 153/153、v4 130/130、v3 197/197、run 206/206、edge 100/100、QA14/14、QA17/17；真实 OKX 1d 全量 2552 根（2020-01-01 起）、15m 1500 根跨 >1000 分页正确。

### 3.16 v4.4 回测范围上限提升到 16,000 根

- **UI/预设**：`K线数量` spin **50–16000 根，步进 100**（`btBarsSpin`）；`回测范围` 下拉新增 `最近 90 天`/`最近 180 天`/`最近 365 天`/`16000 根（最大）`（`data=-1`，直接 16000），原 1/3/7/14/30 天与 `自定义 K 线数量` 保留；`默认` 仍恢复 `config.backtest.bars=600`；提示 `预计下次回测: 15m × 16000 根 ≈ 近 166天16小时 · … → … · 历史结果见报告「区间」`；`16000` 匹配最大预设，`16001` clamp 回 16000；旧 1001 不再越界；`BT_RANGE_MAX_BARS=16000`、`BT_RANGE_STEP=100`、`BT_RANGE_MAX_PRESET=-1`。
- **换算**：`bars=clamp(round(days*1440/tf_min),50,16000)`；预设 1/3/7/14/30/90/180/365 天：15m→[96,288,672,1344,2880,8640,16000（180 天 17280 截断）,16000（365 天 35040 截断）]；1h→[50,72,168,336,720,2160,4320,8760]；1d→[50,50,50,50,50,90,180,365]；`16000 根（最大）`→16000。1d OKX 历史约 2552 根，不足 16000 时按实际可用；下限/上限在提示注明。
- **后端/引擎**：`controller.run_backtest` bars **50–16000**；`BacktestEngine.run` **10–16000**；`bars=16001` → `INVALID_ARGUMENT`；`run_backtest` payload 带 `bars`（如 16000）；结果 `bars=16000`，报告 `区间 … · 16000 根`；旧 1001 不再越界；无新源码/测试文件。回测结果仍每方案保留最近 20 条；空态/结果/历史正常。
- **16k 拉取加速**：`OkxExchange.get_history_klines` 时间窗并行阈值 **20,000 → 8,000**（**8000 根及以上且周期≤1h** 并行；7999 串行；4h/6h/12h/1d 串行）；16000 根 15m → **8 窗 × 约 2000 根**、理论约 **161 次 history 请求**（161×0.11s 限速）；旧阈值测试已更新；1m/5m 全量截断 30 万预计约 6–7 分钟（未实跑）；1h 全量未实跑（约 1 分钟量级估算）。旧 `limit≤1000` 仍走旧路径。
- **真实 16k 回测实测**：`mean_reversion` 15m **16000 根**、**4 标的 BTC/ETH/SOL/ADA**、真实 OKX 公共行情：**184.5 秒**、`bars=16000`、`source=okx`、`source_display_name=OKX 实盘行情（同步实盘）`、`is_demo=False`、**330 笔交易**、**ret -5.2851%**、warnings 13；历史结果 `bars=16000`。4 标的 16k 数据拉取并行约 **70–90s**、引擎合计约 **100s**（实测总 184.5s）；单标的会快很多；首次大范围回测约 3 分钟、busy bar 正常；建议 15m 等；1m/5m 可能较慢；实际耗时随标的数/周期/网络变化。
- **范围/限制**：这是**回测 bars 上限**，不是图表全部历史（图表 `all` 仍 300k / `全部历史` 按钮）；回测 bars 16000 与图表 `backtest_chart_bars` 1500 独立（报告覆盖 16000 根；图表仍显示自身历史窗口，可点全部历史）；非 OKX 合成数据源也支持 16000；1d OKX 仅约 2552 根按实际可用；**回测 16k 与全部历史分页共享并行限速**，避免并发多个大回测/全量拉取（本机实测并发触发 50011，单任务正常）；样本更长≠更有效，仍需样本外/多市场验证。
- **验证（v4.4 时点）**：pytest **393**（旧 363 + test_okx_datasource 22 + test_backtest_live_sync 8）；T18 **68/68**（+11）、全 T1–T19 **723/723**（T1 63、T18 68、T19 36）；chart v6 90、studio 316；真实 OKX 旧 28/28 + 16k 184.5s；**41-backtest-16000.png**。

### 3.17 v4.5 回测性能优化：日志批处理 + 行情缓存（GPU/多核评估）

- **Profiling 结论**：旧引擎耗时 **84% 是逐条同步日志 I/O**（4,000×4 根 39.7s 中约 **33.5s** 为 logger；每条 open/stat/flush/close，40,000+ 次调用）；因子/信号数学仅占很小部分。GPU 加速不了该瓶颈，事件循环/风控/撮合也必须顺序。
- **① StructuredLogger 缓冲写盘（`tradingflow/logging.py`）**：按类别复用文件句柄、**64KB 缓冲**；**≥64 条或 0.5s 或 ERROR/CRITICAL 立即 flush**；`query()/close()`、回测结束强制 flush；轮转/格式/内容不变；`AppController.shutdown` 调 flush+close；新增 `flush()/close()`（幂等）。**16k×4 引擎纯计算 124.5s → 14.9s（8.3×）**（同 FakeDs 数据；duration_ms **123022→13537**）。
- **② 回测行情缓存（`BacktestEngine._history_cache`）**：按 `(source, symbol, timeframe, bars)` 缓存已清洗 K 线；**TTL 默认 300s**（`backtest.history_cache_ttl_sec` 可调；0 关闭；最多 32 条）；重复回测跳过 OKX 取数；日志 `回测行情缓存命中：N/M 个标的（TTL 300s，跳过网络取数）`；**同范围再次回测不再发网络请求**；不同 bars 不复用。
- **真实 16k×4 实测（用户当前 `mean_reversion`「布林回归（波动收敛过滤版）」6 因子，15m，BTC/ETH/SOL/ADA，真实 OKX）**：**首跑 88.5s**（旧 4 标的 16k 参考 166.7–184.5s，约 2×；engine duration 8.7s）；**再次回测 20.7s（约 8×；缓存命中、无网络）**；`bars=16000`、`source=okx`、`is_demo=False`、**174 笔**、累计 **-3.0553%**、无错误。注意：旧 166.7/184.5s 是改动前旧方案/数据；本轮 174 笔是用户新方案；引擎同数据对比 124.5→14.9s。首次网络取数仍受 OKX 公共限速（约 **68s**），缓存后可省。
- **GPU / CPU 多核评估（如实）**：本机 **RTX 2060 6GB**，驱动 591.86 / CUDA 13.1；但**无 CUDA 工具链/nvcc、无 CuPy/PyTorch**；PyOpenCL wheel 安装/驱动初始化未成功；且 profile 显示回测数学/条件计算仅占小头（日志 84%），**GPU/多核并行收益远小于修日志**；事件循环/风控/撮合必须顺序。故本轮交付 **CPU 侧日志批处理 + 缓存**，**未引入 GPU 运行时**（不增加 +100–200MB 包体与 CUDA 依赖风险）；**GPU 路径未启用/未验收**；后续如仍需要可引入可选 CuPy/OpenCL 算子（预计收益远小于本轮）。
- **边界**：缓存仅同 source/symbol/tf/bars 且 TTL 内；过期/改 bars/换源重新取数；首次取数仍受 OKX 限速；快照/成交/风控/日志语义不变；更大范围/更多标的线性增长；1m/5m 较慢；回测 bars 16000 与图表 all 300k/`backtest_chart_bars` 1500 独立；避免并发大回测/全部历史（共享限速，实测并发可 50011）；真实下单/set-leverage 未验收。
- **验证（v4.5 时点）**：新增 `tests/test_logging_buffer.py` **4**（缓冲 query 刷新、close 小缓冲、轮转、并发不丢不坏）；`tests/test_backtest_live_sync.py` **8→9**（缓存复用）；pytest **398 / 77.40s**（393+4+1）；native shell 723、chart 90、studio 316 不变；41 图不变；真实 16k 复测 88.5s/20.7s。

### 3.18 v4.6 回测输出：年化收益 + 多仓/空仓分别盈利 + 12 张指标卡

- **年化收益**：新 metrics `annualized_return_pct`、`period_days`；公式 **几何年化，365 天/年**：`((final / initial) ^ (365 / span_days) - 1) × 100`；`span_days = (equity_curve 首尾时间差 ms) / 86400000`（首根→末根）。**区间 < 1 天 → null/不年化（显示 `—`、sub `区间不足 1 天`）**；`final<=0` → `-100%`；`initial<=0/无效/NaN/溢出` → `null`。旧结果无字段时用 `result_annualized_return_pct(result)` 从 `initial_balance/final_equity` + `equity_curve` 回退（不足 1 天/无数据 → `—`）。
- **多仓/空仓分别盈利**：`build_trade_metrics` 增 `long_profit`、`short_profit`（该方向所有 trade 的 `pnl` 之和；`pnl` 已扣手续费，**两方向之和 = net_profit**，无未平仓时）、`long_winning_trades`/`short_winning_trades`、`long_win_rate_pct`/`short_win_rate_pct`；旧结果无字段用 `result_long_short_stats(result)` 从 trades 回退。**口径明确：空仓 = 空头持仓（short）的已实现净盈亏，不是“无持仓”**；UI sub/tooltip 明确写“空头持仓”；不要与“空仓等待/无仓位”混淆。
- **指标卡 8→12 张**（顺序）：`累计收益` / `年化收益` / `多仓盈利` / `空仓盈利` / `最大回撤` / `夏普比率` / `胜率` / `利润因子` / `交易次数` / `净利润` / `最终权益` / `手续费`。年化卡值如 `+2.07%`、sub `按 365 天/年 · 近 1500 天`；不足 1 天 `—`、sub `区间不足 1 天`；多仓卡 `+4,340.86`、sub `多单 28 笔 · 胜率 53.57%`；空仓卡 `+4,456.09`、sub `空头持仓 30 笔 · 胜率 53.33%`；布局 4 列×3 行，1536/1366/1180 不溢出。
- **报告/联动**：`_update_info`、`full_markdown`、AI prompt、AI 报告元信息、导出、Toast、侧栏摘要 tooltip 均带年化；`order_panel` 摘要同步；旧结果回退后同样显示；`test_backtest.py` +2（年化公式/边界、多空盈利与旧结果回退）；`test_api`/`test_backtest` metric key 列表与新一致性断言；pytest **400 passed**。
- **真实示例（用户当前最新结果 `scheme_1196c9` EMA60/200 交叉离场、9000×4h、BTC+XAU、OKX，`preview_data_v46_final`）**：58 笔、总收益 **+8.7969%**（净 **+8,796.95 USDT**）、**年化 +2.0730% → 显示 +2.07%**、period **1499.8333 天**；多仓 **28 笔 +4,340.86**（胜率 53.57%，15 胜）；空仓 **30 笔 +4,456.09**（胜率 53.33%，16 胜）；两方向合计 +8,796.95 = net_profit；该结果旧存无新字段 → 走旧结果回退；截图 **42-annualized-return.png**。
- **边界/提醒**：年化是几何外推，只描述该回测区间的等效年化速率，**不是承诺/预测**；短区间或极端波动会放大年化，故 **<1 天不年化**；旧结果回退依赖 equity_curve 首尾时间，缺曲线/不足 1 天显示 `—`；多/空盈利为已实现净 pnl 分方向汇总，未平仓/浮动盈亏不在内（回测通常无未平仓），不同手续费/滑点设置会影响；空仓≠无持仓；无新源码/测试文件（仅修改 metrics/engine/ai_analysis/backtest_view/order_panel/main_window/tests）；41→42 图；verify 42；chart 90/studio 316 不变；真实下单/set-leverage 未验收。

### 3.19 v5.0 自定义指标中心：Pine v6 / JSON / 社区库 / AI / 内置 43

- **入口**：`指标`（主图工具条右上）→ `指标设置` → `自定义指标`：`✨ 自定义指标中心…`、`🌐 社区指标库…`、`</> Pine / JSON 自定义…`；自定义指标中心 3 个 Tab：`AI 生成 / 已添加`、`社区指标库`、`Pine / JSON 编辑器`；`帮助 → 自定义指标` 与编辑器/因子公式页均链接 **`docs/CUSTOM_INDICATORS_GUIDE.md`**（完整编写规范；本节仅摘要）。
- **Pine Script v6（完整支持 + 旧子集兼容）**：`//@version=6`、`indicator("名称", overlay=true|false, shorttitle=…)`、`input.int/float/bool/source`、`x = expr`、`var [float/int/bool] x = expr`、`x := expr`、历史 `x[n]`（0–10000）、`if/else if/else`、三元、`and/or/not`、比较、算术、元组解构 `[st, dir] = ta.supertrend(...)`（v5.1）、`ta.*`（sma/ema/rma/wma/atr/rsi/highest/lowest/stdev/change/roc/crossover/crossunder/cross/barssince/valuewhen/cum/tr/**highestbars/lowestbars**/**supertrend**）、`math.*`、`nz/na`、`plot`（1–6，title 1–16 唯一，**静态颜色** `color.*`/`#RRGGBB`，不支持动态色/offset）、`plotshape/plotchar/alertcondition/fill/bgcolor` 可接受 no-op；**v5.1 已支持 `ta.supertrend`+元组解构**；**v5.2.1（2026-12-28 最终重建；产品 1.0.0）解除代码字符上限（`PINE_MAX_CODE_LEN=0`，原 20,000）**并放宽结构上限：逻辑行≤20000、inputs≤200、vars≤5000、语句≤20000、节点≤200000、嵌套≤80、bars≤20000、运行预算 **15s**；仍不支持自定义函数/循环/`switch`/`strategy`/`library`/`request.*`/`security()`/对象数组map/UDT/动态色/offset；错误带行号；评估不抛异常。
- **SuperTrend（v5.1）**：官方 `[st, dir] = ta.supertrend(factor, atrPeriod)`（factor 在前；`direction` **-1=上升、+1=下降**；warmup 前 `atrPeriod-1` 根 st/dir=na；与社区 `supertrend_atr` 的 `SuperTrend` 逐值一致）**或**显式 ATR bands + trend（`ta.atr`、`var float upperBand/lowerBand = na`、`var int trend=-1`、`:=`、`if not na(atr) and na(upperBand[1])`、静态 `color.green`）；动态 plot 色仍不支持；官方样例/显式代码/错误见指南 §2.3.1/§3。
- **JSON**：普通 formula spec（`id,name,description,kind,formulas,enabled,source,created_at_ms`；`formulas` 1–3、name 1–12 唯一、expr≤300；DSL 同 v4 + `hl2/hlc3/ohlc4` + `community()` + **v5.1 单个比较 `> >= < <= == !=`→1.0/0.0（None 传播；禁逻辑/链式/三元）**）；Pine spec（`engine:"pine",pine_code`；normalize 产出 `formulas`/`inputs`）；导入 `.pine`/`.json`（单对象或 `{"indicators":[...]}` 批量；逐条校验；勾选自动加入）；`evaluate_custom_indicator` 自动分派。
- **社区指标库**：**23 条**（16 Pine + 7 JSON；实际 5 类：趋势/动量/波动/量价/通道；UI 另含 `复合` 占位无条目）；Pine：`supertrend_atr`,`supertrend_direction`,`ichimoku_cloud`,`adx_dmi`,`parabolic_sar`,`keltner_channels`,`donchian_channels`,`chandelier_exit`,`ttm_squeeze`,`vwap_bands`,`hull_ma`,`stoch_rsi`,`trix`,`aroon`,`elder_ray`,`qqe`；JSON：`dual_ema_overlay`,`ema_spread`,`rsi_momentum`,`bollinger_bandwidth`,`atr_percent`,`price_volume_momentum`,`macd_histogram`；只读 `community_library.json`；搜索/分类/代码预览/`加入图表`（`source:"community"`、`community_id`、id 自动去重）/`复制代码`/`刷新`；不能应用内编辑（贡献走源码+测试+重建，见指南 §5.2）。
- **内置指标 10→43**：新增 34 个（wma,hma,dema,tema,vwma,cci,williams_r,stoch_k,stoch_d,stoch_rsi,mfi,obv,adx,plus_di,minus_di,trix,ao,cmf,aroon_up,aroon_down,donchian_upper/mid/lower,keltner_upper/mid/lower,supertrend,supertrend_dir,psar,ichimoku_tenkan/kijun/span_a/span_b）；因子工坊指标因子下拉可用；图表副图新增 **CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO**（+旧 MACD/RSI/KDJ/ATR，共 12 项 `SUB_ORDER`）；清单见指南 §6。
- **AI 生成 Pine/JSON**：输出格式 `自动/Pine Script v6/JSON 公式`；系统 prompt 限定两种 schema（Pine 完整 v6/旧子集兼容 + JSON DSL）；`validate_custom_indicator` 校验；**首次失败带错误反馈修复 1 次**；`AI_INVALID_INDICATOR`/`AI_INVALID_RESPONSE` 等；不自动保存，`添加到图表` 才入 `ui.chart.custom_indicators`（`source:"ai"`、自动 id）；未配置 Key 有 `本地演示生成（非 AI）` 与本地示例（含 SuperTrend Pine/EMA/RSI/背离）；真实 AI 生成 Pine/JSON 已联调（v5.1 最终：pytest **515 passed / 92.41s**（lead clean 全量；509+2 Pine+4 comparison）、native shell **T1–T20 788/788**、chart **v7 165/165**、studio **v5 225/225**、**47 图**）。
- **自定义指标仅显示/研究参考**，不参与策略/回测/因子/下单；因子公式/社区指标调用才进入策略与回测。

### 3.20 v5.0 因子公式编辑页 / 因子公式库 / community() / K 线缓存与性能

- **因子公式 Tab（第 6 个）**：因子工坊 Tab 顺序 `因子定义 / 信号逻辑 / JSON 源码 / 图形化关联 / 因子库 / 因子公式`；左侧名称（≤40）/分类（≤20）/说明（≤300）/公式（≤300，可换行）；`校验`（`validate_factor_formula`）、`预览`（`preview_factor_formula`：当前标的/周期 300 根，无行情回退合成样例并标注；迷你折线 ≤80 点 + 最新/区间/有效点/数据源）、`保存到因子公式库`、`清空`、`编写指引`；卡片：8 张原始数据（open/high/low/close/volume/hl2/hlc3/ohlc4）、运算符、函数模板（ma/ema/rsi/atr/std/highest/lowest/ref/abs/max/min）、社区指标卡片（点击插入 `community("id","第一输出",默认 inputs…)`）；v5.1 分栏可拖动、名称/分类/说明拆两行、函数 6 列网格、社区 SuperTrend 置顶；公式支持单个比较（`close > ma(close,20)` → 1/0）。
- **`community("id","output"?,arg1,...)`**：id 为社区条目；`output` 省略→第一输出（`community("supertrend_atr",10,3)` 等价于带 `"SuperTrend"`）；args 仅数字字面量（int/float/一元负号），按 inputs 顺序、可少不可多；int 须整数且在 min/max、float 在范围；错误在校验期中文报错（未知 id/输出、参数过多/类型/越界）；运行期→全 None；所有 23 条可调用，7 条 JSON 无 inputs 不可传参；表达式中 `hl2/hlc3/ohlc4` 可用；`community(...)` 也可用于图表 JSON 自定义指标（仅显示；因子公式才参与策略/回测）；示例：`community("supertrend_atr","SuperTrend",10,3)`、`community("supertrend_direction","趋势",10,3)`、`community("adx_dmi","ADX",14)`、`community("rsi_momentum","RSI动量")`。
- **因子公式库**：`<data>/factor_library/formulas.json`，**独立于** `factors.json`（不读写旧因子库）；结构 `{schema_version:1,updated_at_ms,formulas:[…]}`；字段 `id`（2–32 `^[a-z][a-z0-9_]{1,31}$`，缺省 `fl_<slug>`/hash、冲突 `_2…`）、`name`≤40、`formula`≤300（保存时严格校验 + 600 根合成探针至少 1 有效值）、`description`≤300、`category`≤20、`tags`≤20×32、`source` 默认 manual、`created_at_ms`/`updated_at_ms`；**≤200 条**；最近更新在前；原子写/RLock；损坏保留原件并备份 `formulas.json.corrupt-<ms>`→`FORMULA_LIBRARY_READ_FAILED`；`FORMULA_LIBRARY_INVALID/LIMIT/WRITE_FAILED/NOT_FOUND`；controller/bridge：`list_factor_formulas/save_factor_formula/delete_factor_formula/validate_factor_formula/preview_factor_formula`；无新增 HTTP 路由。
- **公式库卡片**：`载入`（填回编辑区，含名称/分类/说明）、`加入当前方案`（校验→生成 `kind:"formula"` 因子，自动唯一 id/name、`enabled=true`、`source` 归一，追加草稿并**自动保存方案**；不改库；同 id 冲突自动改 id）、`复制`、`删除`（确认、仅删库、不影响方案）；`FactorEditDialog` 顶部 `从公式库载入…` 快捷填入公式（不自动保存方案）；两库独立、不自动同步；AI 生成因子自动入的是因子库（非公式库）。
- **历史 K 线本地缓存 + 时间戳增量同步**（`tradingflow/klines_cache.py`，v5.0）：`<data>/klines_cache/<source>/<symbol>/<timeframe>.csv（+ .meta.json/.meta.bak.json/.live.csv/.live.meta.json；旧 .json 首次懒迁移后删除）`；结构 `{schema_version,source,symbol,timeframe,updated_at_ms,last_sync_ms,first_time,last_time,count,history_complete,bars:[[t,o,h,l,c,v],…]}`；读缓存新鲜（`last_time>=当前未收盘bar时间` 且 `now-last_sync_ms<=sync_interval_sec`）→**零网络**；过期但覆盖足够（`count>=limit` 或 `history_complete`）→**只拉 `gap+2` 根近期并合并**（新覆盖同 time、未收盘 bar 更新）；首次/更早范围/损坏→原分页/并行路径取全量并合并，全量后 `history_complete=true`；损坏/版本不符忽略并 warning 回退网络；原子写、进程内单飞、单文件 `max_bars=300000`、`max_total_mb=256` 按 mtime 淘汰；配置 `data_sources.klines_cache` 或数据源块：`enabled`（默认 true）、`sync_interval_sec`（默认 30s，别名 ttl/ttl_sec）、`max_bars`、`max_total_mb`；`data_dir` 空（离线单测旧路径）不启用。控制器 live 分支与 OKX 数据源（回测/全部历史）均接入；回测/图表复用缓存；v5 实测回测：9000×4h×2 冷 **26.12s**/热 **1.40s**（58 笔 +8.7969%）、16000×15m×1 冷 **27.19s**/热 **4.51s**（39 笔 -1.3809%），均 <30s；4 标的 16k 冷启动约 65s；详见 §3.21。
- **测试/截图**：新增 `tests/test_pine_indicators.py`、`test_community_indicators.py`、`test_custom_indicator_v5.py`、`test_builtin_v5.py`、`test_factor_formula_library.py`、`test_factor_community_call.py` 等（v5.1 最终：pytest **515 passed / 92.41s**（lead clean 全量；509+2 Pine+4 comparison）、native shell **T1–T20 788/788**、chart **v7 165/165**、studio **v5 225/225**、**47 图**）；新增截图 **43–47**（见 §6）：`43-community-indicators`、`44-pine-supertrend`、`45-indicator-editor`、`46-factor-formula-editor`、`47-factor-formula-library`（42→47 图）；无新 config 文件（`data_sources.klines_cache` 可选键）；真实下单/set-leverage 仍未验收。

### 3.21 v5.0 回测本地优先 + 时间区间 + 仅已收盘 K 线 + 性能目标

- **本地优先流程**：回测所需 K 线先下载到本地缓存 `data/klines_cache/...`；`BacktestTab` 新增**开始/结束时间区间**选择、**下载/同步数据**、**本地数据状态**；`prepare_backtest_data` 负责下载/增量同步；`run_backtest(start_time/end_time, data_mode:"local")` 后回测**只读本地缓存**（不发网络）。未就绪时先下载/同步；本地不足或区间未覆盖会提示（不静默用网络）。
- **时间区间**：可选开始/结束时间（本地时间显示）；区间内**已收盘 K 线 10–16000 根**校验（快照根数模式仍 50–16000）；报告 `区间` = **所选时间区间**（实际已收盘覆盖）；结果 `bars` = 实际已收盘根数；超出/不足会给出中文错误（缩短/扩大区间或调周期）。
- **仅已收盘 K 线**：回测自动剔除最新未完成 K 线（本地缓存、实时源同样过滤；`excluded_unfinished_bars` 记录剔除数；`bars` = 实际已收盘数）；即使区间结束选到现在/未来，也只使用已收盘 bar；UI/日志提示 `已剔除最新未完成 K 线 N 根（回测仅使用已收盘 K 线）`；回测不再把当前未完成 bar 当作已完成计算。
- **性能（v5.0，真实实测）**：K 线本地缓存 + 时间戳增量同步；并行 ≤12h（1m/5m/15m/1h/4h/6h/12h；1d 串行；`HISTORY_PARALLEL_MAX_TF_MS=12h`）；缓存命中 0/1 次近期请求。**缓存基准**：4h 9000×2 冷 21.376s/热 0.100s；15m 16000×1 冷 22.740s/热 0.123s；1d all 冷 18.386s/热 0.027s。**真实本地优先回测**：`scheme_1196c9` 9000×4h×2 冷 **26.12s**（prepare 24.93+回测 1.19；engine 727ms）/热 **1.40s**（0.19+1.21），bars 9000、58 笔、+8.7969%；`mean_reversion` 16000×15m×1（XAU）冷 **27.19s**（22.25+4.93；engine 3756ms）/热 **4.51s**，bars 16000、39 笔、-1.3809%；**均 <30s 达成**。**边界**：4 标的×16k 冷启动约 640 次分页，OKX 公共限速 20 次/2s → 最低约 65s，**首次下载不可能 <30s**；缓存命中后引擎约 12–15s、整次 <30s（mock/估算；真实 16k×4 热未单独实测）；首次下载量 9000×4h 两标的 12,759 根 / 16k 15m 单标的 16,001 根；首次下载仍受 OKX 限速；1d 冷数据需等待；缓存只加速取数，不改变数据/策略/结果。
- **实测（lead 22:57，`bench_real_results.json` + temp backup 副本）**：- **真实 OKX 缓存基准（22:57，`bench_real_results.json`）**：4h 9000×2 冷 **21.376s** / 热 **0.100s**；15m 16000×1 冷 **22.740s** / 热 **0.123s**；1d all 冷 **18.386s** / 热 **0.027s**；缓存文件约 0.69/0.87/0.14MB。 - **真实“本地优先回测”端到端（lead temp backup 副本；prepare 下载→cache_only 本地回测）**：`scheme_1196c9` **9000×4h ×2 标的**：冷 **26.12s**（prepare 24.93s + 回测 1.19s，engine 727ms）、热 **1.40s**（prepare 0.19s + 回测 1.21s）；bars **9000**、**58 笔**、ret **+8.7969%**（与旧结果一致；混合历史 BTC 9000/XAU 3757，旧语义保持）；**<30s 达成**。`mean_reversion` **16000×15m ×1 标的（XAU）**：冷 **27.19s**（prepare 22.25s + 回测 4.93s，engine 3756ms）、热 **4.51s**；bars 16000、39 笔、-1.3809%；**<30s 达成**。 - **性能边界**：4 标的×16k 冷启动约 640 次历史分页，OKX 公共限速 20 次/2s → 最低约 **65s**，**首次下载不可能 <30s**；缓存命中后引擎约 12–15s、整次 <30s（mock/估算；真实 16k×4 热未单独实测）；当前策略 9000×4h×2 冷/热均 <30s。首次下载量：9000×4h 两标的 12,759 根；16k 15m 单标的 16,001 根。
- **实现**：`klines_cache.py`、`okx_source.py`（cache/read-only/get_history_range）、`okx.py`（12h 内并行；4h 9000 约 96 请求/标的；`get_history_klines_range`）、controller `prepare_backtest_data`/`run_backtest(start_ms/end_ms,data_mode:"local")`、`BacktestEngine.run(start_ms,end_ms,cache_only)`+未收盘剔除+混合历史短标的处理、BacktestTab 新控件（`自定义时间区间`/`下载/同步数据`/`本地数据：…`）。
- **限制**：本地缓存为本机明文 JSON（可删；TTL 内可能非最新；交易以交易所为准）；`data_mode:"local"` 不会绕过下载直接联网；区间/根数校验/上限 16000；未完成过滤后实际 bars 可能少于所选；旧 16k 184.5s/166.7s 等历史参照保留；真实下单/set-leverage 未验收。

### 3.22 v5.1 Pine 官方 SuperTrend + 元组解构 / 公式比较 / 因子公式页布局

- **Pine `ta.supertrend`（v5.1）**：`[st, dir] = ta.supertrend(factor, atrPeriod)`（顶层或 `if` 块内；恰好 2 个不同变量；右侧必须 `ta.supertrend`；解构后 `st/dir` 为普通变量，可算术/比较/三元/plot/历史 `st[1]`）。**参数顺序 `factor, atrPeriod`**（与社区 `community("supertrend_atr","SuperTrend",10,3)` 的 `atrLen,mult` 相反）；`factor` 数值/表达式/input.float，`atrPeriod` 正整数常量/input.int/整数表达式（10.5/0/字符串 factor/1 或 3 个参数等报错）；`[st]`/`[a,b,c]`、`[a,b]=close`、`[st,st]`、`var [a,b]=…`、未解构用 `st`、`x=ta.supertrend(...)` 单变量接收（plot 全 None）等都有中文行号错误/说明。
- **语义**：Wilder ATR（SMA seed，首值 index=`atrPeriod-1`）×factor；ATR 未就绪（index<`atrPeriod-1`）st/dir 均 na；**direction=-1=上升（等价 trend=1）/ +1=下降（trend=-1）**；`st` 与显式 ATR bands/社区 `supertrend_atr` 逐值一致；与社区 `supertrend_direction`（trend 1/-1，warmup=-1）在有效区 `direction == -trend`（warmup 仅 direction=na vs trend=-1 不同）；320 根夹具 atrLen=10,mult=3：前 9 根 None、index9=115.76808491314304、index319=127.38422270997035；有效 311 根 dir=-1 153/+1 158（测试夹具）。官方完整样例见指南 §3.1（SuperTrend/Direction/UpTrend/DownTrend，4 plot ≤6）。
- **公式 DSL 比较（v5.1）**：仅**单个** `> >= < <= == !=` → 1.0/0.0；任一侧 None→None；可 `(close>open)*10`、`close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close`；可嵌套/算术；**禁** `and/or/not`、链式 `a>b>c`、三元、`not(...)`；`not` 一元报错；逻辑/上穿下穿仍走信号逻辑/图形化关联。
- **因子公式页布局**：方案库↔编辑区、编辑区↔公式库分栏可拖动；名称/分类/说明拆两行；函数 6 列网格自动换行；社区 SuperTrend 卡片置顶；`>`/`<` 运算符卡现可用；`FactorEditDialog` 公式校验含比较（若旧提示文案仍写“不支持比较”，以真实校验/指南为准）。
- **`＋ 公式因子` 入口（v5.1）**：`因子定义` 标题栏新增 `addFormulaFactorBtn` → 直接以空表单进入 `因子公式` 页；填公式/校验/预览后 `保存并添加为因子`（保存公式库+加入方案+保存方案）→ 返回 `因子定义`（tab 0）。
- **FactorEditDialog ↔ 因子公式页联动（v5.1）**：`添加因子`/`编辑因子` 的 `自定义公式` 模式新增 **8 个 K 线原始数据按钮**（open/high/low/close/volume/hl2/hlc3/ohlc4）、**社区指标下拉**（插入 `community("id","输出",默认参数…)`）、**`保存到公式库`**、**`在因子公式页中打开…`**（关闭弹窗，带入名称/公式/说明；可用完整卡片/社区/真实行情预览/公式库）。因子公式页新增 **`保存并添加为因子`**（校验→存公式库→作为 formula 因子加入方案→自动保存→返回因子定义）；从编辑因子带入时按钮变 **`更新当前因子`**（保留 id/启用状态/信号引用）；另可 `载入`/`加入当前方案`/`复制`/`删除`。运算符卡补全 12 个 `+ - * / ( ) > < >= <= == !=`；`FactorEditDialog` 公式提示已更新单个比较/禁逻辑链式三元。新截图 **48-factor-edit-link.png**，46/47 按 v5.1 新布局重拍。
- **测试/图**：`test_pine_indicators.py` 11（+2）、`test_formula_comparison.py` 4（+4）；pytest **515 passed / 92.41s**（lead clean 全量；509+2 Pine+4 comparison）；native shell T1–T20 788（T18 98、T20 35；如增测更新）；chart v7 165；studio v5.1 381/381；**48 图**（新增 48；46/47 重拍；verify `EXPECTED_DOC_IMAGES` 待 packaging 更新 47→48）；`SOURCE_REQUIRED` 增 `tests/test_formula_comparison.py`、新联动测试（若有）；其余同 v5.0。

- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **解除/放宽**：`PINE_MAX_CODE_LEN=0`（原 20,000；0=不限）；`PINE_MAX_LINES=20000`（原 1200）、`PINE_MAX_INPUTS=200`（原 12）、`PINE_MAX_VARS=5000`（原 120）、`PINE_MAX_NODES=200000`（原 5000）、`PINE_MAX_STATEMENTS=20000`（原 600）、`PINE_MAX_DEPTH=80`（原 40）、`PINE_TIME_BUDGET_SEC=15.0`（原 8.0）；`PINE_MAX_PLOTS=6`、`PINE_MAX_PLOT_TITLE_LEN=16`、`PINE_MAX_NAME_LEN=24`、`PINE_MAX_BARS=20000`、`PINE_MAX_HISTORY=10000` 不变。旧“代码过长/行数过多/变量过多”等限制解除；极端结构仍宽松拦截。AI Pine prompt 同步为“代码长度不限（受 15 秒预算与宽松结构上限保护）”。
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。
- **验证（最终验证；已最终重建（2026-12-27 第 2 次））**：`test_pine_indicators.py` **13 passed**（原 11；旧 char-limit 断言改为长脚本 >31k/900 变量/>1000 行校验+计算，新增 `test_v52_smc_actual_file_no_longer_blocked_by_character_limit` 读取实际 SMC 文件：不再有“过长/行数过多”，仍有子集错误）；当前 full pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（lead 最终复跑；原 521 全过；521+29；v5.2 已最终重建（2026-12-27 第 2 次），已最终重建（2026-12-27 第 2 次），最终构建为准）；T1–T20 801（T11 44；T18 104；T20 35；T21 32；T22 10；T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0；=T1–T20 801 + T21 32 + T22 10 + T23 23））、studio 381、chart 165、**48 图不变**（v5.2 未新增图/UI 文案；回测页布局调整见上）。**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**。

- **回测页整页 Y 轴滚动 / 小窗适配（v5.2 第二项，用户反馈）**：`backtest_view.py` 把**整个回测页**（头部 + 回测范围/时间控件 + 指标卡 + 图表 + 交易明细）包进**同一个外层 `QScrollArea`（`page_scroll`，覆盖整个 Y 轴）**；去掉内层 `report_scroll`（保留兼容别名指向 `page_scroll`）；横向滚动 `AsNeeded`（极窄兜底，不剪右侧）；`BacktestTab.minimumSizeHint` 60×60（可自由缩小）；`resizeEvent` 用页面宽度；`_show_empty`/`_render_result` 回到整页顶部。`main_window.py` 独立回测窗 `CardWindow` 最小 **900×600 → 640×360**（默认 1360×880 不变），可缩到 1071×367 等小窗。
- **小窗实测（Harness，临时数据）**：1071×367 时 header 完整 `(0,0,1061,195)`、`vmax=920→实际608`（不同数据）、`hmax=0`；滚到底可达交易明细；800×420 `hmax=0`；640×400 `hmax=56`（横滚兜底）；独立窗最小 640×360、缩至 1071×367 成功、整页滚动。**宽度不足（<约 686 内容最小宽，如 640 窗口或 1180 主窗的 574 dock）横向滚动条兜底（不裁切/不强压）；1071 宽及正常宽度仅纵向滚动；不回退到强制缩放/裁切。** **T18 新增 6 项（默认整页滚动/1071×367/头部完整无横裁/滚到底到交易表/640 极窄横滚兜底/独立窗 640×360+1071×367）→ T18 104/104 PASS；T1–T20 801（T20 35）；pytest 仍 550 passed / 103.28s（lead 最终复跑）；chart 165、studio 381、48 图不变；无需新截图。**

### 3.24 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：风控设置中心 / 独立窗口自动最小化 / 回放 UI 头部化 + 指标即时演算

- **风控设置中心（v5.2 第三项）**：`设置 → 风险提示` 可编辑（第 7 页；交易侧栏「风控设置」快捷按钮 → `initial_page=6`）。**22 项** = 17 个 `RiskSlider`+17 数值输入+3 开关+2 枚举下拉（`tradingflow/native/risk_settings.py`；滚轮/拖动/键盘、分区色带、刻度、OKX/推荐标记）+ 数字输入框 + 3 开关（启用止损/止盈/熔断）；可调每秒上限、每分钟上限、单笔/持仓/最小名义、限价偏离、最大回撤、连续亏损、熔断冷却、止损/止盈；关止损/止盈对应比例禁用；`riskSaveBtn`/`riskLockBtn`/`risk_lock_state_label`/`risk_locked_notice`/`risk_msg_label`。
- **OKX 依据与本地限速**：OKX API v5 单笔下单 **60 次/2 秒 ≈ 30 次/秒**（User ID+标的；批量 300/2 秒、子账户 1000/2 秒、跟单 4/2 秒，以官方文档/2026-12-27 核对为准）；本地每秒上限是**账户级、跨标的、1 秒滑窗**保护阈值：1–30，**硬上限 30**，默认/推荐 **24（80% 余量）**；另有每分钟 1–3600；**不是交易所限速替代，不适用跟单带单/做市商**。`RiskManager` 新增 `max_orders_per_second=24`、1 秒滑窗+60 秒窗口、`RISK_RATE_LIMIT`（scope second/minute、limit、orders_last_second、window_seconds、okx_single_order_limit_per_second）、`reduce_only` 平仓豁免、`apply_config()` 保留状态；`snapshot` 增 `orders_last_second`、limits 字段；`config/risk.json` 模板 `max_orders_per_second:24`/`locked:false`，旧用户缺省 24/未锁；`tradingflow/risk/schema.py` 校验。
- **接口/热更新/锁定**：`GET /api/risk/settings` → `{settings,locked,defaults,specs,okx_limits,risk}`；`PUT|POST /api/risk/settings` `{"params":{...}}`；`POST /api/risk/lock` `{"locked":true|false}`；Bridge `get_risk_settings`/`update_risk_settings`/`set_risk_lock`。保存 → 写 `config/risk.json`、live `engine.risk.apply_config()`、`backtest_engine.risk_config` 同步（**无需重启**）；非法→400 `INVALID_ARGUMENT`（中文逐项）；锁定期间改参→409 `RISK_LOCKED`；锁持久化（重启仍锁）；解除需确认；锁定前自动保存；锁定后控件全禁用+滚轮失效；主窗 `snapshot.risk.locked`、侧栏徽标/页脚「风控已锁定」，解锁恢复「风控正常」；`reset_risk`（解除熔断）锁定期仍可用；主窗「保存并应用」未锁时也保存风控参数（校验失败整体不保存）。**实测**：滚轮 24→25→24、输入同步、硬顶 30；关止损禁用；min>max 拒绝不写盘；保存热更新；锁→409/禁用；重开仍锁；确认解锁恢复；快捷入口直达；徽标/页脚同步。**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（521+29：test_risk +3、test_api +1；原 521 全过）；**T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12**；截图仅 lead 验证（不加入 48 图）。
- **独立窗口自动最小化/关闭恢复默认（v5.2 第四项）**：`自选/交易侧栏` 弹出从 root splitter 移除、关闭恢复默认 **258 / 334** 并持久化（不是旧自定义宽度）；**图表独立**：不再占位提示，`chart_column` 隐藏、dock 占满中心（主图区自动最小化），关闭重新挂回并恢复默认 chart/dock 比例（dock 330；回测 tab 380）；`_chart_placeholder` 不再创建；**底部四页签独立**：dock 折叠 **34px 条**且禁用展开（独立窗关闭前不能展开），可多页签同时独立，关闭最后一个恢复默认展开/比例（普通 330；回测 380）与按钮；`_reset_panel_layout` 同步关 dock popouts。**T11 37→44 PASS**（+7；更新占位断言）；T1 63/T4 29/T5 23/T7 24/T14 33/T18 104 复跑通过。
- **回放 UI 头部化 + 指标即时演算（v5.2 第五项）**：控制条从底部浮动移到**图表头部、标的物数据右侧**（头部预留右侧列；图例自动收窄不重叠）；窄窗（约 <720 或条过宽）→ **图例下方独占一行、右对齐**，不遮挡主图/成交量/副图/时间轴；紧凑按钮（⏸/▶、◀/▶、1×/2×/4×、退出+状态；≥1500 才完整文字）；不再贴底。每次前进/回退/自动 tick 重算全部内置指标（MA/EMA/BOLL/MACD/RSI/KDJ/ATR/CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO）；**自动回放中不评估自定义/Pine（暂停/单步/拖动松手后后台重算；自动回放期间 SMC 暂不显示）**；**开始时异步多取 300 根旧方向预热**（`_REPLAY_WARMUP_BARS=300`、`bridge.klines(limit=n+320)`；只算指标、不显示不计进度；all-history 或 ≥5000 跳过）；上下文=预热 300+可见 `full[:visible]`，O(n) 计算后只截尾 n 根；**绝不引用当前回放位置之后数据**；退出清预热/恢复全量。实测 930×405（1536 主窗）头部右上、price/vol/MACD 完整；1280 主窗（674×261）独占图例下方一行。**T21 回放 14 项**通过（上下文=300+可见、预热时间早于窗口、末值独立重算一致、可见最前一根 MA5 用预热、回退 25 根同步、退出恢复等）。
- **本版测试/边界**：**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（lead 最终复跑；原 521 全过；521+29）；**T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12、T11 44/44、T18 104、T1–T20 801、T1–T21 833、T22 10、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（=801+32+10+16；T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认））；chart 165、studio 381、**48 图不变**（风险/回放截图仅 lead 验证，不加入）；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

### 3.25 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：回测权益曲线多空开平点 + 上方多空持仓线段

- **只读数据**：`tradingflow/native/backtest_view.py` 的 `EquityCurveWidget` 只读 `result["trades"]`，不改回测/交易数据；解析 `side`（long/short；兼容 buy/sell/中文）、`entry_time/exit_time/entry_price/exit_price/pnl`；忽略未知方向/非法时间/完全在权益时间范围外交易；按 entry_time 排序，**最多 800 笔**；同 bar 多事件/同一时刻开平均支持。
- **上方独立事件带**：有交易时绘图区上方新增 **25px 事件带**（与 plot 间隔 5px；plot.top 30→60），不压权益曲线/回撤区/最大回撤 badge；**上排绿色=多头持仓区间、下排红色=空头持仓区间**；每笔 entry→exit 画同色圆头粗线（约 4px）+开/平端帽竖线；左侧标「多」「空」；图例新增 `多(上) ▲◆`(绿)/`空(下) ▼◆`(红)；<760 宽变 `多 ▲◆`/`空 ▼◆`，不足自动省略。
- **曲线标记**：**多开=绿色实心▲（朝上）**、**空开=红色实心▼（朝下）**、**多平/空平=同方向色实心◆（菱形，白描边+白芯）**；每笔 2 点（共 2×事件数）；x 按时间线性映射、y 按权益曲线插值（曲线上的实际权益点）。
- **悬停**：hover 到开/平 bar 时原浮层（权益/回撤/基准）新增「事件」行：`多开 @ 价格`、`多平 +120.50 USDT`、`空开 @ 价格`、`空平 -35.25 USDT`（同方向色）；其余 bar 不变；原十字/高亮/最大回撤标注保留；tooltip：“蓝线=策略权益；上方色带=多/空持仓区间（绿=多、红=空）；▲/▼=入场、◆=离场；悬停查看事件”。
- **向后兼容**：无 trades/空 trades/旧结果 → 无事件带/无标记，**plot.top 仍 30**（旧布局不变）；无效 trades 静默跳过；权益曲线/最大回撤/基准/图例原四项不变。
- **悬停健壮性 / 绘制异常处理（v5.2 代码修复）**：修复 `EquityCurveWidget` 既有隐患——有 benchmark 时 `_paint_hover` 使用未定义 `self._y_min/_y_max` → `AttributeError`；`paintEvent` 无 finally 结束 QPainter → `QBackingStore::endPaint() called with active painter` 并可能退出。现：初始化 `_y_min/_y_max/_paint_error`；paint 计算 y 范围后写入；`paintEvent` 实际绘制在 `_paint_equity(painter,event)`，`try/except/finally` **始终 `painter.end()`**；异常清空/记录 `_paint_error` 并退化绘制「权益曲线绘制异常：…」提示，不再泄漏 active painter/崩溃；正常路径无行为变化。回归：T22 合成曲线 + benchmark，hover idx=30 验证 `_paint_error==""` 且 `_y_min/_y_max` 正常；真实回测报告（含基准线）hover 中段无异常、widget 存活。**T22 9→10；T1–T22 842→843（T1–T21 833 + T22 10）；T18 104/104 复跑；pytest 521 不变（GUI 走 T22；`tests/test_backtest.py` 17 passed）**。源码版 `python main.py --data-dir var/source-v52/data` 成功启动保持运行（标题 `TradingFlow · 量化终端`、无 paint 错误、侧栏「风控设置」可见、OKX 实盘/原方案加载正常）。
- **测试**：**T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12 PASS**（确定性合成 2 笔 long+short+无效项忽略；事件带在 plot 上 `lane.bottom≤plot.top`、`plot.top≥59.5`；像素上排绿/下排红；4 标记=多开▲/多平◆/空开▼/空平◆ 顺序/形状/位置；hover 事件索引 10/30/40/70；浮层事件行；无 trades 旧结果兼容；真实 `BacktestTab.equity_widget` 集成）；T22 约 3.2s；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（最终复跑；原 521 全过）；**T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=T1–T20 801 + T21 32 + T22 10）**；T18/T21/T22 最新复跑 104/104、32/32、10/10 通过；T1–T21 833/833 失败 0；`tests/test_backtest.py` 17 passed（权益后复验）；lead 验证图 `_v52_equity_trades_synthetic.png`/`_v52_equity_trades_report.png` **不加入 48 图**；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。


### 3.26 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：完整 Pine v6 支持 + K 线绘图对象（SMC 已验证）

- **第 7 项**：新增 `tradingflow/indicators/pine_full.py`（约 5.4k 行；`prepare_full/validate_full/normalize_full/evaluate_full/is_extended_script`）与 `tradingflow/native/pine_drawings.py`；`pine_engine` 按 `is_extended_pine` 分派（旧子集仍走旧解释器，`ta.supertrend`/元组/公式比较/社区 23 条逐值不变；新完整引擎覆盖 UDT/数组/用户函数/for·while/switch/break·continue/typed decl/动态历史/完整内置/绘图对象）。
- **完整 Pine**：`type` UDT（嵌套/别名/`.new()`/字段读写）；`array.new<T>`/`array.from`/size/get/push/pop/unshift/remove/clear 等；typed 用户函数（最后表达式返回、读改全局/对象）；`for i=a to b [by]`/`for x in arr`/`while`/break/continue/`switch`（表达式/语句）；`var` 持久（含对象/数组/table/块内 var）；历史 `[n]`（内置+顶层/动态）；三元/命名参数；`ta.atr/pivothigh/pivotlow/crossover/crossunder`、math.*、`str.tostring(…,format.mintick)`、`timeframe.in_seconds/change/isintraday`、`barstate.islast/isintraday`、`syminfo.mintick`、`color(na)/color.new`、8 位 hex、size/position/label.style/line.style/text/shape/location/format 常量；`input.int/float/bool/string/color`（含 options/group 忽略）。
- **K 线绘图对象**：`label.new`（style_label_down/up/left/right、textcolor、tooltip、`.delete()/set_*`；color=na 纯文字（无框/无底/无箭头，1px 自适应细描边））；`box.new`（bgcolor/border_color/border_width/text/对齐 + get/set/delete）；`line.new`（color/style/width + delete/set）；`table.new/cell/merge_cells`（四角定位/合并/对齐/背景/边框）；`plotshape`（上/下/三角/菱形/圆/方、offset）；`bgcolor`（逐 bar；多个调用合并）；`alertcondition` no-op。只输出未删除对象、按创建顺序；对象可跨 bar 修改。分层渲染：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（背景层；价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；右轴阈值标签在原生轴刻度之后、最新价/悬停标签之前绘制；主图区域裁剪；单个对象异常不影响其他；缓存数据/配置/清空重置；回放按进度裁剪（预热 300 不显示、x≥0、plotshape/bgcolor 长度=可见根数），退出恢复；`_paint_error` 为空。
- **SMC Marks 实测**：`E:\zhibiao\SMC_Terminology_marks.pine`（31,085 B/570 行/31,082 字符；© kxngHADES / SMC Marks Free Use License）**`validate_pine` 通过（0 错误）**；`normalize` → engine=pine/kind=overlay/**formulas=[]**/inputs **53**（int6/float5/bool14/string6/color22）/has_drawings=true/drawing_kinds=`labels,boxes,lines,tables,bgcolor,plotshapes`；运行 **420 bars 0.59s** → labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；**600 bars 0.80s** → 41/6/17/1/2/600；全可视化 420 bars **0.65s** → 36/13/18/2（bg=420）/2。编辑器端到端（T23 真实 Qt）：校验通过（成功标签含 `绘图：label/box/line/table/bgcolor/plotshape`）→ 加入图表 → `ui.chart.custom_indicators` → 真实绘制 SMC 标签/结构线/OB/FVG/Range/Premium/Discount/Equilibrium/HOD/LOD/仪表盘表/Fractal/bgcolor；`_paint_error` 为空；移除清缓存；回放无异常。
- **视觉修订（参考图）：无边框价位矩形 / 右轴阈值同色 / K线文本无框无底**：① `label.new(... color=color(na))`（SMC 全部 label）→ **纯文字**：无圆角矩形、无背景、无箭头；按 label 样式（down/up/left/right/center）在锚点旁定位，文字加 **1px 自适应细描边**（亮字→深描边、暗字→浅描边；不是文本框/背景）；其它脚本显式不透明 label 颜色仍保留原药丸底（向后兼容）；表格仍保留**浅色卡片背景**（`panel_alt` + `border_light/border` + 圆角 4；SMC Dashboard 2×4 现移至**头部右侧预留区**，不遮 K 线；底部 glossary 表仍在主图旧定位；彩色单元→本体 up/down + 白字，中性→text/text_secondary）；矩形内文字（Demand OB/FVG）仍显示。② SMC `box.new(border_color=color(na))` 全无边框；`paint_pine_drawings` 拆 `background/foreground` 两层：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；box 仅填充，低 alpha 填充略提亮（alpha<90 → ×1.35+8，封顶 235）；box 文字移至前景层。③ **右轴上下阈值同步染色**：新 `pine_drawings.pine_axis_levels()`（由 boxes y1/y2 收集阈值；同价去重；颜色取 box bgcolor RGB；优先级=饱和度+有色文字+不透明度）+ `chart._paint_pine_axis_tags()`：右轴绘制与区域同色阈值标签（alpha 242；按亮度自动白/深色文字；原生轴刻度之后、**最新价/悬停标签之前**；阈值间距 **≥18.5px** 自动避让，优先红/绿供需/溢价折价等彩色阈值、其次中性灰，最多 **10** 个；距最新价标签 **<20px** 跳过防遮；记录 `_pine_axis_tags`；回放随 boxes 同步裁剪/更新）。SMC 默认输入实测右轴出现红/绿/灰阈值（premium/discount/equilibrium/range 等），当前价蓝标签与悬停标签正常。**T23 16→21（新增 5 项：boxes 全无 border_color；labels color=na 无 pill + tables 保留；`_pine_axis_tags` 非空/价格来自 box 上下阈值/颜色 RGB 匹配/≥2 彩色；阈值标签间距≥18px；避让最新价≥19px）；T23 23/23、T24 19/19、T25 18、T26 12/12 PASS（8.2s）；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准） 不变；T14/T21/T22/T18 不受影响；截图 lead 验证（`_pine_smc_window.png`、`_pine_smc_chart.png` 已更新），不加入 48 图。**
- **视觉修订第 2 轮（参考图）：右上角遮挡修复（表格移头部预留区）+ 本体主题配色映射 + 表格浅色卡片**：① 新增 `pine_drawings.pine_table_metrics()`（与绘制共用几何）；`chart._kline_layout` 为 **top_right Pine 表格预留头部右侧列**：`legend_w` 自动收窄、`legend_right` 止于表格左侧、`header_bottom/top` 下移、`price_rect` 从表格下方开始；`layout["pine_table_placements"]` 传给 `_paint_tables`。SMC Dashboard（2×4）现位于**图例右侧的头部卡片区**，不遮 K 线、HH/HL/BMS 标签、Upper/Lower Range/Premium/Equilibrium/Discount 文本、右轴阈值或最新价；宽 930/1536 实测 `table.bottom ≤ price_rect.top`、`table.x ≥ legend_right`；与回放条共存：宽图回放上/表下，窄图（回放换行）表上/回放下，`pine_table_placements` 不重叠；底部表格（glossary 默认关闭）与 top_left 表回退主图内旧定位。② **配色同步程序本体**：`pine_harmonize_color()` 按语义映射（红/粉→`down`，橙/黄→`warning`，绿/青绿→`up`，青/蓝→`accent`，紫/品红→`accent`，中性灰→`muted`/`text_secondary`；保留 alpha）到标签文字、价位矩形填充、结构线、plotshape、bgcolor、矩形内文字、右轴阈值标签、表格文字/单元格；SMC 霓虹色→本体 up/down/accent/warning；右轴阈值 app 色（如 `#D94A4F`/`#199C61`/`#7B8797`），最新价仍 app accent `#1F6FD6`；T23 断言 labels/boxes/axis tags 颜色 ⊆ 本体色板 {up,down,accent,warning,muted,text,text_secondary}。③ **表格浅色卡片**：深色 `#131722/#363a45` 表格 → 浅色 `panel_alt` 卡片 + `border_light/border` 边框 + 圆角 4；彩色单元格（Trend/Positive 等）→ 本体 up/down + 白字；中性文本 → text/text_secondary。其余保留：无边框价位矩形（背景层在蜡烛下、低 alpha 略提亮）、K 线文本纯文字无框无底无箭头+1px 自适应细描边、轴阈值避让（≥18.5px/≤10/距最新价<20px 跳过/最新价优先）、回放同步、移除指标清空、`_paint_error` 空；T14/T21 非 SMC 图不受影响。**T23 21→23（新增：配色同步本体色板；SMC 表格移出主图到头部预留区且不压 `price_rect`/不叠图例）+既有 21 项全过；T23 23/23、T24 19/19、T25 18、T26 12/12（7.4s）；T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=833+10+23）；T1–T22 843 不变；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（仅 GUI 绘制；test_pine_full 29、test_pine_indicators 13 不变）；chart 165、studio 381、48 图不变；截图 lead 验证 `_pine_smc_window.png` 已更新，不加入 docs。**
- **第 2 轮补充（纯文字标签重叠避让 / 配色阈值微调）**：`pine_drawings._paint_labels` 对稠密行情（如 1500 根 15m）的纯文字标签采用**近期优先（倒序绘制）**；与已绘标签矩形（外扩 2px）重叠的旧标签**自动隐藏**，避免 HH/HL/BMS/CHoCH 等堆叠遮挡。**只影响绘制层**——引擎 drawings 数据（T23 断言的 23 项数量/文本）、悬停事件、导出、回放计算均不变；显式带底色的 label 药丸不走此避让（仍照旧绘制）。`pine_harmonize_color` 绿/青绿→`up` 的上界由 **h<0.47 调为 h<0.50**：SMC `#089981`（bullCol / Trend Positive 表格）→本体 **up 绿 `#199C61`**（不再 accent 蓝）；青/蓝（`#00E5FF` BMS、`#4dd0e1` 等）h≥0.50 仍→accent；其余映射不变（红/粉→down、橙黄→warning、紫/品红→accent、中性→muted/text_secondary）。**T23 仍 23/23（8.4s）、T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T1–T22 843、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、chart 165、studio 381、48 图、T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24 不变。** 源码版最终代码重启验证：OKX 实盘 + SMC Marks 预加载、表格在头部浅色卡片（Trend/Positive 绿）、无框价位区、纯文字标签避让后更干净、右轴红/绿/灰阈值，无 paint/traceback；截图 `_pine_smc_window.png` / `_source_smc_runtime.webp` 已更新（仅 lead 验证，不加入 docs 48 图）。
- **边界**：V5.5 已支持 `strategy()`、`request.security` 与 `map`；仍不支持 `import/export/library`、`method`、`matrix`、`linefill/polyline`、`plotcandle/plotbar`、文件/网络；**扩展路径不支持 `ta.supertrend`/元组解构**（旧子集路径支持；勿混用）；绘图仅 overlay 主图；plot 1–6 且标题唯一（完整路径不套旧 16 字符上限）；允许 0 plot 纯绘图；15s、bars≤20000、inputs≤200、name≤24；`pivothigh/pivotlow` 严格极值、`switch` 赋值 arm、块内非 var 历史、bgcolor 合并、UTC 时间等已知偏差见指南 §2.8；不保证与 TradingView 逐值一致；**自定义指标仅显示/研究，不参与策略/回测/下单**。
- **数字**：**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（此前 521 + `test_pine_full` **29**；`test_pine_indicators` 13、两文件合跑 42 passed/7.14s；`test_custom_indicator_v5`+`test_native_core` 54 passed；`tests/test_backtest.py` 17 passed）；**T23 23/23、T24 19/19、T25 18、T26 12/12**（约 7.1s）；**T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（T1–T21 833 + T22 10 + T23 23；**lead 完整回归 T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）/866，失败 0**）；T22 10、T21 32、T18 104、T11 44、T20 35、T16 62、T7 24；chart 165、studio 381、**48 图不变**；`verify_dist.py` SOURCE_REQUIRED_FILES 已加 `pine_full.py`、`pine_drawings.py`、`tests/test_pine_full.py`；源码版启动/窗口/风控入口/数据加载已由 lead 验证；截图仅 lead 验证（`_pine_smc_window.png` 1536×864、`_pine_smc_chart.png`、`_pine_smc_replay.png`），不加入 docs；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**（2026-12-28 最终重建（v5.2.1））。

### 3.27 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：参考默认 / ⚙ 指标设置 / 独立设置窗口 / K线染色与颜色自定义

- **第 3 轮：参考默认开关 / 仪表盘 ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K线染色与颜色自定义**：
  - **参考默认**（新 `tradingflow/indicators/pine_presets.py`，`SMC_PRESET`/`smc_reference_defaults`，映射 SMC 53 输入）：旧 spec 没有 `input_values` → 评估时自动套预设；显式 `input_values` 尊重已保存值。**开**：Show HH/HL/LH/LL、Show BMS/CHoCH（原默认）、Show MBOS/iCHoCH、Show Order Blocks、Max Blocks=5、Show Equal Highs/Lows、Show Trading Range、Show Trend/Range Table；**关**：Show Premium/Discount/Equilibrium、Show FVG、Show HOD/LOD、Show HOW/LOW、Show Fractals、Show Glossary、Confirmed Swing Trend Background、Color Candles（应用级）；其它默认：Label Size=Small、Break Confirmation=Close、Mitigation=Close、Internal Period=5、Market Period=10、EQH/EQL 3/0.1、Table Top Right。与参考图（LuxAlgo SMC）差异：SMC 脚本无 Mode/Style/Color Candles/Strong·Weak High/Low/Internal vs Swing OB 双开关/双 Label Size/OB Filter/MTF；映射：Internal Structure→Show MBOS/iCHoCH、Swing Structure→HH/HL+BMS/CHoCH、Internal OB(5)→Show Order Blocks+Max Blocks 5（脚本单一 OB 开关/swing 突破来源）、EQH/EQL→Show Equal Highs/Lows、PD→Show Premium/Discount/Equilibrium（参考默认关）、FVG→Show FVG（关）、MTF→HOD/HOW（关）、Swings→Fractals（关）、Color Candles→应用级实体染色（关）、Strong/Weak→Show Trading Range 近似保留开。
  - **新默认统计**（`_smc_bars` 预设）：420 bars **0.59s** → labels **29**/boxes **6**/lines **13**/tables 1/plotshapes 2（series 全 false）/bgcolor 420（全 None）；600 bars **0.80s** → **41/6/17/1/2/600**；全可视化（预设+FVG+HOD+HOW+Fractals+Glossary+PD）420 bars **0.65s** → **36/13/18/2（bg=420）/2**。默认标签 HH/HL/BMS/MBOS/EQH/EQL/Upper/Lower Range；默认 boxes 5×Demand OB + Range；默认无 PD/FVG 等；旧 29/4/11、41/4/15、36/11/18 均为旧默认，已替换。`normalize_full` 保留输入 **group/tooltip/inline**（SMC 9 组：Market Structure (Swing)、Internal Structure (Minor)、Current Trading Range、Order Blocks、Imbalance、Liquidity、Session Levels、Fractals、Dashboard；`inputs[0].group` 等）与 **input_values**（53 长度/类型校验）、**color_candles**；metadata 精确断言更新（`test_pine_full` 仍 29 项）。
  - **仪表盘「⚙ 指标设置」→ 独立设置窗**：`chart.py` 新 `customIndicatorsChanged`；`_sync_pine_settings_buttons()` 在头部 top_right 表格左侧建 app 风格 QPushButton「⚙ 指标设置」（`objectName=pineIndicatorSettingsBtn`；tooltip；随窗口/启用状态同步；`_kline_layout()["pine_table_buttons"]`；不压表格/轴）；点击 `_open_pine_indicator_settings(spec_index)` → **`PineIndicatorSettingsDialog`**（新 `tradingflow/native/pine_indicator_settings.py`，约 700 行；顶层 QDialog/`Qt.Window`/**非模态**、`isWindow=True`，标题“指标设置 — SMC Marks”，可与图表同看）。三标签：**输入**（53 项按 9 组卡片；bool CheckBox、int SpinBox、float DoubleSpinBox、string ComboBox/QLineEdit、color ColorControl 色块+`#HEX · alpha%`+↺；tooltip=标题+脚本 tooltip+默认/覆盖；初值=参考默认；颜色默认显示本体映射色如 Bullish `#199C61`/Bearish `#D94A4F`/BMS `#1F6FD6`/HH·HL `#BE7A12`）；**样式**（K线背景染色 Confirmed Swing Trend Background、K线实体染色 Color Candles·应用级、Bullish/Bearish Trend 色+透明度、其他 20 项颜色按组、↺ 单色恢复主题默认；说明 SMC 无 barcolor、TradingFlow 应用级染色）；**可见范围**（enabled 开关、engine/53 输入/绘图对象 kinds/回放裁剪/配色说明/K线实体染色说明；关闭→应用后整条不绘制、⚙ 按钮隐藏；重开恢复）。底部：恢复默认设置（参考预设+默认颜色+enabled=true）、取消、应用（保持开、实时联动）、确定（保存并关闭）；错误不丢输入；Apply → `bridge.update_ui({"chart":{"custom_indicators":...}})` → chart.apply_ui_config → changed/applied/`chart.customIndicatorsChanged`；主窗连接同步。持久化：每次应用写回 `inputs`（含 group/tooltip）、`input_values`（53，含 preset 覆盖）、`color_candles`（true 时）、`enabled`；关闭重开回显（K线染色✓/背景✓/PD✓/Bullish `#7C3AED`/Premium `#A855F733`）；取消不改已保存/已应用。`QColorDialog`（ShowAlphaChannel|DontUseNativeDialog）；**8 位 hex 按 Pine #RRGGBBAA**（非 Qt #AARRGGBB）；**自定义颜色原样显示、绕过本体主题映射**（`custom_colors` 传入 `pine_harmonize_color`；默认色仍映射本体色板），应用于 labels/boxes/lines/plotshapes/bgcolor/box text/右轴阈值/表格单元格，alpha 保留；↺ 单色恢复主题默认、恢复默认设置清空全部自定义覆盖。
  - **K 线染色自定义**：SMC 源码无 `barcolor`/Color Candles，只有 `Confirmed Swing Trend Background`（`bgcolor`；颜色 Bullish/Bearish Trend）→ “K线背景染色”，在输入/样式页改，默认关；TradingFlow 新增**应用级 K线实体染色 Color Candles**（默认关，`chart._pine_candle_tints` 逐 bar 给实体+影线着色；只开实体未开背景时内部临时算 trendBg 但抑制背景层；两者都开=背景+实体都染色；回放按进度裁剪；不改 Pine 源码）。实测 Bullish `#7C3AED`/Bearish `#0EA5E9`/Premium `#A855F733`、PD 开、Color Candles+背景开→蜡烛紫/蓝、背景淡紫、Premium 框/文字/阈值 `#A855F7`；重置默认后还原（蜡烛回涨跌色、背景清空、PD 关闭、OB/EQ/内部结构仍在）。
  - **右轴阈值再优化**：`pine_axis_levels` 优先级加入**区域跨度（大区域优先）**；`_paint_pine_axis_tags` 先选 `custom_colors` 对应阈值（**自定义颜色阈值最高优先**），再非文字大区域（Range/PD/Equilibrium）→ OB/FVG 文字阈值；**同色最多 3 个**、间距 **18.0px**、最多 10、距最新价 <20px 跳过、最新价优先；**自定义颜色阈值优先展示；右轴阈值仍自动避让，个别阈值会被跳过（数据相关，非功能错误）**；默认右轴灰/红/绿；自定义 Premium `#A855F7` 阈值优先展示。
  - **测试/文件**：**T24 19/19（约 12s）**（参考默认实际 artifacts/有效输入、⚙按钮位置/可见/不压表、点击独立非模态窗/三标签、输入页 53/9 组/tooltip/初值/22 颜色、默认主题色、样式默认关、自定义应用+持久化+重算、蜡烛逐 bar 染色、自定义色绕过映射（bgcolor/表格 Trend/PD/右轴 `#A855F7`）、背景+PD+无异常、可见范围、enabled 关→不绘制/按钮隐藏→开恢复、重开回显、恢复默认（清自定义/PD 关/OB·EQ·内部结构在/染色关）、取消不改、无异常）；**T23 23/23、T14 33/33、T21 32/32 复跑**；**T1–T23 866、T1–T22 843、T1–T24 885（=866+19；lead 完整回归 885/885，失败 0）**；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（29+13+48=**90 passed / 13.39s**）；chart 165、studio 381、**48 图**；新增 `pine_presets.py`、`pine_indicator_settings.py`，`verify_dist.py` SOURCE_REQUIRED 已加；`pine_full.py`/`chart.py`/`main_window.py`/`pine_drawings.py`/tests 更新。源码版重启验证：旧 SMC spec（无 input_values）自动套参考默认；窗口/表格/按钮/独立窗（802×1064、三标签）真实打开；真机截图 `_source_smc_defaults.webp`、`_source_settings_inputs/style/visibility.webp`；T24 截图 `_pine_settings_*`、`_pine_smc_defaults.png`、`_pine_smc_candle_colors.png` 等——**仅 lead 验证，不加入 48 图**。

### 3.28 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：性能 120fps / 回放进度条 / K 线高度最小 10%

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

### 3.29 v5.2 第 9 轮（2026-12-27；已并入 v5.2.1）：每次下单仓位 / 最大可用仓位% / API 订单模式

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

### 3.30 v5.2.1（2026-12-28 最终重建）：性能 / 画质 / CSV 缓存 + GPU 尝试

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

## 4. 系统架构

```mermaid
flowchart TB
    subgraph APP["TradingFlow.exe（单进程，默认不监听 HTTP）"]
        UI["原生界面 PySide6/Qt Widgets<br/>MainWindow · MarketChart · Watchlist · OrderPanel · DockTabs · Studio · BacktestTab · Dialogs"]
        BR["NativeBridge<br/>同进程直调 AppController + QThreadPool 异步"]
        CTL["AppController<br/>模式 / 方案 / 回测 / 安全闸门 / 用例编排"]
        LIVE["LiveEngine 后台线程<br/>market · strategy · protective"]
        BT["BacktestEngine<br/>无未来函数 · 风控 · 结果持久化"]
        FAC["FactorEngine + IndicatorService"]
        RISK["RiskManager"]
        EX["ExchangeRegistry<br/>paper(默认) · okx · 插件"]
        DS["DataSourceRegistry<br/>synthetic(默认) · jsonfile · sqlite · http · 插件"]
        STORE[("数据目录<br/>config / schemes / results / logs / plugins")]
    end
    OPT["仅 --no-open / --api：本地自动化 API<br/>/api/*（非产品 UI，无静态网页）"]
    OKX["OKX API v5<br/>仅 live.adapter=okx 时"]
    EXT["外部指标 / 远程数据源<br/>仅配置后"]

    UI --> BR
    BR --> CTL
    CTL --> LIVE
    CTL --> BT
    LIVE --> FAC
    LIVE --> RISK
    LIVE --> EX
    BT --> DS
    BT --> FAC
    BT --> RISK
    EX --> OKX
    FAC --> EXT
    DS --> EXT
    CTL --> STORE
    LIVE --> STORE
    BT --> STORE
    OPT -.-> CTL
```

- **原生 UI** → `NativeBridge`（同进程直调 `AppController`；耗时操作 `run_async` 放 `QThreadPool`，回调回 Qt 主线程）→ 服务/引擎层 → 存储；不再经过 HTTP/浏览器。
- 详细架构（启动序列、线程模型、实时深度图数据流、安全状态机、风控、订单生命周期、热加载、数据目录、API 同源校验）见 **[docs/01-architecture.md](docs/01-architecture.md)**。
- 模块与配置参考见 **[docs/02-modules.md](docs/02-modules.md)**；扩展协议见 **[docs/03-extension-interfaces.md](docs/03-extension-interfaces.md)**。

**默认组合**：`app.mode=live` + `live.adapter=paper` + `data_sources.active=synthetic` + `app.default_scheme=mean_reversion`。即“**默认 Paper + Synthetic**”：不访问真实资金或交易所；`mode=live` 只表示走交易引擎路径（而非纯回测模式）。切到 `backtest` 会停止实盘引擎、解除武装、关闭 auto，并禁止下单。

## 5. 快速开始

### 5.1 绿色版（推荐，解压即用）

1. 解压 `TradingFlow-1.0.0-win64-portable.zip` 到有写权限的短路径（如 `D:\TradingFlow-portable`；避免 `Program Files`）。目录含 `TradingFlow.exe`、`_internal\`、`docs\`、`examples\`、`config_template\`、`logs\`、顶层文档与 `.portable`。
2. **双击 `TradingFlow.exe`** → 直接弹出**原生窗口**（不打开浏览器、不监听端口）；首次启动在 `<解压目录>\TradingFlow-portable\data\` 创建配置/日志/回测结果，并自动跑一次当前方案（默认 `mean_reversion`）的 **seed 回测**。
3. 首次打开稍等片刻（等待种子回测完成；底部“回测报告”会出现指标卡/权益曲线，或“运行日志”显示 seed 回测完成）。也可在“回测报告”点“运行回测”手动重跑。
4. 关闭窗口即退出（`window.shutdown()` 会停止引擎/线程）；退出不会撤销 OKX 挂单/持仓。数据目录默认 `<app>\data`（`.portable` 标记）；整目录可复制迁移，升级替换程序文件保留 `data\`。

> 不要用 `--no-open` 启动来“看界面”：它是**无界面自动化 API 模式**（供脚本/测试），不弹窗口。产品界面只通过原生窗口提供。

### 5.2 安装版

- 双击 `TradingFlow-Setup-1.0.0-win64.exe`：每用户安装（无需管理员）；默认 `%LOCALAPPDATA%\Programs\TradingFlow`，可自定义；数据目录固定为 `%LOCALAPPDATA%\TradingFlow`（不是安装目录）。
- **安装/卸载在本构建环境 HKCU 受限，未完成验收**；请先在测试机/虚拟机验证。卸载保留用户数据目录。详见 [docs/07-packaging.md](docs/07-packaging.md) §6/§9。
- **v5.1 发行整理起加入 TakyTokoya Release Signing 自签名**（非受信任 CA 代码签名；SmartScreen/“未知发布者”提示不保证消除；主题/指纹/覆盖文件以 [CHANGELOG.md](CHANGELOG.md) 的“发行标识与签名”、[docs/RELEASE_SIGNATURE.md](docs/RELEASE_SIGNATURE.md) 与最终 release notes 为准）；请核对 SHA256（以 `release/SHA256SUMS.txt` 与 `release/RELEASE_NOTES-1.0.0.md` 为准）与来源后再运行。

### 5.3 源码运行（开发/构建）

```powershell
cd E:\Workcore\polaris-quant
.\.venv\Scripts\python.exe -m pip install -r requirements.txt   # 如 .venv 缺失/重建；含 PySide6==6.8.3
.\.venv\Scripts\python.exe main.py                              # 原生窗口；默认数据目录 var\
# 或：powershell -ExecutionPolicy Bypass -File scripts\dev.ps1

# 仅无界面自动化 API（供测试/脚本；不是产品 UI）：
.\.venv\Scripts\python.exe main.py --no-open --port 8765
# 其它参数：--api（同 --no-open）、--data-dir <dir>、--portable、--debug、--version
# 隐藏参数：--indicator-worker <script>（外部指标 worker 专用）
```

- 依赖：`PySide6==6.8.3`、`websockets==13.1`；构建/测试另需 `pyinstaller==6.11.1`、`pytest==8.3.4`、`Pillow==11.0.0`。详见 `requirements.txt`。
- 数据目录：绿色版 `<app>\data`；安装版 `%LOCALAPPDATA%\TradingFlow`；源码 `var\`；可用 `--data-dir` 覆盖（`--portable` 或 `.portable` 标记触发便携模式；`TRADINGFLOW_DATA_DIR` 环境变量也可覆盖）。
- 首次启动把随包模板（`_internal\config`；安装目录 `config_template\` 为方便查看的副本）**只补缺、不覆盖**地复制到 `<data_dir>\config`。日志在 `<data_dir>\logs`；顶层异常看 `fatal.log`。
- 完整上手（含界面、热键、深度图、下单、实盘闸门、故障排查）见 **[QUICKSTART.md](QUICKSTART.md)** 与 **[docs/04-ui-guide.md](docs/04-ui-guide.md)**；纯文本版见 **[使用说明.txt](使用说明.txt)**。

## 6. 界面截图

| 截图 | 内容 |
|---|---|
| ![主界面](docs/images/01-terminal.png) | **01-terminal**（v3）：原生主窗口总览——v3 指标/图例、dock 330、类型徽标、API 延迟角标、`全部标的 2,135` |
| ![深度图](docs/images/02-depth-chart.png) | **02-depth-chart**（v3）：K线→深度图（`D`），OKX 真实盘口 / Paper 模拟 / 回测合成来源标注 |
| ![因子工坊](docs/images/03-factor-studio.png) | **03-factor-studio**：方案库、因子定义、ALL/ANY 条件、JSON 源码、保存并回测 |
| ![回测报告](docs/images/04-backtest-report.png) | **04-backtest-report**（v3）：指标卡、权益曲线、交易明细、`AI 分析` 按钮 |
| ![下单确认](docs/images/05-order-confirm.png) | **05-order-confirm**：强制二次确认（方向/手数/价格/预估/环境/真实资金警示） |
| ![深度盘口](docs/images/06-orderbook.png) | **06-orderbook**（v3）：底部 16 档买卖盘 + 逐笔 + 来源标注 |
| ![收藏管理](docs/images/07-favorites.png) | **07-favorites**：收藏分组增删改、星标、归属 |
| ![回测模式](docs/images/08-backtest-mode.png) | **08-backtest-mode**（v3）：回测模式、下单禁用/提示、延迟角标 `回测 · 离线`、新图表 |
| ![设置](docs/images/09-settings.png) | **09-settings**（v3）：8 页设置（交易所 API / 智能体 API；图表说明含指标） |
| ![全部标的](docs/images/10-symbol-browser.png) | **10-symbol-browser**：全部标的 2,135（搜索/类型筛选/可交易状态/查看 K 线） |
| ![交易所 API 设置](docs/images/11-settings-exchange.png) | **11-settings-exchange**：设置→交易所 API（Paper/OKX、demo/live、掩码凭证、测试连接） |
| ![智能体 API 设置](docs/images/12-settings-ai.png) | **12-settings-ai**：设置→智能体 API（Base URL / Model / API Key / 超时 / 温度） |
| ![AI 分析](docs/images/13-ai-analysis.png) | **13-ai-analysis**：`AI 回测分析报告`（模型/耗时/合成演示徽标、Markdown、复制/保存） |
| ![独立回测窗口](docs/images/14-popout-backtest.png) | **14-popout-backtest**：回测报告独立窗口（1360×880） |
| ![指标设置](docs/images/15-indicators-settings.png) | **15-indicators-settings**：`指标设置` 弹窗（MA/EMA/BOLL、副图指标与参数、价格范围） |
| ![指标图表](docs/images/16-indicators-chart.png) | **16-indicators-chart**：MACD 副图 + 指标图例（悬停 OHLC / MA；含 `未完成 · 形成中` 示例） |
| ![未完成 K 线悬停](docs/images/17-hover-incomplete-ohlc.png) | **17-hover-incomplete-ohlc**：悬停未完成 K 线——左上无“收”字段 + `未完成 · 形成中` 徽标 |
| ![AI 优化](docs/images/18-ai-optimize.png) | **18-ai-optimize**（v4）：`AI 优化方案` 提案——摘要、变更表（原值→新值/理由）、warnings；**演示 mock 提案已标注（非真实 AI 模型输出）** |
| ![图形化关联](docs/images/19-graphical-editor.png) | **19-graphical-editor**（v4）：`图形化关联` Tab——因子节点、ALL 组、条件叶、信号根 + 连线 + Inspector |
| ![图形化关联嵌套](docs/images/20-graphical-editor-nested.png) | **20-graphical-editor-nested**（v4）：嵌套 `ALL → ANY → NOT` 编辑态/图谱同步（草稿未保存提示；结构化编辑能力） |
| ![AI 自定义指标对话框](docs/images/21-ai-indicator-dialog.png) | **21-ai-indicator-dialog**（v4）：`AI 自定义指标` 对话框——已添加列表、示例、描述输入、`AI 生成`/`本地演示生成（非 AI）`、未配置 AI 提示；演示图含本地演示标注 |
| ![AI 自定义指标预览](docs/images/22-ai-indicator-preview.png) | **22-ai-indicator-preview**（v4）：生成预览（名称/主图或副图/公式/来源/警告）；本地演示已标 `本地演示生成（非真实 AI 模型）` |
| ![自定义指标图表](docs/images/23-custom-indicator-chart.png) | **23-custom-indicator-chart**（v4）：主图 AI 自定义 overlay（EMA9 示例）+ 自定义 RSI 副图（`AI 自定义` 图例 / `AI 指标 · 我的 RSI` header） |
| ![杠杆 UI](docs/images/24-leverage-ticket.png) | **24-leverage-ticket**（v4）：OKX 实际杠杆/最大杠杆 UI——账户区 `杠杆 3×`、下单票 `杠杆 3× · 最大 100×`、保证金按实际杠杆预估（实际杠杆以 OKX 为准） |
| ![标的浏览器最大杠杆](docs/images/25-symbol-browser-leverage.png) | **25-symbol-browser-leverage**（v4）：全部标的浏览器 `最大杠杆` 列（BTC 100×；OKX 公共目录数据） |
| ![AI 生成因子](docs/images/26-ai-factor-dialog.png) | **26-ai-factor-dialog**（v4.1）：`AI 生成因子` 对话框（920×960）——描述/3 示例、生成结果 rationale+warnings+公式预览、公式因子表单；**图中为 mock 演示结果（已标注非真实模型调用）** |
| ![公式因子编辑](docs/images/27-ai-factor-formula-mode.png) | **27-ai-factor-formula-mode**（v4.1）：formula 因子编辑模式——`自定义公式（DSL）` 类型、公式 DSL 校验/说明、可手改后确定（演示 mock 已标注） |
| ![公式因子图形关联](docs/images/28-ai-factor-graph.png) | **28-ai-factor-graph**（v4.1）：`图形化关联` 中的 `动能差` formula 因子节点 + 信号引用（`ai_momentum_diff <= 0.08`）+ Inspector 显示 `自定义公式 · 来源：AI 生成` |
| ![杠杆悬浮选择](docs/images/29-leverage-popup.png) | **29-leverage-popup**（v4.1）：点击下单票 `杠杆 3× · 最大 100×` → `选择杠杆 · BTC/USDT` 弹层——当前/最大/来源、快捷倍数、自定义整数、cross 多空同时生效说明（演示用 OKX snapshot UI） |
| ![杠杆权限错误](docs/images/30-leverage-popup-error.png) | **30-leverage-popup-error**（v4.1）：只读/无交易权限 Key 时弹层内联红色错误（需交易权限 API Key → 设置→交易所 API），弹层保留可重试；演示/模拟错误，**真实 set-leverage 未执行** |
| ![因子库](docs/images/31-factor-library.png) | **31-factor-library**（v4.2）：因子工坊第 5 Tab `因子库`——搜索/`保存当前方案全部因子到库`/列表（内置 `lib_ema_trend`、`lib_rsi9`、AI 生成 `ai_momentum_diff`：`自定义公式`+`AI 生成`+`已在当前方案`）/`添加到当前方案`/编辑/删除；**测试夹具截图**（库数据为测试夹具） |
| ![因子关联弹窗](docs/images/32-graph-relation-popup.png) | **32-graph-relation-popup**（v4.2）：图形化关联多选 2 因子（RSI(7)、布林 %B(20,2)）后右键 → `设置因子关联` 悬浮窗：6 种比较（上穿/下穿/>/≥/</≤）+ `同时满足 (AND)` + `任一满足 (OR)` + 取消；Inspector 显示已选与顺序；**测试夹具截图** |
| ![因子关联结果](docs/images/33-graph-relation-result.png) | **33-graph-relation-result**（v4.2）：应用关系后的叶节点/连线/信号更新——`RSI(7) 上穿 布林 %B(20,2)` 追加到 `多头入场`，3 条件 ALL、右值因子连线；**测试夹具截图** |
| ![回测范围](docs/images/34-backtest-range.png) | **34-backtest-range**（v4.2）：回测报告头 `回测范围 [最近 7 天]`、`K线数量 [672 根]`、`默认`、预计区间提示；当前结果 672 根/`区间 12-19 19:00 → 12-26 19:15`；顶栏可见 `倒放`；**真实 MainWindow 合成数据/Paper 夹具** |
| ![K 线倒放](docs/images/35-chart-replay.png) | **35-chart-replay**（v4.2 时点截图：当时控制条为底部浮层；v5.2 已移图表头部）：倒放中 420/600 根——HUD `倒放中 · 回溯 420 / 600 根` + 控制条 暂停/上一步/下一步/1×/2×/4×/退出倒放 + 状态时间；价格轴自适应；**chart 测试夹具** |
| ![回测倒放标记](docs/images/36-chart-replay-backtest.png) | **36-chart-replay-backtest**（v4.2）：回测模式 + 倒放 cutoff 547/600——仅显示已发生 B/S 标记 3/6；`已暂停 · 547 / 600 根 · 12-26 05:30`；退出恢复 6/6；**chart 测试夹具** |
| ![回测同步实盘](docs/images/37-backtest-live-sync.png) | **37-backtest-live-sync**（v4.3）：回测模式 + OKX 实盘同步——顶栏 `回测模式 · OKX 实盘同步`、报告 `回测数据源：OKX 实盘行情（同步实盘）[● 同步实盘]`、`数据源 OKX 实盘行情（同步实盘）`、无合成徽标；真实 OKX 公共行情 200 根/15m、39 笔；**真实 OKX 公共行情夹具（未下单）** |
| ![全部历史](docs/images/38-all-history.png) | **38-all-history**（v4.3）：全部历史已加载——图内右上 `全部历史 · 5000 根 · 起点 2026-11-04` badge（5000 根测试夹具/Fake）；默认仍最新窗口，可拖拽回看；**chart 测试夹具** |
| ![全部历史加载中](docs/images/39-all-history-loading.png) | **39-all-history-loading**（v4.3）：加载中——旧图保留 + 黄色 badge `全部历史加载中… 首次读取 OKX 全量历史可能需数分钟`；**chart 测试夹具** |
| ![全部历史倒放](docs/images/40-all-history-replay.png) | **40-all-history-replay**（v4.3）：全部历史 + 倒放同屏——5000→4200 根、badge 保持 `全部历史 · 5000 根 · 起点 2026-11-04`、HUD `倒放中 · 回溯 4200 / 5000 根`、控制条（v4.3 时点截图：当时为底部浮层；v5.2 已移头部）；**chart 测试夹具** |
| ![回测16000根](docs/images/41-backtest-16000.png) | **41-backtest-16000**（v4.4）：`K线数量 16000 根`、回测数据源 OKX 实盘同步、报告 `区间 … · 16000 根`、真实 OKX 结果（4 标的 16k 回测夹具；1536×864） |
| ![年化收益与多空盈利](docs/images/42-annualized-return.png) | **42-annualized-return**（v4.6）：回测报告 12 张指标卡——新增 `年化收益 +2.07%`（sub `按 365 天/年 · 近 1500 天`）、`多仓盈利 +4,340.86`（多单 28 笔·胜率 53.57%）、`空仓盈利 +4,456.09`（空头持仓 30 笔·胜率 53.33%）；真实 OKX 9000×4h、BTC+XAU、58 笔、+8.7969%（1536×864） |
| ![社区指标库](docs/images/43-community-indicators.png) | **43-community-indicators**（v5.0）：社区指标库 Tab——23 条（16 Pine + 7 JSON）/分类/搜索/详情/代码预览/`加入图表`/`复制代码`；SuperTrend 等 |
| ![Pine SuperTrend](docs/images/44-pine-supertrend.png) | **44-pine-supertrend**（v5.0）：Pine v6 子集 SuperTrend ATR（显式 ATR bands/trend）主图叠加效果 |
| ![Pine/JSON 编辑器](docs/images/45-indicator-editor.png) | **45-indicator-editor**（v5.0）：Pine / JSON 编辑器 Tab——模板、校验、从文件导入、批量 JSON、加入图表 |
| ![因子公式编辑页](docs/images/46-factor-formula-editor.png) | **46-factor-formula-editor**（v5.1 重拍，170,706B/23:40:55）：因子工坊 `因子公式` Tab——QSplitter 分栏、名称/分类/说明两行、12 运算符卡、函数 6 列、12 社区卡全可见、比较公式+真实 OKX 预览、`保存并添加为因子`、公式库 3 条 |
| ![因子公式库](docs/images/47-factor-formula-library.png) | **47-factor-formula-library**（v5.1 重拍，172,401B/23:40:56）：因子公式库——加入方案成功提示、预览保留、4 因子、3 条公式、载入/加入当前方案/复制/删除；与旧因子库独立 |
| ![因子编辑联动](docs/images/48-factor-edit-link.png) | **48-factor-edit-link**（v5.1，84,976B/23:40:59）：添加/编辑因子弹窗公式模式（8 个 K 线原始数据按钮/24 项社区下拉/`保存到公式库`/`在因子公式页中打开…`/`从公式库载入…`/比较语义提示）↔ 公式页 `保存并添加为因子`/`更新当前因子`（880×860 原生弹窗） |

> 截图为**演示环境**（Paper + Synthetic + 默认方案；11 用 dummy 凭证；v4 演示/AI mock 图按实际标注）画面；由维护者放入 `docs/images/`（**48 张**：v2 新增 10–14、v3 新增 15–17、v4 新增 18–25、v4.1 26–30、v4.2 31–36、v4.3 37–40、v4.4 41、v4.5 无新图、v4.6 42、**v5.0 43–47、v5.1 48**；01/02/04/06/08/09 为 v3 新版）。说明与清单见 [docs/images/README.md](docs/images/README.md)。截图不构成投资建议，也不代表 OKX 私有交易/实盘已验收；若某图暂时缺失，请以实际界面为准。

**最快上手**：默认 Paper + Synthetic → 左侧选标的（或 `全部标的 2,135` → 搜索/筛选 → 双击激活）→ 绘图区滚轮缩放时间（`Shift`+滚轮调蜡烛宽度；**右侧价格轴上滚轮调 K 线高度**）→ 拖拽平移（默认 `price_range_mode=locked`，横向拖动不改 K 线高度）→ 悬停看 OHLC/指标图例（未完成 K 线无收盘价）→ `⚙ 指标` 调 MA/EMA/BOLL + 副图 MACD/RSI/KDJ/ATR → 双击/`R` 重置 → `D` 看深度图 → 顶部“实盘总开关”输入短语 `ARM LIVE TRADING`（**仅模拟盘**）→ 用最小手数体验买入开多/平多/撤单 → `G` 打开策略工坊 → 回测报告点 `AI 分析`（需先在 `S` 设置→智能体 API 配 key）→ 拖 7px 分隔条 / 点 `⧉ 独立窗口` → `F5` 刷新 → `S` 设置（8 页，含 交易所 API）→ `F1` 帮助。热键以 `ui.hotkeys` 当前配置为准：`R` 重置视图、`F5` 刷新、`G` 策略工坊、`D` 深度图、`S` 设置、`F1` 帮助、`F2` 将K线工作区临时提升到独立无边框全屏窗口（主窗口不全屏）；工作区全屏下 `←/→` 移动 K 线时间轴（长按 120ms/根）。

## 7. 默认配置与安全默认值

| 文件 | 默认/关键值（详见 02 §9 与配置本体） |
|---|---|
| `config/app.json` | `host=127.0.0.1`、`port=8765`（**仅 `--no-open/--api` API 模式使用**）、`mode=live`、`window`（初始窗口取 `window.width/height`，默认 1536×900；主窗最小 1180×720）、`log_level=INFO`、`log_max_bytes=4194304`、`log_backup_count=2`、`default_scheme=mean_reversion`、`auto_run_first_backtest=true`。旧 `browser*`/`open_ui_on_start`/`idle_exit_seconds` 键已删除 |
| `config/live.json` | `adapter=paper`；Paper：初始 100000 USDT、杠杆 5×、taker 0.0005、maker 0.0002、`time_scale=12`、`tick_interval_ms=250`、滑点 0.8bps、点差 1.6bps、warmup 120；策略：`auto_trading_default=false`、`poll_interval_ms=500`、`signal_order_lots=1.0`（旧兼容；风控页「每次下单手数」保存同步回写；旧配置无 `order_size_lots` 时自动开仓回退）、`allow_reversal=true`；安全：`confirm_phrase=ARM LIVE TRADING`、`real_money_env_var=TRADINGFLOW_LIVE_CONFIRM`、`real_money_env_value=YES`、`always_disarm_on_start=true` |
| `config/risk.json` | 单笔 30000、持仓 60000、最小名义 5、最大回撤 18%、止损 2%、止盈 3%、连续亏损 7 笔、每分钟 30 单、限价偏离 1.5%、冷却 300s |
| `config/backtest.json` | 初始 100000、费率 0.0005、滑点 2bps、仓位 25%、杠杆 5×、600 根、默认 15m、`source=null`、`max_equity_points=400`、可选 `history_cache_ttl_sec`（缺省 300；0 关闭；最多 32 条） |
| `config/exchanges.json` | `default=paper`；OKX：`environment=demo`（默认模拟盘）、`td_mode=cross`、**`pos_mode=auto`**（连接后按账户 `posMode` 自动适配 `net` / `long_short`；旧显式值不一致也以账户为准并记 warning）、**`proxy=auto`**（`auto`/`direct`/`http://host:port`；`direct`/`off` 强制直连；不支持 SOCKS5）、`api_region=global|us|eea`、`region_endpoints`、`use_websocket=false`、`timeout_sec=10`、`recv_window_ms=30000`（硬上限 30000）、`network_transport.rate_limit_enabled=true` 时公共/私有请求统一令牌桶（回退见 §16） |
| `config/data_sources.json` | `active=synthetic`；synthetic seed=20261224、bars=600；jsonfile/sqlite/http 可切换（详见 03） |
| `config/ui.json` | `theme`（MT5 Light 色板/字体）、`layout`（面板开合/宽度/**dock 高度 330**/默认标签）、`chart`（15m、420 根、连续缩放 + **价格轴 Y 缩放 `price_zoom`** + **v3：`price_range_mode=locked`、MA/EMA/BOLL、副图 `sub_indicator=macd` 及各指标参数**、**v4：`custom_indicators=[]`**、成交量/量叠/顶栏折叠/绘图工具栏折叠/OHLC吸附/工作区全屏提醒/网格/标记）、`depth`（50 档、800ms、16 档盘口、30 笔逐笔、配色）、`order`（默认市价/1 手/快捷手数/强制确认）、`hotkeys`（`R/F5/G/D/S/F1/F2`，`toggle_fullscreen=F2`）、`toast_duration_ms` |
| `config/favorites.json` | 分组 `groups:[{id,name}]`、`items:{symbol: group_id}`；默认 3 组、5 个收藏 |
| `config/symbols.json` | 6 个永续标的：BTC/ETH/SOL/XRP/DOGE/ADA-USDT-SWAP（`contract_size`、精度、手数、参考价等） |
| `config/instruments.json` | **v2 全量标的目录**（`tradingflow.instruments.v1`；OKX 公共产品快照 `captured_at=2026-12-25`）：2,135 个（SPOT 1,260 / SWAP 573 / FUTURES 302，558 个 USDT 线性永续 `tradable=true`）；字段含类型/精度/合约面值/交易状态/参考价等；只读，无密钥 |
| `config/indicators.json` | `external` 含 `smart_money_pulse`（python_worker，`examples/indicators/smart_money_pulse.py`） |
| `<data_dir>/config/secrets.local.json` | 仅当在 设置→交易所 API 保存时创建：`okx_demo` / `okx_live` 段（api_key/api_secret/passphrase）；gitignore、不进源码/发布包、不回显/不写日志；环境变量优先 |
| `<data_dir>/config/ai.local.json` | 仅当在 设置→智能体 API 保存时创建：`base_url/model/api_key/timeout_sec/temperature`；`TRADINGFLOW_AI_API_KEY/BASE_URL/MODEL` 可覆盖；gitignore、不进源码/发布包 |

**安全默认值**：`mode=live` 但 `adapter=paper` + `synthetic`（不触真实资金/交易所）；启动时 `armed=false`、`auto_trading=false`；回测模式禁止下单；开仓需 armed，平仓未武装允许但需 `confirm:true`；真实资金（OKX `environment=live`）额外需 `TRADINGFLOW_LIVE_CONFIRM=YES`；每笔手动下单强制二次确认（不可在设置中关闭）；切模式/重启后总开关恒为关闭；风控熔断后只允许平仓/止损。**这些是软件层保护，不等于资金安全或收益保证。**

## 8. 目录结构

```
polaris-quant/
├─ main.py                    # 入口：--indicator-worker 早退；其余转发 tradingflow.app.main
├─ tradingflow/
│  ├─ app.py                  # 参数解析、装配、原生窗口 / API 模式分发、fatal 处理
│  ├─ paths.py                # 数据目录/模板/插件解析；首启补缺模板
│  ├─ config.py / logging.py  # 配置热重载、JSONL 日志
│  ├─ indicators/ factors/    # 指标服务（内置+外部）、因子引擎/方案仓库、v4.2 factors/library.py（本地因子库）
│  ├─ datasources/ adapters/  # K线数据源（v4.3 datasources/okx_source.py 公共行情）、Paper/OKX 适配器与插件注册表
│  ├─ risk/ backtest/ live/   # 风控、回测、实盘引擎（depth.py 仅合成兜底）
│  ├─ services/               # controller.py（AppController）、instrument_catalog.py（2,135 目录）、
│  │                          #   exchange_settings.py（凭证/切换/测试）、ai_analysis.py（AI 回测分析）、ai_studio.py（v4 AI 指标/优化）
│  ├─ api/server.py           # 可选自动化 HTTP API（无静态网页）
│  └─ native/                 # 原生 UI：theme / bridge / chart / main_window / watchlist / symbol_browser /
│                             #   order_panel / dock_tabs / card_windows / dialogs / indicator_dialog /
│                             #   studio / studio_graph / studio_ai / ai_indicator_dialog / backtest_view / widgets
│  ├─ indicators/custom_formula.py  # v4 安全自定义指标公式 DSL（白名单 AST 本地求值）
├─ config/                    # 配置模板（首次启动复制到数据目录；不覆盖）；含 instruments.json（2,135 目录）
├─ config_template/           # 发布包中模板查看副本（构建时生成；源码仓库无此目录）
├─ docs/                      # 01–07 文档 + images/（README + 01..41 截图；v4 新增 18–25、v4.1 26–30、v4.2 31–36、v4.3 37–40、v4.4 41）
├─ examples/                  # 示例指标/插件/方案/凭证占位（不会自动加载）
├─ assets/                    # 图标/品牌资源
├─ packaging/                 # tradingflow.spec、TradingFlow.iss、LICENSE、version_info、中文 .isl
├─ scripts/                   # 构建/校验/冒烟/安装测试/开发/清理/图标生成/源码包（build_source_zip.py）
├─ tests/                     # pytest 离线测试（不联网、临时目录、随机端口）
├─ release/                   # 构建产物（便携 zip / 安装包 / 源码包 / SHA256SUMS / RELEASE_NOTES；以实际为准）
├─ QUICKSTART.md / 使用说明.txt / RISK_DISCLOSURE.md
└─ .venv/ .tools/ (本机构建夹具；不随包)
```

运行期数据目录（`<data_dir>`）见 [docs/01-architecture.md §8](docs/01-architecture.md#8-数据目录与持久化) 与 [docs/02-modules.md](docs/02-modules.md)。

## 9. 测试与验证状态

**离线测试（不联网、不使用真实凭证；临时目录/随机端口/本地 mock）**

| 测试 | 覆盖 | 本轮状态 |
|---|---|---|
| `tests/test_extensions.py` | 外部指标 worker/command/http、四类内置数据源、数据源/适配器插件热加载、配置热重载 | **19 passed**（本轮实测） |
| `tests/test_api.py` | 真实 HTTP（仅 `--no-open/--api` 自动化模式）：bootstrap/snapshot/klines/orderbook/sparklines/schemes/backtest/logs/favorites/ui；安全闸门、Paper 开平/撤单、模式切换、错误 JSON、不泄漏密钥；旧 orderflow/desktop/web 用例已移除 | **19 passed** |
| `tests/test_native_core.py` | 原生版核心回归：MT5 Light 主题与旧 Web/足迹文件已移除、CLI 默认原生/`--no-open` 仅 API、`NativeBridge` 快照/盘口/日志、方案校验/回测/UI 更新、安全闸门真实性、`run_async` 回主线程与错误回报 | **新增 7 项** |
| `tests/test_v2_backend.py` | **v2 后端**：目录 2,135 / 可交易 558、混合品种、非交易标的 `INSTRUMENT_NOT_TRADABLE`、激活持久化（`runtime_state.activated_symbols`，重启恢复）、favorites 接受目录标的；交易所设置保存/掩码/测试连接（loopback mock）；AI 分析 prompt/mock 成功/401/超时/未配置；延迟字段（Paper/回测/未连接/OKX）；确认短语/安全闸门回归 | **新增 12 项** |
| **v3 图表**（无新增 pytest） | 本地指标计算（MA/EMA/BOLL/MACD/RSI/KDJ/ATR）、`price_range_mode=locked/all/visible` 语义、悬停 OHLC/未完成 K 线判定、`指标设置` 校验/保存/即时重绘 | 由 `.tools` 交互自测覆盖（v3 时点 pytest 244） |
| `tests/test_okx.py`（v3.1 扩至 58）+ `tests/test_hedge_engine.py`（新增 13） | OKX 离线（签名/payload/映射/错误码/WS 降级）+ **hedge**：`pos_mode=auto` 自动识别、long_short 全 `posSide` wire/无 `reduceOnly`、`position_side` 方向校验、两腿 positions；引擎：手动多空并存/只平对应腿/gross 风控/策略与保护按 `(symbol, side)`/net 不变 | **58 + 13 passed** |
| `tests/test_transport_proxy.py`（v3.2 新增 9） | 代理：无代理→直连、显式/环境/`NO_PROXY`、本机 `CONNECT` 探测、长连接复用、**POST 不重试**、代理口令脱敏；**v3.2b：并发线程安全（多线程 GET 全成功）、跨线程共享池复用** | **9 passed** |
| `tests/test_ai_studio.py`（v4 39 → **v4.1 46**） | **安全自定义公式 DSL**（白名单/拒绝恶意表达式/数值 MA/EMA/RSI/ATR/BOLL/ref、除零与坏数据）；AI 自定义指标生成（mock 成功/修复重试/未配置/非 JSON/错误映射/本地演示关键词）；AI 因子优化（proposal/changes/warnings 校验、id 保留、未知指标/因子/op 拒绝、不保存、本地演示确定性/兜底）；**v4.1：AI 生成 formula 因子**（mock 成功/重试/未配置/错误映射/本地演示/ID 去重/无 chat 无 key 泄漏）与 **AI 优化兼容 formula 因子** | **46 passed** |
| `tests/test_formula_factor.py`（v4.1 新增 6） | `kind:"formula"` 因子形状/推断、校验错误、`evaluate_formula_expr` 与自定义指标一致、formula+内置混合计算、不触碰 `IndicatorService`、formula 因子回测端到端 | **6 passed** |
| `tests/test_leverage_sync.py`（v4 17 → **v4.1 28**） | `get_leverages` 映射/缓存/失败保留/并发/`max_leverage`；engine `leverage_map`/TTL/按方向杠杆/策略/保护/Paper 不变；**v4.1：`set_leverage`** payload（cross 单请求、isolated+long_short 两请求、net）、非法/未知/非 SWAP 拒绝、认证/只读错误映射、`set_symbol_leverage` 成功更新/失败保留/日志/权限语义 | **28 passed** |
| `tests/test_factor_library.py`（v4.2 新增 12） | 空库首存/重载/Unicode、formula/builtin/external 元数据与安全子集、upsert 保留时间戳/自动 id、非法 id/字段拒绝、formula 校验/warmup 边界、引擎探针、删除幂等、损坏文件备份与可读错误、写失败回滚、单条≤4096B/500 条上限、并发保存、未知字段清洗 | **12 passed** |
| `tests/test_okx_datasource.py`（v4.3 新增 21；v4.4 +1 = 22） | 内置注册/源列表；OKX `okx` 数据源（公共 transport 注入）；历史已收盘/实时语义；`limit="all"` 映射/`300000` 上限；`ctVal` 成交量与回退；配置优先级/端点回退；错误映射/参数校验/close 幂等/不泄密；`get_history_klines` 分页 2500 根/limit/max_bars/cancel/progress/错误；小 limit 保持旧 `get_klines`；回测 source 显示名；**v4.4：16000 根并行规模（阈值 8000）** | **22 passed** |
| `tests/test_backtest_live_sync.py`（v4.3 新增 7；v4.4 +1、v4.5 +1 = 9） | OKX live adapter 自动同步默认；非 OKX 回退 active source；回测图 K 线路由 OKX；回测用 OKX 同步与 result 元数据；全部历史路由/缓存；live OKX 全量用 adapter history；非 OKX all 上限；**v4.4：16000 根回测（bars=16000）**；**v4.5：回测行情缓存复用（同范围再次回测跳过网络）** | **9 passed** |
| `tests/test_logging_buffer.py`（v4.5 新增 4） | `StructuredLogger` 缓冲：`query()` 前刷新、`close()` 刷小缓冲、轮转、并发写不丢不坏；日志格式/内容不变、flush/close 幂等 | **4 passed** |
| `tests/test_core.py`、`test_paper.py`、`test_backtest.py`、`test_risk.py` + 上述 OKX 测试 | 指标/因子/方案/数据源；Paper 模拟所；回测无未来函数/风控；风控规则；OKX | 合计 **194**（54+58+36+15+31）＋ hedge 13＋ proxy 7 |
| **v5.3 策略实验室** | 寻优/前向/组合/回放/AI 自动对照/API/Pine 安全/解耦 | 策略 204、回测兼容 41、UI helper/native+AI 127、安全/Pine 150 |
| **v5.5 TradingFlow** | 更名/Logo/Pine V5.5/绘图工具/多图多屏/响应式/**源码解耦（第二轮）** | Pine 199、绘图/网格/生命周期 132、响应式 69（功能阶段）；16 核心文件 -40.3%，34 新模块 |
| **全量** | `.venv\Scripts\python.exe -m pytest -q`（离线，不联网/不用真实凭证） | **v5.5 第二轮解耦后：1,276 passed / 155.06s，0 失败**（拆分前 983）；新增拆分回归 15 文件 293 项；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**（此前与 pytest 并发时曾 914/915，T18 单跑 104/104 后重跑通过）；详见 §18.1 |
| 扩展点结论 | **`tests/test_extensions.py` 实测 19/19 passed**；原生改造未改扩展点代码；最终以发布前全量测试为准 | 通过 |
| 原生交互自测（脚本，非 pytest） | `.tools/native/chart`：**v7 Pine/内置副图 165/165** + 旧 v6 all-history 90/90 + 旧 v5 153/153 + 旧 v4 130/130 + v3 197/197 + run 206/206 + edge 100/100 + QA14 14/14 + QA17 17/17 + static 217；studio：**v5 225/225** + v4.2 316/316 + v4.1 242/242 + v4 413/413 + legacy v1 166 + v2 71（真实 AppController 集成 probe EXIT 0）；**native shell：T1–T20 788/788 PASS**（T1 63、T16 62、T18 98、T19 36、T20 35；T18 88→98 +10、T20 35；T1–T19 基线 743；v3 419 回归全过） | 另计（不纳入 `pytest -q`） |
| 打包/冒烟/安装 | 见 [docs/07-packaging.md](docs/07-packaging.md) §8–§11：`build_all.ps1`（pytest → portable/安装源/zip → Inno → 源码包 → **verify 4 目标** → SHA256）；**安装/卸载未验收**（HKCU 错误 5；`test_installer` 79 PASS / 1 FAIL 为上一轮结果；innounp 解包载荷 + 冒烟通过） | **v3 最终构建/verify/smoke 结果与精确大小、SHA256 以 `release/RELEASE_NOTES-1.0.0.md` 与 `release/SHA256SUMS.txt` 为准** |

```powershell
cd E:\Workcore\polaris-quant
.\.venv\Scripts\python.exe -m pytest -q                              # 全部离线测试
.\.venv\Scripts\python.exe -m pytest -q tests\test_extensions.py    # 19 passed
.\.venv\Scripts\python.exe -m pytest -q tests\test_okx.py           # OKX 离线（不联网）
```

**明确未验收 / 未验证**

- **OKX 私有认证/真实账户/demo 交易/真实资金下单**：v3.2 真实 live **只读**认证已实测（自动代理、真实 long_short 账户自动识别、只读余额/持仓；**未下单**）；**demo 私有交易、真实资金下单未验收**；`tests/test_okx.py` 是离线测试；`test_exchange_connection` 仅 loopback mock 验证签名/demo header/错误映射；Paper 测试连接已实测。**OKX 公共只读行情已实测**（2,135 目录；SWAP/SPOT/FUTURES 的 ticker / K线 / 盘口 / 逐笔，公共接口无需凭证；当前网络较慢，延迟可能秒级）。真实交易前请按 [docs/05-add-exchange.md](docs/05-add-exchange.md) §4 的“只读 → 模拟盘 → 极小资金”逐级验证。
- **AI 真实模型调用**：部分路径已用用户/lead 自配的真实 OpenAI 兼容服务验证成功（AI 自定义指标 SMC 结构区块、回测 AI 分析、AI 生成 formula 因子 `量价动量比` 并通过引擎校验/计算）；**AI 优化真实模型已实测通过**（mean_reversion，3.7s，2 changes，`validate_scheme=[]`；mock/本地演示亦验证）；未配置时不发请求并指引到 设置→智能体 API。真实模型输出质量因模型而异，费用/隐私合规需你自行评估；AI 分析不构成投资建议。
- **AI 分析 / 智能体 API 凭证**：key 存 `<data_dir>\config\ai.local.json`（或 `TRADINGFLOW_AI_API_KEY` 等环境变量）；本机保存的 key 为明文文件（仅你本机，权限受限），请勿分享/提交/打包；第三方模型服务会收到回测统计摘要，请确认数据合规。
- **安装/卸载**：本环境 HKCU 受限（`RegCreateKeyEx` 错误 5 拒绝访问 → 安装退出码 4 自动回滚；`test_installer.ps1` 最终 79 PASS / 1 FAIL，仅“安装退出码为 0”失败），未完成“静默安装→运行→卸载→数据保留”全流程；**安装包载荷（innounp 解包）+ 原生/API 冒烟 + 默认数据目录重定向已通过**，但安装/卸载/数据保留未验收。安装包请先在测试机验证；绿色版不依赖安装流程。
- **原生窗口视觉/交互**：由维护者在交互桌面人工验证（`scripts/smoke_test_dist.py` 含原生窗口启动/关闭检查；无桌面可 `--skip-native`）。
- **v3 图表指标**：MA/EMA/BOLL/MACD/RSI/KDJ/ATR 全部为本地计算、公式固定（见 §3.5），仅用于图表显示/研究参考，**不参与策略信号、因子工坊或回测引擎**，不构成投资建议；不同软件（TA-Lib/TradingView 等）在 EMA 种子、MACD 柱（本实现不乘 2）、KDJ 平滑、ATR 初始化等细节上可能不同。未完成 K 线 OHLC 随行情变化、指标值可能重绘；数据不足显示 `—`；价格范围锁定只影响显示（不改数据/回测）。
- **发布哈希/大小**：当前 `release/` 仍为旧签名产物，以 `release/SHA256SUMS.txt` 与 `release/RELEASE_NOTES-1.0.0.md` 为准；V5.5 未打包，不声明新哈希/新大小。
- **回测/合成/Paper 结果**：仅演示，不代表真实收益。

## 10. 构建与发布

> **V5.5 未打包**：以下命令与产物名仅用于未来构建；当前用户要求最终打包等待指令，不要执行构建/签名/写 SHA256。当前 `release/` 旧签名产物保持不变。

```powershell
cd E:\Workcore\polaris-quant
# 一键：pytest → PySide6 PyInstaller onedir → 绿色版/安装源/zip → Inno → 源码包 → verify(4) → SHA256
powershell -ExecutionPolicy Bypass -File scripts\build_all.ps1
powershell -ExecutionPolicy Bypass -File scripts\build_all.ps1 -SkipInstaller   # 无 Inno 时
# 构建后：
powershell -ExecutionPolicy Bypass -File scripts\smoke_test_dist.ps1
.\.venv\Scripts\python.exe scripts\verify_dist.py
```

- 交付物（未来构建，当前未生成）：`release\TradingFlow-1.0.0-win64-portable.zip`、`release\TradingFlow-Setup-1.0.0-win64.exe`、`release\TradingFlow-1.0.0-source.zip`、`release\TradingFlow-portable\`、`release\TradingFlow-installer-src\`、`release\TradingFlow-portable\TradingFlow.exe`、`release\SHA256SUMS.txt`、`release\RELEASE_NOTES-1.0.0.md`。**新产物大小/SHA256 待未来打包后生成；旧 release 哈希不适用于新产物。**
- 原生版打包要点：PySide6 6.8.3 / Qt 运行库与 `platforms\qwindows.dll` 必须被收集；排除 WebEngine/Quick/QML/3D/Charts 等未用 Addon 与 tkinter/numpy/Pillow 等；无 `web/` 资源；排除密钥/测试/日志/var/data；`console=False`；`verify_dist.py` 校验。
- **体积**：PySide6/Qt 运行时使绿色包显著增大；已剔除未用 Qt Addons 与非中文翻译。具体字节数待未来构建后以实际产物与 SHA256SUMS 为准，本文不预写新大小。
- **SHA 校验**：以 `release/SHA256SUMS.txt` 为准（构建脚本会写入 zip / Setup / exe / 源码包的 SHA256）。`Get-FileHash -Algorithm SHA256 <file>` 对照；哈希不一致请勿运行。
- 完整构建、Inno、排除清单、冒烟、安装测试、常见错误（Qt platform plugin/DLL/PySide6/杀软/HKCU）见 **[docs/07-packaging.md](docs/07-packaging.md)**。
- **安装/卸载验收未完成**：本环境 HKCU 被拒（错误 5）；安装包载荷已解包冒烟，但安装/卸载/数据保留未验收；详见 07 §9/§11。

## 11. 配置 OKX（只读 → 模拟盘 → 实盘）

> **强烈建议先只读、再模拟盘（demo）、最后才考虑极小资金实盘。** OKX 公共只读行情已实测；**真实 live 只读已实测（v3.2，未下单）；真实下单/私有交易未验收**；默认仍是 Paper。详细 OKX 协议、错误映射、验证步骤与排查见 **[docs/05-add-exchange.md](docs/05-add-exchange.md)**。

1. 在 OKX 准备 API Key：只读验证只开 `Read`；模拟盘用 **demo** Key（`Trade` 权限，不涉真实资金）；实盘 Key 只开 `Trade`、**绝不开 `Withdraw`**、设 IP 白名单、用独立小额账户。不要用主账户测试。
2. 放置凭证（三选一；环境变量优先）：
   - **推荐：原生窗口 `S` → 设置 → 交易所 API**：选 `OKX` + `demo`/`live`，填 API Key / Secret / Passphrase（密码框，已保存显示掩码、留空保留）→ `测试连接`（可选，不保存）→ `保存并应用` → 按提示确认。保存写 `<data_dir>\config\secrets.local.json` 的 `okx_demo` / `okx_live` 并切换 adapter/env；live 保存会重启实盘引擎并解除武装；回测模式下只保存、切回生效。
   - 环境变量：demo 用 `OKX_DEMO_API_KEY` / `OKX_DEMO_API_SECRET` / `OKX_DEMO_API_PASSPHRASE`；live 用 `OKX_API_KEY` / `OKX_API_SECRET` / `OKX_API_PASSPHRASE`（在**启动程序的那个窗口**里设置，再启动程序）。
   - 文件：复制 `examples\secrets.local.example.json` 为 `<data_dir>\config\secrets.local.json` 并填值（绝不要分享/提交/打包）。
3. 若用设置页保存，adapter/env 会自动切换；若手工配置：编辑 `<data_dir>\config\live.json` 的 `"adapter": "okx"` 与 `exchanges.json` 的 `adapters.okx.environment`（默认 `"demo"`；实盘改 `"live"`），重启。**OKX 账户可为 net（单向/买卖模式）或 long_short（双向持仓）**：`pos_mode` 默认 `"auto"`，连接后读取 `GET /api/v5/account/config.posMode` 自动识别并适配，**无需去 OKX 改设置**（配置与实际不一致时自动适配并 warning；未知模式才报 `ExchangeNotSupportedError`）；保证金为 **cross（全仓）**；**交易仅支持 558 个 USDT 线性永续**，公共行情可看 SPOT/SWAP/FUTURES 共 2,135 个（其余仅行情、不可下单）。
4. 重启 → 原生窗口顶栏应显示 OKX 环境（模拟盘/实盘）与连接状态；底部“运行日志”可看连接情况。**深度图/盘口**从此由 OKX 真实盘口驱动（`实时盘口` 标注）；不是历史热力。
5. 先只读：**不要**动实盘总开关、不要开自动交易、不要下单；确认账户/行情读取正常、日志无密钥。
6. 模拟盘（demo）：在界面点 `实盘总开关 · 未武装`，输入确认短语（默认 `ARM LIVE TRADING`）后，最小手数手动限价挂/撤、市价开/平；核对 OKX 模拟盘官网；**不要直接开 auto**。未武装时开仓按钮禁用并显示提示（API 直接下单返回 `LIVE_NOT_ARMED`）。
7. 实盘（live，高风险）：另设系统环境变量 `TRADINGFLOW_LIVE_CONFIRM=YES` 并重启；确认界面显示实盘红色警告；先最小手数手动验证开/平/撤，再考虑极小资金 auto。详细检查表见 05。
8. 切回 Paper：`live.json.adapter` 改回 `"paper"` 重启。**退出/切换不会自动平掉 OKX 持仓/挂单**，请到 OKX 官网/App 处理。

> 真实资金风险极高；`ARM LIVE TRADING` 与 `TRADINGFLOW_LIVE_CONFIRM=YES` 只是防误触/额外提醒，不是身份认证或资金保障。出现订单/持仓不一致请立即停用、关闭 auto/总开关并在 OKX 官方核对。

### 11.1 OKX 双向持仓（long_short_mode）与对冲两腿

> 适合账户实际为 **long_short_mode（双向持仓/开平仓）** 的用户：**无需到 OKX 改回单向模式**；`net_mode` 账户行为与旧版完全一致。

- **自动识别（`pos_mode="auto"`，默认）**：`connect()` / 下单前读取 `GET /api/v5/account/config` 的 `posMode` → `net_mode` 或 `long_short_mode` **都支持**，并自动适配；`adapter.pos_mode` 连接后为 `"net"` 或 `"long_short"`（`account_pos_mode` 保留原始值；`health()` 新增 `account_pos_mode` / `hedge_mode`；连接日志显示 `OKX 账户持仓模式：long_short_mode（双向持仓 / long_short）`）。`exchanges.json.adapters.okx.pos_mode` 默认 **`"auto"`**；若仍显式写 `"net"`/`"long_short"` 且与账户实际不一致，**以账户实际为准**自动适配并记 warning，无需用户操作。**未知 posMode** 才抛 `ExchangeNotSupportedError`（只支持 `net_mode` / `long_short_mode`）。
- **long_short 下单 wire（每单必传 `posSide`，且不上送 `reduceOnly`）**：

  | 动作 | `side` | `posSide` | `reduce_only`（本地语义） |
  |---|---|---|---|
  | 开/加多 | `buy` | `long` | false |
  | 开/加空 | `sell` | `short` | false |
  | 平多 | `sell` | `long` | true |
  | 平空 | `buy` | `short` | true |

  - 未显式给 `position_side` 时，适配器按 `side` + `reduce_only` 推导：平仓 `sell→long` / `buy→short`，开仓 `buy→long` / `sell→short`；显式 `position_side` 与方向不一致（或 `reduce_only` 与 `position_side` 不匹配）抛 `ExchangeError(code="INVALID_ORDER")`，不会发单。
  - **net 模式保持旧行为**：平仓 `reduceOnly:true`，不传 `posSide`；开仓同样不传 `posSide`。
- **持仓与手动交易**：`get_positions()` 在 long_short 下可同时返回同标的的 `long`、`short` 两条（`side` 由 `posSide` 决定；`qty=abs(pos)*ctVal`；跳过 0 仓）；net 仍由 `pos` 正负决定 `side`。UI 已支持同标的列出多条持仓；`平多` 只平 `long` 腿、`平空` 只平 `short` 腿（精确按同一 `(symbol, side)`，**另一腿保留、不自动平**）；手动 `open_long`/`open_short` 在 hedge 下允许同时持多空、加同侧仓不再受“已有反向仓”限制（net 仍单仓、反手先平后开）。
- **风控/止损止盈**：hedge 开仓传给 `RiskManager` 的 `position_qty` = 该标的**两腿 `abs(qty)` 之和（gross）**（net 仍为带符号单仓数量）；`max_position_notional` 因此按 gross 计算。止损/止盈按 `(symbol, side)` 独立判断与退避，命中哪条腿只平哪条腿（`_realize_close` 用对应腿的 `pos_before`）；另一腿不受影响。`tradingflow-protective` 的退避 key 在 hedge 为 `(symbol, side)`；net 仍为 symbol。
- **策略 hedge 语义（与 net/Paper 旧逻辑不同）**：`long_exit`/`short_exit` **只平对应腿**；`long_entry`/`short_entry` 只开/检查对应腿（**已有同侧跳过、不重复开/加**）；`allow_reversal=true` 时允许反向腿保留并**同时持多空（对冲）**，`false` 时若已有反向腿则跳过新开；**不自动平另一腿**；`long_entry` 与 `short_entry` 同时为真（`conflict`）整体跳过（含离场）。net/Paper 仍为单仓，`allow_reversal=true` 反手=先平旧仓再开新仓。
- **风险提醒**：双向持仓/对冲**不是无风险**——两腿可同时亏损、同时被强平（cross 全仓下亏损可侵蚀整个账户保证金）；手续费、滑点、资金费率（本软件未模拟资金费率）可能使“对冲”更差；止损/止盈是本地轮询单，可能失效或滑点。`allow_reversal=true` 会保留反向腿形成对冲，`false` 才阻止在已有反向腿时开新腿。真实 **long_short 账户只读识别/读取已实测（v3.2，未下单）；真实下单未验收**（`test_okx.py` 58 + `test_hedge_engine.py` 13 为离线/mock 验证）；请先用 demo/极小资金逐腿核对 OKX 官网持仓与 `平多`/`平空` 只影响对应腿。

### 11.2 网络代理与低延迟（v3.2 / v3.2b）

> **v5.2.1 优化**：新增 `adapters.okx.network_transport` 配置块与 `health.network` 细分指标；auto 路由健康竞速、60s 刷新、故障切换，公共 WS 复用 REST direct/proxy 路由并回退 REST。完整字段、回退与当前未达标实测见 §16 与 [05 §3.9](docs/05-add-exchange.md#39-网络代理自动识别与共享连接池v32--v32b)。

> 面向“必须走本地代理才能访问 OKX / 延迟过高”的环境：默认**自动识别**代理；**无代理环境自动直连，不强制代理**；`direct`/`off` 可强制直连；**不支持 SOCKS5**。配置在 `exchanges.json.adapters.okx.proxy`（无新增 UI 项）。

- **`proxy="auto"` 自动解析顺序**（`resolve_proxy`，`tradingflow/adapters/okx.py`）：
  1. **显式配置**：`http://host:port` 或 `host:port`（支持 `user:pass`；`proxy_info()`/日志/`health` 只显示脱敏端点，不含口令）；显式 `"direct"`/`"off"`（也接受 `none`/`false`/`disabled`）强制直连。
  2. **环境变量**：`HTTPS_PROXY`/`https_proxy` → `ALL_PROXY`/`all_proxy` → `HTTP_PROXY`/`http_proxy`，并**尊重 `NO_PROXY`/`no_proxy`**（`*` 或域名后缀匹配 → 直连）。
  3. **Windows 系统代理**：HKCU `Software\Microsoft\Windows\CurrentVersion\Internet Settings` 的 `ProxyEnable` / `ProxyServer` / `ProxyOverride`（bypass → 直连）。
  4. **本机回环常见 HTTP 代理端口探测**：`7897 / 7890 / 7891 / 7899 / 10809 / 20171 / 8080 / 8888 / 1080`（依次，短超时）；向 `openapi.okx.com:443` 发送 `CONNECT` 且返回 `200` 才采用（来源 `local-auto`）。
  5. 都不可用 → **直连**（来源 `direct`）。
   - `socks*` 环境变量会被跳过（标准库无 SOCKS 客户端；配置 `socks` 值也不支持）；请改用 Clash **mixed/HTTP 入站**端口或 HTTP 代理。`proxy` 作用于 OKX **REST** 传输；v5.2.1 起可选公共 WS 复用 REST 的 direct/proxy 路由（自行 CONNECT + socket），失败回退 REST。
- **健康/日志**：`health.proxy`（脱敏端点/`direct`）与 `health.proxy_source`（`config` / `config-direct` / `env:HTTPS_PROXY` / `system` / `local-auto` / `direct` / `no_proxy` / `system-bypass` 等）；连接日志（`OKX 适配器已连接`）带 `proxy` / `proxy_source`。**不打印代理口令/请求头**。`exchange_settings` 无新 UI 项（如需固定代理，编辑 `exchanges.json` 或设环境变量）。
- **长连接 / 线程安全共享连接池（默认 `UrllibTransport`）**：标准库 `http.client` + HTTP/1.1 `keep-alive`；**池是共享的**——每次请求**借出一条空闲连接**、完成后**归还**；同一连接**同时只被一个请求使用**，多条空闲连接可被多线程并行借用（`http.client` 单连接不可并发共用）；**最多 8 条/目标**；空闲连接 **40s** 后重建；响应 `will_close`/异常丢弃。`OkxExchange.connect()`（`verify_on_connect=true`，默认）成功后调用 **`warmup(count=5)` 并行预热 5 条 CONNECT+TLS 连接**放回池中，引擎/UI 多线程首轮直接复用。GET/HEAD/OPTIONS 遇对端已关闭旧连接 **安全重试 1 次**；**POST 永不自动重试**（下单/撤单不会因断连重复提交）；`disconnect()` 关闭全部连接；`transport` 仍可注入。可选公共 WS 仍走 `websockets` 自身连接。
- **本机实测（v3.2/v3.2b，真实 OKX live 只读探测；自动识别代理 `127.0.0.1:7897` / `local-auto`）**：`connect()` 总耗时 **2.04s**（含 5 条预热；此前单连接探测 1.6s）；连接后 `last_latency_ms` **252.5ms**；连续 `get_balance` **211.7–367.4ms（均值 244.6ms）**；`get_ticker` **199.2–228.1ms（均值 212.9ms）**；稳态全部 **<500ms**；首个建连请求约 **0.6–0.7s** 属正常。本次真实账户 `pos_mode=long_short` **自动识别成功**（573 合约、只读余额/持仓成功，**未下单**）。数值随网络/代理波动，**不是 SLA/延迟保证**；以 `release/RELEASE_NOTES` 与当次实测为准。
- **真实并发只读实测（v3.2b，用户只读凭证；未下单）**：自动代理 `127.0.0.1:7897`/`local-auto`；`connect` **2.04s**（含 5 条预热）；**12 个并发请求（balance×3、positions×3、tickers、ticker×2、open_orders、klines×2；6 线程）12/12 成功、0 失败**；单请求 **189.6–238.3ms**；批量 `get_tickers` 6 标的 **448.1ms**；**首轮并发最大 448.1ms、全部 <500ms**（此前每线程各自 TLS 握手首轮 650–750ms 的问题已解决）；`last_latency_ms≈252.5ms` 沿用此前数据。
- **测试**：`tests/test_transport_proxy.py` **9 passed**（无代理→直连、显式/环境/NO_PROXY、本机 CONNECT 探测、长连接复用、POST 不重试、代理口令脱敏、**多线程并发 GET 全部成功、共享池跨线程复用**）；OKX `test_okx.py` 58、`test_hedge_engine.py` 13、`test_leverage_sync.py` 28；v3.2b 时点全量 271 passed（**v4.5 当前 400 passed**）；native shell **743/743 PASS**（T1–T19；T1 63（全部历史按钮 +2）、T15 50、T16 62、T17 84、T18 88、T19 36；v3 419 回归全过）；studio v4.2 **316/316**（+v4 413）；chart v6 all-history 90/90 + 旧 v5 153/153。**真实下单/真实 set-leverage 未验收**；SOCKS5 不支持；首次建连慢于稳态属正常。

## 12. 已知限制与未验证项

- **OKX 验证范围**：公共只读行情（目录 2,135、SPOT/SWAP/FUTURES 的 ticker/K线/盘口/逐笔）已通过真实公共接口实测（当前网络较慢，延迟可能秒级）；**demo 私有交易、真实下单、OKX 私有 WS 未验收（v3.2 真实 live 只读已实测，未下单）**（签名/映射/张数/错误码/WS 降级仅离线测试，`test_exchange_connection` 仅 loopback mock）；真实 OKX 行为、代理/网络、账户模式、限频与错误码可能不同。v5.2.1 起 `network_transport.rate_limit_enabled=true` 时公共/私有请求统一令牌桶；关闭该开关或整体回退 transport 优化可恢复旧行为。**交易仅 USDT 线性永续**；**支持 net 与 long_short（自动识别）**；不支持逐仓、币币/交割/期权、私有 WS（现货/交割/反向永续等仅行情，`INSTRUMENT_NOT_TRADABLE`）。
- **OKX 双向持仓（long_short_mode）**：自动识别、`posSide` wire、两腿 positions、人工开/平对应腿、gross 风控、策略/保护按 `(symbol, side)` 等由 `tests/test_okx.py`（58）与 `tests/test_hedge_engine.py`（13）离线/mock 验证；**真实 long_short 账户只读已实测（v3.2，未下单）；真实下单未验收**。对冲两腿不是无风险：两腿可同时亏损/强平；手续费、滑点、资金费率（未模拟）可能侵蚀对冲；`allow_reversal=true` 会保留反向腿、`false` 时已有反向腿则跳过新开；**不自动平另一腿**；详见 §11.1、05 §3.8。
- **AI 分析**：mock HTTP 已验证成功/401/超时/路径；**真实模型已验证**（v4.1：用户自配模型成功生成回测分析）；输出可能错误/不完整，**不构成投资建议**；会把回测统计摘要发给所配置的第三方 OpenAI 兼容服务，请自行确认网络与数据合规；key 本机明文存 `ai.local.json`（或环境变量），请勿分享/提交/打包。不配置 key 时 `AI 分析` 不发请求。
- **v4/v4.1 AI 工作室（AI 自定义指标 / AI 因子优化 / AI 生成 formula 因子）**：**真实模型已验证部分路径**（用户自配模型成功生成 AI 自定义指标 SMC 结构区块与回测分析；lead 自配服务成功生成 formula 因子 `量价动量比` 并通过引擎校验/计算）；**AI 优化实模已实测通过**（mean_reversion，3.7s，2 changes，`validate_scheme=[]`；mock/本地演示亦验证）。输出可能错误/不合规/不可用，AI 是建议，**不构成投资建议**；输出质量因模型而异，需复核。未配置 Key 时 `AI 生成`/`开始 AI 优化` 会提示去 设置→智能体 API；`本地演示生成（非 AI）`/`本地演示优化（非 AI）`/本地示例均为**固定规则/模板，非真实 AI 输出**，UI 与 warnings 明确标注。自定义指标仅接受安全 DSL（白名单 AST 本地求值、不执行任意代码；变量仅 OHLCV、函数白名单、周期整数字面量、禁属性/下标/lambda/字符串/比较/逻辑等），1–3 公式、expr≤300、name≤24，**仅用于显示/研究参考，不参与策略/回测/下单**；overlay 仅适合价格量纲、多 oscillator 共用 pane 按全局 min/max 定标。**AI 生成 formula 因子**（`kind:"formula"`）共用同一安全 DSL，`source` 为 `user`/`ai`/`local-demo`，**一经用户确认即写草稿并参与策略/回测**（全部本地计算，不是 OKX 提供）；AI 只生成公式、不执行代码、不自动保存/回测；**必须自行复核公式、参数与样本外表现**。AI 优化只返回 `proposal`，`应用到草稿` 保留方案 id、**不自动保存/回测/下单**；发送给 AI 的是方案/指标定义/回测摘要，不含 API 凭证；`custom_formula` 求值坏数据/除零/非有限输出 `None`，不抛异常。
- **v4 杠杆同步**：`max_leverage` 来自 OKX `instruments` 公共数据（2,135 个产品；示例 BTC/ETH/SOL 100×、DOGE/ADA 50×、1INCH 20×），不是账户实际杠杆；实际杠杆来自 `GET /account/leverage-info`（long/short 分别，30s 缓存，engine 约 20s 同步；失败保留旧值并告警）。真实账户只读实测 BTC/ETH/SOL 等核心 **3×**（long/short 均 3×；**未下单**）；真实下单未验收。杠杆变化会改变保证金预估、风控与策略手数：下单票/账户区显示实际杠杆与最大杠杆，实际以 OKX 为准；**Paper 仍 5×（模拟）**、无 `leverage_map`；回测/仅行情不适用。若账户杠杆被 OKX 调整或同步失败，可能短暂按旧值/默认杠杆估算，下单前请在 OKX 核对。
- **v4.1 杠杆悬浮选择 / set-leverage**：点击下单票杠杆徽标 → `选择杠杆` → `POST /api/v5/account/set-leverage`。`cross` 是**合约级、账户级**设置（**多空同时生效**，可能立刻影响已有仓位/保证金额度与强平风险）；`isolated+long_short` 分 long/short 两次；只读/无交易权限 Key 会失败并内联提示；**真实 set-leverage 未执行**（用户为只读 Key；仅 FakeTransport/FakeBridge/单测验证）；成功仅即时更新本地 `leverage_map`/UI，真正是否生效以 OKX 账户为准；失败保留旧 map/弹层可重试。Paper 固定 5×、不发请求；回测/仅行情不可用。改杠杆前请确认当前持仓与风险承受能力，勿把 3× 实测/最大 100× 当作建议杠杆。
- **v4.2 本地因子库**：`<data>/factor_library/factors.json`（非源码/非云端，与回测 results 同目录互不影响）；最多 500 条、单条≤4096B；原子写；损坏文件保留原件并备份 `factors.json.corrupt-<ts>` 后报错；不存密钥/未知字段。AI 生成因子（真实/demo）成功后**自动入库**（`library_saved`；demo source=`local-demo`、真实 `ai`；生成时避开库已有 id）；**旧方案因子不自动入库**（需勾选或批量保存）。库与方案互相独立：从库加入是复制进当前草稿，**不自动保存方案**；改库不自动改已保存方案；删除库条目只删库、不影响方案；单条/500 条上限、校验失败/读损坏/写失败均有可读错误；库条目同样通过 `FactorEngine` 校验/回测（formula/内置/外部）。
- **v4.2 图形化关联多选右键**：仅因子卡片多选（**未实现条件叶多选**）；点击多选（序号 1/2/3…）、点空白清空、切信号/方案/重建清空；≥2 选中后右键**已选中的因子卡片**才弹 `设置因子关联`（无边框 `Qt.Tool` + 应用级 eventFilter；`Esc`/外部点击/取消关闭且不改草稿）；恰好 2 个才显示 6 比较（A 先选、B 后选）；≥2 可 AND/OR；新叶默认 `{left:fid, op:">", right:0}` 为占位阈值，**必须逐项在 Inspector 修改**；追加到当前信号根（同模式 append；否则子组/包裹）；不改其它信号、不自动保存；禁用因子不能关联；生成条件需过 `validate_scheme`/`_client_errors`。右键单因子/无选中仅轻提示不崩。
- **v4.2 回测范围**：`回测范围` 预设按周期换算 `bars=clamp(round(days*1440/tf_min),50,16000)`（15m→[96,288,672,1344,2880,8640,16000,16000]；1h→[50,72,168,336,720,2160,4320,8760]；1d→[50,50,50,50,50,90,180,365]；预设 1/3/7/14/30/90/180/365 天 + `16000 根（最大）`）；`K线数量` 50–16000、`默认` 600；选预设/改根数/切周期/切历史/刷新行为如 §3.12；`run_backtest` 传 `bars`；报告 `区间` 为**结果实际区间**（非当前选择），历史结果不按当前选择虚报；不改变回测引擎/风控/结果格式；旧结果仍可查看；**不同 K 线数量/区间结果不可直接比较**（样本量、起止时间/行情体制不同，易过拟合/选择性偏差）。
- **v4.2 K 线倒放**：只读显示态（内存切片），**不写 K 线/不改数据源/回测引擎/策略/下单**；600ms/根·1×、0.5/1/2/4×、最少 12 根、到最早自动暂停不循环；单步自动暂停；指标按回放进度即时重算（v5.2：全部内置+自定义/Pine，300 根预热、只截尾 n 根、无未来）；倒放中价格轴临时 `visible`、退出恢复 `locked` 原基准/视窗/全量指标/标记；回测 B/S 只显示 `time ≤ cutoff`（标记不删除，退出全恢复）；live/Paper 更新暂存退出落地；`R`/双击/切 symbol·tf·mode/切深度图/`Esc`/退出恢复；v5.2 控制条在图表头部（窄窗图例下方一行），不再盖副图；**倒放是显示/复盘工具，不改变回测结果/信号/下单，也不能据此假设未来走势**。
- **v4.2 真实 API 验证口径**：OKX 用用户保存的**只读** Key 真连：live 账户/持仓/行情/延迟、6 核心 long/short 3×、最大 100/50；**真实 live 武装/解除武装已实测**（`TRADINGFLOW_LIVE_CONFIRM=YES` 环境变量闸门已为当前 Windows 用户持久设置；`armed=True, auto_trading=False`、`leverage_map` 6；disarm 成功；**未下任何真实订单**；当前 Key 只读，真实下单仍会被交易所拒绝）。**真实 AI 优化已实测通过**：用户 `deepseek-flash` 对 `mean_reversion` 生成提案（3.7s，2 changes：RSI 32/68→35/65 + vol_ratio≥0.8 + bb_width≥0.01，summary/warnings，`validate_scheme==[]`）；真实 AI 生成 formula 因子 `量价动量比`、真实自定义指标 `SMC结构区块`、回测 AI 分析亦已实测；**真实 set-leverage 未执行**（只读 Key 被拒，预览 4 次 `EXCHANGE_AUTH_ERROR`，UI 内联权限提示生效）；真实下单未执行/未验收；真实模型输出质量仍以用户复核为准。
- **v4.3 回测同步实盘 OKX 行情**：仅用 OKX **公共行情**（`/candles` + `/history-candles` + `/instruments`，无需 API Key/不读 Key）；`live.adapter=okx` 时回测/回测图默认自动用 OKX 实盘行情（已收盘 K 线；回测图含当前未收盘）；显式 `backtest.json.source` 可覆盖/`auto` 恢复；非 OKX 适配器回退 `data_sources.active`（synthetic）。公共行情也可能延迟/限频/缺根/历史被交易所调整；回测结果与实盘行情同步≠真实成交/收益；已收盘 K 线与实盘图未收盘 bar 存在差异（普通 limit=1000 时最多 999 已收盘）；成交量 ctVal 为 best-effort；`source_display_name`/`btDataSourceLabel` 只是显示实际来源，不代表策略有效；真实回测用公共 API 已实测（200 根 3.18s、1d 全量 9.933s），未下真实订单。
- **v4.3 全部历史**：`limit="all"` 仅扩大可加载范围（普通上限 300000；OKX 安全上限 300000；非 OKX all 上限 10000；1m/5m 超限取最近 30 万（预计约 6–7 分钟，未实跑））；**15m 全量实测 246,456 根**（2019-12-16T06:00Z→2026-12-26 11:45Z，最新未收盘；16 时间窗/8 workers/2,475 次 history 请求/0 限频；**301.278 秒（5 分 01 秒）**）；首次加载可能需数分钟（串行估算约 15.7 分钟 → 3.1× 加速；并行策略：有效 target≥8,000 且周期≤1h（1m/5m/15m/1h）时间窗并行，4h/6h/12h/1d 串行；`limit≤1000` 走旧路径；1m/5m 截断 30 万预计约 6–7 分钟（未实跑）；1h 全量未实跑（按 16 窗估算约 1 分钟量级））；加载失败/空/900s 超时可重试；加载中暂停 live 轮询、保留旧图；全部历史期间 live 更新不追加，退出/刷新后恢复普通范围；`reset_view` 不退出全部历史；切 symbol/tf/mode/深度图自动退出并恢复普通 1500（用户 data 可设 history_bars/backtest_chart_bars 1500；新装默认仍 420/600）；全部历史不把 30 万根塞满屏（默认最新约 88 根）；超大历史一次性指标/倒放每步 O(n) 可能较慢；全部历史显示的是历史切片，不是未来预测；回测仍限 50–16000 根（全部历史不改变回测范围/引擎）；全部历史不是交易信号/下单依据。
- **v4.3 真实 API 口径**：沿用 v4.2：OKX 只读 API、live 连接/账户/6×3×/武装已实测（未下真实订单）；真实 set-leverage 未执行；真实 AI 优化/因子生成/自定义指标/回测分析已验证；**本轮新增真实 OKX 公共行情**：回测同步 200 根/15m（3.18s，15 trades；native-shell 39 trades）、1d 全量 2552 根（2020-01-01→2026-12-26，9.933s 串行）、15m 1500 根（4.842s）/跨 1000 分页正确、15m 全量实测 246,456 根/301.278 秒（5 分 01 秒）；并行策略：有效 target≥8,000 且周期≤1h（1m/5m/15m/1h）时间窗并行，4h/6h/12h/1d 串行；`limit≤1000` 走旧路径；1m/5m 截断 30 万预计约 6–7 分钟（未实跑）；1h 全量未实跑（按 16 窗估算约 1 分钟量级）；无 Key 泄漏/无下单；真实下单仍会被只读 Key 拒绝，未验收。
- **v4.4 回测 16000 根**：上限从 1000 提到 **16000**（`K线数量` 50–16000、步进 100；预设 90/180/365 天 + `16000 根（最大）`；`默认` 600）；controller 50–16000、engine 10–16000；`16001` 后端 → `INVALID_ARGUMENT`，UI clamp 16000；`bars=16000` 结果/报告 `区间 … · 16000 根`；OKX 并行阈值 8,000（16000 根 15m 8 窗并行，约 161 次 history 请求）；**真实 4 标的/15m/16k 回测 184.5s、330 笔、ret -5.2851%、warnings 13**（4 标的数据并行约 70–90s + 引擎约 100s；单标的更快）。**首次大回测约 3 分钟**、busy bar 正常；1m/5m 可能较慢；1d OKX 约 2552 根按实际可用；非 OKX 合成也支持 16000；**回测 16000 根与图表全部历史 300k/`backtest_chart_bars` 1500 独立**；**共享限速：避免并发多个大回测/全部历史**（实测并发可触发 50011，单任务正常）；样本更长仍需样本外/多市场验证；**真实下单/set-leverage 仍未验收**。
- **v4.5 回测性能 / GPU 评估**：旧 16k 回测慢，profile 证实 **84% 为逐条同步日志 I/O**（40,000+ 调用）；交付 **StructuredLogger 64KB 缓冲**（≥64 条/0.5s/ERROR flush；轮转/格式不变；flush()/close() 幂等）与 **回测行情缓存**（TTL 300s、最多 32 条；`backtest.history_cache_ttl_sec` 可调，0 关闭；同 source/symbol/tf/bars 复用；日志缓存命中 N/M）；**引擎同数据 124.5→14.9s（8.3×）**；真实 16k×4（用户新方案 6 因子、15m、BTC/ETH/SOL/ADA）**首跑 88.5s、再次 20.7s（约 8×）**、174 笔、-3.0553%、无错误；旧 166.7/184.5s 为旧方案/数据参照保留。**GPU 未启用/未验收**：RTX 2060 6GB/驱动 591.86/CUDA 13.1，但无 CUDA 工具链/nvcc/CuPy/PyTorch，PyOpenCL 安装/驱动初始化未成功；数学仅小头，GPU/多核收益远小于修日志；事件循环/风控/撮合须顺序；未引入 GPU 运行时/包体增量。缓存/首次取数/共享限速等限制见 §3.17；回测 16k 与图表 all 300k 独立；真实下单/set-leverage 未验收。
- **v4.6 年化收益 / 多空分别盈利**：`annualized_return_pct`（几何 365 天/年；<1 天不年化/—；final≤0→-100%；无效→null；旧结果 `result_annualized_return_pct` 回退）、`period_days`；`long_profit`/`short_profit`（各自已扣费 pnl 之和，合计=net_profit）、`long/short_winning_trades`、`long/short_win_rate_pct`（旧结果 `result_long_short_stats` 回退）——**空仓=空头持仓 short 已实现净盈亏，不是无持仓**；指标卡 **8→12 张**（累计收益/年化收益/多仓盈利/空仓盈利/最大回撤/夏普比率/胜率/利润因子/交易次数/净利润/最终权益/手续费）；报告/AI prompt/元信息/导出/Toast/侧栏同步；真实示例 9000×4h、BTC+XAU、OKX、58 笔、+8.7969%、年化 +2.0730%→+2.07%、period 1499.8333 天、多仓 +4,340.86/空仓 +4,456.09；年化是等效外推、非承诺；短区间不年化；旧结果回退依赖曲线；无新源码/测试文件；41→42 图；verify 42；未下单。
- **v5.0 自定义指标 / 社区库 / 因子公式 / K 线缓存**：Pine 是**安全子集**（非完整 Pine；**v5.1 支持 `ta.supertrend`+2 变量元组解构与单个公式比较**；仍不支持循环/自定义函数/`request`/`security`/对象数组/非 supertrend 元组解构/动态 plot 色/offset；**v5.2.1（2026-12-28 最终重建；产品 1.0.0）代码字符数不限（原 20000 解除）、15s 预算**、6 plot/20000 bars）；初学者请用社区库/本地示例；所有 Pine/JSON/社区/公式在本地计算，社区库随包只读；自定义指标**仅显示/研究参考**，不参与策略/回测/下单；**因子公式/`community(...)` 是策略因子**，参与信号/回测/风控，需样本外/多市场验证；`community()` 参数仅数字字面量，错误校验期报错、运行期全 None；社区/公式/内置实现可能与 TradingView 等不一致（近似实现），不保证逐值一致；公式库与因子库独立、不自动同步、删除库不影响方案；公式库 200 条/损坏备份/写失败回滚；AI 生成可能错误/过拟合/不合规，校验只保证可计算，不保证合理/盈利，真实调用有费用/隐私风险，需人工复核；**K 线缓存**为本机明文 CSV（+meta，旧 JSON 首次懒迁移后删除）（`<data>/klines_cache/`；最多 256MB/单文件 30 万根），可能被手工改坏/磁盘满；损坏/版本不符回退网络，缓存只加速重复取数、不改变数据/策略/回测结果，TTL（默认 30s）内可能非最新，实时/交易请以交易所为准；缓存清理可删该目录；v5 回测性能 <30s 目标以最终实测为准；**真实下单/set-leverage 仍未验收**。
- **交易所 API 设置**：Paper 测试连接已实测；**设置页 `测试连接` 的真实私有认证未验收（v3.2 直连只读已实测，未下单）**；demo/live 切换、保存、回测下仅保存（`applied=False`）、live 下重启+解除武装已有自动化/mock 验证，但仍以测试机验证为准。凭证可在 `secrets.local.json` 或环境变量（环境变量优先）。
- **安装/卸载未验收**：HKCU 受限（见 07 §9/§11）；安装包先在测试机验证。绿色版可解压即用。
- **深度图/盘口**：只有**当前盘口累计深度**（OKX 真实/Paper 模拟/回测合成），**没有**历史 L2 热力、逐笔足迹、大单流向推断；不能用 Paper/回测盘口推断真实流动性。OKX 公共盘口已实测，私有交易未验收。
- **行情延迟角标**：来自 snapshot 的真实请求/本地请求耗时（非固定值）；OKX 网络慢时为秒级（可能 >800ms 红）；Paper `本地模拟 · X ms` 不代表真实网络延迟；回测/未连接无值；阈值仅提示，不是 SLA/网络质量保证。
- **回测/Paper 简化**：不含盘口深度/部分成交/排队、资金费率、强平、ADL、交易所拒单、真实延迟、非线性滑点；Paper 每次启动重置、限价不冻结保证金；默认 `synthetic` 是确定性演示数据。**不要用示例收益/默认参数推断真实收益。**
- **自动交易**：首轮评估只观察；仅新收盘 bar；`live+armed+auto` 同时成立才发单；止损/止盈是本地轮询触发（非交易所条件单），依赖本机在线与网络；退出不会平仓；启动/切模式恒 disarm。
- **UI 依赖**：Windows 10/11 x64；PySide6/Qt 6.8.3；高 DPI/多屏/远程桌面/旧显卡驱动可能有渲染差异；Qt 插件/DLL 缺失或杀软隔离会导致无法启动（看 `fatal.log`）。
- **性能/容量**：回测 `bars` 50–16000、每方案保留最近 20 条结果；外部指标每因子×标的起子进程（多标的/多因子时较慢）；未做大数据/多账户/多实例压测。
- **网络代理/延迟（v3.2）**：`proxy="auto"` 会读取环境变量与 Windows 系统代理，并探测本机回环常见 HTTP 代理端口（仅 `CONNECT` 返回 200 才用，来源 `local-auto`）；**不会强制代理**，无代理直连；**不支持 SOCKS5**（`socks*` 被跳过）；显式 `http://user:pass@host:port` 的凭据只用于代理 `Proxy-Authorization`，`health`/日志脱敏，但配置本身以明文保存（`exchanges.json`，请勿分享）。代理会看到目标域名/流量元数据；请只使用你信任的本地 HTTP 代理，不要用未知代理。启用 Windows 系统代理/环境变量可能改变 OKX 连接的出口与延迟；如遇异常可设 `proxy="direct"` 强制直连。延迟实测值（252.5ms、211.7–367.4ms 等）为单次本机 live 只读探测（2026-12-26，自动代理 `local-auto`），受网络/代理/时段影响，**不是 SLA**；首次建连约 0.6–0.7s 属正常。连接复用空闲 40s；GET/HEAD 断连重试 1 次，**POST 永不自动重试**（状态未知时人工核对，不重复下单）。
- **API 模式**：仅本机自动化用途，默认回环；非回环绑定默认拒绝，远程需 `allow_remote=true` + Bearer token；不要暴露公网；同一数据目录不要同时跑原生窗口与 API 进程。
- **文档/截图**：截图由维护者放入 `docs/images/`，可能与最终构建存在细微文案差异；以代码与 `config/ui.json` 默认值为准。
- **未做**：真实资金验收、跨平台（macOS/Linux）、多用户/远程服务、商业代码签名、持续维护/SLA 承诺。

## 13. 文档索引

| 文档 | 内容 |
|---|---|
| [QUICKSTART.md](QUICKSTART.md) | 最终用户快速上手：解压/启动、首次等待 seed 回测、K线/深度图、下单确认、安全闸门、FAQ |
| [使用说明.txt](使用说明.txt) | 纯文本用户手册（随包分发，适合打印/快速查看） |
| [RISK_DISCLOSURE.md](RISK_DISCLOSURE.md) | 风险提示书（必读）：杠杆/爆仓、滑点/止损失效、网络/API、回测偏差、软件缺陷、凭证安全、合规、紧急处置 |
| [docs/01-architecture.md](docs/01-architecture.md) | 架构：原生 UI → NativeBridge → AppController；线程模型；深度图/回测/实盘数据流；安全状态机；风控；数据目录；API 同源校验；扩展点 |
| [docs/02-modules.md](docs/02-modules.md) | 模块与接口参考（含 `tradingflow/native/*`）、HTTP API（自动化模式）、配置参考、测试 |
| [docs/03-extension-interfaces.md](docs/03-extension-interfaces.md) | 扩展协议：交易所适配器、K 线数据源、外部指标（worker/command/http）、方案 JSON、条件 DSL、输入输出示例、错误码 |
| [docs/04-ui-guide.md](docs/04-ui-guide.md) | 原生界面与操作指南（v4）：顶栏/自选/全部标的浏览器（最大杠杆列）/主图与价格轴 Y 缩放/**价格范围锁定、悬停 OHLC、本地指标与 `⚙ 指标`、AI 自定义指标**/深度图/下单与杠杆/底部 Dock/独立窗口/API 延迟/**因子工坊（AI 优化、图形化关联）**/回测+AI 分析/收藏/8 页设置/热键/模式隔离/故障排查 |
| [docs/05-add-exchange.md](docs/05-add-exchange.md) | OKX 接入重点：配置、签名、demo header、WS、ctVal、reduceOnly、错误映射、限频、验证路径、深度图说明、新增适配器 |
| [docs/06-add-factor.md](docs/06-add-factor.md) | 因子/指标/策略教程：指标、条件 DSL、原生因子工坊、外部 worker、HTTP、回测调参、未来函数/过拟合 |
| [docs/07-packaging.md](docs/07-packaging.md) | 构建/打包/发布：PySide6 PyInstaller onedir、Inno、Qt 插件、排除清单、verify、冒烟、安装验收（HKCU 未完成）、常见错误、体积、SHA 校验 |
| [CHANGELOG.md](CHANGELOG.md) / [docs/CHANGELOG.md](docs/CHANGELOG.md) | 更新日志 v1→v5.1（各版功能/验证/升级提示/兼容性；发行标识与自签名限制） |
| [docs/FACTOR_CUSTOM_INDICATOR_QUICKSTART.md](docs/FACTOR_CUSTOM_INDICATOR_QUICKSTART.md) | 因子 + 自定义指标 10 分钟快速指引（社区/Pine/JSON/AI 指标、`＋ 公式因子`、联动、比较/公式速查、错误、缓存与回测） |
| [docs/RELEASE_SIGNATURE.md](docs/RELEASE_SIGNATURE.md) / [docs/TakyTokoya-Release-Signing.cer](docs/TakyTokoya-Release-Signing.cer) | TakyTokoya Release Signing 自签名：证书/指纹、验证命令、Windows 提示真实边界、可选信任/换 CA 流程；能证明/不能证明 |
| [docs/images/README.md](docs/images/README.md) | 截图清单与复现/脱敏说明（01–48；v2 新增 10–14，v3 新增 15–17，v4 新增 18–25，v4.1 26–30、v4.2 31–36、v4.3 37–40、v4.4 41、v4.5 无新图、v4.6 42、v5.0 43–47、v5.1 48） |

**开发者入口**：`tradingflow/app.py`（启动/模式分发）、`tradingflow/native/`（原生 UI）、`tradingflow/native/bridge.py`（桥接/异步）、`tradingflow/services/controller.py`（用例编排）、`tradingflow/live/engine.py`（引擎/闸门）、`tradingflow/adapters/`（OKX/Paper/插件）、`tradingflow/backtest/engine.py`、`tradingflow/factors/`、`tradingflow/indicators/`、`tradingflow/datasources/`。

## 14. 源码与二次开发

本版本**完整保留源代码**（工程目录：`tradingflow/`、`tradingflow/native/`、`scripts/`、`tests/`、`packaging/` 等），并在最终 `release\` 额外提供 **`TradingFlow-1.0.0-source.zip`** 源码包，便于日后维护和拓展功能。源码包与发行包分开：**运行程序不需要源码**；需要维护/二次开发/重建时使用源码包。

**源码包内容**（zip 顶层目录 `TradingFlow-1.0.0-source/`，并附 `SOURCE_MANIFEST.txt`）：

- 源码：`tradingflow/`（含 `native/` 原生 UI）、`main.py`；
- 配置与示例：`config/`（模板）、`examples/`（示例指标/插件/方案/凭证占位）、`tests/`（离线测试）；
- 工具链：`scripts/`（`dev.ps1`、`build_all.ps1`、`build_portable.ps1`、`build_installer.ps1`、`build_source_zip.py`、`verify_dist.py`、`smoke_test_dist.py`、`test_installer.ps1`、`clean.ps1`、`make_icon.py` 等）、`packaging/`（`tradingflow.spec`、`TradingFlow.iss`、版本资源、`LICENSE.txt`、中文语言文件）、`docs/`（01–07 + `images/` **17 张截图**与 README）、`assets/`、`requirements.txt`、`requirements-runtime.txt`、顶层文档、`.github/`、`.gitignore`。v2 还包含 `tradingflow/services/{instrument_catalog,exchange_settings,ai_analysis}.py`、`tradingflow/native/{symbol_browser,card_windows}.py`、`config/instruments.json`、`tests/test_v2_backend.py`；**v3** 还包含 `tradingflow/native/indicator_dialog.py`、`chart.py` 的本地指标/价格范围/悬停实现。

**明确不包含**：`.venv/`、`.tools/`（含本机 Inno Setup 6.7.4 便携安装器与 innounp）、`build/`、`dist/`、`release/`、`var/`、`data/`、`factor_library/`、用户日志（`*.jsonl`/`*.log`）、`secrets.local.json`/`*.local.json`/`.env*`（仅保留 `examples/secrets.local.example.json` 示例）、`__pycache__`/`.pytest_cache` 等构建机状态与用户数据。

**解压后运行 / 测试 / 重建**（需要 Python 3.9+ x64；依赖见 `requirements.txt`，含 `PySide6==6.8.3`）：

```powershell
Expand-Archive .\TradingFlow-1.0.0-source.zip -DestinationPath D:\TradingFlow-src
cd D:\TradingFlow-src\TradingFlow-1.0.0-source
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py                                # 原生窗口；数据目录 var\
.\.venv\Scripts\python.exe -m pytest -q                           # 离线测试（962 项）
powershell -ExecutionPolicy Bypass -File scripts\build_all.ps1    # 未来打包（当前禁止执行，等待指令）
# 没有 Inno Setup 6 时：scripts\build_all.ps1 -SkipInstaller（只出绿色版 + zip + 源码包）
```

- **构建工具需自备**：源码包**不包含** `.tools\InnoSetup`（Inno Setup 6 安装程序/编译器）与 `.venv`。重建安装包请自行安装 **Inno Setup 6**（`ISCC.exe` 放入 PATH/标准目录，或用 `-Iscc <path>` 指定；`scripts\setup_innosetup.ps1` 可准备便携安装器，不会自动联网）；没有 ISCC 时用 `-SkipInstaller`。`Pillow` 仅 `scripts\make_icon.py` 重建图标时使用。
- **源码包生成/校验（未来）**：`scripts\build_source_zip.py` 将生成 `release\TradingFlow-1.0.0-source.zip`（`build_all.ps1` 已集成）；`verify_dist.py` 校验其白名单/必需项/排除项（无 `.venv`/`.tools`/`build`/`dist`/`release`/用户数据/密钥）。**V5.5 当前未打包，新源码包大小/SHA256 待未来生成；旧 release 哈希不适用于新产物。**
- **二次开发入口**：
  - 架构/线程/数据流：[docs/01-architecture.md](docs/01-architecture.md)；模块与接口：[docs/02-modules.md](docs/02-modules.md)；
  - 扩展接口（交易所适配器、K 线数据源、外部指标、方案 JSON、错误码）：[docs/03-extension-interfaces.md](docs/03-extension-interfaces.md)；
  - 接入 OKX 与新增适配器：[docs/05-add-exchange.md](docs/05-add-exchange.md)；因子/指标/策略教程：[docs/06-add-factor.md](docs/06-add-factor.md)；打包：[docs/07-packaging.md](docs/07-packaging.md)；
  - 示例：`examples/plugins/exchanges/template_exchange.py`、`examples/plugins/datasources/template_datasource.py`、`examples/indicators/smart_money_pulse.py`、`examples/schemes/example_ema_rsi.json`；
  - 开发命令：`scripts\dev.ps1`（源码原生窗口；`-Headless` 无界面 API）、`scripts\verify_dist.py`、`scripts\smoke_test_dist.py`。
- 源码包与发行版同样按 `packaging\LICENSE.txt` / [RISK_DISCLOSURE.md](RISK_DISCLOSURE.md) 提供（不构成投资建议）；**不要把真实密钥、`secrets.local.json` 或用户数据写进源码/模板/提交/打包**。源码包不包含最终发布产物（需按 07 重建）。

## 15. 风险提示与许可

- 本软件仅供**量化研究、学习与受控的模拟演示**，**不构成任何投资建议、收益承诺、要约或投资顾问服务**；使用（含模拟与真实资金交易）的全部风险与后果由你自行承担。
- 杠杆交易可能在很短时间内损失全部保证金甚至穿仓；回测/Paper/合成数据不代表未来；止损可能失效；自动化可能失控；API 凭证泄露可能导致未授权操作。**务必阅读全文 [RISK_DISCLOSURE.md](RISK_DISCLOSURE.md)。**
- OKX 仅**公共只读行情已实测**；**真实 live 只读已实测（v3.2，未下单）；私有交易/真实资金下单、真实账户 set-leverage 与安装/卸载未验收**；AI 真实模型仅部分路径已验证（AI 自定义指标/回测分析/AI 生成 formula 因子；AI 优化实模已实测通过）；不要将本软件当作已通过生产验证的交易系统。
- **OKX 双向持仓（long_short_mode）**：已自动识别并支持两腿对冲、gross 风控、按腿平仓/止损；两腿可同时亏损或强平、对冲≠无风险；真实 long_short 账户只读已实测（v3.2，未下单）；真实下单未验收。
- **网络代理/延迟（v3.2）**：`proxy="auto"` 自动识别代理/直连；不支持 SOCKS5；首次建连较慢；延迟实测为单次探测、非保证；代理配置/凭据请自行保护。
- **AI 工作室（v4 / v4.1）**：AI 输出可能错误或不可用，仅为建议、不构成投资建议；真实模型已验证部分路径（AI 自定义指标/回测分析/formula 因子），AI 优化实模已实测通过，质量因模型而异；**本地演示/本地示例非真实 AI 输出**；自定义指标公式仅本地安全 DSL 求值、仅用于显示/研究参考，不参与策略/回测/下单；**formula 因子会参与策略/回测/下单**，AI 只生成公式（不执行代码）、需用户复核；overlay 仅适合价格量纲、多 oscillator 共 pane 混量纲会失真。
- **杠杆同步与悬浮设置（v4 / v4.1）**：`max_leverage` 是 OKX 公共目录上限，不等于账户实际杠杆；账户实际杠杆只读实测 3×（未下单），真实下单与真实 set-leverage 未验收；同步失败/延迟可能短暂按旧值或默认杠杆估算；杠杆会改变保证金/风控/手数，实际以 OKX 为准；**cross 改杠杆多空同时生效**，会影响现有仓位与强平风险；只读 Key 会失败。
- **v4.2 本地因子库 / 图形关联 / 回测范围 / K 线倒放**：因子库是本机 JSON（非云端/非源码），可能被手工改坏/磁盘满/并发写；损坏会备份并报错、写失败回滚，但仍应备份 `factor_library/factors.json`；库条目不等于已验证策略，formula 因子同样需审查/回测。图形关联多选右键生成的比较/AND/OR 只是条件草稿（AND/OR 默认 `> 0` 阈值需改），不自动保存、仍需校验/回测。回测范围改变样本区间/根数，**不同区间结果不可直接比较**；短样本/选择特定区间可放大过拟合与选择偏差；`bars` 上限 16000；报告 `区间` 才是实际范围，预计提示不是结果。K 线倒放仅内存显示/复盘：不改变数据源/回测/策略/下单，回测标记按 cutoff 隐藏但原始结果不变；**倒放中显示的是历史切片，不是未来预测**；倒放中 live/Paper 更新暂存、退出才落地，勿把切片价当实时价；v5.2 控制条已移图表头部（不再遮挡副图）。**真实 ARM 已实测**（只读 Key，`TRADINGFLOW_LIVE_CONFIRM=YES`，未下任何订单）；真实下单/真实 set-leverage 仍未验收；`TRADINGFLOW_LIVE_CONFIRM=YES` 持久环境变量会降低环境闸门保护，勿在不受控环境保留。
- **v3 图表指标仅用于显示/研究参考**（本地公式计算，不参与策略/回测，不构成投资建议）；未完成 K 线 OHLC/指标会随行情变化；不同软件指标实现细节可能有差异；`price_range_mode` 只影响显示。
- 许可：见 [packaging/LICENSE.txt](packaging/LICENSE.txt)；第三方组件（Python、PySide6/Qt、PyInstaller、websockets、Inno Setup、Pillow（仅构建））按各自许可提供，分发时保留相应声明。
- 发现问题/安全漏洞请私下通知维护者，不要在公开 issue 中附带真实凭证、账户信息或未脱敏日志。分享日志/截图前请脱敏；日志不会包含 API 密钥，但可能包含交易参数/账户信息。

## 16. V5.2.1 优化计划实施（代码完成，未打包）

> **状态口径**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**代码完成、自动化回归中、未打包，最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

- **实盘安全**：`controller.set_mode("live")` 同模式幂等；重建前先 `stop()`/`join()` 旧引擎，失败不留孤儿线程。`LiveEngine` 异步平仓保存 pending context，终态按最终累计 `filled_qty` 幂等结算一次，部分成交后撤单也结算。`circuit_breaker_enabled=false` 时 `MAX_DRAWDOWN` 不熔断，`true` 正常；正冷却在**冷却到期且权益高于熔断触发权益**后惰性自动解除，并重置峰值/连亏/订单窗口，`0` 表示仅手动。
- **缓存完整性与只读**：进程级 per-key `RLock`（弱引用 + 4096 软上限）供 full 读改写与 live flush 共用；CSV 可解析但 meta 的 `count/first_time/last_time/csv_bytes` 不一致时 `history_complete=false` 并写 `.meta.evidence.json`（最多 4 份），只有完全匹配 backup/legacy 才恢复 `hc=true`；hot/full 按 `TF_MS` 检查内部连续，有洞 `hc=false`；full 缺失可由 hot 恢复 `hc=false` 底稿。`load_full_live_view` 纯内存合并、永不写盘；`load/load_tail(persist=False)` 支持只读解析。所有 save 前校验非空、覆盖目标、末根不倒退与连续；空/不足 fetch 不刷新 `last_sync_ms/hc`；`max_bars` 统一；旧 JSON 迁移成功后删除；锁/告警集合有上限。
- **控制器一致性**：内存缓存 key 加入 `all_history`，普通 300k 与 all 分离，非 OKX all 仍 10k；live bars 与 `ok_seq` 在同一 per-key 锁内读取，避免旧 bars 配新 token；`_live_tail_target` 受 `max_bars/live_tail_bars` 约束。cold full save 失败保留 hot 并告警；flush 缺 full 时调 `ensure_full_from_live`；flush 失败不清 `since_flush`。payload/get_klines 透传 `offline/stale/cache_age_ms/last_ok_ms`；离线缓存 `source="okx_cache"`；回测 `DataSourceError` 统一映射。
- **网络传输**：`okx.py` 新增 auto 路由健康竞速/60s 刷新/故障切换、并行本地代理探测总预算 0.45s、共享 `SSLContext`、DNS 缓存 + deadline、默认 IPv4、`TCP_NODELAY`、1.8s 单请求总 deadline、GET 陈旧重试共享预算、POST 单次、统一 public/private 令牌桶、细分网络指标、并行 connect、warmup 超时回收、时间中点 + 多样本中位数。`okx_ws.py` 复用 REST direct/proxy 路由（自行 CONNECT + socket）、REST 兜底、动态 subscribe/unsubscribe。配置字段：`enabled`、`route_mode`、`request_deadline_sec=1.8`、`route_race_timeout_sec=0.45`、`proxy_probe_budget_sec=0.45`、`proxy_refresh_sec=60`、`dns_cache_sec=300`、`force_ipv4=true`、`stale_get_retries=1`、`connect_parallel=true`、`time_sync_samples=3`、`time_sync_interval_sec=600`、`time_offset_threshold_ms=30000`、`ws_dynamic_subscriptions=true`、`rate_limit_enabled=true`。回退：`transport_optimizations:false` 或 `network_transport.enabled:false`；`route_mode:"legacy"`；显式 proxy URL 严格代理，只有 `auto` 才竞速。`health.network` 暴露 `route/source/direct/sample_count/p50_ms/p95_ms/last/transport/adapter/rate_limit`。
- **网络实测边界**：真实 OKX 公共只读 `public/time` **5/5 均 1.8s 超时**，P50 **1807.913ms** / P95 **1815.945ms**，HTTP code 全 null，`connect_ms≈1799.983ms`；DNS **8.763ms** 返回 `169.254.0.2`，该 IP TCP 443 **2002.24ms** 超时；auto 仅发现 direct，无 env/system/local proxy。**P50≤200 / P95≤400 未达标，不能宣称达标**；应先排查 TUN/VPN/路由/DNS，不能放大 deadline 伪装成功。loopback 基线 P50 **0.298ms** / P95 **0.525ms**。
- **UI / 生命周期**：`bridge.run_async` 信号不再 parent owner，改为 weakref + `destroyed` 取消；新增 `shutdown_async(timeout_ms)` / `pending_async_count()`，主窗口 shutdown 调用。Pine 子进程 spawn 后立即登记，25ms `QTimer` 非阻塞握手，超时 12s→3s，失败 `terminate()`+`join()` 后回退线程池。离线/陈旧徽标为 **“离线缓存”/“数据延迟”**；`last_ok_ms` 按 epoch、`cache_age_ms` 按年龄，缺省阈值 `max(5s, 3×TF)`，旧 payload 兼容。Pine 绘图统一 `_fm` 缓存、表格几何按 drawing/theme 缓存（96 单元格 1.3831ms→0.0595ms，23.24×）；删除只写不读的 `_drag_moved`、无效 try/finally/pass；提取 `_indicator_context_sig`。
- **官方 API 对照 / 区域域名**：`api_region` 支持 `global|us|eea`；美国/澳大利亚 REST=`https://us.okx.com`、WS=`wss://wsus.okx.com/...`（demo `wsuspap.okx.com`），欧盟 REST=`https://eea.okx.com`、WS=`wss://wseea.okx.com/...`（demo `wseeapap.okx.com`），global 保持 `openapi.okx.com` / `ws.okx.com` / `wspap.okx.com`。显式 `rest/base_url/ws_public/ws_private` 覆盖优先，其次 `region_endpoints`，非法 region 联网前报 `INVALID_CONFIG`；`okx_source` 同样支持区域/端点/transport 覆盖，`health`/`_public_env` 返回对应端点。WS 8443 公网 2026-10-31、Colo 2026-11-16 下线，所有区域统一 443，旧 `:8443` 自动规范化。`OK-ACCESS-TIMESTAMP` 为 UTC ISO8601 毫秒，`recv_window_ms=30000` 对应官方 30 秒；对时仅成功后按 600s/偏移≥30s且间隔≥30s刷新，失败不阻断私有请求；Key 权限/IP 绑定/闲置删除由 OKX 账户侧管理。新增官方 6 组端点、8443 规范化、显式覆盖、非法 region 测试，network 相关 **112 passed**；区域域名/443 修复不能替代路由修复。
- **时钟补偿对齐**：新增 `OkxExchange.align_api_clock(samples=3, force=True)`；每样本记录发送/接收本地时间，以 `(sent+received)/2` 中点估算服务器偏移，多样本中位数 + MAD 抖动 + RTT；返回 `ok/samples/offset_ms/jitter_ms/rtt_ms/last_ok_ms/last_error`。仅至少一个有效 `public/time` 样本才更新 `_time_synced_at`，失败不冒充已对齐；`_maybe_sync_time` 复用该方法，connect 失败即抛，后台刷新失败保留旧偏移。`recv_window_ms` 强制上限 30000ms，`OK-ACCESS-TIMESTAMP` 继续 UTC ISO8601 毫秒；`health.time_sync` 增加对齐质量与 `recv_window_ms`。新增 3 项测试（偏移 1234ms 对齐、失败不标记 synced、60s 配置收敛 30s），相关 4 项通过（含 connect 网络失败不重复对时请求）。直连复测（deadline=1.2s、2 样本）：global/us/eea 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；阻塞在获得服务器时钟响应之前（TCP/路由不可达），不是时钟补偿算法问题。
- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- **验证**：本轮最终全量 **pytest 669 passed / 109.58s（0 失败）**；network 相关 **112 passed**；缓存+回测 **114 passed**；UI native **15 passed**；shell T14/T21/T23/T24/T25 **125/125**；T23/T24/T25 复核 **60/60**。区域/时钟改动前完整 **T1–T26 915/915**；改动后相关 **T4/T15/T21/T23/T24/T25/T26 183/183，0 失败**。**不写新哈希/新大小，不宣称已打包或网络达标**。

---

## 17. 策略工坊 v5.3（代码/测试/解耦完成，未打包）

> **状态**：产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

- **策略工坊**：因子工坊更名为**策略工坊**；因子编辑器新增数值参数 `min/max/step` 与 `search_space`，保存后由策略实验室按范围展开候选。
- **策略实验室四标签**：**参数寻优**、**前向验证**、**组合/多腿回测**、**逐笔/订单流回放**。寻优支持目标函数、`max_trials`、训练占比、采样与固定种子；前向验证固定展示训练集前 5 名；组合按初始资金权重独立回测后汇总；回放在后端 normalized events 上播放/暂停/上下步/拖游标/0.25–8× 速度。
- **AI 自动对照寻优**：本地 top 候选 → AI 对照提案 → 同上下文回测 → 多轮选择；全局 best 单调、context 锁定（symbols/timeframe/bars/source/range/risk），**绝不自动保存方案/结果或下单**。
- **API / Bridge**：新增 `POST /api/strategy/optimize`、`forward`、`portfolio`、`replay`、`ai-auto`；Bridge 新增 `optimize_strategy`、`forward_validate_strategy`、`run_portfolio_backtest`、`run_event_replay`、`ai_auto_optimize_strategy`。`save_result` 默认 `false` 且必须为严格布尔值。
- **正确性/安全**：非回环 API 默认拒绝，远程需 `allow_remote=true` + Bearer token；Pine capability token 握手 + seq 请求队列；AI best 单调/context 锁定；真实回放事件不足禁止静默合成；ratio→pct；optimizer 最多保留 top5 完整结果、零基准 `robust=null`；orderflow 溢出显式报错；组合腿去重；导出 `tradingflow.strategy_portfolio.v1` JSON 绑定 payload/result SHA256，变更后必须重跑。
- **解耦成果**：新增 `contracts/strategy.py`、`services/strategy_service.py`、`services/strategy_ai.py`、`backtest/replay_events.py`、`backtest/portfolio_metrics.py`、`native/strategy_search.py`、`native/ai_errors.py`；controller/ai_studio/replay/portfolio/studio 行数下降；`pytest.ini` 隔离 `patches`。
- **审查/性能报告**：[code-review.md](reports/v5.3-decoupling/code-review.md)、[baseline.md](reports/v5.3-decoupling/baseline.md)、[comparison.md](reports/v5.3-decoupling/comparison.md)；功能补丁 [patches/strategy-lab-v5.3/](patches/strategy-lab-v5.3/APPLY.md)（解耦后 39 文件快照，`apply_patch.ps1`）。
- **验证/性能**：最终全量 **pytest 906 passed / 125.38s，0 失败**；策略专项 204、回测兼容 41、UI helper/native+AI 127、安全/Pine 150。性能无实质回退：回测 -0.4~-5.1%、寻优 -1.0%、组合持平、回放 -0.5%、hover -3.4%、pan -3.5%；import 部分 +1.6~6.8%（绝对 2–12ms）。

---

## 18. TradingFlow V5.5（更名 / Logo / Pine / 绘图 / 多图 / 响应式）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> **状态**：产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录因当前工作区路径仍为 `E:\Workcore\polaris-quant`，文档命令使用该实际路径。

- **全工程更名**：Polaris Quant / `polaris` / `POLARIS` → **TradingFlow / `tradingflow` / `TRADINGFLOW`**；Python 包/导入、AppId、exe、配置目录、脚本/打包文件/文档同步改名。新数据目录 `%LOCALAPPDATA%\TradingFlow`；`TRADINGFLOW_DATA_DIR`/`TRADINGFLOW_PORTABLE` 优先，旧 `POLARIS_DATA_DIR`/`POLARIS_PORTABLE` 仅兼容回退；新目录不存在且旧 `%LOCALAPPDATA%\PolarisQuant` 存在时继续使用旧数据目录。
- **新 Logo**：黑底白色原创上升 K 线趋势（网格 + 5 根白 K + 上升箭头）；资源为 `assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`，`scripts/make_icon.py` 可复现。
- **Pine V5.5**：新增 `tradingflow/indicators/pine_stdlib.py`，273 项覆盖 **full 117 / partial 117 / unsupported 39**，unsupported 在静态校验/评估明确报错；新增 `pine_strategy.py`，支持 `strategy()` entry/order/close/exit/cancel、下一 bar 撮合、佣金/滑点、pyramiding/default_qty、部分平仓、权益/交易/订单/指标与 RiskManager。`request.security` 支持多 symbol/HTF/LTF/lookahead/gaps；动态 input、tuple/map、数组动态下标、函数 return 与复杂脚本兼容增强。**不是 TradingView 全量 Pine**；完整清单/样例/边界见 [pine-compatibility.md](reports/v5.5/pine-compatibility.md)。
- **绘图工具**：趋势/水平/矩形/椭圆/斐波那契/文本框/橡皮/删除/选择；拖拽/移动/缩放、Delete/Esc、双击文本；JSON 持久化；颜色/线宽/透明度/填充/线型；用户模板 + 4 内置模板；多品种 overlay（归一化/独立轴、图例开关、共享时间轴）。动态覆盖层不破坏底图缓存。
- **多图网格/多屏**：1/2/4 图，独立 symbol/tf，时间/十字光标/指标同步，detach 跨屏窗口，隐藏格停止轮询；watchlist 默认宽度 220、下限 200–204。
- **响应式**：覆盖 1366×768 / 1536×864 / 1920×1080 / 1180×720 与 DPR 1.0/1.25/1.5；watchlist 窄行省略、order 纵向滚动、dock/backtest/studio/lab/settings/risk 横纵滚动与固定 footer；修复缩放重叠/遮挡。
- **验证**：最终全量 **pytest 983 passed / 139.91s，0 失败**；Pine 专项 **199**；绘图/网格/生命周期 **132**；响应式 **69**；原生 shell T1–T26 915/915，0 失败。
- **交付边界**：V5.5 未打包；未来产物名为 `TradingFlow.exe`、`TradingFlow-<version>-win64-portable.zip`、`TradingFlow-Setup-<version>-win64.exe`、`TradingFlow-<version>-source.zip`、`release/TradingFlow-portable/`、`release/TradingFlow-installer-src/`。当前 `release/` 仍为旧签名产物，旧哈希不适用于未来新产物。

### 18.1 源码解耦（第二轮，2026-12-29）

> 本节为 V5.5 最新阶段；前文 983 passed 为拆分前功能阶段记录。版本仍 **v5.5**，未打包；`release/` 旧签名产物不变；本轮未重新生成源码 ZIP；**48 图不变**。完整报告：[decoupling-round2.md](reports/v5.5/decoupling-round2.md)；34 个新模块清单见 [docs/02-modules.md](docs/02-modules.md) §35.5。

- **总体结果**：16 个最大核心文件合计 **62,979 → 37,575 行**（-25,404，-40.3%）；新增 **34 个功能模块**（约 27,052 行，含 docstring/类型/回导）；`tradingflow/` Python 文件 **97 → 131**；全量 pytest **983 → 1,276 passed**。总代码行数约 100.3k → 101.9k（+1.6%，来自模块头/`__all__`/回导与兼容层）；核心单文件显著变小、职责边界更清晰。
- **核心文件拆分前后**：

| 原文件 | 拆分前 | 拆分后 | 新模块合计 | 变化 |
|---|---:|---:|---:|---:|
| `native/chart.py` | 10,557 | 8,782 | 1,992 | -1,775 (-16.8%) |
| `native/studio.py` | 8,158 | 4,858 | 3,473 | -3,300 (-40.5%) |
| `indicators/pine_full.py` | 6,606 | 652 | 6,035 | -5,954 (-90.1%) |
| `native/backtest_view.py` | 4,736 | 2,654 | 2,206 | -2,082 (-44.0%) |
| `adapters/okx.py` | 4,528 | 3,139 | 1,497 | -1,389 (-30.7%) |
| `services/controller.py` | 3,745 | 2,506 | 1,316 | -1,239 (-33.1%) |
| `native/dialogs.py` | 3,462 | 1,430 | 2,140 | -2,032 (-58.7%) |
| `native/main_window.py` | 3,668 | 2,871 | 876 | -797 (-21.7%) |
| `native/order_panel.py` | 2,432 | 2,017 | 461 | -415 (-17.1%) |
| `live/engine.py` | 2,204 | 1,789 | 470 | -415 (-18.8%) |
| `native/studio_graph.py` | 2,300 | 1,915 | 496 | -385 (-16.7%) |
| `native/strategy_lab.py` | 2,141 | 528 | 1,734 | -1,613 (-75.3%) |
| `native/ai_indicator_dialog.py` | 2,144 | 2,010 | 160 | -134 (-6.2%) |
| `indicators/pine_engine.py` | 2,368 | 1,420 | 1,030 | -948 (-40.0%) |
| `services/ai_studio.py` | 1,828 | 507 | 1,468 | -1,321 (-72.3%) |
| `native/dock_tabs.py` | 2,102 | 497 | 1,698 | -1,605 (-76.4%) |

- **关键拆分**：`chart.py→chart_math.py / chart_drawing_mixin.py`；`studio.py→studio_helpers/factor_edit_dialog/studio_cards`；`pine_full.py→pine_parser/pine_runtime`；`backtest_view.py→backtest_view_helpers/backtest_equity_curve/backtest_ai_dialogs`；`okx.py→okx_transport.py`；`controller.py→controller_klines/controller_market/controller_helpers`（mixin）；`dialogs.py→dialog_common/settings_dialog`；`main_window.py→chart_toolbar/main_window_chrome/main_window_popouts`；`order_panel.py→leverage_popup/order_panel_helpers`；`live/engine.py→engine_helpers/engine_orders`（仅杠杆 mixin，订单核心未改）；`studio_graph.py→studio_graph_widgets/studio_graph_helpers`；`strategy_lab.py→strategy_lab_panel/strategy_lab_helpers`；`ai_indicator_dialog.py→ai_indicator_helpers`；`pine_engine.py→pine_engine_parser`；`ai_studio.py→ai_studio_helpers/ai_studio_prompts`；`dock_tabs.py→dock_strategy_page/dock_depth_page/dock_logs_page`。
- **兼容性**：原模块显式回导全部被移动的公开/私有名字、`__all__` 不变；`AppController`/`MainWindow`/`LiveEngine` 通过 mixin 获得方法，类名/构造签名/public 方法不变，状态仍在原 `__init__`；`okx`/`ai_studio` 模块级 `__setattr__` 同步新模块名字，兼容模块级 monkeypatch（`_ISSUED_IDS` 为同一 set）；`strategy_lab` 末尾延迟注入 `AIAutoOptimizeDialog`；`controller.py` 删除被后定义覆盖的重复无参 `_live_state()` 死方法，保留生效的 `_live_state(key)`。
- **验证**：`compileall tradingflow` 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 **293 项**；14 个重构模块独立子进程 import 全部 rc=0；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；`scripts/verify_dist.py` 必检清单已补 34 个新模块与 15 个新测试。
- **风险/边界**：被移动类/函数 `__module__` 指向新模块（仓库内无依赖旧模块字符串的逻辑）；被移动函数从新模块全局解析依赖，`okx`/`ai_studio` 已做同步兼容，其它模块现有测试未发现对已移动 helper 的模块级重绑定；`chart.py`（约 8.8k，绘图已拆出 50 个方法）、`studio.py`（约 4.9k）、`okx.py`（约 3.1k）仍较大；`live/engine.py` 仅保守拆杠杆/纯 helper，下单、平仓、风控、结算、策略循环未改；无 git 仓库，使用 `.tools/v55_5_pre_decouple` 快照与 AST 对比校验。详见 [RISK_DISCLOSURE.md](RISK_DISCLOSURE.md) §16.1。

- **附带修复**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。

---

**签名：TakyTokoya**
