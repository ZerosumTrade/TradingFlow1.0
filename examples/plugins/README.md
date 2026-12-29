# 示例插件（不会自动加载）

本目录是**可运行参考模板**，放在 `examples/` 下**不会**被 TradingFlow 自动加载。
需要时把它们复制到运行数据目录的 `plugins/` 下（并把配置块加入 `<data_dir>/config/`）。

| 模板 | 用途 | 复制到 | 参考 |
|---|---|---|---|
| `exchanges/template_exchange.py` | 交易所适配器完整骨架（内存模拟所；模拟资金/合成行情，不联网） | `<data_dir>/plugins/exchanges/` | [docs/05-add-exchange.md](../../docs/05-add-exchange.md)、[docs/03-extension-interfaces.md](../../docs/03-extension-interfaces.md) |
| `datasources/template_datasource.py` | CSV 本地行情数据源（校验/排序/去重/缓存/错误处理） | `<data_dir>/plugins/datasources/` | [docs/03-extension-interfaces.md](../../docs/03-extension-interfaces.md) |
| `datasources/sample_data/BTC-USDT-SWAP_5m.csv` | 160 根合成演示 K 线，配合 CSV 数据源示例使用 | `<data_dir>/market_data/csv/` | 同上 |

> `<data_dir>`：源码运行默认 `var/`；绿色版 `<解压目录>\data`；安装版 `%LOCALAPPDATA%\TradingFlow`。

## 快速试用 Template 示例模拟所

1. 复制 `exchanges/template_exchange.py` 到 `<data_dir>/plugins/exchanges/`。
2. 编辑 `<data_dir>/config/exchanges.json`，在 `adapters` 下新增 `template` 配置块（完整 JSON 见 docs/03 §2.5）。
3. 编辑 `<data_dir>/config/live.json`：`"adapter": "paper"` → `"adapter": "template"`。
4. 重启程序；顶栏/`bootstrap.adapters` 应出现 `template`、`live.adapter=template`、`is_simulated=true`、`is_real_money=false`。
5. 在 Paper 式安全流程下练习：武装 → 市价开多/开空 → 平仓 → 限价挂单/撤单。
6. 用完把 `live.adapter` 改回 `paper` 并重启，再删除插件文件。

## 快速试用 Template CSV 数据源

1. 复制 `datasources/template_datasource.py` 到 `<data_dir>/plugins/datasources/`。
2. 复制 `datasources/sample_data/BTC-USDT-SWAP_5m.csv` 到 `<data_dir>/market_data/csv/`。
3. 在 `<data_dir>/config/data_sources.json` 的 `sources` 加 `template_csv`（`{"dir": "market_data/csv"}`），并把 `active` 改为 `template_csv`（或回测时传 `"source":"template_csv"`）。
4. 重启后回测 `BTC-USDT-SWAP` / `5m`；`source_is_demo` 应为 `false`（但 CSV 本身是合成演示数据，仅用于演示插件协议）。
5. 用完把 `active` 改回 `synthetic`，删除插件/CSV（或保留供自己使用）。

## 注意

- 示例仅用于教学/演示；**不要把示例适配器接到真实资金**，不要用示例数据做投资决策。
- 真实交易所适配器必须正确实现签名、精度/最小量、reduceOnly/net 模式、错误映射、限流、凭证安全，并完成离线测试与逐级联网验证（见 docs/05）。
- 不要将真实凭证写入插件；用环境变量或 `SecretStore`（`<data_dir>/config/secrets.local.json`）。
- 发布包校验（`scripts/verify_dist.py`）会拒绝 `secrets.local.json`、`*.local.json` 等；`examples/` 随包分发的是未填写的模板。
