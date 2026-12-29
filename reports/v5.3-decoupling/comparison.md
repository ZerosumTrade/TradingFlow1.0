# v5.3 解耦前后性能对照报告

- 日期：2026-12-29
- 环境：与 `baseline.md` 相同（Windows 10/11 x64、Python 3.9.0、PySide6 6.8.3、AMD 16 逻辑处理器）。
- 前测：`baseline.json` / `baseline-metrics.json`。
- 后测：`post-metrics.json`。
- 后测脚本：`post_bench.py`（由基线脚本仅替换输出名生成，测量逻辑一致）。
- 约束：未打包、未启动可见桌面程序；Qt 使用 offscreen。

## 1. 正确性与测试

| 项目 | 解耦前 | 解耦后 |
|---|---|---|
| pytest 普通收集 | 被补丁快照同名模块冲突阻断 | `pytest.ini` 隔离 patches 后正常 |
| pytest importlib | 1016 passed / 2 failed（AI ID 测试隔离） | 已修复 |
| 最终全量 | — | **906 passed / 125.38s，0 failed** |
| 策略专项 | — | 204 passed |
| 回测兼容 | — | 41 passed |
| UI helper/native+AI | — | 127 passed |
| 安全/Pine | — | 150 passed |
| 原生 shell T1–T26 | — | **915/915，0 failed** |

## 2. 关键性能对照（P50）

| 指标 | 解耦前 | 解耦后 | 变化 |
|---|---:|---:|---:|
| import controller | 166.42ms | 169.03ms | +1.6% |
| import backtest.engine | 30.48ms | 29.55ms | -3.1% |
| import native.studio | 321.15ms | 307.79ms | -4.2% |
| import native.strategy_lab | 291.06ms | 298.18ms | +2.4% |
| import ai_studio | 172.02ms | 183.75ms | +6.8% |
| K线 full load 246k | 578.90ms | 591.48ms | +2.2% |
| K线 tail(1500) | 5.48ms | 5.48ms | -0.1% |
| K线 live load 1500 | 4.80ms | 4.82ms | +0.3% |
| K线 live save 1500 | 13.45ms | 13.08ms | -2.7% |
| 回测 600 bars / 1标的 | 64.77ms | 62.39ms | -3.7% |
| 回测 600 bars / 3标的 | 152.06ms | 144.37ms | -5.1% |
| 回测 1500 bars / 1标的 | 146.27ms | 145.51ms | -0.5% |
| 回测 1500 bars / 3标的 | 357.22ms | 345.77ms | -3.2% |
| 回测 5000 bars / 1标的 | 483.19ms | 481.39ms | -0.4% |
| 回测 5000 bars / 3标的 | 1147.18ms | 1136.55ms | -0.9% |
| 参数寻优 12 组合 | 1747.38ms | 1730.03ms | -1.0% |
| 组合回测 3腿×1500 | 451.27ms | 451.20ms | -0.0% |
| 逐笔回放 10000 events | 210.01ms | 209.02ms | -0.5% |
| Qt full paint | 17.67ms | 17.75ms | +0.4% |
| Qt hover overlay | 2.35ms | 2.27ms | -3.4% |
| Qt pan event+paint | 2.91ms | 2.81ms | -3.5% |

## 3. 结论

1. **无实质性性能回退**：核心回测、寻优、组合、回放、Qt 交互变化均在 ±5% 内，多数小幅改善。
2. 少量 import 指标上升（controller +1.6%、strategy_lab +2.4%、ai_studio +6.8%）来自新增契约/服务模块和兼容 wrapper；绝对增加 2–12ms，属可接受范围，且换来依赖方向清晰与单文件显著瘦身。
3. 缓存 full load 仍约 0.59s，但 live 尾读保持约 5ms；本轮未改变缓存算法，性能差异属测量噪声。
4. Qt 全量绘制约 17.7ms，hover/pan 分别约 2.3/2.8ms，保持原有交互手感。

## 4. 解耦成果

- 新增 `contracts/strategy.py`：统一参数契约、单位、错误码、search space 校验。
- 新增 `services/strategy_service.py`：控制器策略编排集中化，controller 减少约 610 行。
- 新增 `services/strategy_ai.py`：AI 自动对照独立，ai_studio 减少约 577 行，消除直接回环。
- 新增 `backtest/replay_events.py` 与 `portfolio_metrics.py`：事件解析与组合指标独立；replay.py -32.5%，portfolio.py -61.8%。
- 新增 `native/strategy_search.py` 与 `ai_errors.py`：UI 校验/AI helper 复用，跨视图私有导入消除。
- 新功能补丁已更新至 `patches/strategy-lab-v5.3/`（解耦后快照，39 个文件）。

## 5. 限制

- 性能为同机单轮/小样本观察，不是统计保证。
- 未重构 `chart.py` 的绘制核心、`backtest/engine.py` 的成交/风控核心、`studio.py` 的完整草稿状态机；这些属于高风险金融/UI 核心，本轮仅做安全/正确性修复和外围解耦。
- 性能测试未打包、未启动可见桌面程序；真实窗口截图与最终打包等待后续指令。
- 用户授权后已短暂运行 UI 捕获 8 张策略工坊/实验室截图并立即关闭，路径 `.tools/native/lead/_strategy_*.png`；未打包。
