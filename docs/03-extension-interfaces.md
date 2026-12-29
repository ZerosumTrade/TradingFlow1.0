# 03 · 扩展接口（插件 / 指标 / 方案）

> **当前源码迭代（2026-12-29）**：产品版本 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 对扩展接口的影响见 §11（含第二轮源码解耦 §11.1）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本 **1.0.0**，发行基线 **v5.2.1**；**策略工坊 v5.3 代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**。不打包、不运行程序，最终打包等待指令；对扩展接口的影响见 §10。

> 适用版本：TradingFlow · 交易终端 1.0.0（原生改版重建）。本文是“自己写扩展”的协议参考；交易所与 OKX 的实战步骤见 [05-add-exchange.md](05-add-exchange.md)，因子/指标的完整教程见 [06-add-factor.md](06-add-factor.md)。  
> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**，**不打包、不运行程序，最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；本轮对扩展者的影响见 §9。
> 代码位置均为相对项目根；运行期路径均相对**数据目录**（源码 `var/`、绿色版 `<app>/data`、安装版 `%LOCALAPPDATA%\TradingFlow`）。
>
> **原生版说明**：产品界面已改为 PySide6 原生窗口；扩展点代码（数据源/适配器注册表、`IndicatorService`、`FactorEngine`/`FactorRepository`）未改变，原生 UI 通过 `NativeBridge` 与 `--no-open/--api` 自动化 API 共用同一个 `AppController`。本文出现的 `/api/*` 是**可选自动化模式**的接口（`python main.py --no-open`），不是产品 UI 的运行前提；在原生窗口中对应“因子工坊/回测/设置”等操作。**足迹/热力（footprint/orderflow）接口已整体删除**，不再有相关扩展点。

## 1. 通用约定

### 1.1 扩展放在哪里

| 扩展 | 运行期位置 | 随包示例（不会自动加载） |
|---|---|---|
| 交易所适配器 | `<data_dir>/plugins/exchanges/*.py` | `examples/plugins/exchanges/template_exchange.py` |
| K 线数据源 | `<data_dir>/plugins/datasources/*.py` | `examples/plugins/datasources/template_datasource.py` |
| 外部指标脚本 | `<data_dir>/plugins/indicators/` 或任意被 `indicators.json` 解析到的位置 | `examples/indicators/smart_money_pulse.py` |
| 方案 | `<data_dir>/config/schemes/*.json`（通过界面/导入接口） | `examples/schemes/example_ema_rsi.json`（导入用包装文件） |
| 配置 | `<data_dir>/config/*.json` | 模板在随包 `config/`（首次启动复制） |

**`examples/` 下的插件不会自动加载**——这是有意设计，避免示例适配器/数据源意外出现在生产终端里。需要时手动复制到数据目录（见 §2.5、§3.3）。

### 1.2 加载与热更新

- 适配器/数据源注册表扫描插件目录下的 `*.py`，按**文件内容摘要**识别新增/修改/删除：
  - 新增/修改后在下次 `list_*()` / `create()` 时自动生效，也可显式调用 `refresh()`；
  - 修改后的加载失败：**保留上一可用版本**并写 `errors` 日志，避免一次写坏导致整个源/适配器消失；
  - 删除：下次扫描移除；如果 live 正在使用该适配器，请先切回 Paper/其它适配器并重启。
- 外部指标每次计算起**独立子进程**或发 HTTP 请求，天然读取最新脚本；`indicators.json` 的 mtime 变化会自动重载。
- 加载时直接 `compile` + `exec` 源码（不走 importlib 的 `.pyc` 缓存），因此同一秒内、文件大小不变的修改也能生效；但**仍建议重启后做生产验证**。

> **实测结论（既有扩展点）**：`tests/test_extensions.py` 覆盖外部指标三种协议（python_worker / command / http）、四类内置数据源、数据源与交易所适配器插件热加载、`indicators.json`/方案/配置热重载。既有扩展点此前已验证通过；本轮原生改造没有改动这些扩展点代码。**本轮实测 `pytest tests/test_extensions.py` → 19 passed**（以发布前实跑为准；不要把它当作 OKX 真网验收）。

### 1.3 安全与编码

- 插件文件使用 **UTF-8**（可带 BOM）；不要在模块导入时做网络请求、写文件、弹窗或读取凭证；把副作用放进 `connect()`/首次调用。
- 不得把密钥写入源码、日志、异常、`repr`；插件需要凭证时从 `os.environ` 或 `SecretStore` 读取，异常只提变量名。
- 不要自动重试下单；网络/超时错误交由上层/用户处理，避免重复成交。
- 适配器/数据源方法会被 HTTP 线程与后台线程并发调用；共享可变状态请加 `threading.RLock`。
- 用统一异常类型（`ExchangeError` 及其子类 / `DataSourceError` / `IndicatorError`），不要抛裸 `Exception` 让 API 返回 500。
- 发布包校验 `scripts/verify_dist.py` 会拒绝打包未列入示例的插件/密钥；插件属于用户数据目录，不随发行版分发。

## 2. 交易所适配器接口

### 2.1 类定义骨架

```python
from tradingflow.adapters.base import ExchangeAdapter, ExchangeError, ExchangeAuthError

class MyExchange(ExchangeAdapter):
    adapter_id = "my_exchange"          # 全局唯一；不能与 paper / okx / 已有插件冲突
    display_name = "My Exchange 永续"
    environment = "simulated"           # simulated | demo | live
    is_simulated = True                  # 真实交易所应设 False
    is_real_money = False                # 真实资金必须设 True（会触发 env 闸门）
    supports_websocket = False

    def __init__(self, config=None, symbols=None, logger=None, **kwargs):
        super().__init__(config or {}, symbols or [], logger)
        # 读取 config（来自 exchanges.json.adapters.<id>；凭据请用 SecretStore/环境变量）
```

- 构造参数：注册表以 `(config=, symbols=, logger=)` 关键字调用（部分注册表还会传 `data_dir` 等额外关键字，建议 `**kwargs` 兼容）。
- `symbols` 是 `symbols.json` 的 dict 列表（含 `symbol, base, quote, contract_size, price_precision, qty_precision, lot_step, min_lots, max_lots, reference_price, ...`）。
- 启用：在 `<data_dir>/config/exchanges.json` 的 `adapters` 下增加同 id 配置块，并把 `live.json.adapter` 设为该 id，重启程序。**不要把自定义适配器 id 设置成 `okx`/`paper`**。
- 外部插件类必须定义在插件模块内（`__module__` 匹配），否则不会被注册表扫描到；`adapter_id` 必填；与内置或已注册 id 冲突会被忽略并写日志。

### 2.2 必须/可选方法

| 方法 | 必须 | 说明 / 返回 |
|---|---|---|
| `connect()` | 是 | 校验配置/凭证、初始化连接；失败抛 `ExchangeError` 子类；成功后可设内部 `_connected=True` |
| `disconnect()` | 是 | 停止线程/关闭连接；**幂等**；不撤销订单 |
| `is_connected()` | 继承 | 默认读取 `_connected`（可覆盖） |
| `get_ticker(symbol)` | 是 | 见 §2.3 Ticker |
| `get_tickers(symbols=None)` | 继承 | 默认逐标的 `get_ticker`；建议批量实现以减少限频 |
| `get_klines(symbol, timeframe, limit=300)` | 是 | K 线升序（最后一根可未收盘），见 §2.3 Kline |
| `get_orderbook(symbol, depth=10)` | 是 | asks 最优在前升序；bids 最优在前降序 |
| `get_recent_trades(symbol, limit=50)` | 可选 | 不支持返回 `[]` |
| `get_balance()` | 是 | 账户快照，见 §2.3 Account |
| `get_positions()` | 是 | 持仓列表，见 §2.3 Position；无持仓返回 `[]` |
| `get_leverages(symbols=None, force=False)` | 可选（v4） | 返回 `{symbol: {symbol,long,short,net,leverage,max_leverage,mgn_mode,source:"okx_account",updated_at_ms}}` 或 `{}`；无此方法（Paper/旧插件）→ engine 不产生 `leverage_map`、按默认/`risk.leverage` 估算（旧行为）。OKX 实现：`GET /account/leverage-info`（30s 缓存、并发 max 4、部分失败保留旧缓存）；`max_leverage` 来自公共目录；**不得让失败影响交易/启动**（engine 捕获并保留旧值） |
| `set_leverage(symbol, leverage, *, mgn_mode=None)` | 可选（v4.1） | 设置账户该标的杠杆；OKX 实现发 `POST /account/set-leverage`（cross 合约级一次、不传 posSide、多空同时生效；isolated+long_short 分两次）；`leverage` 1..max 整数、仅 SWAP/tradable；返回 `{ok,symbol,long,short,net,leverage,max_leverage,mgn_mode,source,updated_at_ms}`；失败抛 `ExchangeError` 子类（只读/无权限 `ExchangeAuthError`，不泄密钥）。**无此方法的适配器（Paper/旧插件）**：engine 抛 `LEVERAGE_NOT_SUPPORTED`（Paper 固定 `live.paper.leverage`/5×），不修改任何状态 |
| `place_order(request)` | 是 | 见 §2.2.1；成功返回统一 Order；失败抛 `ExchangeError` 子类 |
| `cancel_order(order_id, symbol=None)` | 是 | 撤单并返回最新订单；不存在/不可撤按错误返回 |
| `get_order(order_id, symbol=None)` | 是 | 查询单笔订单（统一 Order） |
| `get_open_orders(symbol=None)` | 是 | 当前未成交委托列表 |
| `close_position(symbol, position_side=None, lots=None)` | 可选（有默认实现） | 默认：查持仓→反向 reduce-only 市价单；无持仓 `NO_POSITION` |
| `health()` | 继承 | 元信息 + connected；可扩展 |
| `server_time_ms()` | 继承 | 默认 `now_ms()`；模拟所/交易所可覆盖 |

> 外部适配器没有实现私有 WebSocket 的强制要求；OKX 公共 WS 是内置增强。`supports_websocket` 仅作元信息。
>
> **订单簿与原生深度图**：`get_orderbook(symbol, depth)` 是实盘模式盘口的统一入口。OKX 适配器对 `GET /api/v5/market/books` 发真实请求并把结果交给 `AppController.get_orderbook` → `NativeBridge.orderbook` → 原生主图“深度图”视图与底部“深度盘口”标签页；Paper 返回 `simulated=true` 的模拟盘口；回测模式不使用适配器，由 `synthetic_orderbook` 按最新收盘价合成并标注。写新适配器时请保持 asks 最优在前升序、bids 最优在前降序，并如实设置 `simulated`。
>
> **v4 杠杆（可选能力）**：`get_leverages()` 是可选扩展；返回的 `long`/`short` 按方向、`leverage` 综合（long≠short 取 max），`max_leverage` 为目录上限（非账户实际）；engine 用 `leverage_map` 按 `(symbol, side)` 选实际杠杆、未知回退 `risk.leverage`（Paper 5×）；`health()` 不得泄凭证。扩展适配器未实现时保持旧行为（无 `leverage_map`、旧 `snapshot.live` 形状）。
>
> **v4.1 杠杆设置（可选 `set_leverage`）**：engine `set_symbol_leverage` 负责 active/tradable/1..max 校验、错误映射与只读提示，**仅成功**时更新 `leverage_map`；无 `set_leverage` 的适配器不发送任何请求。`cross` 在 OKX 是**合约级、账户级**设置（多空同时生效）；自定义适配器若实现该能力，请遵循相同语义与错误类型；**新增该能力不是 v4.1 的扩展点契约**，Paper/旧插件保持固定杠杆。`set_symbol_leverage` 只经 bridge/原生 UI 调用，未新增 HTTP API 路由。

#### 2.2.1 `place_order(request)` 输入

```json
{
  "symbol": "SOL-USDT-SWAP",
  "side": "buy",                       // buy | sell
  "order_type": "market",              // market | limit
  "qty": 1.0,                          // base 币数量；不要传“张”
  "price": null,                       // 限价单必填，> 0
  "reduce_only": false,                // 平仓 true
  "position_side": null,               // 目标持仓方向："long" | "short" | null；平仓时上层会带（hedge 可显式指定）
  "lots": 1.0,                         // 仅展示/兼容；以 qty 为准
  "client_order_id": "pq....",         // 可选，≤32 字母数字（OKX clOrdId）
  "source": "manual",                  // manual | strategy | risk_stop | risk_take_profit
  "reason": "手动开多"                  // 可读原因；不上送交易所
}
```

**返回 Order**（至少包含；可附加交易所需字段）：

```json
{
  "id": "ord_123", "client_order_id": "", "symbol": "SOL-USDT-SWAP",
  "side": "buy", "order_type": "market", "qty": 1.0, "lots": 1.0,
  "price": null, "filled_qty": 1.0, "avg_price": 164.9, "fee": 0.08,
  "status": "filled",                  // open | filled | canceled | rejected
  "reduce_only": false, "position_side": null,
  "source": "manual", "reason": "", "created_at": 1766563200000,
  "updated_at": 1766563200000, "simulated": true
}
```

- `qty/filled_qty/avg_price` 一律 base 币；`fee` 为正成本；`lots = qty / contract_size`。
- `status` 映射：live/partially_filled→open；filled→filled；canceled/mmp_canceled→canceled；rejected→rejected。部分成交仍可阶段返回 `open`（上层会轮询/刷新）。
- 市价单不要自动重试；若请求超时且无法确认是否已受理，抛 `ExchangeConnectionError` 并让上层显示“状态未知”，由用户人工核对。**绝不能在超时后自动重发市价单**。
- 下单成功后，TradingFlow 会通过 `get_positions()/get_balance()` 刷新持仓/账户；请确保它们与订单状态一致（必要时延迟几毫秒/在第一次查询时补偿）。
- **`position_side` / 双向持仓（hedge）**：`position_side` 表示“目标持仓腿” `long`/`short`（非交易所 wire 字段；OKX 适配器映射为 `posSide`）。`long_exit`/`short_exit` 与策略/保护平仓会带对应 side；调用方未显式给出时，OKX long_short 适配器按 `side` + `reduce_only` 推导（开仓 `buy→long`/`sell→short`；平仓 `sell→long`/`buy→short`），显式值不一致抛 `INVALID_ORDER`。net 模式不传 `posSide`、平仓用 `reduceOnly:true`；long_short 模式每单必传 `posSide` 且不送 `reduceOnly`（§见 05 §3.8）。自定义适配器若支持双向持仓，也应保持“`position_side` 指定目标腿、`get_positions()` 返回 `side` 的 long/short 行”的语义。

#### 2.2.2 请求/返回数据结构

**Ticker**：`{symbol, price, bid, ask, change_pct_24h, high_24h, low_24h, volume_24h, ts, simulated}`。

**Kline**：`{time, open, high, low, close, volume}`（升序，`time` 为 UTC 毫秒开盘时间）。

**Orderbook**：`{symbol, asks:[{price,size}], bids:[{price,size}], ts, simulated}`；asks 最优在前升序，bids 最优在前降序。

**Trade**：`{id, symbol, price, size, side:"buy"|"sell", ts}`。

**Account**：`{balance, equity, available, margin_used, unrealized_pnl, currency:"USDT", leverage, simulated}`。TradingFlow 的保证金模型：`equity = balance + unrealized_pnl`，`margin_used = Σ qty*entry/leverage`，`available = equity - margin_used`；OKX 返回其实际值。

**Position**：`{symbol, side:"long"|"short", qty, lots, entry_price, mark_price, unrealized_pnl, unrealized_pnl_pct, leverage, margin, opened_at, liquidation_price, simulated}`。无持仓不要返回 0 仓条目。**双向持仓（OKX long_short）可同时返回同标的的 long、short 两条**（`side` 分别 long/short）；引擎按 `(symbol, side)` 逐腿处理，`平多`/`平空` 只平对应腿、不自动平另一腿。

### 2.3 异常与错误行为

```python
raise ExchangeError("可读中文消息", code="MY_CODE", details={"field": "..."})
raise ExchangeAuthError("缺少 OKX_DEMO_API_KEY 等凭证", code="CREDENTIALS_MISSING")
raise ExchangeRateLimitError("触发交易所限频，请稍后再试")
raise ExchangeConnectionError("无法连接交易所：超时")
raise ExchangeNotSupportedError("不支持的账户持仓模式（仅支持 net_mode / long_short_mode）")
```

- `ExchangeError.to_dict()` → `{error, message, details}`；API 不返回堆栈/密钥。
- 上层（`LiveEngine`/`AppController`）捕获异常并记录 `errors` 日志；原生界面以中文错误提示/toast 展示，自动化模式则反映在 `/api/orders` 等接口的 4xx/5xx。
- `is_real_money=True` 的适配器：开启实盘总开关需要环境变量 `TRADINGFLOW_LIVE_CONFIRM=YES`（读取 `live.safety.real_money_env_var/value`）；原生界面会显示环境胶囊与真实资金警告。**请勿在演示/测试适配器上设置 `is_real_money=True`**，除非它真的会动用真实资金。
- 市价单/撤单/查询的幂等性：`cancel_order` 对已撤销订单应安全返回终态或明确错误；`get_open_orders` 不应包含已成交/已撤销订单。
- **v3.1 内置 OKX 适配器**：`posMode` 自动识别 `net_mode` / `long_short_mode`（不再要求用户切换买卖模式）；`account_pos_mode`、`hedge_mode` 可在 `health()` 中查看；`pos_mode="auto"` 为默认配置。自定义适配器请参考 `tradingflow/adapters/okx.py` 的 `_ensure_account_mode` / `place_order` 实现与 `tests/test_okx.py` 的 hedge 用例。
- **v3.2 网络层**：内置 OKX 适配器默认 `UrllibTransport` 支持 `proxy="auto"`（显式/环境/系统/本机 HTTP 代理探测→直连；`direct` 强制直连；不支持 SOCKS5）与 HTTP/1.1 **线程安全共享连接池**（借出/归还；最多 8 条/目标；空闲 40s 重建；`connect` 后 `warmup(count=5)`；GET/HEAD 断连安全重试 1 次，**POST 永不重试**；v3.2b 真实并发只读 12/12）；`health.proxy`/`proxy_source` 脱敏。自定义适配器可注入 `transport`，或参考 `resolve_proxy`/`UrllibTransport` 实现；详见 05 §3.9。
- **v4 AI/图形化/自定义指标**：`custom_formula` 是独立安全 DSL（变量 OHLCV、函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`、周期整数字面量；图表指标 1–3 公式、expr≤300、name≤24；**不是** `IndicatorService` 扩展指标）：**v4 仅用于图表 AI 自定义指标**（仅本地显示/研究参考、不参与策略/回测）；**v4.1 同一引擎也用于 `kind:"formula"` 策略因子**（`formula` ≤300、1 个表达式、可参与信号/回测；全部本地求值，不调用 `IndicatorService`、不是 OKX 提供计算）。两种用途字段/作用域不同（图表 spec vs scheme factor），不要混用。图形化关联编辑器编辑的是**既有 `signals` DSL**（§5.2：`all/any/not`、叶条件 `{left, op, right}`、op 白名单），仍写 `draft.signals` 并经既有校验/保存；AI 优化只返回同 schema 的 `proposal.scheme` 且经 controller/`ai_studio` 校验（保留 id、未知指标/因子/op/边界拒绝；**v4.1 兼容并保留 formula 因子**），不自动保存/回测。**AI 生成 formula 因子**只经 `bridge.ai_generate_factor` 生成一个 factor 并填入表单（不自动写草稿/保存），不新增外部扩展协议；外部指标仍按 §4 的 `indicators.json`/worker 协议，不要混用两种 DSL。

### 2.4 内置参考：Paper 的简化点

`tradingflow/adapters/paper.py` 是完整可运行参考：模拟时钟、ticker 与 K 线一致、按请求档位返回的模拟盘口（默认请求 50 档、最多 50 档）、最近成交、保证金/手续费/滑点/限价/撤单/reduce_only。它的已知简化（写真实适配器时不要照搬）：限价单不冻结保证金、无部分成交/资金费率/强平、连接即重置。真实交易所适配器必须处理：产品规格/精度、最小下单量、持仓模式、只减仓、限频/重试策略（查询可重试，下单不重试）、错误码、时区/服务器对时、订单/成交状态一致性。

### 2.5 启用示例适配器（`template_exchange.py`）

示例是一个**内存模拟所**（`adapter_id="template"`，模拟资金/合成行情，不联网），用于学习接口与端到端演示：

```powershell
# 假设数据目录为 var（源码运行）；绿色版/安装版换成对应 <data_dir>
$data = "E:\Workcore\polaris-quant\var"
New-Item -ItemType Directory -Force -Path "$data\plugins\exchanges" | Out-Null
Copy-Item "E:\Workcore\polaris-quant\examples\plugins\exchanges\template_exchange.py" "$data\plugins\exchanges\template_exchange.py"
```

在 `<data_dir>/config/exchanges.json` 的 `adapters` 对象里加：

```json
"template": {
  "adapter_id": "template",
  "display_name": "Template 示例模拟所",
  "environment": "simulated",
  "initial_balance": 50000.0,
  "leverage": 5.0,
  "taker_fee_rate": 0.0005,
  "slippage_bps": 1.0,
  "spread_bps": 2.0,
  "seed": 20261224
}
```

再把 `<data_dir>/config/live.json` 的 `"adapter": "paper"` 改为 `"adapter": "template"`，重启程序。启动后原生界面顶栏/账户区的环境标识应显示为模拟/模板环境；自动化模式 `GET /api/bootstrap` 的 `adapters` 应出现 `template`，`live.adapter` 为 `template`、`is_simulated=true`、`is_real_money=false`。它支持开多/开空/平仓/限价挂单/撤单（限价挂单不参与后续撮合，只会保持 open 直到撤销）。

> 用完请把 `live.adapter` 改回 `paper`（或 `okx`）并重启，再删除 `<data_dir>/plugins/exchanges/template_exchange.py`。

## 3. K 线数据源接口

### 3.1 类定义

```python
from tradingflow.datasources.base import KlineDataSource, DataSourceError

class MySource(KlineDataSource):
    source_id = "my_source"            # 唯一，不能与 synthetic/jsonfile/sqlite/http 冲突
    display_name = "我的行情源"
    is_demo = False
    supports_realtime = True           # 不支持真实实时可设 False（实时查询退化为历史）

    def __init__(self, config=None, symbols=None, data_dir=None, logger=None, **kwargs):
        super().__init__(config=config or {}, symbols=symbols or [], data_dir=data_dir, logger=logger)

    def get_historical(self, symbol, timeframe, limit=300, end_time=None):
        # 返回 time <= end_time 的最近 limit 根，升序；每根 {time,open,high,low,close,volume}
        ...

    def get_realtime(self, symbol, timeframe, limit=100):
        # 可选覆盖；默认调用 get_historical（不加 end_time）
        ...
```

- 注册表以 `(config=, symbols=, data_dir=, logger=)` 调用；`config` 是该源的配置块（或整个 `data_sources` 配置，注册表会取 `sources[source_id]`）；`data_dir` 为 `Path`（可能为 `None`，当注册表未提供时）。
- `list_symbols()` 默认取 `symbols`；`health()` 可覆盖返回诊断（如缓存文件数）。
- `connect()`/`close()` 可选；`create()` 会调用 `connect()`。
- 错误统一 `DataSourceError(message, code=..., details=...)`；常用 code：`DATA_NOT_FOUND`、`DATA_INVALID`、`DATA_IO_ERROR`、`DATA_EMPTY`、`DATA_ENCODING_ERROR`、`DATA_TOO_LARGE`、`DATA_SOURCE_INIT_FAILED`。
- 所有 K 线必须升序、`time` 为整数 UTC 毫秒、价格为正、`high >= max(open,close)`、`low <= min(open,close)`，否则因子/回测会异常；请在数据源处过滤/校验。
- 实时查询（`/api/klines` 在 live 模式使用 `get_realtime`）不要返回未来时间；最后一根可为未收盘。

### 3.2 内置数据源配置速查

```json
{
  "active": "synthetic",
  "sources": {
    "synthetic": {"seed": 20261224, "bars": 600},
    "jsonfile": {"dir": "market_data/json"},
    "sqlite": {"path": "market_data/klines.sqlite3", "table": "klines"},
    "http": {"base_url": "https://market-data.example.com/api/v1", "klines_path": "/klines", "token_env": "TRADINGFLOW_MARKET_TOKEN", "timeout_sec": 8}
  }
}
```

- `jsonfile` 文件名 `<symbol>_<timeframe>.json`，内容为 K 线数组或 `{"klines":[...]}`；`dir` 相对于 `data_dir`。
- `sqlite` 表结构：`klines(symbol TEXT, timeframe TEXT, time INTEGER, open REAL, high REAL, low REAL, close REAL, volume REAL, PRIMARY KEY(symbol,timeframe,time))`；`path` 相对于 `data_dir`。
- `http`：`GET {base_url}{klines_path}?symbol=&timeframe=&limit=[&end_time=][&realtime=1]`；`Authorization: Bearer <token_env 的值>`（若设置了 `token_env` 且对应环境变量存在）；响应接受 `{"data":[]}` / `{"klines":[]}` / 裸数组；超时 `timeout_sec`。
- 切换数据源：修改 `data_sources.json.active`（或在回测请求中传 `source`；回测请求的 `source` 仅对回测生效）；重启或等待配置热重载。自动化模式 `/api/data-sources` 可查看当前注册列表；原生界面在“设置/回测”区域展示当前数据源与是否演示数据（以界面为准）。

### 3.3 示例数据源（`template_datasource.py`）

目录结构（`<data_dir>` 以源码 `var/` 为例）：

```
var/plugins/datasources/template_datasource.py      # 复制本示例
var/market_data/csv/BTC-USDT-SWAP_5m.csv            # 从 examples/plugins/datasources/sample_data/ 复制
```

在 `var/config/data_sources.json` 的 `sources` 中加：

```json
"template_csv": {
  "source_id": "template_csv",
  "display_name": "Template CSV 本地行情",
  "dir": "market_data/csv"
}
```

把 `active` 改为 `"template_csv"`（或回测请求显式传 `"source": "template_csv"`）；重启后 `GET /api/data-sources` 应出现 `template_csv`。CSV 表头：`time,open,high,low,close,volume`；`time` 为 UTC 毫秒或 ISO-8601；文件名 `<symbol>_<timeframe>.csv`。示例会校验 OHLC、排序、去重、限制行数（`max_rows`，默认 200000），坏行报 `DATA_INVALID` 而非静默跳过。

CSV 样本：`examples/plugins/datasources/sample_data/BTC-USDT-SWAP_5m.csv`（160 根由 `synthetic` 生成的演示数据，非真实行情）。复制到 `var/market_data/csv/` 后，可用 `BTC-USDT-SWAP`、`5m` 运行回测。

> 接入真实行情前确认数据许可、复权/合约切换、时区与缺失根处理、时间戳单位；不要在数据源里把未收盘 K 线当作已收盘用于实盘决策。

## 4. 外部指标钩子

### 4.1 配置 schema（`<data_dir>/config/indicators.json`）

```json
{
  "external": [
    {
      "id": "smart_money_pulse",
      "name": "资金脉冲",
      "description": "独立外部 Python 指标程序……",
      "kind": "python_worker",
      "script": "examples/indicators/smart_money_pulse.py",
      "params": [
        {"name": "period", "label": "脉冲平滑周期", "type": "int", "default": 8, "min": 2, "max": 40, "step": 1},
        {"name": "volume_window", "label": "量能观察窗口", "type": "int", "default": 20, "min": 5, "max": 80, "step": 1}
      ],
      "timeout_sec": 8
    }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `id` | 指标 id，方案因子用 `indicator` 引用；需唯一（不能与内置指标同名） |
| `kind` | `python_worker`、`command` 或 `http`（决定传输方式） |
| `script` | `python_worker` 的脚本路径；相对路径按搜索顺序解析，也可绝对路径 |
| `command` | `command` 类型：字符串（按 shell 规则拆分）或数组；字符串中可用 `{script}` 占位符（若同时给了 `script`） |
| `cwd` | 可选：子进程/命令行工作目录，相对默认项目根解析 |
| `url` | `http` 类型：完整 POST 地址 |
| `token_env` | 可选：`http` 时从该环境变量取 Bearer token |
| `headers` | 可选：`http` 额外请求头字典（不要在此写密钥；用 `token_env`/环境变量） |
| `params` | 参数 schema 数组：`name,label,type(int/float/select),default,min,max,step,options[{value,label}]` |
| `timeout_sec` | 超时秒数（默认约 8s；`python_worker` 每次计算一个子进程） |

方案里的因子：`{"id":"pulse","name":"资金脉冲(8,20)","kind":"external","indicator":"smart_money_pulse","params":{"period":8,"volume_window":20},"enabled":true}`。`kind` 写 `"external"`（与注册类型一致；校验也接受传输名）。

**脚本搜索顺序**（`script` 为相对路径时）：`<data_dir>/plugins/indicators/` → `<data_dir>/` → 资源根（源码为项目根；打包后 `_MEIPASS`/`_internal`）→ 程序目录（exe 旁）。因此随包的 `examples/indicators/smart_money_pulse.py` 在绿色版/安装版中无需复制即可被解析；你自己的脚本建议放 `<data_dir>/plugins/indicators/`。

### 4.2 `python_worker` 协议

**脚本契约**：

```python
def calculate(payload: dict):
    # payload: {"indicator": "my_id", "params": {...}, "symbol": "BTC-USDT-SWAP",
    #           "timeframe": "5m", "klines": [{time,open,high,low,close,volume}, ...]}
    # 返回 list[float|None] 或 {"values": list, "meta": {...}}；values 必须与 klines 等长
    return {"values": values, "meta": {"warmup": 20}}
```

- 只能使用标准库或你环境里已有的包（绿色版客户端运行在 exe 自带 Python 中，**没有**额外 pip 包；若需第三方包，请使用 `command` 指向你自己的 Python 环境或 `http` 服务）。
- **严格因果**：第 i 个值只能使用 `klines[0..i]`；warmup 阶段返回 `None`；不要使用未来数据（回测/实盘都会按信号因果执行，未来函数会虚增收益并误导你）。
- **stdout 只输出协议**：`print()` 会被 worker 重定向到 stderr（由 `tradingflow.indicators.worker` 框架处理）；仍建议调试日志写 `sys.stderr`。不要自己写 stdout，否则可能污染 JSONL。
- 建议用 `try/except` 捕获异常并抛出带中文信息的异常；worker 会转成 JSON-RPC error，上层显示为 `IndicatorError`。
- 每次 `compute` 都会新起子进程运行 `main.py --indicator-worker <script>`（源码）或 `TradingFlow.exe --indicator-worker <script>`（冻结版）；启动成本约几百毫秒，避免在脚本导入时做重计算，可模块级缓存只读常量。
- 冻结版由 `main.py` 的 worker 分支处理；**不得在脚本里 `print` 到 stdout**；`sys.stdin/stdout` 走管道（由服务端 `subprocess.run(input=..., stdout=PIPE, stderr=PIPE)` 提供）。如果自己启动 worker 调试，请用管道重定向。

**直接调试 worker**（源码）：

```powershell
$req = '{"jsonrpc":"2.0","id":"1","method":"calculate","params":{"indicator":"smart_money_pulse","params":{"period":8,"volume_window":20},"symbol":"BTC-USDT-SWAP","timeframe":"5m","klines":[]}}'
$req | .venv\Scripts\python.exe main.py --indicator-worker examples\indicators\smart_money_pulse.py
```

**冻结版调试**（V5.5 未打包；未来绿色版目录，当前不存在以下 TradingFlow 产物）：

```powershell
$req | .\release\TradingFlow-portable\TradingFlow.exe --indicator-worker .\release\TradingFlow-portable\_internal\examples\indicators\smart_money_pulse.py
```

成功响应形如 `{"jsonrpc":"2.0","id":"1","result":{"values":[...],"meta":{...}}}`；失败为 `{"jsonrpc":"2.0","id":"1","error":{"code":-32000,"message":"..."}}`。`scripts/smoke_test_dist.py` 会自动做一次冻结 exe 的直接 worker 往返验证。

### 4.3 `command` 协议

```json
{
  "id": "my_cmd_indicator",
  "name": "外部命令行指标",
  "kind": "command",
  "command": ["C:\\Python311\\python.exe", "D:\\quant\\my_indicator.py"],
  "timeout_sec": 10,
  "params": [{"name": "period", "label": "周期", "type": "int", "default": 14, "min": 2, "max": 100, "step": 1}]
}
```

- 子进程从 stdin 读一行 JSON-RPC 请求，向 stdout 写一行 JSON-RPC 响应；`stdin/stdout` 均为管道；stderr 用于调试（失败时错误信息会附带 stderr 片段）。
- 字符串命令按 shell 规则拆分（Windows 下支持引号），数组命令逐项传参，不做 shell 展开；`{script}` 占位符可用（若同时提供 `script`，会先解析脚本路径）。
- 环境变量注入 `PYTHONIOENCODING=utf-8`、`PYTHONUTF8=1`、`PYTHONPATH`；`cwd` 默认项目根。
- 适合：已有 Python 环境（可装 numpy/pandas/talib 等）或任意语言的可执行程序。**不要把命令指向交互式程序**；`timeout_sec` 后进程会被终止并报 `EXTERNAL_TIMEOUT`。
- 与 `python_worker` 一样：stdout 只能有 JSON-RPC 响应；不要打印额外内容（服务端会尝试解析最后一行，但污染会增加失败风险）。

### 4.4 `http` 协议

```json
{
  "id": "my_http_indicator",
  "name": "HTTP 指标服务",
  "kind": "http",
  "url": "http://127.0.0.1:9000/indicator",
  "token_env": "MY_INDICATOR_TOKEN",
  "timeout_sec": 8,
  "params": [{"name": "period", "label": "周期", "type": "int", "default": 20, "min": 2, "max": 200, "step": 1}]
}
```

- 服务端 `POST` 上述 JSON-RPC 请求（`Content-Type: application/json`）；如设置了 `token_env` 且环境变量存在，会带 `Authorization: Bearer <值>`；`headers` 可追加自定义头。
- 响应应为一个 JSON 对象：`{"jsonrpc":"2.0","id":"1","result":{"values":[...],"meta":{...}}}`（或 `error`）。`values` 长度必须等于 `klines` 长度；否则报 `IndicatorError`。
- 错误：HTTP 非 2xx → `EXTERNAL_HTTP_ERROR`；超时 → `EXTERNAL_TIMEOUT`；连接失败 → `EXTERNAL_CONNECTION_ERROR`；响应无法解析 → `EXTERNAL_PROTOCOL`。
- 适合：独立部署的指标服务/研究平台。注意网络/服务可用性；指标服务不可用时方案会失败（回测/实盘记录错误，不会静默用坏值）。不要把 API 密钥写进 `headers`；用 `token_env`。

> 超时与失败：`IndicatorError` 会被记录并向上传播（回测返回错误/警告；实盘策略评估失败写 `errors` 日志且不产生信号）。不会用 0 或前值悄悄替代失败结果。

## 5. 方案（Scheme）JSON 格式

### 5.1 顶层字段

```json
{
  "schema_version": 1,
  "id": "example_ema_rsi",
  "name": "示例 · EMA+RSI 趋势跟随",
  "description": "……",
  "enabled": true,
  "timeframe": "15m",
  "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
  "tags": ["示例", "EMA"],
  "factors": [
    {"id": "ema_fast", "name": "快线 EMA(9)", "kind": "builtin", "indicator": "ema",
     "params": {"period": 9, "source": "close"}, "enabled": true}
  ],
  "signals": {
    "long_entry": {"all": [{"left": "ema_fast", "op": ">", "right": 100}]},
    "short_entry": {"all": [{"left": "ema_fast", "op": "<", "right": 100}]},
    "long_exit": {"any": [{"not": {"left": "ema_fast", "op": ">", "right": 100}}]},
    "short_exit": {"all": [{"left": "ema_fast", "op": ">", "right": 100}]}
  }
}
```

- `id`：`^[a-z0-9][a-z0-9_-]{1,47}$`（2–48 位小写字母/数字/`_`/`-`，字母或数字开头）。
- `name`：非空、≤80 字符；`description` 可选字符串；`enabled` 可选布尔；`tags` 可选字符串数组。
- `timeframe`：`1m/5m/15m/1h/4h/1d` 之一。
- `symbols`：非空字符串数组，必须都在 `symbols.json` 中（校验时按已知标的检查）。
- `factors`：非空数组；普通指标因子每项 `{id, name, kind?, indicator, params?, enabled?}`；因子 `id` 满足 `^[a-z][a-z0-9_]{1,31}$` 且不重复；`indicator` 必须是已注册的内置或外部指标；`params` 会按指标 schema 校验并补默认值；`enabled:false` 的因子不参与计算，且信号不得引用它。**v4.1 formula 因子**：`{id, name, kind:"formula", formula, description?, enabled?, source?}`（`kind` 可为 `"formula"` 或省略；**不得带 `indicator`/非空 `params`**）；`formula` 为单条安全 DSL 数值表达式（≤300 字符；变量 OHLCV、函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`、`+ - * / %`/一元±/数字/括号、周期整数字面量；v5.1 起支持单个比较（1/0）；仍禁逻辑/属性/下标/lambda/字符串/代码）；`source` 常用 `user`/`ai`/`local-demo`（说明性，不参与计算）；formula 因子由 `FactorEngine` 本地求值、可参与信号/回测/图形关联（与指标因子同等），校验/输出见 §5.1 与 06 §4.8；**不是**图表 `custom_indicators` 的 spec，也不走 `IndicatorService`。
- `signals`：键只能是 `long_entry / short_entry / long_exit / short_exit`；至少要有 `long_entry` 或 `short_entry` 之一；每个值为条件组。
- 允许附加说明性字段（如 `schema_version`、`updated_at`），但不要放函数/表达式字符串——条件只支持 JSON DSL。

### 5.2 条件 DSL

- 组合：`{"all": [cond, ...]}`（全部真）、`{"any": [cond, ...]}`（任一真）、`{"not": cond}`；可任意嵌套（如 `all` 里套 `any` 与 `not`）。
- 叶子：`{"left": "<factor_id>", "op": ">"|">="|"<"|"<="|"cross_above"|"cross_below", "right": <number> | {"factor": "<factor_id>"}}`。
  - `left` 必须是**已启用**的因子 id；`right.factor` 同样。
  - 数值比较：任一值为 `None` → False；`NaN` 不应出现（指标输出须有限数或 None）。
  - `cross_above`：`prev_left <= prev_right` 且 `cur_left > cur_right`；`index==0` 或任一值为 None → False。`cross_below` 对称。
  - 比较使用原始浮点；阈值请结合波动/手续费/滑点设置，避免"看似很多信号、扣费后全亏"。
- `reasons` 由引擎生成中文可读描述（因子名/操作符/阈值或另一因子/实际值）；无触发为空数组。
- `flags` 是执行依据；`action` 仅展示（`BUY/SELL/EXIT_LONG/EXIT_SHORT/HOLD`）。

**嵌套示例**（做多：EMA 金叉且（RSI 在 45–70 或 量比 > 1.2），同时 ATR 未过热；做空对称）：

```json
{
  "long_entry": {
    "all": [
      {"left": "ema_fast", "op": "cross_above", "right": {"factor": "ema_slow"}},
      {"any": [
        {"left": "rsi14", "op": ">=", "right": 45},
        {"left": "vol_ratio", "op": ">", "right": 1.2}
      ]},
      {"not": {"left": "rsi14", "op": ">", "right": 70}},
      {"left": "atr14", "op": "<=", "right": 3.5}
    ]
  }
}
```

在原生因子工坊的「JSON 源码」页可以直接编辑嵌套结构（可视化条件编辑面向 `ALL/ANY` 条件组；高级嵌套/`not` 请在 JSON 页编辑）。修改后先保存/校验，再回测；自动化模式 `POST /api/schemes/validate` 会返回中文错误列表，界面则显示校验错误提示。

### 5.3 导入 / 导出 / 冲突

- 导出：原生因子工坊「导出当前」保存为 `<id>.tradingflow.json`（默认 `<data_dir>/exports/`，UTF-8、中文不转义；需已保存且无未保存修改）；自动化模式 `GET /api/schemes/{id}/export` → `{"format":"tradingflow.scheme.v1","exported_at":"ISO","scheme":{...}}`。
- 导入：原生界面「导入方案」选择 JSON 文件；自动化模式 `POST /api/schemes/import` 接受 wrapper 或裸 scheme，请求可为 `{payload: wrapper, overwrite: false}` 或直接整个 wrapper。
- **id 冲突**：`overwrite=false` → 409 `SCHEME_EXISTS`（`details.scheme_id`），不修改已有方案；`overwrite=true` → 覆盖已有方案（界面会弹确认，建议先导出备份）。
- 导入前会重新校验（未知指标/参数越界/引用禁用因子/无入场条件/未知标的 → 400 `SCHEME_INVALID` + 中文错误列表）；`exported_at` 重打时间戳。
- 示例文件：`examples/schemes/example_ema_rsi.json`；用法与 curl/PowerShell 示例见 `examples/schemes/README.md`。
- 导入后方案位于 `<data_dir>/config/schemes/<id>.json`；回测结果位于 `<data_dir>/factor_library/results/<id>/`。

### 5.4 回测调参要点（与扩展相关）

- 先确认数据源：`synthetic` 只用于演示；真实研究请切 `jsonfile`/`sqlite`/`http`/自定义源，并保证历史长度足够（默认 600 bars，范围 50–16000）。
- 阈值不要只看收益：同时看交易数、最大回撤、费用、胜率、利润因子、风险熔断次数；过低阈值会过拟合，过高会没有交易。
- 对 `cross_*` 条件要留意 warmup；因子 `enabled=false` 时引用会校验失败；多标的共享资金、按 `symbols` 顺序处理。
- 回测参数（`position_size_pct`、杠杆、止损止盈、手续费、滑点）在 `backtest.json`/`risk.json` 中；修改后重跑。结果中的 `source_is_demo` 会标明是否为合成数据。
- **过拟合/未来函数**：不要在外部指标里用未来 K 线、不要用全样本统计量（如全期均值/最大值）做阈值；样本外/滚动验证；警惕在合成数据上“调出漂亮曲线”。详见 [06-add-factor.md](06-add-factor.md)。

## 6. 扩展开发检查清单

1. 文件放在 `<data_dir>/plugins/...`（不是 `examples/`）；UTF-8；导入无副作用。
2. 类属性/唯一 id 正确；与内置 id 不冲突；方法签名与返回 dict 字段齐全；数量单位是 base 币。
3. 错误用统一异常；不泄漏密钥；不自动重试下单。
4. 并发安全（锁）；`disconnect/close` 幂等；不留下僵尸线程/进程。
5. 在**临时数据目录**中测试：用 `ExchangeRegistry`/`DataSourceRegistry` 直接创建，或重启程序后用原生界面/自动化 API 验证。
6. 外部指标：`values` 与 K 线等长、warmup 为 None、无未来函数、stdout 纯净；超时与错误路径可复现。
7. 方案：先在原生因子工坊校验/保存，或 `POST /api/schemes/validate` 通过，再回测；包含合成数据演示与（如可能）真实数据的对比，记录局限。
8. 写进文档/发布说明时明确“已验证”与“未验证”（尤其真实网络/真实资金）。

## 7. 附：示例文件索引

| 文件 | 用途 | 是否自动加载 |
|---|---|---|
| `examples/plugins/exchanges/template_exchange.py` | 交易所适配器完整骨架（内存模拟所） | 否（复制到数据目录后） |
| `examples/plugins/datasources/template_datasource.py` | CSV 数据源完整骨架 | 否（复制后） |
| `examples/plugins/datasources/sample_data/BTC-USDT-SWAP_5m.csv` | 示例 CSV（160 根合成演示数据） | 否 |
| `examples/indicators/smart_money_pulse.py` | 外部 Python 指标（资金脉冲，标准库） | 由 `indicators.json` 引用，随包可用 |
| `examples/schemes/example_ema_rsi.json` | 可直接导入的示例方案（EMA+RSI） | 否（导入后） |
| `examples/secrets.local.example.json` | 凭证占位示例（**无真实密钥**） | 否（不要改名为 `secrets.local.json` 后随包） |
| `examples/schemes/README.md` | 示例方案导入说明与冲突策略 | — |

## 8. v2 补充：全量标的 meta 与非交易品种

- `config/instruments.json`（`tradingflow.instruments.v1`）为 2,135 个 OKX 产品的只读目录；激活后的目录行会作为 meta 进入 `symbols`（含 `inst_type` / `type_label` / `tradable` / `trade_note` / `contract_size` / `settle_ccy` / `ct_type` 等），与 `symbols.json` 的 6 个核心标的一致参与策略/回测/数据源/适配器。新激活会写 `runtime_state.activated_symbols` 并在重启恢复；方案 `symbols` 校验以当前 active 集合为准（目录标的需先激活）。
- **交易范围**：仅 `tradable=true` 的 558 个 USDT 线性永续可下单；SPOT / FUTURES / 非 USDT SWAP / 反向永续等仅行情。自定义适配器应在 `place_order` 前检查 `meta.get("tradable")` 并抛 `ExchangeError("该品种仅提供行情，不支持下单（当前仅支持 USDT 线性永续）", code="INSTRUMENT_NOT_TRADABLE")`；内置 controller/engine/Paper/OKX 已统一兜底。
- 设置→交易所 API / 智能体 API 属于应用层服务（`tradingflow/services/exchange_settings.py`、`ai_analysis.py`），不是适配器接口的一部分；**不要**在插件中读取 `secrets.local.json` 明文或日志。AI 分析输入只包含回测统计摘要，不含密钥/账户/持仓/路径。
- `tests/test_v2_backend.py` 覆盖目录/激活/非交易/凭证/AI/延迟；扩展点原测试 `tests/test_extensions.py` 19 项不变（仍通过）。
- **v3 图表指标不是扩展点**：`tradingflow/native/chart.py` 的 MA/EMA/BOLL/MACD/RSI/KDJ/ATR 为本地显示用纯函数（只消费 K 线 OHLCV），参数在 `ui.chart`（`show_ema`/`ema_periods`/`sub_indicator`/...）与 `⚙ 指标` 设置窗，不会调用 `IndicatorService`/外部指标钩子；要让策略使用自定义指标，仍按 §4 与 06 在 `indicators.json`/因子/条件 DSL 中配置（图表指标不参与策略/回测）。

> 再次提醒：所有示例仅用于教学演示，不构成投资建议；真实资金交易前必须阅读 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md) 并完成只读→模拟盘→极小资金的逐级验证。

> **v4.2 本地因子库 / 回测范围 / 倒放**：`factor_library/factors.json` 是**本机用户数据**，不是扩展接口/配置模板，不进源码包（`factor_library/` 与 `var/`/`data/` 同理）；库条目仍是方案 factor 定义（formula/builtin/external）；无新扩展点。回测范围只是在既有 `run_backtest` payload 上传 `bars`（50–16000，默认 600），不改变引擎/DSL/适配器协议。K 线倒放是 `MarketChart` 的只读显示 API（`start_reverse_replay/stop_replay/toggle_reverse_replay/pause_replay/resume_replay/step_replay/set_replay_speed/replay_active/replay_progress` 等），不改数据源/回测/下单/脚本扩展点；详见 01 §16.5 / 04 §4.7。`set_leverage`/`get_leverages` 仍为可选适配器能力（见 §2.2）；AI 生成因子/优化无新增 HTTP 路由。

> **v4.3 内置 OKX 数据源 / 全部历史**：`tradingflow/datasources/okx_source.py` 是**内置数据源实现**（不是新的扩展协议）：id `okx`、display `OKX 实盘行情（同步实盘）`、is_demo=False，用 OKX 公共 `/market/candles` + `/history-candles` + `/public/instruments`；注册表列出 synthetic,jsonfile,sqlite,http,okx。`data_sources.json` 新增 `okx` 块（root + 用户 data）；`backtest.json.source` 可 auto/None/synthetic/okx（auto：live.adapter=okx 且存在 okx 源→okx，否则 data_sources.active）；`get_backtest_source`/`set_backtest_source` 是原生 UI/bridge 用例，未新增 HTTP API 路由。`get_history_klines` 是 OKX 适配器/数据源的全量分页能力（安全上限 300,000 根；非 OKX 数据源 all 上限 10,000）；`limit="all"/"*"` 是 controller 新约定（普通数值上限 300,000，负数/0 仍 400）；图表全部历史是只读显示 API，不改回测范围（回测仍 50–16000 根）；详见 01 §16.6 / 04 §4.8 / 05 §3.13。

> **v4.4 回测范围 16,000 根**：这是回测 `bars` 上限（不是扩展协议变更）：`run_backtest` payload `bars` 50–16000（controller），`BacktestEngine.run` 10–16000；`bars=16001` → `INVALID_ARGUMENT`；`回测范围` 预设 1/3/7/14/30/90/180/365 天 + `16000 根（最大）`，`bars=clamp(round(days*1440/tf_min),50,16000)`；OKX 全量分页并行阈值 20,000→8,000（≥8000 且周期≤1h；4h+ 串行）；**回测 16000 根与图表 `all` 300k/`backtest_chart_bars` 1500 独立**；非 OKX 合成源也支持 16000；共享并行限速，避免并发大回测/全量拉取（实测可 50011）；无新 HTTP API/扩展点；见 01 §16.7 / 04 §7.2 / 05 §3.14。

> **v4.5 回测性能（不是扩展协议变更）**：StructuredLogger 缓冲写盘（64KB/≥64 条/0.5s/ERROR flush；`flush()/close()` 幂等；轮转/格式/内容不变）与 `BacktestEngine._history_cache`（TTL 300s；`backtest.history_cache_ttl_sec` 可调/0 关闭；最多 32 条；同 source/symbol/tf/bars 复用）。`backtest.json` 可选新键 `history_cache_ttl_sec`（缺省 300）；无新 HTTP API/扩展点；**GPU 未启用**（无 CUDA/nvcc/CuPy/PyTorch；PyOpenCL 未成；未引入 GPU 运行时）；真实 16k 首跑 88.5s、再次 20.7s；详见 01 §16.8 / 04 §7.2 / 05 §3.15 / 07 §11.8。

> **v4.6 年化收益 / 多空分别盈利**：不是扩展协议变更。回测结果 metrics 增 `annualized_return_pct`、`period_days`、`long_profit`、`short_profit`、`long_winning_trades`、`short_winning_trades`、`long_win_rate_pct`、`short_win_rate_pct`（旧结果通过 `result_annualized_return_pct`/`result_long_short_stats` 从 initial/final+equity_curve/trades 回退，无需迁移）；**空仓=空头持仓 short 已实现净盈亏，不是“无持仓”**；无新 HTTP API/扩展点/配置键；回测 bars 16000 与图表 all 300k 不变；详见 01 §16.9 / 04 §7.2 / 07 §11.9。

> **v5.0 自定义指标 / 社区库 / 因子公式库（新增数据格式，不是新的插件扩展协议）**：Pine v6 子集（`pine_engine.py`；限制/不支持项见 `docs/CUSTOM_INDICATORS_GUIDE.md` §2）与 JSON formula spec（`custom_formula.py`；普通 8 字段/ Pine spec）是**内置引擎**，不是任意外部代码执行；社区库 `community_library.json` 为随包只读数据（贡献走源码+测试+重建，schema 见指南 §5.2）；因子公式库 `formulas.json` 是用户本机数据（`<data>/factor_library/formulas.json`，独立于 `factors.json`，不进源码包）；`community("id","output"?,args...)` 仅调用社区库/字面量参数；`hl2/hlc3/ohlc4` 因子可用；`data_sources.klines_cache` 可选键（`<data>/klines_cache/…` 本机缓存，可删）；无新 HTTP API/插件钩子；AI 生成仍走 `设置 → 智能体 API`。

> **v5.1 Pine/公式增强（非新扩展协议）**：`ta.supertrend(factor, atrPeriod)`+元组解构与公式单个比较（1.0/0.0）均为内置引擎能力，不新增插件钩子/HTTP 路由/配置键；Pine 子集边界见指南 v5.1 §2/§3（`st` 与社区 `supertrend_atr` 逐值一致；`direction` -1=上升/+1=下降）；`tests/test_formula_comparison.py` 为新增测试；v5.1 新增因子编辑弹窗↔因子公式页联动（8 原始数据/社区下拉/`保存到公式库`/`在因子公式页中打开…`；公式页 `保存并添加为因子`/`更新当前因子`）与 48 图；`verify` 48。

- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

> **v5.2 第 3–5 项（已最终重建（2026-12-27 第 2 次），非新扩展协议）**：风控设置中心可编辑（`GET /api/risk/settings`、`PUT|POST /api/risk/settings`、`POST /api/risk/lock`；Bridge `get_risk_settings`/`update_risk_settings`/`set_risk_lock`；`risk/schema.py`、`RiskManager.max_orders_per_second`、`config/risk.json` 新 `max_orders_per_second:24`/`locked:false`；旧用户缺省 24/未锁）；独立窗口自动最小化/关闭恢复默认（`main_window.py`）；回放控制条头部化+指标即时演算+300 根预热（`chart.py`；`_REPLAY_WARMUP_BARS=300`）。**均不新增插件钩子/外部协议**；详见 01 §16.13/02 §26/04 §4.12；T21 32、T11 44、T1–T20 801、T1–T21 833、T22 10、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（lead 最终复跑）；48 图不变。

- **v5.2 第 8 轮（2026-12-28 最终重建（v5.2.1；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮））性能/回放进度条/10% 缩放**：SMC 完整 Pine 评估移独立子进程（`pine_worker.py`；spawn+127.0.0.1 临时 TCP；首次 ~2.4–3s；主线程 8ms 定时器 max gap 33.8ms/中位 8.0ms（独立探针 H.pump；T25 wait_until 25ms 轮询下 max 31.1ms/中位 25.0ms）；盘中 tick 主线程 <250ms 断言；已收盘 bar 签名未变不复算；同一未完成 bar 最多每 8s 后台刷新）；自动回放中不评估 SMC（暂停/单步/拖动松手后后台重算；自动回放期间 SMC 暂不显示，内置指标仍每步演算）；底图缓存 max 2.64ms（复跑；此前 2.5–3.7ms）、悬停覆盖层约 160–195fps（复跑中位 5.16ms/平均 5.23ms ≈194fps；此前 6.0–6.4ms≈163fps）（≥120fps；全量重绘 20–28ms 约每 1.2s，不是 120fps 但无阻塞）；回放日期轴 20px 可拖进度条（暂停/显示对应根数/不平移/`set_replay_progress`）；K 线高度最小 `min_price_zoom=0.10`（旧 0.35 自动迁移；HUD 10.0%）；T25 18、T26 12/12、T24 19/19、T23 23/23、T14 33/33、T21 32/32；T1–T24 885、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、90 passed/13.39s；chart 165、studio 381、48 图；v5.2.1（2026-12-28 最终重建；产品 1.0.0）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

- **v5.2 第 9 轮（2026-12-28 v5.2.1 最终重建）每次下单仓位 / 最大可用仓位% / API 订单模式**：风控页新增 8 项（`order_size_mode` 4 种：固定手数/固定名义/可用保证金%/账户权益%；lots/notional/available_pct/equity_pct；`max_available_position_pct` 1–100% 默认 100；`auto_order_type` market/limit；`auto_limit_offset_pct` 0.01–5% 默认 0.05%）；总 **22 项 = 17 滑块 + 17 数值输入 + 3 开关 + 2 枚举下拉**。`max_available_position_pct` = 每笔开仓上限（本单名义 ≤ 可用资金×该标的该方向杠杆×%），`max_position_notional` = 已有+本单总上限；所有开仓（手动+自动、市价+限价、net+long_short hedge 两腿）`RiskManager.check_order` 校验，超限 `RISK_POSITION_PCT`（自动缩量/手动拒单；reduce_only 豁免；保证金不足仍优先 `RISK_INSUFFICIENT_MARGIN`）；自动限价保护价：开多 标记×(1+偏移%)、开空 标记×(1−偏移%)，平仓/策略出场/止损止盈始终市价；偏移 ≤ `max_price_deviation_pct`；**保证金模式仍仅 cross（isolated 未启用）；无 post_only/IOC/FOK**；release `risk.json` 当前 `locked=true` → 先在风控页解除锁定并确认；旧 `signal_order_lots` 仅旧兼容+保存同步回写；自动确认框已更新；T26 12/12、T21 32/32、T4 29/29、新 `test_order_sizing.py` 8；T1–T26 915/915（失败 0，已确认）、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（build 复跑以 build/pytest.log 为准）；仅图表/交易风险控制用途，不保证盈利；48 图；第 1 次 v5.2 构建哈希作废，最终以本次 release/SHA256SUMS 为准。

- **v5.2.1 / 第 10 轮（2026-12-28 最终重建）性能/画质/CSV 缓存/GPU 尝试**：DPR 物理像素底图（DPR1.25 为 1163×482；边缘能量 18.00→18.58）；拖拽快预览 avg 2.06ms（SMC off）/3.24ms（on）、松手全量 20.23/27.06ms、hover 3.95–4.53ms（DPR1.25/1518 bars）；拖拽/回放挂起 live；指标懒计算 tick 4.14–4.39ms（旧 35–42ms）；全历史 bisect 0.0037ms（旧 60.1ms）；DPR1.25 下 T25 18/18；CSV 主格式（`.csv`+meta+bak+live，旧 JSON 首次懒迁移 2.3–2.5s 后删除；热文件 86.8KB；hot 刷新 ~15.4ms 旧 4.58s/266MB；全量 load 563–590ms；tail 1500 4.6–5.1ms）；live 本地优先/后台 gap+2/单飞 1.0s、去 1000 截断、修 closed_only/空洞/假完整/hot 全量脱节/prune/max_bars/TTL/DS 尾读；**GPU 仅 `TRADINGFLOW_CHART_GPU=1` opt-in（默认 raster；本机实测更慢，不默认启用；未做 GL 直绘）**；**v5.2.1（2026-12-28 最终重建）覆盖 v5.2 第 1/2 次构建，旧哈希/大小/字节作废，最终以本次 release/SHA256SUMS 与签名清单为准；不写旧值**；release `risk.json` 仍 `locked=true`、SMC 默认关闭（用户原样）；用户 release 数据未写（lead 备份/恢复，首次启动懒迁移 15m JSON）；旧 v5_replay_checks 145/153 为旧脚本未适配（非门禁）；缓存测试 44、pytest 586 passed / 101.62s（本轮全量复跑，0 失败）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T4 29、T21 32、48 图；仅性能/画质/缓存，不改变策略/回测/风控/下单语义；安装/未验收边界照旧。

- **本地缓存离线兜底（lead 首次打包后实测发现；v5.2.1 健壮性修复，计数不变 pytest 586 / T1–T26 915）**：用户当前 `exchanges=okx/demo`、OKX 网络/代理超时 → 实盘引擎启动失败（`engine=None`）；旧 `_load_klines` 直接报“K线加载失败：实盘引擎未运行…”，即使本地有 246k 完整缓存也不给看图。现 controller 新增 `_offline_cached_klines`：**实盘引擎不可用或 OKX 网络请求失败/超时，但本地有缓存 → K 线从本地缓存直接出图**（source=`okx_cache`，显示名 **“OKX 本地缓存（离线）”**；`_load_klines` 离线兜底；日志 `market`：“实盘引擎不可用/网络失败，使用本地 K 线缓存：…”）；**仍保留 OHLC/挂单/交易按钮禁用与错误提示，不伪造账户/不自动交易；不阻塞、零网络**；**无本地缓存时才按旧逻辑报错**。实测（source app，复制用户数据，OKX demo 网络超时）：启动后 `15m.json` 自动迁移为 **15m.csv 13,278,719B（12.66MB）+15m.meta.json/.bak.json +15m.live.csv 86,795B + live meta**，旧 `15m.json` 已删；`market-20261228.jsonl` 连续记录 `offline_cache=true`；图表不再整页失败（使用本地缓存）；后台重复约每 **2.4s**。仅只读显示兜底，不改变账户/交易/风控/回测语义。

## 9. V5.2.1 优化计划实施对扩展接口的影响（代码完成，未打包）

> 产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**代码完成、自动化回归中、未打包，最终打包等待指令**。`release/` 旧签名产物/旧发布说明未改；**48 图不变**。

- **没有新增插件协议**：交易所适配器、K 线数据源、外部指标 worker/command/http、方案 JSON 的扩展契约不变；`network_transport` 是内置 OKX 适配器配置，不要求第三方适配器实现。
- **数据源错误**：回测 `DataSourceError` 统一映射；适配器仍应抛 `ExchangeError` 子类，数据源仍应抛 `DataSourceError`，不要抛裸 `Exception`。
- **缓存只读 API**：`KlineCacheStore.load/load_tail(..., persist=False)` 不修复 meta、不迁移/删除旧 JSON；`load_full_live_view` 纯内存合并、永不写盘。扩展若直接调用这些 API，应尊重 `persist=False`，不要在只读视图路径写盘。
- **完整性状态**：CSV/meta 不一致、`TF_MS` 内部空洞、空/不足 fetch 均可令 `history_complete=false`；`.meta.evidence.json` 是最多 4 份诊断证据，不是完整数据证明。扩展不应把 `hc=false` 的缓存当全量历史。
- **离线字段**：load/load_live/view 与控制器 payload 可返回 `offline/stale/cache_age_ms/last_ok_ms/last_sync_ms`；离线缓存 `source="okx_cache"` 仅用于只读显示，不代表账户/订单/持仓有效。
- **网络配置**：内置 OKX `network_transport` 支持 auto 路由竞速、60s 刷新、1.8s deadline、DNS 缓存、IPv4、并行 connect、统一 public/private 令牌桶与 `health.network`；回退为 `transport_optimizations:false`、`network_transport.enabled:false` 或 `route_mode:"legacy"`。显式 proxy URL 严格代理，只有 `auto` 才竞速。
- **真实网络边界**：OKX `public/time` 5/5 均 1.8s 超时，P50 1807.913ms/P95 1815.945ms，HTTP code 全 null；**P50≤200/P95≤400 未达标**。扩展不要用自动重试掩盖 POST 状态未知，也不要把放大 deadline 当网络恢复。
- **异步生命周期**：`run_async` owner 销毁即取消 UI 回调；`shutdown_async(timeout_ms)`/`pending_async_count()` 用于退出清理。插件自己的线程/子进程仍须自行实现幂等 stop/join 与超时回收。
- **官方 API 对照 / 区域域名**：内置 OKX 新增 `api_region=global|us|eea` 与 `region_endpoints`；美国/澳大利亚 `us.okx.com` / `wsus.okx.com`（demo `wsuspap.okx.com`），欧盟 `eea.okx.com` / `wseea.okx.com`（demo `wseeapap.okx.com`），global 保持原域名。显式端点覆盖优先，非法 region 联网前 `INVALID_CONFIG`；`okx_source` 也支持区域/端点/transport 覆盖。WS 8443 已下线，所有区域统一 443，旧 `:8443` 自动规范化；REST 时间戳 UTC ISO8601 毫秒、`recv_window_ms=30000` 对应官方 30 秒，对时失败不阻断私有请求；Key 权限/IP/闲置删除由 OKX 账户侧管理。官方 6 组端点/443 规范化/覆盖/非法 region 测试通过，network **112 passed**；区域域名/443 不能替代路由修复。
- **时钟补偿对齐**：内置 OKX 新增 `align_api_clock(samples=3, force=True)`，以发送/接收中点估算偏移，多样本中位数 + MAD 抖动 + RTT；仅有效 `public/time` 样本才标记 synced，失败不冒充，后台刷新失败保留旧偏移。`recv_window_ms` 硬上限 30000ms，时间戳继续 UTC ISO8601 毫秒；`health.time_sync` 增加对齐质量/窗口。新增 3 项测试、相关 4 项通过（含 connect 网络失败不重复对时请求）。直连复测（1.2s deadline、2 样本）：global/us/eea 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；阻塞在服务器时钟响应前，非补偿算法问题。
- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- **验证**：pytest **669 passed / 109.58s（0 失败）**；network 112；缓存+回测 114；UI native 15；T14/T21/T23/T24/T25 125/125；T23/T24/T25 复核 60/60；区域/时钟改动前完整 T1–T26 915/915；改动后相关 T4/T15/T21/T23/T24/T25/T26 183/183，0 失败。真实下单/私有交易、set-leverage、安装/卸载仍未验收。

## 10. 策略工坊 v5.3 对扩展接口的影响（代码/测试/解耦完成，未打包）

> 产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

- **没有新增插件协议**：交易所适配器、K 线数据源、外部指标、方案 JSON 的扩展契约不变；策略实验室是内置服务/UI，不要求第三方插件实现新接口。
- **search_space**：因子可保存 `search_space:[{param,min,max,step}]`；`contracts/strategy.py` 与 `native/strategy_search.py` 统一展开/校验，API 也接受 `{factor_id,param,values}` 形式。
- **策略 API**：新增 `POST /api/strategy/optimize|forward|portfolio|replay|ai-auto`；Bridge 新增 `optimize_strategy`、`forward_validate_strategy`、`run_portfolio_backtest`、`run_event_replay`、`ai_auto_optimize_strategy`。`save_result` 默认 false。
- **回放扩展**：`events` 为 `trade/orderbook` 规范化事件；真实事件不足返回 `REPLAY_INSUFFICIENT_REAL_EVENTS`，合成必须显式 `event_source=synthetic`。扩展不要静默伪造事件。
- **组合扩展**：legs 使用已保存 scheme 或内联 scheme + 正 weight；UI 去重并导出 `tradingflow.strategy_portfolio.v1` JSON，以 payload/result SHA256 绑定，变更后必须重跑。
- **安全**：非回环 API 默认拒绝，远程需 `allow_remote=true` + Bearer token；Pine capability token + seq 队列。插件自己的线程/子进程仍须自行实现认证、幂等 stop/join 与超时回收。
- **验证**：pytest **906 passed / 125.38s，0 失败**；策略 204、回测兼容 41、UI helper/native+AI 127、安全/Pine 150；性能无实质回退。真实下单/私有交易、set-leverage、安装/卸载仍未验收。

## 11. TradingFlow V5.5 对扩展接口的影响（未打包）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](../reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> 产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录仍为 `E:\Workcore\polaris-quant`。

- **包/导入更名**：扩展源码应从 `tradingflow.*` 导入；旧 `polaris.*` 不再作为当前包路径。数据目录/环境变量旧名仅按路径兼容规则回退。
- **Pine 标准库**：`pine_stdlib.py` 提供 273 项覆盖清单与 full/partial/unsupported 分级；unsupported 明确报错。扩展不要静默替换为伪数值。
- **Pine strategy**：`pine_strategy.py` 为单标的离线 bar 撮合，支持 entry/order/close/exit/cancel、下一 bar 成交、佣金/滑点、pyramiding/default_qty、部分平仓与 RiskManager；不是 TradingView 全量策略/经纪商模拟。
- **request.security/语法**：多 symbol/HTF/LTF/lookahead/gaps、动态 input、tuple/map、数组动态下标、函数 return 增强；完整边界见 `reports/v5.5/pine-compatibility.md`。
- **绘图/模板**：绘图对象 JSON、用户模板、多品种 overlay 与多图布局均为内置 UI 能力，无新插件协议；自定义图形仍应遵守持久化 schema 与坐标/时间轴约束。新 Logo 资源为 `assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`；1/2/4 图、detach 跨屏、隐藏格停轮询与四档分辨率/DPR 响应式均为 UI 层能力。
- **验证**：第二轮源码解耦后全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983；新增 15 个拆分测试文件 293 项）；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；V5.5 功能阶段为 Pine 199、绘图/网格/生命周期 132、响应式 69，此前 T1–T26 915/915。真实下单/私有交易、set-leverage、安装/卸载仍未验收。

### 11.1 源码解耦（第二轮，2026-12-29）对扩展接口的影响

> 本节为第二轮源码解耦后的最新口径；前文 983 passed 为拆分前功能阶段记录。版本仍 **v5.5**，未打包；`release/` 不变；本轮未重新生成源码 ZIP；48 图不变。完整报告：[decoupling-round2.md](../reports/v5.5/decoupling-round2.md)。

- **公共入口不变**：16 个核心文件拆分后，原模块继续显式回导所有被移动的公开/私有名字，`__all__` 保持原样；`from tradingflow.native.chart import ...` 等旧 import 路径继续有效。扩展应继续从原公共模块导入，不要把 34 个新模块（如 `chart_math`、`chart_drawing_mixin`、`controller_klines`、`okx_transport`、`pine_parser`）当作新的稳定公共 API。
- **Mixin 与类接口**：`AppController`、`MainWindow`、`LiveEngine` 通过继承 mixin 获得方法，类名/构造签名/public 方法不变；状态仍在原 `__init__` 初始化。子类/扩展若覆写原 public 方法不受影响；不要直接依赖 mixin 的私有状态布局。
- **monkeypatch 边界**：`okx` 模块级 `__setattr__` 将传输层名字同步到 `okx_transport`，兼容测试对 `okx._env_proxy` 等模块级补丁；`ai_studio` 同理同步 helper/prompt 名字，`_ISSUED_IDS` 为同一 set 对象。被移动函数内部从新模块全局解析依赖；若扩展/测试重绑定其它已移动 helper，应改 patch 其新所属模块并回归，不要假定旧模块的模块级重绑定一定生效。
- **延迟注入**：`strategy_lab.py` 末尾向 `strategy_lab_panel` 注入 `AIAutoOptimizeDialog`，避免面板反向 import 对话框；扩展若直接使用 `strategy_lab_panel`，需先导入 `strategy_lab` 或自行注入。
- **`__module__` 与调试**：被移动类/函数的 `__module__` 指向新模块；仓库内无依赖旧模块字符串的逻辑，但扩展若用 `__module__` 做序列化/分派/白名单应复核，建议依赖公共导出名。`controller.py` 删除被覆盖的重复无参 `_live_state()` 死方法，保留生效的 `_live_state(key)`；二者均为内部实现，不属于扩展接口。
- **未改的扩展契约**：交易所适配器、K 线数据源、外部指标三协议与 AI/策略 API 契约均未变；本轮没有新增插件协议。新增 34 个模块是内部功能模块，`scripts/verify_dist.py` 已把它们与 15 个新测试纳入未来打包必检清单。
- **验证**：compileall 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 293 项；14 个重构模块独立 import 全部 rc=0；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915。`chart.py`/`studio.py`/`okx.py` 仍较大、`live/engine.py` 仅保守拆杠杆，详见风险报告。

- **附带修复（不改变扩展接口）**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。
