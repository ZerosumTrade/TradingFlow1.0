# 示例方案（导入用）

本目录提供可直接导入因子工坊的示例方案，用来学习 TradingFlow 的方案 JSON 结构。
**示例方案仅用于演示/学习，不构成投资建议，也未做任何收益承诺。**

| 文件 | 方案 id | 说明 |
|---|---|---|
| `example_ema_rsi.json` | `example_ema_rsi` | EMA(9)/EMA(21) 交叉 + RSI(14) 方向过滤 + 量比确认，使用内置指标，无需外部脚本 |

文件是导出包装格式：

```json
{
  "format": "tradingflow.scheme.v1",
  "exported_at": "2026-12-24T00:00:00Z",
  "scheme": { "...完整方案..." }
}
```

导入接口也接受**裸方案对象**（即直接是 `scheme` 里的内容，不带 `format` 包装）。

## 在界面中导入

1. 打开底部 Dock 的「策略因子」→ 点击「因子工坊」。
2. 在左侧「方案库」点击「导入方案」，选择 `examples/schemes/example_ema_rsi.json`。
3. 导入成功后方案会自动出现在方案库，可选中查看因子与信号逻辑。
4. 点击「保存并回测」（或先去「回测报告」运行回测）验证效果。

## 用 HTTP API 导入

程序启动后（默认 `http://127.0.0.1:8765`），先确认健康：

```powershell
Invoke-RestMethod http://127.0.0.1:8765/api/health
```

导入（`overwrite=false`，默认不覆盖已有同 id 方案）：

```powershell
$root = "E:\Workcore\polaris-quant"
$wrapper = Get-Content -Raw -Encoding UTF8 "$root\examples\schemes\example_ema_rsi.json" | ConvertFrom-Json
$body = @{ payload = $wrapper; overwrite = $false } | ConvertTo-Json -Depth 40
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/schemes/import" `
  -ContentType "application/json; charset=utf-8" `
  -Body ([System.Text.Encoding]::UTF8.GetBytes($body))
```

也可以把整个导出文件直接作为请求体（此时默认 `overwrite=false`）：

```powershell
$raw = Get-Content -Raw -Encoding UTF8 "$root\examples\schemes\example_ema_rsi.json"
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/schemes/import" `
  -ContentType "application/json; charset=utf-8" `
  -Body ([System.Text.Encoding]::UTF8.GetBytes($raw))
```

## id 冲突策略（重要）

* 方案 `id` 必须匹配 `^[a-z0-9][a-z0-9_-]{1,47}$`（2–48 位，小写字母/数字/`_`/`-`，以字母或数字开头）。
* 目标数据目录里已存在同 `id` 方案时：
  * `overwrite=false`（默认）→ 返回 **HTTP 409**，错误码 `SCHEME_EXISTS`，`details.scheme_id` 给出冲突 id。**不会**修改已有方案。
  * `overwrite=true` → 覆盖已有方案（界面会先弹确认；覆盖前建议先导出备份）。
* 界面导入遇到冲突会提示是否覆盖，确认后以 `overwrite=true` 重试。
* 若不想覆盖，先修改 JSON 里的 `scheme.id`、`scheme.name`（以及相应文件名）为新的唯一 id。
* 内置演示方案 `trend_momentum`、`mean_reversion` 位于数据目录的 `config/schemes/`，初始化时由模板复制；导入示例没有复用它们的 id，因此不会冲突。
* 导入请求里的 `exported_at` 会被忽略并重新打时间戳；`id` 以外的字段会被后端严格校验（未知指标/参数越界/引用禁用因子/没有入场条件等都会返回 `SCHEME_INVALID` 与中文错误列表）。

## 导入后回测

```powershell
$body = @{ scheme_id = "example_ema_rsi"; timeframe = "5m"; bars = 600 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/backtest/run" `
  -ContentType "application/json; charset=utf-8" `
  -Body ([System.Text.Encoding]::UTF8.GetBytes($body))
```

默认数据源是 `data_sources.json.active`（默认 `synthetic` 合成数据），回测结果只用于演示流程，
**不代表真实市场表现**。完整字段说明与调参建议见 `docs/06-add-factor.md` 与
`docs/03-extension-interfaces.md`。

> 提示：`examples/` 随绿色版/安装版一起分发在资源目录中；运行期数据目录里的
> `<data_dir>/config/schemes/` 才是实际被加载的方案库。导入后方案保存到数据目录，
> 升级程序不会丢失。
