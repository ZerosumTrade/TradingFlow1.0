# 05 · 接入交易所（OKX 重点）与新增适配器

> **当前源码迭代（2026-12-29）**：产品版本 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 Pine/策略回测边界见 §3.22（含第二轮源码解耦 §3.23）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本 **1.0.0**，发行基线 **v5.2.1**；**策略工坊 v5.3 代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**。不打包、不运行程序，最终打包等待指令；策略实验室与 live 事件回放边界见 §3.21。

> 适用版本：TradingFlow · 交易终端 1.0.0（**原生改版重建**；界面为 PySide6 原生窗口，不再有浏览器/Web 界面）。
> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**，**不打包、不运行程序，最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；旧“最终重建/已发布”为历史基线，本轮网络/缓存补记见 §3.18。
>
> **验证状态声明（请先读）**：OKX 适配器（`tradingflow/adapters/okx.py`、`okx_ws.py`）按 OKX API v5 实现，并通过**离线**测试（`tests/test_okx.py`：签名向量、请求构造、demo 头、映射、张数换算、payload、错误码、WS 降级等）。**v2 已实测 OKX 公共只读行情**：目录 2,135、SPOT/SWAP/FUTURES 的 ticker/K线/盘口/逐笔（公共接口无需凭证，`openapi.okx.com`）；**v3.2 真实 live 只读认证已实测（自动代理、真实 long_short 账户自动识别、只读余额/持仓；未下单）；但 demo 私有交易、真实账户下单/资金流、私有 WS 未验收**。因此本文的“联网验证步骤”是**你必须在自己的网络/账户上执行的清单**，不是已通过的测试结论。  
> 再次强调：真实资金交易风险极高；先读 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)。以下不构成投资建议。
>
> **原生界面 vs 自动化 API**：产品默认是原生窗口，**不监听 HTTP 端口**。本文中的 `http://127.0.0.1:8765/api/...` 探测命令只适用于 `--no-open` / `--api` 启动的无界面自动化模式（`TradingFlow.exe --no-open --port 8765` 或源码 `main.py --no-open`）；不启动 API 模式时请在原生界面里做同样核对（顶栏环境标识、深度图/盘口、账户/持仓、运行日志）。**同一数据目录请不要同时运行原生窗口和 API 模式两个进程**（Paper 账户/引擎状态各自维护，互不同步）。OKX 公共只读与 v3.2 真实 live 只读已实测（未下单）；真实下单/私有交易未验收，详见 §4。

OKX 官方 API v5 文档：<https://www.okx.com/docs-v5/en/>（以官方最新文档为准；演示盘入口与 API Key 管理以 OKX 官网为准）。

> **v3 提示**：OKX 公共 API 只提供 OHLCV/K 线；图表上的 MA/EMA/BOLL/MACD/RSI/KDJ/ATR 全部由 `tradingflow/native/chart.py` **本地计算**，不请求 OKX 或任何第三方指标接口；`全部标的 2,135` 的 SPOT/FUTURES 的 OHLCV 公共行情已实测（见 §4），真实 live 只读已实测（v3.2，未下单）；真实下单未验收。图表指标不参与策略/回测（见 06 §11）。
>
> **v3.1 持仓模式**：`net_mode`（单向/买卖模式）与 **`long_short_mode`（双向持仓/开平仓）均支持**——`pos_mode` 默认 **`auto`**，连接后按账户 `posMode` 自动识别/适配，**无需去 OKX 改设置**；long_short 每单必传 `posSide`、不送 `reduceOnly`；两腿可同时持有、按腿平仓、gross 风控、策略/保护按腿独立。完整说明见 §3.8。
>
> **v4 杠杆**：`max_leverage` 来自 OKX 公共 `instruments`（目录 `最大杠杆` 列）；**账户实际杠杆**由 `get_leverages()` 读 `GET /account/leverage-info`（long/short 分别；30s 缓存）→ engine `snapshot.live.leverage_map`（约 20s 同步）；用于保证金预估/风控/策略手数。真实账户只读实测核心 3×（未下单）；详见 §3.10。
>
> **v4.1 杠杆设置**：点击下单票杠杆徽标 → `选择杠杆` 弹层 → `POST /api/v5/account/set-leverage`（`cross` 合约级一次请求、**多空同时生效**；`isolated+long_short` 分两次）；成功即时更新 `leverage_map`/UI，失败保留弹层+内联错误、不改 map。**用户当前 Key 为只读，真实 set-leverage 未执行**（真实点选会内联提示需交易权限；FakeTransport/FakeBridge 验证）；详见 §3.11。

## 1. 适用范围与前置条件

适配器实现范围：

- 产品（v2）：**全量目录 2,135 个 OKX 公共产品**（`config/instruments.json`：SPOT 1,260 / SWAP 573 / FUTURES 302）；**仅 558 个 USDT 线性永续可交易**（`instType=SWAP`, `ctType=linear`, `settleCcy=USDT`），默认 6 个核心自选：`BTC-USDT-SWAP`、`ETH-USDT-SWAP`、`SOL-USDT-SWAP`、`XRP-USDT-SWAP`、`DOGE-USDT-SWAP`、`ADA-USDT-SWAP`（`symbols.json`）。
- **行情范围**：SPOT/SWAP/FUTURES 公共只读行情已实测（ticker/K 线/盘口/逐笔）；现货、交割、非 USDT 永续、反向永续可激活看行情（`全部标的 2,135`），但**仅行情**，下单会被禁用并返回 `INSTRUMENT_NOT_TRADABLE`（400）。目录是公共产品快照，不受私有凭证权限影响；新激活标的写入 `runtime_state.activated_symbols`，重启恢复。
- 保证金模式：`td_mode` 默认 `cross`（全仓）。
- 持仓模式：**自动识别并支持 `net_mode`（单向/买卖模式）与 `long_short_mode`（双向持仓/开平仓）**。`pos_mode` 默认 `auto`；连接后读取 `GET /api/v5/account/config` 的 `posMode` 并以**账户实际**为准（显式 `net`/`long_short` 与实际不一致也自动适配 + warning）；未知 `posMode` 才抛 `ExchangeNotSupportedError`。net：`reduceOnly: true`、不传 `posSide`；long_short：每单必传 `posSide`、不送 `reduceOnly`（见 §3.8）。
- 不包含（交易）：币币/杠杆/交割/期权、逐仓（isolated）、私有 WebSocket、跟单/网格等；这些产品（除 SWAP 交易外）只提供公共行情查看。**`long_short_mode` 已支持（双向持仓）**。
- 只读凭证可用于读取行情/账户/持仓；下单需要交易权限；**建议永远不给 API Key 提现权限**。
- **v4 杠杆**：`instruments` 公共目录提供 `max_leverage`（未下单权限）；账户实际杠杆（`GET /account/leverage-info`）与只读凭证即可读取（长/空分别；真实只读实测 3×）；实际杠杆由 engine 自动同步，无需手工配置。

前置条件：

1. 一个 OKX 账户，已完成 OKX 要求的身份认证（以官网要求为准）。
2. 在 OKX 创建 API Key（建议开启 IP 白名单，只允许你的出口 IP）：
   - **只读验证**：仅勾选 `Read`（读取）权限，不勾 `Trade`、不勾 `Withdraw`；
   - **模拟盘（demo）交易**：在 OKX **模拟盘**中创建/使用模拟盘 API Key（模拟盘 API Key 与实盘分开；模拟盘交易不涉及真实资金）；需要 `Trade` 权限；
   - **实盘（live）交易**：实盘 API Key，勾选 `Trade`（交易），**不要勾选 `Withdraw`（提现）**；如有可能使用子账户/独立小额账户并设 IP 白名单。
3. 记录 `API Key`、`Secret Key`、创建时设置的 `Passphrase`（Passphrase 由你设置，OKX 不会再次显示；忘记只能重建 Key）。
4. **无需修改 OKX 持仓模式**：账户是 `net_mode`（单向/买卖）或 `long_short_mode`（双向持仓）均可，`pos_mode="auto"` 会自动识别并适配（以账户实际为准，见 §3.8）。保证金模式用 **cross（全仓）**（适配器默认 cross）；OKX 界面入口以官网为准。
5. 确认系统时间准确（签名含时间戳）；若时钟偏差过大，OKX 会拒绝请求（例如 `50102` 时间戳过期）。适配器 `connect()` 会优先调用 `GET /api/v5/public/time` 对时（`align_api_clock`）；仍建议开启 Windows 自动对时。

> **安全红线**：不要将 API Key/Secret/Passphrase 写入代码、配置模板、文档、截图、聊天消息、工单或日志。只放环境变量或 `<data_dir>/config/secrets.local.json`（该文件不随包分发，`verify_dist.py` 会检查）。测试/演示请使用模拟盘凭证或只读凭证。

## 2. 配置方式

### 2.1 文件位置

- 源码运行：`var/config/exchanges.json`、`var/config/live.json`（首次启动由模板复制）；  
- 绿色版：`<解压后的程序目录>\data\config\...`（即 `<app>\data`）；  
- 安装版：`%LOCALAPPDATA%\TradingFlow\config\...`。  
- 凭证：环境变量（优先）、`<data_dir>/config/secrets.local.json`；**v2 推荐用原生 `S` → 设置 → 交易所 API** 填写并 `保存并应用`（掩码、留空保留、不回显/不写日志；写 `okx_demo`/`okx_live` 段并切换 adapter/env；live 保存重启引擎并解除武装；回测模式仅保存、切回生效）。`测试连接` 不保存；Paper 本地已实测，**设置页 `测试连接` 的真实私有认证未验收（v3.2 直连只读已实测，未下单）**。

### 2.2 `exchanges.json` 的 OKX 配置块（出厂模板）

```json
{
  "default": "paper",
  "adapters": {
    "okx": {
      "adapter_id": "okx",
      "display_name": "OKX 永续合约",
      "environment": "demo",
      "description": "OKX API v5 永续合约适配器；默认使用模拟盘（x-simulated-trading: 1）。",
      "api_region": "global",
      "endpoints": {
        "demo": {
          "rest": "https://openapi.okx.com",
          "ws_public": "wss://wspap.okx.com/ws/v5/public?brokerId=9999",
          "ws_private": "wss://wspap.okx.com/ws/v5/private?brokerId=9999"
        },
        "live": {
          "rest": "https://openapi.okx.com",
          "ws_public": "wss://ws.okx.com/ws/v5/public",
          "ws_private": "wss://ws.okx.com/ws/v5/private"
        }
      },
      "region_endpoints": {
        "us": {
          "demo": {
            "rest": "https://us.okx.com",
            "ws_public": "wss://wsuspap.okx.com/ws/v5/public",
            "ws_private": "wss://wsuspap.okx.com/ws/v5/private"
          },
          "live": {
            "rest": "https://us.okx.com",
            "ws_public": "wss://wsus.okx.com/ws/v5/public",
            "ws_private": "wss://wsus.okx.com/ws/v5/private"
          }
        },
        "eea": {
          "demo": {
            "rest": "https://eea.okx.com",
            "ws_public": "wss://wseeapap.okx.com/ws/v5/public",
            "ws_private": "wss://wseeapap.okx.com/ws/v5/private"
          },
          "live": {
            "rest": "https://eea.okx.com",
            "ws_public": "wss://wseea.okx.com/ws/v5/public",
            "ws_private": "wss://wseea.okx.com/ws/v5/private"
          }
        }
      },
      "credential_env": {
        "demo": {"api_key": "OKX_DEMO_API_KEY", "api_secret": "OKX_DEMO_API_SECRET", "passphrase": "OKX_DEMO_API_PASSPHRASE"},
        "live": {"api_key": "OKX_API_KEY", "api_secret": "OKX_API_SECRET", "passphrase": "OKX_API_PASSPHRASE"}
      },
      "td_mode": "cross",
      "pos_mode": "auto",
      "proxy": "auto",
      "use_websocket": false,
      "timeout_sec": 10,
      "recv_window_ms": 30000,
      "instruments_ttl_sec": 3600,
      "rate_limit": {"public_per_2s": 18, "private_per_2s": 8},
      "network_transport": {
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
    }
  }
}
```

关键字段：

| 字段 | 说明 |
|---|---|
| `environment` | `"demo"`（默认，模拟盘）或 `"live"`（真实资金）。设为 live 时适配器 `is_real_money=true` |
| `api_region` | `global`（默认）/ `us`（美国、澳大利亚注册账户）/ `eea`（欧盟注册账户）；非法值在联网前报 `INVALID_CONFIG` |
| `region_endpoints[region][env]` | 区域 REST/WS 端点；显式 `rest/base_url/ws_public/ws_private` 覆盖优先，其次区域配置，再旧 `endpoints`（仅 global 兼容），最后官方默认 |
| `endpoints[env].rest` | global 兼容端点；demo 与 live 默认均为 `https://openapi.okx.com`（demo 由请求头 `x-simulated-trading: 1` 区分） |
| `endpoints[env].ws_public` | global 兼容公共 WS；demo 用 `wspap` + `brokerId=9999`，live 用 `ws.okx.com`；所有区域统一 443，旧 `:8443` 自动规范化 |
| `credential_env[env]` | 三个凭证的环境变量名（见 §2.3）；`SecretStore` 同时支持在 `secrets.local.json` 的 `okx_demo` / `okx_live` 段存放同名语义字段 |
| `td_mode` | `cross`（默认）或 `isolated`（适配器会按配置上送；本版本只按 cross 文档/测试，建议保持 cross） |
| `pos_mode` | 默认 `auto`：连接后按账户 `posMode` 自动识别 `net`/`long_short`（两者均支持）；也可显式 `net`/`long_short` 仅作提示，**以账户实际为准**（不一致自动适配并 warning）；未知 posMode 才 `ExchangeNotSupportedError` |
| `proxy` | 默认 `auto`：按 显式 → 环境变量（尊重 `NO_PROXY`）→ Windows 系统代理 → 本机常见 HTTP 代理端口（`CONNECT` 200 才用）→ 直连 自动解析；`direct`/`off` 强制直连；可写 `http://host:port` / `host:port`（可含 `user:pass`，日志/`health` 脱敏）；**不支持 SOCKS5**。详见 §3.9 |
| `use_websocket` | 默认 `false`；`true` 时尝试公共 tickers WS，缺 `websockets` 包或连接失败静默降级 REST |
| `timeout_sec` | HTTP 超时（默认 10s） |
| `recv_window_ms` | 上送 `OK-ACCESS-RECV-WINDOW`（默认 30000，**强制上限 30000ms**，与官方 30 秒一致）；`OK-ACCESS-TIMESTAMP` 继续使用 UTC ISO8601 毫秒 |
| `instruments_ttl_sec` | 合约规格缓存 TTL（默认 3600s） |
| `verify_on_connect` | 可选，默认 `true`：`connect()` 联网校验时间/规格/持仓模式；设 `false` 仅校验凭证不联网（仅用于离线实验/排障；真实使用建议 true） |
| `rate_limit` | 模板值公共 18 次/2s、私有 8 次/2s；v5.2.1 起 `network_transport.rate_limit_enabled=true` 时公共/私有请求统一令牌桶。关闭该开关或整体回退 transport 优化可恢复旧行为。**不要依赖它替代交易所限频**；如遇 `50011`/429 应降低频率、等待，且本软件**不自动重试下单**。 |
| `network_transport` | v5.2.1 优化配置块：`enabled`（默认 true）、`route_mode`（默认 `auto`；`legacy` 回退）、`request_deadline_sec=1.8`、`route_race_timeout_sec=0.45`、`proxy_probe_budget_sec=0.45`、`proxy_refresh_sec=60`、`dns_cache_sec=300`、`force_ipv4=true`、`stale_get_retries=1`、`connect_parallel=true`、`time_sync_samples=3`、`time_sync_interval_sec=600`、`time_offset_threshold_ms=30000`、`ws_dynamic_subscriptions=true`、`rate_limit_enabled=true`。整体回退可设 `transport_optimizations:false` 或 `network_transport.enabled:false`；显式 proxy URL 严格代理，只有 `auto` 才竞速。 |

### 2.3 凭证：环境变量或 `secrets.local.json`

**环境变量（推荐）**：

| 环境 | API Key | Secret | Passphrase |
|---|---|---|---|
| demo | `OKX_DEMO_API_KEY` | `OKX_DEMO_API_SECRET` | `OKX_DEMO_API_PASSPHRASE` |
| live | `OKX_API_KEY` | `OKX_API_SECRET` | `OKX_API_PASSPHRASE` |

PowerShell 临时设置（仅当前窗口/进程树；重启终端失效）：

```powershell
$env:OKX_DEMO_API_KEY = "YOUR_OKX_DEMO_API_KEY"
$env:OKX_DEMO_API_SECRET = "YOUR_OKX_DEMO_API_SECRET"
$env:OKX_DEMO_API_PASSPHRASE = "YOUR_OKX_DEMO_API_PASSPHRASE"
# 然后从同一个 PowerShell 窗口启动源码程序（V5.5 未打包）：
.\.venv\Scripts\python.exe main.py
# 未来打包后才使用：.\release\TradingFlow-portable\TradingFlow.exe
```

> 不要把上面的 `YOUR_...` 占位符替换后保存到脚本/文档/仓库。临时设置只留在当前会话；截图/录屏前关闭终端回显或使用文件方式。

**`secrets.local.json`**：复制 `examples/secrets.local.example.json` 为 `<data_dir>/config/secrets.local.json`，填入自己的值（示例是占位符，不含真实凭证）：

```json
{
  "okx_demo": {
    "api_key": "YOUR_OKX_DEMO_API_KEY",
    "api_secret": "YOUR_OKX_DEMO_API_SECRET",
    "passphrase": "YOUR_OKX_DEMO_API_PASSPHRASE"
  },
  "okx_live": {
    "api_key": "YOUR_OKX_API_KEY",
    "api_secret": "YOUR_OKX_API_SECRET",
    "passphrase": "YOUR_OKX_API_PASSPHRASE"
  }
}
```

- 也支持扁平写法：`{"OKX_DEMO_API_KEY":"...","OKX_DEMO_API_SECRET":"...","OKX_DEMO_API_PASSPHRASE":"..."}`。
- 读取优先级：**环境变量 > `secrets.local.json`**；`okx_demo`/`okx_live` 段按 `environment` 选用；`SecretStore` 对缺失/损坏的文件静默视为无本地密钥。
- 缺失凭证时抛 `ExchangeAuthError(code="CREDENTIALS_MISSING")`，消息只列出变量名（不打印值）；日志/API 响应不会回显密钥。
- 文件权限：Windows 上请限制为你的用户可读写（不要放共享目录/云同步目录）；该文件在 `.gitignore` 中，构建校验禁止打包；**不要**把它复制到 `config_template/`、`examples/` 或发行包。

### 2.4 切换到 OKX

编辑 `<data_dir>/config/live.json`：

```json
{
  "adapter": "okx",
  ...
}
```

保存后**重启程序**（`live.adapter` 在启动时读取并创建引擎）。启动后原生界面顶栏环境胶囊应显示 `OKX · 模拟盘`（demo）或 `OKX · 实盘`（live，红色）；自动化模式 `GET /api/bootstrap` 的 `live.adapter` 应为 `"okx"`，`environment` 为 `"demo"` 或 `"live"`，`is_real_money` 只在 live 时为 `true`。

> **如何看到订单簿 / 深度图（原生界面）**：
> - 在原生主图工具条切换 **K线 / 深度图**（或按 `D`）。深度图每次通过 `NativeBridge.orderbook(symbol, depth)` 调用 `AppController.get_orderbook`：**OKX（live + adapter=okx）为真实交易所盘口**（适配器请求 `GET /api/v5/market/books?instId=&sz=`，`simulated=false`）；**Paper 为模拟盘口**（`simulated=true`）；**回测为按最新收盘价合成的盘口**（`mode=backtest, simulated=true, method=synthetic`）。界面须按来源如实标注，不要把 Paper/回测当作真实深度。
> - 底部 **深度盘口** 标签页显示档位（默认 `ui.depth.orderbook_depth=16`）与最近逐笔（`ui.depth.trades_limit=30`）；OKX 逐笔来自 `GET /api/v5/market/trades`，Paper/回测为模拟/合成并标注 `simulated`。
> - 深度档位与刷新间隔在 `ui.json.depth`（`default_levels=50`、`refresh_ms=800`、`orderbook_depth=16`）；API `GET /api/orderbook?symbol=...&depth=50` 是同一数据源（仅自动化模式）。
> - **没有**历史 L2 热力图、足迹或逐笔热力重建；深度图只展示当前盘口累计深度。

> **真实资金环境闸门**：当 `environment="live"` 时，开启实盘总开关还需要环境变量 `TRADINGFLOW_LIVE_CONFIRM=YES`（变量名/值来自 `live.json.safety`，默认如此），否则 `POST /api/live/master` 返回 403 `LIVE_ENV_GATE`。该闸门只是软件层额外提醒，不构成任何资金安全保障。

> 切换回 Paper：把 `live.json.adapter` 改回 `"paper"` 并重启；OKX 凭证可保留在环境变量中（不会被 Paper 使用）。

## 3. 协议实现细节（OKX API v5）

### 3.1 签名与请求头

- 时间戳：UTC ISO8601 毫秒 `YYYY-MM-DDTHH:MM:SS.mmmZ`，由 `build_iso_timestamp(ms)` 生成。
- 待签字符串：`timestamp + METHOD + requestPath + body`：
  - `METHOD` 大写（`GET`/`POST`）；
  - `requestPath` 对 GET 必须包含 query 字符串（例如 `/api/v5/account/balance?ccy=USDT`）；POST 不含域名；
  - `body` 为**实际发送的 JSON 字符串**（POST 时原样参与签名；GET 为空字符串 `""`）。
- 签名：`Base64(HMAC-SHA256(secret, prehash))`，由 `build_sign(timestamp, method, request_path, body, secret)` 生成。
- 请求头：

| 头 | 值 |
|---|---|
| `OK-ACCESS-KEY` | API Key |
| `OK-ACCESS-SIGN` | Base64 签名 |
| `OK-ACCESS-TIMESTAMP` | ISO UTC 毫秒时间戳 |
| `OK-ACCESS-PASSPHRASE` | API Key 的 Passphrase |
| `Content-Type` | `application/json` |
| `OK-ACCESS-RECV-WINDOW` | `recv_window_ms`（毫秒，如 `30000`，可选） |
| `x-simulated-trading` | 仅 **demo** 环境加 `1`；live 不加 |

- `connect()` 默认先 `GET /api/v5/public/time` 对时（`_sync_time` 计算偏移），再拉取合约规格并校验账户持仓模式。若你的 API Key 只有只读权限，这些公开/账户读取接口仍可用；不要调下单接口。
- 测试中的固定向量与 `build_sign` 行为见 `tests/test_okx.py`；所有签名/请求构造均离线验证，**未对真实 OKX 服务器验证**。

### 3.2 使用的 REST 端点

| 用途 | 方法/路径 | 备注 |
|---|---|---|
| 服务器时间 | `GET /api/v5/public/time` | `connect()` 对时 |
| 合约规格 | `GET /api/v5/public/instruments?instType=SWAP` | 缓存 `ctVal/ctValCcy/tickSz/lotSz/minSz/state`（TTL） |
| 单标的行情 | `GET /api/v5/market/ticker?instId=` | 归一化为 Ticker |
| 批量行情 | `GET /api/v5/market/tickers?instType=SWAP` | `get_tickers` 批量拉取（约 ≥1s 刷新一次，由引擎控制） |
| K 线 | `GET /api/v5/market/candles?instId=&bar=&limit=` | 单次 ≤300；超过 300 时用 `GET /api/v5/market/history-candles` 分页补齐；bar 映射 `1m,5m,15m,1H,4H,1Dutc` |
| 盘口 | `GET /api/v5/market/books?instId=&sz=` | 归一化为 asks 升序/bids 降序 |
| 逐笔 | `GET /api/v5/market/trades?instId=&limit=` | 最近成交 |
| 账户余额 | `GET /api/v5/account/balance?ccy=USDT` | 映射 `cashBal/eq/availBal/upl/imr` 等 |
| 账户配置 | `GET /api/v5/account/config` | 识别 `posMode`：`net_mode`→`net`、`long_short_mode`→`long_short`；两者均支持并自动适配；未知模式 `ExchangeNotSupportedError` |
| 账户杠杆 | `GET /api/v5/account/leverage-info?instId=<sym>&mgnMode=cross` | **v4**：按标的读取 long/short 实际杠杆（`lever`）；`get_leverages()` 30s 缓存、并发 max 4；`max_leverage` 来自公共 `instruments` 目录 |
| 设置杠杆 | `POST /api/v5/account/set-leverage` | **v4.1**：body `{instId, lever:"<整数>", mgnMode:"cross"}`（**cross 含 long_short 不传 posSide、多空同时生效**；`isolated+long_short` 另加 `posSide=long/short` 发两次；isolated net 一次）；`set_leverage()` 校验 1..max 整数、仅 SWAP/tradable；需交易权限 API Key（只读失败）；**真实 set-leverage 未执行** |
| 持仓 | `GET /api/v5/account/positions?instType=SWAP` | **net**：`pos` 正=多、负=空；**long_short**：`posSide` 决定 `side`（同标的可返回 long、short 两条）；`qty=abs(pos)*ctVal`；跳过 0 仓 |
| 下单 | `POST /api/v5/trade/order` | 见 §3.4/§3.5 |
| 撤单 | `POST /api/v5/trade/cancel-order` | 需要 `instId` + `ordId`；优先用 symbol/内部缓存映射 |
| 查单 | `GET /api/v5/trade/order?instId=&ordId=` | 下单后补全状态、撤单后返回最新 |
| 未成交委托 | `GET /api/v5/trade/orders-pending?instType=SWAP` | 映射为统一 Order；`reduceOnly` 字段映射 |
| 历史委托 | `GET /api/v5/trade/orders-history?instType=SWAP` | 适配器内部/最近委托补充（如启用） |

> 所有路径、参数与响应映射以 `tradingflow/adapters/okx.py` 为准；OKX 可能调整接口/字段，请以官方文档与真实返回为准。环境不可达时不要反复重试网络。
>
> **订单簿专门说明**：`GET /api/v5/market/books?instId=<symbol>&sz=<depth>` 由 `OkxExchange.get_orderbook()` 请求并归一化为 `{symbol, asks:[{price,size}], bids:[{price,size}], ts, simulated:false}`；`size` 已按 `ctVal` 换算为 base 币。该结果经 `AppController.get_orderbook` → `NativeBridge.orderbook` 驱动原生主图“深度图”与底部“深度盘口”标签页。**该公共盘口请求已实测**（SPOT/SWAP/FUTURES，公共只读）；**v3.2 真实 live 只读已实测（未下单）；真实下单请求未验收**。界面显示的是当前盘口快照，不代表历史深度或订单流。

### 3.3 数据归一化

- K 线：OKX `candles` 返回 `[ts,o,h,l,c,vol,volCcy,volCcyQuote,confirm]` 等；适配器转为 `{time,open,high,low,close,volume}` 并按时间升序。K 线 `limit` 上限与分页见上表。
- Ticker：`last/bidPx/askPx/open24h/high24h/low24h/volCcy24h/ts` 等映射；24h 涨跌 = `(last-open24h)/open24h*100`；`simulated=false`。
- 盘口：`asks` 最优在前升序、`bids` 最优在前降序；`simulated=false`。
- 账户：`balance=cashBal`（或 `eq-upl`）、`equity=eq`、`available=availBal/availEq`、`unrealized_pnl=upl`、`margin_used=imr`、`currency=USDT`、`leverage` 取账户配置/持仓；无 USDT 明细返回 0 结构。
- 持仓：`entry=avgPx`、`mark=markPx`、`unrealized_pnl=upl`、`pct` 优先 `uplRatio*100`、`margin=imr/margin`、`liquidation_price=liqPx`、`lots=qty/contract_size`；**`side` 优先取 `posSide`（long/short；long_short 模式），否则由 `pos` 正负决定（net）**；同标的可同时返回 long、short 两条（§3.8）。
- 订单：状态映射 `live/partially_filled→open`、`filled→filled`、`canceled/mmp_canceled→canceled`、`rejected→rejected`；`fee` 统一为**非负成本**（OKX `fee` 负数为支出，取绝对值）；`created_at/updated_at` 用 `cTime/uTime` 毫秒；`avgPx` 为空用 `px`；`qty/filled_qty/avg_price` 统一 base 币；附加 `ordId/clOrdId/contracts/okx_state/fee_currency/pnl` 等字段。

### 3.4 张数（ctVal）换算与精度

- OKX SWAP 的 `sz` 是**张数**，不是币量。`ctVal` 是每张面值的基础币数量（如 BTC-USDT-SWAP 的 `ctVal=0.01` 表示 1 张 = 0.01 BTC；以 `GET /public/instruments` 实时值为准）。
- 下单换算（适配器内部）：
  1. `qty_base` 来自请求 `qty`（base 币）；若只给 `lots`，则 `qty_base = lots × symbols.contract_size`。
  2. `raw_contracts = qty_base / ctVal`；
  3. `contracts = floor(raw_contracts / lotSz + 容差) × lotSz`（`round_to_step(..., mode="down")`，**向下取整**，宁可少开不可多开）；
  4. 校验 `contracts > 0` 且 `contracts >= minSz`，否则 `ExchangeError(code="INVALID_QUANTITY")`；
  5. `sz` 以十进制字符串上送（避免科学计数法/浮点尾差）；返回订单的 `qty = contracts × ctVal`（base 币）、`filled_qty` 同理、`lots = qty / contract_size`，并附 `contracts`。
- 示例（**仅示意**，`ctVal=0.01`、`lotSz=0.01`，以实际规格为准）：想买 `0.01234 BTC` → `0.01234/0.01 = 1.234 张` → 按 `lotSz=0.01` 向下取整为 `1.23 张` → 实际 `qty=0.0123 BTC`；若结果 `< minSz` 则被拒。若 `lots=1` 且 `symbols.contract_size=0.01`，则 `qty=0.01 BTC` → `1 张`。
- **核对 `symbols.json.contract_size` 与 `ctVal`**：`symbols.json` 的 `contract_size` 用于 UI 手数/数量换算与风险名义计算（如 BTC 0.01、ETH 0.1、SOL 1、XRP 100、DOGE 1000、ADA 100）；OKX 端以 `ctVal` 为准。两者不一致会造成 UI 手数/展示与真实下单张数不一致，**新增/修改标的时必须同时核对**。适配器返回的 `qty` 是它按 `ctVal` 换算后的真实 base 币数量；`lots` 按 `symbols.contract_size` 展示。
- 价格精度：限价 `price` 必须 > 0，按 `tickSz` 四舍五入（`round_to_step(..., "nearest")`），取整后 ≤0 抛 `INVALID_PRICE`；以字符串上送。市价单不上送 `px`。
- 最小名义/数量由 OKX 规则与 TradingFlow 风控共同约束：TradingFlow 侧 `min_order_notional` 等先做检查；OKX 侧 `minSz`/可用保证金等拒单会映射为错误（如 `51008` → `INSUFFICIENT_MARGIN`）。两边规则不同时以更严格者为准。

### 3.5 下单/平仓/撤单行为（net 模式；long_short 见 §3.8）

开仓（市价）：

```json
{"instId": "SOL-USDT-SWAP", "tdMode": "cross", "side": "buy", "ordType": "market", "sz": "1"}
```

开空：`side:"sell"`。限价：`ordType:"limit"` + `"px":"164.90"`（按 tickSz 规范化后的字符串）。

平多（reduce-only）：`side:"sell"` + `"reduceOnly": true`（net 模式**不传 `posSide`**）。平空：`side:"buy"` + `reduceOnly:true`。若传 `position_side`，适配器只在 `reduce_only=true` 时校验 `side` 与方向一致（多→sell，空→buy），不会上送 `posSide`。

- `clOrdId`：可选；仅字母数字、≤32 字符（非字母数字会被剔除；空则省略）；TradingFlow 生成 `pq` + 20 位十六进制；`source`/`reason` 不上送。
- 下单响应：若 `code != "0"` 或 `data[0].sCode != "0"` → 抛错（含 OKX code/msg，不含密钥）。成功需 `ordId`；随后用 `GET /trade/order` 补全成交信息（若补全失败，返回基于回执的 `open` 单，**不会把已提交订单当失败**）。**不会自动重试下单**。
- 撤单：`cancel_order(order_id, symbol=None)` 优先用传入 `symbol` 或内部 `_order_symbol` 缓存映射到 `instId`，`POST /trade/cancel-order` 后查单返回最新；订单已终态时可按实现返回终态对象；不存在/不可撤 → `ExchangeError(code="OKX_ERROR")` 或明确错误。撤单也**不自动重试**（避免竞态重复撤单）。
- 未成交委托：`get_open_orders(symbol=None)` 映射自 `orders-pending`；`reduce_only` 从 `reduceOnly` 字段读取。
- 风控与安全：`LiveEngine` 在发单前做安全闸门 + `RiskManager.check_order`；OKX 实际拒单/保证金不足/限频错误会写入 `errors`/`orders` 日志并在 API/界面显示；交易所侧状态优先（例如实际已成交但本地超时，需以交易所查询为准）。手动下单/平仓需 `confirm:true`。

### 3.6 错误码映射

适配器把 OKX 返回码映射为统一异常（`details` 中包含 `okx_code`/`okx_msg`，绝不包含密钥）：

| OKX code / 情况 | TradingFlow 异常 / code |
|---|---|
| 网络错误、超时、DNS/连接失败、HTTP 无法完成 | `ExchangeConnectionError`（`EXCHANGE_NETWORK_ERROR`） |
| `50011`、`50013`、HTTP `429` | `ExchangeRateLimitError`（`EXCHANGE_RATE_LIMIT`） |
| `50102`、`50105`、`50110`、`50111`、`50112`、`50113`、`50114` | `ExchangeAuthError`（`EXCHANGE_AUTH_ERROR`）；常见含义：时间戳过期、签名/Passphrase/Key 错误、权限不足 |
| `51008` | `ExchangeError(code="INSUFFICIENT_MARGIN")` |
| 其它非 0（含 `data[0].sCode` 非 0） | `ExchangeError(code="OKX_ERROR", details={"okx_code","okx_msg"})` |
| 缺少凭证（未发起网络请求） | `ExchangeAuthError(code="CREDENTIALS_MISSING")`，消息只含环境变量名 |
| 未知持仓模式（非 `net_mode` / `long_short_mode`） | `ExchangeNotSupportedError`（提示仅支持 net_mode 与 long_short_mode） |
| `side` 与 `position_side`/`posSide` 方向不一致（含 `reduce_only` 不匹配） | `ExchangeError(code="INVALID_ORDER")`（不发单；仅 long_short 的 hedge 方向校验） |
| 合约规格缺失 | `ExchangeError(code="INSTRUMENT_NOT_FOUND")` |
| 数量不足/非法 | `ExchangeError(code="INVALID_QUANTITY")` |
| 限价非法 | `ExchangeError(code="INVALID_PRICE")` |

- HTTP 错误响应体会被解析，优先用 OKX 的 `code/msg` 与 `data[0].sCode/sMsg` 映射；`429` 也按限频处理。
- 注意：实际 OKX 可能返回未列出的错误码/新文案；未识别的一律归 `OKX_ERROR` 并保留 `okx_code/okx_msg` 便于排查。**真实错误码/映射未在线上验证**，请以你的实测日志为准。
- 限频/重试：查询类可依实现重试；**下单/撤单不自动重试**。遇到 `50011`/429 时应降低频率、等待后再由用户确认是否重试。

### 3.7 公共 WebSocket（可选）

- `use_websocket: true` 且 `websockets` 包可用时，适配器启动后连接 `endpoints[env].ws_public`，订阅 `tickers` 频道，缓存最新 ticker；`get_ticker/get_tickers` 在缓存新鲜（`ws_cache_ttl_sec`，默认 3s）时优先返回缓存。
- 连接失败、缺包、断线会自动降级为 REST 轮询（**不阻塞、不报致命错误**）；断线重连/心跳按 `okx_ws.py` 实现。
- 仅公共行情；**不做私有 WebSocket**（订单/账户通过 REST 刷新）。`websockets==13.1` 仅此项可选依赖；未安装也能运行（REST）。
- Demo WS 端点默认 `wss://wspap.okx.com/ws/v5/public?brokerId=9999`（模板，443）；美国/澳大利亚为 `wss://wsuspap.okx.com/ws/v5/public`，欧盟为 `wss://wseeapap.okx.com/ws/v5/public`。OKX 官方公告 WS 8443 公网 2026-10-31、Colo 2026-11-16 下线，旧配置 `:8443` 会自动规范化为 443，路径/查询不变。真实 WS 连通性**未验证**。

### 3.8 OKX 双向持仓（long_short_mode）与对冲两腿（v3.1）

> 适用于 OKX 账户实际为 **`long_short_mode`（双向持仓 / 开平仓模式）** 的用户：**无需到 OKX 改回单向模式**；`net_mode` 账户的行为与旧版完全一致。核心实现见 `tradingflow/adapters/okx.py`（`_ensure_account_mode`/`place_order`/`_map_position`）与 `tradingflow/live/engine.py`（`_is_hedge_mode`）。

**① 自动识别（`pos_mode="auto"`，默认）**

- `config/exchanges.json.adapters.okx.pos_mode` 默认 **`"auto"`**（可写 `auto` / `net` / `long_short`；兼容 `long_short_mode`）。`connect()` / 发单前读取 `GET /api/v5/account/config` 的 `posMode`：`net_mode` → `net`、`long_short_mode` → `long_short`；**两者都支持并自动适配**。
- 连接后：`adapter.pos_mode` 为规范化 `"net"` / `"long_short"`；`adapter.account_pos_mode` 保留原始 `"net_mode"` / `"long_short_mode"`；`health()` 含 `pos_mode`、`account_pos_mode`、`hedge_mode`（=`pos_mode=="long_short"`）、`pos_mode_checked`；连接日志：`OKX 账户持仓模式：long_short_mode（双向持仓 / long_short）`（net 为 `net_mode（买卖模式 / net）`）。
- **以账户实际为准**：即使旧配置显式写 `pos_mode="net"` 或 `"long_short"` 且与账户不一致，也自动适配并写 warning（`auto_adapted: true`，日志“已按账户实际模式自动适配”）；**无需用户去 OKX 改设置**。仅当 `posMode` 为未知值（既非 `net_mode` 也非 `long_short_mode`）才抛 `ExchangeNotSupportedError`（提示仅支持这两种模式）。`verify_on_connect=true`（默认）时在 `connect()` 校验；`false` 时首次发单前仍会 `_ensure_account_mode()`。

**② long_short 下单 wire（每单必传 `posSide`，且不上送 `reduceOnly`）**

| 动作 | `side` | `posSide` | 本地 `reduce_only` |
|---|---|---|---|
| 开/加多 | `buy` | `long` | false |
| 开/加空 | `sell` | `short` | false |
| 平多 | `sell` | `long` | true |
| 平空 | `buy` | `short` | true |

```json
// 开/加多（long_short）
{"instId":"SOL-USDT-SWAP","tdMode":"cross","side":"buy","ordType":"market","sz":"1","posSide":"long"}
// 平多（long_short）：带 posSide=long，不带上送 reduceOnly
{"instId":"SOL-USDT-SWAP","tdMode":"cross","side":"sell","ordType":"market","sz":"1","posSide":"long"}
```

- 调用方未显式给 `position_side` 时按 `side` + `reduce_only` 推导：开仓 `buy→long` / `sell→short`；平仓 `sell→long` / `buy→short`。显式 `position_side` 与期望方向不一致（或 `reduce_only=true` 时 `side` 与 `position_side` 不匹配）→ `ExchangeError(code="INVALID_ORDER")`，**不发单**。
- **net 模式保持旧行为**：开/平仓均不传 `posSide`；平仓 `reduceOnly: true`（§3.5）。`posSide` 只在 long_short 分支写入 payload。
- `close_long`/`close_short`（引擎）与 `close_position(symbol, position_side="long"|"short")` 都按目标腿发对应 `side+posSide`；其它字段（`clOrdId`、价格精度、张数换算、响应/错误映射）与 §3.4/§3.5 相同。

**③ 持仓 / 手动 / 风控 / 策略（LiveEngine hedge）**

- `get_positions()` 在 long_short 下可同时返回同标的 `long`、`short` 两条（`side` 由 `posSide` 决定；`qty=abs(pos)*ctVal`；跳过 0 仓）；net 仍由 `pos` 正负决定 `side`。UI 已支持同标的列出多条；下单票 `平多` 只平 long 腿、`平空` 只平 short 腿；持仓行 `平仓` 也只平该行方向腿；**另一腿保留、不会自动平**。
- 手动 `open_long`/`open_short` 在 hedge 下允许**同时持多空**（同侧可加仓；`position_side=long/short`）；`close_long`/`close_short` 按 `(symbol, side)` 精确选同侧腿并 `_realize_close` 记对应腿。net/Paper 仍单仓：反向开仓先平旧仓。
- **风控**：hedge 开仓传给 `RiskManager` 的 `position_qty` = 该标的**两腿 `abs(qty)` 之和（gross）** → `max_position_notional` 按 gross 名义；net 仍为带符号单仓数量。开仓同样受单笔名义/频率/价格偏离/保证金约束。
- **策略 hedge 语义**：`long_exit`/`short_exit` **只平对应腿**；`long_entry`/`short_entry` 只开/检查对应腿（**已有同侧跳过、不重复开/加**）；`allow_reversal=true` 时允许反向腿保留并**同时持多空（对冲）**，`false` 时若已有反向腿则跳过新开；`long_entry` 与 `short_entry` 同时为真（`conflict`）整体跳过（含离场）；**绝不自动平另一腿**。net/Paper 完全旧逻辑（单仓；`allow_reversal=true` 反手=先平旧仓再开新仓）。
- **止损/止盈（保护线程）**：按 `(symbol, side)` 独立判断、独立退避（`_protective_key`）；命中哪条腿只平哪条腿（`_protective_close` 按对应 side 选腿）；另一腿不受影响。net 仍按 symbol 单仓。
- **风险提示**：双向持仓/对冲**不是无风险**——两腿可同时亏损、同时被强平（cross 全仓下亏损可侵蚀整个账户保证金）；手续费、滑点、资金费率（本软件未模拟）可能侵蚀“对冲”；止损/止盈是本地轮询单，可能失效或滑点；`allow_reversal=true` 会保留反向腿，`false` 才阻止在已有反向腿时开新腿。
- **验证范围**：上述 hedge 行为由 `tests/test_okx.py`（**58 passed**：auto-detect、全 hedge payload、`posSide` 映射、两腿 positions、方向校验）与 `tests/test_hedge_engine.py`（**13 passed**：手动多空并存、只平对应腿、gross 风控、策略/保护按 side）离线/mock 验证；**真实 OKX long_short 账户只读已实测（v3.2，未下单）；真实下单未验收**。请先用 demo 或极小资金逐腿核对 OKX 官网持仓、`平多`/`平空` 只影响对应腿与 gross 风控。

### 3.9 网络代理自动识别与共享连接池（v3.2 / v3.2b）

> 面向“必须走本地代理才能访问 OKX / 延迟过高”的环境。默认**自动识别**；**无代理环境自动直连，不强制代理**；不需要在界面新增配置（`exchange_settings` 无新 UI 项），配置位于 `config/exchanges.json.adapters.okx.proxy`。

**① `proxy="auto"` 解析顺序（`resolve_proxy` / `UrllibTransport`）**

1. **显式配置**：`http://host:port` 或 `host:port`（可含 `user:pass`，用于 HTTP CONNECT 的 `Proxy-Authorization: Basic`；日志/`health` 只显示脱敏 `host:port`，绝不打印口令）；显式 `"direct"`/`"off"`（也接受 `none`/`false`/`disabled`）**强制直连**。配置了无效值 → 按直连（`proxy_source=config-invalid`）。
2. **环境变量**：依次 `HTTPS_PROXY`/`https_proxy` → `ALL_PROXY`/`all_proxy` → `HTTP_PROXY`/`http_proxy`，并**尊重 `NO_PROXY`/`no_proxy`**（`*` 或域名后缀 → 直连 `no_proxy`）。
3. **Windows 系统代理**：HKCU `Software\Microsoft\Windows\CurrentVersion\Internet Settings` 的 `ProxyEnable` / `ProxyServer` / `ProxyOverride`（bypass → 直连 `system-bypass`；支持 `https=...;http=...` 形式）。
4. **本机回环常见 HTTP 代理端口探测**：`7897 / 7890 / 7891 / 7899 / 10809 / 20171 / 8080 / 8888 / 1080`（依次短超时）；向 `openapi.okx.com:443` 发送 `CONNECT ... HTTP/1.1` 且响应含 `200` 才采用（来源 **`local-auto`**，端点 `127.0.0.1:<port>`）。
5. 均不可用 → **直连**（`direct`）。

- **不支持 SOCKS5**：标准库无 SOCKS 客户端；`socks*` 环境变量会被跳过（继续尝试其它来源）；配置 `socks...` 值也不支持（→ 直连）。请使用 Clash **mixed/HTTP 入站**端口或 HTTP 代理。
- `proxy` 作用于 OKX **REST** 传输（默认 `UrllibTransport`，测试/自定义可注入 `transport`）；v5.2.1 起可选公共 WS 复用 REST 的 direct/proxy 路由（自行 CONNECT + socket），失败回退 REST，并支持动态 subscribe/unsubscribe。
- 解析结果在传输层缓存；修改环境变量/系统代理后建议重启程序或重连；`health.proxy`/`proxy_source` 可查看当前实际使用的端点/来源。

**② 可见性（脱敏）**

- `health()` 新增 **`proxy`**（如 `127.0.0.1:7897` / `direct` / `direct (NO_PROXY)`）与 **`proxy_source`**（`config` / `config-direct` / `config-invalid` / `env:HTTPS_PROXY` / `no_proxy` / `system` / `system-bypass` / `local-auto` / `direct` 等）；`OKX 适配器已连接` 日志（`system` 类别）包含 `proxy` / `proxy_source`。`proxy_info()` 仅返回脱敏摘要，**不含用户名/口令/请求头**。
- `base_url`/`endpoints[env].rest` 仍可显式覆盖（自定义网关/测试）；与代理是独立配置。

**③ 低延迟：HTTP/1.1 共享连接池 + 启动预热（v3.2b）**

- 默认 `UrllibTransport` 由逐请求连接改为 **`http.client` 线程安全共享连接池 + HTTP/1.1 `keep-alive`**：请求**借出**空闲连接、完成后**归还**；同一连接**同时只被一个请求使用**（`http.client` 单连接不可并发共享），多条连接可被多线程并行借用；**最多 8 条/目标**（scheme/host/port/代理端点）；经本地代理 `CONNECT` 后复用到同一隧道。
- **空闲 40s** 重建；响应 `will_close` 或连接异常时丢弃；`_acquire/_release` 由 `RLock` 保护。
- **启动预热**：`OkxExchange.connect()`（`verify_on_connect=true`，默认）成功后调用 `transport.warmup(count=5)`，**并行预热 5 条** CONNECT+TLS 连接并放回池中；引擎/UI 多线程首轮并发请求直接复用，避免各自 TLS 握手导致首轮 650–750ms/超时。`warmup` 失败不阻塞连接（忽略异常）。
- **GET/HEAD/OPTIONS** 遇到对端已关闭旧连接（`RemoteDisconnected`/`BadStatusLine` 等）时用新连接**安全重试 1 次**。
- **POST 永不自动重试**（下单/撤单不会因断连被重复提交）；超时/状态未知时由上层提示人工核对，**绝不自动重发**。
- `disconnect()` 关闭连接池；`transport` 参数仍可注入自定义实现（测试/高级用法）。

**④ 本机实测（2026-12-26，真实 OKX live 只读探测；自动代理 `127.0.0.1:7897`，`proxy_source=local-auto`）**

| 指标 | 实测 |
|---|---|
| `connect()` 总耗时 | **2.04s**（含 5 条连接预热、对时/合约规格/账户配置；此前单连接探测 1.6s；首个建连约 0.6–0.7s 正常） |
| 真实并发只读（v3.2b） | **6 线程 / 12 请求（balance×3、positions×3、tickers、ticker×2、open_orders、klines×2）→ 12/12 成功、0 失败** |
| 并发单请求 | **189.6–238.3ms**（balance/positions/orders/ticker/klines） |
| 批量 `get_tickers` 6 标的 | **448.1ms** |
| 首轮并发 | **最大 448.1ms，全部 <500ms**（此前每线程各自 TLS 握手 650–750ms 已解决） |
| 连接后 `last_latency_ms` | **252.5ms** |
| 连续 `get_balance` | **211.7–367.4ms，均值 244.6ms** |
| `get_ticker` | **199.2–228.1ms，均值 212.9ms** |
| 稳态 | 全部 **<500ms** |

本次真实账户 `pos_mode=long_short` **自动识别成功**（573 合约、只读余额/持仓成功，**未下单**）；并发只读使用用户只读凭证（**未下单**）。`last_latency_ms≈252.5ms` 沿用此前单连接探测。延迟受网络/代理/时段影响，**不是 SLA 或保证值**；以 `release/RELEASE_NOTES-1.0.0.md` 与当次实测为准。首次建连约 0.6–0.7s 属正常，复用后约 0.2–0.4s。

**⑤ 测试与边界**：`tests/test_transport_proxy.py` **9 passed**（无代理→直连、显式/环境/NO_PROXY、本机 CONNECT 探测、长连接复用、POST 不重试、代理口令脱敏、**多线程并发 GET 全成功、共享连接池跨线程复用**）；`test_okx.py` 58、`test_hedge_engine.py` 13、`test_leverage_sync.py` **28**；**v4.1 全量 pytest 351 passed**（85.00s）；native shell **743/743 PASS**（T1–T19；T1 63（全部历史按钮 +2）、T15 50、T16 62、T17 84、T18 88、T19 36；v3 419 回归全过）；studio v4.2 **316/316**（+v4 413）；chart v6 all-history 90/90 + 旧 v5 153/153。**真实下单/真实 set-leverage 未验收**；SOCKS5 不支持；公共 WS 不走此代理；延迟实测仅为单次本机探测。

### 3.10 OKX 账户实际杠杆同步（v4）

- **`max_leverage`（目录，公共）**：`GET /api/v5/public/instruments?instType=SWAP` 的 `lever` 已写入 `config/instruments.json`（2,135 个产品均含 `max_leverage`；如 BTC/ETH/SOL/XRP 100×、DOGE/ADA 50×、1INCH 20×；以快照/OKX 实际返回为准）。controller 为核心 6 标的 bootstrap meta 补齐 `max_leverage`；`全部标的` 浏览器显示 `最大杠杆` 列（来源提示“OKX 标的目录；实际杠杆以账户同步为准”）。`max_leverage` 是**最大可用杠杆**，不是账户实际杠杆/建议杠杆。
- **`get_leverages(symbols=None, force=False)`**：逐标的 `GET /api/v5/account/leverage-info?instId=<sym>&mgnMode=<td_mode>`（auth；`cross`），`ThreadPoolExecutor(max_workers=4)` 并发；`_map_leverage_rows()` 保留 `long`/`short`/`net`：`posSide=long/short/net` 分别映射；long/short 都有且不同时综合 `leverage` 取 **max**（两者字段仍各自保留），单边缺失用另一边，net 模式用 net；`mgnMode` 不符/`lever` 无效的行忽略；全部无效视为该标的失败。结果缓存 **30s**（`leverage_ttl_sec` 可选，默认 30；`force=True` 强制刷新）；空/未知/非 SWAP 标的省略；**单标的失败不影响其它**（`last_leverage_errors` 记录 `{symbol,code,message,okx_code}`，旧缓存保留）；全部失败抛最后映射错误。返回 `{symbol: {symbol,long,short,net,leverage,max_leverage,mgn_mode,source:"okx_account",updated_at_ms}}`，`max_leverage` 优先 meta/`symbols`，其次目录缓存；`health()`/日志不泄凭证。
- **引擎应用**：`LiveEngine._refresh_leverages()`（启动/激活标的后 `force=True`，正常运行约 **20s** TTL 节流）调用适配器；结果写 `self.leverage_map` 与 `leverage_updated_at_ms`，只保留合法字段并计算 `max_leverage` 回退。**失败仅记节流 WARNING 并保留旧值**，不阻塞启动/交易；变化写 `market` 日志“账户杠杆已同步”。`snapshot.live.leverage_map` / `leverage_updated_at_ms` **仅在 OKX 有数据时出现**；Paper/无该能力适配器保持旧 `live` 形状（`{armed,auto_trading}`）。
- **下单/风控**：`_leverage_for(symbol, side)` 优先 `leverage_map[symbol][long|short]`，其次综合 `leverage`/单边，未知或无效回退 `risk.leverage`（Paper 5×）；手动开多/开空按方向，平仓沿用目标腿；`req.leverage` 随单上送并传入 `RiskManager.check_order(leverage=...)`；策略手数用 `available × 实际杠杆` 估算可用保证金；protective 平仓沿用对应腿杠杆。净/Paper 旧行为不变。
- **真实只读实测（2026-12-26，live；未下单）**：`GET /account/leverage-info` 成功，核心 6 个标的（BTC/ETH/SOL/XRP/DOGE/ADA）**long/short 均 3×**；`max_leverage` 对应 100×/100×/100×/100×/50×/50×。**真实下单/杠杆变更未验收**；以 OKX 账户显示为准。
- **测试**：`tests/test_leverage_sync.py` **28 passed**（v4 17 + v4.1 11；映射/缓存/失败保留/`max_leverage`/engine `leverage_map`/TTL/手动/策略/protective/Paper 不变 + `set_leverage`/`set_symbol_leverage`）；全量 pytest 见 07。

### 3.11 账户杠杆设置（v4.1，`set-leverage` + 悬浮弹层）

- **入口/交互**：下单票 `杠杆 3× · 最大 100×` 徽标可点击 → `LeveragePopup`（`选择杠杆 · BTC/USDT`，400px；当前/最大/OKX 来源/更新时间、多空不同显示 `多 X× / 空 Y×`、快捷倍数 `[1,2,3,5,10,20,25,50,75,100]` 按 `max_leverage` 过滤且含 max、自定义整数 1..max、`确定`/`取消`；`Esc`/点外部关闭）。环境模型：OKX 已同步/未同步可编辑；**Paper 固定 5×、选项禁用、不发请求**；**回测/仅行情禁用**；`leverage_map` 刷新时同步弹层。账户区 `杠杆 3×` 显示同源实际值（**账户区 `杠杆 3×` 仅显示同源值，不绑定点击**；点击入口为下单票徽标）。
- **API**：`OkxExchange.set_leverage(symbol, leverage, *, mgn_mode=None)` → `POST /api/v5/account/set-leverage`：
  - 仅已知 **SWAP + tradable**；`leverage` 必须为 **1..max 的整数**（整数值 float/数字字符串可接受；非法 `INVALID_LEVERAGE`、**不发送请求**）；`max_leverage` 取 symbols meta → 目录 → 默认 100；先参数校验、后 `_ensure_auth()`（缺凭证 `CREDENTIALS_MISSING`）。
  - **`cross`（含 long_short）**：**合约级一次请求** `{"instId": sym, "lever": "<整数>", "mgnMode": "cross"}`，**不传 posSide / tdMode / reduceOnly**——**多空同时生效**（`posSide` 仅 isolated+long_short 才需要）。
  - `isolated` + `long_short`：分别 `posSide=long/short` 两次；`isolated` net：一次。`sCode` 非 0 → 映射错误；错误不记录请求头/密钥；成功后更新 adapter `_leverages_cache`（long/short/leverage=新值；net 模式 net=新值；其它保留旧 net）。
  - 返回 `{ok,symbol,long,short,net,leverage,max_leverage,mgn_mode,source:"okx_account",updated_at_ms}`。
- **引擎/控制器**：`bridge.set_symbol_leverage({symbol,leverage})` → controller（回测 `WRONG_MODE` 409；无引擎 `LIVE_ENGINE_UNAVAILABLE` 503）→ `LiveEngine.set_symbol_leverage`：active/tradable/范围校验；无 `set_leverage`（Paper/旧适配器）→ `LEVERAGE_NOT_SUPPORTED`（Paper 固定 `live.paper.leverage`/5×，不改状态）；认证/权限错误（`ExchangeAuthError` 或 code 含 AUTH/PERMISSION/CREDENTIALS/消息含“权限”）追加“修改杠杆需要交易权限的 API Key；当前只读/无权限 Key 无法设置”（保留原 code/status/details）；**仅成功**更新 `leverage_map[sym]`（long/short=new、leverage=new、max/mgn/source/updated）与 `leverage_updated_at_ms`、`_leverage_loaded_at`，写 system 日志（不含密钥）；失败/异常保持旧 map；返回 `{ok,symbol,leverage,long,short,max_leverage,mgn_mode,leverage_map,leverage_updated_at_ms}`。
- **UI 成功/失败**：成功即时 patch snapshot（`snapshotPatched`）、刷新账户区/徽标/保证金预估、toast、关弹层；失败弹层保持 + 内联红色错误（`LEVERAGE_NOT_SUPPORTED`、`WRONG_MODE`、`LIVE_ENGINE_UNAVAILABLE`、`INVALID_ARGUMENT`、`LEVERAGE_OUT_OF_RANGE`、权限/只读等有专门文案），恢复当前选中、**不改 `leverage_map`、不假装成功**、可重试/取消；`_lev_sanitize` 脱敏 URL/`sk-*`/`Authorization`/参数。
- **只读 Key 与边界**：用户当前 OKX Key 为**只读**；真实点选会显示“修改杠杆需要交易权限的 API Key（当前 Key 可能是只读 / 无交易权限）；请到 设置 → 交易所 API 更换后重试”，不崩、不假装成功。**真实 set-leverage 未执行**（避免改用户账户）；用 `FakeTransport`/`FakeBridge` + `test_leverage_sync.py` 验证请求构造/成功/失败/只读/失败保留/并发。`get_leverages` 只读链路仍正常（6 核心 long/short 3×）；**真实改杠杆/真实下单未验收**；实际是否生效以 OKX 账户为准。`cross` 改杠杆同时影响多空与既有仓位，务必谨慎。
- **测试**：`tests/test_leverage_sync.py` **28 passed**（v4 17 + v4.1 11：cross/isolated 请求、非法/未知/非 SWAP、认证错误、缓存/失败保留、engine 成功/失败/权限/日志）。

### 3.12 v4.2 真实 API 验证补充（只读 + 武装/解除武装；未下真单）

- **真实只读**：OKX 用用户保存的**只读** Key 真连：live 账户/持仓/行情/延迟、核心 6 标的 long/short **3×**、`max_leverage` 100×/50×；`get_leverages` 正常；**未下单**。
- **真实 live 武装/解除武装（v4.2 已实测）**：`TRADINGFLOW_LIVE_CONFIRM=YES` 环境变量闸门（已为当前 Windows 用户持久设置，`setx`）→ `live_master(True, confirmation=...)` 成功 `armed=True, auto_trading=False`、`leverage_map` 6；`disarm` 成功；**未下任何真实订单**。当前 Key 只读，真实下单仍会被交易所拒绝；**真实下单未执行/未验收**；武装成功不等于可成交/已验收，真实下单前仍需只读→模拟盘→极小资金逐级验证；`TRADINGFLOW_LIVE_CONFIRM=YES` 会降低环境闸门保护，勿在不受控环境保留。
- **真实 set-leverage**：**未执行**（只读 Key 被拒；预览日志 4 次 `设置标的杠杆失败：BTC-USDT-SWAP（EXCHANGE_AUTH_ERROR）`，UI 内联权限提示生效）；真实改杠杆/下单未验收；`get_leverages` 只读仍 6 核心 3×。
- **真实 AI**：真实 AI 优化已实测通过（`mean_reversion`，3.7s，2 changes，`validate_scheme=[]`）；真实 formula 因子 `量价动量比`、真实 AI 自定义指标 `SMC 结构区块`、回测 AI 分析亦已实测；真实 AI 输出质量需复核；真实 set-leverage 未执行。
- **测试**：pytest **400**（85.00s；旧 363 + test_okx_datasource 22 + test_backtest_live_sync 9 + test_logging_buffer 4 + test_backtest 2）；native shell **743/743**（T1–T19；T1 63、T15 50、T16 62、T17 84、T18 88、T19 36）；studio v4.2 **316/316**（+v4.1 242、v4 413）；chart v5 replay **153/153**（+旧 v4 130 等）。

### 3.13 v4.3 OKX 公共历史 K 线数据源 & 回测同步实盘

- **数据源 `okx`（公共行情，无需 Key）**：内置 `OkxKlineDataSource`（`tradingflow/datasources/okx_source.py`），显示 `OKX 实盘行情（同步实盘）`、is_demo=False；用 `/api/v5/market/candles`（最新/实时，含未收盘）、`/history-candles`（历史，after 向更早）、`/public/instruments`（ctVal）；复用 `exchanges.json` OKX 的 environment/proxy/端点；无 API Key/不读/不打印 Key；`data_sources.json` 新增 `okx` 块（root + 用户 data）。
- **全量分页**：`OkxExchange.get_history_klines(symbol,timeframe,limit=None,max_bars=300000)`（最新 300 根 + `/history-candles` after 向更早，每页≤100、升序去重、含最新未收盘；限速≤18–20 req/2s；cancel/progress）；**安全上限 300,000 根**（1m/5m 超限取最近 30 万（预计约 6–7 分钟，未实跑）；非 OKX 数据源 all 上限 10,000）；回测历史用 `get_historical` 再剔除最新未收盘；普通数值 limit 上限 300000（负数/0 仍 400）。
- **回测同步实盘**：`live.adapter=okx` 且存在 okx 源 → 回测/回测图默认自动用 OKX（`backtest.json.source` 空→auto；显式 `"synthetic"`/`"okx"` 优先；`"auto"` 恢复自动）；非 OKX 适配器回退 `data_sources.active`；回测引擎用已收盘 K 线（普通 limit=N 在最新未收盘时最多 N-1 根已收盘（如 16000→15999））、回测图 `get_realtime` 含未收盘；`get_backtest_source`/`set_backtest_source`；result `source_display_name`；AI prompt 非 demo 不出现合成；`btDataSourceLabel`/`btLiveSyncBadge`「● 同步实盘」；旧 synthetic 历史仍标合成；深度图仍回测合成盘口。
- **真实只读实测**：`get_backtest_source` → source okx / display OKX 实盘行情（同步实盘）/ is_demo false / live_sync true / auto true；回测模式 15m 30 根 2.0s（last close 49245.7 与实盘一致）；1500 根 4.842s；**1d 全量 2552 根 9.933s（串行；2020-01-01→2026-12-26）**；`run_backtest(trend_momentum,15m,200)` 3.18s → source okx/200 根/15 trades/-0.53%；native-shell 另测 39 trades；**只读公共 API、未下单**；15m 全量实测 **246,456 根**（2019-12-16T06:00Z→2026-12-26 11:45Z，最新未收盘；16 时间窗/8 workers/2,475 次 history 请求/0 限频；**301.278 秒（5 分 01 秒）**；并行策略：有效 target≥8,000 且周期≤1h 时间窗并行，4h/6h/12h/1d 串行；`limit≤1000` 走旧路径；1m/5m 截断 30 万预计约 6–7 分钟（未实跑）；1h 全量未实跑（按 16 窗估算约 1 分钟量级））；图内全部历史超时 **900s**。
- **测试**：`test_okx_datasource.py` 22、`test_backtest_live_sync.py` 9；pytest **400**；chart v6 **90/90**；native shell 真实 OKX 验收 **28/28**；真实 set-leverage/下单未验收；无 Key 泄漏。

### 3.14 v4.4 回测 16,000 根 & OKX 8,000 并行阈值

- **回测范围**：`K线数量` 50–16000 根（步进 100）；`回测范围` 新 `最近 90/180/365 天` + `16000 根（最大）`；`16000` 匹配最大预设、`16001` UI clamp 16000；controller 50–16000、engine 10–16000、`16001` → `INVALID_ARGUMENT`；`bars=16000` 结果/报告 `区间 … · 16000 根`；1d OKX 约 2552 根按实际可用；非 OKX 合成也支持 16000。
- **并行阈值**：`HISTORY_PARALLEL_MIN_BARS=8000`（旧 20000）；≥8000 且周期≤1h（1m/5m/15m/1h）时间窗并行；4h/6h/12h/1d 串行；16000 根 15m → 8 窗×约 2000 根、约 161 次 history 请求；`limit≤1000` 旧路径。
- **真实 16k 回测**：`mean_reversion` 15m 16000 根 × BTC/ETH/SOL/ADA、真实 OKX 公共行情：**184.5s**、330 笔、ret **-5.2851%**、warnings 13、`bars=16000`、`source=okx`、`is_demo=False`；4 标的数据并行约 70–90s + 引擎约 100s；单标的更快；首次约 3 分钟、busy bar 正常；1m/5m 较慢；历史结果 bars=16000；**未下单/无 Key 泄漏**。
- **限制**：回测 16000 与图表 all 300k/`backtest_chart_bars` 1500 独立；共享并行限速，避免并发多个大回测/全量拉取（本机实测并发触发 50011，单任务正常）；1d 历史不足 16000 按可用；真实下单/set-leverage 未验收。
- **测试（v4.4 时点）**：`test_okx_datasource.py` 22（+1 16000 并行规模）、`test_backtest_live_sync.py` 8（+1 16000）；pytest **393**；T18 **68/68**、T1–T19 **723/723**；真实 OKX 旧 28/28 + 16k 184.5s。

### 3.15 v4.5 回测性能：日志缓冲 + 行情缓存（GPU 未启用）

- **Profiling**：旧 16k 回测 **84% 耗时是逐条同步日志 I/O**（4,000×4 根 39.7s 中约 33.5s logger；40,000+ 调用）；数学/信号仅小头。
- **① 日志缓冲**：StructuredLogger 64KB 缓冲/≥64 条/0.5s/ERROR 立即 flush；轮转/格式不变；`flush()/close()` 幂等 → **16k×4 引擎 124.5s→14.9s（8.3×）**。
- **② 行情缓存**：`(source,symbol,timeframe,bars)` 已清洗 K 线，TTL 300s（`backtest.history_cache_ttl_sec` 可调；0 关闭；最多 32 条）；同范围再次回测跳过网络；日志 `回测行情缓存命中：N/M 个标的（TTL 300s，跳过网络取数）`；不同 bars 不复用。
- **真实 16k×4**：mean_reversion「布林回归（波动收敛过滤版）」6 因子、15m、BTC/ETH/SOL/ADA、真实 OKX：**首跑 88.5s、再次 20.7s（约 8×；无网络）**、174 笔、-3.0553%、无错误；首次取数约 68s 仍受 OKX 限速；旧 166.7/184.5s 为旧方案参照（保留）。
- **GPU/多核**：RTX 2060 6GB、驱动 591.86/CUDA 13.1；无 CUDA/nvcc、无 CuPy/PyTorch；PyOpenCL 安装/驱动初始化未成功；数学仅小头 → 收益远小于修日志；事件循环/风控/撮合须顺序；未引入 GPU 运行时；**GPU 未启用/未验收**。
- **限制/测试（v4.5 时点）**：共享限速，避免并发大回测/全量（实测并发可 50011）；回测 16k 与图表 all 300k 独立；1m/5m 较慢；`test_logging_buffer.py` 4、`test_backtest_live_sync.py` 9；pytest **398**；shell 723/chart 90/studio 316/41 图不变。

### 3.16 v4.6 回测输出：年化收益 / 多空分别盈利（OKX 真实示例）

- **年化**：`annualized_return_pct`、`period_days`；几何 365 天/年：`((final/initial)^(365/span_days)-1)×100`；`span_days`=equity_curve 首尾时间差（首根→末根）；**<1 天→null/—不年化**；final≤0→-100%；initial≤0/无效→null；旧结果 `result_annualized_return_pct` 回退。
- **多仓/空仓**：`long_profit`/`short_profit` 为各方向 trade pnl 之和（pnl 已扣手续费；合计=net_profit）、`long/short_winning_trades`、`long/short_win_rate_pct`；旧结果 `result_long_short_stats` 回退；**空仓=空头持仓 short 已实现净盈亏，不是无持仓**。
- **真实 OKX 示例**：`scheme_1196c9` EMA60/200 交叉离场、9000×4h、BTC+XAU、OKX：58 笔、+8.7969%（净 +8,796.95 USDT）、年化 **+2.0730%→+2.07%**、period **1499.8333 天**、多仓 28 笔 **+4,340.86**（53.57%，15 胜）、空仓 30 笔 **+4,456.09**（53.33%，16 胜）；合计=net_profit；旧结果回退；**未下单**。
- **UI/边界**：12 卡（新增 年化收益/多仓盈利/空仓盈利）；年化同步报告/AI prompt/元信息/导出/Toast/侧栏；年化为等效外推非承诺；短区间不年化；旧结果回退依赖曲线；多/空为已实现净 pnl；测试预计 400；41→42 图；verify 42。

### 3.17 v5.0 历史 K 线本地缓存 / 时间戳增量同步（OKX 数据源 & live）

- **文件**：`<data>/klines_cache/<source>/<symbol>/<timeframe>.csv（+ .meta.json/.meta.bak.json/.live.csv/.live.meta.json；旧 .json 首次懒迁移后删除）`；结构 `{schema_version,source,symbol,timeframe,updated_at_ms,last_sync_ms,first_time,last_time,count,history_complete,bars:[[t,o,h,l,c,v],…]}`；紧凑 JSON、升序去重；单文件 ≤300000 根，总缓存 ≤256MB（按 mtime 淘汰最旧、当前文件除外）。
- **语义**：`last_time` 覆盖当前未收盘 bar 且 `now-last_sync_ms <= sync_interval_sec`（默认 **30s**）→ 直接切片、**零网络**；过期但覆盖足够（`count>=limit` 或 `history_complete`）→ **只拉近期 `gap+2` 根**（含当前未收盘），按 time 合并（新覆盖同时间戳、未收盘 bar 更新）并落盘；首次/更早范围/损坏→原 OKX 分页/并行路径取全量并合并；全量后 `history_complete=true`，第二次 `all` 只读盘 + 至多 1 次近期请求；损坏/版本不符忽略并 warning 回退网络；原子写、进程内单飞（同 key 不并发重复拉）、按 key 锁。
- **配置**：`data_sources.klines_cache`（或数据源块 `klines_cache`）：`enabled`（默认 true）、`sync_interval_sec`（默认 30；别名 `ttl`/`ttl_sec`）、`max_bars`（默认 300000）、`max_total_mb`（默认 256）；`data_dir` 空（离线单测旧路径）不启用；可删除缓存目录重建。
- **接入**：`controller` live 分支（`KlineCacheStore/read_klines_cached`）与 `datasources/okx_source.py`（回测/全部历史）均接入；回测图表与回测共用缓存；缓存只加速重复取数，不改变数据/策略/结果；TTL 内可能非最新，交易/看盘以交易所为准。
- **回测本地优先 + 时间区间（v5.0）**：BacktestTab `回测范围` 新增 `自定义时间区间`（开始/结束时间）、`下载/同步数据`、本地数据状态（`本地数据：…`）；`prepare_backtest_data` 先下载/增量同步到缓存；`run_backtest(start_time/end_time, data_mode:"local")` **只读本地**（不发网络；未就绪先同步；区间已收盘 10–16000 校验）；报告 `区间`=所选区间；**仅已收盘 K 线**：自动剔除最新未完成 bar（`excluded_unfinished_bars`；`bars`=实际已收盘；本地/实时同样过滤；结束可为现在/未来但只算已收盘）；并行范围扩至 **≤12h**（4h/6h/12h 并行；1d 串行；`HISTORY_PARALLEL_MAX_TF_MS=12h`）；缓存命中 0/1 次近期请求。
- **性能（实测）**：缓存基准 4h 9000×2 冷 21.376s/热 0.100s、15m 16000×1 冷 22.740s/热 0.123s、1d all 冷 18.386s/热 0.027s；真实本地优先回测 9000×4h×2 冷 **26.12s**/热 **1.40s**（bars 9000、58 笔、+8.7969%）、16000×15m×1 冷 **27.19s**/热 **4.51s**（bars 16000、39 笔、-1.3809%），均 <30s；4 标的 16k 冷启动约 640 次分页/OKX 限速 → 最低约 65s（首次不可能 <30s）；真实 16k×4 热未单独实测；此前 v4.6 16k 4 标的 184.5s 等历史数字保留。
- **测试**：`tests/` 新增缓存相关测试（v5.1 最终：pytest **515 passed / 92.41s**（lead clean 全量 92.41s；独立复核 95.87s）、native shell **T1–T20 788/788**（T1 63、T16 62、T18 98、T19 36、T20 35；T18 88→98、T20 35；T1–T19 基线 743+10=753）、chart **v7 165/165**（+旧 v6 90/153/130/197/206/100/QA14/17/static217）、studio **v5 225/225**（+旧 v4.2 316/316、v4.1 242/242、v4 413/413）、**47 图**（43–45 shell 22:39、46/47 studio 22:49）；`test_backtest_local_range` 7 项）；`test_okx_datasource.py` 等回归。

### 3.18 V5.2.1 优化计划实施：网络 transport / 缓存完整性 / 实盘安全（代码完成，未打包）

> 产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**代码完成、自动化回归中、未打包，最终打包等待指令**。`release/` 旧签名产物/旧发布说明未改；**48 图不变**。

**① 网络 transport 与指标**

- `okx.py`：auto 路由健康竞速、60s 刷新、故障切换；并行本地代理探测总预算 0.45s；共享 `SSLContext`；DNS 缓存 + deadline；默认 IPv4；`TCP_NODELAY`；1.8s 单请求总 deadline；GET 陈旧重试共享预算；POST 单次；统一 public/private 令牌桶；并行 connect；warmup 超时回收；时间中点 + 多样本中位数。
- `okx_ws.py`：复用 REST direct/proxy 路由（自行 CONNECT + socket）、REST 兜底、动态 subscribe/unsubscribe。
- `health.network`：`route/source/direct/sample_count/p50_ms/p95_ms/last/transport/adapter/rate_limit`；transport 样本含 `dns_ms/connect_ms/tls_ms/ttfb_ms/total_ms`。
- 回退：`transport_optimizations:false` 或 `network_transport.enabled:false`；`route_mode:"legacy"`；显式 proxy URL 严格代理，只有 `auto` 才竞速。

**② 当前真实网络实测（只读，未启动程序）**

| 指标 | 结果 |
|---|---|
| OKX `public/time` | **5/5 均 1.8s 超时** |
| P50 / P95 | **1807.913ms / 1815.945ms** |
| HTTP code | **全 null** |
| `connect_ms` | **≈1799.983ms**，阻塞在 TCP connect |
| DNS | **8.763ms** 返回 `169.254.0.2` |
| `169.254.0.2:443` | **2002.24ms 超时** |
| auto 路由 | **仅发现 direct**；无 env/system/local proxy |
| loopback 基线 | P50 **0.298ms** / P95 **0.525ms** |

**P50≤200 / P95≤400 未达标，不能宣称达标**。应先排查 TUN/VPN/路由/DNS，不能放大 deadline 伪装成功；loopback 基线只说明应用开销小。

**③ 缓存完整性与只读**

- per-key `RLock`（弱引用 + 4096 软上限）供 full 读改写/live flush 共用；CSV 可解析但 meta `count/first_time/last_time/csv_bytes` 不一致 → `history_complete=false` + `.meta.evidence.json`（最多 4）；仅完全匹配 backup/legacy 才恢复 `hc=true`。
- hot/full 按 `TF_MS` 检查内部连续，有洞 `hc=false`；full 缺失由 hot 恢复 `hc=false` 底稿；`load_full_live_view` 纯内存合并永不写盘；`load/load_tail(persist=False)` 只读。
- save 前校验非空/覆盖目标/末根不倒退/连续；空/不足 fetch 不刷新 `last_sync_ms/hc`；`max_bars` 统一；旧 JSON 迁移成功后删除；锁/告警/live maps 有界。
- load/load_live/view 返回 `offline/stale/cache_age_ms/last_ok_ms/last_sync_ms`；控制器离线缓存 `source="okx_cache"`，仅只读显示，不伪造账户/交易。

**④ 实盘安全与冷却**

- `set_mode("live")` 同模式幂等；重建前 stop/join 旧引擎，失败不留孤儿。
- 异步平仓 pending context 按终态最终累计 `filled_qty` 幂等结算一次，部分成交后撤单也结算。
- `circuit_breaker_enabled=false` 时 `MAX_DRAWDOWN` 不熔断；正冷却到期且权益高于熔断触发权益后惰性自动解除，重置峰值/连亏/订单窗口；`0` 仅手动。
- 网络 502/429/404/409/400/503 统一映射；health/bootstrap/root 增加 `release_name="v5.2.1"`，`__version__` 仍 `1.0.0`。

**⑤ 验证**

- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- pytest **669 passed / 109.58s（0 失败）**；network **112 passed**；缓存+回测 **114 passed**；UI native **15 passed**；shell T14/T21/T23/T24/T25 **125/125**；T23/T24/T25 复核 **60/60**；区域/时钟改动前完整 **T1–T26 915/915**；改动后相关 **T4/T15/T21/T23/T24/T25/T26 183/183，0 失败**。
- 真实下单/私有交易、真实 set-leverage、安装/卸载仍未验收；本轮未打包，不声明新哈希/新大小。

### 3.19 官方 API 对照 / 区域域名

| `api_region` | 环境 | REST | WS public / private |
|---|---|---|---|
| `global` | demo | `https://openapi.okx.com` | `wss://wspap.okx.com/ws/v5/public` / `wss://wspap.okx.com/ws/v5/private` |
| `global` | live | `https://openapi.okx.com` | `wss://ws.okx.com/ws/v5/public` / `wss://ws.okx.com/ws/v5/private` |
| `us`（美国/澳大利亚） | demo | `https://us.okx.com` | `wss://wsuspap.okx.com/ws/v5/public` / `wss://wsuspap.okx.com/ws/v5/private` |
| `us`（美国/澳大利亚） | live | `https://us.okx.com` | `wss://wsus.okx.com/ws/v5/public` / `wss://wsus.okx.com/ws/v5/private` |
| `eea`（欧盟） | demo | `https://eea.okx.com` | `wss://wseeapap.okx.com/ws/v5/public` / `wss://wseeapap.okx.com/ws/v5/private` |
| `eea`（欧盟） | live | `https://eea.okx.com` | `wss://wseea.okx.com/ws/v5/public` / `wss://wseea.okx.com/ws/v5/private` |

- **覆盖顺序**：显式 `rest/base_url/ws_public/ws_private` > `region_endpoints[api_region][environment]` > 旧 `endpoints`（仅 global 兼容）> 官方默认。非法 `api_region` 在联网前报 `INVALID_CONFIG`。
- **WS 443**：OKX 官方公告 WebSocket 8443 公网 2026-10-31、Colo 2026-11-16 下线；global/us/eea 的 demo/live 统一使用 443（wss 默认 443，移除 `:8443`），路径不变。代码会把旧配置 `:8443` 自动规范化为 443，保留路径/查询参数。
- **REST 对照**：`OK-ACCESS-TIMESTAMP` 继续使用 UTC ISO8601 毫秒（现有 `build_iso_timestamp` 正确）；`recv_window_ms` 强制上限 30000ms，与官方 30 秒一致；`_maybe_sync_time` 复用 `align_api_clock`，仅在已成功对时后按 600s / 偏移≥30s 且间隔≥30s 刷新，失败不阻断私有请求。
- **账户侧管理**：API Key 权限、IP 绑定、闲置删除由 OKX 账户侧管理；程序不在日志/health/API 响应中打印凭证，用户凭证仅从环境变量或本机 `secrets.local.json` 读取/保存。
- **公共数据源**：`okx_source` 支持覆盖 `api_region` / `region_endpoints` / `network_transport`；`health` / `_public_env` 返回对应区域端点。
- **测试**：官方 6 组 region/env 端点、旧 8443 规范化、显式覆盖、非法 region 拒绝；network 相关 **112 passed**。
- **物理结论不变**：当前直连 DNS `169.254.0.2`、TCP443 超时，P50 1807.913ms / P95 1815.945ms 未达标；区域域名/443 修复不能替代路由修复。

### 3.20 时钟补偿对齐

- **显式 API**：新增 `OkxExchange.align_api_clock(samples=3, force=True)`。每样本记录发送/接收本地时间，以 `(sent+received)/2` 中点估算服务器偏移；多样本取中位数，结合 MAD 抖动与 RTT。
- **返回**：`ok/samples/offset_ms/jitter_ms/rtt_ms/last_ok_ms/last_error`。
- **成功语义**：只有至少一个有效 `public/time` 样本才更新 `_time_synced_at`；失败不冒充已对齐。`_maybe_sync_time` 复用该方法；connect 失败即抛，后台刷新失败保留旧偏移。
- **窗口/时间戳**：`recv_window_ms` 强制上限 30000ms，避免违反官方 30 秒窗口；`OK-ACCESS-TIMESTAMP` 继续 UTC ISO8601 毫秒。
- **可观测性**：`health.time_sync` 增加对齐质量与 `recv_window_ms`。
- **测试**：新增 3 项（偏移 1234ms 对齐、失败不标记 synced、60s 配置收敛 30s），相关 4 项通过（含 connect 网络失败不重复对时请求）。
- **直连复测**：deadline=1.2s、2 样本，global/us/eea 三区域 `align_api_clock` 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；说明阻塞发生在获得服务器时钟响应之前（TCP/路由不可达），不是时钟补偿算法问题。

### 3.21 策略工坊 v5.3：live 事件回放与 API 安全（代码/测试/解耦完成，未打包）

> 产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

- **逐笔/订单流回放**：`event_source` 支持 `provided/live/synthetic/auto`；显式 `events` 优先，其次 live trades/orderbook，最后才显式合成。真实事件不足返回 `REPLAY_INSUFFICIENT_REAL_EVENTS`，不会静默伪造。
- **事件规范化**：`trade/orderbook` 校验时间、价格、数量、side、bid/ask、symbol，稳定按 UTC 毫秒排序；UI 消费后端 normalized events，fills 绑定 event_index；订单流统计溢出返回 `NUMERIC_OVERFLOW`。
- **单位修复**：UI 仓位 ratio 明确转换为后端 `position_size_pct`（1–100），避免 100 倍单位错误。
- **API 安全**：非回环绑定默认拒绝；远程必须 `allow_remote=true` 且配置 `api_token` 或 `TRADINGFLOW_API_TOKEN`，除 `GET /api/health` 外要求 Bearer token。Host/Origin 白名单与 JSON 写请求约束继续生效。
- **策略 API**：`POST /api/strategy/optimize|forward|portfolio|replay|ai-auto`；Bridge `optimize_strategy`、`forward_validate_strategy`、`run_portfolio_backtest`、`run_event_replay`、`ai_auto_optimize_strategy`；`save_result` 默认 false。
- **验证**：pytest **906 passed / 125.38s，0 失败**；策略 204、安全/Pine 150；性能无实质回退。真实下单/私有交易、真实 set-leverage、安装/卸载仍未验收。

### 3.22 TradingFlow V5.5：Pine strategy / request.security / 命名与路径（未打包）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](../reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> 产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录仍为 `E:\Workcore\polaris-quant`。

- **命名/路径**：TradingFlow/tradingflow/TRADINGFLOW；新数据目录 `%LOCALAPPDATA%\TradingFlow`，旧 `POLARIS_DATA_DIR`/`POLARIS_PORTABLE` 与 `%LOCALAPPDATA%\PolarisQuant` 仅兼容回退。
- **Pine 标准库**：`pine_stdlib.py` 273 项（full 117/partial 117/unsupported 39）；unsupported 明确报错，不静默返回伪数值。
- **Pine strategy**：`pine_strategy.py` 为单标的离线 bar 撮合；支持 entry/order/close/exit/cancel、下一 bar 成交、佣金/滑点、pyramiding/default_qty、部分平仓、权益/交易/订单/指标与 RiskManager。**不是 TradingView 全量 Pine/经纪商模拟器**。
- **request.security**：多 symbol/HTF/LTF/lookahead/gaps；默认 `lookahead_off + gaps_off`，仅使用已确认高周期 bar。动态 input、tuple/map、数组动态下标、函数 return 增强兼容。
- **边界**：完整清单/样例/限制见 [pine-compatibility.md](../reports/v5.5/pine-compatibility.md)。Pine strategy 结果不等于真实成交，实盘仍须只读→demo→极小资金逐级验证。
- **UI/资源**：新 Logo 资源 `assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`；绘图工具/JSON 模板/多品种 overlay、1/2/4 图与 detach 跨屏、四档分辨率与 DPR1.0/1.25/1.5 响应式均为本地显示能力，不改变交易所订单/账户语义。
- **验证**：第二轮源码解耦后全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983；新增 15 个拆分测试文件 293 项）；Pine 专项 199、绘图/网格/生命周期 132、响应式 69（V5.5 功能阶段）；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915。真实下单/私有交易、真实 set-leverage、安装/卸载仍未验收。

### 3.23 源码解耦（第二轮，2026-12-29）：OKX 传输层拆分

> 本节为第二轮源码解耦后的最新口径；前文 983 passed 为拆分前功能阶段记录。版本仍 **v5.5**，未打包；`release/` 不变；本轮未重新生成源码 ZIP。完整报告：[decoupling-round2.md](../reports/v5.5/decoupling-round2.md)。

- **拆分**：`tradingflow/adapters/okx.py` **4,528 → 3,139 行**（-30.7%）；新增 `tradingflow/adapters/okx_transport.py` **1,497 行**，承载端点/签名/代理/指标/令牌桶/HTTP 传输；`OkxExchange` 业务与公共适配器接口仍在 `okx.py`。
- **依赖方向**：`okx.py → okx_transport.py`；`okx_transport.py` 不反向 import `okx.py`，无循环依赖（AST + 独立子进程 import 校验）。新增交易所适配器应依赖 `tradingflow.adapters` 的公共适配器契约，不应直接依赖 `okx_transport` 内部函数/常量。
- **兼容性**：`okx.py` 回导全部被移动的公开/私有名字，`__all__` 不变；模块级 `__setattr__` 将传输层名字同步到 `okx_transport`，兼容测试/扩展对 `okx._env_proxy` 等模块级 monkeypatch。被移动函数内部从 `okx_transport` 全局解析依赖；若重绑定其它已移动 helper，应改 patch 其新所属模块并回归。
- **未改语义**：端点、签名、代理、连接池、限频、错误映射、`OkxExchange` 下单/撤单/账户/持仓/杠杆等业务语义均未改；本轮没有新增交易所或适配器协议；真实下单/私有交易、真实 set-leverage 仍未验收。
- **风险/边界**：`okx.py` 仍约 3.1k 行（`OkxExchange` 业务），继续拆分建议以离线契约 + 真实只读/模拟盘回归为前提；`__module__` 变化与 monkeypatch 边界见 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md) §16.1。
- **验证**：compileall 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 293 项；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915。

- **附带修复（与 OKX 适配器/传输层无关）**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。

## 4. 验证路径：只读 → 模拟盘 → 实盘

> **强约束**：按顺序逐级验证；任何一级未通过都不要进入下一级。**不要一上来就用真实资金或直接开自动交易。** 本版本**公共只读行情已实测**（`openapi.okx.com` 无凭证：`BTC-USDT-SWAP`、`BTC-USDT` 现货、`0G-USD_UM_XPERP-310905`；SPOT 15m K 线 5 根/盘口 5 档/逐笔 5 笔；目录 2,135），但**demo 私有交易、真实下单未验收（v3.2 真实 live 只读已实测，未下单）**；以下为你自己的验证步骤，不是“已通过”的声明。
>
> **怎么操作**：原生窗口可直接完成环境确认、深度图/盘口查看、手动下单/平仓/撤单与总开关操作（推荐）；需要脚本核对时，使用 `--no-open --port 8765`（无界面 API 模式）执行下方的 `Invoke-RestMethod` 命令。**不要同时**在同一数据目录上开原生窗口和 API 模式进程。原生窗口不监听 8765，因此下面的 `$base` 命令需要另行启动 API 模式才可用。

### 阶段 0：离线自检（无网络、无真实凭证）

```powershell
cd E:\Workcore\polaris-quant
.venv\Scripts\python.exe -m pytest -q tests/test_okx.py
```

应全部通过（离线：签名向量、payload、映射、错误码等）。也可运行完整测试 `.venv\Scripts\python.exe -m pytest -q` 与打包冒烟 `scripts\smoke_test_dist.py`（后者仅 Paper）。

检查你的配置（不启动真实下单）：`config/live.json.adapter`、`config/exchanges.json.adapters.okx.environment`、`config/symbols.json` 的 `contract_size/price_precision/...` 是否与 OKX 实际合约一致。先备份 `config/` 目录。

### 阶段 1：只读凭证（不交易）

目的：确认网络可达、签名/对时/权限/账户读取/行情归一化正常，**不产生任何订单**。

1. 准备**只读** API Key（`Read` 权限，无 `Trade`、无 `Withdraw`；建议 IP 白名单）。优先使用模拟盘只读 Key（`environment="demo"`）；如果你只有只读实盘 Key，也可用 `environment="live"` 仅做读取——但此时 `is_real_money=true`，**绝对不要开启实盘总开关/自动交易，也不要设置 `TRADINGFLOW_LIVE_CONFIRM`**；只读 Key 无法下单，但请以“不武装、不触碰交易按钮”为准。
2. 设置凭证（环境变量或 `secrets.local.json`）；`exchanges.json` 设 `environment` 为对应环境（`demo` 或 `live`）；`live.json` 设 `adapter:"okx"`；`live.strategy.auto_trading_default` 保持 false；不要设置 `TRADINGFLOW_LIVE_CONFIRM`。重启程序。
3. 观察启动：原生界面顶栏/账户区应显示 OKX 及对应环境（模拟盘/实盘）、未武装、自动交易关闭；底部运行日志应显示 OKX 连接成功（不含密钥），并显示 `OKX 账户持仓模式：net_mode（买卖模式 / net）` 或 `long_short_mode（双向持仓 / long_short）`。连接日志还带 `proxy`/`proxy_source`（如 `127.0.0.1:7897` / `local-auto` 或 `direct`）；`GET /api/bootstrap`/诊断可见 `health.proxy`、`health.proxy_source`。若用 API 模式，`GET /api/bootstrap` 应返回 `live.adapter="okx"`、`environment` 对应、`armed=false`、`auto_trading=false`。若连接失败，看日志/错误：网络/DNS/代理（§3.9）、时间同步、`501xx` 认证、未知 `posMode` 等。**net 与 long_short 均支持，无需到 OKX 切换模式**；若旧配置显式值与账户不符，日志会有“已按账户实际模式自动适配”warning。
4. 只读检查（PowerShell，**需先以 `--no-open --port 8765` 启动自动化 API 模式**）：

```powershell
$base = "http://127.0.0.1:8765"
Invoke-RestMethod "$base/api/bootstrap" | Select-Object -ExpandProperty live | Format-List
Invoke-RestMethod "$base/api/snapshot" | Select-Object mode,@{n='adapter';e={$_.adapter.adapter_id}},@{n='equity';e={$_.account.equity}}
Invoke-RestMethod "$base/api/klines?symbol=BTC-USDT-SWAP&timeframe=15m&limit=120" | Select-Object -ExpandProperty klines | Select-Object -First 2
Invoke-RestMethod "$base/api/orderbook?symbol=BTC-USDT-SWAP" | Select-Object -ExpandProperty asks | Select-Object -First 3
```

预期：`live.adapter=okx`、`armed=False`、`auto_trading=False`；快照显示 OKX 账户权益/持仓/行情；K 线/盘口数值合理；日志无认证错误。若只读 Key 出现 `501xx`，检查 Key/Secret/Passphrase/环境是否对应（demo Key 不能用于 live，反之亦然）、时间是否准确、IP 白名单、权限；不要在聊天/工单中贴出密钥。
**v4 杠杆只读检查**：确认 `GET /api/snapshot` 的 `live.leverage_map`（按当前已加载/激活标的）含 `long`/`short`/`leverage`/`max_leverage`/`source="okx_account"`/`updated_at_ms`，且与 OKX 账户杠杆一致（真实只读实测核心标的 3×；`max_leverage` 为目录值，如 BTC 100×）；`leverage_updated_at_ms` 随同步更新。无 `leverage_map` 时下单票显示 `（默认）`，不影响只读。`get_leverages()` 30s 缓存、engine 约 20s 刷新；失败保留旧值/告警。**v4.1**：可点开 `选择杠杆` 弹层查看当前/最大/来源（只读不改变账户）；只读 Key 点选会内联提示需交易权限；**不要用真实账户测试 set-leverage**（真实 set-leverage 未执行/未验收）。**真实下单未验收**；不要为测试杠杆而下单。
5. **不要**点击“实盘总开关”、不要开启自动交易、不要调用 `/api/orders`。确认 `armed=false` 后关闭程序。若此阶段使用 live 只读 Key，界面会显示实盘环境（因为环境是 live）——这是环境标识，不代表已授权交易；再次确认没有设置 env 闸门/未 armed。

### 阶段 2：模拟盘（demo）交易（不涉及真实资金）

目的：在 OKX 模拟盘验证签名、下单、查单、持仓、平仓、撤单、错误映射与安全闸门。

1. 使用 OKX **模拟盘**的 API Key（在 OKX 模拟盘环境中创建；有 `Trade` 权限；模拟盘与实盘凭证不同）；`exchanges.json.environment="demo"`；`live.adapter="okx"`；**不要**设置 `TRADINGFLOW_LIVE_CONFIRM`（demo 不需要）；重启。
2. 启动后确认界面/快照：顶栏环境胶囊显示 `OKX · 模拟盘`、`is_real_money=false`、`armed=false`、`auto_trading=false`。
3. 先测安全闸门（不应下单）：原生界面未武装时 `买入开多`/`卖出开空` 按钮禁用并提示“实盘总开关未开启：开仓前请先在顶部武装；平仓不受限，仍需二次确认”；或（API 模式）直接 `POST /api/orders` 开仓（`confirm:true`）→ 应 409 `LIVE_NOT_ARMED`。确认日志/响应无密钥。
4. 在原生界面点击顶栏 `实盘总开关 · 未武装`，在弹窗输入确认短语（默认 `ARM LIVE TRADING`）开启（demo 只需短语，无需 env 闸门）；确认按钮变 `实盘总开关 · 已武装`、`armed=true`、`auto=false`。**不要急着开 auto**。
5. 用最小可交易手数做**手动**测试（例如 1 手或该标的最小手数；注意 `minSz`/最小名义与 `symbols.contract_size` 对齐）：
   - 先下一笔**远离市价**的限价单（远离幅度须在风控 ±1.5% 内；若需要更远的可临时调整 `risk.json.max_price_deviation_pct`，但测试后恢复）→ 确认出现在未成交委托（原生界面委托列表或 `GET /api/orders`），再撤单 → 状态 canceled；
   - 市价开多/开空最小手数（原生界面 `买入开多`/`卖出开空` + 二次确认；或 API）→ 记录返回的 `ordId`、`filled_qty`、`avg_price`；在 OKX 模拟盘网页端核对订单/持仓；检查 TradingFlow 的持仓 `qty`/`lots` 与 OKX 是否一致（重点看 `ctVal` 换算）；
   - 用 `平多`/`平空`（原生界面，二次确认）或 `close_long`/`close_short`（API，reduce-only）→ 确认 OKX 持仓归零、TradingFlow 持仓消失、无反向开仓；用错误方向平仓/无持仓平仓应返回 `NO_POSITION` 等错误；
   - 检查日志有 `orders`/`risk`/`errors`；确认未出现密钥/Passphrase/签名；检查账户/持仓/委托刷新（原生界面右侧账户区或 `GET /api/snapshot`）；
   - 重新启动程序，确认 `armed/auto` 恢复为 false（`always_disarm_on_start`），OKX 上已有持仓随重启出现在快照中但不会自动交易；
   - 测试错误路径：错误确认短语 400、回测模式下单被拒（原生界面下单按钮禁用；API → 409 `WRONG_MODE`）、平仓无需 armed（可先 disarm 再平测一次）、限价偏离 >1.5% 被拒等。
6. 以上通过后，才考虑小仓位开启 **auto**（demo）观察至少若干个新收盘 bar（注意首次评估只观察不发单）；验证止损/止盈（若启用）在 demo 的 reduce-only 行为；之后关闭 auto 与总开关。若此阶段任何映射/数量/撤单/持仓不一致，**不要进入实盘**，记录日志（脱敏）并排查 `tests/test_okx.py` 对应逻辑或适配器。

> **若你的账户是 `long_short_mode`（双向持仓），额外做以下 demo 验证**（真实 long_short 未验收）：
> - 确认连接日志为 `OKX 账户持仓模式：long_short_mode（双向持仓 / long_short）`，`health.pos_mode="long_short"`、`health.account_pos_mode="long_short_mode"`、`health.hedge_mode=true`；无需去 OKX 改回单向。
> - 同一标的先 `买入开多` 再 `卖出开空` → 持仓同时出现多、空两条；`平多` 只平多腿、空腿保留；再 `平空` 只平空腿（或反向顺序）；持仓行 `平仓` 也只平该行方向腿。核对 OKX 官网订单带 `posSide=long/short`、**不带 `reduceOnly`**。
> - 两腿合计接近 `max_position_notional` 时新开仓被 `RISK_POSITION_NOTIONAL` 拒绝（gross 口径）；平掉一腿后可再开。
> - 策略：`long_exit`/`short_exit` 只平对应腿；`long_entry`/`short_entry` 只开/检查对应腿（已有同侧跳过）；`allow_reversal=true` 时保留反向腿（可同时多空）、`false` 时已有反向腿跳过新开；`long_entry` 与 `short_entry` 同为真（conflict）整体跳过；**不自动平另一腿**。
> - 保护：仅多腿或仅空腿触发止损/止盈时只平命中腿，另一腿保留；两腿同时触发各自独立退避。

### 阶段 3：实盘（live，真实资金）——高风险，仅在你充分理解风险后

**前提**：阶段 0、1、2 全部通过；你已阅读并接受 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)；你使用独立小额账户/子账户；API Key 仅有 `Trade` 权限、无 `Withdraw`、已设 IP 白名单；你清醒且能持续盯盘。

1. 创建**实盘** API Key（与 demo 不同）；设置 `exchanges.json.environment="live"`；`live.json.adapter="okx"`；在系统环境变量中设置 `TRADINGFLOW_LIVE_CONFIRM=YES`（按 `live.safety` 默认；设置后需重启程序/终端使其生效）；重启。
2. 启动后确认顶栏显示 **`OKX · 实盘`**（红色）与真实资金警告（总开关弹窗/下单确认框）；`armed=false`、`auto=false`；若使用 API 模式，`GET /api/bootstrap.live.env_gate_ok` 应为 true（如果 false，先不要继续，按提示设置环境变量并重启）。
3. 先做与 demo 相同的手动最小测试：武装（输入确认短语）→ 最小手数限价/市价开仓 → 在 OKX 官网/App 核对订单与持仓 → reduce-only 平仓 → 核对；期间**不要开启自动交易**。建议先下最小限价单测试撤单，再市价极小仓位开平。
4. 观察至少一轮行情/刷新周期；确认推送/轮询正常、无异常日志、无重复下单（确认 `orders` 日志与 OKX 委托记录一一对应；如有不一致，立即关闭总开关/auto 并人工核对）。
5. 只有在手动验证完全通过、你完全理解自动策略逻辑与风险后，才考虑在**小资金**下开启 auto；建议先在风控页「每次下单仓位与订单模式」设极小仓位（固定手数/名义/保证金%/权益%，或调低 `max_available_position_pct`），低杠杆/小仓位，并设置好 `risk.json` 止损/最大回撤/连续亏损熔断（旧 `live.strategy.signal_order_lots` 仅旧兼容/回退）；持续监控；随时准备关闭总开关或退出程序。**本版本未做真实资金验收；是否使用、使用多少资金完全由你决定并自担风险。**
6. 结束后：关闭 auto → 关闭总开关 → 手动处理 OKX 剩余持仓（TradingFlow 不会因退出而自动平仓）→ 退出程序；按需轮换 API Key。

### 4.1 上线前检查表

- [ ] `tests/test_okx.py` 离线通过；打包产物冒烟通过（Paper）。
- [ ] 网络可稳定访问 OKX，系统时间准确；无代理/DNS 问题。
- [ ] `environment` 与凭证类型匹配（demo Key 配 demo；live Key 配 live）；只读 Key 不用于交易。
- [ ] `posMode` 为 `net_mode` 或 `long_short_mode` 均可（`pos_mode=auto` 已识别；日志/`health.account_pos_mode`、`hedge_mode` 与账户一致）；`tdMode` 正确；`symbols.json.contract_size` 与 OKX `ctVal` 一致；`minSz/lotSz/tickSz` 已核对。**无需为 long_short 切换账户模式**。
- [ ] 若为 long_short：已验证两腿可并存、`平多`/`平空` 只平对应腿（另一腿保留）、hedge 开仓 `position_qty` 为两腿 gross、策略/止损止盈按 `(symbol, side)` 独立、`allow_reversal` 语义与 conflict 跳过、`posSide` wire 且不送 `reduceOnly`；理解对冲不是无风险。
- [ ] 网络：日志/`health.proxy`、`proxy_source` 符合预期（本机 `local-auto` / 环境 / 系统代理 / 显式 / `direct`）；已确认非 SOCKS5；稳定后延迟角标通常 <500ms（首次建连 0.6–0.7s 正常）；理解延迟实测非 SLA、POST 不自动重试。
- [ ] **v4 杠杆**：已确认 `snapshot.live.leverage_map[symbol]` 的 long/short 实际杠杆与 OKX 账户一致（只读实测 3×；`max_leverage` 为目录值）；下单票/账户区显示 `杠杆 3×`/`最大 100×`，保证金预估=名义÷实际杠杆；理解同步失败/旧值会回退默认、Paper 固定 5×；真实下单未验收。
- [ ] **v4.1 杠杆设置**：确认 `选择杠杆` 弹层只读显示/快捷倍数过滤/自定义整数/Paper 固定 5× 禁用/回测与仅行情禁用；只读 Key 点选得到内联权限错误、弹层保留、不改 map；理解 cross 多空同时生效；**真实 set-leverage 未执行**（只用 FakeTransport/FakeBridge；不要在真实账户测试）；真实改杠杆/下单未验收。
- [ ] 已用只读验证读取；已用 demo 验证手动开/平/撤/错误路径；实盘先最小手数手动验证。
- [ ] 风控参数（单笔/持仓/回撤/止损/止盈/连续亏损/频率/偏离）已按自身资金设置；不是默认值就以为安全。
- [ ] `secrets.local.json`/环境变量未泄露；日志/截图/工单已脱敏；无 `Withdraw` 权限；IP 白名单已设。
- [ ] 知道如何紧急停止：关闭 auto、关闭总开关、退出程序、直接在 OKX 官网/App 平仓/撤单。
- [ ] 理解：软件/网络/交易所/策略任何一环出错都可能导致损失；本软件不提供收益保证，也不构成投资建议。

## 5. 常见问题与排查

| 现象/错误 | 排查与处理 |
|---|---|
| `CREDENTIALS_MISSING` | 环境变量名与 `environment` 不匹配：demo 用 `OKX_DEMO_*`，live 用 `OKX_*`；或 `secrets.local.json` 段名/字段不对；环境变量需在启动进程的环境中（修改后重启） |
| `EXCHANGE_NETWORK_ERROR` / 超时 | 网络/DNS/代理/防火墙无法访问 OKX；本构建环境本身不可达；不要反复重试；检查网络与 OKX 状态。若配置了 `verify_on_connect=false` 可跳过启动联网检查，但实际请求仍会失败——只用于排障 |
| `50102` 时间戳过期 | 系统时钟偏差过大；开启 Windows 自动对时；检查代理/时间；`connect()` 对时失败时也会报连接错误 |
| `50110/50111/50112/50113/50114/50105` 等 | API Key/Secret/Passphrase 错误、权限不足、IP 不在白名单、使用了 demo Key 调 live（或反之）、签名/时间戳问题；核对 Key 所属环境与权限；不要在日志/对话中贴密钥 |
| `50011`/`50013`/429 | 触发限频；降低操作频率、等待；不要自动重试下单。可检查是否有其它程序共用同一 Key。v5.2.1 起 `network_transport.rate_limit_enabled=true` 时公共/私有请求统一令牌桶；关闭该开关或整体回退 transport 优化可恢复旧行为，不替代 OKX 实际限制 |
| `51008` / `INSUFFICIENT_MARGIN` | 可用保证金不足/杠杆/仓位过大；减少手数或入金（风险自担）；检查风控 `max_order_notional` 与账户可用 |
| `posMode` 相关报错 | **v3.1 已支持 `net_mode` 与 `long_short_mode` 并自动识别**（`pos_mode=auto`，以账户实际为准；显式配置不一致会自动适配+warning），**无需切换为买卖模式**。仅**未知 posMode** 才 `ExchangeNotSupportedError`；检查日志 `health.account_pos_mode`/`hedge_mode`、凭证环境、网络。若仍报旧版“要求切换买卖模式”，确认运行的是 v3.1+ 程序 |
| `INSTRUMENT_NOT_FOUND` | 标的代码不在目录/拼写错误；请从 `全部标的 2,135` 选择并激活（`runtime_state.activated_symbols`），或用默认 6 个核心；目录含 2,135 个产品 |
| `INSTRUMENT_NOT_TRADABLE` | 该品种仅行情（现货/交割/非 USDT/反向永续）；可交易仅 558 个 USDT 线性永续；换回 USDT 线性永续即可下单 |
| `INVALID_QUANTITY` | `qty/ctVal` 按 `lotSz` 向下取整后不足 `minSz` 或为 0；增加手数/核对合约规格与 `contract_size` |
| `INVALID_PRICE` | 限价 ≤0 或按 `tickSz` 取整后为 0；检查价格精度 |
| `EXCHANGE_NOT_SUPPORTED` | 使用了不支持的模式/产品（**未知 posMode**、逐仓、非 SWAP 等）；`net_mode`/`long_short_mode` 均支持，无需切换；按提示与 05 §3.8 排查 |
| OKX 是双向持仓（long_short_mode）能直接用吗？ | 能。`pos_mode="auto"` 自动识别；不用去 OKX 改设置；long_short 每单 `posSide`、不送 `reduceOnly`；日志/`health` 可确认（§3.8） |
| long_short 下为什么同标的出现两条持仓？`平多` 会平掉空单吗？ | 正常：两腿独立（long、short）。`平多` 只平多腿、`平空` 只平空腿、止损/策略 exit 也只平对应腿；**不自动平另一腿** |
| long_short 风控/仓位上限怎么算？ | 开仓 `position_qty` = 两腿 `abs(qty)` 之和（gross）；`max_position_notional` 按 gross 名义；net 仍为带符号单仓。两腿可同时亏损/强平，对冲不是无风险 |
| long_short 下策略为何不反手/不自动平另一腿？ | `allow_reversal=true` 保留反向腿并可同时多空（对冲）；`false` 时已有反向腿跳过新开；`long_entry` 与 `short_entry` 同时为真（conflict）整体跳过；`long_exit`/`short_exit` 只平对应腿；**不自动平另一腿**（net/Paper 仍先平后开） |
| `INVALID_ORDER`（下单方向与 position_side 不一致） | long_short hedge 下 `side` 必须与目标腿匹配：开多 buy+long、开空 sell+short、平多 sell+long、平空 buy+short；未给 `position_side` 时适配器按 `side`+`reduce_only` 推导。检查调用方/策略传入的 `position_side` 或旧缓存持仓方向 |
| OKX 连接慢 / 超时 / 开了 Clash 或其他代理 | v3.2 默认 `okx.proxy="auto"`：显式 → 环境变量（尊重 `NO_PROXY`）→ Windows 系统代理 → 本机 HTTP 代理端口（7897/7890/…，`CONNECT` 返回 200 才用）→ 直连；无代理自动直连。看 `health.proxy`/`proxy_source`；可显式 `http://127.0.0.1:端口` 或 `"direct"` 对比。**不支持 SOCKS5**（用 Clash mixed/HTTP 入站端口）。默认 HTTP/1.1 长连接复用（40s）；首次建连 0.6–0.7s 正常；实测稳态 <500ms。详见 §3.9 |
| 延迟比之前低很多 / 还会再卡吗？ | v3.2 由逐请求新连接改为线程安全共享 `http.client` 连接池（借出/归还；最多 8 条/目标；`connect` 后 warmup 5）+ 自动代理；v3.2b 真实并发只读 12/12 成功、首轮最大 448.1ms 全部 <500ms（此前每线程各自 TLS 650–750ms 已解决）；本机真实 live 只读实测 `get_balance` 211.7–367.4ms、`get_ticker` 199.2–228.1ms、`last_latency_ms` 252.5ms，稳态 <500ms。网络/代理波动时仍可能升高；延迟实测非 SLA；GET 断连重试 1 次、**POST 永不重试** |
| 代理口令会进日志/health 吗？ | 不会。`proxy_info()`/`health.proxy` 只返回脱敏端点与来源，日志不打印请求头/口令；但如把 `user:pass` 写在 `exchanges.json` 中，文件本身为明文，请保护配置。`health.proxy` 只显示 `host:port`/`direct` |
| 界面显示实盘环境但开不了总开关 | `env_gate_ok=false`：需设置 `TRADINGFLOW_LIVE_CONFIRM=YES` 并重启；确认短语错误也会失败 |
| WS 没生效/报错 | `use_websocket` 未开、`websockets` 包缺失、网络/端口受限；适配器应自动降级 REST；查看日志。WS 仅公共 tickers，不负责下单/账户 |
| 开仓成功但持仓/数量不对 | 重点核对 `ctVal` 与 `symbols.json.contract_size`、`lots` 与 `qty`；用 OKX 官网订单/持仓截图（脱敏）对照；不要用 `contracts` 当 base qty |
| 撤单失败 | 订单已成交/已撤销/不存在/无权限；先 `GET /api/orders` 或 OKX 官网核对；适配器不自动重试撤单 |
| 自动交易没有下单 | 先确认 live+armed+auto 均开启；只在**新收盘 bar** 触发且首轮评估只观察；方案无信号、风控拒绝、行情/账户刷新失败、手数不足都会跳过；看 `signals`/`orders`/`errors` 日志 |
| 启动 OKX 后程序很慢/卡 | 网络超时（默认 10s）；检查连接与 §3.9 的代理设置（`health.proxy`/`proxy_source`）；`connect()` 会同步拉取规格/账户配置；不可达时建议切回 Paper，而非反复重试；v3.2 自动代理+长连接下稳态实测 <500ms（首次建连 0.6–0.7s 正常），网络波动时仍可能秒级（真实值）；公共只读与真实 live 只读已实测，真实下单未验收 |
| 杠杆显示 `（默认）`/未同步 / 与 OKX 不一致 | `get_leverages()` 30s 缓存、engine 约 20s 刷新（启动/激活标的强制）；`leverage_map` 为空/旧值时回退默认并提示；看 `errors-*.jsonl`“刷新账户杠杆失败，保留旧值”和 `market`“账户杠杆已同步”；以 OKX 为准。`max_leverage` 是目录上限，不是实际杠杆；Paper 固定 5×（无 `leverage_map`） |
| 保证金预估与 OKX 不一致 | OKX 保证金预估按**实际杠杆**（`leverage_map` 该方向）计算；若杠杆刚变更/同步延迟/开了 hedge 两腿/OKX 额外占用，可能不同；以 OKX 下单确认页与账户为准；`max_leverage` 不用于保证金计算 |
| 点击杠杆徽标后弹层不可编辑 / 提示 Paper 固定 | Paper 模拟盘固定 5×、不支持逐标的修改（不发请求）；回测/仅行情禁用；OKX 未同步时显示默认/最大仍可编辑；OKX 已同步且可交易才可选快捷倍数/自定义；详见 §3.11 |
| 设置杠杆失败：`修改杠杆需要交易权限的 API Key` / 只读 Key | 当前 Key 只读/无交易权限；到 设置→交易所 API 换有交易权限的 Key（仍建议最小权限、勿开提现）；失败时弹层保留+内联错误、不改 `leverage_map`、可重试；**真实 set-leverage 未执行**（只读 Key；避免改用户账户）；`cross` 多空同时生效，以 OKX 为准 |
| 设置杠杆成功但 OKX 仍显示旧值 / 想改回去 | 成功会即时更新本地 `leverage_map`/UI，写 system 日志“标的杠杆已更新”；实际是否生效以 OKX 账户/仓位页为准（可能延迟/被 OKX 限制）；必须回 OKX 核对；当前版本真实 set-leverage 未验收；可重新选择或到 OKX 官网调整 |

## 6. 新增其它交易所适配器（插件）

OKX 之外的新交易所建议以**外部插件**方式接入（无需改 `tradingflow/` 代码）：

1. 复制 `examples/plugins/exchanges/template_exchange.py` 到 `<data_dir>/plugins/exchanges/<your_id>.py`，修改：

```python
class MyExchange(ExchangeAdapter):
    adapter_id = "my_exchange"       # 唯一；勿与 paper/okx/已有插件冲突
    display_name = "My Exchange 永续"
    environment = "simulated"        # 或 demo / live
    is_simulated = True              # 真实交易所为 False
    is_real_money = False            # 真实资金必须 True（会触发 env 闸门）
```

2. 实现 §2.2 的方法；用 `ExchangeError` 子类报错；数量用 base 币；`place_order` 不自动重试；共享状态加锁；`disconnect()` 幂等。
3. 在 `<data_dir>/config/exchanges.json` 的 `adapters` 增加同 id 配置块（至少 `adapter_id`/`display_name`/`environment`，其余按需），把 `live.json.adapter` 设为该 id，重启。
4. 用临时目录/模拟数据自测：可直接用 `ExchangeRegistry`（见 03 §2）或启动后检查 `/api/bootstrap` 的 `adapters` 列表、`/api/snapshot`。先测市价开/平、限价挂/撤、reduce_only、错误路径；再考虑真实网络。
5. 如需要，自有测试放 `tests/`（不要放进发行包）；模拟 transport 避免联网；真实网络验收由你在安全环境完成。
6. **不要**把新适配器的真实凭证写入代码/模板；不要修改 `is_real_money` 来绕过闸门；不要绕过 `RiskManager`（`LiveEngine` 统一走风控；若你直接调用适配器则需自行风控）。
7. 限制：UI 的标的列表、深度图/盘口、下单面板、策略循环与风控以统一接口为准；自定义适配器若返回与统一字段不一致的数据，UI/引擎可能异常。务必按 §2.3 数据形状实现并在测试中覆盖。

> 内置 OKX 适配器是重点实现与主要参考；但请记住：本版本未真实联网验收。你的真实资金操作风险自担；强监管辖区请先咨询合规意见。

> **v5.1**：本次无数据源/缓存/回测协议变更（**48 图**、verify 48）；Pine `ta.supertrend`+元组解构、公式单个比较、因子编辑↔公式页联动为指标/公式/UI 增强，详见指南 v5.1/01 §16.11/04 §4.10；测试 `test_pine_indicators.py` 11、`test_formula_comparison.py` 4，pytest 515 passed / 92.41s；K 线缓存/回测性能数字同 v5.0。

- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **v5.2 第 8 轮（2026-12-28 最终重建（v5.2.1；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮））性能/回放进度条/10% 缩放**：SMC 完整 Pine 评估移独立子进程（`pine_worker.py`；spawn+127.0.0.1 临时 TCP；首次 ~2.4–3s；主线程 8ms 定时器 max gap 33.8ms/中位 8.0ms（独立探针 H.pump；T25 wait_until 25ms 轮询下 max 31.1ms/中位 25.0ms）；盘中 tick 主线程 <250ms 断言；已收盘 bar 签名未变不复算；同一未完成 bar 最多每 8s 后台刷新）；自动回放中不评估 SMC（暂停/单步/拖动松手后后台重算；自动回放期间 SMC 暂不显示，内置指标仍每步演算）；底图缓存 max 2.64ms（复跑；此前 2.5–3.7ms）、悬停覆盖层约 160–195fps（复跑中位 5.16ms/平均 5.23ms ≈194fps；此前 6.0–6.4ms≈163fps）（≥120fps；全量重绘 20–28ms 约每 1.2s，不是 120fps 但无阻塞）；回放日期轴 20px 可拖进度条（暂停/显示对应根数/不平移/`set_replay_progress`）；K 线高度最小 `min_price_zoom=0.10`（旧 0.35 自动迁移；HUD 10.0%）；T25 18、T26 12/12、T24 19/19、T23 23/23、T14 33/33、T21 32/32；T1–T24 885、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、90 passed/13.39s；chart 165、studio 381、48 图；v5.2.1（2026-12-28 最终重建；产品 1.0.0）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

- **v5.2 第 9 轮（2026-12-28 v5.2.1 最终重建）每次下单仓位 / 最大可用仓位% / API 订单模式**：风控页新增 8 项（`order_size_mode` 4 种：固定手数/固定名义/可用保证金%/账户权益%；lots/notional/available_pct/equity_pct；`max_available_position_pct` 1–100% 默认 100；`auto_order_type` market/limit；`auto_limit_offset_pct` 0.01–5% 默认 0.05%）；总 **22 项 = 17 滑块 + 17 数值输入 + 3 开关 + 2 枚举下拉**。`max_available_position_pct` = 每笔开仓上限（本单名义 ≤ 可用资金×该标的该方向杠杆×%），`max_position_notional` = 已有+本单总上限；所有开仓（手动+自动、市价+限价、net+long_short hedge 两腿）`RiskManager.check_order` 校验，超限 `RISK_POSITION_PCT`（自动缩量/手动拒单；reduce_only 豁免；保证金不足仍优先 `RISK_INSUFFICIENT_MARGIN`）；自动限价保护价：开多 标记×(1+偏移%)、开空 标记×(1−偏移%)，平仓/策略出场/止损止盈始终市价；偏移 ≤ `max_price_deviation_pct`；**保证金模式仍仅 cross（isolated 未启用）；无 post_only/IOC/FOK**；release `risk.json` 当前 `locked=true` → 先在风控页解除锁定并确认；旧 `signal_order_lots` 仅旧兼容+保存同步回写；自动确认框已更新；T26 12/12、T21 32/32、T4 29/29、新 `test_order_sizing.py` 8；T1–T26 915/915（失败 0，已确认）、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（build 复跑以 build/pytest.log 为准）；仅图表/交易风险控制用途，不保证盈利；48 图；第 1 次 v5.2 构建哈希作废，最终以本次 release/SHA256SUMS 为准。

- **v5.2.1 / 第 10 轮（2026-12-28 最终重建）性能/画质/CSV 缓存/GPU 尝试**：DPR 物理像素底图（DPR1.25 为 1163×482；边缘能量 18.00→18.58）；拖拽快预览 avg 2.06ms（SMC off）/3.24ms（on）、松手全量 20.23/27.06ms、hover 3.95–4.53ms（DPR1.25/1518 bars）；拖拽/回放挂起 live；指标懒计算 tick 4.14–4.39ms（旧 35–42ms）；全历史 bisect 0.0037ms（旧 60.1ms）；DPR1.25 下 T25 18/18；CSV 主格式（`.csv`+meta+bak+live，旧 JSON 首次懒迁移 2.3–2.5s 后删除；热文件 86.8KB；hot 刷新 ~15.4ms 旧 4.58s/266MB；全量 load 563–590ms；tail 1500 4.6–5.1ms）；live 本地优先/后台 gap+2/单飞 1.0s、去 1000 截断、修 closed_only/空洞/假完整/hot 全量脱节/prune/max_bars/TTL/DS 尾读；**GPU 仅 `TRADINGFLOW_CHART_GPU=1` opt-in（默认 raster；本机实测更慢，不默认启用；未做 GL 直绘）**；**v5.2.1（2026-12-28 最终重建）覆盖 v5.2 第 1/2 次构建，旧哈希/大小/字节作废，最终以本次 release/SHA256SUMS 与签名清单为准；不写旧值**；release `risk.json` 仍 `locked=true`、SMC 默认关闭（用户原样）；用户 release 数据未写（lead 备份/恢复，首次启动懒迁移 15m JSON）；旧 v5_replay_checks 145/153 为旧脚本未适配（非门禁）；缓存测试 44、pytest 586 passed / 101.62s（本轮全量复跑，0 失败）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T4 29、T21 32、48 图；仅性能/画质/缓存，不改变策略/回测/风控/下单语义；安装/未验收边界照旧。

- **本地缓存离线兜底（lead 首次打包后实测发现；v5.2.1 健壮性修复，计数不变 pytest 586 / T1–T26 915）**：用户当前 `exchanges=okx/demo`、OKX 网络/代理超时 → 实盘引擎启动失败（`engine=None`）；旧 `_load_klines` 直接报“K线加载失败：实盘引擎未运行…”，即使本地有 246k 完整缓存也不给看图。现 controller 新增 `_offline_cached_klines`：**实盘引擎不可用或 OKX 网络请求失败/超时，但本地有缓存 → K 线从本地缓存直接出图**（source=`okx_cache`，显示名 **“OKX 本地缓存（离线）”**；`_load_klines` 离线兜底；日志 `market`：“实盘引擎不可用/网络失败，使用本地 K 线缓存：…”）；**仍保留 OHLC/挂单/交易按钮禁用与错误提示，不伪造账户/不自动交易；不阻塞、零网络**；**无本地缓存时才按旧逻辑报错**。实测（source app，复制用户数据，OKX demo 网络超时）：启动后 `15m.json` 自动迁移为 **15m.csv 13,278,719B（12.66MB）+15m.meta.json/.bak.json +15m.live.csv 86,795B + live meta**，旧 `15m.json` 已删；`market-20261228.jsonl` 连续记录 `offline_cache=true`；图表不再整页失败（使用本地缓存）；后台重复约每 **2.4s**。仅只读显示兜底，不改变账户/交易/风控/回测语义。
