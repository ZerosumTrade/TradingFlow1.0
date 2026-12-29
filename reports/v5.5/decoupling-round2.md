# TradingFlow V5.5 源码解耦（第二轮）

- 日期：2026-12-29
- 范围：`tradingflow/` 核心大文件按功能拆分；**版本号保持 v5.5，不打包，不改 release 产物**。
- 方法：先建立 `tools` 外快照（`.tools/v55_5_pre_decouple`），按“原模块保留公共入口并回导被移动名字、新模块不反向 import 父模块”的原则拆分；每个领域独立回归后统一全量回归。
- 约束：不改变 UI 文案/objectName/signal/布局数值；不改变回测、实盘下单、风控、结算、缓存与线程语义。

## 1. 总体结果

| 指标 | 拆分前 | 拆分后 |
|---|---:|---:|
| 16 个最大核心文件合计行数 | 62,979 | **37,575**（-25,404，-40.3%） |
| 新增功能模块 | — | **34 个**（约 27,052 行，含 docstring/类型/回导） |
| `tradingflow/` Python 文件数 | 97 | **131** |
| 全量 pytest | 983 passed | **1,276 passed / 155.06s，0 失败** |
| 新增拆分回归测试 | — | 15 个文件、约 4,900 行、293 项 |

说明：总代码行数（tradingflow 约 100.3k → 101.9k，+1.6%）因新模块头部、`__all__`、回导 import 与兼容层略有增加；**核心单文件显著变小、职责边界更清晰**。

## 2. 核心文件拆分前后

| 文件 | 拆分前 | 拆分后 | 新模块合计 | 变化 |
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

## 3. 新增模块与职责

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

## 4. 依赖方向

- `controller.py` → `controller_klines.py` / `controller_market.py`（mixin，新模块不 import controller）。
- `main_window.py` → `main_window_chrome.py` / `main_window_popouts.py`（mixin）+ `chart_toolbar.py`。
- `live/engine.py` → `live/engine_orders.py`（杠杆 mixin）+ `engine_helpers.py`。
- `studio.py` → `studio_helpers.py` / `studio_cards.py` / `factor_edit_dialog.py`。
- `strategy_lab.py` → `strategy_lab_panel.py` / `strategy_lab_helpers.py`。
- `pine_full.py` → `pine_parser.py` → `pine_runtime.py`（parser 不依赖 runtime/full）。
- `pine_engine.py` → `pine_engine_parser.py`。
- `ai_studio.py` → `ai_studio_helpers.py` / `ai_studio_prompts.py`。
- `dialogs.py` → `dialog_common.py` / `settings_dialog.py`。
- `backtest_view.py` → `backtest_view_helpers.py` / `backtest_equity_curve.py` / `backtest_ai_dialogs.py`。
- `dock_tabs.py` → 三个页面模块；`okx.py` → `okx_transport.py`。
- 所有新模块均已用 AST 与独立子进程测试确认**不反向 import 原父模块**，无循环依赖。

## 5. 兼容性设计

1. **回导兼容**：原模块显式回导所有被移动的公开/私有名字，`from ... import X` 旧路径保持不变；`__all__` 保持原样。
2. **Mixin 兼容**：`AppController`、`MainWindow`、`LiveEngine` 通过继承 mixin 获得方法，类名/构造签名/public 方法不变；状态仍在原 `__init__` 初始化。
3. **monkeypatch 兼容**：
   - `okx`：模块级 `__setattr__` 将传输层名字写入同步到 `okx_transport`，兼容测试对 `okx._env_proxy` 等补丁。
   - `ai_studio`：模块级 `__setattr__` 将 helper/prompt 名字同步到新模块，兼容 `ai_studio._post_chat` 补丁；`_ISSUED_IDS` 为同一 set 对象。
4. **延迟注入**：`strategy_lab.py` 末尾向 `strategy_lab_panel` 注入 `AIAutoOptimizeDialog`，避免面板反向 import 对话框模块。
5. **死代码清理**：`controller.py` 原有两个同名 `_live_state`，无参版本被后定义版本覆盖且全仓无调用；拆分时删除不可达旧版本，保留实际生效的 `_live_state(key)`（见风险复核）。

## 6. 验证

| 项目 | 结果 |
|---|---|
| `compileall tradingflow` | 通过（exit 0） |
| 全量 pytest（wave3） | **1,276 passed / 155.06s，0 失败** |
| 拆分前全量基线 | 983 passed |
| 新增拆分回归测试 | 15 个文件、293 项全部通过（含 wave3 的 8 项） |
| Shell T1/T11/T14/T20/T25（wave2） | **193 / 193，0 失败** |
| Shell T1–T26 全量（wave3） | **915 / 915，0 失败** |
| 14 个重构模块独立子进程 import | 全部 rc=0，无循环导入 |
| 被移动方法/类 AST 对比 | 逐模块与拆分前快照一致（仅 docstring/模块头变化） |
| `scripts/verify_dist.py` 必检清单 | 已补充 34 个新模块与 15 个新测试 |

## 7. 风险与边界

1. **`__module__` 变化**：被移动类/函数的 `__module__` 指向新模块；仓库内无依赖旧模块字符串的逻辑。
   - **既有缺陷修复**：`chart._open_overlay_dialog` 原先 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 NameError；已做最小修复并新增打开/添加/删除冒烟测试。
2. **模块级 monkeypatch 边界**：被移动函数内部从新模块全局解析依赖；已对 `okx` 与 `ai_studio` 做同步兼容；其它模块现有测试未发现对已移动 helper 的模块级重绑定。
3. **`live/engine.py` 为保守拆分**：仅迁移杠杆方法与纯 helper；下单、平仓、风控、结算、策略循环一行未改。
4. **未拆分的超大文件**：`chart.py` 仍约 8.8k 行（绘图已拆出 50 个方法；剩余绘制/渲染/交互/回放/Pine 绘制耦合度高，继续拆分风险大）；`studio.py` 约 4.9k 行（`FactorStudioDialog` 状态机）；`okx.py` 约 3.1k 行（`OkxExchange` 业务）。建议后续以黄金截图/行为测试为前提再拆。
5. **无 git 仓库**：无法提供 git diff；使用 `.tools/v55_5_pre_decouple` 快照与 AST 对比校验。
6. 未改 `release/` 现有产物、未重新打包源码 ZIP；`patches/strategy-lab-v5.3` 为 V5.3 历史快照，未改动。

## 8. 最终回归记录

- 全量 pytest（wave3）：**1,276 passed / 155.06s，0 失败**。
- 原生 shell T1–T26（wave3，无并发负载）：**915 / 915，0 失败**。
- 说明：wave2 全量 shell 曾出现 1 项 T18 极窄回测页横向滚动失败（914/915），该次运行与全量 pytest 并发；单独复跑 T18 为 104/104，通过后在无并发负载下重跑完整 T1–T26 为 915/915，判断为布局时序抖动而非代码回归。
