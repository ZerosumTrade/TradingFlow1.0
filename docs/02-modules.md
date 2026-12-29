# 02 · 模块与接口参考

> **当前源码迭代（2026-12-29）**：产品版本 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 模块补记见 §35（含第二轮源码解耦 §35.5）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本 **1.0.0**，发行基线 **v5.2.1**；**策略工坊 v5.3 代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**。不打包、不运行程序，最终打包等待指令；模块/API 补记见 §34。

> 适用版本：TradingFlow · 交易终端 1.0.0（**原生改版重建**）。本文按“文件 → 职责 → 关键接口”整理，便于定位代码、排查问题与二次开发。  
> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**，**不打包、不运行程序，最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；旧“最终重建/已发布”为历史基线，本轮模块补记见 §33。
> 扩展接口的完整协议与示例见 [03-extension-interfaces.md](03-extension-interfaces.md)；架构与数据流见 [01-architecture.md](01-architecture.md)；UI 操作见 [04-ui-guide.md](04-ui-guide.md)。
>
> **原生版要点**：产品界面是 `tradingflow/native/` 下的 PySide6/Qt Widgets + QPainter 原生窗口；`tradingflow/api/server.py` 仅为 `--no-open`/`--api` 无界面自动化模式保留（无静态网页）。旧 `web/`、`desktop.py`、`orderflow.py` 已删除；`live/depth.py` 只做回测合成盘口/逐笔兜底；足迹/热力不再存在。

## 1. 代码地图

```
polaris-quant/
├─ main.py                      # 入口：--indicator-worker 早退；其余转发 tradingflow.app.main
├─ tradingflow/
│  ├─ app.py                    # 参数解析、装配、原生窗口 / API 模式分发、fatal 处理、优雅退出
│  ├─ paths.py                  # AppPaths / resolve_paths / bootstrap_runtime / 外部脚本搜索
│  ├─ config.py                 # ConfigStore（config/*.json，mtime 热重载，原子写入）
│  ├─ logging.py                # StructuredLogger（JSONL、轮转、按类别查询）
│  ├─ models.py                 # 统一数据结构的构造/归一化辅助
│  ├─ utils.py                  # now_ms/utc_iso/new_id/deep_merge/atomic_write_json/round_to_step 等
│  ├─ timeframes.py             # TIMEFRAMES、TF_MS、align_time
│  ├─ synthetic.py              # 确定性合成 K 线（仅演示）
│  ├─ secrets.py                # SecretStore（环境变量 + secrets.local.json）
│  ├─ version.py                # __version__ = "1.0.0"、APP_NAME 等
│  ├─ indicators/               # IndicatorService、内置指标、外部钩子、worker.py、custom_formula.py（v4 安全 DSL）
│  ├─ factors/                  # FactorEngine、FactorRepository、错误类型
│  ├─ datasources/              # KlineDataSource、内置源、DataSourceRegistry
│  ├─ adapters/                 # ExchangeAdapter、Paper、OKX、OKX WS、ExchangeRegistry
│  ├─ risk/                     # RiskManager、RiskError
│  ├─ backtest/                 # BacktestEngine、metrics
│  ├─ live/                     # LiveEngine；depth.py 仅合成盘口/逐笔兜底
│  ├─ services/controller.py    # AppController：原生 UI 与自动化 API 共用的用例编排
│  ├─ services/ai_studio.py     # v4：AI 自定义指标 / AI 因子优化（OpenAI 兼容 + 本地演示）
│  ├─ api/server.py             # 可选自动化 HTTP API（ThreadingHTTPServer；/api/*；无静态网页）
│  └─ native/                   # 原生桌面 UI（PySide6 / Qt Widgets + QPainter）
│     ├─ theme.py               # MT5 Light 色板 / 字体 / QSS；ui.theme 覆盖
│     ├─ bridge.py              # NativeBridge + QThreadPool run_async + error_text
│     ├─ chart.py               # MarketChart：K线/深度图、连续缩放、XY 平移、价格范围、本地指标、悬停 OHLC、标记
│     ├─ chart_fullscreen.py    # K线工作区独立无边框全屏窗口、reparent几何重置/铺满放大、占位/恢复、F2与方向键、提醒与工具栏锁定
│     ├─ main_window.py         # MainWindow：顶栏/布局/热键/轮询/各面板与对话框编排
│     ├─ watchlist.py           # 左侧「行情观察」：搜索/筛选/收藏/星标/sparkline
│     ├─ order_panel.py         # 右侧账户 / 下单票 / 持仓 / 委托
│     ├─ dock_tabs.py           # 底部 Dock：策略因子 / 回测报告 / 深度盘口 / 运行日志
│     ├─ dialogs.py             # 确认/实盘总开关/自动交易/下单确认/收藏管理/设置/帮助
│     ├─ indicator_dialog.py    # v3：IndicatorSettingsDialog（MA/EMA/BOLL、副图、价格范围、v4 AI 自定义指标入口）
│     ├─ ai_indicator_dialog.py # v4：AICustomIndicatorDialog（自然语言→安全 DSL→预览/添加/启停删/持久化）
│     ├─ studio.py              # FactorStudioDialog + FactorEditDialog：策略工坊（v4 图形化关联 / v5.3 策略实验室）
│     ├─ studio_graph.py        # v4：SignalGraphEditor（QPainter 节点/连线/Inspector）
│     ├─ studio_ai.py           # v4：AIOptimizeDialog（提案/diff/应用到草稿/本地演示）
│     ├─ backtest_view.py       # BacktestTab + EquityCurveWidget：回测报告与权益曲线
│     └─ widgets.py             # 共用控件与格式化（Sparkline/Segmented/Toast/StatusDot/env_state…）
├─ config/                      # 配置模板（首次启动复制到数据目录；不覆盖）
├─ docs/                        # 用户/开发者文档（01–07、images/）
├─ examples/                    # 示例指标/插件/方案/凭证占位
├─ assets/                      # 图标/png/svg
├─ packaging/                   # tradingflow.spec、TradingFlow.iss、LICENSE、version_info、中文 .isl
├─ scripts/                     # 构建/校验/冒烟/安装测试/开发/清理/图标生成
└─ tests/                       # pytest 离线测试（不联网、临时目录、随机端口）
```

### 运行期数据流（简版）

`原生界面（Qt 主线程）→ NativeBridge → AppController → {BacktestEngine | LiveEngine} → {FactorEngine → IndicatorService；KlineDataSource / ExchangeAdapter} → RiskManager → 结果/日志/数据目录`。

`--no-open/--api` 时：`本地脚本 → /api/* → AppController → …`（与原生 UI 同一套服务；不启动 Qt 窗口、不提供静态页面）。

## 2. 原生 UI 模块（`tradingflow/native/`）

> 本包仅承载界面；业务逻辑全部复用 `AppController`。所有控件在 Qt 主线程运行；耗时调用经 `bridge.run_async` 在 `QThreadPool` 执行，结果/错误回调在 Qt 主线程执行。界面配色/字体来自 `theme.palette(ui)` 与 `ui.json`（`theme/chart/depth/order/layout`）。

### 2.1 `native/theme.py`

- `MT5_LIGHT`：默认色板（白底 `panel=#FFFFFF`、`chart_bg=#FFFFFF`、网格 `chart_grid=#D2D8E0`、涨 `up=#199C61`、跌 `down=#D94A4F`、强调 `accent=#1F6FD6`、`ma_colors`、`volume_up/down`、`selection`、`hover`、`buy/sell`、字体 `Microsoft YaHei UI` / `Bahnschrift` 等）。
- `palette(ui)`：把 `ui.json.theme` 覆盖到默认色板；`color/qcolor` 取名；`font(size,bold,mono,ui)` 统一 UI/数字字体。
- `build_stylesheet(ui)`：全局 QSS（Fusion 风格 + `panel/role/variant` 选择器：toolbar、card、badge、primary/buy/sell/danger/tool/tab/row/star 等）。
- `apply_app_theme(app, ui)`：启动时调用一次（`app.setStyle("Fusion")`、字体、QSS）；运行时改配色需重启/重新应用（设置中的图表叠加等即时项除外）。
- 颜色修改：编辑 `<data_dir>/config/ui.json` 的 `theme`（键名见 `MT5_LIGHT`）；`chart_*`、`depth.bid_*/ask_*` 也在 `ui.json` 中。

### 2.2 `native/bridge.py`

- `error_text(exc) -> (message, info)`：把 `LiveError`/一般异常转成中文消息与 `{error_type, code, status, details}`（不泄漏堆栈/密钥）。
- `run_async(fn, on_ok=None, on_error=None, on_done=None, *, owner=None)`：在 `QThreadPool.globalInstance()` 执行 `fn`；通过 `_TaskSignals` 的 Qt 信号把 `ok/err/done` 发回主线程；`_PENDING` 保持引用；`on_error(message, info)`。
- `NativeBridge(controller)`（同步门面，耗时方法请包在 `run_async`）：
  - 基础：`bootstrap()`、`snapshot()`（返回裸快照）、`get_ui()`、`update_ui(patch)`；
  - 行情/深度：`klines(symbol, timeframe, limit=420)`、`orderbook(symbol, depth=50)`、`trades(symbol, limit=30)`、`sparklines()`；
  - 日志/收藏：`logs(category=None, limit=150)`、`favorites()`、`update_favorites(favorites)`；
  - 方案/指标：`schemes()`、`scheme(id)`、`indicators()`、`validate_scheme(scheme)`、`save_scheme(scheme)`、`delete_scheme(id)`、`import_scheme(payload, overwrite=False)`、`export_scheme(id)`；
  - 回测/策略：`run_backtest(payload)`、`latest_result(scheme_id=None)`、`select_scheme(scheme_id)`；
  - **v5.3 策略实验室**：`optimize_strategy(payload)`、`forward_validate_strategy(payload)`、`run_portfolio_backtest(payload)`、`run_event_replay(payload)`、`ai_auto_optimize_strategy(payload)`；
  - 模式/交易/风控：`set_mode(mode)`、`manual_order(payload)`、`cancel_order(order_id, symbol=None)`、`live_master(enabled, confirmation=None)`、`live_auto(enabled)`、`reset_risk()`；
  - **v4.1**：`ai_generate_factor(payload)`（controller `generate_custom_factor`）只返回 factor、不写方案；`set_symbol_leverage(payload)` 仅原生 UI/桥接使用（无新增 HTTP 路由）。
   - 生命周期：`shutdown()`、`data_dir()`、`paths_public()`；模块级 `shutdown_async(*, timeout_ms=0)` / `pending_async_count()` 管理 `run_async` 回调取消与有限等待。
- `NativeBridge.snapshot()` 对 `controller.get_snapshot()` 的 `{"mode","snapshot"}` 包装做了拆包；`bootstrap["snapshot"]` 与 `get_snapshot()` 同形。

### 2.3 `native/chart.py` — `MarketChart`

QPainter 自绘的 MT5 Light 行情图（K线 / 深度图两种模式）：

- **信号**：`errorOccurred(str)`、`dataUpdated(dict)`、`crosshairChanged(dict)`。
- **公开方法**：`set_symbol(symbol, meta=None)`、`set_timeframe(tf)`、`set_mode("live"|"backtest")`、`set_depth_mode(enabled)` / `is_depth_mode()`、`set_markers(markers, timeframe=None)`、`apply_ui_config(ui)`、`refresh_now()`、`reset_view()`、`stop()`、**v3：`is_bar_incomplete(index=None)`、`indicator_snapshot(index=None)`**；只读属性 `bar_spacing`、`candle_width_ratio`、`right_offset`、`price_shift_px`、`price_zoom`、**`price_range_mode`、`sub_indicator`**、`symbol`、`timeframe`、`mode`、`visible_bar_count()`。
- **数据加载**：K 线经 `bridge.klines`、盘口经 `bridge.orderbook`（`run_async`）；序号丢弃过期响应、in-flight 防重入、QTimer 轮询（K 线按周期/缓存，深度按 `ui.depth.refresh_ms`，回测下盘口间隔更缓）。旧请求不覆盖新标的。
- **连续缩放/平移**：
  - 普通滚轮（绘图区内）：`spacing *= exp(-delta * wheel_zoom_sensitivity)`（默认 0.0016），范围 `min_bar_spacing=3.5`–`max_bar_spacing=40.0`（浮点，无量化/吸附），以鼠标下 bar 为锚点；HUD 显示“时间跨度连续缩放 · N 根”。鼠标在右侧价格轴列时由下面行为接管。**v3 默认 `price_range_mode="locked"` 下不改 Y 比例**；`all`（全部数据固定）/`visible`（旧行为）见 §13。
  - `Shift`+滚轮（任意区域，优先级最高）：`candle_ratio -= delta * shift_wheel_width_sensitivity`（默认 0.0014），范围 `min_candle_width_ratio=0.10`–`max_candle_width_ratio=0.98`；不改时间跨度/偏移；HUD 显示“蜡烛实体宽度 · xx%”。
  - **右侧价格轴滚轮（Y 轴比例/Zoom）**：命中区为 `x >= right - 0.5` 且 `top - 2 <= y < plot_bottom`（价格轴列 + 成交量右轴空白；不含绘图区/图例带/时间轴）。`z *= exp(delta * price_wheel_sensitivity)`（默认 0.0016），向上放大 K 线高度、向下压缩；范围 `min_price_zoom=0.10`–`max_price_zoom=4.0`；以鼠标 y 所在价格为锚点（`_price_anchor_px` 单独保存，不改 `_price_shift_px`）；HUD 显示“K线高度连续缩放 · xx%”（`price_zoom × 100`，1 位小数）。
  - 左键拖拽：`_drag_to` 同时改时间偏移（`_right_offset`）与 `_price_shift_px`（Y 价格偏移）；仅 K 线模式；鼠标变 ClosedHand。**v3 默认 `locked`**：横向拖动不改 Y 基准（K 线高度不变）；上下拖动仍是 Y 偏移。
  - 双击 / `reset_view()`：恢复配置默认 `bar_spacing`、`candle_width_ratio`、`price_zoom=1.0`、`right_offset=0`、`price_shift_px=0`、`_price_anchor_px=0` → 回到最新并清 Y 偏移；HUD“视图已重置 · 回到最新”。`set_symbol`/`set_timeframe`/`set_mode` 同样重置整组视图；`apply_ui_config` 保留当前缩放（只按新上下限 clamp）。
  - 十字光标/悬停：`_hover_pos → _hover_from_pos → hover_idx`；`_kline_legend_rows(width, hover_idx)` 在左上角显示 时间/开/高/低/收/涨跌（%+绝对值）/振幅/成交量 + MA/EMA/BOLL + 副图 header 数值；鼠标离开回最新（`idx=n-1`）。**未完成最后一根**（`is_bar_incomplete`：仅 live；`confirm` → `complete` → `time+tf>now`）**不显示“收”**，改 `未完成 · 形成中`；回测恒 False。
- **绘制内容**：白底、浅灰虚线网格（`chart.grid_dash=[4,4]`，`show_grid`）、绿涨红跌蜡烛（`candle_width_ratio`）、**主图 MA/EMA/BOLL（v3）**、成交量副图（`show_volume`、`volume_height_ratio=0.18`；`volume_overlay=true` 时切换主图底部 22% 量叠，柱体 50% 不透明度）、**副图 MACD/RSI/KDJ/ATR（v3，`sub_indicator`）**、最新价线（`show_last_price_line`）、买卖/信号标记（`show_trade_markers`/`show_signal_markers`）、十字光标、价轴/时轴、图内来源/状态徽标。
- **深度图**：累计买卖深度曲线/面积 + 价格/数量轴、最新价/点差等；由 `orderbook` 结果归一化（`asks` 升序、`bids` 降序，最多 `ui.depth.default_levels` 档，默认 50）。来源标签 `_depth_source()`：
  - `mode=backtest` 或 `method=synthetic` 且 `simulated` → `回测合成盘口`（badge backtest）；
  - `simulated=false` → `实时盘口`（OKX 真实盘口；live badge）；
  - 其它 `simulated=true` → `模拟盘口（Paper）`。
  K 线徽标 `_kline_badge()`：`回测` / `Paper 模拟` / `实时` / `等待行情`。
- **不做**：任何足迹/热力/订单流绘制；不加载 Web 资源；不直接访问网络/控制器（只经 `NativeBridge`）。
- 配置缺省与 `config/ui.json` 的 `chart`/`depth` 对齐；`apply_ui_config` 深合并 section，修改后即时生效（缩放/平移/叠加/配色/指标/价格范围）。v3 新键与算法见 §13。

### 2.4 `native/watchlist.py` — `WatchlistPanel`

- 标题「行情观察」+计数徽标、`管理收藏` 按钮（`manageRequested`）；搜索框（`搜索标的`，匹配显示名/中文名/代码）；筛选下拉：`全部标的` / `★ 收藏 (N)` / `◆ 分组名`；`_WatchRow` 行：星标 ☆/★、标的、最新价/涨跌幅、Sparkline 缩略图；行点击 `symbolSelected(symbol)`。
- 数据：`apply_bootstrap(bootstrap)`、`apply_snapshot(snapshot)`、`set_favorites(fav)`、`favorites_data()`、`selected_symbol()/set_selected()`；收藏保存走 `bridge.update_favorites`（乐观更新、失败回滚）；`favoritesChanged` 通知主窗口。
- Sparkline：`bridge.sparklines()`，约 3.6s 自动刷新（`SPARK_INTERVAL_MS=3600`，仅可见/激活）；`refresh_sparklines()`；失败提示“缩略图刷新失败 · 稍后重试”。
- 页脚：`缩略图 3.6s 自动刷新` / `缩略图 3.6s · 模拟行情` / `回测模式 · 合成缩略图`；右侧 `N 标的`；状态点颜色表示适配器连接状态。
- 空态：“没有匹配的标的 / 试试调整筛选或搜索关键词。”；最小宽度约 236px；`apply_ui(ui)` 更新配色。

### 2.5 `native/order_panel.py` — `OrderPanel`

- 信号：`orderSucceeded(result)`、`toastRequested(message, kind)`、`errorRequested(title, message)`、`refreshRequested()`、`resetRiskRequested()`、`showBacktestRequested()`。
- **v4.1**：`snapshotPatched(dict)` 信号（杠杆设置成功后即时同步主窗 snapshot）；`LeveragePopup`（`Popup|FramelessWindowHint`，400px；`选择杠杆 · 标的`、当前/最大/来源、快捷倍数 `_quick_leverages(max)`、自定义整数、`确定`/`取消`、内联错误）；`ticketLeverageBadge` 可点击 → `_open_leverage_popup` → `bridge.set_symbol_leverage` 异步；成功即时更新 `leverage_map`/账户区/徽标/保证金并关弹层；失败保留弹层 + 内联错误 + `_sync_selection()` 回当前值；`_leverage_error_text()` 权限/模式/不支持文案；`_lev_sanitize()` 脱敏。
- 结构：账户区（live：`账户权益`、USDT、杠杆、余额/可用/浮盈/保证金等；熔断时显示“风控熔断”+ `解除熔断`；backtest：`回测研究环境`、“回测模式不连接交易账户、不显示余额，也不产生实盘委托”、最新回测摘要、“查看回测报告 →”）；`下单票`（环境徽标 `PAPER`/OKX 等、`未武装`/`已武装`/`回测 · 不可下单`；标的+永续；`买价 BID`/`点差`/`卖价 ASK`；手数 spin + 快捷手数 0.5/1/2/5；类型 `市价`/`限价`；限价价格；`预估名义 (USDT)`/`预估保证金`/`预估手续费`；`卖出开空`/`买入开多`；`平多 · N 手`/`平空 · N 手`；错误/提示条）；`持仓`/`委托` 标签（数量徽标、空态、行内 `平仓`/`撤单`）。
- 数据入口：`apply_bootstrap`、`apply_ui`、`set_latest_result`、`set_symbol`、`apply_snapshot`；`stop()`。
- 行为：
  - `_sync_ticket_state()`：回测模式全部禁用并提示“回测模式仅用于研究，不产生实盘委托；切回实盘模式后可下单。”；未武装时开仓禁用、平仓在持仓存在时可用；引擎未运行提示“实盘引擎未运行…开仓与撤单暂不可用。”；`_render_quotes`/`_render_account`/`_render_positions`/`_render_orders` 来自快照。
  - `validate_order()`/`_update_estimates()`：按 `symbols.json` 的 `min_lots/lot_step/max_lots`、最新价、杠杆、费率计算预估；限价 >0 与价格偏离由后端再校验。
  - `_on_open(action)`/`_close_current(side)`：构造 spec（`symbol/action/order_type/lots/price/ref_price/notional/margin/fee/leverage/price_precision/env_label/is_real_money/mode/...`）→ 弹 `OrderConfirmDialog`；确认后才 `bridge.manual_order`（`confirm:true`）；错误用 toast/error 展示。
  - 撤单：`_request_cancel(order)` 轻确认（`ConfirmDialog`）→ `bridge.cancel_order` → 成功 toast/刷新。
  - 全部手动开/平仓都必须经过 `OrderConfirmDialog`；无热键。

### 2.6 `native/dock_tabs.py` — `DockTabs`

- `TAB_DEFS`：`strategy` 策略因子、`backtest` 回测报告、`depth` 深度盘口、`logs` 运行日志；`收起 ▾`/`展开 ▴`；`tabChanged`、`openStudioRequested`、`runBacktestRequested`、`collapseRequested`、`backtestResult/Started/Finished`、`errorOccurred`、`toastRequested`。
- **`StrategyPage`**：当前方案卡（名称/描述/周期/标的/标签、`因子工坊`、`运行回测` 按钮）；`因子矩阵`（因子名/指标/参数/状态）；`信号逻辑`（long/short entry/exit 的条件文本、ALL/ANY）；`最新信号`（来自 live 快照 `signals/last_signal`：时间、标的、动作、reasons、触发价）。回测模式显示“回测模式仅研究”等提示；`set_bootstrap/set_snapshot/set_scheme`。
- **`DepthPage`**：`每次激活/定时刷新` 调 `bridge.orderbook(symbol, depth=ui.depth.orderbook_depth)` + `bridge.trades(symbol, limit=ui.depth.trades_limit)`；卖盘 ASK（价格/数量/累计，最优卖在上方或按列）、买盘 BID、买卖比例条、最新/点差/更新时间；逐笔成交（最新在上）；来源徽标与详情：
  - `回测合成盘口`（来源 回测合成数据（研究））；
  - `OKX 实时盘口`（来源 OKX 订单簿 · 真实资金/模拟盘）；
  - `模拟盘口 · 重建`（来源 PAPER 模拟撮合（Paper 重建盘口，非真实订单簿））。
  `on_activated()`、`refresh_now()`、`reset_for_mode()`、`apply_ui()`；错误显示“盘口读取失败…稍后自动重试”；定时器仅当前 tab 激活时运行（深度间隔 `ui.depth.refresh_ms`，回测下 1400ms）。
- **`LogsPage`**：`运行日志` 标题+状态；类别筛选 chips（全部 + system/market/factors/signals/orders/risk/backtest/errors）；行显示时间/级别/类别/消息/摘要；双击打开 `_LogDetailDialog`（完整消息与 data JSON）；约 3.5s 自动刷新（仅激活）；`F5` 手动刷新。
- `DockTabs`：`apply_bootstrap/apply_snapshot/apply_ui`、`on_activated`、`refresh_now`、`refresh_active`、`refresh_backtest`、`set_collapsed`、`set_ui`；标签页激活驱动对应页刷新；由 `MainWindow` 嵌入并连接信号。

### 2.7 `native/dialogs.py`

| 类 | 用途/要点 |
|---|---|
| `ConfirmDialog` | 通用确认（`confirm(parent, title, message, ok_text=..., cancel_text=..., danger=..., ui=...)`）；用于撤单轻确认、切模式、关闭总开关/自动交易、风险重置、退出等 |
| `ErrorDialog` / `show_error` | 中文错误弹窗（标题、消息；不显示堆栈/密钥） |
| `ArmDialog` | 开启实盘总开关：环境摘要（适配器/环境/权益/方案/限额/回撤/自动交易关闭）；真实资金红框警告 / Paper 蓝框提示 / 环境闸门未满足时禁用提交；显示确认短语（可复制）；必须逐字输入（区分大小写与空格）才能提交；回测模式禁用；调用 `bridge.live_master(True, phrase)` |
| `AutoTradeDialog` | 开启自动交易：当前方案、信号手数、监控标的、允许反手、单笔/持仓/回撤/连续亏损；真实资金红字；仅 live+armed 可提交；调用 `bridge.live_auto(True)` |
| `OrderConfirmDialog` | **所有手动开/平仓强制确认**：环境徽标（PAPER/OKX 模拟/OKX 实盘/回测）、真实资金红框或模拟提示、委托摘要（订单类型/手数/委托价格/参考价/预估名义/保证金/手续费/杠杆）；平仓说明（全量平仓、释放保证金、未武装也可提交）；提交 `bridge.manual_order`（payload 含 `confirm:true`）；失败显示中文错误并保持弹窗 |
| `FavoritesDialog` | 收藏管理：左侧分组列表（`新增分组`/`重命名`/`删除`，名称校验、重复检查、删除确认、删除后标的归属迁移）；右侧标的清单（星标 ☆/★、分组下拉）；`保存收藏`→`bridge.update_favorites`；`saved(favorites)` 信号；`保存后立即生效` |
| `SettingsDialog` | 设置（**v2：8 页**）：图表（MA/成交量/网格即时）、交易（强制二次确认不可关、默认手数、默认订单类型、快捷手数展示）、**交易所 API**（Paper/OKX、demo/live、只读 Base URL、Key/Secret/Passphrase 掩码、`测试连接` 不保存、`保存并应用`→`bridge.save_exchange_settings`，确认后 live 重启引擎并解除武装/回测仅保存）、**智能体 API**（Base URL/Model/API Key/超时/温度、`测试连接`、`保存`→`bridge.save_ai_settings`）、数据与路径（数据/配置/日志目录只读+打开、当前数据源/适配器/环境/确认短语/闸门）、热键（只读）、风险提示（v5.2 可编辑：22 项=17 RiskSlider+17 数值输入+3 开关+2 枚举下拉；`riskSaveBtn`/`riskLockBtn`；保存热更新/锁定持久化/`reset_risk` 锁定期仍可用；见 §26）、关于（版本/PySide6/运行模式/方案/数据目录）；底部 `保存并应用`→`bridge.update_ui(patch)` 仅写图表/交易；`退出程序` 信号；`解除熔断`→`bridge.reset_risk`（确认）；`HOTKEY_META` 定义热键说明 |
| `HelpDialog` | 帮助与快捷键：快速上手、快捷键表（来自 `ui.hotkeys`）、**图表指标与悬停（v3）**、实盘安全闸门、风险提示、当前数据源/环境；QTextBrowser 只读 HTML（不打开外链） |

### 2.8 `native/studio.py` — 策略工坊

- `FactorEditDialog`：添加/编辑单个因子：显示名（≤80）、输出变量 ID（`^[a-z][a-z0-9_]{1,31}$`，唯一；重命名后同步条件引用）、**因子类型 `指标因子（内置 / 外部）` / `自定义公式（DSL） · 可 AI 生成`**、指标下拉（内置/外部）、动态参数表单（int/float/select，带 min/max/step/options 校验）、启用复选框；**v4.1**：`ai_mode=True`（`因子工坊 · AI 生成因子`，AI 区：描述 4–500/示例/名称≤24/`AI 生成因子`/`本地演示生成（非 AI）`/rationale/warnings/公式预览）、`mode_combo`、`formula_host`（公式编辑 + 本地 DSL 校验 + 说明≤500）、`ai_generate_factor` 异步；`factor()` 公式模式返回 `{id,name,kind:"formula",formula,description?,enabled,source}`（无 indicator/params；`source` `user`/`ai`/`local-demo`）；`renamed_from()` 返回旧 ID 以便条件引用同步。
- `FactorStudioDialog`（主对话框，由 `MainWindow` 在 `G` 打开）：方案库（切换/新建/导入/导出/删除/设为当前）、方案基本信息、因子卡（增删改/启用；**v4.1 formula 徽标 `自定义公式` + `AI 生成`/`本地演示`**）、**`✨ AI 生成因子` 入口**、信号逻辑卡、JSON 源码页、图形化关联、校验错误条、`保存方案`/`保存并回测`/`删除保护`/`设为当前`/导入导出等；异步调用 `bridge`（方案/指标/回测/生成因子）；结果经信号通知主窗口刷新策略/回测/图表标记。
- 详细交互见 04 §8 与 06 §4。

### 2.9 `native/backtest_view.py`

- `EquityCurveWidget`：QPainter 权益曲线（策略权益/基准/回撤区间/网格/轴/悬停提示/图例/空态）；`set_result(result)`、`clear()`、`has_data()`；读 `ui` 配色。**v5.2 第 6 项**：`_trade_events`（最多 800 笔；side 兼容 long/short/buy/sell/中文；忽略未知方向/非法时间/超范围；按 entry_time 排序）；有交易时 `lane_h=25`、`plot_top=60`（无交易仍 30），上方事件带上绿下红（entry→exit 4px 圆头线+端帽；左「多」「空」；图例 `多(上) ▲◆`/`空(下) ▼◆`）；曲线多开▲/空开▼/平仓◆（白描边白芯）；hover 事件行；无 trades/旧结果无事件带/标记、原权益曲线/回撤/基准/图例不变。
- `MetricCard`：指标名/值/副文案。
- `BacktestTab`：`回测报告` 顶栏（`BACKTEST REPORT`、`回测研究` 徽标、`历史结果` 下拉、`运行回测`）；元信息（方案/周期/标的/根数/数据源，`合成演示` 徽标 + 演示提示条）；8 指标卡；`权益曲线` 卡；`交易明细` 表（13 列：`# / 标的 / 方向 / 开仓时间 / 开仓价 / 平仓时间 / 平仓价 / 手数 / 净盈亏 / 盈亏% / 手续费 / 退出原因 / 持仓`，净盈亏=已扣手续费后的平仓盈亏）；空态/加载中/错误条；`history_combo` 切换历史结果；`run_backtest(scheme_id=None)` 异步调用 `bridge.run_backtest` 并刷新；`refresh()` 按当前 active 方案加载最新结果；`resultReady/backtestStarted/backtestFinished` 信号；`current_result()`、`is_loading()`。
- 注意：`运行回测` 只运行回测（不自动切运行模式）；是否切模式以 `MainWindow` 的“保存并回测”/运行回测流程为准（见 04/06）。

### 2.10 `native/widgets.py`

- 主题/格式化辅助：`palette/repolish/qcolor`、`make_button/make_label/set_badge/make_badge/hline/vline/clear_layout`、`to_float/fmt_num/fmt_price/fmt_signed/fmt_pct/fmt_lots/fmt_time/fmt_datetime/fmt_log_time`、`display_symbol/symbol_name/shorten`、`action_label/signal_tone/category_label/category_role`、`env_state/env_from_bootstrap`（统一环境标识：适配器、模拟/真实、模式、badge/short/label）。
- 自绘控件：`Sparkline`、`ToggleSwitch`、`Segmented`（分段按钮）、`StatusDot`、`BrandMark`、`EmptyState`、`ToastOverlay`（toast：info/success/warn/error，`toast_duration_ms`）。

### 2.11 `native/main_window.py` — `MainWindow`

- 窗口：`QMainWindow`，标题 `TradingFlow · 量化终端`；初始尺寸取 `app.json.window`（`_initial_window_size()`，默认 1536×900，缺省 1500×900），`setMinimumSize(1180,720)`；右下 `ToastOverlay`。
- **顶栏**：品牌（`TRADINGFLOW 量化终端` / `QUANT TERMINAL`）、模式分段（`实盘模式`/`回测模式`）、环境胶囊（`PAPER · 模拟盘` / `OKX · 模拟盘` / `OKX · 实盘` / `回测模式 · 合成研究` + 状态点 + 时钟）、`自动交易` ToggleSwitch、`实盘总开关 · 未武装/已武装`、`面板 ▾` 菜单（行情观察/交易侧栏/底部面板/重置面板布局）、`设置`、`帮助`。
- **主图工具条**（`_ChartToolbar`）：标的 + 类型/来源/仅行情徽标、周期分段、`K线`/`深度图` 分段、`MA`/`成交量`/`网格`、`重置视图`、`⧉`、**`⚙ 指标`（v3，紧凑模式显示“指标”）**、`chart_status`；窄宽度自动紧凑。`_open_indicator_settings()` → `IndicatorSettingsDialog`（`applied` → `_on_indicators_applied` → `chart.apply_ui_config`）；`_sync_indicator_button()` 更新 tooltip 摘要。
- **主工作区**：`root_splitter`（7px 手柄）= `WatchlistPanel`（左，默认 258px）+ 中间 `center_splitter`（7px 手柄；工具条 + `MarketChart`；下方 `DockTabs` 默认高 **330px**，选回测报告自动 380，用户拖动后以用户为准）+ `OrderPanel`（右，默认 334px）；布局写 `ui.json.layout`（520ms 防抖；关闭时同步保存）；`panel ▾`/Dock 收起/拖拽分隔条都会写回。v2 新增 `_popped` 卡独立窗口与 `_open_reparent_popout` / `_open_card_popout` / `_on_popout_closed`（见 §12）。
- **底部状态栏**：连接状态/数据源/当前方案/模式/风控/免责声明/更新时间；**数据与轮询**：`POLL_LIVE_MS=400`、`POLL_BT_MS=1500`（`_poll_interval` 随模式）、时钟 1s、UI 保存 520ms；watchlist 3.6s sparkline；chart/depth/logs 各自定时器；`F5` 的 `refresh_all()` 重读 bootstrap、快照、方案、图表、当前 dock 页、缩略图。
- **信号编排**：watchlist 选标的→chart/order/depth/工具栏；`orderSucceeded`→刷新快照+toast；`openStudioRequested`/`runBacktestRequested`→工坊/回测；`backtestResult`→`latest_result`/标记/回测报告；工坊 `saved/activated/backtested`→重载方案/报告/模式/标记；favorites 变更→watchlist；settings 保存→chart/order 即时应用；`toastRequested/errorOccurred`→toast/错误弹窗。
- **弹窗**：`ArmDialog`、`AutoTradeDialog`、`OrderConfirmDialog`（由 OrderPanel 弹）、`FavoritesDialog`、`SettingsDialog`、`HelpDialog`、`FactorStudioDialog`；`_on_arm_clicked`（未武装→ArmDialog；已武装→确认关闭）；`_on_auto_toggled`（开→AutoTradeDialog；关→确认）；`_request_mode`（→backtest 且 armed/auto 时确认；→live 直接）；`_on_reset_risk`（确认→`bridge.reset_risk`）。
- **热键**：`_setup_shortcuts()` 从 `ui.hotkeys` 读取 `reset_view/refresh/open_studio/toggle_depth/open_settings/help/toggle_fullscreen` → `QShortcut(WindowShortcut)`；焦点在文本输入/数字框、模态对话框打开或窗口失焦时禁用（`_shortcut_ok`）。
- **生命周期**：`closeEvent`→`shutdown()`：停 `_poll_timer/_clock_timer/_ui_save_timer`、同步保存 UI/布局、禁用快捷键、`chart.stop()`、watchlist/order/dock `.stop()`、隐藏 toast、`bridge.shutdown()`（→controller.shutdown）；`设置 → 退出程序` 先确认再退出；`_on_mode_ok` 同步 chart 模式、轮询间隔、dock 模式并刷新快照/方案/回测。
- 详细操作见 04；以实际代码为准。

## 3. 基础模块

### 3.1 `tradingflow/paths.py`

- `resolve_paths(data_dir=None, *, portable=False, frozen=None) -> AppPaths`：优先级 `--data-dir` → `TRADINGFLOW_DATA_DIR` → `--portable`/`TRADINGFLOW_PORTABLE`/`.portable` → 冻结版 `%LOCALAPPDATA%\TradingFlow` → 源码 `var/`。
- `bootstrap_runtime(paths) -> dict`：创建 `config/schemes/logs/factor_library/results/exports/plugins/{exchanges,datasources,indicators}`；从资源 `config/` 复制缺失文件（跳过 `secrets.local*`），**不覆盖**已有文件；返回 `seeded_files`。
- `resolve_external_file(paths, relative)`：外部指标脚本搜索顺序 `data_dir/plugins/indicators` → `data_dir` → `resource_root` → `app_dir`。
- `AppPaths` 字段：`resource_root`（打包后 `_MEIPASS` / `_internal`）、`app_dir`（exe 目录）、`data_dir`、`config_dir`、`templates_dir`、`schemes_dir`、`logs_dir`、`library_dir`、`results_dir`、`exports_dir`、`plugins_dir`、`docs_dir`、`examples_dir`、`assets_dir`、`portable`。`to_public_dict()` 只暴露 UI 需要的路径（不含密钥）。旧 `web_dir` 已移除。

数据目录规则详见 [01-architecture.md §8](01-architecture.md#8-数据目录与持久化)。

### 3.2 `tradingflow/config.py`

`ConfigStore(config_dir)`：读取 `app.json / live.json / risk.json / backtest.json / exchanges.json / data_sources.json / indicators.json / symbols.json / ui.json / favorites.json` 与 `schemes/*.json`。暴露：

`load(name)`、`save(name, data)`、`symbols()`、`symbol_map()`、`ui()`、`risk()`、`backtest()`、`live()`、`exchanges()`、`data_sources()`、`indicators()`、`favorites()`、`update_ui(patch)`、`update_favorites(payload)`。

- 读取时按 mtime 自动热重载；写配置使用原子写入，避免崩溃产生半截文件。
- `update_ui(patch)`：深合并、拒绝 NaN/Infinity、校验 `theme/layout/chart/depth/order/hotkeys` 形状（旧 `level2` 仍被接受但不再使用；`depth` 为当前配置）。
- `update_favorites(payload)`：校验分组 id/name 长度、id 唯一、标的在 `symbols.json` 中、分组存在；保存 `favorites.json`。
- 修改配置后一般无需重启（UI 设置、收藏、指标配置热生效）；涉及 `live.adapter`、适配器/数据源注册表、端口等启动期参数时请重启程序。
- 旧 `app.json` 的 `browser*`/`open_ui_on_start`/`idle_exit_seconds` 键已删除；旧数据目录若残留这些键会被忽略（不会报错）。

### 3.3 `tradingflow/logging.py`

`StructuredLogger(logs_dir, level="INFO", max_bytes=..., backup_count=...)`：

- 写入 `<data_dir>/logs/<category>-YYYYMMDD.jsonl`（JSONL，按大小轮转）；
- `info/warning/error/exception(category, message, data=None)`、`log(category, message, data, level)`；`query(category=None, limit=200)` 最新在前；`categories()`；
- 类别：`system, market, factors, signals, orders, risk, backtest, errors`；
- 绝不记录 API 凭证/签名/Passphrase；`GET /api/logs?category=&limit=&level=`（自动化模式）与原生“运行日志”标签页使用；顶层异常写 `fatal.log`（`tradingflow/app.py`）。

### 3.4 `tradingflow/utils.py`、`timeframes.py`、`synthetic.py`、`version.py`

- `now_ms()`、`utc_iso()`、`new_id(prefix)`、`deep_merge()`、`atomic_write_json()`、`read_json()`、`safe_float()`、`round_to_step(value, step, mode="down"|"nearest"|"up")`、`decimals_for_step()`。
- `TIMEFRAMES=["1m","5m","15m","1h","4h","1d"]`、`TF_MS`、`tf_to_ms()`、`align_time(ts, tf)`；周锚 `WEEK_MS` 用于合成数据稳定。
- `generate_klines(...)` / `generate_for_symbol(...)`：同一 UTC 周内、同一参数下路径稳定；推进 `end_time` 时历史尾部一致；仅用于演示/测试，**不代表真实市场**。
- `__version__="1.0.0"`、`APP_NAME="TradingFlow"`、`APP_ID="TradingFlow"`、`APP_TAGLINE="TradingFlow 交易终端"`。

## 4. 指标与因子

### 4.1 `tradingflow/indicators/`

`IndicatorService(config_path, search_dirs=None, logger=None)`：`list_indicators()`、`get_indicator(id)`、`compute(factor, klines, context=None) -> list[float|None]`、`validate_params(id, params)`、`refresh()`、`close()`。

内置指标（与 K 线等长，warmup 为 `None`；`source` 可选 `close/open/high/low/hl2/hlc3/ohlc4/volume`）：

| 指标 id | 参数（默认） | 输出 |
|---|---|---|
| `sma` | `period`（20）, `source="close"` | 简单移动平均 |
| `ema` | `period`（20）, `source="close"` | 指数移动平均 |
| `rsi` | `period=14`, `source="close"` | 0–100 |
| `atr` | `period=14` | 平均真实波幅 |
| `macd_hist` | `fast=12`, `slow=26`, `signal=9` | MACD 柱 |
| `bb_percent_b` | `period=20`, `mult=2.0` | %B（0 下轨、1 上轨） |
| `bb_width` | `period=20`, `mult=2.0` | (上轨−下轨)/中轨 |
| `vwap` | `period=20`（0 = 累计） | 滚动 VWAP |
| `volume_ratio` | `period=20` | 当前量 / 均量 |
| `roc` | `period=12`, `source="close"` | 变动率（%） |

外部指标钩子在 `config/indicators.json.external` 定义：`kind` 为 `python_worker` / `command` / `http`，可选 `script/command/url/params/timeout_sec` 等；参数 schema 与内置一致（`int/float/select`），带 `min/max/step/options`。详见 [03-extension-interfaces.md](03-extension-interfaces.md) 与 [06-add-factor.md](06-add-factor.md)。

`worker.py`：`run_indicator_worker(script_path)` 读取 stdin JSONL、响应 stdout JSONL；脚本需提供 `calculate(payload)`；每次计算独立子进程；超时与长度不符转 `IndicatorError`。

### 4.2 `tradingflow/factors/`

- `FactorEngine(indicators)`：
  - `validate_scheme(scheme, known_symbols=None) -> list[str]`（中文错误列表）；
  - `compute_series(scheme, klines) -> {factor_id: [values]}`；
  - `evaluate_bar(scheme, series, index) -> {flags, action, reasons, conflict, values}`；
  - `evaluate_latest_closed(scheme, klines)`：用倒数第二根（最后未收盘）评估。
- **v4.1 formula 因子**：`is_formula_factor(factor)`（`kind=="formula"` 或非空 `formula`）；`validate_scheme` formula 分支：`kind` 只能 `formula`（或省略）、`formula` 必填且过 `validate_formula_expr`、拒绝 `indicator`/非空 `params`；`compute_series` 用 `evaluate_formula_expr(formula, bars)`（**不调用 IndicatorService**；长度不符 `FACTOR_FORMULA_OUTPUT_INVALID`，异常 `FACTOR_FORMULA_ERROR`）；与 AI 自定义指标共用同一安全 DSL；formula 因子进入信号/回测/图形/因子卡/AI 优化，旧 indicator 因子路径不变。
- 条件 DSL：`{"all":[...]} / {"any":[...]} / {"not":cond}` 可嵌套；叶子 `{"left":fid,"op":">"|">="|"<"|"<="|"cross_above"|"cross_below","right": number | {"factor": "fid"}}`。
- 信号键：`long_entry / short_entry / long_exit / short_exit`（至少一个入场）；`cross_*` 在首根或任一为 `None` 时为 False。
- `FactorRepository(schemes_dir, results_dir, logger=None, max_results_per_scheme=20)`：`list_schemes() / get_scheme(id) / save_scheme(scheme) / delete_scheme(id) / export_scheme(id) / import_scheme(payload, overwrite=False) / save_result(scheme_id, result) / list_results(scheme_id) / latest_result(scheme_id)`；按 mtime 自动热重载；导出格式 `{"format":"tradingflow.scheme.v1","exported_at":ISO,"scheme":{...}}`；导入接受 wrapper 或裸 scheme；同 id 冲突且 `overwrite=false` → `SchemeExistsError`（API 409 `SCHEME_EXISTS`）；方案/结果保存在数据目录；删除当前 active 方案返回 `ACTIVE_SCHEME`，最后一套返回 `LAST_SCHEME`。
- 错误类型：`FactorValidationError`、`RepositoryError`、`SchemeNotFoundError`、`SchemeExistsError`。

## 5. 数据源

`tradingflow/datasources/`：`KlineDataSource`（抽象）、`DataSourceError`、`DataSourceRegistry`、内置实现（`builtin.py`）。

| 源 id | 读取规则 | 备注 |
|---|---|---|
| `synthetic` | 按 `symbols.json` 的参考价/波动率与 `seed/end_time` 生成确定性 K 线 | 默认；`is_demo=True`；只用于演示/测试 |
| `jsonfile` | `<data_dir>/<dir>/<symbol>_<timeframe>.json`，数组或 `{"klines":[...]}` | 过滤 `time<=end_time`、升序取末尾 `limit`；实时不加时间过滤；缺文件 `DATA_NOT_FOUND` |
| `sqlite` | `klines(symbol,timeframe,time,open,high,low,close,volume)`，主键 `(symbol,timeframe,time)` | `path` 相对 data_dir；参数化查询；错误转 `DataSourceError` |
| `http` | `GET {base_url}{klines_path}?symbol&timeframe&limit[&end_time]`（实时加 `realtime=1`） | 响应接受 `{"data":[]}`/`{"klines":[]}`/裸数组；Bearer 来自 `token_env`；超时/错误转 `DataSourceError` |
| 外部插件 | `<data_dir>/plugins/datasources/*.py`，`KlineDataSource` 子类 + 类属性 `source_id/display_name` | 按文件摘要热加载；ID 与内置冲突会被忽略并记日志；构造参数 `(config,symbols,data_dir,logger)` |

`DataSourceRegistry(plugin_dirs=None, logger=None)`：`list_sources()`、`create(source_id, config, symbols=None, data_dir=None)`（会 `connect()`）、`refresh()`。`config` 可为该源块或整个 `data_sources` 配置。

## 6. 交易所适配器

`tradingflow/adapters/`：`ExchangeAdapter`（ABC）、异常层、`PaperExchange`、`OkxExchange` + `OkxPublicWebSocket`、`ExchangeRegistry`。

### 6.1 异常层（`adapters/base.py`）

| 异常 | 默认 code | 语义 |
|---|---|---|
| `ExchangeError` | `EXCHANGE_ERROR` | 通用；可带 `details/http_status`；`to_dict()` |
| `ExchangeAuthError` | `EXCHANGE_AUTH_ERROR` | 凭证缺失/失效；缺失时 `CREDENTIALS_MISSING` |
| `ExchangeRateLimitError` | `EXCHANGE_RATE_LIMIT` | 限频（OKX 50011/50013、HTTP 429） |
| `ExchangeConnectionError` | `EXCHANGE_NETWORK_ERROR` | 网络/超时 |
| `ExchangeNotSupportedError` | `EXCHANGE_NOT_SUPPORTED` | 不支持的模式/产品（如 OKX 未知 `posMode`、逐仓、非 SWAP 产品等） |

### 6.2 抽象接口

`ExchangeAdapter(adapter_id, display_name, environment, is_simulated, is_real_money, supports_websocket)`；构造 `(config=None, symbols=None, logger=None)`。核心方法：

`connect()`、`disconnect()`、`is_connected()`、`get_ticker(symbol)`、`get_tickers(symbols=None)`、`get_klines(symbol, timeframe, limit=300)`、`get_orderbook(symbol, depth=10)`、`get_recent_trades(symbol, limit=50)`、`get_balance()`、`get_positions()`、`place_order(request)`、`cancel_order(order_id, symbol=None)`、`get_order(order_id, symbol=None)`、`get_open_orders(symbol=None)`、`close_position(symbol, position_side=None, lots=None)`（默认实现：查持仓→reduce-only 市价单）、`health()`、`server_time_ms()`。

统一数量单位为 base 币；`lots` 仅展示。`get_orderbook` 驱动原生深度图/盘口（OKX 真实请求、Paper 模拟、回测不走适配器）。完整字段与示例见 03。

### 6.3 Paper（内置模拟所）

`adapter_id="paper"`、`environment="simulated"`、`is_simulated=True`、`is_real_money=False`。配置来自 `live.json.paper`（`initial_balance=100000`、`leverage=5`、`taker_fee_rate=0.0005`、`maker_fee_rate=0.0002`、`time_scale=12`、`tick_interval_ms=250`、`slippage_bps=0.8`、`target_spread_bps=1.6`、`history_warmup=120`）。行为要点：

- 模拟时钟：启动时对齐真实时间，按 `time_scale` 推进；`server_time_ms()` 返回模拟时间；6 标的 × 6 周期，懒生成/缓存历史并随 tick 更新；
- 市价按对手价 ± 滑点成交；限价 buy 当 ask≤limit、sell 当 bid≥limit 时成交；挂单可撤；
- 开仓手续费从 `balance` 扣；同向加仓加权均价；反向开仓报 `OPPOSITE_POSITION`（由引擎先平）；保证金不足 `INSUFFICIENT_MARGIN`；
- `reduce_only` 校验方向与持仓，数量超过自动截断；无持仓 `NO_POSITION`；
- `get_orderbook(symbol, depth)` 按请求档位返回模拟盘口（默认请求 50 档、最多 50 档），`simulated=True`；
- **简化**：限价挂单不冻结保证金/不占可用额度；不模拟部分成交、资金费率、强平；每次 `connect()` 重置；所有输出 `simulated=True`。

### 6.4 OKX（`okx.py` / `okx_ws.py`）

见 [05-add-exchange.md](05-add-exchange.md) 的完整说明。核心：

- 仅 `SWAP` 永续、`cross` 保证金；**持仓模式自动识别并支持 `net_mode` 与 `long_short_mode`**（`pos_mode` 默认 `auto`，以 `GET /account/config.posMode` 为准；显式配置不一致自动适配并 warning；未知模式才 `ExchangeNotSupportedError`）；
- 签名 `HMAC-SHA256(secret, timestamp+METHOD+requestPath+body)` → Base64；`timestamp` 为 UTC ISO8601 毫秒；demo 加 `x-simulated-trading: 1`；
- 凭证 `SecretStore` 读取（环境变量优先，`secrets.local.json` 次之）；缺失 `ExchangeAuthError(code="CREDENTIALS_MISSING")`，只暴露变量名；
- 数量：`qty(base) → contracts=qty/ctVal`，按 `lotSz` 向下取整并校验 `minSz`；限价按 `tickSz` 四舍五入；**net**：平仓 `reduceOnly:true`、不传 `posSide`；**long_short**：每单必传 `posSide`（开/加多 buy+long、开/加空 sell+short、平多 sell+long、平空 buy+short）、**不送 `reduceOnly`**；未给 `position_side` 时按 `side`+`reduce_only` 推导，方向不一致 `INVALID_ORDER`；下单**不自动重试**；
- 错误映射：网络/超时→连接错误；50011/50013/HTTP 429→限频；50102/50105/50110/50111/50112/50113/50114→认证；51008→`INSUFFICIENT_MARGIN`；其它非 0→`OKX_ERROR` + `details.okx_code/okx_msg`；
- 可选公共 WS：`use_websocket=true` 时订阅 `tickers` 频道并缓存，失败/缺 `websockets` 包静默降级 REST；不做私有 WS；
- `get_orderbook` → `GET /api/v5/market/books?instId=&sz=`：真实盘口，`simulated=false`；归一化为 asks 升序/bids 降序，`size` 按 `ctVal` 换算 base 币；经 controller/bridge 进入原生深度图与盘口页；
- v5.2.1 优化下 `network_transport.rate_limit_enabled=true` 时公共/私有请求统一令牌桶；整体回退 transport 优化可恢复旧行为；
- **v3.2 网络层**：`proxy` 默认 `auto`（显式/环境 `NO_PROXY`/Windows 系统代理/本机 HTTP 代理 `CONNECT` 探测 7897 等/直连；`direct`/`off` 强制直连；不支持 SOCKS5）；`health()` 含 `proxy`（脱敏）/`proxy_source`；连接日志带 proxy/source。默认 `UrllibTransport` 用 `http.client` 池化 **HTTP/1.1 长连接**（空闲 40s 重建；GET/HEAD 断连安全重试 1 次；**POST 永不自动重试**）；`disconnect()` 关闭连接池；`transport` 可注入。**v3.2b**：线程安全共享池（借出/归还；最多 8 条/目标）+ `connect` 成功后 `warmup(count=5)` 并行预热；真实并发只读 **12/12**（6 线程）、单请求 189.6–238.3ms、批量 tickers 448.1ms、首轮最大 448.1ms 全部 <500ms；`connect` 2.04s（含预热）。本机 live 只读实测 `last_latency_ms=252.5ms`、`get_balance` 211.7–367.4ms（均值 244.6ms）、`get_ticker` 199.2–228.1ms（均值 212.9ms），稳态 <500ms（首次建连 0.6–0.7s 正常）；真实账户 `pos_mode=long_short` 自动识别成功（未下单）。详见 05 §3.9；
- **v4 杠杆**：`get_leverages(symbols=None, force=False)` 逐标的 `GET /api/v5/account/leverage-info?instId=<sym>&mgnMode=<td_mode>`（auth；并发 max 4；30s 缓存，`leverage_ttl_sec` 可配/默认 30）；`_map_leverage_rows` 保留 long/short/net，综合 leverage 在 long≠short 时取 max；部分失败记 `last_leverage_errors`、旧缓存保留，全部失败抛映射错误；返回 `{symbol:{symbol,long,short,net,leverage,max_leverage,mgn_mode,source:"okx_account",updated_at_ms}}`。`_max_leverage_for` 优先 meta/`symbols`，其次 `config/instruments.json` 的 `max_leverage`；`get_leverages` 不写 `ui.json`。`health()`/日志不泄凭证。
- **v4.1 设置杠杆**：`set_leverage(symbol, leverage, *, mgn_mode=None)` → `POST /api/v5/account/set-leverage`；`cross`（含 long_short）**一次请求** `{instId, lever:"<int>", mgnMode:"cross"}`（无 `tdMode`/`posSide`/`reduceOnly`；多空同时生效）；`isolated+long_short` 分 `posSide=long/short` 两次、`isolated` net 一次；仅 SWAP/tradable；`leverage` 为 1..max 整数（非法 `INVALID_LEVERAGE`，**不发请求**）；先参数校验后 `_ensure_auth()`；成功更新 `_leverages_cache[sym]`/`_leverages_at`/`_leverages_at_ms`、清 `_leverage_failed`；`sCode` 映射错误；错误/health 不泄密钥；返回 `{ok,symbol,long,short,net,leverage,max_leverage,mgn_mode,source,updated_at_ms}`。
- **v2 实测范围**：OKX **公共只读行情已通过真实公共接口实测**（目录 2,135；SPOT/SWAP/FUTURES 的 ticker/K 线/盘口/逐笔；当前网络慢，延迟可能秒级）；**v3.2 真实 live 只读探测已实测（未下单）；demo 私有交易、真实下单与私有 WS 未验收**；离线测试见 `tests/test_okx.py`，`test_exchange_connection` 仅 loopback mock。交易仅支持 558 个 USDT 线性永续；其他产品仅行情（`INSTRUMENT_NOT_TRADABLE`）。

### 6.5 `ExchangeRegistry`

`ExchangeRegistry(plugin_dirs=None, logger=None, *, config_dir=None, data_dir=None)`：`list_adapters()`、`create(adapter_id, config, symbols, logger=None)`（**不自动 connect**，由调用方 `connect()`）、`refresh()`。内置 `paper`、`okx`；外部插件 `<data_dir>/plugins/exchanges/*.py`，扫描 `ExchangeAdapter` 子类并按 `adapter_id` 注册；与内置/先前 id 冲突的插件被忽略并记日志；插件加载失败不影响内置适配器，修改后自动重载（保留上一可用版本）。

## 7. 密钥与风控

### 7.1 `tradingflow/secrets.py`

`SecretStore(config_dir)`：`get(name, default=None)`（**先环境变量、后 `secrets.local.json`**）、`status(names) -> [{name, present}]`。支持两种文件格式：

```json
{"OKX_DEMO_API_KEY": "...", "OKX_DEMO_API_SECRET": "...", "OKX_DEMO_API_PASSPHRASE": "..."}
```
或嵌套：
```json
{"okx_demo": {"api_key": "...", "api_secret": "...", "passphrase": "..."}}
```
（实盘段为 `okx_live`；字段别名兼容 `apiKey`/`apiSecret`/`secret` 等，建议使用文档写法。）文件缺失/损坏时静默视为无本地密钥；不打印、不缓存明文到日志；`status()` 只返回是否存在。

### 7.2 `tradingflow/risk/manager.py`

`RiskManager(config, logger=None, clock=None)`：`start(equity)`、`update_equity(equity)`、`check_order(request, *, equity, available, mark_price, position_qty=0.0, open_orders=None)`、`register_order(request=None)`、`on_trade_closed(pnl)`、`reset_halt(equity=None)`、`check_stop_loss(position, mark_price)`、`check_take_profit(position, mark_price)`、`snapshot()`。规则与错误码见 [01-architecture.md §7](01-architecture.md#7-风控模型)。`RiskError` 携带 `code/message/details` 与 `to_dict()`。

## 8. 回测、实盘与控制器

### 8.1 `tradingflow/backtest/`

- `BacktestEngine`：`run(scheme, symbols=None, timeframe=None, bars=None, source_id=None)`；只读数据源；事件驱动；结果结构见 [01-architecture.md §4.3](01-architecture.md#43-回测)。`metrics.py` 计算收益、回撤、夏普、胜率、利润因子、基准等。
- 结果字段：`result_id, scheme_id, scheme_name, created_at, started_at, finished_at, duration_ms, symbols, timeframe, bars, source, source_is_demo, config, metrics, equity_curve, trades, markers, risk, warnings`。

### 8.2 `tradingflow/live/`

- `LiveEngine`：后台线程见 01 §4.4；`start()/stop()/snapshot()/manual_order(payload)/manual_cancel(payload)/set_armed(enabled)/set_auto(enabled)/live_state()/reset_risk()/set_scheme(...)` 等（以实际代码为准）。
- **v4 杠杆**：`leverage_map`、`leverage_updated_at_ms`；`_refresh_leverages(force=False)`（启动/激活标的 `force=True`；TTL 20s；失败保留旧值+告警）；`_leverage_for(symbol, side=None)`（side→long/short→综合→回退 `risk.leverage`，Paper 5×）；手动开/平仓按方向/目标腿实际杠杆写 `req.leverage`，策略手数按 `available×实际杠杆` 估算，`_submit` 传 `risk.check_order(leverage=...)`，protective 用对应腿杠杆；`snapshot.live.leverage_map`/`leverage_updated_at_ms` 仅 OKX 有数据时出现（Paper 旧形状不变）。
- **v4.1 `set_symbol_leverage(payload)`**：运行中 + active/tradable + `leverage` 1..max（`leverage_map.max_leverage`→meta→100）整数校验（`INVALID_LEVERAGE`）；无 `set_leverage` 的适配器（Paper）→ `LEVERAGE_NOT_SUPPORTED`（固定 `live.paper.leverage`/5×）；认证/权限错误追加“修改杠杆需要交易权限的 API Key；当前只读/无权限 Key 无法设置”；**仅成功**更新 `leverage_map[sym]`/`leverage_updated_at_ms` 并写 system 日志；失败保持旧 map；返回 `{ok,symbol,leverage,long,short,max_leverage,mgn_mode,leverage_map,leverage_updated_at_ms}`。
- `depth.py`：**仅** `synthetic_orderbook()`（回测模式按最新收盘价合成盘口，`simulated=True`）与 `synthetic_trades()`（回测或 OKX 逐笔缺失时的合成兜底）；不再有足迹/热力/orderflow。Paper 盘口由 `PaperExchange.get_orderbook` 生成；OKX 盘口来自真实 `books` 请求。
- `errors.py`：`LiveError(message, code, status, details)`；`to_dict()`，API 按 `status` 输出，原生 UI 用 `error_text` 转中文提示。

### 8.3 `tradingflow/services/controller.py`

`AppController(paths, config, logger, ui_mode=False)`：`start()/shutdown()`；`bootstrap()/snapshot()`；`set_mode()`；`list_schemes/get_scheme/save_scheme/delete_scheme/validate_scheme/export_scheme/import_scheme/select_strategy`；`run_backtest/latest_result/list_results/get_result`；`get_klines/get_orderbook/get_trades/get_sparklines/get_logs`；`get_favorites/update_favorites/get_ui/update_ui`；`manual_order/cancel_order/get_orders`；`live_master/live_auto/reset_risk`；`heartbeat()/should_idle_exit()/request_shutdown()`；`list_indicators/list_adapters/list_data_sources/get_symbols`。回测互斥（`BACKTEST_RUNNING` 409）。首次启动按 `auto_run_first_backtest` 自动跑 active 方案种子回测。
- **v4.1 用例**：`generate_custom_factor(payload)`（→ `ai_studio.generate_factor`；只返回 factor，不接方案）；`set_symbol_leverage(payload)`（非 live → `WRONG_MODE` 409；无引擎 → `LIVE_ENGINE_UNAVAILABLE` 503；否则 engine；**仅 bridge/原生 UI，无新增 HTTP 路由**）。
- `get_orderbook` 默认深度：优先 `ui.depth.orderbook_depth`，回退旧 `ui.level2.orderbook_depth` 再回退 10；原生 UI 显式传 `ui.depth.default_levels`（深度图）与 `orderbook_depth`（盘口页）。
- `ui_mode` 仅表示是否原生界面模式（`heartbeat`/`should_idle_exit` 相关；原生窗口不使用 idle 自动退出）。

## 9. HTTP API（仅 `--no-open` / `--api` 自动化模式）

> 原生窗口**不启动** HTTP 服务。`--no-open`/`--api` 才启动本地 `ThreadingHTTPServer`（默认 `127.0.0.1:8765`）；`/`、`/index.html` 只返回 API-only JSON，**无 Web 页面/静态资源**；旧 `/api/orderflow` 已删除（404）。API 是脚本/测试/外部集成接口，不是产品 UI。

**基础**：`http://127.0.0.1:8765`（可被 `app.json`/`--port`/`--host` 改变；端口占用尝试后续最多 10 个）；请求/响应均为 JSON（导出为 JSON body）；错误统一 `{"error": "CODE", "message": "中文可读", "details": ...}`。

**本机安全边界**（详见 [01-architecture.md §10](01-architecture.md#10-本地-api-安全边界仅自动化模式)）：

- **Host** 必须在允许列表（回环 `localhost/127.0.0.1/::1` + 绑定地址 + 本机主机名/解析地址）且端口与实际监听端口一致；带 **Origin** 时须同源（`Origin: null`/跨站 → 403）；带 `Sec-Fetch-Site` 的写请求只允许 `same-origin`/`none`；否则 `403 FORBIDDEN_ORIGIN`。
- **写接口**（POST/PUT/DELETE/PATCH）带请求体必须 `Content-Type: application/json`（否则 `415 UNSUPPORTED_MEDIA_TYPE`）；拒绝 `NaN`/`Infinity` 非法 JSON；不接受 chunked 请求体；请求体上限 2 MiB（413）；空 body 的写请求可省略 Content-Type。
- 安全响应头：`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Cross-Origin-Resource-Policy: same-origin`、`Permissions-Policy`、`Content-Security-Policy`（防御性响应头；不提供任何页面/脚本）。
- 默认仅绑定 `127.0.0.1`；**非回环绑定默认拒绝**。远程模式必须显式 `allow_remote=true` 且配置 `api_token` 或 `TRADINGFLOW_API_TOKEN`；配置 token 后除 `GET /api/health` 外所有 `/api/*` 要求 `Authorization: Bearer <token>`。不要把端口暴露公网；上述 Host/Origin 检查仍用于 CSRF/DNS 重绑定防护。
- `/api/exchanges` 与 `bootstrap.adapters` 的 `environment` 与 `bootstrap.live` 一致（`environment=live` 时不会误报 demo）。

| 方法 | 路径 | 说明 / 主要参数 |
|---|---|---|
| GET | `/api`、`/api/` | 服务信息（无 Web UI 提示） |
| GET | `/api/health` | `{ok,name,version,api,mode,time_ms}` |
| GET | `/api/bootstrap` | 启动数据：符号/指标/适配器/数据源/方案/UI/收藏/风控/回测配置/实盘安全状态/最新结果/路径 |
| GET | `/api/snapshot` | 当前模式快照对象（**直接在顶层**：`mode, adapter, live, account, positions, tickers, ...` + `ok`） |
| GET | `/api/indicators` | 指标元数据列表（含参数 schema） |
| GET | `/api/exchanges` | 适配器列表（paper/okx/插件） |
| GET | `/api/data-sources` | 数据源列表 |
| GET | `/api/symbols` | 标的配置 |
| GET | `/api/klines` | `symbol, timeframe, limit(1–1000, 默认 420), source?`（仅回测） |
| GET | `/api/orderbook` | `symbol, depth?`（1–50；默认取 `ui.depth.orderbook_depth`，回退 10）；OKX 真实/Paper 模拟/回测合成 |
| GET | `/api/trades` | `symbol, limit?(默认 50，1–200)` |
| GET | `/api/sparklines` | 各标的最近约 40 根 1m 收盘（缓存约 2s） |
| GET | `/api/logs` | `category?, limit?(默认 150), level?` |
| GET/PUT | `/api/favorites` | 读取 / 更新收藏分组与映射 |
| GET/PUT | `/api/config/ui` | 读取 / 局部更新 UI 配置 |
| GET | `/api/schemes` | 方案摘要列表 |
| GET | `/api/schemes/{id}` | 方案详情 |
| POST | `/api/schemes` | 保存/更新方案（校验失败 400 + 错误列表） |
| DELETE | `/api/schemes/{id}` | 删除方案；当前 active → 409 `ACTIVE_SCHEME`；最后一套 → 409 `LAST_SCHEME` |
| POST | `/api/schemes/validate` | 仅校验，不保存 |
| POST | `/api/schemes/import` | `{payload: wrapper|scheme, overwrite?: false}`；冲突 409 `SCHEME_EXISTS` |
| GET | `/api/schemes/{id}/export` | 导出 JSON（`tradingflow.scheme.v1`） |
| POST | `/api/backtest/run` | `{scheme_id?, timeframe?, bars? 50–16000, symbols?, source?}`；返回 `{ok, result, scheme_id, result_id}` |
| GET | `/api/backtest/latest` | `scheme_id?` → 最新结果摘要/结果 |
| GET | `/api/backtest/results` | `scheme_id?` → 结果列表 |
| GET | `/api/backtest/results/{result_id}` | `scheme_id?` → 指定结果 |
| POST | `/api/mode` | `{mode:"live"|"backtest"}`；切回测停止引擎并 disarm；切 live 新建引擎且保持 disarm |
| POST | `/api/strategy/select` | `{scheme_id}`；切换 active 方案并持久化（live 下关闭 auto） |
| POST | `/api/strategy/optimize` | 参数寻优：`scheme_id|scheme, search_space?, objective?, max_trials?, train_ratio?, forward?, sampling?, seed?, save_result?` |
| POST | `/api/strategy/forward` | 前向验证：同寻优上下文，强制 `forward=true`；训练集 top5 样本外评估 |
| POST | `/api/strategy/portfolio` | 组合/多腿：`legs:[{scheme_id|scheme, weight, symbols?, timeframe?}], timeframe?, bars?, source?, save_result?` |
| POST | `/api/strategy/replay` | 逐笔/订单流：`scheme_id|scheme, events?, event_source?, source?, synthetic_if_empty?, limit?, save_result?`；真实事件不足 409 |
| POST | `/api/strategy/ai-auto` | AI 自动对照：`scheme_id|scheme, top_n?, rounds?, instruction?, demo?, save_result?`；context 锁定、全局 best 单调、不自动保存/下单 |
| GET | `/api/orders` | 账户/持仓/委托/最近成交概览（按当前引擎） |
| POST | `/api/orders` | 手动单：`{symbol, action:"open_long"|"open_short"|"close_long"|"close_short", order_type:"market"|"limit", lots, price?, confirm:true}` |
| POST | `/api/orders/cancel` | `{order_id|id, symbol?}`；未 armed 也允许 |
| POST | `/api/live/master` | `{enabled:true, confirmation:短语}` / `{enabled:false}`；开启需短语，真实资金还需 env 闸门；关闭同步 auto=false |
| POST | `/api/live/auto` | `{enabled:true|false}`；开启需 live + armed |
| POST | `/api/risk/reset` | 重置熔断/风险会话 |
| POST | `/api/heartbeat` | 心跳（保留；原生 UI 不依赖 idle 自动退出） |
| POST | `/api/shutdown` | `{confirm:true}` 优雅退出 |

常见错误（HTTP 状态以实际响应为准）：

| 场景 | code | HTTP |
|---|---|---|
| 未 armed 开仓 | `LIVE_NOT_ARMED` | 409 |
| 确认短语缺失/错误 | `CONFIRMATION_REQUIRED` / `LIVE_CONFIRMATION_INVALID` | 400 |
| 真实资金 env 闸门未满足 | `LIVE_ENV_GATE` | 403 |
| 回测模式下单/开 master | `WRONG_MODE` | 409 |
| 打开 auto 但未 armed | `LIVE_NOT_ARMED` | 400 |
| 无持仓平仓 | `NO_POSITION` | 400 |
| 手数非法 | `INVALID_LOTS` | 400 |
| 限价非法 | `INVALID_PRICE` | 400 |
| 风控拒绝 | `RISK_*` | 依错误而定（通常 400/409） |
| 回测进行中 | `BACKTEST_RUNNING` | 409 |
| 方案不存在 | `SCHEME_NOT_FOUND` | 404 |
| 导入冲突 | `SCHEME_EXISTS` | 409 |
| 删除当前 active 方案 / 最后一套方案 | `ACTIVE_SCHEME` / `LAST_SCHEME` | 409 |
| 非法/跨站 Host、Origin、`Sec-Fetch-Site` | `FORBIDDEN_ORIGIN` | 403 |
| 非回环绑定未授权 / Bearer token 缺失或错误 | `UNAUTHORIZED` / 启动拒绝 | 401 / 绑定失败 |
| 写接口 Content-Type 非 `application/json` | `UNSUPPORTED_MEDIA_TYPE` | 415 |
| 方法不支持 / 非 GET 访问非 API 路径 | `METHOD_NOT_ALLOWED` | 405（JSON + `Allow`） |
| 接口不存在 / 旧 Web 路径 | `NOT_FOUND` | 404 |
| 请求体非法（非法 JSON/非 UTF-8/超限/分块/NaN 等） | `INVALID_JSON` / `INVALID_ARGUMENT` | 400 |
| 请求体过大（> 2 MiB） | `PAYLOAD_TOO_LARGE` | 413 |
| 服务尚未初始化 | `SERVICE_UNAVAILABLE` | 503 |
| 未预期异常 | `INTERNAL_ERROR` | 500（消息不含堆栈/密钥） |

> 路由与状态码以 `tradingflow/api/server.py`、`tradingflow/services/controller.py` 为准；上表用于快速定位。`scripts/smoke_test_dist.py` 可对打包产物实际验证主要路径（自动化模式）。

## 10. 配置参考（`config/*.json`）

| 文件 | 关键字段（默认值） |
|---|---|
| `app.json` | `app_name`, `tagline`, `host=127.0.0.1`, `port=8765`（仅 API 模式）, `mode=live`, `window={width:1536,height:900}`（初始窗口取 `window.width/height`；缺省 1500×900；主窗最小 1180×720）, `log_level=INFO`, `log_max_bytes=4194304`, `log_backup_count=2`, `default_scheme=mean_reversion`, `auto_run_first_backtest=true`。旧 `browser*`/`open_ui_on_start`/`idle_exit_seconds` 已删除 |
| `live.json` | `adapter=paper`；paper：`initial_balance=100000`, `leverage=5`, `taker_fee_rate=0.0005`, `maker_fee_rate=0.0002`, `time_scale=12`, `tick_interval_ms=250`, `slippage_bps=0.8`, `target_spread_bps=1.6`, `history_warmup=120`；strategy：`auto_trading_default=false`, `poll_interval_ms=500`, `signal_order_lots=1.0`（旧兼容；风控页「每次下单手数」保存同步回写；旧配置无 `order_size_lots` 时自动开仓回退）, `allow_reversal=true`；safety：`require_typed_confirmation=true`, `confirm_phrase=ARM LIVE TRADING`, `real_money_env_var=TRADINGFLOW_LIVE_CONFIRM`, `real_money_env_value=YES`, `always_disarm_on_start=true` |
| `risk.json` | `max_order_notional=30000`, `max_position_notional=60000`, `max_drawdown_pct=18`, `stop_loss_enabled=true`, `stop_loss_pct=2.0`, `take_profit_enabled=true`, `take_profit_pct=3.0`, `circuit_breaker_enabled=true`, `max_consecutive_losses=7`, `max_orders_per_minute=30`, `max_price_deviation_pct=1.5`, `min_order_notional=5`, `breaker_cooldown_seconds=300` |
| `backtest.json` | `initial_balance=100000`, `fee_rate=0.0005`, `slippage_bps=2.0`, `position_size_pct=25`, `leverage=5`, `bars=600`, `default_timeframe=15m`, `source=null`, `max_equity_points=400`, `risk_free_rate=0.0`（可选 `history_cache_ttl_sec` 缺省 300；0 关闭；最多 32 条） |
| `exchanges.json` | `default=paper`；adapters.paper / adapters.okx（`environment=demo`、`api_region=global|us|eea`、`region_endpoints`、endpoints.demo/live、credential_env、`td_mode=cross`、**`pos_mode=auto`**（连接后按账户 `posMode` 自动适配 `net`/`long_short`；旧显式值不一致也以账户为准并 warning）、**`proxy=auto`**（显式/环境/系统代理/本机 HTTP 代理探测→直连；`direct` 强制直连；不支持 SOCKS5）、`use_websocket=false`、`timeout_sec=10`、`recv_window_ms=30000`（硬上限 30000）、`instruments_ttl_sec=3600`、**v4 可选 `leverage_ttl_sec=30`**、**v5.2.1 `network_transport`**（`enabled/route_mode/request_deadline_sec/route_race_timeout_sec/proxy_probe_budget_sec/proxy_refresh_sec/dns_cache_sec/force_ipv4/stale_get_retries/connect_parallel/time_sync_samples/time_sync_interval_sec/time_offset_threshold_ms/ws_dynamic_subscriptions/rate_limit_enabled`）；`rate_limit_enabled=true` 时公共/私有统一令牌桶） |
| `data_sources.json` | `active=synthetic`；sources.synthetic{seed=20261224, bars=600}、jsonfile{dir=`market_data/json`}、sqlite{path=`market_data/klines.sqlite3`, table=`klines`}、http{base_url, klines_path=`/klines`, token_env=`TRADINGFLOW_MARKET_TOKEN`, timeout_sec=8} |
| `indicators.json` | external 数组：`smart_money_pulse`（kind=`python_worker`, script=`examples/indicators/smart_money_pulse.py`, params period=8/volume_window=20, timeout_sec=8） |
| `symbols.json` | 6 个永续标的：symbol/display/base/quote/name/contract_size/price_precision/qty_precision/lot_step/min_lots/max_lots/reference_price/volatility/base_volume/color |
| `favorites.json` | `groups:[{id,name}]`、`items:{symbol: group_id}`；默认 3 组、5 个收藏 |
| `ui.json` | `theme`（MT5 Light 色板/字体，见 `theme.py`）；`layout`（`watchlist_open/order_panel_open/dock_open`、宽度 258/334、**`dock_height=330`**（旧 232 兼容为 330；回测报告自动 380）、`default_dock_tab=strategy`）；`chart`（15m、420 根、回测 600、`bar_spacing=10.5`、范围 3.5–40、`candle_width_ratio=0.66`、范围 0.10–0.98、`wheel_zoom_sensitivity=0.0016`、`shift_wheel_width_sensitivity=0.0014`、`right_padding_bars=4.0`、`price_zoom=1.0`、`min_price_zoom=0.10`、`max_price_zoom=4.0`、`price_wheel_sensitivity=0.0016`、**v3：`price_range_mode=locked`、`show_ema=false`、`ema_periods=[12,26]`、`show_boll=false`、`boll_period=20`、`boll_mult=2.0`、`sub_indicator=macd`、`rsi_period=14`、`macd_fast/slow/signal=12/26/9`、`kdj_period=9`、`kdj_k_period=3`、`kdj_d_period=3`、`atr_period=14`**、**v4：`custom_indicators=[]`**、MA/成交量/量叠/顶栏折叠/网格/虚线/最新价/标记开关；`volume_overlay=false`、`header_collapsed=false`、`drawing_toolbar_collapsed=false`、`drawing_snap_enabled=false`、`drawing_snap_anchor="close"`、`fullscreen_reminder=true`）；`depth`（`default_levels=50`、`refresh_ms=800`、`orderbook_depth=16`、`trades_limit=30`、买卖配色）；`order`（默认市价/1 手/快捷手数/强制确认）；`hotkeys`（`reset_view=R`、`refresh=F5`、`open_studio=G`、`toggle_depth=D`、`open_settings=S`、`help=F1`、`toggle_fullscreen=F2`）；`toast_duration_ms=3200`。旧 `level2` 已不使用 |
| `instruments.json`（v2） | `tradingflow.instruments.v1`；OKX 公共产品快照（`captured_at=2026-12-25`）；`counts={SPOT:1260,SWAP:573,FUTURES:302,TOTAL:2135,TRADABLE_SWAP_USDT:558}`；每条含 `symbol/display/base/quote/inst_type/type_label/ct_type/settle_ccy/contract_size/price_precision/qty_precision/min_lots/lot_step/reference_price/tradable/trade_note/...`；只读，无密钥 |
| `secrets.local.json`（运行时） | 设置→交易所 API 保存时写入：`okx_demo` / `okx_live`（api_key/api_secret/passphrase）；环境变量优先；不随源码包/发行包、不写日志、不回显；`verify_dist.py` 禁止 |
| `ai.local.json`（运行时） | 设置→智能体 API 保存时写入：`base_url/model/api_key/timeout_sec/temperature/max_tokens`；`TRADINGFLOW_AI_API_KEY/BASE_URL/MODEL` 覆盖；gitignore；不随包/不进日志 |

修改建议：先在原生界面/设置里改；手工改 JSON 时保持合法 JSON（UTF-8，无注释、无尾逗号）；改后重启最稳妥。**不要把 `secrets.local.json` 放进 `config/` 模板目录或任何会被提交/打包的位置。**

## 11. 测试与质量保障

| 测试文件 | 覆盖 |
|---|---|
| `tests/test_core.py` | 指标数学/无未来函数、因子校验与逻辑/交叉、外部指标子进程与 HTTP、方案仓库 CRUD/导入导出/热加载、JSON/SQLite/HTTP 合成数据源 |
| `tests/test_extensions.py` | 外部指标 worker/command/http 协议、超时/错误、外部数据源插件热加载、冲突保护等（**19 passed**，本轮实测） |
| `tests/test_risk.py` | 每条风控规则、reduce_only 放行、熔断与重置、止盈止损 |
| `tests/test_paper.py` | Paper 模拟所：行情、账户/保证金、订单、限价/撤单、reduce_only、重置 |
| `tests/test_okx.py` | **离线 58 项**：签名固定向量、ISO 时间、GET/POST 签名、demo header、余额/持仓/订单映射、张↔币与 lotSz 向下取整、minSz、开平仓 payload、错误映射、缺凭证、行情归一化、cancel/close_position、WS 降级；**v3.1：posMode auto-detect（net/long_short/未知）、hedge 全 payload（posSide/无 reduceOnly）、posSide 映射、两腿 positions、方向校验** |
| `tests/test_hedge_engine.py` | **v3.1 新增 13 项**：手动多空并存、只平对应腿、gross 风控拒单、net 行为不变、策略独立腿/allow_reversal/conflict、protective 只平命中腿与按腿退避、net stop 仍工作 |
| `tests/test_transport_proxy.py` | **v3.2 新增 9 项**：无代理→直连、显式/环境/NO_PROXY、本机 CONNECT 探测、长连接复用、POST 不重试、代理口令脱敏；**v3.2b：多线程并发 GET 全部成功、连接池跨线程共享复用** |
| `tests/test_ai_studio.py` | **v4 39 → v4.1 46 项**：`custom_formula` 校验/归一化/恶意表达式拒绝/数值（MA/EMA/RSI/ATR/BOLL/ref）/除零与坏数据；AI 自定义指标（mock 成功/提示词/修复重试/非 JSON/未配置/错误映射/本地演示关键词）；AI 优化（proposal/摘要/changes/warnings 校验、id 保留、未知指标/因子/op 拒绝、不保存、本地演示确定性/兜底）；**v4.1：AI 生成 formula 因子**（mock 成功/重试/未配置/错误映射/本地演示/ID 去重/无 chat 无 key 泄漏）与 **AI 优化兼容 formula 因子** |
| `tests/test_leverage_sync.py` | **v4 17 → v4.1 28 项**：`get_leverages` 映射/缓存/失败保留/并发/`max_leverage`；engine `leverage_map`/TTL/按方向杠杆/策略/保护/Paper 不变；**v4.1：`set_leverage`** payload（cross 单请求、isolated+long_short 两请求、net）、非法/未知/非 SWAP 拒绝、认证/只读错误映射、`set_symbol_leverage` 成功更新/失败保留/日志/权限语义 |
| `tests/test_formula_factor.py` | **v4.1 新增 6 项**：formula 因子形状/推断、校验错误、`evaluate_formula_expr` 与自定义指标一致、formula+内置混合、不触碰 `IndicatorService`、formula 因子回测端到端 |
| `tests/test_backtest.py` | 无未来函数、费用、止损、反手、风控熔断、多标的、结果保存 |
| `tests/test_api.py` | 真实 HTTP server（临时数据目录、随机端口）：bootstrap/snapshot/klines/orderbook/sparklines/schemes/backtest/logs/favorites/ui；安全闸门（未 armed 409、短语错误 400、armed 后 Paper 开平仓、限价+撤单、模式切换、auto、错误 JSON、不泄漏 secrets）；旧 orderflow/desktop/web 用例已移除（**19 passed**，本轮实测） |
| `tests/test_native_core.py` | 原生版核心回归（7 项）：MT5 Light 主题与旧 Web/足迹文件已移除、CLI 默认原生且 `--no-open` 仅 API、`NativeBridge` 快照/盘口/日志、方案校验/回测/UI 更新、安全闸门真实性、`run_async` 回主线程与错误回报 |
| `tests/test_v2_backend.py` | **v2 新增 12 项**：catalog 2,135/558、搜索/筛选/分页、混合品种、激活持久化（`runtime_state.activated_symbols`，重启恢复）、favorites 接受目录标的、非交易标的 `INSTRUMENT_NOT_TRADABLE`；exchange settings（掩码、保存文件分段、env 优先、Paper 测试连接、backtest `applied=False`、live 切回解除武装、loopback mock 签名/demo header/错误映射）；AI（prompt、mock 成功/usage/401/超时、`AI_NOT_CONFIGURED`、key 不泄漏、env 覆盖）；延迟字段（Paper/回测/未连接/OKX）|

运行：

```powershell
cd E:\Workcore\polaris-quant
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q tests\test_extensions.py   # 19 passed
```

- 本轮实测 `.venv\Scripts\python.exe -m pytest -q`：**400 passed**（85.00s；旧 363 + `test_okx_datasource.py` 22 + `test_backtest_live_sync.py` 9 + `test_logging_buffer.py` 4 + `test_backtest.py` 2 = 398；lead 最终实测）；分项：`test_extensions.py` 19、`test_api.py` 19、`test_native_core.py` 7、`test_v2_backend.py` 12、`test_core/test_backtest/test_okx/test_paper/test_risk` 合计 194、`test_hedge_engine.py` 13、`test_transport_proxy.py` 9、`test_ai_studio.py` 46、`test_formula_factor.py` 6、`test_leverage_sync.py` 28。
- 所有 pytest 均为**离线**（不访问 OKX 网络、不使用真实凭证；临时目录/随机端口/本地 mock）。**OKX 公共只读行情另做真实接口实测**（2,135 目录、SPOT/SWAP/FUTURES 行情/盘口/逐笔；见 05/07）；**v3.2 真实 live 只读探测已实测**（自动代理 `127.0.0.1:7897`/`local-auto`；真实账户 `pos_mode=long_short` 自动识别成功、573 合约、只读余额/持仓；**未下单**）；**真实下单/资金流未验收**；安装/卸载与原生窗口交互验收见 [07-packaging.md](07-packaging.md) §11。
- 原生 UI 无独立 pytest 套件；由 `.tools/native/*` 交互自测脚本（非 pytest：chart/edge/interactions/Y-zoom、studio AI、native shell 最终 **743/743 PASS**（T1–T19；T1 63（全部历史按钮 +2）、T15 50、T16 62、T17 84、T18 88、T19 36；v3 419 回归全过）与 `scripts/smoke_test_dist.py` 的 API/原生窗口启动冒烟覆盖；交互桌面人工验证由维护者完成。
- **v3**：当时 pytest 仍 244（无新增）；v3 图表/指标由 `.tools` 自测与截图覆盖（**断言已通过（T14）**）。**v3.1/v3.2 新增测试后全量 271 passed**（`test_okx.py` 58、`test_hedge_engine.py` 13、`test_transport_proxy.py` 9）。
- **v4**：全量 **327 passed**（旧 271 + `test_ai_studio.py` 39 + `test_leverage_sync.py` 17）；chart v5 replay **153/153**、native shell **531/531 PASS**（T1–T16；T15 50、T16 62）、studio v4 **413/413 PASS**（+legacy v1 166、v2 71）。**v4.1**：全量 **351 passed**（旧 327 + ai_studio 46 + formula 6 + leverage 28）；native shell **615/615**（T1–T17）、studio v4.1 **242/242**。**v4.2**：全量 **363 passed**；shell **674/674**（T1–T18）；studio **316/316**；chart v5 replay 153。**v4.3**：全量 **391 passed**（旧 363 + okx_datasource 21 + backtest_live_sync 7）；shell **712/712**（T1–T19）；chart v6 90。**v4.4**：全量 **393 passed**（旧 363 + okx_datasource 22 + backtest_live_sync 8）；shell **743/743**（T1–T19；T1 63、T18 88、T19 36）；studio v4.2 316/316、chart v6 90/90；真实 16k 回测 184.5s。**v4.5**：pytest **398 passed / 85.00s**（+logging_buffer 4 + cache 1）；真实 16k 首跑 88.5s/再次 20.7s、174 笔/-3.0553%；GPU 未启用；真实 set-leverage 未执行；真实 AI 部分已验证。

## 12. v2 新增模块与数据流（2026-12-26）

- **`tradingflow/services/instrument_catalog.py`** — `InstrumentCatalog`：加载 `config/instruments.json`（数据目录 → resource_root → app_dir → 项目）、`list(search/inst_type/tradable/quote/offset/limit)`、`summary()`；规范化 meta（`inst_type` / `type_label` / `tradable` / `trade_note` / `contract_size` 等）；只读，无密钥。`controller.list_instruments()` / `catalog_summary()` / `activate_symbol()`：动态追加 `symbols`/`symbol_map`/`symbol_list`，持久化 `runtime_state.activated_symbols`，同步实盘引擎 / 回测 symbol_meta；`INSTRUMENT_NOT_FOUND`(404) / `CATALOG_UNAVAILABLE`(500)；非交易标的激活后下单由 controller/engine/Paper/OKX 统一抛 `INSTRUMENT_NOT_TRADABLE`(400)。
- **`tradingflow/native/symbol_browser.py`** — `SymbolTableModel`（虚拟化 `QTableView`；列 ★/标的/类型/交易状态/最新价）、`SymbolFilterProxy`（搜索 + 全部/永续/现货/交割/自选）、`SymbolRowDelegate`、`SymbolBrowserDialog`（单例/非模态；`bridge.catalog()` + `bootstrap.catalog`；双击/`查看 K 线` → `bridge.activate_symbol` → 加入自选 → 切换主图；失败重试；与主窗 snapshot/favorites 同步）。
- **`tradingflow/services/exchange_settings.py`** — `get_settings()` 只返回 `has_*` 与掩码（`mask_secret`）；`save_settings_files()` 原子写 `secrets.local.json` 的 `okx_demo`/`okx_live` 段（保留其他键/另一环境）；`test_connection()` 使用内存 overlay 临时适配器（`get_balance` 轻量认证，不保存/不写文件/不下单/不重试）；`OverlaySecretStore`；环境变量优先；错误消息脱敏。
- **`tradingflow/services/ai_analysis.py`** — `get_ai_settings()/save_ai_settings()/test_ai_connection()/analyze_backtest()`；`build_analysis_prompt()` 仅发送回测统计（指标/权益采样/交易摘要/近期样本），不发账户/持仓/密钥/路径；OpenAI 兼容 `/chat/completions`（标准库 urllib，无重试）；`AI_FILENAME="ai.local.json"`、`DEFAULT_BASE_URL=https://api.deepseek.com/v1`、`DEFAULT_MODEL=deepseek-chat`；错误码 `AI_NOT_CONFIGURED` / `AI_REQUEST_FAILED` / `AI_TIMEOUT` / `AI_EMPTY`；响应含 `analysis`(Markdown)、模型、耗时、usage、生成时间；密钥/提示不泄漏。`NativeBridge.analyze_backtest(result, scheme_id)` 异步调用；`BacktestTab` 按 `result_id` 缓存（有界），loading 防重入。
- **`tradingflow/native/card_windows.py`** — `CardWindow`（独立顶层窗口；`take_content()` 归还控件；`closed` 信号；1100×760 默认）与 `ChartPopout`（reparent 同一个 `MarketChart`；精简头部：标的、类型/仅行情徽标、周期、重置/刷新；`take_chart()` 归位；约 1180×780）。`MainWindow._open_reparent_popout`（watchlist/order/chart；关闭回原 splitter/占位）与 `_open_card_popout`（strategy/backtest/depth/logs；独立页面 + 定时刷新/同步；回测 1360×880）；重复 `⧉` → `_focus_existing_popout`。
- **延迟字段**：`snapshot.api_latency_ms`、`api_latency_source`（`OKX REST` / `Paper 本地` / `回测离线` / `未连接`）、`api_latency_at_ms`、`api_latency_ok`；controller `_apply_latency_fields()` 从真实请求耗时/本地请求耗时写入（非固定值）；footer `foot_latency` 按 §04 阈值着色，tooltip 来源/更新时间。
- **UI 布局**：`root_splitter` / `center_splitter` handleWidth=7；`_remember_sizes` / `_apply_layout_sizes` / `_on_splitter_moved` / `_auto_dock_for_tab`；`ui.layout.dock_height` 默认 330、旧 232 视为 330、用户自定义尺寸优先、回测报告自动 380（拖动后以用户为准）；布局写入 520ms 防抖。

## 13. v3 图表增量（2026-12-26）

- **`native/chart.py` 价格范围**：`_kline_view(layout)` 依据 `price_range_mode` 选择基准：`locked`（默认）= `_compute_locked_range()` 按**默认可见窗口** high/low + 8% padding 锁定（`_locked_range/_locked_range_key`；锁定后新到达/仍在形成 bar 超出才扩展 `_get_locked_range()`，旧历史不触发；平移/时间缩放/实体宽度/副图参数不重算）；`all` = 全部已加载 K 线 `low/high` + `span*0.08` padding；`visible` = 可见 `[i0..i1]`。`base_scale = price_rect.height()/(base_hi-base_lo)`；`scale = base_scale * price_zoom`；`shift = price_shift_px + price_anchor_px`。`locked`/`all` 不依赖 `right_offset`/`spacing` → 横向平移/时间缩放不改 K 线高度；`visible` 保留旧行为。`reset_view`、切 symbol/timeframe/mode、从 `all`/`visible` 切回 `locked` 清空缓存重新锁定。`price_range_mode` / `sub_indicator` 只读属性；`apply_ui_config` 触发重算/重绘。
- **本地指标纯函数**（`chart.py` 模块级）：`_sma_series`、`_ema_series`（首 period SMA 种子）、`_boll_series`（中轨 SMA ± `boll_mult`×总体 std）、`_macd_series`（`DIF=EMA(fast)-EMA(slow)`、`DEA=EMA(DIF,signal)`、`hist=DIF-DEA`，不乘 2）、`_rsi_series`（Wilder；无跌 100/无涨 0/全平 50）、`_kdj_series`（RSV、K/D 前值 50 起 `(n-1)/n` 平滑、`J=3K-2D`）、`_atr_series`（TR + Wilder，首值前 period 均值）。`_recompute_indicators()` 在 K 线/配置变化时重算；`indicator_snapshot(index=None)` 返回 `ma/ema/boll/macd/rsi/kdj/atr` + `incomplete` 供 QA。**全部本地计算，不发网络/第三方请求**。
- **`native/indicator_dialog.py`**：`IndicatorSettingsDialog(bridge, ui, chart, parent)` → 控件含 MA/EMA 周期文本、BOLL 周期/倍数、副图下拉与参数 stack、价格范围下拉；`build_patch()` 校验（`_parse_periods`：1–8 个互异 2–200；`macd slow > fast`；BOLL 5–100 / 0.5–4.0；RSI/KDJ/ATR 2–100）→ `bridge.update_ui({"chart": chart_cfg})` → `chart.apply_ui_config` → `applied(new_ui)` 信号；`恢复默认` 只重置控件；`应用` 不关闭 / `应用并关闭` / `取消` 不保存；失败红条且不关窗/不丢输入。约 620×640，可滚动，`INDICATOR_DEFAULTS`/`SUB_LABELS`/`RANGE_LABELS` 导出。
- **悬停与未完成 K 线**：`_hover_from_pos(view, layout, _hover_pos)` → `hover_idx`；`_kline_legend_rows(width, hover_idx)` 输出时间/开高低收（`incomplete` 时去掉“收”并插入 `未完成 · 形成中` 徽标）/涨跌（% + 绝对值）/振幅/成交量 + MA/EMA/BOLL 值；`_sub_header_tokens(kind, idx)` 输出 MACD/DIF/DEA/柱、RSI、K/D/J、ATR；`is_bar_incomplete(index)` 仅最后一根且非回测；优先级 `confirm` → `complete` → `time+tf_ms > now`（`_now_ms` 优先 `kline_meta.server_time_ms`）。
- **`native/main_window.py`**：工具条新增 `indicator_btn`（`⚙ 指标`，紧凑为“指标”，1366/1180 仍可见）；`_open_indicator_settings()`、`_on_indicators_applied()`、`_indicator_summary()`、`_sync_indicator_button()`；提示工具条/设置/帮助同步说明。`SettingsDialog` 图表页说明含指标与价格范围；`HelpDialog` 新增“图表指标与悬停”；`ui.chart` 新键保存/加载/缺省回退。
- **测试与自测**：v3 时点 pytest 244；v3.1/v3.2 后全量 **271 passed**；`.tools`：native shell v3 时点 419/419（含 v2 323、v3 T13 59/59、T14），v4 时点 **531/531 PASS**（T1–T16；T15 50、T16 62）；**T14 图表 v3 断言已通过**；chart `v3_checks 197/197`、`run_checks 206/206`、`edge_cases 100/100`、QA14 14/14、QA17 17/17（以 `.tools` 报告为准）。`tests/test_v2_backend.py` 不涉及图表指标；`config/ui.json` 已含全部 v3 默认键。

## 14. v3.1 OKX 双向持仓（long_short_mode）模块增量（2026-12-26）

- **`tradingflow/adapters/okx.py`** — 持仓模式自动识别与 hedge wire：
  - `pos_mode` 配置默认 `auto`（另有 `net`/`long_short`；`long_short_mode` 归一化为 `long_short`）；`_ensure_account_mode()`/`_load_account_config()` 读取 `GET /api/v5/account/config` 的 `posMode`：`net_mode`→`net`、`long_short_mode`→`long_short`，**均支持**；`account_pos_mode` 保留原始值；`pos_mode_checked` 记录；显式配置与实际不一致则自动适配并 warning（`auto_adapted`），**不要求用户改 OKX 设置**；未知 posMode 抛 `ExchangeNotSupportedError`。连接日志“OKX 账户持仓模式：…”。`health()` 新增 `account_pos_mode` / `hedge_mode`（`pos_mode` 为规范化 `net`/`long_short`）。
  - `place_order()`：`_ensure_account_mode()` 后按 `hedge = pos_mode == "long_short"` 分支。**hedge**：必传 `posSide`（缺省按 `side`+`reduce_only` 推导：开仓 buy→long/sell→short；平仓 sell→long/buy→short）；显式 `position_side` 与期望 side 不一致 → `INVALID_ORDER`；payload **不写 `reduceOnly`**。**net**：保持旧行为（平仓 `reduceOnly:true`、不传 `posSide`）。`close_position(symbol, position_side=...)`/`get_positions()` 支持 hedge：`_map_position` 以 `posSide`（long/short）决定 `side`，否则按 `pos` 正负；`qty=abs(pos)*ctVal`；同标的可返回 long、short 两行，跳过 0 仓；`get_open_orders`/`get_order` 映射 `posSide`/`reduceOnly`。
  - 单测：`tests/test_okx.py` **58 passed**（新增 long_short auto-detect、net auto、未知 mode、hedge 全 payload、echo 映射、方向校验、两腿 positions 等）。
- **`tradingflow/live/engine.py`** — hedge 执行语义（`_is_hedge_mode()` 仅在适配器 `pos_mode` 为 `long_short`/别名时为真；net/Paper 完全旧逻辑）：
  - 手动：`open_long/open_short` 可同时持多空（`position_side=long/short`）；`close_long/close_short` 按 `(symbol, side)` 选同侧腿，只平该腿；`pos_before`/`_realize_close` 用对应腿；另一腿保留。
  - 风控：hedge 开仓 `position_qty` = 该标的**两腿 abs(qty) 之和（gross）**；net 仍带符号单仓数量。
  - 保护：`_protective_cycle()`/`_protective_close()` 按 `(symbol, side)` 独立判断与退避（`_protective_key`）；`_sync_legs`/`legs` 跟踪两腿；命中哪条腿只平哪条。
  - 策略：hedge 下 `long_exit/short_exit` 只平对应腿；`long_entry/short_entry` 只开/检查对应腿（已有同侧跳过）；`allow_reversal=true` 保留反向腿、允许同时持多空；`false` 时已有反向腿则跳过新开；`conflict` 整体跳过；**不自动平另一腿**。net/Paper 仍单仓、反手先平后开。
  - 单测：`tests/test_hedge_engine.py` **13 passed**（手动多空并存、只平对应腿、gross 风控拒单、net 不变、策略独立腿/allow_reversal/conflict、protective 只平命中腿与按腿退避、net stop 仍工作）。
- **配置**：`config/exchanges.json.adapters.okx.pos_mode="auto"`（旧 `net` 已改）；`ui`/`live` 其余不变。`health()`/`snapshot.adapter` 可见 `pos_mode`、`account_pos_mode`、`hedge_mode`。
- **验证边界**：hedge 全链路为离线/mock + 引擎单测；**真实 live 只读探测已实测**（v3.2：真实账户 `pos_mode=long_short` 自动识别成功、只读余额/持仓；**未下单**）；**真实下单未验收**。全量 `pytest` **271 passed**（旧 244 + test_okx +5 + test_hedge_engine 13 + test_transport_proxy 9（lead 最终实测））。UI 无改动（仍 17 张截图）。

## 15. v3.2 / v3.2b 网络代理、共享池与低延迟模块增量（2026-12-26）

- **`tradingflow/adapters/okx.py`（网络层，标准库实现，无新增依赖）**：
  - **代理解析**：`DEFAULT_LOCAL_PROXY_PORTS=(7897, 7890, 7891, 7899, 10809, 20171, 8080, 8888, 1080)`；`resolve_proxy(setting, target_host)`：显式配置（`http://host:port`/`host:port`，可 `user:pass`；`direct`/`off`/`none`/`false`/`disabled` → 直连；无效值→直连）→ `_env_proxy`（`HTTPS_PROXY`/`https_proxy` → `ALL_PROXY`/`all_proxy` → `HTTP_PROXY`/`http_proxy`，`NO_PROXY`/`no_proxy` 后缀/`*` → 直连；`socks*` 跳过）→ `_system_proxy`（HKCU `ProxyEnable/ProxyServer/ProxyOverride`，bypass→直连）→ `_probe_local_proxy`（回环端口 `CONNECT openapi.okx.com:443` 响应 200 才用，0.18s 超时，`local-auto`）→ `direct`。`auto` 为默认；**无代理环境自动直连**。
  - **`UrllibTransport`**（默认 transport，v3.2b）：`http.client.HTTPSConnection/HTTPConnection` **线程安全共享池**（`_lock=RLock`；`_pool: key→[(conn,last)]`；**借出时 pop、归还时 append；同一连接同时只被一个请求使用**；**`_max_pool_per_key=8`（最多 8 条/目标）**；**空闲 40s** 重建；`warmup(count=5)` 用 5 个 daemon 线程并行 `conn.connect()`（CONNECT+TLS）后归还，失败不抛）；`OkxExchange.connect()` 在 `verify_on_connect=true` 时调用 `warmup(count=5)`。HTTP/1.1 `Connection: keep-alive`；`_key` 含代理端点；代理经 `set_tunnel` + 可选 `Proxy-Authorization: Basic`；GET/HEAD/OPTIONS 遇 `_STALE_ERRORS`（RemoteDisconnected/BadStatusLine/CannotSendRequest/BrokenPipe/ConnectionReset/Aborted）**安全重试 1 次**；**POST/其它方法 attempts=1（永不自动重试）**；`disconnect()` 调 `transport.close()` 清池；`transport` 仍可注入。`proxy_info()` 脱敏（不含 username/password）。
  - **health/日志**：`health()` 新增 `proxy`（`display`，如 `127.0.0.1:7897`/`direct`）、`proxy_source`（`config`/`config-direct`/`config-invalid`/`env:HTTPS_PROXY`/`no_proxy`/`system`/`system-bypass`/`local-auto`/`direct`）；`OKX 适配器已连接` 日志 `data` 含 `proxy`/`proxy_source`。
  - **配置**：`config/exchanges.json.adapters.okx.proxy="auto"`；`exchange_settings` 无新 UI 项。
  - **实测（v3.2/v3.2b，真实 live 只读）**：自动代理 `127.0.0.1:7897`/`local-auto`；`connect` **2.04s**（含 5 条预热）；**并发只读（用户只读凭证；未下单）：6 线程 12 请求 12/12 成功、0 失败；单请求 189.6–238.3ms；批量 `get_tickers` 6 标的 448.1ms；首轮并发最大 448.1ms 全部 <500ms**（此前每线程各自 TLS 握手 650–750ms 已解决）；`last_latency_ms` 252.5ms；`get_balance` 211.7–367.4ms（均值 244.6ms）；`get_ticker` 199.2–228.1ms（均值 212.9ms）；稳态 <500ms；真实账户 `pos_mode=long_short` 自动识别成功（573 合约、只读余额/持仓，未下单）。
- **`tests/test_transport_proxy.py`（新增 9 passed）**：无代理→直连、显式/环境/NO_PROXY、本机 `CONNECT` 探测、长连接复用、POST 断连不重试、代理口令脱敏、**多线程并发 GET 全成功、共享连接池跨线程复用**；`test_okx.py` 58、`test_hedge_engine.py` 13；全量 **271 passed**（lead 最终实测）。无新增截图（17 张）；无新增第三方依赖；可选公共 WS 未走该 HTTP 代理。

## 16. v4 增量：AI 工作室 / 图形化关联 / AI 自定义指标 / 杠杆同步（2026-12-26）

- **`tradingflow/indicators/custom_formula.py`（新增）** — 安全自定义指标公式 DSL：
  - `CUSTOM_FORMULA_MAX_FORMULAS=3`、`MAX_NAME=24`、`MAX_DESCRIPTION=500`、`MAX_FORMULA_NAME=12`、`MAX_EXPR_LEN=300`、`MAX_NODES=200`、`MAX_DEPTH=32`、`MAX_PERIOD=500`；`ALLOWED_FUNCTIONS=("ma","ema","rsi","atr","std","highest","lowest","abs","max","min","ref")`；变量 `("open","high","low","close","volume")`。
  - `validate_formula_expr` / `validate_custom_indicator(spec) -> (ok, errors)` / `normalize_custom_indicator(spec)`（非法抛 `ValueError`）/ `evaluate_custom_indicator(spec, bars) -> {formula_name: [float|None,...]}`（不抛异常；支持 dict/list/列式 bars；warmup、除零/取模零、非有限→None）/ `default_formula_color`。
  - 白名单 AST：`Expression/Constant/Name/BinOp(Add/Sub/Mult/Div/Mod)/UnaryOp(UAdd/USub)/Call(Name)`；函数周期须为整数字面量（`ma/ema/std/highest/lowest/atr` 1–500、`rsi` 2–500、`ref` 0–500；`abs/max/min` 参数数量校验）；显式拒绝属性/下标/lambda/推导式/字符串/逻辑/三元/关键字参数（v5.1 起单个比较合法 → 1.0/0.0，见 §24）；**不 `eval/exec/compile`**。公式数值：EMA 首周期 SMA 种子；RSI/ATR Wilder；std 总体（÷n）；ref 向前 n 根；warmup 为 None；单条坏公式→全 None。
- **`tradingflow/services/ai_studio.py`（新增）** — `generate_custom_indicator(config_dir, payload)`：`description` 4–500 字、`name`≤24；未配置→`AI_NOT_CONFIGURED`（除非 `demo=True` 显式本地演示）；`_parse_generated_indicator` 校验，失败最多修复重试 1 次；成功返回 `{ok, indicator(归一化), model, elapsed_ms, generated_at, warnings, demo:false}`；`demo=True` 本地模板（`DEMO_MODEL="local-demo"`、`DEMO_WARNING`、`demo:true`）。`optimize_scheme(controller, payload)`：`scheme` 必须带合法 id，`instruction`≤500，`backtest` 可选；`_validate_proposed_scheme`/controller 校验（id 不可改、schema_version=1、未知 indicator/factor、非法 op、右值有限、参数范围、signals DSL 结构）；失败重试 1 次；成功返回 `{ok, proposal:{scheme,summary,changes,warnings}, base_scheme_id, model, elapsed_ms, generated_at, demo:false}`；`demo=True` 走 `_optimize_scheme_demo`（确定性 RSI 周期/BB 倍数/阈值微调，兜底标签/描述；`demo:true`、`model=local-demo`、warnings）。**均不保存/不写文件**（除 demo 读 config）；错误 `INVALID_ARGUMENT` 400 / `AI_NOT_CONFIGURED` 400 / `AI_TIMEOUT` 504 / `AI_REQUEST_FAILED` 502 / `AI_INVALID_RESPONSE`/`AI_INVALID_INDICATOR` 502；不泄 key/原始响应。
- **`tradingflow/native/ai_indicator_dialog.py`（新增，`AICustomIndicatorDialog`，720×720，min 640×580，可滚动）**：已添加列表（`启用`/`×` 删除，即时 `bridge.update_ui({"chart":{"custom_indicators":[...]}})` 并 `chart.apply_ui_config`）；`描述并生成`（4–500 字、name 可选、示例描述、`AI 生成`/`本地演示生成（非 AI）`/`重新生成`/`取消`），`生成预览`（来源/模型/耗时/时间/warnings/公式/`添加到图表`），`本地示例（非 AI 生成）` 3 个（EMA9、偏离度%、RSI14；`source=user`）；AI 未配置提示；`changed(dict)` 信号；防重入；状态/错误条。
- **`tradingflow/native/studio_ai.py`（新增，`AIOptimizeDialog`，约 920×760，min 760×560）**：`_MAX_INSTRUCTION=500`；`开始 AI 优化`→`bridge.ai_optimize_scheme(payload)`；`应用到草稿`→`FactorStudioDialog._apply_ai_proposal`（合并 proposal.scheme，强制保留当前 id；校验失败不改草稿；不保存/不回测）；`本地演示优化（非 AI）`（`demo:true`，`本地演示提案（非真实 AI 模型）`）；`merge_proposal_scheme`/`validate_proposal_scheme`；摘要/diff 表/warnings/JSON 预览；在途防关闭。
- **`tradingflow/native/studio_graph.py`（新增，`SignalGraphEditor`）+ `studio.py`**：第 4 Tab `图形化关联`（`_graph_tab_index=3`，JSON 仍 `_json_tab_index=2`）；`SIGNAL_KEYS=("long_entry","short_entry","long_exit","short_exit")`、`SIGNAL_TITLES`（多头入场/空头入场/平多/平空）、`OP_ITEMS`（`> >= < <= cross_above cross_below`）、`OP_LABELS`；节点 `factor`/`root`/`group`/`leaf`；`load_data`、`signalsChanged`、`_apply_signals`、`add_condition`/`add_group`/`add_not`/`delete_selected`/`auto_layout`/`reset_view`/`apply_inspector`；嵌套 all/any/not、>24 层/>600 节点截断只读；非标准节点只读；未知信号/结构保留；信号按钮带 leaf 数、`总览`；`_on_open_graph_tab` 由 `图形化编辑` 按钮触发。
- **`tradingflow/native/chart.py`（v4 扩展）**：`_recompute_custom_indicators`（缓存 key=K线签名+spec 指纹；禁用/非法校验跳过；公式逐条求值，None→断线）、`_custom_overlays`/`_custom_oscillators`、`_custom_overlay_legend_row`（`AI 自定义` 徽标 + 名称 + 公式值）、`_custom_osc_header_tokens`（`AI 指标 · 名称(公式 值…)`）、`_paint_custom_osc`（共享 pane、零轴、定标）；`indicator_snapshot()["custom"]`；custom 不参与 `_kline_view` 的 locked 基准（不改价格范围）；清空后布局/图例与 v3 相同；切换配置保留视图。
- **杠杆**：`okx.py`：`_leverages_cache`/`_leverages_at`/`_leverages_at_ms`/`last_leverage_errors`/`_leverage_ttl_sec=30`；`_map_leverage_rows`（long/short/net，综合=max）；`get_leverages(symbols, force=False)`（并发 4、TTL 30s、部分失败保留缓存/全部失败抛错、`max_leverage` 回退）；`_warm_leverage_connections`（复用共享池 idle 计数）。`engine.py`：`leverage_map`/`leverage_updated_at_ms`、`_LEVERAGE_TTL_SEC=20`、`_refresh_leverages`、`_leverage_for`、`_catalog_max_leverage`；manual/strategy/protective 用实际杠杆；`snapshot.live.leverage_map`/`leverage_updated_at_ms` 仅非空时附加。`order_panel.py`：`_live_leverage_map`/`_leverage_entry`/`_leverage_actual`/`_max_leverage`/`_ticket_leverage_state`/`_render_account_leverage`/`_leverage_tip_actual`、保证金 tooltip。`symbol_browser.py`：`HEADERS` 加 `最大杠杆`，delegate 显示 `max_leverage`。`controller._enrich_symbol_leverage_meta`；`main_window` 兜底补 `max_leverage`。`config/instruments.json` 2,135 项 `max_leverage`。
- **测试（v4.3 时点）**：`tests/test_ai_studio.py` 46、`tests/test_formula_factor.py` 6、`tests/test_leverage_sync.py` 28；全量 **391 passed**；chart `v6 all-history 90/90 + 旧 v5 153/153`；native shell **712/712 PASS**（T1–T19；T1 63（全部历史按钮 +2）、T15 50、T16 62、T17 84、T18 88、T19 36）；studio v4.2 **316/316 PASS**（+v4.1 242、v4 413、legacy v1 166、v2 71；真实 AppController 集成 probe OK）；真实账户杠杆只读 3×（未下单）；真实 set-leverage 未执行；真实 AI 部分已验证（AI 自定义指标 SMC 结构区块、回测分析、formula 因子 `量价动量比`）；AI 优化实模已实测通过。

## 17. v4.1 增量：AI 生成 formula 因子 / 杠杆悬浮选择（2026-12-26）

- **`tradingflow/indicators/custom_formula.py`（v4.1 扩展）**：新增 `validate_formula_expr(expr)` / `evaluate_formula_expr(expr, bars)`（`evaluate_formula_expr` 供 `FactorEngine` formula 因子逐 bar 求值，与 AI 自定义指标共用同一白名单 AST/数值函数；`validate_formula_expr` 返回错误列表；仍禁任意代码/属性/下标/lambda/字符串/比较/逻辑/关键字参数；周期整数字面量 1–500、`rsi` 2–500、`ref` 0–500；expr≤300；warmup/坏数据/除零/非有限→`None`）。
- **`tradingflow/factors/engine.py`（v4.1）**：`is_formula_factor(factor)`、`FORMULA_KIND`；`validate_scheme` 的 formula 分支（`kind`=formula/省略、必填 `formula`、禁 `indicator`/非空 `params`、调 `validate_formula_expr`）；`compute_series` formula 分支（`evaluate_formula_expr`，不调 `IndicatorService`；`FACTOR_FORMULA_OUTPUT_INVALID`/`FACTOR_FORMULA_ERROR`）；`evaluate_bar`/`evaluate_latest_closed`/信号/回测/图形/AI 优化复用既有管线；旧 builtin/external 路径不变。
- **`tradingflow/services/ai_studio.py`（v4.1）**：`generate_factor(controller, payload, *, chat_fn=None)`（别名/导出 `generate_factor`）；`_FACTOR_SYSTEM_PROMPT`、`_factor_user_prompt`、`_parse_generated_factor`、`_factor_probe_errors`（真实 FactorEngine probe）、`_demo_factor_blueprint`/`_generate_demo_factor`（关键词固定模板、`demo:true`、`model="local-demo"`、`warnings`）；payload `{description 4–500, name?≤24, existing_factor_ids?, demo?}`；返回 `{ok,factor,rationale,model,elapsed_ms,generated_at,warnings,demo}`，factor `source:"ai"`（demo 返回 `source:"ai"` + `demo:true`，UI 标 `local-demo`）；失败重试 1 次；错误 `INVALID_ARGUMENT` 400 / `AI_NOT_CONFIGURED` 400 / `AI_TIMEOUT` 504 / `AI_REQUEST_FAILED` 502 / `AI_INVALID_RESPONSE` 502 / `AI_INVALID_FACTOR` 502；不写盘。`_formula_factor_list` 把既有 formula 因子纳入 AI 优化 prompt；`optimize_scheme` 校验/合并保留 formula 因子。
- **`tradingflow/native/studio.py`（v4.1）**：`FORMULA_KIND="formula"`、`FORMULA_AI_EXAMPLES`（动能差值/RSI 动量/波动率占比）；`FactorEditDialog` AI 区（`description 4–500`、`ai_name_edit` ≤24、`ai_generate_btn`、`ai_demo_btn`、`ai_rationale_label`、`ai_warnings_label`、`ai_formula_preview`、`_on_ai_generate`/`_on_ai_demo`、`_apply_ai_result`、`_unique_ai_id`）；`mode_combo`（indicator/formula）；`formula_edit`、`formula_valid_lbl`、`factor_desc_edit`；`factor()` 产出 `kind:"formula"`（无 indicator/params，source `_ai_source_override`/已有/`user`）；`_on_ai_generate_factor`（AI 模式对话框）、`_on_add_factor`、`_on_edit_factor`；因子卡 `自定义公式` + `AI 生成`/`本地演示` 徽标；错误/状态/防重入；"`添加因子`/`保存修改` 后才写草稿、`保存方案` 才落盘"。
- **`tradingflow/native/order_panel.py`（v4.1）**：`_quick_leverages(max)`（`[1,2,3,5,10,20,25,50,75,100]` 过滤 ≤max 且含 max）；`LeveragePopup`（400px，`leverageRequested(float)`/`closed`，快捷按钮 `levOpt`、`QSpinBox` 自定义、`确定`/`取消`、`error_label`/`status_label`、`set_busy`/`set_error`）；`OrderPanel._leverage_popup_model()`（okx/okx_unsynced/paper/backtest/only）、`_open_leverage_popup`、`_close_leverage_popup`、`_on_leverage_requested`（→ `bridge.set_symbol_leverage`，async）、`_on_leverage_set_ok`（即时 patch snapshot/`_render_leverage_ui`/`_update_estimates`/`_render_account`/`snapshotPatched`/toast/关弹层）、`_on_leverage_set_err`（内联错误+`_sync_selection()`+保留弹层）、`_leverage_error_text`（权限/模式/不支持等）；`_lev_sanitize`。
- **`tradingflow/adapters/okx.py`（v4.1）**：`_parse_leverage_value`、`set_leverage(symbol, leverage, *, mgn_mode=None)` → `POST /api/v5/account/set-leverage`；cross 单次（含 long_short，无 posSide）；isolated+long_short 两次；isolated net 一次；参数校验→`_ensure_auth`→请求→`sCode` 映射→更新 `_leverages_cache`；返回 `{ok,symbol,long,short,net,leverage,max_leverage,mgn_mode,source,updated_at_ms}`。
- **`tradingflow/live/engine.py`（v4.1）**：`set_symbol_leverage(payload)`；active/tradable/1..max 整数；Paper→`LEVERAGE_NOT_SUPPORTED`；认证/权限追加只读提示；仅成功更新 `leverage_map[sym]`/`leverage_updated_at_ms`/`_leverage_loaded_at` 并写 system 日志；失败保留旧 map；返回 `{ok,symbol,leverage,long,short,max_leverage,mgn_mode,leverage_map,leverage_updated_at_ms}`。`controller.set_symbol_leverage`（`WRONG_MODE` 409 / `LIVE_ENGINE_UNAVAILABLE` 503）；`bridge.set_symbol_leverage`；`bridge.ai_generate_factor`；无新增 HTTP API 路由。
- **测试**：`tests/test_formula_factor.py` **6**；`tests/test_ai_studio.py` **46**（+7）；`tests/test_leverage_sync.py` **28**（+11）；`tests/test_factor_library.py` **12**；全量 **400 passed**（85.00s；旧 363 + test_okx_datasource 22 + test_backtest_live_sync 9 + test_logging_buffer 4 + test_backtest 2）；native shell **743/743**（T1–T19；T1 63、T18 88、T19 36）；studio v4.2 **316/316**（+v4.1 242、v4 413、v1 166、v2 71）；chart v6 all-history 90/90 + 旧 v5 153/153；真实 AI 优化/真实 live 武装已验证；真实 set-leverage 未执行（只读 Key；FakeTransport/FakeBridge）。截图 **41 张**（v4.2 新 31–36）。

## 18. v4.2 增量：本地因子库 / 图形多选右键 / 回测范围 / K 线倒放（2026-12-26）

- **`tradingflow/factors/library.py`（新增）**：`FactorLibrary(path, *, factor_engine=None, logger=None)`；`<data>/factor_library/factors.json`（`paths.library_dir`；与回测 results 同目录互不影响；`schema_version=1`）；`list_factors()/get_factor(id)/save_factor(factor,*,source=None)/delete_factor(id)/count()/updated_at_ms()/summary()`；安全白名单字段（formula/builtin/external factor + `source/created_at_ms/updated_at_ms/tags/enabled`）；`MAX_FACTORS=500`、`MAX_ENTRY_BYTES=4096`；原子写+回滚；损坏保留原件并备份 `factors.json.corrupt-<ts>` → `FACTOR_LIBRARY_READ_FAILED`；`id` 规则（缺省 `lib_*`）、`name` 1–80、formula `validate_formula_expr`+`evaluate_formula_expr`（600 根合成 K 线至少一个有效值）、builtin/external FactorEngine 探针；错误 `FACTOR_LIBRARY_INVALID/LIMIT/READ_FAILED/WRITE_FAILED`。
- **库接入**：`controller.py` 初始化 `self.factor_library`；`generate_custom_factor` 生成后自动 `save_factor`（demo source=`local-demo`、真实 `ai`；`library_saved/library_factor/library_count/library_created`；失败 warnings；生成前合并库 id）；`list_factor_library/save_factor_library/delete_factor_library`；`bridge.py` 同名方法；无新增 HTTP 路由。`studio.py` 第 5 Tab `因子库`（`_build_library_tab`、`_load_factor_library`、`_render_factor_library`、`_library_add_plan`、`_on_library_add_factor/_edit_factor/_delete_factor`、`_on_library_save_all_clicked`；`FactorLibraryCard`；`FactorEditDialog.save_to_library_cb`（objectName `factorSaveToLibraryCb`；新建/AI 默认勾选）、`library_save_status()`）；`_on_ai_generate_factor` 自动入库状态；`_factor_library_after_dialog`；库条目可编辑（含改 id 时删除旧条目）；库与方案独立。
- **图形化多选右键（`studio_graph.py`）**：`FactorRelationPopup`（`factorRelationPopup`；无边框 `Qt.Tool` + 应用级 eventFilter，Esc/外部点击关闭；6 比较 `cross_above/cross_below/>/>=/</<=` + AND/OR）；`SignalGraphEditor._multi_factor_keys/factor_selection_keys/_toggle_factor_multi_select`（点击卡片多选、Ctrl、序号、点空白清空；仅因子卡片）；`show_factor_relation_popup`（≥2；锚定鼠标/屏幕）；`apply_factor_relation`（恰好 2 → `{left:A,op,right:{factor:B}}`；追加当前信号根）；`apply_factor_group`（AND/OR；新叶 `{left:fid,op:">",right:0}`；同模式 append/展平，否则子组/包裹）；`_append_to_signal_root`、`_dispatch`；`_relation_validation_errors`（禁用/不存在）；不自动保存。
- **回测范围（`backtest_view.py`）**：`BT_RANGE_PRESETS=(1,3,7,14,30,90,180,365)`、`BT_RANGE_MIN_BARS=50`、`BT_RANGE_MAX_BARS=16000`、`BT_RANGE_DEFAULT_BARS=600`、`BT_RANGE_TF_MINUTES`；`_bt_clamp_bars/_bt_preset_bars/_bt_match_preset_days/_bt_range_estimate`；`_init_range_controls/_set_range_controls/_update_range_hint/_on_range_preset_changed/_on_bars_spin_changed/_on_range_default_clicked/_sync_range_for_timeframe`；对象名 `btRangeCombo`/`btBarsSpin`/`btRangeDefaultBtn`/`btRangeHint`；`run_backtest` payload `bars`；`_update_header` 用 equity_curve 首末 + `result.bars` 显示实际 `区间 … · N 根`；运行中禁用；历史/刷新不重置；切周期预设重算；结果格式/引擎不变。
- **K 线倒放（`chart.py` / `main_window.py`）**：`_REPLAY_BASE_MS=600`、`_REPLAY_MIN_BARS=12`；`replayStateChanged`；`replay_active/replay_progress/replay_speed/replay_paused`；`start_reverse_replay/stop_replay/toggle_reverse_replay/pause_replay/resume_replay/step_replay/set_replay_speed`；`_replay_full/_replay_count/_replay_saved_*` 快照/切片/恢复；`_apply_replay_slice` 重算指标；**v5.2 即时演算**：每次前进/回退/自动 tick 重算全部内置+自定义/Pine，300 根预热（`_REPLAY_WARMUP_BARS=300`、`_request_replay_warmup`、`_indicator_context_bars`、`_on_replay_warmup_ok`），上下文=300+可见只截尾 n 根、无未来；控制条头部化（`replay_rect`/`legend_w`/`legend_right`、`_position_replay_overlay`、紧凑文案、窄窗图例下方一行）；`_kline_view` 倒放强制 visible；`_on_kline_ok` pending；`_resolve_markers` cutoff；`set_symbol/set_timeframe/set_mode/set_depth_mode/reset_view/stop/Esc` 退出；兼容对象名 `replayOverlay/replayPauseBtn/replayStepBackBtn/replayStepFwdBtn/replaySpeedBtn1/2/4/replayExitBtn/replayStatusLbl`；主窗 `chartReplayBtn`、`replayStateChanged` 同步；详见 `.tools/native/chart/README.md`。
- **测试/真实 API**：`tests/test_factor_library.py` **12**；pytest **363**（90.24s；旧 351 + test_factor_library 12）；native shell **674/674**（T1–T18；T18 57）；studio v4.2 **316/316**；chart v5 replay **153/153**；**真实 AI 优化已实测通过**（mean_reversion，3.7s，2 changes，`validate_scheme=[]`）；**真实 live 武装/解除武装已实测**（`TRADINGFLOW_LIVE_CONFIRM=YES`；只读 Key；armed=True/auto_trading=False；解除成功；未下任何真实订单）；真实 set-leverage/下单未验收。

## 19. v4.3 增量：回测同步实盘 OKX 行情 / K 线全部历史（2026-12-26）

- **`tradingflow/datasources/okx_source.py`（新增）**：`OkxKlineDataSource`（id `okx`/display `OKX 实盘行情（同步实盘）`/is_demo=False）；公共行情（`/market/candles` + `/history-candles` + `/public/instruments`；无 Key）；复用 `exchanges.json` OKX environment/proxy/端点；`get_historical`（已收盘）/`get_realtime`（含未收盘）/`get_history_klines` 全量（最新 300 + after 分页≤100、升序去重、限速≤18–20 req/2s、cancel/progress、`max_bars=300000`）；ctVal 成交量 best-effort；`registry.register` 内置顺序 synthetic,jsonfile,sqlite,http,okx；`config/data_sources.json` `okx` 块；`builtin.py`/`data_sources` 配置。
- **回测数据源**：`controller._resolve_backtest_source/get_backtest_source/set_backtest_source`；`backtest.json.source`（auto/None）；`bootstrap["backtest_source"]`；`run_backtest` source→`BacktestEngine`（result `source_display_name`/`source_is_demo`）；`ai_analysis` prompt 用 display_name；`backtest_view` `btDataSourceLabel`/`btLiveSyncBadge`/`_bt_source_state`；`widgets.env_state` 回测源 pill；`main_window` 顶栏/页脚/下单侧栏；旧 synthetic 历史保持合成 badge。
- **全部历史**：controller `ALL_HISTORY_MAX_BARS=300000`/`OTHER_SOURCE_CAP=10000`、`get_klines(limit="all"/"*")`、`_load_klines` all-history；`okx.py` `get_history_klines`；`chart.py` `all_history_active/all_history_progress_text/all_history_loading`、`set_all_history/toggle_all_history`、`allHistoryStateChanged`、`allHistoryBadge`、`_ALL_HISTORY_TIMEOUT_MS=900000`、`_all_history_*`、`limit="all"`、暂停 live、超时/失败/空退出、关闭重拉、`reset_view` 不退出、切 symbol/tf/mode/depth 退出、倒放兼容；`main_window.chartAllHistoryBtn`；`ui.chart.history_bars`/`backtest_chart_bars` 可设 1500（默认 420/600；clamp 300000）。
- **测试（v4.4 时点）**：`test_okx_datasource.py` 22、`test_backtest_live_sync.py` 8；pytest **393**（旧 363 + 22 + 8）；chart **v6 90/90**；studio 316；shell **723/723**；真实 OKX 公共行情 28/28；未下单；真实 set-leverage/下单未验收；截图 41 张（v4.4 新增 41；v4.3 37–40）。

## 20. v4.4 增量：回测 16,000 根 / 并行阈值 8,000 / 测试更新（2026-12-26）

- **`backtest_view.py`**：`BT_RANGE_PRESETS=(1,3,7,14,30,90,180,365)`、`BT_RANGE_MAX_PRESET=-1`、`BT_RANGE_MAX_LABEL="16000 根（最大）"`、`BT_RANGE_MAX_BARS=16000`、`BT_RANGE_STEP=100`、`BT_RANGE_DEFAULT_BARS=600`；`_bt_preset_bars`、`_bt_clamp_bars`、`_bt_match_preset_days`、`_bt_range_estimate`；`btBarsSpin` 50–16000 步进 100；combo 90/180/365 天 + 最大预设；`16001` UI clamp 16000；默认 600；`_on_run` bars payload；报告 `区间 … · 16000 根`。
- **后端/引擎**：`controller.run_backtest` bars 50–16000；`BacktestEngine.run` 10–16000；`bars=16001` → `INVALID_ARGUMENT`；结果 `bars=16000`；无新源码/测试文件。
- **`okx.py`**：`HISTORY_PARALLEL_MIN_BARS=8000`（旧 20000）；8000 并行/7999 串行；≤1h 时间窗并行（4h/6h/12h/1d 串行）；16000 根 15m → 8 窗×约 2000 根/约 161 次 history 请求；`limit≤1000` 旧路径。
- **真实 16k**：mean_reversion 15m 16000 根 × 4 标的（BTC/ETH/SOL/ADA）、真实 OKX：184.5s、330 trades、-5.2851%、warnings 13、bars=16000、source=okx、is_demo=False；数据并行约 70–90s+引擎约 100s；首次约 3 分钟；1m/5m 慢；1d 约 2552 根按可用；非 OKX 合成支持 16000；与图表 all 300k/backtest_chart_bars 1500 独立；共享限速，避免并发（可 50011）。
- **测试（v4.4 时点；v4.5 见 §21）**：`test_okx_datasource.py` 22（+1 16000 并行规模）、`test_backtest_live_sync.py` 8（+1 16000）；pytest **393 passed**（旧 363 + 22 + 8）；T18 **68/68**（+11）；T1–T19 **723/723**；chart v6 90、studio 316 不变；真实 OKX 28/28 + 16k 184.5s；截图 **41**。

## 21. v4.5 增量：回测性能（日志批处理 / 行情缓存 / GPU 评估）

- **`tradingflow/logging.py`**：StructuredLogger 按类别句柄复用、64KB 缓冲；≥64 条/0.5s/ERROR+CRITICAL 立即 flush；`query()/close()` 与回测结束强制 flush；新增 `flush()/close()` 幂等；轮转/格式/内容不变；`AppController.shutdown` flush+close。**16k×4 引擎 124.5s→14.9s（8.3×；duration_ms 123022→13537；FakeDs 同数据）**。
- **`tradingflow/backtest/engine.py`**：`_history_cache`（`(source,symbol,timeframe,bars)`→清洗后 K 线；TTL 300s；`backtest.history_cache_ttl_sec` 可调/0 关闭；最多 32 条；RLock）；同范围再次回测跳过网络；日志 `回测行情缓存命中：N/M 个标的（TTL 300s，跳过网络取数）`；不同 bars 不复用。
- **真实 16k×4**：用户 mean_reversion「布林回归（波动收敛过滤版）」6 因子、15m、BTC/ETH/SOL/ADA、真实 OKX：首跑 88.5s、再次 20.7s（约 8×；缓存命中、无网络）、174 笔、-3.0553%、bars=16000、source=okx、is_demo=False、无错误；旧 166.7/184.5s 保留为旧方案参照。
- **GPU 评估**：RTX 2060 6GB、驱动 591.86/CUDA 13.1；无 CUDA 工具链/nvcc、无 CuPy/PyTorch；PyOpenCL 安装/驱动初始化未成功；日志占 84% → GPU/多核收益远小于修日志；未引入 GPU 运行时；GPU 路径未启用/未验收；后续可选 CuPy/OpenCL（预计收益远小于本轮）。
- **测试**：`tests/test_logging_buffer.py` 4；`tests/test_backtest_live_sync.py` 9（+1 缓存复用）；pytest **398 / 77.40s**（393+4+1）；shell 723、chart 90、studio 316、41 图不变。

## 22. v4.6 增量：年化收益 / 多空分别盈利 / 12 指标卡

- **`tradingflow/backtest/metrics.py`**：`annualized_return_pct(initial,final,span_ms)`（365 天/年；<1 天→None；final≤0→-100；无效→None）；`result_period_days`、`result_annualized_return_pct`（旧结果回退）；`build_trade_metrics` 增 `long_profit`/`short_profit`/`long_winning_trades`/`short_winning_trades`/`long_win_rate_pct`/`short_win_rate_pct`；`result_long_short_stats`（旧结果 trades 回退）；pnl 已扣费，long+short=net_profit。
- **`backtest/engine.py`**：结果 metrics 写 `annualized_return_pct`、`period_days`、long/short 字段；span=首尾 equity_curve；<1 天 null。
- **`services/ai_analysis.py`**：prompt/元信息/导出带年化与多空盈利（旧结果回退）。
- **`native/backtest_view.py` / `order_panel.py` / `main_window.py`**：12 卡（累计收益/年化收益/多仓盈利/空仓盈利/最大回撤/夏普比率/胜率/利润因子/交易次数/净利润/最终权益/手续费）；年化 sub `按 365 天/年 · 近 1500 天`、不足 1 天 `—`/`区间不足 1 天`；多仓/空仓 sub（`空仓=空头持仓 short`，不是无持仓）；`_update_info`/`full_markdown`/Toast/侧栏摘要 tooltip 带年化；4×3；1536/1366/1180 不溢出；旧结果回退；真实示例 9000×4h、BTC+XAU、OKX、58 笔、+8.7969%、年化 +2.0730%、period 1499.8333 天、多仓 +4,340.86/空仓 +4,456.09；截图 42。
- **测试**：`test_backtest.py` +2（年化公式/边界、long/short 与旧结果回退）；`test_api`/`test_backtest` metric key 更新；pytest **400**；T18 **88/88**、全 **743/743**；chart 90/studio 316；41→42 图；无新源码/测试文件；SOURCE_REQUIRED 不变、verify 42。

## 23. v5.0 增量：自定义指标中心 / 社区库 / 内置 43 / 因子公式库 / K 线缓存

- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。
- **`tradingflow/indicators/community.py` + `community_library.json`（新增）**：23 条（16 Pine+7 JSON；5 类）；只读；API `list_community_indicators/get_community_indicator/community_to_custom_spec/evaluate_community_indicator/community_outputs/community_inputs/community_ids`；`plot_names` 运行时附加；UI 加入图表：`community_<id>`、`source:"community"`、`community_id`。
- **`custom_formula.py` v5**：普通 spec 8 字段；Pine spec 归一化；`community("id","output"?,args...)`（仅数值字面量；可省 output 直接 `community("id",10,3)`；可少于 inputs 不可多；错误中文）；`hl2/hlc3/ohlc4`；`validate_custom_indicator` 分派；`evaluate_custom_indicator`。
- **`builtin.py`**：`BUILTIN_SPECS` 43 个（旧 10 + 新 33）；chart 新副图 8 项；参数/清单见指南 §6。
- **`tradingflow/factors/formula_library.py`（新增）**：`FactorFormulaLibrary`；formulas.json 结构/限制/错误/原子写/损坏备份；controller/bridge 5 个方法；`studio.py` 第 6 Tab `因子公式`、`FactorFormulaLibraryCard`、`FormulaSparkline`、`community(...)` 插入/预览；`FactorEditDialog` `formula_lib_combo`；`FactorEngine` 求值 `community(...)`。
- **`tradingflow/klines_cache.py`（新增）**：`KlineCacheStore`、`read_klines_cached`、`merge_klines`、`resolve_cache_settings`；`<data>/klines_cache/…`；TTL 30s/增量 gap+2/`history_complete`/损坏回退/原子写/单飞/300k/256MB；controller live + `okx_source` 接入；`data_sources.klines_cache` 可选配置。
- **UI/测试**：`ai_indicator_dialog.py`（3 Tab、Pine/JSON 模板、导入、批量、社区库、AI 格式）、`indicator_dialog.py`（入口按钮）、`chart.py`（新副图 8）、`studio.py`（因子公式页）；新测试 6 个文件 + `test_backtest.py`/`test_okx_source` 等改动；最终数字；截图 43–47。

> **v5.1 最终数字（2026-12-26）**：pytest **515 passed / 92.41s**（lead clean 全量 92.41s；独立复核 95.87s）、native shell **T1–T20 788/788**（T1 63、T16 62、T18 98、T19 36、T20 35；T18 88→98、T20 35；T1–T19 基线 743+10=753）、chart **v7 165/165**（+旧 v6 90/153/130/197/206/100/QA14/17/static217）、studio **v5 225/225**（+旧 v4.2 316/316、v4.1 242/242、v4 413/413）、**47 图**（43–45 shell 22:39、46/47 studio 22:49）。

## 24. v5.1 增量：Pine `ta.supertrend` + 元组解构 / 公式单个比较 / 因子公式页布局

- **`pine_engine.py`**：新增 `ta.supertrend(factor, atrPeriod)`（Wilder ATR×factor，返回 `(supertrend, direction)`）与 2 变量元组解构（顶层/if 块；右侧必须 `ta.supertrend`；`factor` 数值/表达式/input.float，`atrPeriod` 正整数常量/input.int/整数表达式；解构后普通变量可算术/比较/三元/plot/历史 `st[1]`）；`direction` **-1=上升（trend=1）/+1=下降（trend=-1）**；ATR 未就绪 st/dir=na；`st` 与显式 ATR bands/社区 supertrend_atr 逐值一致；与社区 supertrend_direction 有效区 direction==-trend（warmup na vs -1）；错误信息/边界/320 根夹具数字见指南 §3.1 与 01 §16.11；仍不支持非 supertrend 元组、`var [..]`、循环/自定义函数/request/security/对象数组/动态色/offset。
- **`custom_formula.py`**：新增单个比较 `> >= < <= == !=` → `1.0/0.0`（任一侧 None→None；支持 `(close>open)*10`、`close > ma(close,20)`、`community(...) < close`；仍禁 `and/or/not`、链式、三元/`not`）；`validate_formula_expr`/`evaluate_formula_expr`/`formula_library`/`studio_ai.formula_client_errors` 同步；新测试 `tests/test_formula_comparison.py` 4。
- **UI/AI**：`studio.py` v5.1 布局（分栏可拖、名称/分类/说明两行、函数 6 列、SuperTrend 卡置顶；FactorEditDialog 提示更新比较）；`ai_studio.py` prompt 支持比较与 SuperTrend；`tests/test_pine_indicators.py` 11、`tests/test_ai_studio.py` 更新；FactorEditDialog 联动（8 原始数据/社区下拉/保存到公式库/在因子公式页中打开…；公式页保存并添加为因子/更新当前因子）与 12 运算符卡、新图 48/46/47 重拍；pytest 515 passed / 92.41s、studio v5.1 381/381、**48 图**。

- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **`pine_engine.py`**：`PINE_MAX_CODE_LEN=0`（0=不限；原 20,000）、`PINE_MAX_LINES=20000`、`PINE_MAX_INPUTS=200`、`PINE_MAX_VARS=5000`、`PINE_MAX_NODES=200000`、`PINE_MAX_STATEMENTS=20000`、`PINE_MAX_DEPTH=80`、`PINE_TIME_BUDGET_SEC=15.0`；`PLOTS=6`、`TITLE=16`、`NAME=24`、`BARS=20000`、`HISTORY=10000` 不变；旧“过长/变量过多”错误解除，极端结构仍拦截。
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **回测布局（v5.2 第二项）**：`backtest_view.py` 整个回测页包进同一外层 `QScrollArea`（`page_scroll`，整页 Y 轴；`report_scroll` 兼容别名）；横向 `AsNeeded`；`BacktestTab.minimumSizeHint` 60×60；`resizeEvent` 用页面宽度；`main_window.py` 独立回测窗最小 900×600→640×360（默认 1360×880）。1071×367 header 完整 `(0,0,1061,195)`、`hmax=0`、可滚到底；800×420 hmax=0；640×400 hmax=56 横滚兜底；极窄横滚不裁切/不强制缩放。T18 新增 6 项→104/104；T1–T20 801（T20 35）；48 图不变。
- **测试**：`test_pine_indicators.py` 13（+2）；AI Pine prompt 更新；full pytest 当前 550 passed / 103.28s（lead 最终复跑；原 521 全过；v5.2 已最终重建（2026-12-27 第 2 次），已最终重建（2026-12-27 第 2 次）；最终构建为准）；T1–T20 801（T11 44；T18 104；T20 35；T21 32；T22 10；T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0；=T1–T20 801 + T21 32 + T22 10 + T23 23））、studio 381、chart 165、48 图不变；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

## 26. v5.2.1（2026-12-28 最终重建；产品 1.0.0）：风控设置中心 / 独立窗口自动最小化 / 回放 UI 头部化与指标即时演算

- **新模块**：`tradingflow/native/risk_settings.py`（`RiskSlider`：滚轮/拖动/键盘、分区色带、刻度、OKX/推荐阈值；`riskSaveBtn`/`riskLockBtn`/`risk_lock_state_label`/`risk_locked_notice`/`risk_msg_label`）；`tradingflow/risk/schema.py`（22 项范围/类型/跨字段校验；4 仓位模式/2 订单类型枚举）；`risk/manager.py`（`max_orders_per_second=24`、1 秒滑窗+60 秒窗口、`RISK_RATE_LIMIT`、`reduce_only` 豁免、`apply_config` 保留状态、`snapshot` 新增 `orders_last_second`/limits）；`config/risk.json` 模板 `max_orders_per_second:24`、`locked:false`；`controller` 注入 `risk.locked`/`risk.okx_order_limits`；`api/server.py` 新 `GET /api/risk/settings`、`PUT|POST /api/risk/settings`、`POST /api/risk/lock`；`bridge` 新 `get_risk_settings`/`update_risk_settings`/`set_risk_lock`；`dialogs.py` 可编辑风险页（第 7 页）。
- **独立窗口**：`main_window.py` `_popped_dock`/`_dock_popped`/`_on_dock_popout_opened`/`_restore_dock_after_popout`/`_restore_center_after_chart_popout`/`_apply_layout_sizes` 新分支/`_on_popout_closed` 恢复默认宽度/比例/`_reset_panel_layout` 同步关 dock popouts；自选/交易关闭恢复 258/334；图表独立无 `_chart_placeholder`、`chart_column` 隐藏→dock 占中心、关闭恢复 330/380；底部页签独立 dock 折叠 34px 禁展开，关闭最后一个恢复 330/380；T11 44（+7）。
- **回放**：`chart.py` `replay_rect`/`legend_w`/`legend_right`/`_position_replay_overlay`（头部右侧；窄窗图例下方一行右对齐）、紧凑文案、`_indicator_context_bars`、`_request_replay_warmup`（`_REPLAY_WARMUP_BARS=300`、`bridge.klines(limit=n+320)`）、`_on_replay_warmup_ok`、`_recompute_indicators` 尾截、custom context/尾截；上下文=300+可见、只截尾 n 根、无未来、退出清预热恢复全量；T21 回放 14 项 → T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12。
- **测试**：pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（521+29；lead 最终复跑）；T11 44、T18 104、T21 32、T1–T20 801、T1–T21 833、T22 10、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（lead 完整回归 833/833 通过）；chart 165、studio 381、48 图不变；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

## 27. v5.2.1（2026-12-28 最终重建；产品 1.0.0）：EquityCurveWidget 权益曲线多空开平点 + 多空持仓事件带

- **只读/解析**：`EquityCurveWidget` 只读 `result["trades"]`；`_trade_events` 最多 **800**（按 entry_time 排序；side long/short 兼容 buy/sell/中文；忽略未知方向、非法时间、完全在权益时间范围外交易；同 bar 多事件/同一时刻开平支持）；不改回测/交易数据。
- **布局**：`has_trades=bool(_trade_events)`；`lane_h=25.0`（无交易 0）、`plot_top=30.0+(lane_h+5.0 if has_trades else 0.0)`（有交易 60、无交易仍 30）；事件带位于 plot 上方，不压权益曲线/回撤区域/最大回撤 badge；上排绿=多头持仓区间、下排红=空头持仓区间；entry→exit 4px 圆头粗线+开/平端帽竖线；左标「多」「空」；图例 `多(上) ▲◆`/`空(下) ▼◆`（<760 `多 ▲◆`/`空 ▼◆`）。
- **曲线标记**：多开=绿实心▲（朝上）、空开=红实心▼（朝下）、多平/空平=同方向色实心◆（白描边+白芯）；每笔 2 点=2×事件数；x 按时间线性、y 按权益曲线插值。
- **hover**：开/平 bar 原浮层增「事件」行（多开@价格/多平 +120.50 USDT/空开@价格/空平 -35.25 USDT，同方向色）；其余 bar 不变；十字/高亮/最大回撤标注保留；tooltip 说明蓝线=策略权益、上方色带=多/空区间、▲/▼=入场、◆=离场。
- **悬停健壮性 / 绘制异常处理（v5.2 代码修复）**：修复 `EquityCurveWidget` 既有隐患——有 benchmark 时 `_paint_hover` 使用未定义 `self._y_min/_y_max` → `AttributeError`；`paintEvent` 无 finally 结束 QPainter → `QBackingStore::endPaint() called with active painter` 并可能退出。现：初始化 `_y_min/_y_max/_paint_error`；paint 计算 y 范围后写入；`paintEvent` 实际绘制在 `_paint_equity(painter,event)`，`try/except/finally` **始终 `painter.end()`**；异常清空/记录 `_paint_error` 并退化绘制「权益曲线绘制异常：…」提示，不再泄漏 active painter/崩溃；正常路径无行为变化。回归：T22 合成曲线 + benchmark，hover idx=30 验证 `_paint_error==""` 且 `_y_min/_y_max` 正常；真实回测报告（含基准线）hover 中段无异常、widget 存活。**T22 9→10；T1–T22 842→843（T1–T21 833 + T22 10）；T18 104/104 复跑；pytest 521 不变（GUI 走 T22；`tests/test_backtest.py` 17 passed）**。源码版 `python main.py --data-dir var/source-v52/data` 成功启动保持运行（标题 `TradingFlow · 量化终端`、无 paint 错误、侧栏「风控设置」可见、OKX 实盘/原方案加载正常）。
- **兼容/测试**：无 trades/空 trades/旧结果无事件带/无标记、plot.top 仍 30；无效 trades 静默跳过；原权益曲线/最大回撤/基准/图例四项不变。**T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12**（合成 2 笔 long+short+无效项忽略；事件带在 plot 上；像素上排绿/下排红；4 标记；hover 索引 10/30/40/70；浮层事件行；旧结果兼容；真实 `BacktestTab.equity_widget` 集成）；T22 约 3.2s；**T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=801+32+9）**；pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（最终复跑；原 521 全过）；chart 165、studio 381、48 图不变；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

## 28. v5.2.1（2026-12-28 最终重建；产品 1.0.0）：完整 Pine v6 + K 线绘图对象（pine_full / pine_drawings）

- **第 7 项**：新增 `tradingflow/indicators/pine_full.py`（约 5.4k 行；`prepare_full/validate_full/normalize_full/evaluate_full/is_extended_script`）与 `tradingflow/native/pine_drawings.py`；`pine_engine` 按 `is_extended_pine` 分派（旧子集仍走旧解释器，`ta.supertrend`/元组/公式比较/社区 23 条逐值不变；新完整引擎覆盖 UDT/数组/用户函数/for·while/switch/break·continue/typed decl/动态历史/完整内置/绘图对象）。
- **完整 Pine**：`type` UDT（嵌套/别名/`.new()`/字段读写）；`array.new<T>`/`array.from`/size/get/push/pop/unshift/remove/clear 等；typed 用户函数（最后表达式返回、读改全局/对象）；`for i=a to b [by]`/`for x in arr`/`while`/break/continue/`switch`（表达式/语句）；`var` 持久（含对象/数组/table/块内 var）；历史 `[n]`（内置+顶层/动态）；三元/命名参数；`ta.atr/pivothigh/pivotlow/crossover/crossunder`、math.*、`str.tostring(…,format.mintick)`、`timeframe.in_seconds/change/isintraday`、`barstate.islast/isintraday`、`syminfo.mintick`、`color(na)/color.new`、8 位 hex、size/position/label.style/line.style/text/shape/location/format 常量；`input.int/float/bool/string/color`（含 options/group 忽略）。
- **K 线绘图对象**：`label.new`（style_label_down/up/left/right、textcolor、tooltip、`.delete()/set_*`；color=na 纯文字（无框/无底/无箭头，1px 自适应细描边））；`box.new`（bgcolor/border_color/border_width/text/对齐 + get/set/delete）；`line.new`（color/style/width + delete/set）；`table.new/cell/merge_cells`（四角定位/合并/对齐/背景/边框）；`plotshape`（上/下/三角/菱形/圆/方、offset）；`bgcolor`（逐 bar；多个调用合并）；`alertcondition` no-op。只输出未删除对象、按创建顺序；对象可跨 bar 修改。分层渲染：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（背景层；价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；右轴阈值标签在原生轴刻度之后、最新价/悬停标签之前绘制；主图区域裁剪；单个对象异常不影响其他；缓存数据/配置/清空重置；回放按进度裁剪（预热 300 不显示、x≥0、plotshape/bgcolor 长度=可见根数），退出恢复；`_paint_error` 为空。
- **SMC Marks 实测**：`E:\\zhibiao\\SMC_Terminology_marks.pine`（31,085 B/570 行/31,082 字符；© kxngHADES / SMC Marks Free Use License）**`validate_pine` 通过（0 错误）**；`normalize` → engine=pine/kind=overlay/**formulas=[]**/inputs **53**（int6/float5/bool14/string6/color22）/has_drawings=true/drawing_kinds=`labels,boxes,lines,tables,bgcolor,plotshapes`；运行 **420 bars 0.59s** → labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；**600 bars 0.80s** → 41/6/17/1/2/600；全可视化 420 bars **0.65s** → 36/13/18/2（bg=420）/2。编辑器端到端（T23 真实 Qt）：校验通过（成功标签含 `绘图：label/box/line/table/bgcolor/plotshape`）→ 加入图表 → `ui.chart.custom_indicators` → 真实绘制 SMC 标签/结构线/OB/FVG/Range/Premium/Discount/Equilibrium/HOD/LOD/仪表盘表/Fractal/bgcolor；`_paint_error` 为空；移除清缓存；回放无异常。
- **视觉修订（参考图）：无边框价位矩形 / 右轴阈值同色 / K线文本无框无底**：① `label.new(... color=color(na))`（SMC 全部 label）→ **纯文字**：无圆角矩形、无背景、无箭头；按 label 样式（down/up/left/right/center）在锚点旁定位，文字加 **1px 自适应细描边**（亮字→深描边、暗字→浅描边；不是文本框/背景）；其它脚本显式不透明 label 颜色仍保留原药丸底（向后兼容）；表格仍保留**浅色卡片背景**（`panel_alt` + `border_light/border` + 圆角 4；SMC Dashboard 2×4 现移至**头部右侧预留区**，不遮 K 线；底部 glossary 表仍在主图旧定位；彩色单元→本体 up/down + 白字，中性→text/text_secondary）；矩形内文字（Demand OB/FVG）仍显示。② SMC `box.new(border_color=color(na))` 全无边框；`paint_pine_drawings` 拆 `background/foreground` 两层：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；box 仅填充，低 alpha 填充略提亮（alpha<90 → ×1.35+8，封顶 235）；box 文字移至前景层。③ **右轴上下阈值同步染色**：新 `pine_drawings.pine_axis_levels()`（由 boxes y1/y2 收集阈值；同价去重；颜色取 box bgcolor RGB；优先级=饱和度+有色文字+不透明度）+ `chart._paint_pine_axis_tags()`：右轴绘制与区域同色阈值标签（alpha 242；按亮度自动白/深色文字；原生轴刻度之后、**最新价/悬停标签之前**；阈值间距 **≥18.5px** 自动避让，优先红/绿供需/溢价折价等彩色阈值、其次中性灰，最多 **10** 个；距最新价标签 **<20px** 跳过防遮；记录 `_pine_axis_tags`；回放随 boxes 同步裁剪/更新）。SMC 默认输入实测右轴出现红/绿/灰阈值（premium/discount/equilibrium/range 等），当前价蓝标签与悬停标签正常。**T23 16→21（新增 5 项：boxes 全无 border_color；labels color=na 无 pill + tables 保留；`_pine_axis_tags` 非空/价格来自 box 上下阈值/颜色 RGB 匹配/≥2 彩色；阈值标签间距≥18px；避让最新价≥19px）；T23 23/23、T24 19/19、T25 18、T26 12/12 PASS（8.2s）；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准） 不变；T14/T21/T22/T18 不受影响；截图 lead 验证（`_pine_smc_window.png`、`_pine_smc_chart.png` 已更新），不加入 48 图。**
- **视觉修订第 2 轮（参考图）：右上角遮挡修复（表格移头部预留区）+ 本体主题配色映射 + 表格浅色卡片**：① 新增 `pine_drawings.pine_table_metrics()`（与绘制共用几何）；`chart._kline_layout` 为 **top_right Pine 表格预留头部右侧列**：`legend_w` 自动收窄、`legend_right` 止于表格左侧、`header_bottom/top` 下移、`price_rect` 从表格下方开始；`layout["pine_table_placements"]` 传给 `_paint_tables`。SMC Dashboard（2×4）现位于**图例右侧的头部卡片区**，不遮 K 线、HH/HL/BMS 标签、Upper/Lower Range/Premium/Equilibrium/Discount 文本、右轴阈值或最新价；宽 930/1536 实测 `table.bottom ≤ price_rect.top`、`table.x ≥ legend_right`；与回放条共存：宽图回放上/表下，窄图（回放换行）表上/回放下，`pine_table_placements` 不重叠；底部表格（glossary 默认关闭）与 top_left 表回退主图内旧定位。② **配色同步程序本体**：`pine_harmonize_color()` 按语义映射（红/粉→`down`，橙/黄→`warning`，绿/青绿→`up`，青/蓝→`accent`，紫/品红→`accent`，中性灰→`muted`/`text_secondary`；保留 alpha）到标签文字、价位矩形填充、结构线、plotshape、bgcolor、矩形内文字、右轴阈值标签、表格文字/单元格；SMC 霓虹色→本体 up/down/accent/warning；右轴阈值 app 色（如 `#D94A4F`/`#199C61`/`#7B8797`），最新价仍 app accent `#1F6FD6`；T23 断言 labels/boxes/axis tags 颜色 ⊆ 本体色板 {up,down,accent,warning,muted,text,text_secondary}。③ **表格浅色卡片**：深色 `#131722/#363a45` 表格 → 浅色 `panel_alt` 卡片 + `border_light/border` 边框 + 圆角 4；彩色单元格（Trend/Positive 等）→ 本体 up/down + 白字；中性文本 → text/text_secondary。其余保留：无边框价位矩形（背景层在蜡烛下、低 alpha 略提亮）、K 线文本纯文字无框无底无箭头+1px 自适应细描边、轴阈值避让（≥18.5px/≤10/距最新价<20px 跳过/最新价优先）、回放同步、移除指标清空、`_paint_error` 空；T14/T21 非 SMC 图不受影响。**T23 21→23（新增：配色同步本体色板；SMC 表格移出主图到头部预留区且不压 `price_rect`/不叠图例）+既有 21 项全过；T23 23/23、T24 19/19、T25 18、T26 12/12（7.4s）；T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=833+10+23）；T1–T22 843 不变；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（仅 GUI 绘制；test_pine_full 29、test_pine_indicators 13 不变）；chart 165、studio 381、48 图不变；截图 lead 验证 `_pine_smc_window.png` 已更新，不加入 docs。**
- **第 2 轮补充（纯文字标签重叠避让 / 配色阈值微调）**：`pine_drawings._paint_labels` 对稠密行情（如 1500 根 15m）的纯文字标签采用**近期优先（倒序绘制）**；与已绘标签矩形（外扩 2px）重叠的旧标签**自动隐藏**，避免 HH/HL/BMS/CHoCH 等堆叠遮挡。**只影响绘制层**——引擎 drawings 数据（T23 断言的 23 项数量/文本）、悬停事件、导出、回放计算均不变；显式带底色的 label 药丸不走此避让（仍照旧绘制）。`pine_harmonize_color` 绿/青绿→`up` 的上界由 **h<0.47 调为 h<0.50**：SMC `#089981`（bullCol / Trend Positive 表格）→本体 **up 绿 `#199C61`**（不再 accent 蓝）；青/蓝（`#00E5FF` BMS、`#4dd0e1` 等）h≥0.50 仍→accent；其余映射不变（红/粉→down、橙黄→warning、紫/品红→accent、中性→muted/text_secondary）。**T23 仍 23/23（8.4s）、T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T1–T22 843、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、chart 165、studio 381、48 图、T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24 不变。** 源码版最终代码重启验证：OKX 实盘 + SMC Marks 预加载、表格在头部浅色卡片（Trend/Positive 绿）、无框价位区、纯文字标签避让后更干净、右轴红/绿/灰阈值，无 paint/traceback；截图 `_pine_smc_window.png` / `_source_smc_runtime.webp` 已更新（仅 lead 验证，不加入 docs 48 图）。
- **边界**：V5.5 已支持 `strategy()`、`request.security` 与 `map`；仍不支持 `import/export/library`、`method`、`matrix`、`linefill/polyline`、`plotcandle/plotbar`、文件/网络；**扩展路径不支持 `ta.supertrend`/元组解构**（旧子集路径支持；勿混用）；绘图仅 overlay 主图；plot 1–6 且标题唯一（完整路径不套旧 16 字符上限）；允许 0 plot 纯绘图；15s、bars≤20000、inputs≤200、name≤24；`pivothigh/pivotlow` 严格极值、`switch` 赋值 arm、块内非 var 历史、bgcolor 合并、UTC 时间等已知偏差见指南 §2.8；不保证与 TradingView 逐值一致；**自定义指标仅显示/研究，不参与策略/回测/下单**。
- **数字**：**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（此前 521 + `test_pine_full` **29**；`test_pine_indicators` 13、两文件合跑 42 passed/7.14s；`test_custom_indicator_v5`+`test_native_core` 54 passed；`tests/test_backtest.py` 17 passed）；**T23 23/23、T24 19/19、T25 18、T26 12/12**（约 7.1s）；**T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（T1–T21 833 + T22 10 + T23 23；**lead 完整回归 T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）/866，失败 0**）；T22 10、T21 32、T18 104、T11 44、T20 35、T16 62、T7 24；chart 165、studio 381、**48 图不变**；`verify_dist.py` SOURCE_REQUIRED_FILES 已加 `pine_full.py`、`pine_drawings.py`、`tests/test_pine_full.py`；源码版启动/窗口/风控入口/数据加载已由 lead 验证；截图仅 lead 验证（`_pine_smc_window.png` 1536×864、`_pine_smc_chart.png`、`_pine_smc_replay.png`），不加入 docs；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**（2026-12-28 最终重建（v5.2.1））。

## 29. v5.2.1（2026-12-28 最终重建；产品 1.0.0）：参考默认 / ⚙ 指标设置 / 独立设置窗口 / K线染色与颜色自定义

- **第 3 轮：参考默认开关 / 仪表盘 ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K线染色与颜色自定义**：
  - **参考默认**（新 `tradingflow/indicators/pine_presets.py`，`SMC_PRESET`/`smc_reference_defaults`，映射 SMC 53 输入）：旧 spec 没有 `input_values` → 评估时自动套预设；显式 `input_values` 尊重已保存值。**开**：Show HH/HL/LH/LL、Show BMS/CHoCH（原默认）、Show MBOS/iCHoCH、Show Order Blocks、Max Blocks=5、Show Equal Highs/Lows、Show Trading Range、Show Trend/Range Table；**关**：Show Premium/Discount/Equilibrium、Show FVG、Show HOD/LOD、Show HOW/LOW、Show Fractals、Show Glossary、Confirmed Swing Trend Background、Color Candles（应用级）；其它默认：Label Size=Small、Break Confirmation=Close、Mitigation=Close、Internal Period=5、Market Period=10、EQH/EQL 3/0.1、Table Top Right。与参考图（LuxAlgo SMC）差异：SMC 脚本无 Mode/Style/Color Candles/Strong·Weak High/Low/Internal vs Swing OB 双开关/双 Label Size/OB Filter/MTF；映射：Internal Structure→Show MBOS/iCHoCH、Swing Structure→HH/HL+BMS/CHoCH、Internal OB(5)→Show Order Blocks+Max Blocks 5（脚本单一 OB 开关/swing 突破来源）、EQH/EQL→Show Equal Highs/Lows、PD→Show Premium/Discount/Equilibrium（参考默认关）、FVG→Show FVG（关）、MTF→HOD/HOW（关）、Swings→Fractals（关）、Color Candles→应用级实体染色（关）、Strong/Weak→Show Trading Range 近似保留开。
  - **新默认统计**（`_smc_bars` 预设）：420 bars **0.59s** → labels **29**/boxes **6**/lines **13**/tables 1/plotshapes 2（series 全 false）/bgcolor 420（全 None）；600 bars **0.80s** → **41/6/17/1/2/600**；全可视化（预设+FVG+HOD+HOW+Fractals+Glossary+PD）420 bars **0.65s** → **36/13/18/2（bg=420）/2**。默认标签 HH/HL/BMS/MBOS/EQH/EQL/Upper/Lower Range；默认 boxes 5×Demand OB + Range；默认无 PD/FVG 等；旧 29/4/11、41/4/15、36/11/18 均为旧默认，已替换。`normalize_full` 保留输入 **group/tooltip/inline**（SMC 9 组：Market Structure (Swing)、Internal Structure (Minor)、Current Trading Range、Order Blocks、Imbalance、Liquidity、Session Levels、Fractals、Dashboard；`inputs[0].group` 等）与 **input_values**（53 长度/类型校验）、**color_candles**；metadata 精确断言更新（`test_pine_full` 仍 29 项）。
  - **仪表盘「⚙ 指标设置」→ 独立设置窗**：`chart.py` 新 `customIndicatorsChanged`；`_sync_pine_settings_buttons()` 在头部 top_right 表格左侧建 app 风格 QPushButton「⚙ 指标设置」（`objectName=pineIndicatorSettingsBtn`；tooltip；随窗口/启用状态同步；`_kline_layout()["pine_table_buttons"]`；不压表格/轴）；点击 `_open_pine_indicator_settings(spec_index)` → **`PineIndicatorSettingsDialog`**（新 `tradingflow/native/pine_indicator_settings.py`，约 700 行；顶层 QDialog/`Qt.Window`/**非模态**、`isWindow=True`，标题“指标设置 — SMC Marks”，可与图表同看）。三标签：**输入**（53 项按 9 组卡片；bool CheckBox、int SpinBox、float DoubleSpinBox、string ComboBox/QLineEdit、color ColorControl 色块+`#HEX · alpha%`+↺；tooltip=标题+脚本 tooltip+默认/覆盖；初值=参考默认；颜色默认显示本体映射色如 Bullish `#199C61`/Bearish `#D94A4F`/BMS `#1F6FD6`/HH·HL `#BE7A12`）；**样式**（K线背景染色 Confirmed Swing Trend Background、K线实体染色 Color Candles·应用级、Bullish/Bearish Trend 色+透明度、其他 20 项颜色按组、↺ 单色恢复主题默认；说明 SMC 无 barcolor、TradingFlow 应用级染色）；**可见范围**（enabled 开关、engine/53 输入/绘图对象 kinds/回放裁剪/配色说明/K线实体染色说明；关闭→应用后整条不绘制、⚙ 按钮隐藏；重开恢复）。底部：恢复默认设置（参考预设+默认颜色+enabled=true）、取消、应用（保持开、实时联动）、确定（保存并关闭）；错误不丢输入；Apply → `bridge.update_ui({"chart":{"custom_indicators":...}})` → chart.apply_ui_config → changed/applied/`chart.customIndicatorsChanged`；主窗连接同步。持久化：每次应用写回 `inputs`（含 group/tooltip）、`input_values`（53，含 preset 覆盖）、`color_candles`（true 时）、`enabled`；关闭重开回显（K线染色✓/背景✓/PD✓/Bullish `#7C3AED`/Premium `#A855F733`）；取消不改已保存/已应用。`QColorDialog`（ShowAlphaChannel|DontUseNativeDialog）；**8 位 hex 按 Pine #RRGGBBAA**（非 Qt #AARRGGBB）；**自定义颜色原样显示、绕过本体主题映射**（`custom_colors` 传入 `pine_harmonize_color`；默认色仍映射本体色板），应用于 labels/boxes/lines/plotshapes/bgcolor/box text/右轴阈值/表格单元格，alpha 保留；↺ 单色恢复主题默认、恢复默认设置清空全部自定义覆盖。
  - **K 线染色自定义**：SMC 源码无 `barcolor`/Color Candles，只有 `Confirmed Swing Trend Background`（`bgcolor`；颜色 Bullish/Bearish Trend）→ “K线背景染色”，在输入/样式页改，默认关；TradingFlow 新增**应用级 K线实体染色 Color Candles**（默认关，`chart._pine_candle_tints` 逐 bar 给实体+影线着色；只开实体未开背景时内部临时算 trendBg 但抑制背景层；两者都开=背景+实体都染色；回放按进度裁剪；不改 Pine 源码）。实测 Bullish `#7C3AED`/Bearish `#0EA5E9`/Premium `#A855F733`、PD 开、Color Candles+背景开→蜡烛紫/蓝、背景淡紫、Premium 框/文字/阈值 `#A855F7`；重置默认后还原（蜡烛回涨跌色、背景清空、PD 关闭、OB/EQ/内部结构仍在）。
  - **右轴阈值再优化**：`pine_axis_levels` 优先级加入**区域跨度（大区域优先）**；`_paint_pine_axis_tags` 先选 `custom_colors` 对应阈值（**自定义颜色阈值最高优先**），再非文字大区域（Range/PD/Equilibrium）→ OB/FVG 文字阈值；**同色最多 3 个**、间距 **18.0px**、最多 10、距最新价 <20px 跳过、最新价优先；**自定义颜色阈值优先展示；右轴阈值仍自动避让，个别阈值会被跳过（数据相关，非功能错误）**；默认右轴灰/红/绿；自定义 Premium `#A855F7` 阈值优先展示。
  - **测试/文件**：**T24 19/19（约 12s）**（参考默认实际 artifacts/有效输入、⚙按钮位置/可见/不压表、点击独立非模态窗/三标签、输入页 53/9 组/tooltip/初值/22 颜色、默认主题色、样式默认关、自定义应用+持久化+重算、蜡烛逐 bar 染色、自定义色绕过映射（bgcolor/表格 Trend/PD/右轴 `#A855F7`）、背景+PD+无异常、可见范围、enabled 关→不绘制/按钮隐藏→开恢复、重开回显、恢复默认（清自定义/PD 关/OB·EQ·内部结构在/染色关）、取消不改、无异常）；**T23 23/23、T14 33/33、T21 32/32 复跑**；**T1–T23 866、T1–T22 843、T1–T24 885（=866+19；lead 完整回归 885/885，失败 0）**；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（29+13+48=**90 passed / 13.39s**）；chart 165、studio 381、**48 图**；新增 `pine_presets.py`、`pine_indicator_settings.py`，`verify_dist.py` SOURCE_REQUIRED 已加；`pine_full.py`/`chart.py`/`main_window.py`/`pine_drawings.py`/tests 更新。源码版重启验证：旧 SMC spec（无 input_values）自动套参考默认；窗口/表格/按钮/独立窗（802×1064、三标签）真实打开；真机截图 `_source_smc_defaults.webp`、`_source_settings_inputs/style/visibility.webp`；T24 截图 `_pine_settings_*`、`_pine_smc_defaults.png`、`_pine_smc_candle_colors.png` 等——**仅 lead 验证，不加入 48 图**。

## 30. v5.2.1（2026-12-28 最终重建；产品 1.0.0）：性能 120fps / 回放进度条 / K 线高度最小 10%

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

## 31. v5.2（第 2 次最终重建；第 9 轮）：每次下单仓位 / 最大可用仓位% / API 订单模式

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

## 32. v5.2.1（2026-12-28 最终重建）：性能 / 画质 / CSV 缓存 + GPU 尝试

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

## 33. V5.2.1 优化计划实施模块补记（代码完成，未打包）

> 产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**代码完成、自动化回归中、未打包，最终打包等待指令**。`release/` 旧签名产物/旧发布说明未改；**48 图不变**。

### 33.1 `native/bridge.py` 异步任务生命周期

- `run_async(fn, on_ok=None, on_error=None, on_done=None, *, owner=None)` 的 `_TaskSignals` 不再以 Qt parent 绑定 owner；模块级 `_TASKS/_PENDING` 注册表持有 signals。
- owner 使用 `weakref.ref` + `QObject.destroyed`；销毁立即摘除 pending 并抑制运行中任务的 UI 回调。
- `pending_async_count()` 返回仍可能回调 UI 的任务数；`shutdown_async(*, timeout_ms=0)` 取消回调/清 pending，可 `waitForDone(timeout_ms)` 有限等待；主窗口 shutdown 调用。

### 33.2 `live/engine.py` 与 `services/controller.py`

- `set_mode("live")` 同模式幂等；重建前 stop/join 旧引擎，失败不留孤儿。
- 异步平仓 pending context 按终态最终累计 `filled_qty` 幂等结算一次；部分成交只更新上下文，撤单终态也结算。
- `circuit_breaker_enabled=false` 时 `MAX_DRAWDOWN` 不熔断；正冷却到期且权益高于熔断触发权益后惰性自动解除，重置峰值/连亏/订单窗口；`0` 仅手动。
- 内存 cache key 加入 `all_history`；live bars 与 `ok_seq` 同锁读取；`_live_tail_target` 受 `max_bars/live_tail_bars`；cold full save 失败保留 hot；flush 缺 full 调 `ensure_full_from_live`；flush 失败不清 `since_flush`。
- payload/get_klines 透传 `offline/stale/cache_age_ms/last_ok_ms`；离线缓存 `source="okx_cache"`；回测 `DataSourceError` 统一映射。

### 33.3 `klines_cache.py` 完整性与只读 API

- per-key `RLock`（弱引用 + 4096 软上限）供 full 读改写/live flush 共用。
- CSV/meta 不一致 → `history_complete=false` + `.meta.evidence.json`（最多 4）；仅完全匹配 backup/legacy 才恢复 `hc=true`；hot/full 按 `TF_MS` 检查内部连续。
- `load(..., persist=False)`、`load_tail(..., persist=False)` 只读解析，不修复 meta、不迁移/删除旧 JSON；`load_full_live_view` 纯内存合并、永不写盘。
- save 前校验非空/覆盖目标/末根不倒退/连续；空/不足 fetch 不刷新 `last_sync_ms/hc`；`max_bars` 统一；旧 JSON 迁移成功后删除；锁/告警/live maps 有界。
- 返回状态字段：`offline/stale/cache_age_ms/last_ok_ms/last_sync_ms`。

### 33.4 `adapters/okx.py` / `okx_ws.py`

- `network_transport` 默认：`enabled=true`、`route_mode="auto"`、`request_deadline_sec=1.8`、`route_race_timeout_sec=0.45`、`proxy_probe_budget_sec=0.45`、`proxy_refresh_sec=60`、`dns_cache_sec=300`、`force_ipv4=true`、`stale_get_retries=1`、`connect_parallel=true`、`time_sync_samples=3`、`time_sync_interval_sec=600`、`time_offset_threshold_ms=30000`、`ws_dynamic_subscriptions=true`、`rate_limit_enabled=true`。
- auto 路由健康竞速/60s 刷新/故障切换；本地代理并行探测总预算 0.45s；共享 `SSLContext`；DNS 缓存 + deadline；默认 IPv4；`TCP_NODELAY`；GET 陈旧重试共享预算；POST 单次；public/private 统一令牌桶；并行 connect；warmup 超时回收；时间中点 + 多样本中位数。
- `health.network` 返回 `route/source/direct/sample_count/p50_ms/p95_ms/last/transport/adapter/rate_limit`；transport 样本含 `dns_ms/connect_ms/tls_ms/ttfb_ms/total_ms`。
- 回退：`transport_optimizations:false` 或 `network_transport.enabled:false`；`route_mode:"legacy"`；显式 proxy URL 严格代理，只有 `auto` 才竞速。公共 WS 复用 REST direct/proxy 路由、REST 兜底、动态 subscribe/unsubscribe。
- **真实网络未达标**：OKX `public/time` 5/5 均 1.8s 超时，P50 1807.913ms/P95 1815.945ms，HTTP code 全 null；`connect_ms≈1799.983ms`，DNS 8.763ms→`169.254.0.2`，TCP443 2002.24ms 超时；auto 仅 direct。**P50≤200/P95≤400 未达标**；先排查 TUN/VPN/路由/DNS，不能放大 deadline。loopback P50 0.298ms/P95 0.525ms。

### 33.5 `native/chart.py` / `pine_worker.py`

- 离线/陈旧徽标“离线缓存/数据延迟”；`last_ok_ms` 按 epoch、`cache_age_ms` 按年龄，缺省阈值 `max(5s,3×TF)`，旧 payload 兼容。
- Pine 子进程 spawn 后立即登记，25ms `QTimer` 非阻塞握手，超时 12s→3s；失败 terminate+join 并回退线程池。
- `_fm` 缓存与表格几何按 drawing/theme 缓存：96 单元格 1.3831ms→0.0595ms（23.24×）；删除只写不读 `_drag_moved`、无效 try/finally/pass；提取 `_indicator_context_sig`。

### 33.6 验证

- **官方 API 对照 / 区域域名**：`api_region=global|us|eea`；美国/澳大利亚 `us.okx.com` / `wsus.okx.com`（demo `wsuspap.okx.com`），欧盟 `eea.okx.com` / `wseea.okx.com`（demo `wseeapap.okx.com`），global 保持 `openapi.okx.com` / `ws.okx.com` / `wspap.okx.com`。显式 REST/WS 覆盖优先，非法 region 联网前 `INVALID_CONFIG`；`okx_source` 支持 `api_region/region_endpoints/network_transport` 覆盖，`health`/`_public_env` 返回对应端点。WS 8443 公网 2026-10-31、Colo 2026-11-16 下线，所有区域统一 443，旧 `:8443` 自动规范化；REST 时间戳 UTC ISO8601 毫秒、`recv_window_ms=30000` 对应官方 30 秒，对时失败不阻断私有请求；Key 权限/IP/闲置删除由 OKX 账户侧管理。官方 6 组端点/443 规范化/覆盖/非法 region 测试通过，network **112 passed**；区域域名/443 不能替代路由修复。
- **时钟补偿对齐**：新增 `OkxExchange.align_api_clock(samples=3, force=True)`；每样本记录发送/接收本地时间，以 `(sent+received)/2` 中点估算服务器偏移，多样本中位数 + MAD 抖动 + RTT；返回 `ok/samples/offset_ms/jitter_ms/rtt_ms/last_ok_ms/last_error`。仅至少一个有效 `public/time` 样本才更新 `_time_synced_at`，失败不冒充已对齐；`_maybe_sync_time` 复用该方法，connect 失败即抛，后台刷新失败保留旧偏移。`recv_window_ms` 强制上限 30000ms，`OK-ACCESS-TIMESTAMP` 继续 UTC ISO8601 毫秒；`health.time_sync` 增加对齐质量与 `recv_window_ms`。新增 3 项测试（偏移 1234ms 对齐、失败不标记 synced、60s 配置收敛 30s），相关 4 项通过（含 connect 网络失败不重复对时请求）。直连复测（deadline=1.2s、2 样本）：global/us/eea 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；阻塞在获得服务器时钟响应之前（TCP/路由不可达），不是时钟补偿算法问题。
- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- pytest **669 passed / 109.58s（0 失败）**；network 112；缓存+回测 114；UI native 15；T14/T21/T23/T24/T25 125/125；T23/T24/T25 复核 60/60；区域/时钟改动前完整 T1–T26 915/915；改动后相关 T4/T15/T21/T23/T24/T25/T26 183/183，0 失败。真实下单/私有交易、set-leverage、安装/卸载仍未验收。

## 34. 策略工坊 v5.3 模块/API 补记（代码/测试/解耦完成，未打包）

> 产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

### 34.1 新增模块

| 模块 | 职责 |
|---|---|
| `tradingflow/contracts/strategy.py` | 参数契约、错误码、search_space 校验、单位与 `save_result` 严格 bool |
| `tradingflow/services/strategy_service.py` | 寻优/前向/组合/回放编排，controller 薄 wrapper |
| `tradingflow/services/strategy_ai.py` | AI 自动对照、context 锁定、候选排序、多轮单调 best |
| `tradingflow/backtest/replay_events.py` | 事件校验/归一化/聚合/订单流统计与溢出检查 |
| `tradingflow/backtest/portfolio_metrics.py` | 组合腿校验、权重归一化、曲线对齐与指标 |
| `tradingflow/native/strategy_search.py` | 因子编辑器/策略实验室共用 search_space 展开与校验 |
| `tradingflow/native/ai_errors.py` | 跨视图 AI 错误、脱敏与报告展示 helper |

### 34.2 Bridge / API

- Bridge：`optimize_strategy`、`forward_validate_strategy`、`run_portfolio_backtest`、`run_event_replay`、`ai_auto_optimize_strategy`。
- HTTP：`POST /api/strategy/optimize`、`forward`、`portfolio`、`replay`、`ai-auto`（路由表见 §9）。
- `save_result` 默认 `false`；只有显式 `true` 才保存。组合 UI 去重并导出 `tradingflow.strategy_portfolio.v1` JSON，以 canonical JSON SHA256 绑定 payload/result；腿变更后保存按钮失效，必须重跑。

### 34.3 正确性/安全

- 非回环 API 默认拒绝；远程需 `allow_remote=true` + Bearer token；除 health 外鉴权。
- Pine capability token 握手 + seq→request 映射/deferred 队列/乱序排空/逐请求超时。
- AI best 单调、context 锁定；真实事件不足禁止静默合成；ratio→pct；normalized events 与 fills event_index 对齐。
- optimizer 最多保留 top5 完整 result；零基准 `robust=null`；orderflow `NUMERIC_OVERFLOW`；组合腿去重。

### 34.4 验证/性能

- 最终全量 **pytest 906 passed / 125.38s，0 失败**；策略 204、回测兼容 41、UI helper/native+AI 127、安全/Pine 150。
- 性能无实质回退：回测 -0.4~-5.1%、寻优 -1.0%、组合持平、回放 -0.5%、hover -3.4%、pan -3.5%；import 部分 +1.6~6.8%（绝对 2–12ms）。
- 报告：`reports/v5.3-decoupling/code-review.md`、`baseline.md`、`comparison.md`；补丁：`patches/strategy-lab-v5.3/`（解耦后 39 文件快照，`apply_patch.ps1`）。

## 35. TradingFlow V5.5 模块/资源补记（未打包）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](../reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> 产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录仍为 `E:\Workcore\polaris-quant`。

### 35.1 命名与资源

- 包目录 `tradingflow/`，导入前缀 `tradingflow`，环境前缀 `TRADINGFLOW`；AppId/exe/配置目录/脚本/打包文件/文档同步改名。
- 新数据目录 `%LOCALAPPDATA%\TradingFlow`；`TRADINGFLOW_DATA_DIR`/`TRADINGFLOW_PORTABLE` 优先，旧 `POLARIS_DATA_DIR`/`POLARIS_PORTABLE` 与 `%LOCALAPPDATA%\PolarisQuant` 仅兼容回退。
- Logo：`assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`；`scripts/make_icon.py` 可复现。

### 35.2 Pine V5.5 模块

| 模块 | 职责 |
|---|---|
| `tradingflow/indicators/pine_stdlib.py` | 273 项标准库覆盖清单（full 117/partial 117/unsupported 39）与明确错误契约 |
| `tradingflow/indicators/pine_strategy.py` | strategy 离线 bar 撮合、订单/部分平仓、佣金/滑点、pyramiding/default_qty、权益/交易/指标/RiskManager |
| `tradingflow/indicators/pine_engine.py` / `pine_full.py` | request.security 多 symbol/HTF/LTF/lookahead/gaps、动态 input、tuple/map、数组动态下标、函数 return |

- **不是 TradingView 全量 Pine**；完整清单/样例/边界见 [pine-compatibility.md](../reports/v5.5/pine-compatibility.md)。

### 35.3 绘图/多图/响应式

- 绘图工具、JSON 持久化、用户+4 内置模板、多品种 overlay；1/2/4 图、独立 symbol/tf、时间/十字光标/指标同步、detach 跨屏、隐藏格停轮询。
- watchlist 默认 220、范围 200–204；响应式覆盖 1366×768/1536×864/1920×1080/1180×720 与 DPR1.0/1.25/1.5，横纵滚动 + 固定 footer。

### 35.4 验证

- 第二轮源码解耦后全量 **pytest 1,276 passed / 155.06s，0 失败**（拆分前 983；新增 15 个拆分测试文件 293 项）；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；V5.5 功能阶段为 Pine 199、绘图/网格/生命周期 132、响应式 69，此前 T1–T26 915/915。
- 未来产物使用 TradingFlow 命名；当前未打包，旧 release 哈希不适用于未来新产物。

### 35.5 源码解耦（第二轮，2026-12-29）模块清单

> 本节为第二轮源码解耦后的最新模块口径；前文 983 passed 为拆分前功能阶段记录。版本仍 **v5.5**，未打包；`release/` 不变；本轮未重新生成源码 ZIP；48 图不变。完整报告：[decoupling-round2.md](../reports/v5.5/decoupling-round2.md)。

- **总体**：16 个核心文件 **62,979 → 37,575 行**（-25,404，-40.3%）；新增 **34 个功能模块**（约 27,052 行，含 docstring/类型/回导）；`tradingflow/` Python 文件 **97 → 131**；总代码行数约 100.3k → 101.9k（+1.6%）。原模块保留公共入口并回导旧名字、`__all__` 不变。

#### 35.5.1 核心文件拆分前后

| 原模块 | 拆分前 | 拆分后 | 新模块合计 | 变化 |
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

#### 35.5.2 新增功能模块（34 个）

> 路径均在 `tradingflow/` 下；行数含 docstring/类型/回导。

| 新模块 | 行数 | 职责 |
|---|---:|---|
| `native/chart_math.py` | 895 | 图表纯数值/格式化/时间/指标序列（无 Qt 依赖） |
| `native/chart_drawing_mixin.py` | 1,097 | 绘图/叠加子系统 mixin（50 个方法） |
| `native/studio_helpers.py` | 578 | 策略工坊常量、纯 helper、ElidedLabel/JsonCodeEdit |
| `native/factor_edit_dialog.py` | 1,777 | 因子编辑器对话框 |
| `native/studio_cards.py` | 1,118 | SchemeCard/FactorCard/ConditionRow/SignalGroupCard 等卡片 |
| `indicators/pine_parser.py` | 2,891 | Pine 完整版词法/语法/类型分析 |
| `indicators/pine_runtime.py` | 3,144 | Pine 完整版运行时、TA、绘图对象 |
| `native/backtest_view_helpers.py` | 607 | 回测时间/来源/指标/格式化 helper |
| `native/backtest_equity_curve.py` | 867 | 权益曲线自绘控件 |
| `native/backtest_ai_dialogs.py` | 732 | 回测 AI 分析对话框 |
| `adapters/okx_transport.py` | 1,497 | 端点/签名/代理/指标/令牌桶/HTTP 传输 |
| `services/controller_klines.py` | 845 | K 线缓存、实时刷新、加载（mixin） |
| `services/controller_market.py` | 402 | 行情/标的/盘口/逐笔/缩略图/收藏（mixin） |
| `services/controller_helpers.py` | 69 | 回测区间与数据源纯 helper |
| `native/dialog_common.py` | 263 | 对话框公共样式/头部/通知/Confirm |
| `native/settings_dialog.py` | 1,877 | 设置对话框（8 页） |
| `native/chart_toolbar.py` | 55 | 图表工具栏控件 |
| `native/main_window_chrome.py` | 365 | 顶栏/底栏/工具栏构建（mixin） |
| `native/main_window_popouts.py` | 456 | 独立窗口/全屏/弹窗管理（mixin） |
| `native/leverage_popup.py` | 381 | 杠杆设置弹层 |
| `native/order_panel_helpers.py` | 80 | 下单面板纯 helper |
| `live/engine_helpers.py` | 78 | 实盘错误映射/ID/数值 helper |
| `live/engine_orders.py` | 392 | 实盘杠杆领域 mixin（订单核心未动） |
| `native/studio_graph_widgets.py` | 399 | 图形节点/画布/关系弹层 |
| `native/studio_graph_helpers.py` | 97 | 图形 helper/常量 |
| `native/strategy_lab_panel.py` | 1,442 | 策略实验室面板（四标签） |
| `native/strategy_lab_helpers.py` | 292 | 实验室纯 helper |
| `native/ai_indicator_helpers.py` | 160 | AI 自定义指标校验/转换 helper |
| `indicators/pine_engine_parser.py` | 1,030 | 核心 Pine 解析器/分析器 |
| `services/ai_studio_helpers.py` | 1,341 | AI 提示、解析、演示、校验 helper |
| `services/ai_studio_prompts.py` | 127 | AI 系统提示词 |
| `native/dock_strategy_page.py` | 619 | 底部 Dock 策略页 |
| `native/dock_depth_page.py` | 701 | 深度页及行控件 |
| `native/dock_logs_page.py` | 378 | 日志页及行控件 |

#### 35.5.3 依赖方向、兼容性与风险

- **依赖方向**：`chart.py → chart_math.py / chart_drawing_mixin.py`（chart_math 纯数值；chart_drawing_mixin 为绘图/叠加 mixin，50 个方法，均不反向 import chart）；`controller.py → controller_klines.py / controller_market.py`（mixin，新模块不 import controller）；`main_window.py → main_window_chrome.py / main_window_popouts.py`（mixin）+ `chart_toolbar.py`；`live/engine.py → live/engine_orders.py`（杠杆 mixin）+ `engine_helpers.py`；`studio.py → studio_helpers.py / studio_cards.py / factor_edit_dialog.py`；`strategy_lab.py → strategy_lab_panel.py / strategy_lab_helpers.py`；`pine_full.py → pine_parser.py → pine_runtime.py`（parser 不依赖 runtime/full）；`pine_engine.py → pine_engine_parser.py`；`ai_studio.py → ai_studio_helpers.py / ai_studio_prompts.py`；`dialogs.py → dialog_common.py / settings_dialog.py`；`backtest_view.py → backtest_view_helpers.py / backtest_equity_curve.py / backtest_ai_dialogs.py`；`dock_tabs.py →` 三个页面模块；`okx.py → okx_transport.py`。所有新模块均经 AST 与独立子进程测试确认**不反向 import 原父模块**，无循环依赖。
- **回导兼容**：原模块显式回导所有被移动的公开/私有名字，`from ... import X` 旧路径保持不变，`__all__` 保持原样。
- **Mixin 兼容**：`AppController`、`MainWindow`、`LiveEngine` 通过继承 mixin 获得方法，类名/构造签名/public 方法不变；状态仍在原 `__init__` 初始化。
- **monkeypatch 兼容**：`okx` 模块级 `__setattr__` 将传输层名字写入同步到 `okx_transport`，兼容对 `okx._env_proxy` 等补丁；`ai_studio` 同理同步 helper/prompt 名字，兼容 `ai_studio._post_chat` 补丁，`_ISSUED_IDS` 为同一 set 对象。
- **延迟注入/死代码**：`strategy_lab.py` 末尾向 `strategy_lab_panel` 注入 `AIAutoOptimizeDialog`，避免面板反向 import 对话框模块；`controller.py` 删除被后定义覆盖且全仓无调用的重复无参 `_live_state()` 死方法，保留生效的 `_live_state(key)`。
- **风险**：被移动类/函数 `__module__` 指向新模块（仓库内无依赖旧模块字符串的逻辑）；被移动函数内部从新模块全局解析依赖，其它模块现有测试未发现对已移动 helper 的模块级重绑定；`chart.py`（约 8.8k，绘图已拆出 50 个方法）、`studio.py`（约 4.9k）、`okx.py`（约 3.1k）仍较大；`live/engine.py` 仅保守拆杠杆/纯 helper，订单、平仓、风控、结算、策略循环未改；无 git 仓库，使用 `.tools/v55_5_pre_decouple` 快照与 AST 对比校验。

#### 35.5.4 验证

- `compileall tradingflow` 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 **293 项**；14 个重构模块独立子进程 import 全部 rc=0；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；`scripts/verify_dist.py` 必检清单已补 34 个新模块与 15 个新测试。
- 未来产物使用 TradingFlow 命名；当前未打包，旧 release 哈希不适用于未来新产物。

- **附带修复**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。
