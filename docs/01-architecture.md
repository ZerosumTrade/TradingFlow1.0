# 01 · 架构设计

> **当前源码迭代（2026-12-29）**：产品版本 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 架构补记见 §19（含第二轮源码解耦 §19.5）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本 **1.0.0**，发行基线 **v5.2.1**；**策略工坊 v5.3 代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**。不打包、不运行程序，最终打包等待指令；架构补记见 §18。

> 适用版本：TradingFlow · 交易终端 1.0.0（**原生改版重建**；版本号仍为 1.0.0，以 `tradingflow/version.py` 为准）。
> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**，**不打包、不运行程序，最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；旧“最终重建/已发布”为历史基线，本轮架构补记见 §17。
> 本文描述程序“实际如何组织与运行”。扩展接口的逐字段说明见 [03-extension-interfaces.md](03-extension-interfaces.md)，模块清单见 [02-modules.md](02-modules.md)，界面操作见 [04-ui-guide.md](04-ui-guide.md)。

> **验证边界**：OKX **公共只读行情已通过真实公共接口实测**（2,135 目录、SPOT/SWAP/FUTURES 行情/盘口/逐笔）；但**真实 live 只读已实测（v3.2，未下单）；真实下单/私有交易未验收**——签名/请求构造/demo 头/映射/张数换算/错误码等私有链路仍只有离线测试与 loopback mock。**AI 真实模型已验证部分路径（v4.1）**：用户自配模型成功生成 AI 自定义指标（SMC 结构区块）与回测 AI 分析；lead 自配服务生成 formula 因子 `量价动量比` 并通过引擎校验/计算；AI 优化实模已实测通过，输出质量因模型而异；真实 set-leverage 未执行。安装/卸载在本环境受 HKCU 权限限制未完成验收。所有回测/模拟结果不代表未来收益；请先读 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)。

## 1. 定位与设计原则

TradingFlow 是一个**本地运行、单进程、原生桌面界面**的量化研究与受控交易终端：

- **原生桌面**：PySide6（Qt Widgets）+ QPainter 自绘图表；独立 `TradingFlow.exe`，不依赖 Chrome/Edge 或任何浏览器，不加载网页、网络字体、CDN 或静态前端资源。
- **研究优先**：回测只读取行情数据源，绝不触碰交易账户；默认 `synthetic` 合成行情 + `paper` 模拟交易所。
- **安全默认**：启动时实盘总开关（armed）与自动交易（auto）恒为关闭；真实资金需要“确认短语 + 环境变量闸门”双重确认；切到回测模式会停止实盘引擎、解除武装、关闭 auto，并禁止下单。
- **本地优先**：原生窗口不监听任何 HTTP 端口；只有显式 `--no-open` / `--api` 才启动本地自动化 API（供测试/脚本），数据与日志留在本机数据目录。
- **凭证隔离**：真实 API 凭证只来自环境变量（优先）或 `<data_dir>/config/secrets.local.json`（设置→交易所 API 保存 `okx_demo`/`okx_live`）；AI key 只来自 `TRADINGFLOW_AI_API_KEY` 或 `<data_dir>/config/ai.local.json`；模板、发行包/源码包、日志、API 响应均不含密钥。
- **可验证**：内置指标与回测严格因果（不使用未来数据）；外部指标通过独立进程或 HTTP 协议接入；方案与回测结果落盘可复查。
- **可扩展**：交易所适配器、K 线数据源、外部指标均为插件式，可热加载（详见 03）。
- **无隐藏依赖**：服务端/引擎以 Python 标准库为主；`PySide6` 是原生 UI 依赖；`websockets` 仅用于 OKX 公共 WebSocket 的可选增强（缺失自动降级 REST）。

> **重要边界**：OKX 公共只读行情已实测；**真实 live 只读已实测（v3.2，未下单）；真实下单/私有交易未验收**；Paper / 合成行情 / 回测均只用于演示与教学。详见 05 与风险提示。

## 2. 进程与部署视图

一个 `TradingFlow.exe`（或源码 `main.py`）承载全部功能：**原生 UI + 桥接层 + 服务/引擎 + 存储**都在同一进程内。默认不启动 HTTP 服务；`--no-open` / `--api` 时才单独运行 API 自动化模式（无窗口）。

```mermaid
flowchart TB
    subgraph APP["TradingFlow.exe（单进程）"]
        subgraph UI["Qt 主线程 —— 原生界面"]
            MW["MainWindow<br/>顶栏 / 自选 / 主图 / 下单 / 底部 Dock"]
            CH["MarketChart（K线 / 深度图）<br/>EquityCurve（回测权益）<br/>QPainter 自绘"]
            PAN["Watchlist · OrderPanel · DockTabs<br/>FactorStudioDialog · BacktestTab · Dialogs"]
        end
        BR["NativeBridge<br/>同进程直调 AppController"]
        POOL["QThreadPool + QTimer<br/>后台任务 / 轮询 / in-flight 守卫"]
        CT["AppController<br/>模式 / 安全闸门 / 快照 / 方案 / 回测 / 日志"]
        LE["LiveEngine 守护线程<br/>tradingflow-market / strategy / protective"]
        BE["BacktestEngine"]
        FE["FactorEngine + IndicatorService"]
        RM["RiskManager"]
        DS["KlineDataSource 注册表<br/>synthetic / jsonfile / sqlite / http / 插件"]
        EX["ExchangeAdapter 注册表<br/>paper / okx / 插件"]
        FS[("数据目录<br/>config · schemes · logs · factor_library · plugins · exports")]
    end
    subgraph OPT["仅 --no-open / --api 自动化模式（可选，非产品 UI）"]
        API["ThreadingHTTPServer<br/>127.0.0.1:8765 /api/*"]
    end
    EXT1["OKX API v5（仅 adapter=okx 时）"]
    EXT2["外部指标<br/>python worker / command / HTTP"]
    EXT3["远程行情<br/>仅 active=http 等配置时"]

    MW --> CH
    MW --> PAN
    MW --> BR
    PAN --> BR
    BR --> POOL
    POOL -->|"run_async 工作线程"| CT
    BR -->|"快速同步调用"| CT
    CT --> LE
    CT --> BE
    LE --> EX
    LE --> FE
    LE --> RM
    BE --> DS
    BE --> FE
    BE --> RM
    FE --> EXT2
    DS --> EXT3
    EX --> EXT1
    CT --> FS
    LE --> FS
    BE --> FS
    API -.->|"同一 AppController 公开方法"| CT
    API -.-> FS
```

### 2.1 启动序列

1. `main.py` **最先**识别 `--indicator-worker SCRIPT`：若存在，只导入 `tradingflow.indicators.worker` 运行 JSONL 工作进程并退出，不加载应用/配置/界面/HTTP（保证 `stdout` 只有协议数据）。
2. 正常启动进入 `tradingflow.app.main(argv)`：解析 `--host --port --no-open --api --data-dir --portable --debug --version`。
3. `resolve_paths()` 解析资源根、程序目录与数据目录；`bootstrap_runtime()` 创建数据目录结构，并把随包 `config/` 模板**只补缺、不覆盖**地复制到 `<data_dir>/config/`。
4. 构造 `ConfigStore`（按 mtime 热重载）与 `StructuredLogger`（JSONL 日志、按大小轮转）；构造 `AppController`。
5. `AppController.start()`：若当前为 `live` 模式则创建并启动 `LiveEngine`（默认 Paper 适配器）；随后按 `app.auto_run_first_backtest` 在启动阶段运行一次 seed 回测（当前方案没有结果时；**同步执行**，可能让窗口出现延迟数秒；失败只记日志，不阻塞后续启动）。
6. 若 `--no-open` / `--api`：进入无界面 API 模式，绑定本地端口（默认 `127.0.0.1:8765`；占用时自动尝试后续端口，最多 10 个），打印 `TRADINGFLOW_URL=...`，阻塞直到 `Ctrl+C` 或 `POST /api/shutdown`。
7. 否则进入原生界面：`QApplication` → `apply_app_theme(app, ui)` 应用 MT5 Light 主题 → `NativeBridge(controller)` → `MainWindow(bridge)` → `window.show()` → `app.exec()`。
8. 窗口关闭：`window.shutdown()` → `controller.shutdown()` → 停止 `LiveEngine`、关闭适配器/线程，进程退出。顶层未捕获异常在无控制台的冻结版中写入 `<data_dir>/logs/fatal.log` 并弹出 MessageBox（源码模式只写 stderr）。

> 首次启动会“播种” `config/`（含 `schemes/`）；之后升级程序不覆盖用户已有配置。模板来源是随包资源（安装目录 `_internal/config` / 安装包外的 `config_template/`；绿色版随程序目录），可用 `--data-dir`、`--portable` 或环境变量 `TRADINGFLOW_DATA_DIR` 调整数据位置（详见 §8）。

### 2.2 运行形态：原生界面、自动化 API、交易模式

**两个维度要分开看，避免混淆：**

| 维度 | 取值 | 含义 |
|---|---|---|
| 界面形态 | 原生窗口（默认） | PySide6 单进程窗口；**不监听 HTTP**，不依赖浏览器 |
| 界面形态 | `--no-open` / `--api`（无界面自动化） | 不建窗口；仅启动本地 `/api/*` 供脚本/测试/外部集成（**不是产品 UI**），根路径只返回 API-only JSON 说明，无静态网页 |
| 交易模式 | `live`（默认） | “实盘模式”统称：启动 `LiveEngine` + `ExchangeAdapter`；出厂适配器为 **Paper**（不触真实资金），`environment=demo` 时为 OKX 模拟盘，`environment=live` 且通过闸门才是真实资金 |
| 交易模式 | `backtest` | 只做历史/合成数据回测与图表查看（`BacktestEngine` + `KlineDataSource`）；**禁止下单**（`WRONG_MODE` / 409）；切换时停止 live 引擎、解除武装、关闭 auto |

**出厂默认组合：`mode=live` + `live.adapter=paper` + `data_sources.active=synthetic` + `app.default_scheme=mean_reversion`。** 即“默认 Paper + Synthetic”：没有任何真实资金或交易所网络访问；`mode=live` 只是表示走交易引擎路径（而不是纯回测）。数据源可在回测请求/回测配置中切换。

模式切换通过 `NativeBridge.set_mode()`（界面按钮）或 `POST /api/mode`（自动化模式）；当前模式见 `GET /api/snapshot` 顶层 `mode`。切到 `live` 会**新建** `LiveEngine`，armed/auto 恒为 off。

### 2.3 默认“实盘模式”其实是 Paper

`config/live.json` 的 `"adapter": "paper"` 是出厂默认。Paper 适配器是**内存模拟撮合所**：

- 初始权益 `100000 USDT`、杠杆 `5×`、taker 费率 `0.05%`、模拟时钟 `×12`；
- 行情由合成数据（与 `config/symbols.json` 的参考价/波动率一致）生成；
- 每次 `connect()` 重置模拟账户/持仓/订单，**不落盘**（重启后 Paper 账户回到初始状态）；
- 限价单不冻结保证金（简化模型），按 `tick_interval_ms` 更新行情与撮合；
- 仅用于离线演示、联调与教学，**不连接任何真实交易所**。

只有把 `live.adapter` 改为 `"okx"` 才会访问 OKX；即便如此，`environment` 默认是 `"demo"`（模拟盘），真实资金仍需 `environment:"live"` 且设置 `TRADINGFLOW_LIVE_CONFIRM=YES`。

## 3. 组件职责

| 组件 | 位置 | 职责 |
|---|---|---|
| 启动入口 | `main.py`、`tradingflow/app.py` | 参数解析、worker 早退、装配服务、原生窗口 / API 模式分发、顶层异常与优雅退出 |
| 原生 UI | `tradingflow/native/` | `theme.py`（MT5 Light 色板/QSS）、`bridge.py`（同进程桥接 + 异步任务）、`chart.py`（K 线 + 深度图）、`main_window.py`（主窗口）、`watchlist.py`、`order_panel.py`、`dock_tabs.py`、`dialogs.py`、`studio.py`、`backtest_view.py`、`widgets.py` |
| 桥接 | `tradingflow/native/bridge.py` | `NativeBridge`：把 UI 动作转成 `AppController` 公开方法；`run_async` 在 `QThreadPool` 执行耗时调用并把结果/错误回调回 Qt 主线程；`error_text` 统一中文错误 |
| 路径/模板 | `tradingflow/paths.py` | 资源根、程序目录、数据目录解析；首次启动创建目录、补缺模板；外部指标脚本搜索路径 |
| 配置 | `tradingflow/config.py` | 读写 `config/*.json`（原子写入）、按 mtime 热重载；暴露 `ui()/risk()/backtest()/live()/...` |
| 日志 | `tradingflow/logging.py` | `StructuredLogger`：`logs/*.jsonl` 结构化日志、大小轮转、最新在前查询；类别 `system, market, factors, signals, orders, risk, backtest, errors` |
| 指标 | `tradingflow/indicators/` | `IndicatorService`：10 个内置指标（sma/ema/rsi/atr/macd_hist/bb_percent_b/bb_width/vwap/volume_ratio/roc）、参数校验、mtime 热重载、外部钩子（python_worker/command/http）；`worker.py` JSONL 协议 |
| 因子 | `tradingflow/factors/` | `FactorEngine`：方案校验、因子序列计算、逐 bar 求值（`flags/action/reasons/conflict/values`）；`FactorRepository`：方案/结果 CRUD、导入导出（id 冲突保护）、mtime 热重载 |
| 数据源 | `tradingflow/datasources/` | `KlineDataSource` 抽象、`DataSourceRegistry`（内置 synthetic/jsonfile/sqlite/http + 外部插件热加载） |
| 交易所适配器 | `tradingflow/adapters/` | `ExchangeAdapter` 抽象、`ExchangeRegistry`（paper/okx + 外部插件热加载）、Paper、OKX v5（REST + 可选公共 WS）、统一异常体系 |
| 密钥 | `tradingflow/secrets.py` | `SecretStore`：环境变量优先、`secrets.local.json` 其次；支持扁平键与 `okx_demo`/`okx_live` 嵌套；只暴露 `status(name)` 布尔状态 |
| 风控 | `tradingflow/risk/manager.py` | 单笔/持仓名义、最小名义、频率、价格偏离、保证金、最大回撤、连续亏损熔断、止损/止盈判断与快照 |
| 回测 | `tradingflow/backtest/` | 事件驱动、无未来函数；费用/滑点；止损/止盈、反手；多标的；风控全程参与；指标与结果结构 |
| 实盘引擎 | `tradingflow/live/engine.py` | 行情/账户/持仓/委托缓存；策略新收盘 bar 评估；自动/手动下单；止损止盈；风控；安全闸门；快照 |
| 盘口兜底 | `tradingflow/live/depth.py` | **仅**保留 `synthetic_orderbook`（回测合成盘口）与 `synthetic_trades`（回测/缺数据时逐笔兜底）。足迹/热力重建已随旧版移除，不在此文件也不存在任何 UI 入口 |
| 应用服务 | `tradingflow/services/controller.py` | 模式切换、方案 CRUD/校验/导入导出、回测运行与结果、行情/盘口/逐笔/迷你图、下单/撤单、master/auto、风控重置、心跳/退出；`NativeBridge` 与 API 共用 |
| 自动化 API | `tradingflow/api/server.py` | 标准库 `ThreadingHTTPServer`；仅 `/api/*` JSON 接口、错误格式 `{error,message,details}`、请求体上限 2 MiB、仅本机同源校验；**无静态网页/无 Web UI** |

> 旧版 `web/`、`tradingflow/desktop.py`、`tradingflow/live/orderflow.py` 已删除；`tradingflow/live/depth.py` 仅作合成盘口/逐笔兜底。`tradingflow/native/` 是新的界面实现层，不再有静态前端。

## 4. 关键数据流

### 4.1 K 线与图表刷新

```mermaid
sequenceDiagram
    participant UI as MainWindow / MarketChart
    participant BR as NativeBridge
    participant C as AppController
    participant S as KlineDataSource
    participant A as ExchangeAdapter
    UI->>BR: run_async(bridge.klines(symbol, timeframe, limit))
    BR->>C: get_klines(symbol, timeframe, limit, source)
    alt live 模式
        C->>A: get_klines(...) / tickers 缓存
    else backtest 模式
        C->>S: get_historical(symbol, timeframe, limit, end_time)
    end
    C-->>BR: {klines, source, simulated, source_is_demo, ...}
    BR-->>UI: Qt 信号回调（主线程）→ MarketChart.set_klines
```

- 原生图表由 `MarketChart` 用 QPainter 绘制；K 线与成交量、MA 叠加、最新价线、回测交易/信号标记、十字光标/价轴/时轴都来自 UI 配置 `ui.chart`。
- 周期切换、标的切换、回测标记等通过 `bridge.klines` / `bridge.scheme` / `bridge.latest_result` 获取数据；耗时请求走 `QThreadPool`，通过 `QTimer` 轮询快照与盘口（`ui.depth.refresh_ms`）。
- `AppController.get_klines` 在 live 模式优先用适配器行情（OKX 约 1s 内缓存；Paper 模拟 K 线）；backtest 模式由数据源提供。返回体的 `simulated` / `source_is_demo` 用来在界面与回测结果中如实标注。

### 4.2 实时深度图数据流

**深度图是“盘口深度”，不是逐笔足迹/热力。** 原生图表支持 `K线 / 深度图` 两种视图（主图工具条按钮或热键 `D`，实际名称以界面为准）。

```mermaid
sequenceDiagram
    participant UI as MarketChart（深度图模式）
    participant BR as NativeBridge
    participant C as AppController
    participant E as LiveEngine / Adapter
    participant OKX as OKX / Paper
    loop 每 ui.depth.refresh_ms（默认 800ms）
        UI->>BR: run_async(bridge.orderbook(symbol, depth=ui.depth.default_levels))
        BR->>C: get_orderbook(symbol, depth)
        alt live + OKX
            C->>E: adapter.get_orderbook(symbol, depth)
            E->>OKX: GET /api/v5/market/books?instId=&sz=50
            OKX-->>C: asks/bids（真实盘口，simulated=false）
        else live + Paper
            C->>E: Paper.get_orderbook（模拟所盘口，simulated=true）
        else backtest
            C->>C: synthetic_orderbook(最新收盘价)（simulated=true, method=synthetic）
        end
        C-->>BR: {asks,bids,last_price,spread,spread_pct,simulated,mode,...}
        BR-->>UI: 主线程回调 → MarketChart.draw_depth
    end
```

- **OKX（live + adapter=okx）**：`get_orderbook` 调用适配器真实请求 `GET /api/v5/market/books`，返回交易所盘口（`simulated=false`），按 `ui.depth.default_levels`（默认 50，范围 1–50）取档；**不是历史 L2 热力**，也不做逐笔足迹重建。
- **Paper（live + adapter=paper）**：由 Paper 模拟所返回模拟盘口（`simulated=true`）；界面应按来源标注为模拟盘口，不能当作真实盘口。
- **回测（mode=backtest）**：由最新收盘价用 `synthetic_orderbook` 合成（`mode=backtest`、`simulated=true`、`method="synthetic"`），界面标注“合成/回测”。
- 底部 `深度盘口` 标签页展示同一 `get_orderbook` 的档位（默认 `ui.depth.orderbook_depth=16` 档）与逐笔（`ui.depth.trades_limit=30`）；`get_trades` 在 OKX 取适配器最近成交，Paper 取模拟成交/兜底，回测为合成逐笔并标注 `simulated`。
- `ui.depth` 的 `bid_color/ask_color/bid_fill/ask_fill` 可改深度图配色。UI 必须如实标注“OKX 真实盘口 / Paper 模拟 / 回测合成”，不要把 Paper/回测当作真实深度。

### 4.3 回测

```mermaid
sequenceDiagram
    participant UI as 因子工坊 / 回测报告
    participant BR as NativeBridge
    participant C as AppController
    participant T as BacktestEngine
    participant D as KlineDataSource
    participant F as FactorEngine
    participant I as IndicatorService
    participant R as RiskManager
    participant P as FactorRepository
    UI->>BR: run_async(bridge.run_backtest({scheme_id, timeframe?, bars?, source?}))
    BR->>C: run_backtest(payload)
    C->>T: run(scheme, symbols, timeframe, bars, source)
    T->>D: get_historical(symbol, tf, limit=bars)
    T->>F: compute_series(scheme, klines)
    F->>I: compute(factor, klines)
    I-->>F: 与 K 线等长序列（warmup=None）
    loop 每根 bar（只用已知信息）
        T->>F: evaluate_bar(scheme, series, i-1)  # 上一根已收盘
        T->>R: check_order / update_equity / on_trade_closed
        T->>T: 按开盘价 ± 滑点成交、手续费、止损/止盈（high/low）
    end
    T-->>C: result（metrics/trades/equity_curve/markers/risk/warnings）
    C->>P: save_result(scheme_id, result)
    C-->>UI: {ok, result, scheme_id, result_id}
```

关键规则（与 `tradingflow/backtest/engine.py` 一致）：

- 只用 `KlineDataSource`，**绝不调用交易所适配器**；默认源为 `data_sources.active`（`synthetic`），`backtest.source` 可覆盖，请求可显式传 `source`（仅回测生效）。
- 因果性：bar `i` 的交易基于 bar `i-1` 的**已收盘信号**，在 bar `i` 的**开盘价**执行（加/减滑点），避免未来函数。
- 同一 bar 先处理离场/反手，再处理入场；已持仓后检查止损/止盈（用当根 high/low，保守起见同 bar 同时满足时先止损）；`end_of_data` 平掉剩余持仓。
- 开仓名义 = 当前权益 × `position_size_pct`%，并受风控 `max_order_notional` 上限约束；数量按 `contract_size` 向下取整；多标的共享资金、每标的最多一个持仓。
- 风控全程参与：开仓前 `check_order`、成功后 `register_order`、每次权益更新 `update_equity`、平仓后 `on_trade_closed`；熔断后仅允许平仓/止损。
- 结果含 `metrics`（收益/回撤/夏普/胜率/利润因子/交易数/费用/基准等）、`equity_curve`（下采样 ≤ `max_equity_points`）、`trades`、`markers`、`risk`、`warnings`、`source_is_demo`。结果保存到 `<data_dir>/factor_library/results/<scheme_id>/`，每方案保留最近 `max_results_per_scheme=20` 条。
- 回测图表与标记使用同一批 K 线（`bars` 默认 600；界面 `ui.chart.backtest_chart_bars` 控制图内回测区间默认展示根数）；默认方案 `mean_reversion` 使用 `15m`。
- 首次启动若当前方案无回测结果，`AppController.start()` 内会同步运行一次 seed 回测（`_auto_seed_backtest()`；失败只记日志）；因此首次打开界面可能稍等片刻（或手动在回测页重跑），之后可直接查看报告。

> 回测是**简化模型**：不模拟盘口深度/部分成交/资金费率/借币利息/强平引擎/交易所拒单；不能据此推断真实收益。详见 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)。

### 4.4 实盘 / Paper

`LiveEngine` 启动后运行三个守护线程（`daemon=True`）：

| 线程 | 工作 |
|---|---|
| `tradingflow-market` | 周期刷新 `tickers`（OKX 批量接口约 ≥1s；Paper 约 0.35–0.5s）、账户、持仓、未成交/最近委托；更新 `risk.update_equity`；失败保留上次缓存并写 `errors` 日志（带节流） |
| `tradingflow-strategy` | 每 `poll_interval_ms`（默认 500ms）读取已收盘 K 线；只在“新收盘 bar”时评估策略（记录 factors/signals）；`auto && armed` 时才按 `flags` 执行；首轮评估只观察不发单；**net/Paper 单仓先平后反手；OKX long_short（hedge）两腿独立（§4.7）**；逐笔风控 |
| `tradingflow-protective` | 以最新标记价检查持仓的止损/止盈（`risk.stop_loss_enabled/take_profit_enabled`），命中后发 reduce-only 市价单（`source=risk_stop` / `risk_take_profit`），绕过 halted，失败退避重试；**hedge 下按 `(symbol, side)` 逐腿独立判断/退避/只平该腿（§4.7）** |

UI 与 API 都读取 `engine.snapshot()` 缓存，不直接慢等 OKX。`snapshot` 至少含：`mode, server_time_ms, clock_time_ms, clock_mode, live{armed,auto_trading}, adapter{...}, active_scheme_id, tickers{}, account, positions[], orders[], recent_orders[], risk, signals{}, last_signal, updated_at_ms`。

**安全设计要点**：

- 启动时 `armed=false`、`auto_trading=false`；`always_disarm_on_start=true`。
- 自动交易只有在 `live + armed + auto` 同时成立才发单；任何一项不满足只观察。
- 首次策略评估只更新信号/日志、不发单，避免“启动即按旧信号交易”。
- 手动开仓必须 `confirm:true` 且 armed；手动平仓在未 armed 时也允许（降低风险），但仍需 `confirm:true` 并通过基础校验。
- 平仓使用 `reduce_only=True`；Paper 校验持仓方向，数量超过持仓自动截断；无持仓返回 `NO_POSITION`。OKX **hedge（long_short）** 下 wire 为 `posSide=long/short`、不送 `reduceOnly`（§4.7）。
- **net/Paper** 的策略反手 = 先平旧仓、再开新仓；手动没有“反手”按钮。**hedge** 下 `allow_reversal=true` 保留反向腿并可同时持多空、不自动平另一腿（§4.7）。
- 真实资金（`adapter.is_real_money`）还需环境变量 `TRADINGFLOW_LIVE_CONFIRM=YES` 才能开启 master；否则 `403 LIVE_ENV_GATE`。
- 切换模式会停止 live 引擎并复位 armed/auto；回测模式不保留任何实盘引擎。

### 4.5 订单生命周期与风控链路

```mermaid
sequenceDiagram
    participant U as 用户（OrderPanel + 二次确认）
    participant BR as NativeBridge
    participant C as AppController
    participant E as LiveEngine
    participant R as RiskManager
    participant A as ExchangeAdapter
    U->>BR: manual_order({action, symbol, lots, order_type, price?, confirm:true})
    BR->>C: manual_order(payload)
    C->>C: 校验 mode == live、engine 存在
    C->>E: manual_order(payload)
    E->>E: confirm:true；动作/手数/限价校验；开仓需 armed
    E->>A: get_positions() 最新持仓；get_ticker 最新标记价
    E->>R: check_order(...)  # 熔断/名义/频率/偏离/保证金
    E->>A: place_order(reduce_only = 平仓)
    A-->>E: 统一 Order（id/status/filled_qty/avg_price/fee…）
    E->>E: 记录 recent/open；刷新持仓/账户/委托；写 orders/risk 日志
    E-->>C: {order, snapshot}
    C-->>BR: 结果或 LiveError
    BR-->>U: 成功提示 / 中文错误（error_text）
```

- 订单来源：`manual`、`strategy`、`risk_stop`、`risk_take_profit`；`source`/`reason` 仅本地记录，不上送交易所。
- 开多/开空：`action=open_long/open_short`；平多/平空：`close_long/close_short`（内部生成反向 `reduce_only` 单，数量取当前持仓，传入 `lots` 仅展示/兼容）。**OKX hedge**：开/加多 `position_side=long`、开/加空 `short`；平多/平空按 `(symbol, side)` 精确选同侧腿，仅平该腿；开仓风控 `position_qty` = 两腿 abs 之和（gross）（§4.7）。
- 限价单需要有效 `price`；市价单不需要。撤单走 `cancel_order(order_id, symbol)`（`POST /api/orders/cancel`），撤单后刷新委托/持仓/账户。
- 错误统一为 `LiveError(code, message, status, details)`：`WRONG_MODE`、`CONFIRMATION_REQUIRED`、`LIVE_NOT_ARMED`、`LIVE_ENV_GATE`、`LIVE_CONFIRMATION_INVALID`、`NO_POSITION`、`INVALID_LOTS`、`INVALID_PRICE`、`INVALID_ACTION`、`RISK_*`、`ORDER_NOT_FOUND` 等。
- 风控/交易所拒单可能发生在 UI 预估之后（价格变动、可用保证金变化）；UI 的“预估”只是参考，不保证成交价或成功。
- 所有订单首先经过 `RiskManager`；`LiveEngine` 不会绕过风控。平仓/reduce-only 在熔断时仍允许（降低风险）。

### 4.6 策略评估顺序（`flags` 驱动）

`FactorEngine.evaluate_bar` 返回：

```json
{"flags":{"long_entry":true,"short_entry":false,"long_exit":false,"short_exit":false},
 "action":"BUY","reasons":["..."],"conflict":false,"values":{"ema_fast":1.23}}
```

`action` 仅用于展示；执行侧必须读 `flags`：

- 持多：`short_entry` 且 `allow_reversal` → 平多再开空；否则 `long_exit` → 平多；否则持有/忽略。
- 持空：对称。
- 空仓：`long_entry` 与 `short_entry` 同时为真视为冲突，忽略；否则按方向开仓。
- `long_exit`/`short_exit` 只平对应方向；`cross_above/cross_below` 需要两根 bar 且任一为 `None` 时返回 False。

### 4.7 OKX 双向持仓（long_short_mode，hedge）语义（v3.1）

> 仅当适配器上报 `pos_mode="long_short"`（`_is_hedge_mode()`）时启用；**net 与 Paper 完全保持旧单仓逻辑**（`allow_reversal=true` 反手=先平旧仓再开新仓）。

**识别与 wire**：`exchanges.json.adapters.okx.pos_mode="auto"`（默认）→ `connect()`/下单前读取 `GET /api/v5/account/config.posMode`；`net_mode`→`net`、`long_short_mode`→`long_short` 均支持并自动适配；显式配置与实际不符时以账户实际为准并记 warning；未知模式 `ExchangeNotSupportedError`。`adapter.pos_mode` 为规范化值（`net`/`long_short`），`account_pos_mode` 为原始 `posMode`，`health()` 含 `account_pos_mode`/`hedge_mode`/`pos_mode_checked`；日志：“OKX 账户持仓模式：long_short_mode（双向持仓 / long_short）”。long_short 下单**每单必传 `posSide` 且不上送 `reduceOnly`**：开/加多 `buy+long`、开/加空 `sell+short`、平多 `sell+long`、平空 `buy+short`；未显式给 `position_side` 时按 `side`+`reduce_only` 推导；`side` 与 `position_side` 不一致 → `INVALID_ORDER`（不发单）。

**持仓与手动**：OKX long_short 的 `get_positions()` 可同时返回同标的 `long`、`short` 两条（`side` 取 `posSide`；`qty=abs(pos)*ctVal`；跳过 0 仓）。`LiveEngine.manual_order`：hedge 下 `open_long/open_short` 允许同时持多空（`position_side=long/short`），`close_long/close_short` 按 side 精确选对应腿（`pos_before` 为同侧腿）；另一腿保留。风控开仓 `position_qty` 在 hedge 传入该标的**两腿 abs(qty) 之和（gross）**；net 仍为带符号单仓数量。`_realize_close` 用平仓前对应腿的 `pos_before` 计算/记录；`tradingflow-protective` 以 `(symbol, side)` 为退避 key，命中哪条腿只平哪条腿。

**策略执行（hedge）**：`long_exit`/`short_exit` 只平对应腿；`long_entry`/`short_entry` 只开/检查对应腿，**已有同侧跳过**（不加仓）；`allow_reversal=true` 允许保留反向腿并可同时持多空（对冲），`false` 时若已有反向腿则跳过新开；`conflict`（`long_entry` 与 `short_entry` 同时为真）**整体跳过**（含离场）；**绝不自动平另一腿**。net/Paper 仍走旧单仓逻辑。

**验证边界**：以上 hedge 行为由 `tests/test_okx.py`（58，含 auto-detect、全 hedge payload、`posSide` 映射、两腿 positions、方向校验）与 `tests/test_hedge_engine.py`（13，手动多空并存/只平对应腿/gross 风控/策略/保护按 side）离线验证；**真实 long_short 账户只读已实测（v3.2，未下单）；真实下单未验收**。对冲两腿可能同时亏损/强平，非无风险；详见 05 §3.8 与 RISK_DISCLOSURE。

### 4.8 网络代理自动识别与共享连接池（v3.2 / v3.2b）

- **代理**：`OkxExchange` 默认 `UrllibTransport(proxy=cfg.get("proxy","auto"))`；`resolve_proxy` 顺序：显式配置（`http://host:port`/`host:port`，可 `user:pass`；`direct`/`off` 强制直连）→ 环境变量（`HTTPS_PROXY`/`ALL_PROXY`/`HTTP_PROXY`，尊重 `NO_PROXY`；`socks*` 跳过）→ Windows 系统代理（HKCU `ProxyEnable/ProxyServer/ProxyOverride`）→ 本机回环常见 HTTP 代理端口（`7897/7890/7891/7899/10809/20171/8080/8888/1080`，`CONNECT openapi.okx.com:443` 返回 200 才采用，`local-auto`）→ 直连。**无代理环境自动直连**；**不支持 SOCKS5**。v5.2.1 优化下 auto 路由按健康竞速、60s 刷新并故障切换；显式 proxy URL 严格代理；公共 WS 复用 REST direct/proxy 路由（自行 CONNECT + socket），失败回退 REST。
- **长连接 / 共享池**：`UrllibTransport` 以 `http.client` **线程安全共享连接池**复用 HTTP/1.1 + TLS（借出/归还；同一连接同时只服务一个请求；**最多 8 条/目标**；`CONNECT` 隧道）；空闲 **40s** 重建；`OkxExchange.connect()` 成功后 **`warmup(count=5)` 并行预热 5 条**；GET/HEAD/OPTIONS 对端已关闭旧连接安全重试 1 次；**POST 永不自动重试**；`disconnect()` 清池；`transport` 可注入。
- **可见性**：`health.proxy`（脱敏端点/`direct`）、`health.proxy_source`（`config`/`env:HTTPS_PROXY`/`system`/`local-auto`/`direct` 等）；连接日志带 proxy/source；无口令/请求头。
- **实测（真实 live 只读，v3.2/v3.2b）**：`connect` **2.04s**（含 5 条预热；此前单连接 1.6s）；**12 个并发请求（6 线程）12/12 成功、0 失败**；单请求 **189.6–238.3ms**；批量 `get_tickers` 6 标的 **448.1ms**；**首轮并发最大 448.1ms 全部 <500ms**；`last_latency_ms` 252.5ms；`get_balance` 211.7–367.4ms（均值 244.6ms）；`get_ticker` 199.2–228.1ms（均值 212.9ms）；稳态 <500ms；首次建连 0.6–0.7s 正常；自动代理 `127.0.0.1:7897`/`local-auto`；真实账户 `pos_mode=long_short` 自动识别成功（573 合约、只读余额/持仓，未下单）。延迟随网络波动，非 SLA。
- **测试**：`tests/test_transport_proxy.py` 9（含多线程并发 GET 全成功/共享池跨线程复用）；`test_okx.py` 58；`test_hedge_engine.py` 13；v3.2b 时点全量 271 passed（v4 当前 327）。详见 05 §3.9。

## 5. 安全闸门状态机

```mermaid
stateDiagram-v2
    [*] --> LiveUnarmed: 启动 / 切回 live（Paper 或 OKX）
    LiveUnarmed --> LiveArmed: 界面输入确认短语 / POST /api/live/master\n（真实资金还需 TRADINGFLOW_LIVE_CONFIRM=YES）
    LiveArmed --> LiveUnarmed: 关闭总开关 / 切到 backtest / 进程重启
    LiveArmed --> AutoOn: 界面开启自动交易 / POST /api/live/auto
    AutoOn --> LiveArmed: 关闭 auto / 关闭总开关（强制 auto off）
    LiveUnarmed --> Backtest: 切到回测模式\n（停止引擎、解除武装、auto off）
    Backtest --> LiveUnarmed: 切回 live（新建引擎，始终 disarm）
```

- 确认短语来自 `live.json.safety.confirm_phrase`（默认 `ARM LIVE TRADING`），由 `bootstrap` 的 `live.confirm_phrase` 提供给界面；界面“实盘总开关”弹窗要求按短语确认。
- 真实资金判定来自适配器 `is_real_money`（OKX `environment=="live"`）；Paper 恒为 `false`。
- 未 armed 开仓返回 **409 `LIVE_NOT_ARMED`**；未 armed 的平仓仍被允许。
- 回测模式下：手动下单 → 409 `WRONG_MODE`；`live_master` → 409；`live_auto` → 409；界面禁用下单/总开关入口。
- 风控 `halted` 时：新的开仓 → `RISK_HALTED`；平仓/止损单不受 `RISK_HALTED` 阻断。界面提供“重置风控”入口（`POST /api/risk/reset`）；重置只清熔断状态与峰值基线，不改变你的风险承受能力。
- 这些闸门是**软件层保护**，不能替代你的资金管理、交易所风控与人工监督；软件 bug、误操作、密钥泄漏仍可能导致损失（见风险提示）。

## 6. 时间、数量与精度约定

| 项 | 约定 |
|---|---|
| 时间 | 所有时间戳为 **UTC 毫秒**整数；K 线 `time` 为该周期开盘时间；原生图表按本地时区显示 |
| K 线 | `{time, open, high, low, close, volume}`，升序；最后一根可为未收盘；`align_time` 按周期对齐 |
| 数量 `qty` | 一律为 **base 币数量**（如 BTC 的 0.01）；`lots = qty / symbol.contract_size` 仅用于界面手数 |
| OKX 张数 | 只在 OKX 适配器内部按交易所 `ctVal` 换算：`contracts = floor(qty/ctVal / lotSz)*lotSz`，校验 `>=minSz`；当前 6 个标的的 `symbols.json.contract_size` 与 `ctVal` 一致，改标的时务必核对 |
| reduce_only / posSide | **net**（`net_mode`）：`reduceOnly:true`，不传 `posSide`；**long_short**（`long_short_mode`）：每单必传 `posSide`（long/short），**不送 `reduceOnly`**（由 side+posSide 决定开/平）；两者自动识别；详见 §4.7、05 §3.8 |
| 价格精度 | UI/回测按 `price_precision` 显示；Paper 按参考价模拟；OKX 限价按 `tickSz` 四舍五入后以字符串上送 |
| 周期 | `1m, 5m, 15m, 1h, 4h, 1d`；OKX bar 映射 `1m,5m,15m,1H,4H,1Dutc` |
| 手续费 | 回测/Paper 按 notional × fee_rate，从权益/余额扣除；OKX 适配器把交易所返回的 `fee` 取绝对值作为成本 |

## 7. 风控模型

风控配置在 `config/risk.json`，默认值（v1.0.0）：

| 配置 | 默认值 | 说明 |
|---|---:|---|
| `max_order_notional` | 30000 | 单笔开仓名义上限（USDT） |
| `max_position_notional` | 60000 | 单标的持仓名义上限 |
| `min_order_notional` | 5 | 最小开仓名义 |
| `max_drawdown_pct` | 18 | 权益自峰值回撤达到即熔断（`MAX_DRAWDOWN`） |
| `stop_loss_enabled` / `stop_loss_pct` | true / 2.0 | 持仓标记价不利变动 ≥2.0% 触发 |
| `take_profit_enabled` / `take_profit_pct` | true / 3.0 | 有利变动 ≥3.0% 触发 |
| `max_consecutive_losses` | 7 | 连续亏损达到即熔断（`CONSECUTIVE_LOSSES`） |
| `max_orders_per_minute` | 30 | 非 reduce_only 开仓频率上限（近 60 秒） |
| `max_price_deviation_pct` | 1.5 | 限价相对标记价偏离上限 |
| `breaker_cooldown_seconds` | 300 | 熔断冷却/提示相关配置（实际重置以界面“重置风控”/`POST /api/risk/reset` 为准） |

开仓校验顺序（`RiskManager.check_order`）：已熔断 → 单笔名义 → 最小名义 → 持仓名义 → 频率 → 价格偏离 → 保证金。`reduce_only` 跳过熔断/名义/频率/偏离，但校验基本数量与持仓方向。错误码：`RISK_HALTED`、`RISK_ORDER_NOTIONAL`、`RISK_MIN_NOTIONAL`、`RISK_POSITION_NOTIONAL`、`RISK_RATE_LIMIT`、`RISK_PRICE_DEVIATION`、`RISK_INSUFFICIENT_MARGIN`。

**hedge（OKX long_short）**：开仓传入的 `position_qty` 为该标的**两腿 abs(qty) 之和（gross）** → `max_position_notional` 按两腿合计（gross）名义校验；net 仍为带符号单仓数量。止损/止盈按 `(symbol, side)` 独立判断与退避，只平命中腿；两腿可同时被止损/强平，对冲不是无风险。手动开仓仍受单笔名义/频率/价格偏离/保证金与 gross 持仓上限约束。

保证金模型：`equity = balance + unrealized_pnl`；`margin_used = Σ qty*entry/leverage`；`available = equity - margin_used`。回测中止损价 = `entry×(1∓stop_loss_pct/100)`，若开盘已越过则按开盘价成交；同 bar 内先止损后止盈。**风控是下单前估算，不能防止跳空/滑点导致的实际亏损超过阈值，也不能防止交易所拒绝或部分成交。**

## 8. 数据目录与持久化

`resolve_paths()` 决定数据目录：

| 运行形态 | 默认数据目录 | 说明 |
|---|---|---|
| 源码 | `<项目根>/var` | 开发/测试 |
| 绿色版 / 便携 | `<exe 所在目录>/data` | `--portable`、环境变量 `TRADINGFLOW_PORTABLE=1` 或 exe 旁 `.portable` 标记文件均可触发；绿色版默认即 `<app>/data` |
| 安装版 | `%LOCALAPPDATA%\TradingFlow` | 不写 Program Files，普通用户可写；卸载保留此目录 |
| 任意 | `--data-dir <path>` / `TRADINGFLOW_DATA_DIR` | 显式覆盖（测试/多账户隔离） |

数据目录结构：

```
<data_dir>/
├─ config/                  # 用户配置（从随包模板首次复制；只补缺不覆盖）
│  ├─ app.json / ui.json / live.json / exchanges.json / risk.json / backtest.json
│  ├─ symbols.json / data_sources.json / indicators.json / favorites.json
│  ├─ instruments.json      # v2：2,135 个 OKX 产品目录（只读快照；从模板/资源复制）
│  ├─ ai.local.json         # v2：智能体 API key/Base URL/Model（设置→智能体 API 保存；可选）
│  ├─ schemes/*.json        # 方案库（用户可编辑）
│  └─ secrets.local.json    # 可选；设置→交易所 API 保存 okx_demo/okx_live（或手工创建）；绝不随包
├─ config/schemes/          # 因子方案
├─ factor_library/results/<scheme_id>/  # 回测结果（保留最近 20 条/方案）
├─ logs/                    # system/market/factors/signals/orders/risk/backtest/errors-YYYYMMDD.jsonl + fatal.log
├─ plugins/                 # exchanges/ datasources/ indicators/ 用户插件
├─ exports/                 # 方案导出等
├─ runtime_state.json       # 当前 active 方案 id、v2 activated_symbols（动态激活标的）等运行态（不含密钥）
└─ market_data/             # 可选：jsonfile/sqlite 数据
```

- **配置模板与程序本体分离**：随包模板在安装源（`_internal/config` / 安装目录 `config_template` 副本；绿色版程序旁）只读使用；首次启动复制到 `<data_dir>/config`，之后只读写数据目录副本。升级程序不会覆盖用户参数。
- 配置热重载：`ConfigStore.load()` 按 mtime 判断，修改 `ui.json`、`risk.json`、`backtest.json`、`indicators.json` 等 JSON 后，下次读取即生效（涉及适配器/数据源切换的启动期配置建议重启；界面“设置”中修改会直接写回 `ui.json`）。
- 密钥：环境变量优先，`<data_dir>/config/secrets.local.json` 次之；文件在 `.gitignore` 中，打包校验拒绝包含；不要放进共享/云同步目录。
- 日志按天/按大小轮转（`app.log_*`）；`fatal.log` 记录未捕获的顶层启动异常。UI 底部“运行日志”读取最近日志（可按类别筛选）。
- 回测结果/方案/收藏都在数据目录；备份/迁移时整体复制 `<data_dir>` 即可（迁移到别的机器时不要带走 `secrets.local.json` 或需重新授权）。

## 9. 并发与线程模型

| 线程/执行体 | 数量 | 做什么 | 禁止/注意 |
|---|---|---|---|
| Qt 主线程 | 1 | 事件循环、控件绘制与交互、`NativeBridge` 快速同步调用、`QTimer` 轮询、异步回调 | 不做长时间阻塞（回测/请求走 `run_async`）；所有 UI 更新只在主线程 |
| `QThreadPool` 任务 | 动态 | `NativeBridge` 的 `run_async`：K 线、盘口、回测、方案保存/导入导出、快照等耗时调用；结果/错误通过 Qt 信号回主线程 | 任务内不直接操作控件；回调在 `on_ok/on_error/on_done` 中更新界面 |
| `tradingflow-market` | 1 | 行情/账户/持仓/委托轮询、权益更新 | 失败节流写 `errors`，保留旧缓存 |
| `tradingflow-strategy` | 1 | 新收盘 bar 策略评估与自动下单 | 首轮只观察；受 armed/auto 门控 |
| `tradingflow-protective` | 1 | 止损/止盈检查 | 命中发 reduce-only 单，失败退避 |
| 外部指标 worker | 每次计算 1 子进程 | JSON-RPC over stdio 计算指标 | 超时终止；不写 stdout；无网络假设 |
| API 模式请求线程 | 每请求 1（daemon） | 处理 `/api/*` 请求 | 仅在 `--no-open/--api` 模式；与 UI 模式不同时存在 |

- `NativeBridge` 的耗时方法**必须**用 `run_async` 调度（例如 `run_async(b.klines, on_ok=..., on_error=..., on_done=...)`）；`QTimer` 轮询配合 in-flight 标记，避免慢请求叠积。
- 控制器内锁：`_mode_lock`（模式切换/启停引擎串行）、`_state_lock`（engine/mode 引用）、`_run_lock`（回测串行：已有回测运行时返回“已有回测正在运行”）、`_cache_lock`（行情/迷你图缓存）。`LiveEngine` 内 `_state_lock`（快照状态）、`_exec_lock`（手动下单/撤单串行）、风控内部锁。
- 快照/配置/结果在跨线程传递时以 `copy.deepcopy` / 新 dict 返回，避免 UI 读到半更新状态。
- 回测请求串行（`BACKTEST_LOCK_TIMEOUT_MSG`）；并发回测会被拒绝而不是互相覆盖结果。
- 关闭顺序：窗口关闭 → 停止 UI 定时器 → `controller.shutdown()` → 停止 `LiveEngine` 线程并 `adapter.disconnect()` → 关闭日志；`--no-open` 模式由 `Ctrl+C` 或 `POST /api/shutdown` 触发相同清理。

## 10. 本地 API 安全边界（仅自动化模式）

- 仅在显式 `--no-open` / `--api` 时启动；默认绑定 `127.0.0.1`，不对外网开放。原生桌面窗口**不监听端口**。
- **无静态网页服务**：`/`、`/index.html` 仅返回 `{"ok":true,"mode":"api-only",...}` 的 JSON 说明；不再提供任何 Web 页面或静态资源。其他非 `/api/*` 路径返回 404 JSON（提示 Web 界面已移除）。
- **本机同源校验**：校验 `Host` 必须在允许列表（回环 `localhost/127.0.0.1/::1` + 绑定地址 + 本机主机名/解析地址；带端口时须与实际监听端口一致）；带 `Origin` 时必须同源；写请求带 `Sec-Fetch-Site` 时只允许 `same-origin`/`none`。用于降低 DNS 重绑定与跨站请求风险。无 Origin 的本机脚本客户端（curl/PowerShell）可正常调用。
- **写请求约束**：`POST/PUT/DELETE/PATCH` 必须 `Content-Type: application/json`；请求体上限 2 MiB；拒绝 NaN/Infinity 等非法 JSON；仅接受 JSON 对象（按接口要求）。
- 响应头包含 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Cache-Control: no-store` 等防御性头；错误统一 `{"error": CODE, "message": 中文, "details": ...}`，绝不返回堆栈/密钥。
- **认证/远程绑定**：非回环绑定默认拒绝；远程模式必须 `allow_remote=true` 且配置 `api_token` 或 `TRADINGFLOW_API_TOKEN`。配置 token 后除 `GET /api/health` 外所有 `/api/*` 要求 `Authorization: Bearer <token>`；失败返回 401。API 仍不是多用户服务，**不要把端口暴露到局域网/公网**。`POST /api/shutdown {"confirm": true}` 可优雅退出。
- 旧版 Web 架构（静态资源目录、浏览器启动参数、CSP 页面策略等）已不适用；保留的同源校验只保护上述自动化 API。

## 11. 失败处理与可观测性

- **启动失败**：`tradingflow/app.py` 捕获顶层异常 → 写 `<data_dir>/logs/fatal.log`；冻结版弹 MessageBox 告知日志位置；源码模式打印 stderr。窗口未出现时先看 `fatal.log`。
- **数据/网络失败**：行情/盘口/逐笔请求失败由 `NativeBridge.run_async` 的 `on_error` 转成中文提示（`error_text`），保留旧缓存/重试由调用方决定；不把异常抛进 Qt 事件循环。OKX 订单/账户错误映射为统一 `LiveError` 并写 `errors` 日志（不含密钥）。
- **日志类别**：`system`（启停/模式/设置）、`market`（行情/盘口）、`factors`（因子计算/外部指标）、`signals`（策略信号/评估）、`orders`（下单/撤单/成交）、`risk`（风控/熔断/止损止盈）、`backtest`（回测/seed）、`errors`（异常/降级）。当日文件 `logs/<category>-YYYYMMDD.jsonl`（追加写，一行一个 JSON）；大小超 `log_max_bytes` 轮转、保留 `log_backup_count` 份。
- **界面**：底部“运行日志”标签页按类别展示最近日志；状态栏/顶栏显示模式、适配器环境、连接/错误状态；错误弹窗/toast 提供中文原因；设置页可看到数据目录并打开（以实际界面为准）。
- **诊断顺序**：窗口未出现 → `logs/fatal.log`；数据异常 → `system-*.jsonl`、`errors-*.jsonl`；K 线/盘口异常 → `market-*.jsonl`；下单失败 → `orders-*.jsonl` + `risk-*.jsonl`；外部指标 → `factors-*.jsonl`。
- **降级**：实盘引擎启动失败（缺凭证/OKX 不可达）不会崩溃，`snapshot` 保留 `engine_running=false` 与 `last_error`，界面显示错误并可切回 Paper/回测；OKX 公共 WS 连接失败自动降级 REST；Paper/回测在无外部依赖下可离线运行。
- **退出**：关闭窗口/`Ctrl+C`/`POST /api/shutdown` 均触发 `shutdown()`；退出不会替你平掉 OKX 上的真实持仓。

## 12. 扩展点总览

| 扩展点 | 入口 | 加载方式 | 文档 |
|---|---|---|---|
| K 线数据源 | `<data_dir>/plugins/datasources/*.py` + `data_sources.json` | 注册表按文件摘要热加载；新增/修改下次扫描生效 | 03 §3 |
| 交易所适配器 | `<data_dir>/plugins/exchanges/*.py` + `exchanges.json` + `live.json.adapter` | 注册表热加载；启用后重启引擎 | 03 §2、05 §6 |
| 外部指标 | `indicators.json.external`（`python_worker` / `command` / `http`） | mtime 热重载；每次计算子进程/HTTP | 03 §4、06 §5 |
| 方案 | `<data_dir>/config/schemes/*.json` | 仓库 mtime 热重载；界面/API 导入导出 | 03 §5、06 |
| 配置 | `<data_dir>/config/*.json` | 模板只补缺；mtime 热重载 | 02 §9 |

> 扩展点测试此前已通过（`tests/test_extensions.py`：外部指标三种协议、内置四类数据源、数据源/适配器插件热加载、配置热重载等）；本轮原生改造没有修改这些扩展点代码，最终通过数以发布前实跑为准。原生 UI 与 `--no-open/--api` 共用同一个 `AppController`，扩展在两种形态下都可用。

## 13. 边界与非目标

- **不是** Web/浏览器应用，不提供 HTTP 静态页面、WebSocket 前端或浏览器自动化；旧 `web/`、`desktop.py`、`orderflow.py` 已删除。
- **不是** 真实 L2 历史热力/足迹终端：足迹与热力已删除；深度图展示的是**当前盘口档位累计深度**（OKX 真实/Paper 模拟/回测合成），没有历史热力、逐笔足迹重建或大单流向推断。
- **不是** 全自动交易机器人：自动交易需用户显式 armed + auto；每次启动重置为关闭；交易所有真实限制与风险。
- **不是** 多用户/远程服务：API 仅本机自动化用途，默认回环；非回环绑定默认拒绝，远程需 `allow_remote=true` + Bearer token；原生 UI 才是产品形态。
- **不保证** OKX 私有交易/真实资金可用性（公共只读与 v3.2 真实 live 只读已实测；未下单）；不在本版本做真实资金验收；AI 真实模型仅部分路径验证（AI 自定义指标/回测分析/formula 因子；AI 优化实模已实测通过）；真实账户 set-leverage 未执行；安装/卸载因本环境 HKCU 权限受限未完成验收（详见 07）。
- **不保证** 回测/合成/Paper 结果与真实市场一致；所有示例收益数据仅用于演示。
- **不是** 投资建议或收益承诺；请阅读 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)。

## 14. v2 增量架构（2026-12-26）

### 14.1 全量标的目录与动态激活

```
config/instruments.json (2,135; OKX public snapshot, read-only, no secrets)
        │  InstrumentCatalog.load/list/summary
        ▼
AppController.symbols / symbol_map / symbol_list   ← 默认 6 核心（symbols.json）+ 目录元数据
        │  activate_symbol(symbol)  ← NativeBridge.activate_symbol / SymbolBrowserDialog 双击/查看 K 线
        ├─ symbol_map[sym] = catalog meta（inst_type/tradable/trade_note/contract_size…）
        ├─ runtime_state.json.activated_symbols  （重启恢复）
        ├─ live engine.register_symbols([meta])  → Paper 合成行情 / OKX 注册 meta（真实公共行情）
        └─ 回测 engine.symbol_meta / symbols 同步
```

- 目录产品：SPOT 1,260 / SWAP 573 / FUTURES 302 = **2,135**；**tradable=true 仅 558 个 USDT 线性永续**（`ct_type=linear, settle_ccy=USDT`）。其余可激活看行情，但 `INSTRUMENT_NOT_TRADABLE`（400）在下单入口（controller/engine/Paper/OKX）统一拒绝；策略线程也禁止对其开仓。
- 目录是**公共只读快照**，不从私有 API 获取，也不因 OKX 凭证权限而变；OKX 公共行情（ticker/K线/盘口/逐笔）真实只读已实测；Paper 新激活标的为合成行情。激活持久化在 `runtime_state.activated_symbols`，重启后恢复；默认 6 核心自选不受影响。
- 界面层：`SymbolBrowserDialog`（`tradingflow/native/symbol_browser.py`，虚拟化 `QTableView` + Proxy 搜索/类型/自选筛选）→ `bridge.catalog()` / `bridge.activate_symbol()` → 加入 favorites → 切换主图/下单票/盘口。非交易标的：工具条类型徽标 + `仅行情`，下单票 `仅行情` 并全部禁用。

### 14.2 交易所 API 凭证与运行时切换

- 设置→交易所 API（`SettingsDialog` 8 页之一）→ `NativeBridge.exchange_settings/save_exchange_settings/test_exchange_connection` → `tradingflow/services/exchange_settings.py`：
  - `get_settings()` 只返回掩码/`has_*`；`save_settings_files()` 原子写 `secrets.local.json` 的 `okx_demo` 或 `okx_live`（保留其他键）；环境变量优先于文件。
  - `test_connection()` 用 `OverlaySecretStore` 注入临时凭证，不写文件、不保存、不下单；Paper 走本地；OKX 走轻量 `get_balance` 私有认证（loopback mock 验证签名/demo header/错误映射；**设置页 `测试连接` 的真实私有认证未验收（v3.2 直连只读已实测，未下单）**）。
  - live 模式下切换 adapter/env：controller 按新配置**重启实盘引擎**并**解除武装/停止自动交易**；**回测模式**仅保存（`applied=False`），切回 live 生效；需要确认框。密钥不进入日志/错误/响应。
- 与 `SecretStore` 兼容：支持嵌套 `okx_demo` / `okx_live`（新）与扁平环境变量键；`secrets.local.json` 从不随包。

### 14.3 智能体 API 与回测 AI 分析

```
BacktestTab「AI 分析」 → bridge.analyze_backtest(result, scheme_id) → services/ai_analysis.analyze_backtest()
   ├─ get_ai_settings(): ai.local.json + env (TRADINGFLOW_AI_API_KEY/BASE_URL/MODEL)
   ├─ build_analysis_prompt(): 只发送回测统计（指标/权益采样/交易摘要/近期样本）→ 不发账户/持仓/密钥/路径
   ├─ POST {base_url}/chat/completions （OpenAI 兼容；urllib，无重试）
   └─ 返回 analysis(Markdown)/model/elapsed_ms/usage/generated_at → AIAnalysisDialog（1020×760）
```

- 未配置 → 抛 `AI_NOT_CONFIGURED`，UI 弹 `尚未配置智能体 API` 指引，**不发请求**；超时 `AI_TIMEOUT`、请求失败 `AI_REQUEST_FAILED`、空响应 `AI_EMPTY` → 中文提示可重试；`AIAnalysisDialog` 安全 Markdown 渲染（`setMarkdown`，剥离图片/脚本/外链跳转；可切纯文本）、复制报告、保存 `.md`、缓存徽标。
- `BacktestTab` 按 `result_id` 缓存分析（有界）；点击异步 loading、防重入；不阻塞 UI、不改回测结果；`重新运行回测` 生成新 result_id 后再分析。
- **验证**：mock HTTP 成功/401/超时/未配置/空响应；**真实模型已验证（v4.1）**（用户自配模型成功生成回测 AI 分析）；提示词含“仅基于回测统计、不构成投资建议、合成数据不得当真实表现”；输出质量因模型而异，需复核。

### 14.4 延迟观测、布局与独立窗口

- `snapshot.api_latency_ms`（1 位小数）、`api_latency_source`（`OKX REST` / `Paper 本地` / `回测离线` / `未连接`）、`api_latency_at_ms`、`api_latency_ok` 由 controller `_apply_latency_fields()` 按真实请求/本地请求耗时写入（非固定值）；`MainWindow._sync_latency_badge()` 渲染 footer 最右角标（OKX ≤300 绿 / ≤800 橙 / >800 红；Paper 绿但注明不代表真实网络；回测离线灰；无值 `API 延迟 —`；tooltip 来源/更新时间）。
- **布局**：`root_splitter`（Watchlist | center | OrderPanel）与 `center_splitter`（Chart | Dock）均 7px 手柄；拖动写 `ui.layout`（`watchlist_width`/`order_panel_width`/`dock_height`，520ms 防抖）；Dock 默认 330（旧 232→330），回测报告自动 380（用户拖动后以用户为准），离开恢复。
- **独立窗口**：`card_windows.CardWindow`（四卡独立页；回测 1360×880，其余约 1100×720–780）；`ChartPopout`/Watchlist/OrderPanel 为 reparent（同控件），关闭回原布局；重复 `⧉` 聚焦已有窗；独立窗关闭不影响主程序；主窗口关闭时统一清理（`_close_popout` 等）。

## 15. v3 图表增量（2026-12-26）

### 15.1 价格范围（Y 轴基准）与视图映射

- `MarketChart._kline_view(layout)` 统一推导坐标映射（绘制/交互共用）。`price_range_mode`（`ui.chart`，默认 `locked`）：
  - `locked`（默认，锁定初始区间）：`_compute_locked_range()` 按**默认可见窗口**（打开/重置/切标的周期模式后的初始视窗）的 `low/high` + `span*0.08` padding 计算并缓存（`_locked_range/_locked_range_key`）；`_get_locked_range()` 在锁定后新到达/仍在形成的 bar high/low 超出时**只扩展**（`lo_all-pad..hi_all+pad`），不收缩；旧历史不触发；平移/时间缩放/实体宽度/副图参数不触发重算；`reset_view`、切 symbol/timeframe/mode、从 `all`/`visible` 切回 `locked` 会清空缓存重新锁定。
  - `all`（全部数据固定）：`window = 全部已加载 K 线`；`lo/hi = min(low)/max(high)`；`pad = (hi-lo)*0.08`；`base_lo/hi = lo-pad / hi+pad`（历史极值可能压缩近端 K 线）。
  - `visible`（可见范围，旧行为）：`window = 当前可见 [i0..i1]`，平移/时间缩放会改变 `base_scale` → K 线纵向比例变化。
  - 通用：`base_scale = price_rect.height()/(base_hi-base_lo)`；`scale = base_scale * price_zoom`；`shift = price_shift_px + price_anchor_px`。
- **横向平移（`right_offset`）与时间缩放（`spacing`）不进入 `locked`/`all` 的基准范围** → 默认模式（locked）下同一根 K 线高度不变；`price_zoom`（Y 轴滚轮）、`price_shift_px`（Y 拖拽）、`_price_anchor_px`（Y 缩放锚定）与双击/`R` 重置语义不变；`apply_ui_config` 保留当前视图并重算/重绘（`locked↔all/visible` 切换时按代码重置/重锁定）；`set_symbol`/`set_timeframe`/`set_mode` 仍重置视图（`price_zoom` 等）。
- `MarketChart.price_range_mode()` 只读属性供 QA/设置摘要；`_kline_view()` 返回 `base_lo/base_hi/range_mode/base_scale/scale/shift` 便于断言。

### 15.2 本地指标计算（无第三方指标请求）

- `tradingflow/native/chart.py` 纯函数：`_sma/_ema_series/_boll_series/_macd_series/_rsi_series/_kdj_series/_atr_series`；`_recompute_indicators()` 在 K 线/配置变化时 O(n) 重算；`indicator_snapshot(index)` 返回 `{index,time,incomplete,ma,ema,boll,macd,rsi,kdj,atr}`（不足周期 `None`）供 QA。
- 主图：`show_ma`（默认 true，`ma_periods`）、`show_ema`（默认 false，`ema_periods`）、`show_boll`（默认 false，`boll_period=20`/`boll_mult=2.0`）；副图：`sub_indicator` 默认 `macd`，可 `rsi`/`kdj`/`atr`/`none`；参数 `macd_fast/slow/signal=12/26/9`、`rsi_period=14`、`kdj_period=9/kdj_k_period=3/kdj_d_period=3`、`atr_period=14`。所有数据来自 `bridge.klines`（OKX 公共 API 仅 OHLCV）；**不发任何网络请求**。
- 绘制：主图叠加 MA/EMA/BOLL（上/中/下轨）；副图位于成交量下方，与主图同 x 轴与右轴；MACD 柱 `DIF-DEA`（不乘 2）+ DIF/DEA 线 + 零轴；RSI 0–100 坐标 + 30/70 虚线 + 50 中线；KDJ K/D/J 三线；ATR 曲线；各带独立 header 与数值；数据不足 `—`。

### 15.3 悬停 OHLC 与未完成 K 线

- `_hover_pos` → `_hover_from_pos(view, layout, pos)` 得 `hover["index"]` → `_kline_legend_rows(width, hover_idx)`；无悬停时 `idx = n-1`（最新）；鼠标离开（`leaveEvent`/移出绘图区）清空 `_hover_pos` → 图例回到最新。
- 图例显示 `symbol/timeframe/source badge/time` + `开/高/低/收`（窄宽度 `O/H/L/C`）+ `涨跌(% 与绝对值)`/`振幅`/`成交量` + MA/EMA/BOLL 当前值/ `—`；副图 header 用同一 `hover_idx`。
- `is_bar_incomplete(index)`：仅最后一根且 `mode != backtest` 才可能为真；优先级：`bar.confirm`（0/1、false/true）→ `bar.complete` → `bar.time + tf_ms > now`（`now` 优先 `kline_meta.server_time_ms`，否则本机时钟）。为真时**不绘制“收”字段**，改 `未完成 · 形成中` 徽标；回测恒为 False；结算/刷新后若跨过收盘点会自动重绘为完成（`_emit_crosshair_payload`）。`indicator_snapshot.incomplete` 可断言。

### 15.4 `指标设置` 流程

```
MainWindow「⚙ 指标」→ IndicatorSettingsDialog(bridge, ui, chart)   [tradingflow/native/indicator_dialog.py]
  ├─ 读取 ui.chart → 初始化 MA/EMA/BOLL、副图、价格范围控件
  ├─ 应用：build_patch() 校验（周期列表/MACD 慢>快/范围…）→ bridge.update_ui({"chart": chart_cfg})
  │          → 写 <data_dir>/config/ui.json；chart.apply_ui_config(ui) 即时重绘
  ├─ applied(new_ui) 信号 → MainWindow._on_indicators_applied() → apply_ui_config / 同步按钮与摘要
  └─ 恢复默认（仅控件）/ 取消（不保存）/ 应用（保持打开）/ 应用并关闭
```

- 新键全部落 `ui.chart`（见 04 §14）；`IndicatorSettingsDialog` 约 620×640（可滚动），校验失败红条、不关闭、不丢输入；`恢复默认` 不写文件直到 `应用`；`bridge.update_ui` 是唯一持久化路径（不直接写文件）。
- UI 同步：`MainWindow._sync_indicator_button()` tooltip 显示当前摘要（例如 `MA 5/10/20 · EMA 关闭 · BOLL 关闭 · 副图 MACD 12/26/9 · 价格范围 锁定初始区间`）；设置→图表与帮助（`F1`）新增说明；图表指标**不参与**策略/因子/回测（`FactorEngine` 独立）。
- 验证：`shell T13 指标设置 59/59` + v2 323/323 回归；**T14 图表 v3 真联调断言已通过**；chart `v3_checks 197/197`、`run_checks 206/206`、`edge_cases 100/100`、lead `QA14 14/14`、`QA17 17/17`（以 `.tools` 报告为准）；native shell v3 时点 419/419，v4 最终 **531/531 PASS**（T1–T16；T15 50、T16 62；v3 419 回归全过）；studio v4 **413/413**；chart v6 all-history 90/90 + 旧 v5 153/153；v3 时点全量 pytest 271 passed（v4 当前 327）。

## 16. v4 增量架构（AI 工作室 / 图形化关联 / AI 自定义指标 / 杠杆同步）

### 16.1 组件与数据流

| 组件 | 路径 | 职责 |
|---|---|---|
| 安全公式引擎 | `tradingflow/indicators/custom_formula.py` | `validate_custom_indicator` / `normalize_custom_indicator` / `evaluate_custom_indicator`；白名单 AST，不 `eval/exec`；变量 OHLCV、函数白名单、周期整数字面量、1–3 公式、expr≤300、name≤24；warmup/除零/非有限→`None`；不抛异常 |
| AI 工作室服务 | `tradingflow/services/ai_studio.py` | `generate_custom_indicator(config_dir, payload)`：自然语言 4–500 字 → AI JSON → 严格 DSL 校验/归一化（失败重试 1 次），或 `demo=True` 本地模板；只返回 indicator，不写 `ui.json`。`optimize_scheme(controller, payload)`：当前草稿 + 可选目标（≤500）+ 可选回测摘要 → `proposal.{scheme,summary,changes,warnings}`；硬校验（id 不改、schema_version=1、未知 indicator/factor/op/非有限 right/参数越界拒绝）；不保存；`demo=True` 本地确定性微调 |
| 桥接/控制器 | `NativeBridge.ai_generate_indicator` / `ai_optimize_scheme`；`AppController.generate_custom_indicator` / `optimize_scheme` | 仅原生 UI 路径；**未新增 HTTP API 路由**；错误为 `LiveError`（`INVALID_ARGUMENT` 400 / `AI_NOT_CONFIGURED` 400 / `AI_TIMEOUT` 504 / `AI_REQUEST_FAILED` 502 / `AI_INVALID_RESPONSE` / `AI_INVALID_INDICATOR` 502，details 不泄密钥/原始响应） |
| AI 自定义指标 UI | `tradingflow/native/ai_indicator_dialog.py`（`AICustomIndicatorDialog`，720×720，可滚动）+ `indicator_dialog.py` 入口 `✨ AI 自定义指标…` + `main_window._open_ai_indicator_dialog` | 已添加列表（启用/停用/删除即时写 `ui.chart.custom_indicators` → `bridge.update_ui` → chart 重绘）；描述→生成/本地演示/本地示例→预览→`添加到图表`；未配置 AI 指引；防重入；`changed` 信号；仅显示/研究参考 |
| AI 优化 UI | `tradingflow/native/studio_ai.py`（`AIOptimizeDialog`，约 920×760，最小 760×560） | 目标≤500 字 + 可选最近回测；`bridge.ai_optimize_scheme`；摘要/diff/warnings/概览+JSON；`应用到草稿` → `FactorStudioDialog._apply_ai_proposal`（保留 id、仅改草稿、不保存/不回测/不下单）；未配置提示 + `本地演示优化（非 AI）`（`demo:true`，`本地演示提案（非真实 AI 模型）`） |
| 图形化关联 | `tradingflow/native/studio_graph.py`（`SignalGraphEditor`）+ `studio.py` | 第 4 Tab（JSON 仍第 3 Tab）；信号根→ALL/ANY/NOT→叶子；因子节点；拖拽/Inspector/自动布局；`signalsChanged` → `_apply_signals` 写 `draft.signals` 并刷新信号逻辑/JSON/统计/图谱；嵌套 all/any/not；保留未知结构/未显示信号；>24 层或 >600 节点只读截断 |
| 图表渲染 | `tradingflow/native/chart.py` | 读取 `ui.chart.custom_indicators`；`overlay` 主图叠加 + `AI 自定义` 图例行；`oscillator` 共享紧凑副图 pane（内置副图下方/无内置副图时成交量下方；40–46px；零轴；header）；`indicator_snapshot()["custom"]`；禁用/非法静默跳过；不改 `locked` 价格基准；清空后布局/图例回旧版；配置变更保留视窗 |
| 杠杆同步 | `tradingflow/adapters/okx.py`（`get_leverages`/`_map_leverage_rows`/`_max_leverage_for`）；`tradingflow/live/engine.py`（`_refresh_leverages`/`_leverage_for`）；`order_panel.py`/`symbol_browser.py`/`controller._enrich_symbol_leverage_meta` | server 公共目录 `max_leverage` → catalog/列；`GET /account/leverage-info`（long/short/net；30s 缓存，并发 max 4）→ engine `leverage_map`（约 20s 刷新；失败保留旧值/告警）→ `snapshot.live.leverage_map`/`leverage_updated_at_ms`；按方向实际杠杆用于保证金预估/风控/`req.leverage`/策略手数/protective；Paper 5× 旧形状不变 |

### 16.2 关键安全/一致性约束

- **AI 不执行代码**：自定义指标只接受 `custom_formula` 白名单 DSL，后端校验后用自实现 AST 求值（无 `eval/exec`），图表只消费归一化 spec；恶意表达式（属性/下标/lambda/字符串/逻辑/关键字参数等）拒绝；v5.1 起单个比较合法（1.0/0.0，见 §16.11）；AI 返回非法 JSON/不符合 spec 最多修复重试 1 次，仍失败报错且不改 `ui.json`/草稿。
- **AI 不自动落盘/交易**：`generate_custom_indicator` 只返回 spec；用户 `添加到图表` 后由对话框经 `bridge.update_ui` 写 `ui.chart.custom_indicators`；`optimize_scheme` 只返回 `proposal`，`应用到草稿` 仅合并当前草稿并强制保留 id，不保存/不回测/不下单；发送给 AI 的不含 API Key/凭证（仅草稿/指标元数据/回测摘要），日志不写 key/原始敏感响应。
- **未配置与本地演示**：未配置 AI 时 `AI 生成`/`开始 AI 优化` 仍提示 `AI_NOT_CONFIGURED`，**绝不冒充 AI**；`demo=True` 必须显式触发（`本地演示生成（非 AI）` / `本地演示优化（非 AI）` / 本地示例），返回 `demo: true`、`model="local-demo"`、warnings；UI 显著标注“非真实 AI 模型/非 AI 生成”。
- **图形编辑一致性**：图谱编辑与 `draft.signals` 双向同步（`load_data` 重建；`signalsChanged` 统一落盘），JSON 源码/信号卡/统计同步；未知条件节点只读保留；所有保存仍走既有 `validate_scheme`/保存流程，不新增绕过路径。
- **杠杆一致性**：`max_leverage`（公共目录上限）与 `leverage`（账户实际）严格区分；`leverage_map` 仅 OKX 有数据时附加（Paper 旧 snapshot 形状不变）；失败保留旧值并告警；`_leverage_for(symbol, side)` 优先 long/short 再综合、未知回退 `risk.leverage`（Paper 5×）；`req.leverage` 与 risk/p margin/strategy lot 使用同一实际杠杆。

### 16.3 验证

- `tests/test_ai_studio.py` **39 passed**（公式 DSL 校验/数值/恶意输入；AI 生成与优化 mock/重试/未配置/错误映射；本地演示/兜底；proposal 校验/不保存）；`tests/test_leverage_sync.py` **17 passed**（映射/缓存/部分失败/并发/engine/TTL/方向杠杆/策略/保护/Paper 不变）。
- 全量 pytest **400 passed**（85.00s；旧 363 + `test_okx_datasource.py` 22 + `test_backtest_live_sync.py` 9 + `test_logging_buffer.py` 4 + `test_backtest.py` 2）；chart **v6 all-history 90/90** + 旧 v5 153/153 + v3 197/197 + run 206/206 + edge 100/100 + QA14/14 + QA17/17；native shell **743/743 PASS**（T1–T19；T1 63（全部历史按钮 +2）、T15 50、T16 62、T17 84、T18 88、T19 36；v3 419 回归全过）；studio v4.2 **316/316 PASS**（+v4.1 242、v4 413、legacy v1 166、v2 71；真实 AppController 集成 probe OK）。
- 真实只读实测：账户杠杆核心 6 标的 **3×**（long/short 均 3×，`max_leverage` 目录 100×/50×；未下单）；`get_leverages` 真实 live 只读成功；真实下单未验收；**真实 set-leverage 未执行**（只读 Key；FakeTransport/FakeBridge/单测验证）。**真实 AI 部分已验证**：用户自配模型生成 AI 自定义指标 SMC 结构区块与回测分析；lead 自配服务生成 formula 因子 `量价动量比` 并通过引擎校验/计算；AI 优化实模已实测通过，输出质量因模型而异。截图见 04 §16（v4.1 26–30、v4.2 31–36、v4.3 37–40、v4.4 41）。

### 16.4 v4.1 增量：AI 生成 formula 因子 & 杠杆悬浮设置

- **AI 生成因子链路**：`Studio 因子定义` → `FactorEditDialog(ai_mode=True)`（`✨ AI 生成因子`）或普通添加/编辑对话框 AI 区 → `bridge.ai_generate_factor({description 4–500, name?≤24, existing_factor_ids?, demo?})` → `AppController.generate_custom_factor` → `ai_studio.generate_factor(controller,payload)`。返回 `{ok, factor, rationale, model, elapsed_ms, generated_at, warnings, demo}`；`factor={id,name,kind:"formula",formula,description,enabled:true,source:"ai"}`（AI）或本地演示（`demo:true`、`model="local-demo"`、`warnings`）。服务端用 `_factor_user_prompt`（只含描述/名称/已有 ID，无 key/凭证）、`_FACTOR_SYSTEM_PROMPT`（单条 JSON、公式 DSL 硬约束）、`_factor_probe_errors`（真实 `FactorEngine.validate_scheme` probe）、修复重试 1 次；`AI_INVALID_FACTOR`/`AI_INVALID_RESPONSE` 等错误；**仅返回 factor，不写 draft、不保存、不自动回测**。UI 把结果填入名称/ID/公式/说明；用户手改并点 `添加因子`/`保存修改` 后才写入 `draft.factors`（未保存状态），保存/回测仍走既有流程。
- **formula 因子引擎**：`custom_formula.py` 增 `validate_formula_expr`/`evaluate_formula_expr`（复用同一白名单 AST 与数值函数实现）；`FactorEngine.is_formula_factor(factor)`（`kind=="formula"` 或非空 `formula`）；`validate_scheme` formula 分支：`kind` 只能 `formula`/省略、禁 `indicator`、禁非空 `params`、`formula` 必填且通过 DSL 校验；`compute_series` formula 分支：逐 bar 求值 `evaluate_formula_expr`（不调用 `IndicatorService`；输出长度不符抛 `FACTOR_FORMULA_OUTPUT_INVALID`；异常包装 `FACTOR_FORMULA_ERROR`）；`None` 保持 warmup。因子随机引用/信号/回测/图形关联/因子卡（`自定义公式` + `AI 生成`/`本地演示` 徽标）均复用既有因子管线；**AI 优化** `_formula_factor_list` 把既有 formula 因子传给 prompt，proposal 校验/合并保留；旧 indicator 因子校验/计算路径不变。
- **杠杆设置链路**：`OrderPanel` `ticketLeverageBadge.clicked → _open_leverage_popup` → `LeveragePopup`（`Popup|FramelessWindowHint`，400px；快捷倍数 `_quick_leverages(max)` 过滤 `[1,2,3,5,10,20,25,50,75,100]` 且含 max；自定义 `QSpinBox` 1..max；`leverageRequested`）→ `bridge.set_symbol_leverage({symbol,leverage})` → `controller.set_symbol_leverage`（`mode!="live"` → `WRONG_MODE`；engine 缺失 → `LIVE_ENGINE_UNAVAILABLE`）→ `LiveEngine.set_symbol_leverage`（active/tradable/1..max 整数校验；无 `set_leverage` 适配器 → `LEVERAGE_NOT_SUPPORTED`；异常映射+只读/权限提示）→ `OkxExchange.set_leverage`（`POST /account/set-leverage`：cross 合约级一次 `{instId,lever,mgnMode}` 无 posSide；isolated+long_short 两次；isolated net 一次；仅 SWAP/tradable；先校验后鉴权；sCode 错误映射；成功更新 adapter `_leverages_cache`）→ engine 仅成功更新 `leverage_map[sym]`/`leverage_updated_at_ms` 并写 system 日志 → 返回 `{ok,symbol,leverage,long,short,max_leverage,mgn_mode,leverage_map,leverage_updated_at_ms}`。UI 成功即时 patch snapshot/刷新账户区/徽标/保证金并关弹层；失败保留弹层 + 内联错误、不改 map、可重试（`WRONG_MODE`/`LEVERAGE_NOT_SUPPORTED`/权限等有专门文案，`_lev_sanitize` 脱敏）。
- **弹层环境模型**：`_leverage_popup_model()` 区分 `okx`（实际+可编辑）、`okx_unsynced`（默认+可编辑）、`paper`（固定 5×、禁用、不发请求）、`backtest`/`only`（不适用、禁用）；`leverage_map` 更新时同步弹层；`get_leverages` 只读同步仍走原 20s/30s 链路（核心 6 标的 long/short 3×）。
- **验证**：`test_formula_factor.py` 6（形状/校验/数值/不触碰 IndicatorService/端到端回测）；`test_ai_studio.py` 46（AI 生成因子 mock/重试/未配置/本地演示/优化兼容 formula）；`test_leverage_sync.py` 28（`set_leverage` payload/权限/缓存/失败保留/engine 语义）；全量 **400 passed**；native shell **743/743**（T1–T19；T1 63（全部历史按钮 +2）、T15 50、T16 62、T17 84、T18 88、T19 36）；studio v4.2 **316/316**；真实 AI 部分已验证（SMC 结构区块、回测分析、`量价动量比`；真实 AI 优化已实测通过）；真实 set-leverage 未执行（只读 Key/FakeTransport/FakeBridge）。

### 16.5 v4.2 增量：本地因子库 / 图形多选右键 / 回测范围 / K 线倒放

- **本地因子库**：`tradingflow/factors/library.py`（`FactorLibrary`，新增）——`<data>/factor_library/factors.json`（`schema_version=1`；`paths.library_dir`；与回测 results/ 同目录互不影响）；`list_factors/get_factor/save_factor/delete_factor/count/updated_at_ms/summary`；库条目=factor 定义（formula/builtin/external）+ `source`/`created_at_ms`/`updated_at_ms`/`tags`/`enabled`；`MAX_FACTORS=500`、`MAX_ENTRY_BYTES=4096`；原子写、写失败回滚；损坏文件保留原件并备份 `factors.json.corrupt-<ts>`，抛 `FACTOR_LIBRARY_READ_FAILED`；`id` 规则/缺省 `lib_*`、name 1–80、formula 用 `validate_formula_expr`+`evaluate_formula_expr`（600 根合成 K 线至少一个有效值）、builtin/external 用 FactorEngine 探针；错误 `FACTOR_LIBRARY_INVALID/LIMIT/READ_FAILED/WRITE_FAILED`。`AppController`：`list_factor_library/save_factor_library/delete_factor_library`；`generate_custom_factor` 成功后自动 `save_factor`（demo source=`local-demo`、真实 `ai`；结果带 `library_saved/library_factor/library_count/library_created`；失败只加 warning）；生成前合并库 id 避免覆盖；旧方案因子不自动入库。`NativeBridge` 三个方法；UI `FactorStudioDialog` 第 5 Tab `因子库`（搜索/保存全部/卡片/添加/编辑/删除）；`FactorEditDialog` `factorSaveToLibraryCb`（新建/AI 默认勾选）。
- **图形化关联多选右键**：`studio_graph.py` `FactorRelationPopup`（无边框 `Qt.Tool` + 应用级 eventFilter，Esc/外部点击关闭；`factorRelationPopup`）与 `SignalGraphEditor`：点击因子卡片多选（`_multi_factor_keys`、顺序、序号、点空白清空；仅因子卡片，不含叶）；`show_factor_relation_popup` → 恰好 2 个比较 6 项 `apply_factor_relation`（叶 `{left:A,op,right:{factor:B}}`）；≥2 个 `apply_factor_group`（AND/OR；每叶默认 `{left:fid,op:">",right:0}`；同模式根 append/展平，否则子组/包裹）；`_append_to_signal_root`；`_dispatch(focus)` 走 `signalsChanged` → studio `_apply_signals` 写 `draft.signals` 并刷新；不自动保存；禁用校验；不改其它信号。
- **回测范围**：`backtest_view.py`（`BT_RANGE_PRESETS=(1,3,7,14,30,90,180,365)`、`BT_RANGE_MIN_BARS=50`、`BT_RANGE_MAX_BARS=16000`、`DEFAULT=600`、`BT_RANGE_STEP=100`、`BT_RANGE_MAX_PRESET=-1`、`BT_RANGE_MAX_LABEL="16000 根（最大）"`；`_bt_clamp_bars/_bt_preset_bars/_bt_match_preset_days/_bt_range_estimate`；`BT_RANGE_TF_MINUTES`）；UI `btRangeCombo/btBarsSpin/btRangeDefaultBtn/btRangeHint`；预设换算 `clamp(round(days*1440/tf_min),50,16000)`（15m→[96,288,672,1344,2880,8640,16000,16000]；1h→[50,72,168,336,720,2160,4320,8760]；1d→[50,50,50,50,50,90,180,365]；预设 1/3/7/14/30/90/180/365 天 + `16000 根（最大）`）；改 spin 自动切自定义；运行中禁用；历史/刷新保留；切周期预设重算；`run_backtest` payload 加 `bars`；结果 `bars` 一致；`_update_header` 用 equity_curve 首末与 `result.bars` 显示实际 `区间 … · N 根`。
- **K 线倒放**：`chart.py`（v4.2；只读细节见 `.tools/native/chart/README.md`）：`_REPLAY_BASE_MS=600`、`_REPLAY_MIN_BARS=12`；`replay_active/replay_progress/replay_speed/replay_paused`；`start_reverse_replay/stop_replay/toggle_reverse_replay/pause_replay/resume_replay/step_replay/set_replay_speed`；`replayStateChanged` 信号；`_replay_full` 快照 + `_replay_count` 切片；**v5.2 回放指标即时演算**：每次前进/回退/自动 tick 重算全部内置+自定义/Pine 指标；开始时异步取 300 根旧方向预热（`_REPLAY_WARMUP_BARS=300`、`_request_replay_warmup`、`_indicator_context_bars`）；上下文=预热 300+可见，只截尾 n 根；不引用回放位置之后数据；退出清预热/恢复全量；倒放中 `_kline_view` 强制 `visible`、保存/恢复原 `locked` 区间与视窗；`_resolve_markers` cutoff 过滤（`_markers` 不删）；`_replay_pending_payload` 暂存 live/Paper 更新、退出落地；`reset_view/set_symbol/set_timeframe/set_mode/set_depth_mode/Esc/stop` 自动退出；`replayOverlay` 兼容对象名；**v5.2 控制条头部化**：`replay_rect`/`legend_w`/`legend_right`、`_position_replay_overlay`、紧凑文案、窄窗图例下方独占一行右对齐、不遮挡主图/副图/时间轴（不再贴底浮层）。`main_window.py` toolbar `chartReplayBtn`（倒放；checkable；`replayStateChanged` 同步；深度图提示）。**纯显示态，不改数据/回测/策略/下单**。
- **v4.2 验证/真实 API**：pytest **363**（90.24s；旧 351 + test_factor_library 12）；native shell **674/674**（T1–T18；T1 61 +2 倒放按钮、T15 50、T16 62、T17 84、T18 57）；studio v4.2 **316/316**（40.9s；旧 v4 413、v4.1 242、v1 166、v2 71；真实 AppController 集成 EXIT 0）；chart v5 replay **153/153** + 旧 v4 130/130、v3 197/197、run 206/206、edge 100/100、QA14 14/14、QA17 17/17；**真实 AI 优化已实测通过**（mean_reversion，3.7s，2 changes，`validate_scheme=[]`）；真实 live **武装/解除武装已实测**（`TRADINGFLOW_LIVE_CONFIRM=YES`；只读 Key；armed=True/auto_trading=False；解除成功；**未下任何真实订单**）；真实 set-leverage/真实下单未验收。

### 16.6 v4.3 增量：回测同步实盘 OKX 行情 & K 线全部历史

- **数据源 `okx`**：`tradingflow/datasources/okx_source.py`（新增，OkxKlineDataSource，内置 `okx`「OKX 实盘行情（同步实盘）」，is_demo=False）；公共行情 `/api/v5/market/candles`+`/history-candles`+`/public/instruments`（无 Key/不读 Key；复用 exchanges 的 environment/proxy/端点）；`config/data_sources.json` okx 块；`registry.list_sources()` 顺序 synthetic,jsonfile,sqlite,http,okx；`get_historical` 返回已收盘 K 线、`get_realtime` 含未收盘；成交量 ctVal best-effort；全量分页 `get_history_klines`（最新 300 + history-candles after，每页≤100，升序去重，限速≤18–20 req/2s，cancel/progress，max_bars=300000；DS 回测历史再剔除未收盘）；非 OKX all 上限 10000。
- **回测源解析**：`controller._resolve_backtest_source(explicit)` = 显式 → `backtest.json.source` →（adapter=okx 且有 okx 源）`okx` → `data_sources.active`；`get_backtest_source()` 返回 `{ok,source,display_name,is_demo,live_sync,auto,reason,adapter_id,options}`；`set_backtest_source({"source":"synthetic"|"okx"|"auto"})` 保存 `backtest.json.source`（auto→None）并清 klines 缓存；`bootstrap["backtest_source"]`；`run_backtest` payload 带 source，result 新 `source_display_name`/`source_is_demo`；`ai_analysis` prompt 非 demo 用 display_name/已收盘 K 线说明，不出现合成/仅功能验证。`backtest_view`：`btDataSourceLabel`/`btLiveSyncBadge`「● 同步实盘」，`_bt_source_state`（结果 source 优先，无结果用 get_backtest_source；历史按 result.source 切换）；`widgets.env_state` 读 `bootstrap.backtest_source` → 顶栏 pill `回测模式 · OKX 实盘同步`、页脚/dock note/popout 标题/确认框/下单侧栏回测徽标同步；深度图仍回测合成盘口。`BacktestTab` 回测源 label + 数据源切换；`run_backtest` 传 source。
- **全部历史（chart/controller）**：`ALL_HISTORY_MAX_BARS=300000`、`ALL_HISTORY_OTHER_SOURCE_CAP=10000`；`controller.get_klines` 支持 `limit="all"/"*"`（`all_history=True`；普通数值上限 300000；负数/0 仍 400）；`_load_klines` all-history 路径（OKX adapter `get_history_klines`；backtest 源；其它源安全回退 min(limit,10000)）；`chart.py`：`all_history_active/all_history_progress_text/all_history_loading`、`set_all_history/toggle_all_history`、`allHistoryStateChanged`、`_ALL_HISTORY_TIMEOUT_MS=900000`、`allHistoryBadge`、`_all_history_seq`、`_all_history_mode/loading/count/start`、`_request_klines` 发 `limit="all"`、加载中暂停 live 轮询、`_all_history_timeout_timer`、失败/空/超时退出、关闭重拉普通 limit、`reset_view` 不退出、切 symbol/tf/mode/depth 退出、与倒放兼容（`_replay_full`=全量）；`main_window` toolbar `chartAllHistoryBtn`（`allHistoryStateChanged` 同步）；`ui.chart.history_bars`/`backtest_chart_bars` 用户可设 1500（新装默认 420/600；clamp 300000）。
- **v4.3→v4.6 验证/真实 API（当前）**：pytest **400**（85.00s；旧 363 + test_okx_datasource 22 + test_backtest_live_sync 9 + test_logging_buffer 4 + test_backtest 2）；chart **v6 all-history 90/90**（v4.3.1 超时 900s）+ 旧 v5 153/153、v4 130、v3 197、run 206、edge 100、QA14/17；studio 316/316；native shell T1–T19 **743/743**（T1 63（全部历史 +2）、T18 88、T19 36）；真实 OKX 公共行情 28/28（回测 200 根/15m 3.18s、15 trades、-0.53%；native-shell 39 trades；1d 全量 2552 根 9.933s（串行）；15m 1500 根 4.842s；15m 全量实测 246,456 根/301.278 秒（5 分 01 秒）；并行策略：有效 target≥8,000 且周期≤1h（1m/5m/15m/1h）时间窗并行，4h/6h/12h/1d 串行；`limit≤1000` 走旧路径；1m/5m 截断 30 万预计约 6–7 分钟（未实跑）；1h 全量未实跑（按 16 窗估算约 1 分钟量级）；并行策略：有效 target≥8,000 且周期≤1h（1m/5m/15m/1h）时间窗并行，4h/6h/12h/1d 串行；`limit≤1000` 走旧路径；1m/5m 截断 30 万预计约 6–7 分钟（未实跑）；1h 全量未实跑（按 16 窗估算约 1 分钟量级））；未下单；无 Key 泄漏；真实下单/set-leverage 未验收。

### 16.7 v4.4 增量：回测范围 16,000 根 + 16k 拉取加速

- **范围**：`backtest_view.py` `BT_RANGE_PRESETS=(1,3,7,14,30,90,180,365)`、`BT_RANGE_MAX_PRESET=-1`、`BT_RANGE_MAX_LABEL="16000 根（最大）"`、`BT_RANGE_MIN_BARS=50`、`BT_RANGE_MAX_BARS=16000`、`BT_RANGE_DEFAULT_BARS=600`、`BT_RANGE_STEP=100`；`_bt_preset_bars`（-1→16000；`clamp(round(days*1440/tf_min),50,16000)`）、`_bt_clamp_bars`、`_bt_match_preset_days`（16000→-1）；`btBarsSpin` 50–16000 步进 100；combo 新增 90/180/365 天 + 最大预设；`16001` UI clamp 16000；默认 600；`_bt_range_estimate` 提示；`_on_run` payload `bars`。
- **后端/引擎**：`controller.run_backtest` `_int_arg(...,50,16000)`；`BacktestEngine.run` 10–16000；`bars=16001` → `INVALID_ARGUMENT`；结果 `bars=16000`、报告 `区间 … · 16000 根`；旧 1001 不再越界；无新源码/测试文件。
- **并行阈值**：`tradingflow/adapters/okx.py` `HISTORY_PARALLEL_MIN_BARS=8000`（旧 20000；8000 并行/7999 串行；周期≤1h；4h/6h/12h/1d 串行）；16000 根 15m → 8 窗×约 2000 根、约 161 次 history 请求；`HISTORY_PARALLEL_WORKERS=8`；`limit≤1000` 旧路径。
- **真实 16k 回测**：`mean_reversion` 15m 16000 根 × BTC/ETH/SOL/ADA、真实 OKX 公共行情：**184.5s**、bars=16000、source=okx、source_display_name OKX 实盘行情（同步实盘）、is_demo=False、**330 笔**、ret **-5.2851%**、warnings 13；历史 bars=16000；数据并行约 70–90s + 引擎约 100s；首次约 3 分钟；1m/5m 较慢；1d 约 2552 根按可用；非 OKX 合成也支持 16000；**回测 16k 与图表 all 300k/`backtest_chart_bars` 1500 独立**；共享限速，避免并发大回测/全量拉取（实测并发可 50011）。
- **验证（v4.4 时点；当前 v4.5 见 §16.8）**：pytest **393**（旧 363 + test_okx_datasource 22 + test_backtest_live_sync 8）；T18 **68/68**（+11）；全 T1–T19 **723/723**；chart v6 90、studio 316；真实 OKX 旧 28/28 + 16k 184.5s；**41-backtest-16000.png**。

### 16.8 v4.5 回测性能优化（日志批处理 / 行情缓存；GPU 未启用）

- **Profiling**：旧引擎耗时 **84% 是逐条同步日志 I/O**（4,000×4 根 39.7s 中约 33.5s logger；每类每次 open/stat/flush/close，40,000+ 调用）；因子/信号数学仅小头；GPU 无法加速日志；事件循环/风控/撮合必须顺序。
- **`tradingflow/logging.py` StructuredLogger**：按类别复用文件句柄、64KB 缓冲；≥64 条或 0.5s 或 ERROR/CRITICAL 立即 flush；`query()/close()` 与回测结束强制 flush；轮转/格式/内容不变；`AppController.shutdown` 调 flush+close；新增 `flush()/close()` 幂等。**16k×4 引擎纯计算 124.5s→14.9s（8.3×；duration_ms 123022→13537；同 FakeDs）**。
- **`BacktestEngine._history_cache`**：`(source,symbol,timeframe,bars)` → 已清洗 K 线；TTL 默认 300s（`backtest.history_cache_ttl_sec` 可调；0 关闭；最多 32 条）；同范围再次回测跳过网络；日志 `回测行情缓存命中：N/M 个标的（TTL 300s，跳过网络取数）`；不同 bars 不复用；线程锁保护。
- **真实 16k×4**：用户当前 mean_reversion「布林回归（波动收敛过滤版）」6 因子、15m、BTC/ETH/SOL/ADA、真实 OKX：**首跑 88.5s**（旧参考 166.7–184.5s；engine 8.7s）、**再次 20.7s（约 8×；缓存命中、无网络）**、bars=16000、source=okx、is_demo=False、**174 笔**、**-3.0553%**、无错误；首次网络约 68s（OKX 限速）；旧 166.7/184.5s 为旧方案/数据参照（保留）；174 笔为新方案。
- **GPU/多核评估**：RTX 2060 6GB、驱动 591.86/CUDA 13.1；无 CUDA 工具链/nvcc、无 CuPy/PyTorch；PyOpenCL 安装/驱动初始化未成功；数学/条件仅小头 → GPU/多核收益远小于日志优化；**未引入 GPU 运行时**（不增 100–200MB 包体/CUDA 风险）；GPU 路径未启用/未验收；后续可选 CuPy/OpenCL 算子（预计收益远小于本轮）。
- **验证（v4.5 时点）**：新增 `tests/test_logging_buffer.py` 4（缓冲 query 刷新/close 小缓冲/轮转/并发不丢不坏）；`tests/test_backtest_live_sync.py` 8→9（缓存复用）；pytest **398 / 77.40s**（393+4+1）；shell 723/chart 90/studio 316/41 图不变；快照/成交/风控/日志语义不变。

### 16.9 v4.6 回测输出：年化收益 / 多空分别盈利 / 12 指标卡

- **`backtest/metrics.py`**：`annualized_return_pct(initial, final, span_ms)`（几何 365 天/年；`YEAR_MS=365×86400000`；`MIN_ANNUALIZE_SPAN_MS=1 天`；<1 天/无效→None；final≤0→-100；expm1/log 溢出→None；round 4）；`period_days`（metrics 优先；旧结果用 equity_curve 首尾时间）；`result_period_days`/`result_annualized_return_pct`（旧结果回退：metrics 字段→initial/final+curve 首尾 span→period_days fallback）；`build_trade_metrics` 增 `long_profit`/`short_profit`（按 `side` 分组 pnl 求和；pnl 已扣费；合计=net_profit）、`long_winning_trades`/`short_winning_trades`、`long_win_rate_pct`/`short_win_rate_pct`；`result_long_short_stats(result)`（metrics 缺失→trades 回退；空结果默认 0）。
- **`backtest/engine.py`**：结果 metrics 写 `annualized_return_pct`、`period_days` 与 long/short 字段；span=首根→末根 equity_curve 时间差；不足 1 天写 null；旧结果/新结果统一经 helpers。
- **`services/ai_analysis.py`**：prompt 与 AI 报告元信息/导出带年化与多空盈利；旧结果回退；非 demo source 文案沿用。
- **`native/backtest_view.py`**：12 卡顺序 累计收益/年化收益/多仓盈利/空仓盈利/最大回撤/夏普比率/胜率/利润因子/交易次数/净利润/最终权益/手续费；`_update_info`/`full_markdown`/Toast 带年化；年化卡 `+2.07%`（sub `按 365 天/年 · 近 1500 天`；不足 1 天 `—`/`区间不足 1 天`）；多仓 sub `多单 28 笔 · 胜率 53.57%`、空仓 sub `空头持仓 30 笔 · 胜率 53.33%`；4×3 布局；1536/1366/1180 不溢出；旧结果回退；`native/order_panel.py` 侧栏摘要 tooltip 年化；`native/main_window.py` Toast/摘要。
- **真实示例**：`scheme_1196c9` EMA60/200 交叉离场、9000×4h、BTC+XAU、OKX：58 笔、+8.7969%（净 +8,796.95）、年化 +2.0730%→+2.07%、period 1499.8333 天、多仓 28 笔 +4,340.86（53.57%，15 胜）、空仓 30 笔 +4,456.09（53.33%，16 胜）；合计=net_profit；旧存结果→回退；截图 **42-annualized-return.png**。
- **测试**：`test_backtest.py` +2（`test_annualized_return_pct_formula_and_edges`、`test_long_short_profit_metrics_and_old_result_fallback`）；`test_api`/`test_backtest` metric key 列表与新一致性；pytest **400 passed**；T18 **88/88**、全 **743/743**；chart 90/studio 316 不变；41→42 图；无新源码/测试文件。

### 16.10 v5.0 增量：Pine v6 / 社区指标库 / 内置 43 / 因子公式库 / K 线缓存

- **Pine 引擎**（`tradingflow/indicators/pine_engine.py`，新增）：入口/旧子集解释器；扩展脚本分派 `pine_full`（§16.15）；`PINE_VERSION=6`、`PINE_MAX_CODE_LEN=0`（**0=不限；v5.2 起解除原 20,000**）、`PINE_MAX_LINES=20000`、`PINE_MAX_PLOTS=6`、`PINE_MAX_PLOT_TITLE_LEN=16`、`PINE_MAX_NAME_LEN=24`、`PINE_MAX_INPUTS=200`、`PINE_MAX_VARS=5000`、`PINE_MAX_NODES=200000`、`PINE_MAX_STATEMENTS=20000`、`PINE_MAX_DEPTH=80`、`PINE_MAX_BARS=20000`、`PINE_MAX_HISTORY=10000`、`PINE_TIME_BUDGET_SEC=15.0`；`validate_pine`/`normalize_pine_indicator`/`evaluate_pine_indicator`（不抛异常）；支持集见指南 §2（含 `ta.highestbars/lowestbars`；**v5.1 支持 `ta.supertrend`+2 变量元组解构**；仍不支持循环/自定义函数/`request`/`security`/对象数组/非 supertrend 元组/动态 plot 色/offset）；no-op `plotshape/plotchar/alertcondition/fill/bgcolor`。
- **社区指标库**（`community.py` + `community_library.json`，新增）：23 条（16 Pine + 7 JSON；实际 5 类）；字段 `{id,name,description,category,tags,kind,engine,pine_code?/formulas?,inputs?,source:"community",author:"TradingFlow Community",version:"1.0",order}`；`list_community_indicators/get_community_indicator/community_to_custom_spec/evaluate_community_indicator/community_outputs/community_inputs/community_ids`；只读随包；`plot_names` 运行时附加；加入图表转 spec：`source:"community"`、`community_id`、id `community_<id>` 去重。
- **custom_formula v5**：普通 formula spec 8 字段（id,name,description,kind,formulas,enabled,source,created_at_ms）；Pine spec 归一化含 `engine:"pine",pine_code,formulas,inputs`；`community("id","output"?,args...)`（args 仅数值字面量、按 inputs 顺序、可少不可多、范围/整型校验）；`hl2/hlc3/ohlc4`；`validate_custom_indicator` 分派；图表 JSON 与因子公式共用 DSL；`evaluate_custom_indicator`。
- **内置 43**（`builtin.py`）：旧 10 + 新 33（完整 ID/默认参数见指南 §6）；`BUILTIN_SPECS/BUILTIN_MAP`；chart 副图 12 项（旧 MACD/RSI/KDJ/ATR + 新 CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO）。
- **因子公式库**（`tradingflow/factors/formula_library.py`，新增）：`<data>/factor_library/formulas.json`，独立于 factors.json；`FactorFormulaLibrary`（list/save/delete/get/count/updated_at_ms/summary）；字段/限制/错误/损坏备份/原子写/200 条/name≤40/公式≤300/600 根探针；controller/bridge：`list_factor_formulas/save_factor_formula/delete_factor_formula/validate_factor_formula/preview_factor_formula`；UI `studio.py` 第 6 Tab `因子公式`（`FactorFormulaLibraryCard`、`FormulaSparkline`、原始/函数/社区卡片、`community(...)` 插入）、`FactorEditDialog` 的 `formula_lib_combo`；`community(...)` 由 FactorEngine 求值（含 `hl2/hlc3/ohlc4`）。
- **K 线缓存**（`tradingflow/klines_cache.py`，新增）：`KlineCacheStore/read_klines_cached/merge_klines/resolve_cache_settings`；路径/结构/新鲜度/增量 `gap+2`/`history_complete`/损坏回退/原子写/单飞/300k/256MB/配置 `data_sources.klines_cache`（默认 30s）；controller live 分支 + `okx_source`（回测/全部历史）接入；详见指南 §1.2 与 05 §3.17；真实本地优先回测 9000×4h×2 冷 26.12s/热 1.40s、16000×15m×1 冷 27.19s/热 4.51s（均 <30s）；4 标的 16k 冷启动约 65s（首次不可能 <30s；真实 16k×4 热未单独实测）；4h/6h/12h 并行（`HISTORY_PARALLEL_MAX_TF_MS=12h`）；详见 05 §3.17/07 §11.10。
- **AI**：`ai_studio.generate_custom_indicator` 支持 `format: auto|pine|json`、Pine/JSON 两种 schema、失败修复 1 次（`STUDIO_MAX_ATTEMPTS`）、`validate_custom_indicator` 校验、demo 非 AI；UI `AICustomIndicatorDialog` 3 Tab + 编辑器 + 社区库。
- **回测本地优先 + 时间区间（v5.0）**：`prepare_backtest_data`（下载/增量同步到 `klines_cache`）；`run_backtest(start_time/end_time, data_mode:"local")` 只读本地；BacktestTab 开始/结束时间区间、下载/同步、本地数据状态；区间已收盘 **10–16000** 校验（快照 bars 仍 50–16000）；`BacktestEngine` 剔除最新未完成 bar（`excluded_unfinished_bars`，`bars`=实际已收盘，本地/实时同过滤；`get_historical` 端 `end_time`）；报告 `区间`=所选区间；并行 `HISTORY_PARALLEL_MAX_TF_MS=12h`（≤12h 并行；1d 串行）；实测 9000×4h×2 冷 26.12s/热 1.40s、16000×15m×1 冷 27.19s/热 4.51s（均 <30s；4 标的 16k 冷启动约 65s/首次不可能 <30s）；真实 range 测试 `test_backtest_local_range` 7 项通过；`okx.py` 12h 内并行（4h 9000 约 96 请求/标的），`okx_source.py` cache/read-only/get_history_range；engine `cache_only`+未收盘剔除+混合历史短标的处理；（原目标）；`data_sources.klines_cache`；详见 05 §3.17 / 04 §7.2。
- **UI/文件**：`ai_indicator_dialog.py`、`indicator_dialog.py`、`chart.py`（新副图 8 项）、`studio.py`（因子公式）；新截图 43–47；新测试 `test_pine_indicators.py`、`test_community_indicators.py`、`test_custom_indicator_v5.py`、`test_builtin_v5.py`、`test_factor_formula_library.py`、`test_factor_community_call.py`；最终 pytest/T1–T19/chart/studio 数字。

> **v5.1 最终数字（2026-12-26）**：pytest **515 passed / 92.41s**（lead clean 全量 92.41s；独立复核 95.87s）、native shell **T1–T20 788/788**（T1 63、T16 62、T18 98、T19 36、T20 35；T18 88→98、T20 35；T1–T19 基线 743+10=753）、chart **v7 165/165**（+旧 v6 90/153/130/197/206/100/QA14/17/static217）、studio **v5 225/225**（+旧 v4.2 316/316、v4.1 242/242、v4 413/413）、**47 图**（43–45 shell 22:39、46/47 studio 22:49）。

### 16.11 v5.1 增量：Pine 官方 `ta.supertrend` + 元组解构 / 公式单个比较 / 因子公式页布局

- **Pine 引擎**（`pine_engine.py`）：新增 `ta.supertrend(factor, atrPeriod)` → `(supertrend, direction)` 与元组解构 `[st, dir] = ta.supertrend(...)`（顶层/`if` 块内；恰好 2 个不同变量；右侧必须 `ta.supertrend`；解构后普通变量可算术/比较/三元/plot/历史 `st[1]`）；`factor` 数值/表达式/input.float，`atrPeriod` 正整数常量/input.int/整数表达式；Wilder ATR（SMA seed，首值 index=`atrPeriod-1`）×factor；ATR 未就绪（index<`atrPeriod-1`）st/dir 均 na；`direction`：**-1=上升（等价 trend=1）、+1=下降（trend=-1）**；`st` 与显式 ATR bands/社区 `supertrend_atr` 逐值一致；与社区 `supertrend_direction` 有效区 `direction==-trend`（warmup 为 na vs -1）；320 根夹具 atrLen=10,mult=3：前 9 根 None、index9=115.76808491314304、index319=127.38422270997035、有效 311（-1:153/+1:158）。错误：`[st]`/`[a,b,c]`/`[a,b]=close`/`[st,st]`/`var [..]`/`[st,1]`/10.5 或 0 的 atrPeriod/字符串 factor/1 或 3 参数 → 中文行号错；`x=ta.supertrend(...)` 单变量接收 plot 全 None。仍不支持：任意非 supertrend 元组、`for/while/switch`、自定义函数、`strategy`、`request.*`、`security()`、对象数组/map/UDT、动态 plot 色/offset。
- **custom_formula v5.1**：公式 DSL 支持**单个比较** `> >= < <= == !=` → `1.0/0.0`；任一侧 None→None；`(close>open)*10`、`close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close` 可；可算术/嵌套；**禁** `and/or/not`、链式 `a>b>c`、三元/`not`；因子公式、图表 JSON 指标、公式库共用；零新路由/配置。
- **UI**：`因子定义` 标题栏 `＋ 公式因子`（`addFormulaFactorBtn`，空表单进公式页）；因子公式页 v5.1 布局（QSplitter 可拖、名称/分类/说明拆两行、函数 6 列网格、社区 SuperTrend 卡片置顶）；运算符卡 12 个 `+ - * / ( ) > < >= <= == !=`；**FactorEditDialog ↔ 因子公式页联动**（8 原始数据/社区下拉/`保存到公式库`/`在因子公式页中打开…`；公式页 `保存并添加为因子`/`更新当前因子`）；FactorEditDialog 提示已更新单个比较；`ai_studio` prompt 同步 SuperTrend 官方写法/比较。**新增 48 图**（46/47 重拍 + `48-factor-edit-link.png`）。
- **测试**：`test_pine_indicators.py` 11（+2：官方元组逐值/错误）、`test_formula_comparison.py` 4（比较验证/拒绝逻辑链式/公式库+客户端校验）；pytest 515；T1–T20 788、chart v7 165、studio v5.1 381/381；**48 图**；verify 48，`SOURCE_REQUIRED` 增 `tests/test_formula_comparison.py`/新联动测试（packaging 负责）；`test_ai_studio.py` 更新比较合法与 Pine 格式/演示断言（数量不变）。

> **v5.1 当前数字**：pytest **515 passed**（509+2 Pine+4 comparison；lead clean 全量 92.41s；独立复核 95.87s）、native shell **T1–T20 788/788**、chart **v7 165/165**、studio **v5.1 381/381**、**48 图**。

- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **`pine_engine.py` 常量**：`PINE_MAX_CODE_LEN=0`（**0=不限；解除原 20,000**）、`PINE_MAX_LINES=20000`（原 1200）、`PINE_MAX_INPUTS=200`（原 12）、`PINE_MAX_VARS=5000`（原 120）、`PINE_MAX_NODES=200000`（原 5000）、`PINE_MAX_STATEMENTS=20000`（原 600）、`PINE_MAX_DEPTH=80`（原 40）、`PINE_TIME_BUDGET_SEC=15.0`（原 8.0）；`PLOTS=6`、`PLOT_TITLE_LEN=16`、`NAME_LEN=24`、`BARS=20000`、`HISTORY=10000` 不变。旧“代码过长/行数过多/变量过多”解除；极端结构仍宽松拦截。AI Pine prompt 同步“代码长度不限（15s 预算/宽松结构上限保护）”。
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。
- **测试**：`test_pine_indicators.py` **13 passed**（原 11；旧 char-limit 断言改长脚本 >31k、900 变量、>1000 行校验+计算；新增 `test_v52_smc_actual_file_no_longer_blocked_by_character_limit`：读实际 SMC 文件，不再报“过长/行数过多”，仍有子集错误）；full pytest 当前 **550 passed / 103.28s**（lead 最终复跑；原 521 全过；521+29；v5.2 已最终重建（2026-12-27 第 2 次），已最终重建（2026-12-27 第 2 次）；最终构建为准）；T1–T20 801（T11 44；T18 104；T20 35；T21 32；T22 10；T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0；=T1–T20 801 + T21 32 + T22 10 + T23 23））、studio 381、chart 165、48 图不变；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**。

- **回测页整页滚动 / 小窗适配（v5.2 第二项）**：`backtest_view.py` 整个回测页（头部 + 回测范围/时间控件 + 指标+图表+交易表）包进同一外层 `QScrollArea`（`page_scroll`，覆盖整个 Y 轴）；内层 `report_scroll` 仅为兼容别名；横向 `AsNeeded`；`BacktestTab.minimumSizeHint` 60×60；`resizeEvent` 用页面宽度；空态/新结果回到整页顶部。`main_window.py` 独立回测窗最小 **900×600 → 640×360**（默认 1360×880 不变）。实测：1071×367 header 完整 `(0,0,1061,195)`、`vmax=920→实际608`（不同数据）、`hmax=0`、滚到底到交易明细；800×420 `hmax=0`；640×400 `hmax=56`（横滚兜底）；独立窗 640×360、缩 1071×367 成功；极窄（<约 686 宽）横向兜底不裁切；不回退强制缩放/裁切。**T18 新增 6 项 → 104/104；T1–T20 801（T20 35）**；chart 165、studio 381、48 图不变（无新截图）。

> **v5.2 当前数字（2026-12-28 最终重建（v5.2.1））**：pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（lead 最终复跑；原 521 全过；`test_pine_indicators.py` 13；已最终重建（2026-12-27 第 2 次），最终构建为准）；T1–T20 801（T11 44；T18 104；T20 35；T21 32；T22 10；T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0；=T1–T20 801 + T21 32 + T22 10 + T23 23））、chart v7 165、studio v5.1 381/381、48 图不变；已最终重建（2026-12-27 第 2 次）。

### 16.13 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：风控设置中心 / 独立窗口自动最小化 / 回放 UI 头部化与指标即时演算

- **风控设置中心（第 3 项）**：`设置 → 风险提示` 改为可编辑（第 7 页；交易侧栏「风控设置」快捷按钮 `initial_page=6`）。22 项 = 17 个 `RiskSlider`+17 数值输入+3 开关+2 枚举下拉（新 `tradingflow/native/risk_settings.py`，滚轮/拖动/键盘、分区色带、刻度、OKX/推荐标记）+数字框+3 开关；`riskSaveBtn`/`riskLockBtn`/`risk_lock_state_label`/`risk_locked_notice`/`risk_msg_label`。OKX 单笔 60 次/2 秒≈30 次/秒（官方 2026-12-27 核对；批量 300/2s、子账户 1000/2s、跟单 4/2s 以官方为准）；本地每秒上限账户级跨标的 1 秒滑窗 1–30、**硬顶 30、默认/推荐 24（80% 余量）**；每分钟 1–3600；不是交易所限速替代，不适用跟单/做市商。`RiskManager` 新 `max_orders_per_second`/滑窗/`RISK_RATE_LIMIT`/`reduce_only` 豁免/`apply_config`；`snapshot` 新增 `orders_last_second`、limits；`config/risk.json` 模板 `max_orders_per_second:24`、`locked:false`（旧用户缺省 24/未锁）；`tradingflow/risk/schema.py` 校验。API：`GET /api/risk/settings`、`PUT|POST /api/risk/settings`、`POST /api/risk/lock`；Bridge `get_risk_settings`/`update_risk_settings`/`set_risk_lock`。保存写 `config/risk.json`、live `engine.risk.apply_config()`、`backtest_engine.risk_config` 同步（**无需重启**）；非法 400、锁定改参 409 `RISK_LOCKED`；锁持久化、解锁确认、锁定前自动保存、锁定后控件/滚轮/保存禁用；主窗徽标/页脚「风控已锁定」/「风控正常」；`reset_risk` 锁定期仍可用；主窗保存并应用未锁时也保存风控（校验失败整体不保存）。
- **独立窗口（第 4 项）**：`main_window.py`：`_popped_dock`/`_dock_popped`/`_on_dock_popout_opened`/`_restore_dock_after_popout`/`_restore_center_after_chart_popout`/`_apply_layout_sizes`/`_on_popout_closed`/`_reset_panel_layout`。自选/交易关闭恢复默认 258/334 并持久化；图表独立无占位条（`_chart_placeholder` 不再创建）、`chart_column` 隐藏、dock 占满中心、关闭恢复 330/380；底部页签独立 dock 折叠 34px、禁展开、关闭最后一个恢复默认 330/380 与按钮。**T11 44**（+7）、T1 63/T4 29/T5 23/T7 24/T14 33/T18 104。
- **回放 UI+指标（第 5 项）**：`chart.py` `replay_rect`/`legend_w`/`legend_right`/`_position_replay_overlay`、紧凑文案、`_indicator_context_bars`、`_request_replay_warmup`、`_on_replay_warmup_ok`、`_recompute_indicators` 尾截、custom context/尾截；`_REPLAY_WARMUP_BARS=300`、`bridge.klines(limit=n+320)` 异步预热（只算指标/不显示/不计进度；all-history 或 ≥5000 跳过）；上下文=300+可见，只截尾 n 根、无未来；退出清预热恢复全量。**T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12**（回放 14 项）；pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（521+29；lead 最终复跑）；**T21 32、T11 44、T18 104、T1–T20 801、T1–T21 833、T22 10、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**；chart 165、studio 381、48 图不变；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

### 16.14 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：EquityCurveWidget 多空开平点 + 上方多空持仓事件带

- **位置/只读**：`tradingflow/native/backtest_view.py` 的 `EquityCurveWidget`（QPainter 自绘）；只读 `result["trades"]`，不改回测/交易数据；`_trade_events`（最多 **800** 笔，按 entry_time 排序；`side` long/short 兼容 buy/sell/中文，忽略未知方向/非法时间/完全在权益时间范围外交易；同 bar 多事件/同时开平均支持）。
- **事件带**：`has_trades = bool(_trade_events)`；`lane_h=25.0`（无交易 0）、`plot_top = 30.0 + (lane_h + 5.0 if has_trades else 0.0)` → 有交易 plot.top=60、无交易仍 30；事件带位于 plot 上方（`lane.bottom≤plot.top`），不压曲线/回撤/最大回撤 badge；上排绿=多头区间、下排红=空头区间；entry→exit 同色圆头 4px 粗线+开/平端帽；左侧「多」「空」；图例 `多(上) ▲◆`/`空(下) ▼◆`（<760 `多 ▲◆`/`空 ▼◆`）。
- **曲线标记**：多开=绿实心▲（朝上）、空开=红实心▼（朝下）、多平/空平=同方向色实心◆（白描边+白芯）；每笔 2 点=2×事件数；x 按时间线性、y 按权益曲线插值。
- **hover**：开/平 bar 原浮层（权益/回撤/基准）增「事件」行 `多开 @ 价格`/`多平 +x USDT`/`空开 @ 价格`/`空平 -x USDT`（同方向色）；其余 bar 不变；十字/高亮/最大回撤标注保留；tooltip 说明蓝线=策略权益、上方色带=多/空区间、▲/▼=入场、◆=离场。
- **悬停健壮性 / 绘制异常处理（v5.2 代码修复）**：修复 `EquityCurveWidget` 既有隐患——有 benchmark 时 `_paint_hover` 使用未定义 `self._y_min/_y_max` → `AttributeError`；`paintEvent` 无 finally 结束 QPainter → `QBackingStore::endPaint() called with active painter` 并可能退出。现：初始化 `_y_min/_y_max/_paint_error`；paint 计算 y 范围后写入；`paintEvent` 实际绘制在 `_paint_equity(painter,event)`，`try/except/finally` **始终 `painter.end()`**；异常清空/记录 `_paint_error` 并退化绘制「权益曲线绘制异常：…」提示，不再泄漏 active painter/崩溃；正常路径无行为变化。回归：T22 合成曲线 + benchmark，hover idx=30 验证 `_paint_error==""` 且 `_y_min/_y_max` 正常；真实回测报告（含基准线）hover 中段无异常、widget 存活。**T22 9→10；T1–T22 842→843（T1–T21 833 + T22 10）；T18 104/104 复跑；pytest 521 不变（GUI 走 T22；`tests/test_backtest.py` 17 passed）**。源码版 `python main.py --data-dir var/source-v52/data` 成功启动保持运行（标题 `TradingFlow · 量化终端`、无 paint 错误、侧栏「风控设置」可见、OKX 实盘/原方案加载正常）。
- **兼容/测试**：无 trades/空 trades/旧结果无事件带/无标记、plot.top 仍 30；无效 trades 静默跳过；原权益曲线/最大回撤/基准/图例四项不变。**T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12**（合成 2 笔、无效项忽略、`lane.bottom≤plot.top`/`plot.top≥59.5`、像素上绿下红、4 标记、hover 10/30/40/70、事件行、旧结果兼容、真实 `BacktestTab.equity_widget` 集成）；T22 约 3.2s；**T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**；pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（最终复跑；原 521 全过）；chart 165、studio 381、48 图不变；lead 验证图不加入 docs；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

### 16.15 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：完整 Pine v6 + K 线绘图对象（pine_full / pine_drawings；SMC 已验证）

- **第 7 项**：新增 `tradingflow/indicators/pine_full.py`（约 5.4k 行；`prepare_full/validate_full/normalize_full/evaluate_full/is_extended_script`）与 `tradingflow/native/pine_drawings.py`；`pine_engine` 按 `is_extended_pine` 分派（旧子集仍走旧解释器，`ta.supertrend`/元组/公式比较/社区 23 条逐值不变；新完整引擎覆盖 UDT/数组/用户函数/for·while/switch/break·continue/typed decl/动态历史/完整内置/绘图对象）。
- **完整 Pine**：`type` UDT（嵌套/别名/`.new()`/字段读写）；`array.new<T>`/`array.from`/size/get/push/pop/unshift/remove/clear 等；typed 用户函数（最后表达式返回、读改全局/对象）；`for i=a to b [by]`/`for x in arr`/`while`/break/continue/`switch`（表达式/语句）；`var` 持久（含对象/数组/table/块内 var）；历史 `[n]`（内置+顶层/动态）；三元/命名参数；`ta.atr/pivothigh/pivotlow/crossover/crossunder`、math.*、`str.tostring(…,format.mintick)`、`timeframe.in_seconds/change/isintraday`、`barstate.islast/isintraday`、`syminfo.mintick`、`color(na)/color.new`、8 位 hex、size/position/label.style/line.style/text/shape/location/format 常量；`input.int/float/bool/string/color`（含 options/group 忽略）。
- **K 线绘图对象**：`label.new`（style_label_down/up/left/right、textcolor、tooltip、`.delete()/set_*`；color=na 纯文字（无框/无底/无箭头，1px 自适应细描边））；`box.new`（bgcolor/border_color/border_width/text/对齐 + get/set/delete）；`line.new`（color/style/width + delete/set）；`table.new/cell/merge_cells`（四角定位/合并/对齐/背景/边框）；`plotshape`（上/下/三角/菱形/圆/方、offset）；`bgcolor`（逐 bar；多个调用合并）；`alertcondition` no-op。只输出未删除对象、按创建顺序；对象可跨 bar 修改。分层渲染：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（背景层；价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；右轴阈值标签在原生轴刻度之后、最新价/悬停标签之前绘制；主图区域裁剪；单个对象异常不影响其他；缓存数据/配置/清空重置；回放按进度裁剪（预热 300 不显示、x≥0、plotshape/bgcolor 长度=可见根数），退出恢复；`_paint_error` 为空。
- **SMC Marks 实测**：`E:\\zhibiao\\SMC_Terminology_marks.pine`（31,085 B/570 行/31,082 字符；© kxngHADES / SMC Marks Free Use License）**`validate_pine` 通过（0 错误）**；`normalize` → engine=pine/kind=overlay/**formulas=[]**/inputs **53**（int6/float5/bool14/string6/color22）/has_drawings=true/drawing_kinds=`labels,boxes,lines,tables,bgcolor,plotshapes`；运行 **420 bars 0.59s** → labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；**600 bars 0.80s** → 41/6/17/1/2/600；全可视化 420 bars **0.65s** → 36/13/18/2（bg=420）/2。编辑器端到端（T23 真实 Qt）：校验通过（成功标签含 `绘图：label/box/line/table/bgcolor/plotshape`）→ 加入图表 → `ui.chart.custom_indicators` → 真实绘制 SMC 标签/结构线/OB/FVG/Range/Premium/Discount/Equilibrium/HOD/LOD/仪表盘表/Fractal/bgcolor；`_paint_error` 为空；移除清缓存；回放无异常。
- **视觉修订（参考图）：无边框价位矩形 / 右轴阈值同色 / K线文本无框无底**：① `label.new(... color=color(na))`（SMC 全部 label）→ **纯文字**：无圆角矩形、无背景、无箭头；按 label 样式（down/up/left/right/center）在锚点旁定位，文字加 **1px 自适应细描边**（亮字→深描边、暗字→浅描边；不是文本框/背景）；其它脚本显式不透明 label 颜色仍保留原药丸底（向后兼容）；表格仍保留**浅色卡片背景**（`panel_alt` + `border_light/border` + 圆角 4；SMC Dashboard 2×4 现移至**头部右侧预留区**，不遮 K 线；底部 glossary 表仍在主图旧定位；彩色单元→本体 up/down + 白字，中性→text/text_secondary）；矩形内文字（Demand OB/FVG）仍显示。② SMC `box.new(border_color=color(na))` 全无边框；`paint_pine_drawings` 拆 `background/foreground` 两层：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；box 仅填充，低 alpha 填充略提亮（alpha<90 → ×1.35+8，封顶 235）；box 文字移至前景层。③ **右轴上下阈值同步染色**：新 `pine_drawings.pine_axis_levels()`（由 boxes y1/y2 收集阈值；同价去重；颜色取 box bgcolor RGB；优先级=饱和度+有色文字+不透明度）+ `chart._paint_pine_axis_tags()`：右轴绘制与区域同色阈值标签（alpha 242；按亮度自动白/深色文字；原生轴刻度之后、**最新价/悬停标签之前**；阈值间距 **≥18.5px** 自动避让，优先红/绿供需/溢价折价等彩色阈值、其次中性灰，最多 **10** 个；距最新价标签 **<20px** 跳过防遮；记录 `_pine_axis_tags`；回放随 boxes 同步裁剪/更新）。SMC 默认输入实测右轴出现红/绿/灰阈值（premium/discount/equilibrium/range 等），当前价蓝标签与悬停标签正常。**T23 16→21（新增 5 项：boxes 全无 border_color；labels color=na 无 pill + tables 保留；`_pine_axis_tags` 非空/价格来自 box 上下阈值/颜色 RGB 匹配/≥2 彩色；阈值标签间距≥18px；避让最新价≥19px）；T23 23/23、T24 19/19、T25 18、T26 12/12 PASS（8.2s）；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准） 不变；T14/T21/T22/T18 不受影响；截图 lead 验证（`_pine_smc_window.png`、`_pine_smc_chart.png` 已更新），不加入 48 图。**
- **视觉修订第 2 轮（参考图）：右上角遮挡修复（表格移头部预留区）+ 本体主题配色映射 + 表格浅色卡片**：① 新增 `pine_drawings.pine_table_metrics()`（与绘制共用几何）；`chart._kline_layout` 为 **top_right Pine 表格预留头部右侧列**：`legend_w` 自动收窄、`legend_right` 止于表格左侧、`header_bottom/top` 下移、`price_rect` 从表格下方开始；`layout["pine_table_placements"]` 传给 `_paint_tables`。SMC Dashboard（2×4）现位于**图例右侧的头部卡片区**，不遮 K 线、HH/HL/BMS 标签、Upper/Lower Range/Premium/Equilibrium/Discount 文本、右轴阈值或最新价；宽 930/1536 实测 `table.bottom ≤ price_rect.top`、`table.x ≥ legend_right`；与回放条共存：宽图回放上/表下，窄图（回放换行）表上/回放下，`pine_table_placements` 不重叠；底部表格（glossary 默认关闭）与 top_left 表回退主图内旧定位。② **配色同步程序本体**：`pine_harmonize_color()` 按语义映射（红/粉→`down`，橙/黄→`warning`，绿/青绿→`up`，青/蓝→`accent`，紫/品红→`accent`，中性灰→`muted`/`text_secondary`；保留 alpha）到标签文字、价位矩形填充、结构线、plotshape、bgcolor、矩形内文字、右轴阈值标签、表格文字/单元格；SMC 霓虹色→本体 up/down/accent/warning；右轴阈值 app 色（如 `#D94A4F`/`#199C61`/`#7B8797`），最新价仍 app accent `#1F6FD6`；T23 断言 labels/boxes/axis tags 颜色 ⊆ 本体色板 {up,down,accent,warning,muted,text,text_secondary}。③ **表格浅色卡片**：深色 `#131722/#363a45` 表格 → 浅色 `panel_alt` 卡片 + `border_light/border` 边框 + 圆角 4；彩色单元格（Trend/Positive 等）→ 本体 up/down + 白字；中性文本 → text/text_secondary。其余保留：无边框价位矩形（背景层在蜡烛下、低 alpha 略提亮）、K 线文本纯文字无框无底无箭头+1px 自适应细描边、轴阈值避让（≥18.5px/≤10/距最新价<20px 跳过/最新价优先）、回放同步、移除指标清空、`_paint_error` 空；T14/T21 非 SMC 图不受影响。**T23 21→23（新增：配色同步本体色板；SMC 表格移出主图到头部预留区且不压 `price_rect`/不叠图例）+既有 21 项全过；T23 23/23、T24 19/19、T25 18、T26 12/12（7.4s）；T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=833+10+23）；T1–T22 843 不变；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（仅 GUI 绘制；test_pine_full 29、test_pine_indicators 13 不变）；chart 165、studio 381、48 图不变；截图 lead 验证 `_pine_smc_window.png` 已更新，不加入 docs。**
- **第 2 轮补充（纯文字标签重叠避让 / 配色阈值微调）**：`pine_drawings._paint_labels` 对稠密行情（如 1500 根 15m）的纯文字标签采用**近期优先（倒序绘制）**；与已绘标签矩形（外扩 2px）重叠的旧标签**自动隐藏**，避免 HH/HL/BMS/CHoCH 等堆叠遮挡。**只影响绘制层**——引擎 drawings 数据（T23 断言的 23 项数量/文本）、悬停事件、导出、回放计算均不变；显式带底色的 label 药丸不走此避让（仍照旧绘制）。`pine_harmonize_color` 绿/青绿→`up` 的上界由 **h<0.47 调为 h<0.50**：SMC `#089981`（bullCol / Trend Positive 表格）→本体 **up 绿 `#199C61`**（不再 accent 蓝）；青/蓝（`#00E5FF` BMS、`#4dd0e1` 等）h≥0.50 仍→accent；其余映射不变（红/粉→down、橙黄→warning、紫/品红→accent、中性→muted/text_secondary）。**T23 仍 23/23（8.4s）、T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T1–T22 843、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、chart 165、studio 381、48 图、T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24 不变。** 源码版最终代码重启验证：OKX 实盘 + SMC Marks 预加载、表格在头部浅色卡片（Trend/Positive 绿）、无框价位区、纯文字标签避让后更干净、右轴红/绿/灰阈值，无 paint/traceback；截图 `_pine_smc_window.png` / `_source_smc_runtime.webp` 已更新（仅 lead 验证，不加入 docs 48 图）。
- **边界**：V5.5 已支持 `strategy()`、`request.security` 与 `map`；仍不支持 `import/export/library`、`method`、`matrix`、`linefill/polyline`、`plotcandle/plotbar`、文件/网络；**扩展路径不支持 `ta.supertrend`/元组解构**（旧子集路径支持；勿混用）；绘图仅 overlay 主图；plot 1–6 且标题唯一（完整路径不套旧 16 字符上限）；允许 0 plot 纯绘图；15s、bars≤20000、inputs≤200、name≤24；`pivothigh/pivotlow` 严格极值、`switch` 赋值 arm、块内非 var 历史、bgcolor 合并、UTC 时间等已知偏差见指南 §2.8；不保证与 TradingView 逐值一致；**自定义指标仅显示/研究，不参与策略/回测/下单**。
- **数字**：**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（此前 521 + `test_pine_full` **29**；`test_pine_indicators` 13、两文件合跑 42 passed/7.14s；`test_custom_indicator_v5`+`test_native_core` 54 passed；`tests/test_backtest.py` 17 passed）；**T23 23/23、T24 19/19、T25 18、T26 12/12**（约 7.1s）；**T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（T1–T21 833 + T22 10 + T23 23；**lead 完整回归 T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）/866，失败 0**）；T22 10、T21 32、T18 104、T11 44、T20 35、T16 62、T7 24；chart 165、studio 381、**48 图不变**；`verify_dist.py` SOURCE_REQUIRED_FILES 已加 `pine_full.py`、`pine_drawings.py`、`tests/test_pine_full.py`；源码版启动/窗口/风控入口/数据加载已由 lead 验证；截图仅 lead 验证（`_pine_smc_window.png` 1536×864、`_pine_smc_chart.png`、`_pine_smc_replay.png`），不加入 docs；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**（2026-12-28 最终重建（v5.2.1））。

### 16.16 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：参考默认 / ⚙ 指标设置 / 独立设置窗口 / K线染色与颜色自定义

- **第 3 轮：参考默认开关 / 仪表盘 ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K线染色与颜色自定义**：
  - **参考默认**（新 `tradingflow/indicators/pine_presets.py`，`SMC_PRESET`/`smc_reference_defaults`，映射 SMC 53 输入）：旧 spec 没有 `input_values` → 评估时自动套预设；显式 `input_values` 尊重已保存值。**开**：Show HH/HL/LH/LL、Show BMS/CHoCH（原默认）、Show MBOS/iCHoCH、Show Order Blocks、Max Blocks=5、Show Equal Highs/Lows、Show Trading Range、Show Trend/Range Table；**关**：Show Premium/Discount/Equilibrium、Show FVG、Show HOD/LOD、Show HOW/LOW、Show Fractals、Show Glossary、Confirmed Swing Trend Background、Color Candles（应用级）；其它默认：Label Size=Small、Break Confirmation=Close、Mitigation=Close、Internal Period=5、Market Period=10、EQH/EQL 3/0.1、Table Top Right。与参考图（LuxAlgo SMC）差异：SMC 脚本无 Mode/Style/Color Candles/Strong·Weak High/Low/Internal vs Swing OB 双开关/双 Label Size/OB Filter/MTF；映射：Internal Structure→Show MBOS/iCHoCH、Swing Structure→HH/HL+BMS/CHoCH、Internal OB(5)→Show Order Blocks+Max Blocks 5（脚本单一 OB 开关/swing 突破来源）、EQH/EQL→Show Equal Highs/Lows、PD→Show Premium/Discount/Equilibrium（参考默认关）、FVG→Show FVG（关）、MTF→HOD/HOW（关）、Swings→Fractals（关）、Color Candles→应用级实体染色（关）、Strong/Weak→Show Trading Range 近似保留开。
  - **新默认统计**（`_smc_bars` 预设）：420 bars **0.59s** → labels **29**/boxes **6**/lines **13**/tables 1/plotshapes 2（series 全 false）/bgcolor 420（全 None）；600 bars **0.80s** → **41/6/17/1/2/600**；全可视化（预设+FVG+HOD+HOW+Fractals+Glossary+PD）420 bars **0.65s** → **36/13/18/2（bg=420）/2**。默认标签 HH/HL/BMS/MBOS/EQH/EQL/Upper/Lower Range；默认 boxes 5×Demand OB + Range；默认无 PD/FVG 等；旧 29/4/11、41/4/15、36/11/18 均为旧默认，已替换。`normalize_full` 保留输入 **group/tooltip/inline**（SMC 9 组：Market Structure (Swing)、Internal Structure (Minor)、Current Trading Range、Order Blocks、Imbalance、Liquidity、Session Levels、Fractals、Dashboard；`inputs[0].group` 等）与 **input_values**（53 长度/类型校验）、**color_candles**；metadata 精确断言更新（`test_pine_full` 仍 29 项）。
  - **仪表盘「⚙ 指标设置」→ 独立设置窗**：`chart.py` 新 `customIndicatorsChanged`；`_sync_pine_settings_buttons()` 在头部 top_right 表格左侧建 app 风格 QPushButton「⚙ 指标设置」（`objectName=pineIndicatorSettingsBtn`；tooltip；随窗口/启用状态同步；`_kline_layout()["pine_table_buttons"]`；不压表格/轴）；点击 `_open_pine_indicator_settings(spec_index)` → **`PineIndicatorSettingsDialog`**（新 `tradingflow/native/pine_indicator_settings.py`，约 700 行；顶层 QDialog/`Qt.Window`/**非模态**、`isWindow=True`，标题“指标设置 — SMC Marks”，可与图表同看）。三标签：**输入**（53 项按 9 组卡片；bool CheckBox、int SpinBox、float DoubleSpinBox、string ComboBox/QLineEdit、color ColorControl 色块+`#HEX · alpha%`+↺；tooltip=标题+脚本 tooltip+默认/覆盖；初值=参考默认；颜色默认显示本体映射色如 Bullish `#199C61`/Bearish `#D94A4F`/BMS `#1F6FD6`/HH·HL `#BE7A12`）；**样式**（K线背景染色 Confirmed Swing Trend Background、K线实体染色 Color Candles·应用级、Bullish/Bearish Trend 色+透明度、其他 20 项颜色按组、↺ 单色恢复主题默认；说明 SMC 无 barcolor、TradingFlow 应用级染色）；**可见范围**（enabled 开关、engine/53 输入/绘图对象 kinds/回放裁剪/配色说明/K线实体染色说明；关闭→应用后整条不绘制、⚙ 按钮隐藏；重开恢复）。底部：恢复默认设置（参考预设+默认颜色+enabled=true）、取消、应用（保持开、实时联动）、确定（保存并关闭）；错误不丢输入；Apply → `bridge.update_ui({"chart":{"custom_indicators":...}})` → chart.apply_ui_config → changed/applied/`chart.customIndicatorsChanged`；主窗连接同步。持久化：每次应用写回 `inputs`（含 group/tooltip）、`input_values`（53，含 preset 覆盖）、`color_candles`（true 时）、`enabled`；关闭重开回显（K线染色✓/背景✓/PD✓/Bullish `#7C3AED`/Premium `#A855F733`）；取消不改已保存/已应用。`QColorDialog`（ShowAlphaChannel|DontUseNativeDialog）；**8 位 hex 按 Pine #RRGGBBAA**（非 Qt #AARRGGBB）；**自定义颜色原样显示、绕过本体主题映射**（`custom_colors` 传入 `pine_harmonize_color`；默认色仍映射本体色板），应用于 labels/boxes/lines/plotshapes/bgcolor/box text/右轴阈值/表格单元格，alpha 保留；↺ 单色恢复主题默认、恢复默认设置清空全部自定义覆盖。
  - **K 线染色自定义**：SMC 源码无 `barcolor`/Color Candles，只有 `Confirmed Swing Trend Background`（`bgcolor`；颜色 Bullish/Bearish Trend）→ “K线背景染色”，在输入/样式页改，默认关；TradingFlow 新增**应用级 K线实体染色 Color Candles**（默认关，`chart._pine_candle_tints` 逐 bar 给实体+影线着色；只开实体未开背景时内部临时算 trendBg 但抑制背景层；两者都开=背景+实体都染色；回放按进度裁剪；不改 Pine 源码）。实测 Bullish `#7C3AED`/Bearish `#0EA5E9`/Premium `#A855F733`、PD 开、Color Candles+背景开→蜡烛紫/蓝、背景淡紫、Premium 框/文字/阈值 `#A855F7`；重置默认后还原（蜡烛回涨跌色、背景清空、PD 关闭、OB/EQ/内部结构仍在）。
  - **右轴阈值再优化**：`pine_axis_levels` 优先级加入**区域跨度（大区域优先）**；`_paint_pine_axis_tags` 先选 `custom_colors` 对应阈值（**自定义颜色阈值最高优先**），再非文字大区域（Range/PD/Equilibrium）→ OB/FVG 文字阈值；**同色最多 3 个**、间距 **18.0px**、最多 10、距最新价 <20px 跳过、最新价优先；**自定义颜色阈值优先展示；右轴阈值仍自动避让，个别阈值会被跳过（数据相关，非功能错误）**；默认右轴灰/红/绿；自定义 Premium `#A855F7` 阈值优先展示。
  - **测试/文件**：**T24 19/19（约 12s）**（参考默认实际 artifacts/有效输入、⚙按钮位置/可见/不压表、点击独立非模态窗/三标签、输入页 53/9 组/tooltip/初值/22 颜色、默认主题色、样式默认关、自定义应用+持久化+重算、蜡烛逐 bar 染色、自定义色绕过映射（bgcolor/表格 Trend/PD/右轴 `#A855F7`）、背景+PD+无异常、可见范围、enabled 关→不绘制/按钮隐藏→开恢复、重开回显、恢复默认（清自定义/PD 关/OB·EQ·内部结构在/染色关）、取消不改、无异常）；**T23 23/23、T14 33/33、T21 32/32 复跑**；**T1–T23 866、T1–T22 843、T1–T24 885（=866+19；lead 完整回归 885/885，失败 0）**；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（29+13+48=**90 passed / 13.39s**）；chart 165、studio 381、**48 图**；新增 `pine_presets.py`、`pine_indicator_settings.py`，`verify_dist.py` SOURCE_REQUIRED 已加；`pine_full.py`/`chart.py`/`main_window.py`/`pine_drawings.py`/tests 更新。源码版重启验证：旧 SMC spec（无 input_values）自动套参考默认；窗口/表格/按钮/独立窗（802×1064、三标签）真实打开；真机截图 `_source_smc_defaults.webp`、`_source_settings_inputs/style/visibility.webp`；T24 截图 `_pine_settings_*`、`_pine_smc_defaults.png`、`_pine_smc_candle_colors.png` 等——**仅 lead 验证，不加入 48 图**。

### 16.17 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：性能 120fps / 回放进度条 / K 线高度最小 10%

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

### 16.18 v5.2（第 2 次最终重建；第 9 轮）：每次下单仓位 / 最大可用仓位% / API 订单模式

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

### 16.19 v5.2.1（2026-12-28 最终重建）：性能 / 画质 / CSV 缓存 + GPU 尝试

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

## 17. V5.2.1 优化计划实施架构补记（代码完成，未打包）

> 产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**代码完成、自动化回归中、未打包，最终打包等待指令**。`release/` 旧签名产物/旧发布说明未改；**48 图不变**。

### 17.1 模式切换与实盘结算

- `AppController.set_mode("live")` 在目标模式相同时直接返回当前快照（幂等）；不同模式重建前先 `old.stop()` 并 `join()`，新建引擎失败时清理新引擎并恢复旧引用，避免孤儿线程/双引擎。
- `LiveEngine` 平仓订单进入 pending context；部分成交只更新上下文，终态按最终累计 `filled_qty` 结算一次并弹出 context，部分成交后撤单也按累计成交量结算。
- `circuit_breaker_enabled=false` 时 `MAX_DRAWDOWN` 不触发熔断；正冷却在到期且权益高于熔断触发权益后惰性解除，重置峰值/连亏/订单窗口；`0` 仅手动。

### 17.2 缓存锁、完整性与只读视图

- 进程级 per-key `RLock` 注册表使用弱引用与 4096 软上限；full 读改写与 live flush 共用同一锁。
- CSV 可解析但 meta `count/first_time/last_time/csv_bytes` 不一致时 `history_complete=false`，原 meta 保存为 `.meta.evidence.json`（最多 4）；只有完全匹配 backup/legacy 才恢复 `hc=true`。
- hot/full 合并按 `TF_MS` 检查每个内部时间槽，有洞 `hc=false`；full 缺失时 `ensure_full_from_live` 可恢复 `hc=false` 底稿。
- `load_full_live_view` 仅在内存合并 full+live，永不写盘；`load/load_tail(persist=False)` 不修复 meta、不迁移/删除旧 JSON。
- `read_klines_cached` save 前校验非空、覆盖目标、末根不倒退、连续；空/不足 fetch 不刷新 `last_sync_ms/hc`；`max_bars` 统一；旧 JSON 迁移成功后删除；锁/告警/live maps 有界。

### 17.3 控制器缓存键与令牌一致性

- 内存 cache key 为 `(mode, source_key, symbol, timeframe, limit, all_history)`；普通 300k 与 all 分离，非 OKX all 仍 10k。
- live bars 与 `ok_seq` 在同一 per-key 锁内读取，避免旧 bars 配新 token；`_live_tail_target` 受 `max_bars/live_tail_bars`。
- cold full save 失败保留 hot 并告警；flush 缺 full 时 `ensure_full_from_live`；flush 失败不清 `since_flush`。
- payload/get_klines 透传 `offline/stale/cache_age_ms/last_ok_ms`；离线缓存 `source="okx_cache"`；回测 `DataSourceError` 统一映射。

### 17.4 网络传输与可观测性

- `api_region` 默认 `global`，可选 `us/eea`；`region_endpoints` 提供 global/us/eea 的 demo/live REST/WS，显式端点覆盖优先，非法 region 联网前 `INVALID_CONFIG`；WS 统一 443。
- `network_transport` 默认字段：`enabled=true`、`route_mode="auto"`、`request_deadline_sec=1.8`、`route_race_timeout_sec=0.45`、`proxy_probe_budget_sec=0.45`、`proxy_refresh_sec=60`、`dns_cache_sec=300`、`force_ipv4=true`、`stale_get_retries=1`、`connect_parallel=true`、`time_sync_samples=3`、`time_sync_interval_sec=600`、`time_offset_threshold_ms=30000`、`ws_dynamic_subscriptions=true`、`rate_limit_enabled=true`。
- auto 路由健康竞速/60s 刷新/故障切换；本地代理并行探测总预算 0.45s；共享 `SSLContext`；DNS 缓存 + deadline；默认 IPv4；`TCP_NODELAY`；GET 陈旧重试共享总预算；POST 单次；public/private 统一令牌桶；并行 connect；warmup 超时回收；时间中点 + 多样本中位数。
- `health.network`：`route/source/direct/sample_count/p50_ms/p95_ms/last/transport/adapter/rate_limit`；transport 样本含 `dns_ms/connect_ms/tls_ms/ttfb_ms/total_ms`。
- 回退：`transport_optimizations:false` 或 `network_transport.enabled:false`；`route_mode:"legacy"`；显式 proxy URL 严格代理，只有 `auto` 才竞速。
- **实测未达标**：OKX `public/time` 5/5 均 1.8s 超时，P50 1807.913ms/P95 1815.945ms，HTTP code 全 null，`connect_ms≈1799.983ms`；DNS 8.763ms→`169.254.0.2`，TCP443 2002.24ms 超时；auto 仅 direct。**P50≤200/P95≤400 未达标**；先排查 TUN/VPN/路由/DNS，不能放大 deadline。loopback P50 0.298ms/P95 0.525ms。

### 17.5 UI 异步生命周期

- `run_async` 的 `_TaskSignals` 不再 parent 到 owner；模块级注册表持有 signals，owner 使用 weakref + `destroyed` 取消并清理 pending。
- `shutdown_async(timeout_ms=0)` 取消回调/清 pending，可有限等待线程池；`pending_async_count()` 返回仍可能回调 UI 的任务数；主窗口 shutdown 调用。
- Pine 子进程 spawn 后立即登记；25ms `QTimer` 非阻塞握手，超时 12s→3s；失败 `terminate()`+`join()` 后回退线程池。
- 图表离线/陈旧状态来自 payload `offline/stale/cache_age_ms/last_ok_ms`；`last_ok_ms` 是 epoch，年龄按当前时间计算；后端缺省时阈值 `max(5s,3×TF)`；旧 payload 兼容。

### 17.6 验证

- **官方 API 对照 / 区域域名**：`api_region` 支持 `global|us|eea`；美国/澳大利亚 REST=`https://us.okx.com`、WS=`wss://wsus.okx.com/...`（demo `wsuspap.okx.com`），欧盟 REST=`https://eea.okx.com`、WS=`wss://wseea.okx.com/...`（demo `wseeapap.okx.com`），global 保持 `openapi.okx.com` / `ws.okx.com` / `wspap.okx.com`。显式 REST/WS 覆盖优先，其次 `region_endpoints`，非法 region 联网前 `INVALID_CONFIG`；`okx_source` 支持区域/端点/transport 覆盖，`health`/`_public_env` 返回对应端点。WS 8443 公网 2026-10-31、Colo 2026-11-16 下线，所有区域统一 443，旧 `:8443` 自动规范化；REST 时间戳为 UTC ISO8601 毫秒、`recv_window_ms=30000` 对应官方 30 秒，对时失败不阻断私有请求；Key 权限/IP/闲置删除由 OKX 账户侧管理。官方 6 组端点/443 规范化/覆盖/非法 region 测试通过，network **112 passed**；区域域名/443 不能替代路由修复。
- **时钟补偿对齐**：新增 `OkxExchange.align_api_clock(samples=3, force=True)`；每样本记录发送/接收本地时间，以 `(sent+received)/2` 中点估算服务器偏移，多样本中位数 + MAD 抖动 + RTT；返回 `ok/samples/offset_ms/jitter_ms/rtt_ms/last_ok_ms/last_error`。仅至少一个有效 `public/time` 样本才更新 `_time_synced_at`，失败不冒充已对齐；`_maybe_sync_time` 复用该方法，connect 失败即抛，后台刷新失败保留旧偏移。`recv_window_ms` 强制上限 30000ms，`OK-ACCESS-TIMESTAMP` 继续 UTC ISO8601 毫秒；`health.time_sync` 增加对齐质量与 `recv_window_ms`。新增 3 项测试（偏移 1234ms 对齐、失败不标记 synced、60s 配置收敛 30s），相关 4 项通过（含 connect 网络失败不重复对时请求）。直连复测（deadline=1.2s、2 样本）：global/us/eea 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；阻塞在获得服务器时钟响应之前（TCP/路由不可达），不是时钟补偿算法问题。
- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- pytest **669 passed / 109.58s（0 失败）**；network 112；缓存+回测 114；UI native 15；T14/T21/T23/T24/T25 125/125；T23/T24/T25 复核 60/60；区域/时钟改动前完整 T1–T26 915/915；改动后相关 T4/T15/T21/T23/T24/T25/T26 183/183，0 失败。真实下单/私有交易、set-leverage、安装/卸载仍未验收。

## 18. 策略工坊 v5.3 架构补记（代码/测试/解耦完成，未打包）

> 产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

### 18.1 模块边界

- `contracts/strategy.py`：策略请求/错误码/search_space/单位/save_result 契约。
- `services/strategy_service.py`：寻优、前向、组合、回放编排；controller 通过薄 wrapper 调用。
- `services/strategy_ai.py`：AI 自动对照、context 锁定、候选排序、多轮单调 best。
- `backtest/replay_events.py`：事件校验/归一化/聚合/订单流统计；`backtest/portfolio_metrics.py`：组合腿校验/曲线对齐/指标。
- `native/strategy_search.py`：因子编辑器与策略实验室共用 search_space 展开/校验；`native/ai_errors.py`：跨视图 AI 错误/脱敏 helper。

### 18.2 数据流与 API

- 原生：`StrategyLabPanel → NativeBridge → AppController → StrategyService → optimization/portfolio/replay`；异步任务沿用 `run_async`，不阻塞 Qt 主线程。
- API：`POST /api/strategy/optimize|forward|portfolio|replay|ai-auto`；Bridge：`optimize_strategy`、`forward_validate_strategy`、`run_portfolio_backtest`、`run_event_replay`、`ai_auto_optimize_strategy`。
- `save_result` 默认 false；只有显式 `true` 才保存 best/forward best/回放结果。组合 UI 以 payload/result SHA256 绑定当前结果，腿变更后必须重跑。

### 18.3 安全与正确性

- 非回环 API 默认拒绝；远程需 `allow_remote=true` + Bearer token，除 health 外鉴权；Host/Origin 白名单保留。
- Pine 子进程先 capability token 握手，ACK 前不反序列化 pickle；seq→request 映射 + deferred 队列，支持乱序排空/逐请求超时/失败回退。
- AI 全局 best 单调、context 锁定；真实回放事件不足返回 `REPLAY_INSUFFICIENT_REAL_EVENTS`，合成必须显式选择；ratio→pct；normalized events 与 fills 的 event_index 对齐。
- optimizer 最多保留 top5 完整 result；零基准 `robust=null`；orderflow 数值溢出 `NUMERIC_OVERFLOW`；组合腿去重。

### 18.4 验证与性能

- 最终全量 **pytest 906 passed / 125.38s，0 失败**；策略 204、回测兼容 41、UI helper/native+AI 127、安全/Pine 150。
- 性能无实质回退：回测 -0.4~-5.1%、寻优 -1.0%、组合持平、回放 -0.5%、hover -3.4%、pan -3.5%；import 部分 +1.6~6.8%（绝对 2–12ms）。
- 报告：`reports/v5.3-decoupling/code-review.md`、`baseline.md`、`comparison.md`；补丁：`patches/strategy-lab-v5.3/`（解耦后 39 文件快照，`apply_patch.ps1`）。

## 19. TradingFlow V5.5 架构补记（更名 / Logo / Pine / 绘图 / 多图 / 响应式；未打包）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](../reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> 产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录仍为 `E:\Workcore\polaris-quant`。

### 19.1 命名/路径/资源

- 产品/包/环境前缀：TradingFlow / `tradingflow` / `TRADINGFLOW`；Python 导入、AppId、exe、配置目录、脚本/打包文件/文档同步改名。
- 安装版数据目录 `%LOCALAPPDATA%\TradingFlow`；`TRADINGFLOW_DATA_DIR`/`TRADINGFLOW_PORTABLE` 优先，旧 `POLARIS_DATA_DIR`/`POLARIS_PORTABLE` 仅兼容回退；新目录不存在且旧 `%LOCALAPPDATA%\PolarisQuant` 存在时继续使用旧目录。
- 新 Logo 资源：`assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`；`scripts/make_icon.py` 可复现。

### 19.2 Pine V5.5

- `tradingflow/indicators/pine_stdlib.py`：273 项覆盖 full 117 / partial 117 / unsupported 39；unsupported 静态校验/评估明确报错。
- `tradingflow/indicators/pine_strategy.py`：strategy entry/order/close/exit/cancel、下一 bar 撮合、佣金/滑点、pyramiding/default_qty、部分平仓、权益/交易/订单/指标、RiskManager。
- `request.security` 多 symbol/HTF/LTF/lookahead/gaps；动态 input、tuple/map、数组动态下标、函数 return；复杂脚本兼容增强。
- **不是 TradingView 全量 Pine**；完整清单/样例/边界见 [pine-compatibility.md](../reports/v5.5/pine-compatibility.md)。

### 19.3 绘图/多图/响应式

- 绘图工具与 JSON 持久化覆盖趋势/水平/矩形/椭圆/斐波那契/文本框/橡皮/删除/选择；拖拽/移动/缩放/Delete/Esc/双击文本；颜色/线宽/透明度/填充/线型；用户模板 + 4 内置模板；多品种 overlay 归一化/独立轴/图例/共享时间轴；动态覆盖层不破坏底图缓存。
- 多图网格 1/2/4，独立 symbol/tf，时间/十字光标/指标同步，detach 跨屏，隐藏格停轮询；watchlist 默认 220、范围 200–204。
- 响应式覆盖 1366×768/1536×864/1920×1080/1180×720 与 DPR1.0/1.25/1.5；窄行省略、纵向滚动、横纵滚动 + 固定 footer，修复重叠遮挡。

### 19.4 验证

- 第二轮源码解耦后全量 **pytest 1,276 passed / 155.06s，0 失败**（拆分前 983；新增 15 个拆分测试文件 293 项）；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；V5.5 功能阶段为 Pine 199、绘图/网格/生命周期 132、响应式 69，此前 T1–T26 915/915。
- 未来产物使用 TradingFlow 命名；当前未打包，旧 release 哈希不适用于未来新产物。

### 19.5 源码解耦（第二轮，2026-12-29）

> 本节为 V5.5 第二轮源码解耦后的最新架构口径；19.1–19.4 及前文 983 passed 为拆分前功能阶段记录。版本仍 **v5.5**，未打包；`release/` 不变；本轮未重新生成源码 ZIP；48 图不变。完整报告：[decoupling-round2.md](../reports/v5.5/decoupling-round2.md)。

- **总体结果**：16 个最大核心文件 **62,979 → 37,575 行**（-25,404，-40.3%）；新增 **34 个功能模块**（约 27,052 行，含 docstring/类型/回导）；`tradingflow/` Python 文件 **97 → 131**。总代码行数约 100.3k → 101.9k（+1.6%，来自模块头/`__all__`/回导与兼容层）；核心单文件显著变小、职责边界更清晰。
- **拆分映射**：`native/chart.py→chart_math.py / chart_drawing_mixin.py`；`native/studio.py→studio_helpers/factor_edit_dialog/studio_cards`；`indicators/pine_full.py→pine_parser/pine_runtime`；`native/backtest_view.py→backtest_view_helpers/backtest_equity_curve/backtest_ai_dialogs`；`adapters/okx.py→okx_transport.py`；`services/controller.py→controller_klines/controller_market/controller_helpers`；`native/dialogs.py→dialog_common/settings_dialog`；`native/main_window.py→chart_toolbar/main_window_chrome/main_window_popouts`；`native/order_panel.py→leverage_popup/order_panel_helpers`；`live/engine.py→engine_helpers/engine_orders`；`native/studio_graph.py→studio_graph_widgets/studio_graph_helpers`；`native/strategy_lab.py→strategy_lab_panel/strategy_lab_helpers`；`native/ai_indicator_dialog.py→ai_indicator_helpers`；`indicators/pine_engine.py→pine_engine_parser`；`services/ai_studio.py→ai_studio_helpers/ai_studio_prompts`；`native/dock_tabs.py→dock_strategy_page/dock_depth_page/dock_logs_page`。完整清单见 [02-modules.md](02-modules.md) §35.5。
- **依赖方向**：`chart.py` → `chart_math.py`/`chart_drawing_mixin.py`（chart_math 纯数值；chart_drawing_mixin 为绘图/叠加 mixin，50 个方法，均不反向 import chart）；`controller.py` → `controller_klines.py`/`controller_market.py`（mixin，新模块不 import controller）；`main_window.py` → `main_window_chrome.py`/`main_window_popouts.py`（mixin）+ `chart_toolbar.py`；`live/engine.py` → `live/engine_orders.py`（杠杆 mixin）+ `engine_helpers.py`；`studio.py` → `studio_helpers.py`/`studio_cards.py`/`factor_edit_dialog.py`；`strategy_lab.py` → `strategy_lab_panel.py`/`strategy_lab_helpers.py`；`pine_full.py` → `pine_parser.py` → `pine_runtime.py`（parser 不依赖 runtime/full）；`pine_engine.py` → `pine_engine_parser.py`；`ai_studio.py` → `ai_studio_helpers.py`/`ai_studio_prompts.py`；`dialogs.py` → `dialog_common.py`/`settings_dialog.py`；`backtest_view.py` → `backtest_view_helpers.py`/`backtest_equity_curve.py`/`backtest_ai_dialogs.py`；`dock_tabs.py` → 三个页面模块；`okx.py` → `okx_transport.py`。所有新模块经 AST 与独立子进程测试确认**不反向 import 原父模块**，无循环依赖。
- **兼容性设计**：原模块显式回导所有被移动的公开/私有名字，`from ... import X` 旧路径不变，`__all__` 保持原样；`AppController`/`MainWindow`/`LiveEngine` 通过继承 mixin 获得方法，类名/构造签名/public 方法不变，状态仍在原 `__init__` 初始化；`okx`/`ai_studio` 模块级 `__setattr__` 将传输层/helper 名字同步到新模块（`_ISSUED_IDS` 为同一 set 对象）；`strategy_lab.py` 末尾向 `strategy_lab_panel` 延迟注入 `AIAutoOptimizeDialog`；`controller.py` 删除被后定义版本覆盖且全仓无调用的无参 `_live_state()` 死方法，保留生效的 `_live_state(key)`。
- **风险与边界**：被移动类/函数 `__module__` 指向新模块（仓库内无依赖旧模块字符串的逻辑）；模块级 monkeypatch 边界见 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md) §16.1（`okx`/`ai_studio` 已同步，其它模块现有测试未发现对已移动 helper 的重绑定）；`chart.py`（约 8.8k，绘图已拆出 50 个方法）、`studio.py`（约 4.9k）、`okx.py`（约 3.1k）仍较大；`live/engine.py` 仅保守拆杠杆/纯 helper，订单、平仓、风控、结算、策略循环未改；无 git 仓库，使用 `.tools/v55_5_pre_decouple` 快照与 AST 对比校验。
- **验证**：`compileall tradingflow` 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 **293 项**；14 个重构模块独立子进程 import 全部 rc=0；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；`scripts/verify_dist.py` 必检清单已补 34 个新模块与 15 个新测试。

- **附带修复**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。
