# TradingFlow · 交易终端 — 更新日志（v1 → v5.5；当前未打包）

> **当前源码迭代（2026-12-29）**：产品版本 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成（含第二轮源码解耦）、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 章节见下方（源码解耦第二轮见「源码解耦（第二轮，2026-12-29）」）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本 **1.0.0**，发行基线 **v5.2.1**；**策略工坊 v5.3 代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**。不打包、不运行程序，最终打包等待指令；`release/` 旧签名产物与旧发布说明未改。

> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本仍为 **1.0.0**，发行迭代为 **v5.2.1**。本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**；按用户指令**不打包、不运行程序，最终打包等待指令**。`release/` 现有签名产物与旧 `RELEASE_NOTES-1.0.0.md` 保持不动，不写新哈希/新大小。下文旧“最终重建/已发布”为历史基线，不代表本轮优化已打包。

> 适用产品：TradingFlow（TradingFlow 交易终端）Windows 10/11 x64 原生桌面版。
> 本文件记录 **从 v1 原生改版到 v5.1（已发布）/ v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）** 的完整演进（v1.0 → v2.0 → v3.0 → v3.1 → v3.2/v3.2b → v4.0 → v4.1 → v4.2 → v4.3 → v4.4 → v4.5 → v4.6 → v5.0 → v5.1）；每版的“验证”数字是**当时发布验收记录**（测试基线随版本变化，不应当作跨版本性能对比）。详细验收证据见 [docs/07-packaging.md](docs/07-packaging.md)、`release/RELEASE_NOTES-1.0.0.md`、`release/SHA256SUMS.txt` 与 `docs/CUSTOM_INDICATORS_GUIDE.md`。
>
> **版本命名**：产品的**内部版本号始终为 `1.0.0`**（见 `tradingflow/version.py` 的 `__version__`）；`v1`…`v5.1` 是**发布迭代名**（亦称“发布代号/阶段名”），用于区分功能与验收批次。`v5.2.1` 为当前发行迭代；**V5.2.1 优化计划实施**为当前源码迭代（代码完成、自动化回归中、未打包，最终打包等待指令）；旧“最终重建”记录保留为历史基线；`v4.6`、`v5.0` 等旧名称保留在文档/截图中。
>
> **日期**：除特别说明外为 2026-12-25/26 的本机开发与验收日期（v5.2 已最终重建（2026-12-27 第 2 次）：2026-12-27）；未保留精确时刻的写“2026-12-26（阶段）”或省略时刻，不补造时间。

## 版本总览

| 迭代 | 日期 | 主题 | 关键验证（当时记录） |
|---|---|---|---|
| v5.5 TradingFlow | 2026-12-29 | 全工程更名/新 Logo/Pine V5.5/绘图工具/左侧绘图工具栏/F2工作区全屏/全屏方向键/OHLC吸附/工作区全屏范围纠正/吸附范围与全屏放大修复/多图多屏/响应式/**源码解耦（第二轮）** | 第二轮解耦后 pytest **1,276 passed / 155.06s**（拆分前 983）；新增拆分回归 15 文件 293 项；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**（此前与 pytest 并发时曾 914/915，T18 单跑 104/104 后重跑通过）；**未打包**；48 图不变 |
| v5.3 策略工坊 | 2026-12-29 | 参数寻优/前向验证/组合/逐笔回放/AI 自动对照；API/Pine/API 安全修复；解耦 | pytest **906 passed / 125.38s**；策略 204；性能无实质回退；**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**；48 图不变 |
| v5.2.1 优化计划实施 | 2026-12-28 | 实盘安全、缓存完整性/只读、控制器一致性、网络 transport、UI/异步生命周期；**代码完成，未打包** | pytest **669 passed / 109.58s**；network 112；缓存+回测 114；UI native 15；T14/T21/T23/T24/T25 125/125；区域/时钟改动前 T1–T26 915/915；改动后相关 183/183；网络 P50/P95 **未达标**；48 图不变 |
| v1.0 | 2026-12-25 | 原生改版重建：PySide6 / QPainter / MT5 Light；去掉浏览器与 Web UI | pytest 232；verify 4 目标 0/0；smoke 58 PASS；9 图（01–09） |
| v2.0 | 2026-12-26 | 2,135 全量标的浏览器、交易所/智能体 API 设置、AI 回测分析、独立窗口/延迟 | pytest 244；native shell 323；studio v2 71；17 图（01–17） |
| v3.0 | 2026-12-26 | 图表增强：锁定价格区间、悬停 OHLC、本地 MA/EMA/BOLL + 副图 MACD/RSI/KDJ/ATR、`⚙ 指标` | pytest 244；chart v3 197；T13 59 |
| v3.1 | 2026-12-26 | OKX 双向持仓 `long_short_mode` 自动识别与两腿 hedge | test_okx 58、hedge 13；pytest 271 |
| v3.2 / v3.2b | 2026-12-26 | 自动代理、HTTP/1.1 长连接池并发、真实 live 只读探测 | 真实并发只读 12/12、首轮最大 448.1ms；proxy 9 项 |
| v4.0 | 2026-12-26 | AI 优化、图形化关联、AI 自定义指标、OKX 实际杠杆同步 | pytest 327；shell 531；studio 413；chart v4 130；25 图 |
| v4.1 | 2026-12-26 | AI 生成 formula 因子、杠杆悬浮选择 | pytest 351；shell 615；studio 242；30 图 |
| v4.2 | 2026-12-26 | 本地因子库、图形多选右键关联、回测范围、K 线倒放 | pytest 363；shell 674；studio 316；chart v5 153；36 图 |
| v4.3 | 2026-12-26 | 回测同步实盘 OKX 行情、全部历史 300k | pytest 391；shell 712；chart v6 90；40 图 |
| v4.4 | 2026-12-26 | 回测范围上限 1,000 → 16,000 根；16k 拉取加速 | pytest 393；T18 68；shell 723；16k×4 184.5s；41 图 |
| v4.5 | 2026-12-26 | 回测性能：日志缓冲 + 行情缓存（GPU 未启用） | pytest 398/77.40s；16k×4 88.5s → 20.7s；41 图不变 |
| v4.6 | 2026-12-26 | 年化收益、多仓/空仓分别盈利、12 张指标卡 | pytest 400/85.00s；shell 743（T18 88）；42 图 |
| v5.0 | 2026-12-26 | 自定义指标中心（Pine v6/JSON/社区 23/AI）、内置 43、因子公式页/库、社区调用、K 线缓存、本地优先回测 | pytest 509；shell 787（T18 98、T20 34）；chart v7 165；studio 225；47 图 |
| v5.1 | 2026-12-26 | `ta.supertrend`+元组解构、公式单个比较、12 运算符卡、因子公式页大修与 FactorEditDialog 联动、`＋ 公式因子` | pytest 515/92.41s；shell 788（T20 35）；chart 165；studio 381/22.7s；48 图 |
| v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试） | 2026-12-27 | Pine 字符上限解除+结构放宽+15s；回测页整页滚动/小窗；**风控设置中心可编辑**（22 项=17 滑块+17 数值输入+3 开关+2 枚举下拉/OKX 30 次/秒依据/锁定/热更新；第 9 轮新增每次下单仓位与订单模式 8 项）；**独立窗口自动最小化+关闭恢复默认比例**；**回放控制条头部化+指标即时演算+300 根预热**；**回测权益曲线多空开平点+上方多空持仓线段**；**完整 Pine v6 支持 + K 线绘图对象（SMC 通过/加入/绘制）** | pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（lead 最终复跑；原 521 全过）；**T11 44、T18 104、T21 32、T1–T20 801、T1–T21 833、T22 10、T23 23、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**；chart 165、studio 381、48 图不变；已最终重建（2026-12-27 第 2 次） |

---

## V5.2.1 优化计划实施 — 2026-12-28（代码完成，自动化回归中，未打包）

> **状态口径**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**不打包、不运行程序，最终打包等待指令**。`release/` 旧签名产物/旧发布说明未改；**48 图不变**；不声明新哈希或新大小。

### 实盘安全

- `controller.set_mode("live")` 同模式幂等；重建前 `stop()`/`join()` 旧引擎，失败不留孤儿。
- `LiveEngine` 异步平仓保存 pending context；终态按最终累计 `filled_qty` 幂等结算一次，部分成交后撤单也结算。
- `circuit_breaker_enabled=false` 时 `MAX_DRAWDOWN` 不熔断，`true` 正常；正冷却在**到期且权益高于熔断触发权益**后惰性自动解除，重置峰值/连亏/订单窗口；`0` 仅手动。
- 网络 502/429/404/409/400/503 统一映射；health/bootstrap/root 增加 `release_name="v5.2.1"`，`__version__` 仍 `1.0.0`。

### 缓存完整性与只读

- 进程级 per-key `RLock`（弱引用 + 4096 软上限）供 full 读改写/live flush 共用。
- CSV 可解析但 meta `count/first_time/last_time/csv_bytes` 不一致 → `history_complete=false` 并写 `.meta.evidence.json`（最多 4）；仅完全匹配 backup/legacy 才恢复 `hc=true`。
- hot/full 按 `TF_MS` 检查内部连续，有洞 `hc=false`；full 缺失由 hot 恢复 `hc=false` 底稿；`load_full_live_view` 纯内存合并永不写盘；`load/load_tail(persist=False)` 只读。
- `read_klines_cached` 所有 save 前校验非空/覆盖目标/末根不倒退/连续；空/不足 fetch 不刷新 `last_sync_ms/hc`；`max_bars` 统一；旧 JSON 迁移成功后删除；锁/告警集合有上限。
- load/load_live/view 返回 `offline/stale/cache_age_ms/last_ok_ms/last_sync_ms`。

### 控制器一致性

- 内存 cache key 加入 `all_history`，普通 300k 与 all 分离，非 OKX all 仍 10k；live bars 与 `ok_seq` 在同一 per-key 锁内读取。
- `_live_tail_target` 受 `max_bars/live_tail_bars`；cold full save 失败保留 hot 并告警；flush full 缺失调 `ensure_full_from_live`；flush 失败不清 `since_flush`。
- payload/get_klines 透传 `offline/stale/cache_age_ms/last_ok_ms`；离线缓存 `source="okx_cache"`；回测 `DataSourceError` 统一映射。

### 网络传输

- `okx.py`：auto 路由健康竞速/60s 刷新/故障切换、并行本地代理探测总预算 0.45s、共享 `SSLContext`、DNS 缓存 + deadline、默认 IPv4、`TCP_NODELAY`、1.8s 单请求总 deadline、GET 陈旧重试共享预算、POST 单次、统一 public/private 令牌桶、细分指标、并行 connect、warmup 超时回收、时间中点 + 多样本中位数。
- `okx_ws.py`：复用 REST direct/proxy 路由（自行 CONNECT + socket）、REST 兜底、动态 subscribe/unsubscribe。
- `network_transport` 默认：`enabled=true`、`route_mode="auto"`、`request_deadline_sec=1.8`、`route_race_timeout_sec=0.45`、`proxy_probe_budget_sec=0.45`、`proxy_refresh_sec=60`、`dns_cache_sec=300`、`force_ipv4=true`、`stale_get_retries=1`、`connect_parallel=true`、`time_sync_samples=3`、`time_sync_interval_sec=600`、`time_offset_threshold_ms=30000`、`ws_dynamic_subscriptions=true`、`rate_limit_enabled=true`。
- 回退：`transport_optimizations:false` 或 `network_transport.enabled:false`；`route_mode:"legacy"`；显式 proxy URL 严格代理，只有 `auto` 才竞速。
- 指标：`health.network` 暴露 `route/source/direct/sample_count/p50_ms/p95_ms/last/transport/adapter/rate_limit`；transport 细分 `dns_ms/connect_ms/tls_ms/ttfb_ms/total_ms`。
- **官方 API 对照 / 区域域名**：新增 `api_region: global|us|eea` 与 `region_endpoints`；美国/澳大利亚 REST=`https://us.okx.com`、WS=`wss://wsus.okx.com/...`（demo `wsuspap.okx.com`），欧盟 REST=`https://eea.okx.com`、WS=`wss://wseea.okx.com/...`（demo `wseeapap.okx.com`），global 保持 `openapi.okx.com` / `ws.okx.com` / `wspap.okx.com`。显式 REST/WS 覆盖优先，非法 region 联网前 `INVALID_CONFIG`；`okx_source` 支持区域/端点/transport 覆盖，`health`/`_public_env` 返回对应端点。WS 8443 公网 2026-10-31、Colo 2026-11-16 下线，所有区域统一 443，旧 `:8443` 自动规范化。REST 时间戳保持 UTC ISO8601 毫秒，`recv_window_ms=30000` 对应官方 30 秒；对时仅成功后按 600s/偏移≥30s且间隔≥30s刷新，失败不阻断私有请求；Key 权限/IP 绑定/闲置删除由 OKX 账户侧管理。新增官方 6 组端点、8443 规范化、显式覆盖、非法 region 测试，network 相关 **112 passed**。
- **真实网络未达标**：直连 OKX `public/time` 5/5 均 1.8s 超时，P50 **1807.913ms** / P95 **1815.945ms**，HTTP code 全 null，`connect_ms≈1799.983ms`；DNS 8.763ms 返回 `169.254.0.2`，该 IP TCP 443 2002.24ms 超时；auto 仅发现 direct。**P50≤200 / P95≤400 未达标，不能宣称达标**；先排查 TUN/VPN/路由/DNS，不能放大 deadline 伪装。loopback 基线 P50 0.298ms / P95 0.525ms。

### UI / 异步生命周期 / 清理

- `bridge.run_async` 信号不再 parent owner，weakref + `destroyed` 取消；新增 `shutdown_async(timeout_ms)` / `pending_async_count()`，主窗口 shutdown 调用。
- Pine 子进程 spawn 后立即登记，25ms `QTimer` 非阻塞握手，超时 12s→3s；失败 terminate+join 并回退线程池。
- 离线/陈旧徽标“离线缓存/数据延迟”；`last_ok_ms` 按 epoch、`cache_age_ms` 按年龄，缺省阈值 `max(5s,3×TF)`，旧 payload 兼容。
- Pine `_fm`/表格几何缓存（96 单元格 1.3831ms→0.0595ms，23.24×）；删 `_drag_moved` 只写不读、无效 try/finally/pass；提取 `_indicator_context_sig`；全局锁/告警/live maps 有界。

### 验证与边界

- **时钟补偿对齐**：新增 `OkxExchange.align_api_clock(samples=3, force=True)`；每样本记录发送/接收本地时间，以 `(sent+received)/2` 中点估算服务器偏移，多样本中位数 + MAD 抖动 + RTT；返回 `ok/samples/offset_ms/jitter_ms/rtt_ms/last_ok_ms/last_error`。仅至少一个有效 `public/time` 样本才更新 `_time_synced_at`，失败不冒充已对齐；`_maybe_sync_time` 复用该方法，connect 失败即抛，后台刷新失败保留旧偏移。`recv_window_ms` 强制上限 30000ms，`OK-ACCESS-TIMESTAMP` 继续 UTC ISO8601 毫秒；`health.time_sync` 增加对齐质量与 `recv_window_ms`。新增 3 项测试（偏移 1234ms 对齐、失败不标记 synced、60s 配置收敛 30s），相关 4 项通过（含 connect 网络失败不重复对时请求）。直连复测（deadline=1.2s、2 样本）：global/us/eea 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；阻塞在获得服务器时钟响应之前（TCP/路由不可达），不是时钟补偿算法问题。
- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- 本轮最终全量 **pytest 669 passed / 109.58s（0 失败）**；network 相关 **112 passed**；缓存+回测 **114 passed**；UI native **15 passed**；shell T14/T21/T23/T24/T25 **125/125**；T23/T24/T25 复核 **60/60**。
- 区域/时钟改动前完整 **T1–T26 915/915**；改动后相关 **T4/T15/T21/T23/T24/T25/T26 183/183，0 失败**；**48 图不变**。
- 真实下单/私有交易、真实 set-leverage、安装/卸载仍未验收；网络延迟目标未达标；本轮未打包。

---

## 策略工坊 v5.3 — 2026-12-29（代码/测试/解耦完成，未打包）

> 产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

### 功能

- **策略工坊**：因子工坊更名；因子编辑器新增 `min/max/step` + `search_space`。
- **策略实验室四标签**：参数寻优、前向验证、组合/多腿回测、逐笔/订单流回放；回放支持播放/暂停/上下步/游标/0.25–8× 速度。
- **AI 自动对照寻优**：本地 top → AI 对照 → 同上下文回测 → 多轮单调最优；context 锁定，绝不自动保存/下单。
- **API/Bridge**：新增 `POST /api/strategy/optimize`、`forward`、`portfolio`、`replay`、`ai-auto`；Bridge 新增 `optimize_strategy`、`forward_validate_strategy`、`run_portfolio_backtest`、`run_event_replay`、`ai_auto_optimize_strategy`；`save_result` 默认 false。

### 正确性与安全

- 非回环 API 默认拒绝；远程需 `allow_remote=true` + Bearer token（`api_token` 或 `TRADINGFLOW_API_TOKEN`），除 health 外鉴权。
- Pine capability token 握手 + seq 请求映射/deferred 队列/乱序排空/逐请求超时。
- AI best 单调 + context 锁定；真实回放事件不足禁止静默合成；ratio→pct；normalized events。
- optimizer 最多保留 top5 完整结果；零基准 `robust=null`；orderflow 溢出 `NUMERIC_OVERFLOW`；组合去重 + payload/result SHA256 绑定。

### 解耦与验证

- 新增 `contracts/strategy.py`、`services/strategy_service.py`、`services/strategy_ai.py`、`backtest/replay_events.py`、`backtest/portfolio_metrics.py`、`native/strategy_search.py`、`native/ai_errors.py`；controller/ai_studio/replay/portfolio/studio 行数下降；`pytest.ini` 隔离 patches。
- 报告：`reports/v5.3-decoupling/code-review.md`、`baseline.md`、`comparison.md`；补丁：`patches/strategy-lab-v5.3/`（解耦后 39 文件快照，`apply_patch.ps1`）。
- 最终全量 **pytest 906 passed / 125.38s，0 失败**；策略 204、回测兼容 41、UI helper/native+AI 127、安全/Pine 150。性能无实质回退：回测 -0.4~-5.1%、寻优 -1.0%、组合持平、回放 -0.5%、hover -3.4%、pan -3.5%；import 部分 +1.6~6.8%（绝对 2–12ms）。

---

## TradingFlow V5.5 — 2026-12-29（更名 / Logo / Pine / 绘图 / 多图 / 响应式；未打包）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> 产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录仍为 `E:\Workcore\polaris-quant`。

### 更名与 Logo

- Polaris Quant / `polaris` / `POLARIS` → **TradingFlow / `tradingflow` / `TRADINGFLOW`**；Python 包/导入、AppId、exe、配置目录、脚本/打包文件/文档同步改名。
- 新数据目录 `%LOCALAPPDATA%\TradingFlow`；`TRADINGFLOW_DATA_DIR`/`TRADINGFLOW_PORTABLE` 优先，旧 `POLARIS_DATA_DIR`/`POLARIS_PORTABLE` 仅兼容回退；新目录不存在且旧 `%LOCALAPPDATA%\PolarisQuant` 存在时继续使用旧数据目录。
- 新 Logo：黑底白色原创上升 K 线趋势（网格 + 5 根白 K + 上升箭头）；`assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`；`scripts/make_icon.py` 可复现。

### Pine V5.5

- 新增 `tradingflow/indicators/pine_stdlib.py`：273 项覆盖 **full 117 / partial 117 / unsupported 39**；unsupported 在静态校验/评估明确报错，不静默返回伪数值。
- 新增 `tradingflow/indicators/pine_strategy.py`：`strategy()` entry/order/close/exit/cancel、下一 bar 撮合、佣金/滑点、pyramiding/default_qty、部分平仓、权益/交易/订单/指标与 RiskManager。
- `request.security` 支持多 symbol/HTF/LTF/lookahead/gaps；动态 input、tuple/map、数组动态下标、函数 return、复杂脚本兼容增强。
- **不是 TradingView 全量 Pine**；完整清单/样例/边界见 [pine-compatibility.md](reports/v5.5/pine-compatibility.md)。

### 绘图 / 多图 / 响应式

- 绘图工具：趋势/水平/矩形/椭圆/斐波那契/文本框/橡皮/删除/选择；拖拽/移动/缩放、Delete/Esc、双击文本；JSON 持久化；颜色/线宽/透明度/填充/线型；用户模板 + 4 内置模板；多品种 overlay（归一化/独立轴、图例开关、共享时间轴）；动态覆盖层不破坏底图缓存。
- 多图网格/多屏：1/2/4 图、独立 symbol/tf、时间/十字光标/指标同步、detach 跨屏、隐藏格停轮询；watchlist 默认 220、范围 200–204。
- 响应式：1366×768 / 1536×864 / 1920×1080 / 1180×720，DPR 1.0/1.25/1.5；窄行省略、纵向滚动、横纵滚动 + 固定 footer；修复缩放重叠/遮挡。

### 源码解耦（第二轮，2026-12-29）

- **规模**：16 个最大核心文件合计 **62,979 → 37,575 行**（-25,404，-40.3%）；新增 **34 个功能模块**（约 27,052 行，含 docstring/类型/回导）；`tradingflow/` Python 文件 **97 → 131**。总代码行数约 100.3k → 101.9k（+1.6%，来自模块头/`__all__`/回导与兼容层）；**版本仍 v5.5，未打包**，`release/` 不变，本轮未重新生成源码 ZIP，48 图不变。
- **关键拆分**：`chart.py→chart_math.py / chart_drawing_mixin.py`；`studio.py→studio_helpers/factor_edit_dialog/studio_cards`；`pine_full.py→pine_parser/pine_runtime`；`backtest_view.py→backtest_view_helpers/backtest_equity_curve/backtest_ai_dialogs`；`okx.py→okx_transport.py`；`controller.py→controller_klines/controller_market/controller_helpers`（mixin）；`dialogs.py→dialog_common/settings_dialog`；`main_window.py→chart_toolbar/main_window_chrome/main_window_popouts`；`order_panel.py→leverage_popup/order_panel_helpers`；`live/engine.py→engine_helpers/engine_orders`（仅杠杆 mixin，订单核心未改）；`studio_graph.py→studio_graph_widgets/studio_graph_helpers`；`strategy_lab.py→strategy_lab_panel/strategy_lab_helpers`；`ai_indicator_dialog.py→ai_indicator_helpers`；`pine_engine.py→pine_engine_parser`；`ai_studio.py→ai_studio_helpers/ai_studio_prompts`；`dock_tabs.py→dock_strategy_page/dock_depth_page/dock_logs_page`。
- **兼容性**：原模块显式回导全部旧名字、`__all__` 不变；`AppController`/`MainWindow`/`LiveEngine` mixin 不改 public API，状态仍在原 `__init__`；`okx`/`ai_studio` 模块级 `__setattr__` 同步传输层/helper 名字，兼容模块级 monkeypatch（`_ISSUED_IDS` 为同一 set 对象）；`strategy_lab` 末尾延迟注入 `AIAutoOptimizeDialog`；`controller.py` 删除被后定义覆盖的重复无参 `_live_state()` 死方法，保留生效的 `_live_state(key)`。
- **验证**：`compileall tradingflow` 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 **293 项**；14 个重构模块独立子进程 import 全部 rc=0；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；`scripts/verify_dist.py` 必检清单已补 34 个新模块与 15 个新测试。
- **风险/边界**：被移动类/函数 `__module__` 指向新模块（仓库内无依赖旧模块字符串的逻辑）；被移动函数从新模块全局解析依赖，`okx`/`ai_studio` 已做同步兼容，其它模块现有测试未发现对已移动 helper 的模块级重绑定；`chart.py`（约 8.8k，绘图已拆出 50 个方法）、`studio.py`（约 4.9k）、`okx.py`（约 3.1k）仍较大；`live/engine.py` 仅保守拆杠杆/纯 helper，下单、平仓、风控、结算、策略循环未改；无 git 仓库，使用 `.tools/v55_5_pre_decouple` 快照与 AST 对比校验。详见 [decoupling-round2.md](reports/v5.5/decoupling-round2.md)；完整模块清单见 [docs/02-modules.md](docs/02-modules.md) §35.5。

- **附带修复**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。

### 验证与边界

- **验证（第二轮源码解耦后最新）**：全量 **pytest 1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分测试文件 293 项；compileall 通过；14 个重构模块独立 import 全部成功；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915。V5.5 功能阶段记录：Pine 专项 199；绘图/网格/生命周期 132；响应式 69；此前 T1–T26 915/915。
- 未来产物名为 `TradingFlow.exe`、`TradingFlow-<version>-win64-portable.zip`、`TradingFlow-Setup-<version>-win64.exe`、`TradingFlow-<version>-source.zip`、`release/TradingFlow-portable/`、`release/TradingFlow-installer-src/`；当前未生成，旧 release 哈希不适用于未来新产物。

---

## v1.0 — 2026-12-25：原生改版重建

**主题**：从“本地 HTTP + 浏览器 Web UI”重建为 **PySide6（Qt Widgets）+ QPainter 原生桌面终端**；内部版本号仍为 `1.0.0`。

### 新增 / 重建

- **原生主窗口**：MT5 Light 白色终端风格；独立 `TradingFlow.exe`，**不依赖 Chrome/Edge/浏览器**，不加载网络字体/CDN/网页；`/api/*` 仅保留为 `--no-open`/`--api` 自动化模式。
- **MarketChart（QPainter）**：K 线 + 成交量、连续无级缩放时间跨度、`Shift`+滚轮调蜡烛实体宽度、右侧价格轴滚轮调 K 线高度、左键拖拽同时平移 X/Y、双击/`R` 重置；十字光标与价时标尺；K 线/深度图切换（`D`）。
- **交易面板**：下单票（市价/限价、开多/开空/平多/平空、二次确认）、持仓/委托/账户、撤单；**实盘总开关 + 自动交易 + 模式隔离**等安全闸门。
- **研究与回测**：因子工坊（方案库、因子定义、ALL/ANY 信号逻辑、JSON 源码）、回测报告（指标卡、权益曲线、交易明细）、策略因子面板、方案库、自选/收藏分组、运行日志、设置、帮助。
- **数据与适配器**：OKX API v5 适配器（签名、demo header、ctVal、错误映射、WS 降级）、Paper 模拟所、风控、数据目录；扩展接口（K 线数据源/交易所适配器/外部指标）保留。
- **清理**：移除静态 Web UI、Chrome 启动参数与浏览器相关配置；移除 Footprint/Heatmap 绘制与 UI（`tradingflow/live/depth.py` 只保留合成盘口/逐笔兜底）。

### 验证（v1 构建基线）

- `build_all.ps1` exit 0；`verify_dist.py` **4 目标 0 error / 0 warning**；`smoke_test_dist.py` **58 PASS / 0 FAIL**；`test_installer` 79 PASS / 1 FAIL（仅 HKCU 静默安装，安装/卸载未验收）。
- `pytest` **232 passed**；原生自测：chart `run_checks` 206/206、`edge_cases` 100/100、QA14 14/14、QA17 17/17；studio legacy v1 166/166。
- 截图 **9 张（01–09）**。

### 升级提示

- v1 是**架构级重建**：旧 `app.json` 的 `browser*`/`open_ui_on_start` 与旧 `ui.json` 的 `level2` 块不再使用，可忽略或手动清理；没有 `--app` 或“自动打开浏览器”行为。
- 这是新原生架构；旧 Web 版不再作为交付物。首次使用默认 Paper + Synthetic；OKX 公共只读行情在后续版本继续实测，**真实下单/私有交易未验收**。

---

## v2.0 — 2026-12-26：全量标的、API 设置、AI 分析与工作区

### 新增 / 改进

- **2,135 个 OKX 产品目录**：`config/instruments.json`（SPOT 1,260 / SWAP 573 / FUTURES 302）；`全部标的 2,135` 浏览器（搜索/类型筛选/自选/双击激活/重启恢复）；**仅 558 个 USDT 线性永续可交易**，其余仅行情并返回 `INSTRUMENT_NOT_TRADABLE`。
- **设置 8 页**：新增 **交易所 API**（Paper/OKX、demo/live、Key/Secret/Passphrase 掩码、测试连接、保存并应用 → `secrets.local.json`）与 **智能体 API**（OpenAI 兼容 → `ai.local.json`；凭证不回显、不写日志、不进发布/源码包）。
- **AI 回测分析**：回测报告 `AI 分析` → 中文结构化 Markdown（可复制/保存、按 result 缓存、未配置指引、合成数据徽标）；mock 通过；真实模型在 v4.1 起验证部分路径。
- **工作区增强**：7px 分隔条可拖/持久化；Dock 330、回测报告 380；四卡 + Watchlist/OrderPanel/Chart 支持 `⧉ 独立窗口`；footer **API 延迟角标**（OKX/Paper/回测离线）。
- **源码包**：`TradingFlow-1.0.0-source.zip` 纳入发布。

### 验证

- pytest **244 passed**（旧 232 + `test_v2_backend.py` 12）；native shell **323/323**（T1–T12；T9 浏览器 36、T10 API 设置 28、T11 独立窗拖动 37、T12 延迟 15）；studio v2 71/71；chart 206 + edge 100 回归。
- 新增截图 10–14，更新 01/02/04/06/08/09，共 **17 张**；真实 OKX 公共只读行情已实测。
- 安装/卸载仍未验收；真实下单/私有交易未验收。

### 升级提示

- 新增 `config/instruments.json`（随包）；旧数据目录可继续使用，设置页会把新密钥写入 `secrets.local.json`/`ai.local.json`（环境变量优先）。
- `ui.json` 新增延迟/独立窗口相关状态；旧键可忽略。

---

## v3.0 — 2026-12-26：图表增强（锁定价格区间 / 悬停 OHLC / 本地指标）

### 新增 / 改进

- **价格范围模式**：默认 **`locked`（锁定初始区间）**——打开/重置时按默认可见窗口 high/low + 8% padding 锁定，平移/时间缩放不再重算 Y 比例；另支持 `all`（全部数据固定）与 `visible`（旧行为），可在 `指标设置` 切换。
- **悬停 OHLC 图例**：时间/开高低收/涨跌/振幅/量/指标值；**未完成 K 线不显示收盘价**并标 `未完成 · 形成中`。
- **本地指标**：MA/EMA/BOLL 主图叠加；副图 MACD（默认）/RSI/KDJ/ATR/无；K 线右上角 **`⚙ 指标`** → `指标设置`（参数校验、即时重绘、保存 `ui.chart`）。
- 指标仅显示/研究参考，不参与策略/回测。

### 验证

- pytest **244 passed**（无新增 pytest；无回归）；chart `v3_checks` 197/197；T13 指标设置 59/59 + v2 323 回归；T14 图表真联调断言通过。
- 新增 `15-indicators-settings.png`、`16-indicators-chart.png`、`17-hover-incomplete-ohlc.png`；替换 01/02/04/06/08/09 为 v3 新版；**17 张**。
- 真实 live 只读在 v3.2 已实测（未下单）；真实下单未验收。

### 升级提示

- 若偏好旧行为，把 `ui.chart.price_range_mode` 改为 `visible`；旧 `ui.chart` 配置缺少的新键会用默认值补齐（`locked`、MA/EMA/BOLL/副图参数等）。
- 默认副图从旧设定切到 **MACD**；可在 `⚙ 指标` 改回。

---

## v3.1 — 2026-12-26：OKX 双向持仓 `long_short_mode`

### 新增 / 改进

- `exchanges.json.okx.pos_mode` 默认 **`"auto"`**：自动识别 `net_mode` 与 `long_short_mode`（以账户 `posMode` 为准；未知模式才报错）。
- long_short：每单必传 `posSide`、**不送 `reduceOnly`**；同标的可同时持多/空两腿；`平多`/`平空` 按腿精确平、不自动平另一腿；开仓风控按两腿 **gross** 合计；策略/止损止盈按 `(symbol, side)` 独立。
- net 模式行为不变。

### 验证

- `test_okx.py` 扩至 58（+5：posMode auto-detect、hedge payload、legacy/order 映射）；新增 `test_hedge_engine.py` 13；全量 pytest 随 v3.2 一起到 **271 passed**。
- 截图仍 **17 张**（无新增）。

### 升级提示

- 无需去 OKX 改持仓模式；如配置与账户实际不符，`auto` 会自动适配并 warn。**真实 long_short 账户只读已实测；真实下单未验收。**

---

## v3.2 / v3.2b — 2026-12-26：自动代理、并发连接池与低延迟

### 新增 / 改进

- **`okx.proxy="auto"`**：显式配置 → 环境变量（含 `NO_PROXY`）→ Windows 系统代理 → 本机常见 HTTP 代理端口 CONNECT 探测 → 直连；`direct`/`off` 强制直连；**不支持 SOCKS5**；`health.proxy`/`proxy_source` 脱敏。
- **v3.2b 并发热修**：线程安全共享 `http.client` 连接池（借出/归还、同一连接同时只服务一个请求、最多 8 条/目标）+ `connect()` 后 `warmup(count=5)`；默认 transport 改为 **HTTP/1.1 长连接复用**（空闲 40s 重建；GET/HEAD 断连安全重试 1 次，**POST 永不自动重试**）。
- 真实 live 只读实测（未下单）：自动代理 `127.0.0.1:7897`、真实账户 `long_short` 自动识别、573 合约、只读余额/持仓成功。

### 验证

- 真实并发只读 **12/12**（6 线程/12 请求），单请求 189.6–238.3ms；批量 `get_tickers` 6 标的 448.1ms；首轮并发最大 448.1ms 全部 <500ms；connect 2.04s（含 5 条预热）。
- `test_transport_proxy.py` 9 项；全量 pytest **271 passed**；`test_okx.py` 58、`test_hedge_engine.py` 13；截图仍 17。
- 真实私募/下单/资金流未验收。

### 升级提示

- 若本机有系统代理/常见 HTTP 代理，会自动使用；要强制直连设 `okx.proxy="direct"` 或 `"off"`。不支持 SOCKS5；`health.proxy` 已脱敏。

---

## v4.0 — 2026-12-26：AI 工作室与 OKX 实际杠杆同步

### 新增 / 改进

- **AI 优化**：因子工坊 `AI 优化` → 提案/diff/`应用到草稿`，**不自动保存/不自动回测**；未配置 key 有明确提示。
- **图形化关联**（第 4 个 Tab）：因子/条件节点拖拽、ALL/ANY/NOT、Inspector，实时写 `draft.signals`。
- **AI 自定义指标**：`⚙ 指标` → `指标设置` → `✨ AI 自定义指标…`：自然语言 4–500 字 → 安全公式 DSL 本地计算 → 预览 → 添加到图表（`ui.chart.custom_indicators`）；未配置时用显著标注的**本地演示/本地示例（非 AI）**。
- **OKX 实际杠杆同步**：`max_leverage` 目录列；`get_leverages()` → `snapshot.live.leverage_map`；保证金预估/风控/策略手数按实际杠杆；下单票 `杠杆 3× · 最大 100×`、账户区 `杠杆 3×`；**Paper 仍 5×**；真实账户只读实测 3×。
- 指标卡/回测/风控沿用；新增 `tests/test_ai_studio.py` 等。

### 验证

- pytest **327 passed**；native shell **531/531**（T1–T16；T15 50、T16 62）；studio v4 **413/413**；chart v4 130/130（+旧 v3 197、run 206、edge 100、QA14/17）；**25 张截图**（新增 18–25）。
- 真实账户杠杆**只读**实测 3×；真实下单/真实 set-leverage 未执行；AI 实模在 v4 时点未验证（v4.1 已部分验证）。

### 升级提示

- `ui.chart.custom_indicators` 为新可选数组，旧配置自动兼容；新增 `leverage_map` 属运行时快照，不用手写。
- AI 功能全部为可选；未配置 key 不会发请求。AI 输出仅作参考，必须复核。

---

## v4.1 — 2026-12-26：AI 生成 formula 因子 + 杠杆悬浮选择

### 新增 / 改进

- **AI 生成自定义因子**：因子工坊 `因子定义` → `✨ AI 生成因子`；`＋ 添加因子`/编辑因子对话框也含 AI 区；新因子 `kind:"formula"` 使用与 AI 自定义指标相同的**安全 DSL 本地计算**，参与信号/回测/图形关联；AI 只生成公式、不执行代码、不自动保存；`AI 生成`/`本地演示` 徽标；`AI 优化` 兼容 formula 因子。
- **杠杆悬浮选择**：点击下单票杠杆徽标 → 快捷倍数（按 `max_leverage` 过滤）/自定义整数 → `POST /api/v5/account/set-leverage`（cross 多空同时生效）；成功即时刷新 `leverage_map`/保证金；只读 Key 内联报错保留弹层；Paper 固定 5×。
- 真实 AI 模型验证部分路径：用户模型生成 AI 自定义指标（SMC 结构区块）与回测分析；lead 自配服务生成 formula 因子 `量价动量比` 并通过校验/计算；真实 AI 优化实测通过（mean_reversion，3.7s，2 changes）。
- 真实 live **武装/解除武装**实测（只读 Key；**未下真实订单**）。

### 验证

- pytest **351 passed**（旧 327 + ai_studio 46 + formula 6 + leverage 28）；shell **615/615**（T1–T17，T17 84）；studio v4.1 **242/242**；chart v5 replay **153/153**；**30 张截图**（新增 26–30）。
- **真实 set-leverage 未执行**；真实下单未验收；AI 输出质量因模型而异。

### 升级提示

- formula 因子为 `kind:"formula"`（无 `indicator`/`params`），旧指标因子/方案兼容；建议先在 Paper/小样本验证。
- set-leverage 会改账户实际杠杆，请核对风险；只读 Key 会失败但不假装成功。

---

## v4.2 — 2026-12-26：本地因子库、多选右键关联、回测范围、K 线倒放

### 新增 / 改进

- **本地因子库**：因子工坊第 5 Tab `因子库`；`<data>/factor_library/factors.json`；AI 生成成功自动入库；搜索/刷新/批量保存当前方案全部因子/添加到当前方案/编辑/删除；500 条、单条≤4096B、原子写、损坏备份；与方案相互独立。
- **图形化关联多选右键**：点击因子卡片多选（带序号）→ 右键 `设置因子关联`：恰好 2 个可 `上穿/下穿/>/>=/</<=` 比较；≥2 可 `同时满足 (AND)`/`任一满足 (OR)`；追加当前信号根，可改阈值/撤销。
- **回测范围**：报告头 `回测范围` 预设 + `K线数量` + `默认` + 预计区间；结果 `区间` 显示实际起止与根数（本版先支持至 1,000 根，**v4.4 提到 16,000**）。
- **K 线倒放**：toolbar `倒放`（600ms/根·1×，0.5/1/2/4×，最少 12 根）；暂停/继续/单步/退出 + 回放控制条（v5.2 头部化）；只读，不改数据/回测/策略/下单；指标按回放进度即时重算（v5.2 +300 根预热）；回测 B/S 按 cutoff 隐藏；退出恢复全量/指标/视窗/标记。
- 真实 AI 优化已实测通过（mean_reversion，3.7s，2 changes）；真实 live 武装/解除武装已实测；真实 set-leverage/真实下单仍未验收。

### 验证

- pytest **363 passed**；shell **674/674**（T1–T18）；studio **316/316**；chart v5 **153/153**（+旧 v4 130、v3 197、run 206、edge 100、QA14/17）；**36 张截图**（新增 31–36）。

### 升级提示

- 新增 `<data>/factor_library/factors.json` 与你的方案独立；备份/迁移数据目录时一起带走即可。旧方案 JSON 不需要改。
- 回测范围/倒放不改数据源与结果格式；旧结果仍可查看。

---

## v4.3 — 2026-12-26：回测同步实盘 OKX 行情 + 全部历史 300k

### 新增 / 改进

- **回测同步实盘 OKX 行情**：内置数据源 `okx`「OKX 实盘行情（同步实盘）」；`live.adapter=okx` 时回测/回测图默认自动用 OKX 公共行情；`backtest.json.source` 可 `synthetic`/`okx`/`auto`；回测用**已收盘** K 线、图表含未收盘；`get_backtest_source/set_backtest_source`、`source_display_name`、`● 同步实盘` 徽标；旧 synthetic 历史仍标合成。
- **全部历史**：toolbar `全部历史` → `bridge.klines(sym,tf,"all")`；OKX 分页上限 **300,000 根**；15m 全量实测 **246,456 根**（2019-12-16T06:00Z → 2026-12-26 11:45Z，最新未收盘）、1d 2552 根；加载中/`全部历史 · N 根 · 起点` badge；保留旧图、暂停 live；900s 超时/失败/空自动退出；与倒放/AI 指标/回测标记同用。
- **并行分页**：大范围（≥8,000）且周期 ≤1h 走时间窗并行（1m/5m/15m/1h）；4h/6h/12h/1d 当时串行；全局限速。

### 验证

- pytest **391 passed**（旧 363 + `test_okx_datasource.py` 22 + `test_backtest_live_sync.py` 6）；T18 57、T19 36，全 shell **712/712**；chart v6 **90/90**（+旧 v5 153 等）；studio 316；**40 张截图**（新增 37–40）。
- 真实 OKX 公共行情回测/1d 全量/15m 分页已实测；真实下单未验收；真实 15m 全量耗时见 v4.3.1 记录（301.278s）。

### 升级提示

- 旧合成历史结果不受影响；需要“同步实盘”回测时确认 `backtest.json.source` 为 `okx`/`auto` 且 live adapter=okx。首次全部历史可能数分钟，避免并发全量拉取。

---

## v4.4 — 2026-12-26：回测范围上限 1,000 → 16,000 根

### 新增 / 改进

- `K线数量` **50–16000 根**（步进 100）；`回测范围` 新增 `最近 90/180/365 天` + `16000 根（最大）`；默认仍 600；`16000` 匹配最大预设、`16001` UI clamp；后端 `16001` → `INVALID_ARGUMENT`；controller 50–16000、engine 10–16000。
- OKX 并行阈值 20,000 → **8,000**（16000 根 15m → 8 窗×约 2000 根/约 161 次 history 请求；4h/1d 当时串行）。
- **回测 16000 根** 与 **图表全部历史 300k** / `backtest_chart_bars` 1500 **独立**；非 OKX 合成也支持 16000；1d 约 2552 根按可用。

### 验证

- pytest **393 passed**（旧 363 + okx 22 + backtest_live_sync 8）；T18 **68/68**（+11）、全 shell **723/723**；chart v6 90；studio 316；**41 张截图**（新增 `41-backtest-16000.png`）。
- 真实 16k×4（mean_reversion，15m，BTC/ETH/SOL/ADA，真实 OKX）**184.5s**、330 笔、-5.2851%、warnings 13；旧 166.7s 等参照保留；真实下单未验收。

### 升级提示

- 16k 回测首次较慢（本版实测约 3 分钟）；建议先用较小范围/单标的；不要把 16k 与图表“全部历史”混为一谈。旧方案/结果格式兼容。

---

## v4.5 — 2026-12-26：回测性能优化（日志缓冲 + 行情缓存；GPU 未启用）

### 新增 / 改进

- Profile 发现旧 16k 回测 **84% 耗时是逐条同步日志 I/O**（4,000×4 根 39.7s 中约 33.5s logger；40,000+ 调用）。
- **StructuredLogger 64KB 缓冲**：≥64 条或 0.5s 或 ERROR 立即 flush；轮转/格式不变；`flush()/close()` 幂等；shutdown flush+close。
- **回测行情缓存**：按 `(source,symbol,timeframe,bars)`；TTL 默认 **300s**（`backtest.history_cache_ttl_sec` 可调，0 关闭）；最多 32 条；同范围再次回测跳过网络。
- **GPU 未启用/未验收**：本机 RTX 2060 6GB、驱动 591.86/CUDA 13.1，但无 CUDA/nvcc/CuPy/PyTorch；PyOpenCL 安装/驱动初始化未成功；瓶颈已由 CPU 侧优化消除。

### 验证

- 引擎同数据 **124.5s → 14.9s（8.3×；duration_ms 123022→13537）**；真实 16k×4（6 因子、15m、BTC/ETH/SOL/ADA、真实 OKX）**首跑 88.5s、再次 20.7s（约 8×）**、174 笔、-3.0553%、无错误；旧 166.7/184.5s 为旧方案/数据参照。
- pytest **398 / 77.40s**（+ `test_logging_buffer.py` 4、`test_backtest_live_sync.py` +1）；shell 723、chart 90、studio 316、**41 图不变**。

### 升级提示

- 缓存 TTL 默认 300s；需强制取新数据可等待过期、改 bars/换源，或设置 `history_cache_ttl_sec=0`（关闭缓存）。
- 更大范围/更多标的仍线性增长；避免并发大回测；旧结果格式不变。

---

## v4.6 — 2026-12-26：年化收益 + 多仓/空仓分别盈利 + 12 指标卡

### 新增 / 改进

- **年化收益**：`annualized_return_pct`、`period_days`；几何 365 天/年：`((final/initial)^(365/span_days)-1)×100`，`span_days = (equity_curve 首尾 ms 差)/86400000`；**区间 <1 天 → null/— 不年化**；`final<=0 → -100%`；initial≤0/无效/NaN/溢出 → null；旧结果 `result_annualized_return_pct(result)` 回退。
- **多仓/空仓分别盈利**：`long_profit`/`short_profit` = 各方向所有 trade `pnl` 之和（已扣费，两方向合计=net_profit）；`long/short_winning_trades`、`long/short_win_rate_pct`；旧结果 `result_long_short_stats(result)` 回退；**空仓 = 空头持仓 short 的已实现净盈亏，不是“无持仓”**（UI sub/tooltip/文档均写明）。
- **指标卡 8→12 张**：累计收益 / 年化收益 / 多仓盈利 / 空仓盈利 / 最大回撤 / 夏普比率 / 胜率 / 利润因子 / 交易次数 / 净利润 / 最终权益 / 手续费；年化同步报告/AI prompt/元信息/导出/Toast/侧栏摘要。
- 真实示例（`scheme_1196c9` EMA60/200 交叉离场、9000×4h、BTC+XAU、OKX、58 笔）：总收益 **+8.7969%**、年化 **+2.0730% → +2.07%**、period 1499.8333 天、多仓 28 笔 **+4,340.86**（53.57%）、空仓 30 笔 **+4,456.09**（53.33%）。

### 验证

- pytest **400 passed / 85.00s**（旧 398 + `test_backtest.py` 2）；T18 **88/88**（+20）、全 shell **743/743**；chart v6 90、studio 316；**42 张截图**（新增 `42-annualized-return.png`）。
- 旧结果回退、端到端新结果一致；真实下单/set-leverage 未验收。

### 升级提示

- 年化是**等效外推**，不是承诺/预测；短区间/<1 天不年化；极端波动会放大，仅作参考。
- 多/空盈利为已实现净 pnl（不含未平仓/浮动）；“空仓”指空头持仓 short，不是空仓等待。旧回测结果无需重跑即可回退显示。

---

## v5.0 — 2026-12-26：自定义指标中心 / 因子公式库 / K 线缓存 / 本地优先回测

### 新增 / 改进

- **自定义指标中心**（`指标` → `指标设置` → `自定义指标`）：`✨ 自定义指标中心…`、`🌐 社区指标库…`、`</> Pine / JSON 自定义…`；3 Tab：`AI 生成 / 已添加`、`社区指标库`、`Pine / JSON 编辑器`；`帮助 → 自定义指标` 链接新指南 `docs/CUSTOM_INDICATORS_GUIDE.md`。
- **Pine Script v6 子集**（`pine_engine.py`）：`//@version=6`、`indicator`、`input.*`、`var`/`:=`、历史 `[n]`、`if/else`、三元、`and/or/not`、比较、`ta.*`（sma/ema/rma/wma/atr/rsi/highest/lowest/stdev/change/roc/crossover/crossunder/cross/barssince/valuewhen/cum/tr/highestbars/lowestbars）、`math.*`、`nz/na`、`plot` 1–6（title 1–16 唯一、静态颜色 `color.*`/`#RRGGBB`）、no-op `plotshape/plotchar/alertcondition/fill/bgcolor`；错误带行号；v5.0 时点 8s/20000 字符/6 plot/20000 bars 等限制（v5.2 已解除字符上限/放宽结构/15s，见 v5.2 节）。**v5.0 时点**不支持 `ta.supertrend`/元组解构/循环/自定义函数/`request`/`security`/对象数组/动态色/offset（v5.1 已补 `ta.supertrend`+元组与公式比较，见 v5.1）。
- **JSON 指标**：普通 formula spec（8 字段/顺序；`formulas` 1–3、name 1–12 唯一、expr≤300）与 Pine spec（`engine:"pine", pine_code`）；导入 `.pine`/`.json`（单对象或 `{"indicators":[...]}` 批量）；`validate_custom_indicator`/`evaluate_custom_indicator` 分派。
- **社区指标库 23 条**（16 Pine + 7 JSON；5 类：趋势/动量/波动/量价/通道；只读随包）：SuperTrend ATR/方向、Ichimoku、ADX/DMI、PSAR、Keltner、Donchian、Chandelier Exit、TTM Squeeze、VWAP Bands、Hull MA、Stoch RSI、TRIX、Aroon、Elder Ray、QQE + 7 JSON；搜索/分类/代码预览/`加入图表`（`source:"community"`、`community_id`）/`复制代码`；不能应用内编辑。
- **内置指标 10→43**：新增 34 个（wma,hma,dema,tema,vwma,cci,williams_r,stoch_k,stoch_d,stoch_rsi,mfi,obv,adx,plus_di,minus_di,trix,ao,cmf,aroon_up,aroon_down,donchian_upper/mid/lower,keltner_upper/mid/lower,supertrend,supertrend_dir,psar,ichimoku_tenkan/kijun/span_a/span_b）；图表副图新增 **CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO**（+旧 MACD/RSI/KDJ/ATR，共 12 项）。
- **AI 生成 Pine/JSON**：`自动/Pine Script v6/JSON 公式`；`validate_custom_indicator` 校验；首次失败带错误反馈修复 1 次；不自动保存，`添加到图表` 才入 `ui.chart.custom_indicators`；未配置有本地演示/示例。
- **因子公式编辑页**（因子工坊第 6 Tab `因子公式`）：8 张原始数据卡（OHLCV + hl2/hlc3/ohlc4）、运算符/函数/社区卡片、校验、预览迷你折线、保存到公式库、载入/加入当前方案；**因子公式库** `<data>/factor_library/formulas.json`（独立于 factors.json；≤200 条、name≤40、formula≤300、description≤300、category≤20、tags≤20×32；原子写/损坏备份 `corrupt-<ms>`）；`FactorEditDialog` 快捷载入。
- **`community("id","output"?,args...)`**：因子/公式库/图表 JSON 可调用社区指标；args 仅数字字面量、按 inputs 顺序、可少不可多；所有 23 条可调用；7 条 JSON 无 inputs 不可传参；`hl2/hlc3/ohlc4` 可用。
- **历史 K 线本地缓存 + 时间戳增量同步**（`klines_cache.py`）：`<data>/klines_cache/<source>/<symbol>/<timeframe>.csv（+ .meta.json/.meta.bak.json/.live.csv/.live.meta.json；旧 .json 首次懒迁移后删除）`；TTL 默认 30s 内零网络、过期仅拉近期 `gap+2` 合并；`history_complete`；原子写/单飞/300k/256MB；`data_sources.klines_cache`。
- **回测本地优先 + 时间区间 + 仅已收盘**：`prepare_backtest_data` + `run_backtest(start_ms/end_ms, data_mode:"local")` 只读本地；`自定义时间区间`（开始/结束时间）、`下载/同步数据`、`本地数据：…`；区间已收盘 10–16000；自动剔除未完成 K 线（`excluded_unfinished_bars`）；`BacktestEngine.run(..., cache_only)`；并行 ≤12h（1m/5m/15m/1h/4h/6h/12h；1d 串行）；真实 9000×4h×2 冷 26.12s/热 1.40s、16000×15m×1 冷 27.19s/热 4.51s（均 <30s；4 标的 16k 冷启动约 65s、首次不可能 <30s）。

### 验证（v5.0 / v5.0c）

- pytest **509 passed**（旧 400 + 6 个 v5 测试文件与既有更新 + lead 2 项；构建内 91.35s；lead 97.84s；v5.0c 89.86s）；native shell **T1–T20 787/787**（T18 98、T20 34、T1 63、T16 62、T19 36）；chart **v7 165/165**；studio v5 **225/225**；**47 图**（新增 43–47；v5.0c 重打）。
- 真实缓存基准：4h 9000×2 冷 21.376s/热 0.100s；15m 16000×1 冷 22.740s/热 0.123s；1d all 冷 18.386s/热 0.027s。
- 说明：v5.0 为 **v5.0c** 重打（仅 `backtest_view.py` UI 样式）；v5.0 发布包/notes 有独立哈希，保留于历史 `RELEASE_NOTES` 记录；v5.1 已覆盖并重新发布。

### 升级提示

- 新增可选配置/数据：`data_sources.klines_cache`、`data/factor_library/formulas.json`、`data/klines_cache/…`；旧配置缺省即默认值；旧回测结果仍可读。
- **旧公式/旧数据结果/旧截图** 均保留；v5.0 时 `ta.supertrend`/元组/公式比较尚不支持（v5.1 起支持，见下）。

---

## v5.1 — 2026-12-26：Pine SuperTrend 官方写法、公式比较、因子公式页大修与联动

### 新增 / 改进

- **Pine `ta.supertrend(factor, atrPeriod)` + 元组解构**：
  - `[st, dir] = ta.supertrend(factor, atrPeriod)`（顶层/`if` 块内；恰好 2 个不同变量；右侧必须 `ta.supertrend`）；解构后 `st/dir` 为普通变量，支持算术/比较/三元/`plot`/历史 `st[1]`。
  - 参数顺序 **`factor, atrPeriod`**（与社区 `community("supertrend_atr","SuperTrend",atrLen,mult)` 相反）；`factor` 数值/表达式/`input.float`；`atrPeriod` 正整数常量/`input.int`/整数表达式。
  - **方向**：`direction = -1` **上升趋势**（等价显式 `trend=1`）；`+1` **下降趋势**（`trend=-1`）；ATR 未就绪（`index < atrPeriod-1`）时 `st/dir` 均 `na`；`st` 与显式 ATR bands/社区 `supertrend_atr` 逐值一致；与社区 `supertrend_direction` 在有效区 `direction == -trend`（warmup 为 na vs -1）。
  - 320 根夹具（atrLen=10,mult=3）：前 9 根 None、index9=115.76808491314304、index319=127.38422270997035；有效 311（-1:153/+1:158）。
  - 错误：`[st]`/`[a,b,c]`/`[a,b]=close`/`[st,st]`/`var [..]`/`[st,1]`/10.5 或 0 的 atrPeriod/字符串 factor/1 或 3 参数 → 中文行号错；`x = ta.supertrend(...)` 单变量接收 plot 全 None。仍不支持非 supertrend 元组、循环/自定义函数/`request`/`security`/对象数组/动态色/offset。
- **公式 DSL 单个比较** `> >= < <= == !=` → **1.0/0.0**；任一侧 None→None；比较可参与算术/嵌套（如 `(close > open) * 10`、`close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close`）；**仍禁** `and/or/not`、链式 `a>b>c`、三元、`not(...)`；上穿/下穿与 AND/OR 仍写在信号逻辑/图形化关联。
- **因子公式页 v5.1 大修**：方案库↔编辑区、编辑区↔公式库 QSplitter 可拖；名称/分类/说明拆两行；函数卡片 6 列网格；社区 SuperTrend 卡片置顶；**运算符卡 12 个** `+ - * / ( ) > < >= <= == !=`（比较直接可点）；新增 **`保存并添加为因子`**（校验→存公式库→加入方案→自动保存→返回 `因子定义`）与 **`更新当前因子`**（从编辑因子带入，保留 id/启用状态/信号引用）。
- **FactorEditDialog ↔ 因子公式页联动**：添加/编辑因子（`自定义公式` 模式）新增 8 个 K 线原始数据按钮、社区指标下拉（24 项插入 community 模板）、`保存到公式库`、`在因子公式页中打开…`（带入名称/公式/说明）；公式框提示更新为支持单个比较、禁逻辑/链式/三元。
- **`＋ 公式因子` 入口**（`addFormulaFactorBtn`，因子定义标题栏）：直接以空表单进入 `因子公式` 页 → `保存并添加为因子` → 返回 `因子定义`（tab 0）。
- **AI prompt** 同步比较/SuperTrend 官方写法；`test_ai_studio.py` 旧非法断言（`close > 0`/`close == open`）移到合法，并覆盖 Pine 格式/本地演示。
- **新图 48**：`48-factor-edit-link.png`（添加因子弹窗公式模式 ↔ 公式页联动）；**46/47 按 v5.1 新布局重拍**（46 比较公式+真实 OKX 预览+12 社区卡；47 加入方案成功+4 因子+公式库 3 条）；43–45 保持；共 **48 张**。

### 验证

- pytest **515 passed / 92.41s**（lead clean 全量；独立复核 515 passed/95.87s；=509 + 2 Pine + 4 comparison；`test_pine_indicators.py` 11、`test_formula_comparison.py` 4）。
- native shell **T1–T20 788/788**（T20 **35/35**：原 `ta.supertrend` 非法用例改 `strategy()` + 新增官方 `[st,dir]=ta.supertrend(3.0,10)` 校验/识别/启用；T18 98、T1 63、T16 62、T19 36；T1–T19 753）。
- chart **v7 165/165**；studio **v5.1 381/381（22.7s）**（旧 v4 413/v4.1 242/v4.2 316 回归；真实 AppController 联动 4→5 因子、validate_scheme=True、EXIT 0）；**48 图**；verify 48；`SOURCE_REQUIRED` 仅新增 `tests/test_formula_comparison.py`。
- 最终发行包/签名/哈希以 `release/RELEASE_NOTES-1.0.0.md` 与 `release/SHA256SUMS.txt` 为准（v5.1 最终构建/签名重打后由 packaging 记录）。

### 升级提示

- 旧 v5.0 中“不支持 `ta.supertrend`/元组/比较”的说明**已被 v5.1 取代**；旧 Pine/JSON 公式照常工作；`close > 0` 等单个比较从“非法”变为合法（返回 1/0）。
- 新公式比较仅单个、无逻辑/链式/三元；需要 AND/OR 或上穿/下穿时仍用信号逻辑/图形化关联；warmup 比较为 None 不是 0。
- `ta.supertrend` 的参数顺序是 `factor, atrPeriod`，与社区 `superTrend` 调用的 `atrLen,mult` 顺序相反；`direction` 符号与社区 `supertrend_direction`（trend 1/-1）相反。
- 46/47 说明与截图更新为 v5.1 版；新增 48；旧截图 47b（加入方案附加）不强制引用。
- 数据/配置兼容：`ui.chart.custom_indicators`、`formulas.json`、`data/klines_cache` 同 v5.0；旧 v5.0 用户数据可直接使用；v5.1 不新增源码/配置键。

---

## v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试） — 2026-12-27

> **状态：2026-12-28 最终重建（v5.2.1；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮）、已最终重建（2026-12-27 第 2 次）、未改 `release/`/用户数据**；用户明确“不着急打包，还要优化其他功能”。以下为当前源码文档/验证记录，**不写最终哈希/不把当前 pytest 数当最终构建数**。

### 新增 / 改进

- **Pine 代码字符数上限解除**：`pine_engine.py` 的 `PINE_MAX_CODE_LEN` **20,000 → 0（0=不限）**；保留可配置项。
- **结构上限放宽**：`PINE_MAX_LINES` 1200→**20000**、`PINE_MAX_INPUTS` 12→**200**、`PINE_MAX_VARS` 120→**5000**、`PINE_MAX_NODES` 5000→**200000**、`PINE_MAX_STATEMENTS` 600→**20000**、`PINE_MAX_DEPTH` 40→**80**；`PINE_TIME_BUDGET_SEC` **8.0→15.0**。`PINE_MAX_PLOTS=6`、`PINE_MAX_PLOT_TITLE_LEN=16`、`PINE_MAX_NAME_LEN=24`、`PINE_MAX_BARS=20000`、`PINE_MAX_HISTORY=10000` 不变。
- **AI Pine prompt** 改为“代码长度不限（v5.2 起解除字符上限；受 15 秒计算预算与宽松结构上限保护）”；旧“代码过长/行数过多/变量过多”等报错解除，极端结构仍宽松拦截。
- **测试**：`test_pine_indicators.py` 旧 char-limit 断言改为正向长脚本（>31k 字符、900 变量、>1000 行；校验+计算）；新增 **`test_v52_smc_actual_file_no_longer_blocked_by_character_limit`**（读 `E:\zhibiao\SMC_Terminology_marks.pine`，存在则执行；断言不再有“过长/行数过多”，仍有子集错误）；Pine tests **13 passed**（原 11；+2）。当前 full pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（lead 最终复跑；原 521 全过；521+29；v5.2 已最终重建（2026-12-27 第 2 次），已最终重建（2026-12-27 第 2 次）；最终构建为准）。另 `test_backtest.py` 参考窗口随“剔除未完成 bar”偏一根为 test-only 问题，已修为 `bars+1`+`cutoff` 截断（与引擎同窗口），非产品逻辑问题。

### 回测页整页滚动 / 小窗适配（v5.2 第二项，用户反馈）

- **根因**：只有报告正文在 `QScrollArea` 里（头部固定在外面）；`BacktestTab` 最小高度约 428–490；`report_scroll` 横向滚动被 `AlwaysOff`；独立回测窗最小 900×600 强制撑大 → 较小停靠区/窗口（约 1071×367）时头部被上方裁掉、右侧内容被剪。
- **改**：`backtest_view.py` 把**整个回测页**（头部 + 回测范围/时间控件 + 指标卡+图表+交易明细）包进**同一个外层 `QScrollArea`（`page_scroll`，覆盖整个 Y 轴）**；去掉内层 `report_scroll`（保留兼容别名 → `page_scroll`）；`report_page` 普通容器；横向 `AsNeeded`（极窄时兜底，不再剪右侧）；`BacktestTab.minimumSizeHint` 60×60（可自由缩小）；`resizeEvent` 用页面宽度；`_show_empty` 清到顶部、`_render_result(scroll_top)` 回到整页顶部。`main_window.py` 独立回测窗 `CardWindow` 最小 **900×600 → 640×360**（默认 1360×880 不变）。
- **实测（Harness，临时数据）**：1071×367 时 header 完整 `(0,0,1061,195)`、`vmax=920→实际608`（不同数据）、`hmax=0`；滚到底可达交易明细；800×420 `hmax=0`；640×400 `hmax=56`（横滚兜底）；独立窗最小 640×360、缩至 1071×367 成功、整页滚动。
- **边界/口径**：**整页纵向滚动；宽度不足时横向滚动兜底；不回退到强制缩放/裁切**。极窄（<约 686 内容最小宽，例如 640 窗口或 1180 主窗的 574 dock）会出现横向滚动条（不裁切/不强压）；1071 宽及正常宽度只有纵向滚动。**无需新截图（48 图不变；lead `docs/images/screenshots/_bt_small_after_top.png` 等仅验证用）。**
- **测试**：T18 新增 **6 项**（默认整页滚动 / 缩到 1071×367 / 头部完整无横裁 / 滚到底到交易表 / 640 极窄横滚兜底 / 独立窗 640×360+1071×367）→ **T18 104/104 PASS**；回归 T1 63、T5 23、T11 37、T19 36 全 PASS；**T1–T20 801（T20 35）**（T18 98→104）；pytest 仍 **550 passed / 103.28s（lead 最终复跑）**（本轮未动 Python 后端测试）；chart 165、studio 381、**48 图不变**。

### 风控设置中心（v5.2 第三项，用户反馈：设置 → 风险提示可编辑）

- **入口/范围**：`设置 → 风险提示` 从只读改为**可编辑**（8 页设置的第 7 页；交易侧栏新增「风控设置」快捷按钮 → `initial_page=6`）。**22 项参数** = 17 个数值图形滑块 `RiskSlider`（新文件 `tradingflow/native/risk_settings.py`：支持**鼠标滚轮 / 拖动 / 键盘**，带分区色带、刻度、OKX/推荐阈值标记）+ 对应数字输入框 + **3 个开关**（启用止损 / 启用止盈 / 启用熔断）。可调：每秒下单上限、每分钟订单上限、单笔最大名义、最大持仓名义、最小下单名义、限价偏离上限、最大回撤熔断、连续亏损熔断、熔断冷却、止损比例、止盈比例 + 3 开关。止损/止盈关闭时对应比例控件禁用。新增 `riskSaveBtn`、`riskLockBtn`、`risk_lock_state_label`、`risk_locked_notice`；锁定/解锁/保存消息在 `risk_msg_label`。
- **OKX API 极限依据**：OKX API v5 单笔下单 **60 次/2 秒 ≈ 30 次/秒**（User ID + 标的）；批量 300 单/2 秒（每请求≤20）；子账户 1000 订单请求/2 秒；跟单带单标的 4 次/2 秒（以官方文档为准，2026-12-27 核对：`https://www.okx.com/docs-v5/en/#order-book-trading-trade-post-place-order`、`https://www.okx.com/docs-v5/en/#overview`）。本地「每秒下单上限」是**账户级、跨标的、1 秒滑窗**保护阈值：范围 1–30，**硬上限 30/秒**，默认/推荐 **24/秒（80% 余量）**；滑块标记「推荐 24」「OKX 30/秒」；另有每分钟上限（1–3600）同时生效。**不是交易所限速替代**；不适用于跟单带单/做市商等特殊限额。
- **后端**：`RiskManager` 新增 `max_orders_per_second`（默认 24）、1 秒滑动窗口 + 保留 60 秒窗口；超限抛 `RISK_RATE_LIMIT`（`details.scope="second"|"minute"`, `limit`, `orders_last_second`, `window_seconds`, `okx_single_order_limit_per_second`）；`reduce_only` 平仓豁免；`apply_config()` 热更新保留熔断/连亏/订单窗口等状态；`snapshot()` 新增 `orders_last_second`、`limits.max_orders_per_second`、`limits.max_orders_per_minute`、`limits.breaker_cooldown_seconds`；controller 注入 `risk.locked`、`risk.okx_order_limits`。`config/risk.json` 模板新增 `max_orders_per_second:24`、`locked:false`；旧用户缺字段时默认 24/未锁定。新增 `tradingflow/risk/schema.py`：范围/校验（整数、有限数、范围、未知字段、bool 严格；跨字段 `min_order_notional ≤ max_order_notional`）。
- **接口**：`GET /api/risk/settings` → `{settings, locked, defaults, specs, okx_limits, risk}`；`PUT|POST /api/risk/settings` body `{"params":{...}}`；`POST /api/risk/lock` body `{"locked":true|false}`。Bridge：`get_risk_settings` / `update_risk_settings` / `set_risk_lock`。运行时**无需重启即时热更新**：live `engine.risk.apply_config()` + `backtest_engine.risk_config` 同步；保存写 `config/risk.json`；非法→400 `INVALID_ARGUMENT`（中文逐项错误）；锁定期间改参数→409 `RISK_LOCKED`；**锁持久化**（重启仍锁）；解除锁定需确认；锁定前自动保存当前参数；锁定后 UI 全部滑块/输入/开关/保存禁用、滚轮失效；主窗 `snapshot.risk.locked`、交易侧栏徽标和页脚显示「风控已锁定」，解锁恢复「风控正常」；`reset_risk`（解除熔断）在锁定期间仍可用（不改参数）。**交易侧栏「风控设置」快捷按钮** → 设置第 7 页；主窗「保存并应用」在未锁定时也会保存风控参数（校验失败则整体不保存）。
- **实测**：滚轮 24→25→24、数字输入→滑块同步、硬顶 30；关止损→比例禁用；min>max→拒绝且不写盘；保存→config/live RiskManager/backtest_engine 同步；锁→控件禁用+后端 409；重开仍锁；确认解锁→恢复；快捷入口直达；主窗徽标/页脚同步。**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（521+29：`test_risk` 新增每秒滑窗/OKX 默认+apply_config/schema 3 项、`test_api` 新增风控设置 API/lock 1 项；原 521 全过）。**T21 新增 32 项全过**；截图仅 lead 验证（`_v52_risk_settings_unlocked.png`、`_v52_risk_settings_locked.png`），**不加入 docs 48 图**。

### 独立窗口自动最小化 + 关闭后恢复主面板默认比例（v5.2 第四项，用户反馈）

- **自选/交易侧栏**：弹出时从 root splitter 移除（自动收起，中心扩展）；**关闭后恢复默认宽度 258 / 334**（不是旧自定义宽度），并持久化；先设自定义 320/400 再 popout→关闭验证恢复默认。
- **图表独立**：不再在底部/主区显示占位提示；`chart_column` 隐藏，dock 占满中心（主图区自动最小化）；关闭后重新挂回 chart、`chart_column` 显示，恢复默认 chart/dock 比例（dock 330；当前若回测 tab 自动 380）；**无占位条**（`_chart_placeholder` 不再创建）。旧“图表弹出后主窗显示占位提示「图表已在独立窗口打开」+ 收回图表”描述作废。
- **底部四页签（策略因子/回测报告/深度盘口/运行日志）独立**：主 dock 自动折叠为 **34px 条**且禁用展开按钮（独立窗口关闭前不能展开）；支持多页签同时独立；关闭最后一个后 dock 恢复默认展开与默认比例（普通 330；回测 tab 自动 380），按钮恢复。独立窗口内容仍正常运行（回测结果/深度/日志）。
- **文件**：`tradingflow/native/main_window.py`（`_popped_dock`、`_dock_popped`、`_on_dock_popout_opened`、`_restore_dock_after_popout`、`_restore_center_after_chart_popout`、`_apply_layout_sizes` 新分支、`_on_popout_closed` 重置默认宽度/比例、`_reset_panel_layout` 同步关 dock popouts）。**T11 37→44 PASS**（新增 7 项 + 更新占位断言：自选/交易自定义宽度覆盖、dock 自定义 420、chart 隐藏/恢复 330、策略 popout dock 34/恢复 330、回测 popout dock 34/恢复 380）；T1 63 / T4 29 / T5 23 / T14 33 / T18 104 / T7 24 复跑通过；**T1–T20 801（T11 44；T18 104；T20 35）**。

### 回放 UI 头部化 + 回放指标即时演算（v5.2 第五项，用户反馈）

- **回放控制条位置**：从底部浮动（会遮挡主图/成交量/副图/时间轴）移到**图表头部、标的物数据右侧**：头部为回放条预留右侧列，左侧图例自动收窄（不重叠）；窗口较窄（约 <720 或回放条过宽）时改为**图例下方独占一行、右对齐**（仍在主图上方，不覆盖任何图）；不再贴底。按钮在头部用紧凑文案（⏸/▶、◀/▶、1×/2×/4×、退出 + 状态；超宽 ≥1500 才用完整文字）。实测：930×405 图表（1536 主窗）回放条在头部右上，price/vol/MACD 完整；1280 主窗（图表 674×261）回放条独占图例下方一行，不遮挡主图/副图/时间轴。
- **回放指标即时演算**：每次前进/回退一根或自动 tick 都重算所有主图/副图内置指标（MA/EMA/BOLL/MACD/RSI/KDJ/ATR/CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO）及自定义/Pine 指标（`_recompute_indicators`、`_recompute_custom_indicators`）；**回放开始时自动向旧方向多取 300 根「预热 K 线」**（`_REPLAY_WARMUP_BARS=300`，`bridge.klines(limit=n+320)` 异步；只用于指标演算，不显示、不计入回放进度；all-history 或 ≥5000 根时跳过）；指标上下文 = 预热 300 + 当前可见 `full[:visible]`，在完整上下文上 O(n) 计算后**只截取尾部 n 根**对齐当前可见 K 线；**绝不引用当前回放位置之后的数据**；退出回放清空预热并恢复全量指标。`T21` 验证：上下文长度=300+可见；预热时间全部早于回放窗口；MA5/EMA/MACD/RSI/KDJ/ATR 末值与上下文独立重算一致；可见最前一根 MA5 使用预热上下文（非从零开始）；逐根回退 25 根后长度/数值同步、上下文止于当前回放 K 线；退出恢复全量。旧描述“倒放只切片显示”可保留但补充“指标按回放进度即时重算 + 300 根预热，非复用预计算/非未来函数”。
- **文件**：`tradingflow/native/chart.py`（回放头部布局 `replay_rect`/`legend_w`/`legend_right`、`_position_replay_overlay`、紧凑文案、`_indicator_context_bars`、`_request_replay_warmup`、`_on_replay_warmup_ok`、`_recompute_indicators` 尾截、custom context/尾截）。**T21 含回放 14 项全过；T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12**。

### 回测权益曲线多空开平点 + 上方多空持仓线段（v5.2 第六项，用户反馈）

- **文件/只读**：`tradingflow/native/backtest_view.py` 的 `EquityCurveWidget`（自绘）；**只读 `result["trades"]`，不改回测/交易数据**。
- **解析**：trades 的 `side`（long/short；兼容 buy/sell 及中文）、`entry_time`、`exit_time`、`entry_price`、`exit_price`、`pnl`；忽略未知方向、非法时间、完全在权益时间范围外的交易；按 `entry_time` 排序，**最多绘制 800 笔**；同 bar 多事件/同一时刻开平均支持。
- **曲线上方独立事件带**：有交易时在权益绘图区**上方**新增 **25px 事件带**（与 plot 间隔 5px；plot 顶部由 30 → 60），不再压权益曲线/回撤区域/最大回撤 badge。**上排绿色=多头持仓区间，下排红色=空头持仓区间**；每笔交易从 `entry_time` 到 `exit_time` 画同色圆头粗线段（约 **4px**）+ 开/平端帽竖线；事件带左侧标「多」「空」。图例新增 `多(上) ▲◆`（绿）/ `空(下) ▼◆`（红）；窄宽（<760）变 `多 ▲◆`/`空 ▼◆`，宽度不足自动省略。
- **曲线上的入场/离场点**：**多开=绿色实心▲（朝上）**、**空开=红色实心▼（朝下）**、**多平/空平=同方向色实心◆（菱形，白描边+白芯）**；每笔 2 个点，共 **2×事件数**；位置按时间线性映射 x、按权益曲线插值 y（曲线上的实际权益点）；直观看到每次多/空开平发生在权益曲线的位置。
- **悬停**：hover 到开/平 bar 时，原浮层（权益/回撤/基准）新增「事件」行：`多开 @ 价格`、`多平 +120.50 USDT`、`空开 @ 价格`、`空平 -35.25 USDT`（同方向色）；其余 bar 不变；原 hover 十字/高亮/最大回撤标注保留；tooltip 说明“蓝线=策略权益；上方色带=多/空持仓区间（绿=多、红=空）；▲/▼=入场、◆=离场；悬停查看事件”。
- **向后兼容**：无 trades/空 trades/旧结果：**无事件带、无标记，plot.top 仍 30**（旧布局不变）；无效 trades 静默跳过；权益曲线/最大回撤/基准/图例原四项不变。
- **悬停健壮性 / 绘制异常处理（v5.2 代码修复）**：修复 `EquityCurveWidget` 既有隐患——有 benchmark 时 `_paint_hover` 使用未定义 `self._y_min/_y_max` → `AttributeError`；`paintEvent` 无 finally 结束 QPainter → `QBackingStore::endPaint() called with active painter` 并可能退出。现：初始化 `_y_min/_y_max/_paint_error`；paint 计算 y 范围后写入；`paintEvent` 实际绘制在 `_paint_equity(painter,event)`，`try/except/finally` **始终 `painter.end()`**；异常清空/记录 `_paint_error` 并退化绘制「权益曲线绘制异常：…」提示，不再泄漏 active painter/崩溃；正常路径无行为变化。回归：T22 合成曲线 + benchmark，hover idx=30 验证 `_paint_error==""` 且 `_y_min/_y_max` 正常；真实回测报告（含基准线）hover 中段无异常、widget 存活。**T22 9→10；T1–T22 842→843（T1–T21 833 + T22 10）；T18 104/104 复跑；pytest 521 不变（GUI 走 T22；`tests/test_backtest.py` 17 passed）**。源码版 `python main.py --data-dir var/source-v52/data` 成功启动保持运行（标题 `TradingFlow · 量化终端`、无 paint 错误、侧栏「风控设置」可见、OKX 实盘/原方案加载正常）。
- **测试**：**T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12 PASS**（新增 9 项 + hover 健壮性/绘制异常 1 项）：确定性合成 2 笔（long+short）+ 无效项被忽略；事件带位于 plot 上方（`lane.bottom≤plot.top`、`plot.top≥59.5`）；像素采样上排绿/下排红；4 个标记=多开▲/多平◆/空开▼/空平◆、顺序/形状/在绘图区内；悬停事件索引（10 多开/30 多平/40 空开/70 空平）；悬停浮层可绘制事件行；无交易旧结果向后兼容；真实 `BacktestTab.equity_widget` 集成（真实结果+追加 2 笔 long/short → events/2×marks/事件带）。截图仅 lead 验证：`_v52_equity_trades_synthetic.png`（干净 2 笔）、`_v52_equity_trades_report.png`（真实报告多笔），**不加入 docs 48 图**。T22 用时约 3.2s；**pytest 仍 550 passed / 103.28s**（最终复跑，GUI 不新增 pytest；原 521 全过）；**T1–T22 = 843（T1–T20 801 + T21 32 + T22 10）**；T18/T21/T22 最新复跑 104/104、32/32、10/10 通过（T1–T21 完整回归 833/833，失败 0；T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12）。

### 完整 Pine v6 支持 + K 线绘图对象（v5.2 第七项，用户反馈：SMC Marks 可校验/加入/绘制）

- **背景/根因**：v5.2 第 1 项只解除字符上限后，SMC Marks 仍在第 252 行 `zones.pop().delete()` 报“不支持的字符 '.'”；旧引擎仅表达式/SuperTrend 子集，缺 UDT/数组/用户函数/循环/switch 与 label/box/line/table/plotshape/bgcolor 绘图对象/渲染。
- **新引擎**：`tradingflow/indicators/pine_full.py`（约 5.4k 行）完整 Pine v6 扩展解释器：`prepare_full/validate_full/normalize_full/evaluate_full/is_extended_script`；安全无 eval/exec、白名单、中文行号错误、15s、bars≤20000、inputs≤200、name≤24；仍拒绝 `strategy()`、`request.*`/`request.security`、`import/export/library`、`method`、`matrix/map`、文件/网络；**plot 最多 6、标题唯一（完整路径不套旧 16 字符 plot 标题上限）；允许 0 plot 纯绘图**。支持 UDT `type`（嵌套/别名/字段读写、`.new()`）、数组（`array.new<T>`/`array.from`/size/get/push/pop/unshift/remove/clear…）、用户函数（typed 参数、最后表达式返回、读改全局/对象）、`if/else if/else`、`for i=a to b`（升降序/可选 by）、`for x in arr`、`switch` 表达式/语句、`while`、break/continue、`var` 持久（含对象/数组/table/块内 var）、typed decl（含 `array<box>`）、历史 `[n]`（内置 series+顶层/动态下标）、三元、命名参数；`ta.atr/pivothigh/pivotlow/crossover/crossunder`、math.*（avg/min/max/abs/ceil 等）、`str.tostring(…, format.mintick)`、`timeframe.in_seconds/change/isintraday`、`barstate.islast/isintraday`、`syminfo.mintick`、`color(na)/color.new`、`#RGB/#RRGGBB/#RRGGBBAA`、size/position/label.style/line.style/text/shape/location/format 常量、`input.int/float/string/bool/color`（含 options/group 忽略）。
- **绘图对象**：`label.new(x,y,text,color,style=label.style_label_down/up/left/right,textcolor,tooltip)` + `.delete()/set_*`；`box.new(... bgcolor,border_color,border_width,text,text_size,text_color,text_halign)` + `get_bottom/top/left/right`/`set_*`/delete；`line.new(x1,y1,x2,y2,color,style,width)` + delete/set；`table.new(position,columns,rows,bgcolor,border_color,border_width,frame_color,frame_width)` + `table.cell(...)` + `table.merge_cells(start_col,start_row,end_col,end_row)`；`plotshape(cond,title,style,location,color,offset,size)`；`bgcolor(color,title)`；`alertcondition` 仅接受不触发。对象可跨 bar 修改；最终只输出未删除对象、按创建顺序；样式/颜色规范（`label_down/up/left/right`、`solid/dashed/dotted`、`top_right` 等，颜色大写 `#RRGGBB/#RRGGBBAA`）。
- **集成/渲染**：`pine_engine.py` 新增 `is_extended_pine`/`evaluate_pine_artifacts`；`prepare_pine/validate_pine/normalize_pine_indicator/evaluate_pine_indicator` 对扩展脚本分派 `pine_full`；旧子集脚本仍走原解释器（SuperTrend 等逐值不变）；`evaluate_pine_artifacts` 返回 `{series, drawings:{labels,boxes,lines,tables,bgcolor,plotshapes}, meta}`；`evaluate_pine_indicator` 对纯绘图 SMC 返回 `{}`（旧 API 兼容）；`normalize` 新增 `has_drawings`、`drawing_kinds`。`tradingflow/native/pine_drawings.py` + `chart.py` 集成（`_custom_resolve` Pine 优先 artifacts、`_custom_pine_drawings` 缓存、`_prepare_pine_drawings` 回放裁剪、`_paint_kline` 在蜡烛/指标后/坐标轴前绘制）：标签（color=na 纯文字（无框/无底/无箭头，1px 自适应细描边））、方框（RGBA 填充/边框/文字）、线段、表格（四角/合并/对齐；浅色卡片背景/边框；SMC top_right Dashboard 在头部预留区）、逐 bar bgcolor、plotshape（上/下/三角/菱形/圆/方，offset）；主图区域裁剪；单个对象异常不影响其他；缓存数据/配置/清空重置；`paintEvent` 健壮。UI 文案（`ai_indicator_dialog.py`/`dialogs.py`/`indicator_dialog.py`）由“Pine Script v6 子集”改为完整 Pine（UDT/数组/用户函数/循环/switch/图表绘图对象：标签/方框/线段/表格/背景色/形状标记）；校验成功标签含 `绘图：label/box/line/table/bgcolor/plotshape`；AI prompt 改为完整结构与绘图（仍列不支持项、绘图仅 overlay、最多 6 plot、15s）。
- **SMC 实测**：`E:\zhibiao\SMC_Terminology_marks.pine`（**31,085 B / 570 行 / 31,082 字符**；文件头 © kxngHADES / SMC Marks Free Use License）**`validate_pine` 通过（0 错误）**；`normalize` → engine=pine / kind=overlay / **formulas=[]**（无 plot，纯绘图型）/ **inputs 53**（int 6、float 5、bool 14、string 6、color 22）/ `has_drawings=true` / `drawing_kinds=['labels','boxes','lines','tables','bgcolor','plotshapes']`。运行：420 bars **0.59s** → labels 29 / boxes 6 / lines 13 / tables 1 / plotshapes 2 / bgcolor 420（全 None）；600 bars **0.80s** → 41 / 6 / 17 / 1 / 2 / 600；打开全部可视化输入（showOB/FVG/EQ/Day/Week/Fractals/Glossary/TrendBg）420 bars **0.65s** → labels 36 / boxes 13 / lines 18 / tables 2（bg=420）/ plotshapes 2；320 bars synthetic → 22 / 4 / 9 / 1 / 2 / 320。
- **编辑器端到端（T23 真实 Qt）**：粘到「Pine / JSON 编辑器」→ 校验通过（成功标签 `SMC Marks · Pine Script v6 · 主图叠加 · plots：— · 绘图：label/box/line/table/bgcolor/plotshape`）→ 加入图表 → `ui.chart.custom_indicators` 保存（engine=pine/53 inputs）→ 图表真实绘制：行情 K 线/MA/BOLL/MACD 正常 + SMC HH/HL/LH/LL/BMS/CHoCH 等标签、水平结构线、Demand/Supply OB 与 FVG 框（开启时）、Range/Premium/Discount/Equilibrium 区域框与标签、HOD/LOD 等、Trend/Range 仪表盘表格（头部右侧预留区浅色卡片；不遮 K 线）、Fractal plotshape、bgcolor 背景；`_paint_error` 为空；移除指标后绘图缓存清空。回放中按进度重算/裁剪（预热 300 根不显示，x≥0，plotshape/bgcolor 长度=可见根数），退出恢复；SMC 回放无异常。截图仅 lead 验证（`docs/images/screenshots/_pine_smc_window.png` 1536×864、`_pine_smc_chart.png`、`_pine_smc_replay.png`），**不加入 docs 48 图**。
- **测试/计数**：**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（此前 521 + `tests/test_pine_full.py` **29** 项；`test_pine_indicators.py` 13、两文件合跑 42 passed/7.14s；`test_custom_indicator_v5`+`test_native_core` 54 passed；`tests/test_backtest.py` 17 passed）；**T23 23/23、T24 19/19、T25 18、T26 12/12**（新组；约 7.1s）；**T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（T1–T21 833 + T22 10 + T23 23；**lead 完整回归 T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）/866，失败 0**）；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；chart 165、studio 381、**48 图不变**。`scripts/verify_dist.py` SOURCE_REQUIRED_FILES 已加 `pine_full.py`、`pine_drawings.py`、`tests/test_pine_full.py`。源码版启动/窗口标题/风控入口/数据加载已由 lead 验证（`var/source-v52/data`）。
- **边界**：仍不支持 `strategy()`、`request.*`、`import/export/library`、`method`、`matrix/map`、`linefill/polyline`、`plotcandle/plotbar`、文件/网络；**扩展路径不支持 `ta.supertrend`/元组解构**（旧子集路径继续支持，勿混用）；`pivothigh/pivotlow` 严格极值细节、`switch` 赋值 arm、块内非 var 历史、bgcolor 合并、时间按 UTC 等已知偏差见指南 §2.8；不保证与 TradingView 逐值一致；自定义指标（含 SMC/完整 Pine）**仅显示/研究参考，不参与策略/回测/下单**；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**；2026-12-28 最终重建（v5.2.1）。

#### 视觉修订（参考图）：无边框价位矩形 / 右轴阈值同色 / K线文本无框无底

- **K线文本去文本框/背景色**（`pine_drawings.py` `_paint_labels`）：`label.new(... color=color(na))`（SMC 全部 label 均如此）从“深色半透明药丸+箭头”改为**纯文字**：无圆角矩形、无背景、无箭头；按 label 样式（down/up/left/right/center）定位在锚点旁；为白底/深色蜡烛都清晰，文字加 **1px 自适应细描边**（亮色文字→深色描边，暗色文字→浅色描边；不是文本框/背景）；其它脚本显式给不透明 label 颜色的仍保留原药丸底（向后兼容）；表格仍保留**浅色卡片背景**（`panel_alt` + `border_light/border` + 圆角 4；SMC Dashboard 2×4 现移至**头部右侧预留区**，不遮 K 线；底部 glossary 表仍在主图旧定位；彩色单元→本体 up/down + 白字，中性→text/text_secondary）；矩形内文字（Demand OB/FVG）仍显示。
- **价位无边框矩形 + 背景层**：SMC `box.new(border_color=color(na))` 全是**无边框**；`paint_pine_drawings` 拆 `layer="background"` / `"foreground"`：bgcolor 与 boxes 填充/边框现于 **MA/BOLL/蜡烛之前**绘制（价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）。box 仅填充（无边框）；低 alpha 填充略提亮（alpha<90 → ×1.35+8，封顶 235）以便白底显示；box 文字移至前景层。
- **右轴上下阈值同步染色**：新 `pine_drawings.pine_axis_levels()`（从 boxes 的 y1/y2 收集阈值；同价去重；颜色取 box bgcolor RGB；优先级=饱和度+有色文字+不透明度）+ `chart._paint_pine_axis_tags()`：右侧价格轴绘制与区域同色阈值标签（alpha 242；按亮度自动白/深色文字；`_draw_axis_tag` 同款右轴贴条）。规则：原生轴刻度之后、**最新价/悬停标签之前**绘制（最新价优先）；阈值间距 **≥18.5px** 自动避让（优先保留红/绿供需/溢价折价等彩色阈值，其次中性灰；最多 10 个）；距最新价标签 **<20px** 的阈值跳过（防止互相遮盖）；记录 `_pine_axis_tags` 供测试；回放中随 boxes 同步裁剪/更新。SMC 默认输入实测：右侧出现红/绿/灰阈值标签（premium/discount/equilibrium/range 等），当前价蓝标签与悬停标签仍正常。
- **测试**：**T23 16→21 项**（新增 5：SMC boxes 全无 border_color；labels color=na → 无 pill（+tables 保留）；`_pine_axis_tags` 非空/价格来自 box 上下阈值/颜色 RGB 匹配 box/含≥2 个彩色阈值；阈值标签彼此间距≥18px；避让最新价标签≥19px）。**T23 23/23、T24 19/19、T25 18、T26 12/12 PASS（8.2s）**；pytest 仍 **550 passed / 103.28s**（`test_pine_full` 29、`test_pine_indicators` 13 合跑 42；本次仅 GUI 绘制/测试改动）；T14/T21/T22/T18 不受影响（无 Pine drawings 时不走新分支；T23 单独复跑 21/21）。**T1–T23 = 866**（T1–T21 833 + T22 10 + T23 23；T1–T22 843 不变）；其余 T 计数不变（T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24）。截图 lead 验证（`_pine_smc_window.png`、`_pine_smc_chart.png` 已更新为纯文字标签无底框、半透明无边框红/绿/灰价位区在蜡烛下、右轴红/绿/灰阈值标签；最新价蓝标签不重叠），**不加入 48 图**。

#### 视觉修订第 2 轮（参考图）：右上角遮挡修复（表格移头部预留区）+ 本体主题配色映射 + 表格浅色卡片

- **SMC 仪表盘表格移出主图**：新增 `pine_drawings.pine_table_metrics()`（与绘制共用几何）；`chart._kline_layout` 为 top_right Pine 表格预留头部右侧列——`legend_w` 自动收窄、`legend_right` 止于表格左侧、`header_bottom/top` 下移、`price_rect` 从表格下方开始；`layout["pine_table_placements"]` 传给 `_paint_tables`。SMC Dashboard（2×4）现位于**图例右侧的头部卡片区**，不再遮挡 K 线、HH/HL/BMS 标签、Upper/Lower Range/Premium/Equilibrium/Discount 文本、右轴阈值标签或最新价标签。宽 930/1536 实测 `table.bottom ≤ price_rect.top`、`table.x ≥ legend_right`。与回放条共存：宽图回放条在上、表格在下；窄图（回放条换行）表格在上、回放条在表格下方；`pine_table_placements` 不重叠。底部表格（SMC glossary，默认关闭）仍在主图内旧定位；top_left 表格暂留主图内旧定位。
- **配色同步程序本体**：新增 `pine_harmonize_color()`——SMC 霓虹 TradingView 色按语义映射到 TradingFlow 主题（红/粉→`down`，橙/黄→`warning`，绿/青绿→`up`，青/蓝→`accent`，紫/品红→`accent`，中性灰→`muted`/`text_secondary`；保留 alpha）；应用范围：标签文字、价位矩形填充、结构线、plotshape、bgcolor、矩形内文字、右轴阈值标签、表格文字/单元格。SMC 标签不再霓虹黄/青/紫，而是本体 up/down/accent/warning；价位区为 app down/up/muted 半透明；右轴阈值标签同为 app 色（如 `#D94A4F`/`#199C61`/`#7B8797`），最新价仍 app accent `#1F6FD6`；T23 断言所有 labels/boxes/axis tags 颜色 ⊆ 本体色板 {up,down,accent,warning,muted,text,text_secondary}。
- **表格浅色卡片**：深色 `#131722/#363a45` 表格 → 浅色 `panel_alt` 卡片 + `border_light/border` 边框 + 圆角 4；彩色单元格（Trend/Positive 等）→ 本体 up/down 色 + 白字；中性文本 → text/text_secondary；SMC 深色块不再突兀、不再遮挡。
- **测试**：**T23 21→23**（新增：配色同步本体色板；SMC 表格移出主图到头部预留区且不压 `price_rect`/不叠图例 + 既有 21 项全过）；**T23 23/23、T24 19/19、T25 18、T26 12/12（7.4s）**；T14 33/33、T21 32/32 复跑通过；pytest 仍 **550 passed / 103.28s**（仅 GUI 绘制改动；`test_pine_full` 29、`test_pine_indicators` 13 未变）；**T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（T1–T21 833 + T22 10 + T23 23；T1–T22 843 不变）；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24 不变；chart 165、studio 381、**48 图**；截图仅 lead 验证（`_pine_smc_window.png` 已更新；`_source_smc_runtime.webp` 待重启更新），不加入 docs。

- **第 2 轮补充（纯文字标签重叠避让 / 配色阈值微调）**：`pine_drawings._paint_labels` 对稠密行情（如 1500 根 15m）的纯文字标签采用**近期优先（倒序绘制）**；与已绘标签矩形（外扩 2px）重叠的旧标签**自动隐藏**，避免 HH/HL/BMS/CHoCH 等堆叠遮挡。**只影响绘制层**——引擎 drawings 数据（T23 断言的 23 项数量/文本）、悬停事件、导出、回放计算均不变；显式带底色的 label 药丸不走此避让（仍照旧绘制）。`pine_harmonize_color` 绿/青绿→`up` 的上界由 **h<0.47 调为 h<0.50**：SMC `#089981`（bullCol / Trend Positive 表格）→本体 **up 绿 `#199C61`**（不再 accent 蓝）；青/蓝（`#00E5FF` BMS、`#4dd0e1` 等）h≥0.50 仍→accent；其余映射不变（红/粉→down、橙黄→warning、紫/品红→accent、中性→muted/text_secondary）。**T23 仍 23/23（8.4s）、T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T1–T22 843、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、chart 165、studio 381、48 图、T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24 不变。** 源码版最终代码重启验证：OKX 实盘 + SMC Marks 预加载、表格在头部浅色卡片（Trend/Positive 绿）、无框价位区、纯文字标签避让后更干净、右轴红/绿/灰阈值，无 paint/traceback；截图 `_pine_smc_window.png` / `_source_smc_runtime.webp` 已更新（仅 lead 验证，不加入 docs 48 图）。

#### 第 3 轮：参考默认开关 / 仪表盘 ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K线染色与颜色自定义

- **第 3 轮：参考默认开关 / 仪表盘 ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K线染色与颜色自定义**：
  - **参考默认**（新 `tradingflow/indicators/pine_presets.py`，`SMC_PRESET`/`smc_reference_defaults`，映射 SMC 53 输入）：旧 spec 没有 `input_values` → 评估时自动套预设；显式 `input_values` 尊重已保存值。**开**：Show HH/HL/LH/LL、Show BMS/CHoCH（原默认）、Show MBOS/iCHoCH、Show Order Blocks、Max Blocks=5、Show Equal Highs/Lows、Show Trading Range、Show Trend/Range Table；**关**：Show Premium/Discount/Equilibrium、Show FVG、Show HOD/LOD、Show HOW/LOW、Show Fractals、Show Glossary、Confirmed Swing Trend Background、Color Candles（应用级）；其它默认：Label Size=Small、Break Confirmation=Close、Mitigation=Close、Internal Period=5、Market Period=10、EQH/EQL 3/0.1、Table Top Right。与参考图（LuxAlgo SMC）差异：SMC 脚本无 Mode/Style/Color Candles/Strong·Weak High/Low/Internal vs Swing OB 双开关/双 Label Size/OB Filter/MTF；映射：Internal Structure→Show MBOS/iCHoCH、Swing Structure→HH/HL+BMS/CHoCH、Internal OB(5)→Show Order Blocks+Max Blocks 5（脚本单一 OB 开关/swing 突破来源）、EQH/EQL→Show Equal Highs/Lows、PD→Show Premium/Discount/Equilibrium（参考默认关）、FVG→Show FVG（关）、MTF→HOD/HOW（关）、Swings→Fractals（关）、Color Candles→应用级实体染色（关）、Strong/Weak→Show Trading Range 近似保留开。
  - **新默认统计**（`_smc_bars` 预设）：420 bars **0.59s** → labels **29**/boxes **6**/lines **13**/tables 1/plotshapes 2（series 全 false）/bgcolor 420（全 None）；600 bars **0.80s** → **41/6/17/1/2/600**；全可视化（预设+FVG+HOD+HOW+Fractals+Glossary+PD）420 bars **0.65s** → **36/13/18/2（bg=420）/2**。默认标签 HH/HL/BMS/MBOS/EQH/EQL/Upper/Lower Range；默认 boxes 5×Demand OB + Range；默认无 PD/FVG 等；旧 29/4/11、41/4/15、36/11/18 均为旧默认，已替换。`normalize_full` 保留输入 **group/tooltip/inline**（SMC 9 组：Market Structure (Swing)、Internal Structure (Minor)、Current Trading Range、Order Blocks、Imbalance、Liquidity、Session Levels、Fractals、Dashboard；`inputs[0].group` 等）与 **input_values**（53 长度/类型校验）、**color_candles**；metadata 精确断言更新（`test_pine_full` 仍 29 项）。
  - **仪表盘「⚙ 指标设置」→ 独立设置窗**：`chart.py` 新 `customIndicatorsChanged`；`_sync_pine_settings_buttons()` 在头部 top_right 表格左侧建 app 风格 QPushButton「⚙ 指标设置」（`objectName=pineIndicatorSettingsBtn`；tooltip；随窗口/启用状态同步；`_kline_layout()["pine_table_buttons"]`；不压表格/轴）；点击 `_open_pine_indicator_settings(spec_index)` → **`PineIndicatorSettingsDialog`**（新 `tradingflow/native/pine_indicator_settings.py`，约 700 行；顶层 QDialog/`Qt.Window`/**非模态**、`isWindow=True`，标题“指标设置 — SMC Marks”，可与图表同看）。三标签：**输入**（53 项按 9 组卡片；bool CheckBox、int SpinBox、float DoubleSpinBox、string ComboBox/QLineEdit、color ColorControl 色块+`#HEX · alpha%`+↺；tooltip=标题+脚本 tooltip+默认/覆盖；初值=参考默认；颜色默认显示本体映射色如 Bullish `#199C61`/Bearish `#D94A4F`/BMS `#1F6FD6`/HH·HL `#BE7A12`）；**样式**（K线背景染色 Confirmed Swing Trend Background、K线实体染色 Color Candles·应用级、Bullish/Bearish Trend 色+透明度、其他 20 项颜色按组、↺ 单色恢复主题默认；说明 SMC 无 barcolor、TradingFlow 应用级染色）；**可见范围**（enabled 开关、engine/53 输入/绘图对象 kinds/回放裁剪/配色说明/K线实体染色说明；关闭→应用后整条不绘制、⚙ 按钮隐藏；重开恢复）。底部：恢复默认设置（参考预设+默认颜色+enabled=true）、取消、应用（保持开、实时联动）、确定（保存并关闭）；错误不丢输入；Apply → `bridge.update_ui({"chart":{"custom_indicators":...}})` → chart.apply_ui_config → changed/applied/`chart.customIndicatorsChanged`；主窗连接同步。持久化：每次应用写回 `inputs`（含 group/tooltip）、`input_values`（53，含 preset 覆盖）、`color_candles`（true 时）、`enabled`；关闭重开回显（K线染色✓/背景✓/PD✓/Bullish `#7C3AED`/Premium `#A855F733`）；取消不改已保存/已应用。`QColorDialog`（ShowAlphaChannel|DontUseNativeDialog）；**8 位 hex 按 Pine #RRGGBBAA**（非 Qt #AARRGGBB）；**自定义颜色原样显示、绕过本体主题映射**（`custom_colors` 传入 `pine_harmonize_color`；默认色仍映射本体色板），应用于 labels/boxes/lines/plotshapes/bgcolor/box text/右轴阈值/表格单元格，alpha 保留；↺ 单色恢复主题默认、恢复默认设置清空全部自定义覆盖。
  - **K 线染色自定义**：SMC 源码无 `barcolor`/Color Candles，只有 `Confirmed Swing Trend Background`（`bgcolor`；颜色 Bullish/Bearish Trend）→ “K线背景染色”，在输入/样式页改，默认关；TradingFlow 新增**应用级 K线实体染色 Color Candles**（默认关，`chart._pine_candle_tints` 逐 bar 给实体+影线着色；只开实体未开背景时内部临时算 trendBg 但抑制背景层；两者都开=背景+实体都染色；回放按进度裁剪；不改 Pine 源码）。实测 Bullish `#7C3AED`/Bearish `#0EA5E9`/Premium `#A855F733`、PD 开、Color Candles+背景开→蜡烛紫/蓝、背景淡紫、Premium 框/文字/阈值 `#A855F7`；重置默认后还原（蜡烛回涨跌色、背景清空、PD 关闭、OB/EQ/内部结构仍在）。
  - **右轴阈值再优化**：`pine_axis_levels` 优先级加入**区域跨度（大区域优先）**；`_paint_pine_axis_tags` 先选 `custom_colors` 对应阈值（**自定义颜色阈值最高优先**），再非文字大区域（Range/PD/Equilibrium）→ OB/FVG 文字阈值；**同色最多 3 个**、间距 **18.0px**、最多 10、距最新价 <20px 跳过、最新价优先；**自定义颜色阈值优先展示；右轴阈值仍自动避让，个别阈值会被跳过（数据相关，非功能错误）**；默认右轴灰/红/绿；自定义 Premium `#A855F7` 阈值优先展示。
  - **测试/文件**：**T24 19/19（约 12s）**（参考默认实际 artifacts/有效输入、⚙按钮位置/可见/不压表、点击独立非模态窗/三标签、输入页 53/9 组/tooltip/初值/22 颜色、默认主题色、样式默认关、自定义应用+持久化+重算、蜡烛逐 bar 染色、自定义色绕过映射（bgcolor/表格 Trend/PD/右轴 `#A855F7`）、背景+PD+无异常、可见范围、enabled 关→不绘制/按钮隐藏→开恢复、重开回显、恢复默认（清自定义/PD 关/OB·EQ·内部结构在/染色关）、取消不改、无异常）；**T23 23/23、T14 33/33、T21 32/32 复跑**；**T1–T23 866、T1–T22 843、T1–T24 885（=866+19；lead 完整回归 885/885，失败 0）**；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（29+13+48=**90 passed / 13.39s**）；chart 165、studio 381、**48 图**；新增 `pine_presets.py`、`pine_indicator_settings.py`，`verify_dist.py` SOURCE_REQUIRED 已加；`pine_full.py`/`chart.py`/`main_window.py`/`pine_drawings.py`/tests 更新。源码版重启验证：旧 SMC spec（无 input_values）自动套参考默认；窗口/表格/按钮/独立窗（802×1064、三标签）真实打开；真机截图 `_source_smc_defaults.webp`、`_source_settings_inputs/style/visibility.webp`；T24 截图 `_pine_settings_*`、`_pine_smc_defaults.png`、`_pine_smc_candle_colors.png` 等——**仅 lead 验证，不加入 48 图**。

#### 第 8 轮（性能/120fps + 回放日期轴可拖进度条 + K 线高度最小 10%）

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

#### 第 9 轮：每次下单仓位 / 最大可用仓位% / API 订单模式（2026-12-28 v5.2.1 最终重建）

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

#### v5.2.1 / 第 10 轮：性能 / 画质 / CSV 缓存 + GPU 尝试（2026-12-28 最终重建）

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

### SMC Marks 实测（v5.2 第 7 项：完整支持，已验证）

- 文件：`E:\zhibiao\SMC_Terminology_marks.pine` — **31,085 B / 570 行 / 31,082 字符**；sha256 `354319379319d32c5712ae499748f4f52defb535be9326ae99621fc35fb0465f`。
- `validate_pine` **通过（0 错误）**（v5.2 第 1 项解除字符上限后曾在第 252 行报 `'.'`，第 7 项完整引擎已解决）；`normalize` → **inputs 53**（int6/float5/bool14/string6/color22）、`formulas=[]`、`has_drawings=true`、`drawing_kinds=['labels','boxes','lines','tables','bgcolor','plotshapes']`、`kind=overlay`。
- 运行：420 bars 0.59s（labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None））；600 bars 0.80s（41/6/17/1/2/600）；全可视化 420 bars 0.65s（36/13/18/2（bg=420）/2）。
- 编辑器/图表端到端：校验通过 → 加入图表 → `ui.chart.custom_indicators`（engine=pine/53 inputs）→ SMC 标签/结构线/OB/FVG/Range/Premium/Discount/Equilibrium/HOD/LOD/仪表盘表/Fractal plotshape/bgcolor 真实绘制；`_paint_error` 为空；回放按进度重算/裁剪、退出恢复；移除清空缓存。**T23 23/23、T24 19/19、T25 18、T26 12/12**；截图仅 lead 验证，不加入 docs 48 图。
- 旧子集（`ta.supertrend`/元组/公式比较/社区）继续由旧解释器处理；完整扩展路径不支持 `ta.supertrend`/元组、strategy/request/method/matrix/map/import 等（§2.8）。自定义指标仅显示/研究，不参与策略/回测/下单；**已最终重建（2026-12-27 第 2 次）**。

### 验证 / 边界

- 当前已最终重建（2026-12-27 第 2 次）：pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（lead 最终复跑；原 521 全过；`test_pine_indicators.py` 13、`test_formula_comparison.py` 4 等；v5.2 已最终重建（2026-12-27 第 2 次），已最终重建（2026-12-27 第 2 次）；最终构建为准）；T1–T20 801（T11 44；T18 104；T20 35）、T21 32、**T1–T21 833、T22 10、T23 23、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（=833+10；T1–T23=866=843+23）、studio 381、chart 165、**48 图不变**（无新截图/48 图不变）；已最终重建（2026-12-27 第 2 次）、未改 `release/`/data。
- **第 7 项已解除“完整 Pine 缺 UDT/数组/用户函数/循环/switch/绘图对象”的限制**：SMC 可校验/加入/原生绘制；旧子集仍走旧解释器（`ta.supertrend`+元组/公式比较不变）。仍不支持：strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 `ta.supertrend`/元组（勿混用）。
- 更长代码/更大结构仍受 15s 预算、节点/语句/深度等宽松上限约束；超时/超限仍可能评估为全 None 或校验失败；AI 输出更长代码需人工复核。
- **最终回归（2026-12-27，lead）**：完整 **T1–T21 833/833，失败 0**（约 9.5 分钟；T11 44、T18 104、T21 32，其余同前）；随后在最终代码上复跑 **T18 104/104、T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12、T11 44/44**；**T1–T22 = 843（801 + 32 + 10）、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（此前 521 + `test_pine_full` 29；原 521 全过；`test_pine_indicators` 13、两文件合跑 42 passed/7.14s；`test_custom_indicator_v5`+`test_native_core` 54 passed；`tests/test_backtest.py` 17 passed）；chart 165、studio 381 未变；48 图不变。
- **T1–T23 = 866/864，失败 0**（全量约 12 分钟；T23 23/23、T24 19/19、T25 18、T26 12/12、T22 10/10、T21 32、T18 104、T11 44、T20 35、T16 62、T7 24 等）；最终代码复跑 T23 23/23、T24 19/19、T25 18、T26 12/12（7.1s）、`test_pine_full` 29 + `test_pine_indicators` 13 = **42 passed / 7.14s**；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）；`test_custom_indicator_v5`+`test_native_core` 54 passed；chart 165、studio 381、48 图不变。
- 后续（待用户/lead 确认）：其他优化完成后最终构建/签包并更新哈希/notes；当前 `release/` 仍为 v5.1d 签名版（不是 v5.2 构建）。

### 升级提示（当前已最终重建（2026-12-27 第 2 次））

- 旧 v5.1 的“代码≤20,000 字符 / 1,200 行 / 12 inputs / 120 vars / 600 语句 / 5,000 节点 / 40 嵌套 / 8 秒”仅作历史；v5.2 起为“字符不限、lines 20,000、inputs 200、vars 5,000、statements 20,000、nodes 200,000、depth 80、15 秒”。
- **完整 Pine v6 + 绘图对象已支持（SMC 可校验/加入/绘制）**；旧子集（SuperTrend/EMA/RSI）继续可用（指南 §2/§3）；仍不支持项/路径边界见指南 §2.8；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；绘图仅 overlay 主图；2026-12-28 最终重建（v5.2.1）。
- 回测布局：整页 Y 轴滚动（含头部）；可缩至 1071×367、独立回测窗最小 640×360；极窄横滚兜底，不回退强制缩放/裁切；无需新截图（48 图不变）。
- **风控设置**：默认 `max_orders_per_second=24`（范围 1–30，硬上限 30；OKX 单笔 60 次/2 秒 ≈ 30 次/秒是交易所依据，**不是本地保护替代**）；`risk.json` 旧用户缺字段按 24/未锁定；`locked:true` 锁定后滑块/输入/开关/保存禁用、后端 409；锁持久化；解除锁定需确认；`reset_risk`（解除熔断）锁定期间仍可用；保存热更新 live RiskManager + backtest_engine 风控配置，无需重启；**提高限额/关闭止损止盈等于放宽保护，请确认理解后再改**；不适用于跟单带单/做市商等特殊限额。
- **独立窗口**：图表独立时主图区自动最小化、不再显示占位提示；关闭恢复默认比例（dock 330；回测 tab 380）；自选/交易关闭恢复默认 258/334；底部页签独立时 dock 折叠 34px，关闭最后一个恢复默认展开/比例；`面板 ▾ → 重置面板布局` 同步关闭 dock popouts。
- **权益曲线**：v5.2 第 6 项在有 trades 时绘图区上方新增 25px 事件带（上排绿=多、下排红=空）+ 曲线上的 ▲/▼ 入场、◆ 离场与 hover「事件」行；无 trades/旧结果不变（plot.top 仍 30）；只读 `trades`，不改结果；T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12。
- **回放**：控制条改图表头部（窄窗图例下方一行、右对齐，不遮挡图）；**指标按回放进度即时重算 + 300 根预热**（只算可见+预热，绝不引用当前回放位置之后数据；退出恢复全量）；旧截图 35/36/40 是 v4.2/v4.3 时点底部浮层，当前 UI 已不同；无新截图（48 图不变）。
- 本版不改配置/数据格式/回测/缓存协议；v5.1 的用户数据/公式库/缓存可继续使用。

---

## 兼容性、数据与迁移（汇总）

- **内部版本号**：所有 v1–v5.2.1 的 `__version__` 均为 **1.0.0**；判断发行批次看发布迭代名（`v5.2.1`）与 release notes/哈希，不要只看内部版本号。本轮优化未打包，旧 release 哈希不适用于未来新产物。
- **配置**：v1 去掉 Web/browser 键；v2 增 `config/instruments.json`；v3 增/改 `ui.chart.*`（`price_range_mode` 等）；v4 增 `ui.chart.custom_indicators`（可选）；v4.3 增 `backtest.json.source`；v4.5 `backtest.history_cache_ttl_sec`（可选，默认 300）；v5.0 `data_sources.klines_cache`（可选，默认开启）；旧键缺省用默认值。
- **数据**：`<data>/config/…`、`<data>/factor_library/factors.json`（v4.2）、`<data>/factor_library/formulas.json`（v5.0，独立）、`<data>/klines_cache/<source>/<symbol>/<timeframe>.csv（+ .meta.json/.meta.bak.json/.live.csv/.live.meta.json；旧 .json 首次懒迁移后删除）`（v5.0，可删缓存）、回测 `results/`（旧结果兼容；v4.6 起旧结果回退年化/多空字段）。升级前建议备份整个数据目录；`*.local.json` 不进包。
- **方案/因子**：旧指标因子/方案 JSON 兼容；`kind:"formula"`（v4.1）与公式库（v5.0）是新增可选能力；公式库删除不影响已加入方案因子；公式库与因子库独立、不自动同步。
- **回测**：v4.4 起 16k 上限；v5.0 起“本地优先 + 时间区间 + 仅已收盘”；旧结果/旧区间记录保留；年化/多空统计对旧结果有回退。
- **平台**：Windows 10/11 x64；PySide6 6.8.3 / Python 3.12（以 requirements / 打包为准）；不依赖浏览器。
- **迁移**：v1 Web→原生是一次架构重建；旧 Web 配置/`level2` 可忽略/清理；v1 之后的配置/方案大多向后兼容；新版本首次启动会补默认值。

## 发行标识与签名

- **产品**：TradingFlow · 交易终端（Windows x64 原生桌面版）。
- **产品内部版本**：`__version__ = 1.0.0`（`tradingflow/version.py`；v1–v5.2.1 均如此；安装器/文件名仍为 `1.0.0`）。
- **发布迭代名**：**v5.2.1**（当前发行基线；本轮 V5.2.1 优化计划实施代码完成、未打包，最终打包等待指令）。
- **发布者 / 签名主体**：**TakyTokoya**。
- **发行签名**：v5.1 最终打包阶段加入 **TakyTokoya Release Signing** 自签名（Authenticode + 版本资源品牌）。**签名会改变 PE 字节/文件哈希**；旧 v5.1 未签名构建与 v5.0c 的哈希均作废，最终以 `release/SHA256SUMS.txt`、`release/TakyTokoya-RELEASE-SIGNATURE.json` 与 `release/RELEASE_NOTES-1.0.0.md` 为准。完整说明见 **`docs/RELEASE_SIGNATURE.md`**（10,035B）；公钥证书见 **`docs/TakyTokoya-Release-Signing.cer`**（1,186B，同时在 `release/` 放一份）。
- **证书**（自签名代码签名证书，RSA 3072 / SHA256 / 3 年）：
  - Subject：`CN=TakyTokoya Release Signing, O=TakyTokoya, OU=TradingFlow Release, C=CN`
  - 有效期：**2026-12-26 ~ 2029-12-26**（Asia/Shanghai）
  - **Thumbprint（SHA-1）**：`5DEAEC89CD19A1B2602E6E09AF738A940A622AE2`
  - **SHA256 指纹**：`771c5b55f4b7f68c3e6a0ab0c58b51ea8c35e2672dac24d0b0c10263661fd951`
- **签名覆盖与品牌**：
  - `TradingFlow-portable/TradingFlow.exe` 与 `TradingFlow-Setup-1.0.0-win64.exe` 使用该证书做 **Authenticode（SHA256 + DigiCert RFC3161 时间戳）**；
  - exe 版本资源：`CompanyName=TakyTokoya`、`LegalTrademarks=TradingFlow by TakyTokoya`、`Comments=…发行/签名：TakyTokoya`；安装器 `AppPublisher/VersionInfoCompany=TakyTokoya`；
  - 发行签名清单：`release/TakyTokoya-RELEASE-SIGNATURE.json`（机器可读；`artifacts[]`、`signed_payload` 的 RSA-PKCS1v1.5-SHA256 签名、证书/Authenticode 签名者信息）与 `.txt`（人类可读摘要）；**覆盖 4 个产物（portable zip / Setup / exe / source zip）+ `RELEASE_NOTES-1.0.0.md` + `SHA256SUMS.txt`**；
  - 脚本：`scripts/sign_release.ps1`、`scripts/finalize_release_signature.ps1`、`scripts/verify_release_signature.ps1`、`scripts/install_release_certificate.ps1`（可选，仅当前用户，需 YES 确认）；`build_portable.ps1` / `build_installer.ps1` / `build_all.ps1` 已接入（先签 exe → 组装/zip；Setup 编译后签；写 SHA 后生成并校验清单）。私钥不在 `release/`、`docs/`、便携 zip、源码包；本机私钥在 `Cert:\CurrentUser\My`，重建 PFX 备份仅在 `.tools/native/signing/`（不参与打包）。
- **如何验证**（摘要；完整步骤/边界见 `docs/RELEASE_SIGNATURE.md`）：
  - `Get-FileHash -Algorithm SHA256` 对照 `release/SHA256SUMS.txt` 与 `TakyTokoya-RELEASE-SIGNATURE.json`；
  - `Get-AuthenticodeSignature .\TradingFlow-portable\TradingFlow.exe`（及 Setup）：核对 `SignerCertificate.Subject` 与 Thumbprint；在**未安装本证书的机器**上 `Status` 可能是 `UnknownError`/`NotTrusted`（不等于文件没签名）；`TimeStamperCertificate` 应为 DigiCert 时间戳响应者；
  - `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify_release_signature.ps1`：用 `docs/TakyTokoya-Release-Signing.cer` 校验清单 RSA-SHA256、6 个条目 SHA256/字节、PE 签名者=证书、证书 SHA256 指纹；退出码 0 = 全部通过（**不要求**证书链受公开 CA 信任）。
- **⚠ 自签名限制（务必理解）**：
  - TakyTokoya Release Signing 是**自签名证书**，**不等于受信任 CA 的代码签名**；它只表明“该文件由持有此自签名证书的人签名”，**不能证明**“TakyTokoya”是经法律核验的法人/商标，也不证明软件无漏洞或收益承诺。
  - **自签名不能保证消除其他机器上的 SmartScreen / UAC / “未知发布者”提示**。SmartScreen 取决于 Mark-of-the-Web、证书是否受信任、证书/文件信誉；UAC 在本安装器为 per-user 安装（通常不需管理员），自行以管理员运行时可能显示发布者；本机未信任证书时显示“未知发布者”。Windows Defender 误报与签名不是同一件事。
  - 要让**所有用户/陌生机器默认不提示**，需要**受公开信任的 CA 代码签名证书**（OV/EV + 时间戳 + 信誉积累），或经 Microsoft Store / 受管企业分发；没有 CA 证书时没有合规方式保证全默认不弹提示。换 CA 证书流程（`sign_release.ps1 -PfxPath <pfx> -PfxPassword <…>` 后重建；PFX 不进仓库）见 `docs/RELEASE_SIGNATURE.md` §3.2/§4。
  - **可选**：仅在你拥有的机器上，按 `docs/RELEASE_SIGNATURE.md` 核对后，可运行 `scripts/install_release_certificate.ps1` 把公钥证书加入**当前用户**的 `Root`/`TrustedPublisher`（`-Uninstall` 可撤销；仅当前用户、需确认）——这只影响本机，不等于公开 CA，也不保证 SmartScreen 信誉提示消失。便携版可解压后校验哈希/Unblock-File（MOTW）。**不要为了运行而关闭安全软件，也不要把自签名证书随意装进全机受信任根。**
  - 自签名不改变软件行为/功能/数据；签名重打不改变内部版本 `1.0.0` 与发布迭代名 `v5.1`；**旧 v5.1 哈希作废**，以最新 `release/SHA256SUMS.txt` 为准。真实下单/私有交易、安装/卸载、set-leverage 等未验收边界不因签名而改变；详见 [RISK_DISCLOSURE.md](RISK_DISCLOSURE.md) 与 [docs/RELEASE_SIGNATURE.md](docs/RELEASE_SIGNATURE.md)。

## 相关文档

- [README.md](README.md) — 功能、配置、安全与快速开始。
- [docs/CUSTOM_INDICATORS_GUIDE.md](docs/CUSTOM_INDICATORS_GUIDE.md) — 自定义指标/因子公式完整编写规范（v5.2 已最终重建（2026-12-27 第 2 次）；678 行）。
- [docs/FACTOR_CUSTOM_INDICATOR_QUICKSTART.md](docs/FACTOR_CUSTOM_INDICATOR_QUICKSTART.md) — 因子 + 自定义指标 10 分钟快速指引。
- [docs/07-packaging.md](docs/07-packaging.md) — 各版构建/验证记录与发布校验；[docs/images/README.md](docs/images/README.md) — 48 张截图清单。
- [RISK_DISCLOSURE.md](RISK_DISCLOSURE.md) — 风险提示；`release/RELEASE_NOTES-1.0.0.md` — 当前版发布说明与最终哈希。

---

**签名：TakyTokoya**
