# TradingFlow V5.5 模块接口统一性与可维护性量化评估

- 日期：2026-12-29
- 评估对象：`E:\Workcore\polaris-quant\tradingflow`（131 个 Python 模块，101,951 行）
- 数据来源：AST 静态扫描 + 导入图分析 + 测试/文档/接口清单 + 解耦后回归结果
- 原始数据：[maintainability-metrics.json](<E:/Workcore/polaris-quant/reports/v5.5/maintainability-metrics.json>)

## 0. 结论摘要（满分 100）

| 指标 | 分数 | 含义 |
|---|---:|---|
| **接口统一性** | **78 / 100** | 对外层高度统一；内部后端模块仍有少量约定分叉 |
| **可维护性** | **72 / 100** | 越高越好；解耦后明显改善，但仍有超大文件 |
| **维护与更新难度** | **28 / 100** | 越低越容易；对应可维护性 72 分 |
| **后续新增功能可行性** | **78 / 100** | 中等偏易；常规功能路径清晰，复杂图表/实盘功能成本较高 |

**一句话结论**：解耦后接口在 HTTP API、Bridge、策略服务与契约层已经基本统一，常规功能扩展路径清晰；主要维护风险集中在 `native/` UI 层（占代码 52.9%）、少数超大文件（`chart.py` 8,782 行、`studio.py` 4,858 行）和内部错误返回约定不完全一致。

---

## 1. 接口统一性评估（78 / 100）

### 1.1 统一的部分（对外接口，约 90 分）

| 层级 | 现状 | 证据 |
|---|---|---:|
| HTTP API | 49 个路由统一注册在 `_Route` 表；成功含 `ok:true`；错误统一 `{"error": CODE, "message": 中文, "details": ...}`；远程绑定强制 Bearer | `api/server.py` |
| Native Bridge | 73 个方法基本为 `controller.xxx(...)` 薄委托，命名与控制器一致；返回多为 `Dict`/`List`/`Optional` | `native/bridge.py` |
| 策略服务 | `StrategyService` 统一处理 scheme 解析、payload 校验、运行锁、保存、错误映射、事件来源；controller 只做一行委托 | `services/strategy_service.py` |
| 共享契约 | `contracts/strategy.py` 集中目标函数、上限、搜索空间校验/展开、`position_size_pct` 单位、错误码、scheme resolver | `contracts/strategy.py` |
| 错误模型 | 业务边界统一 `LiveError(code, status, details)`；`error_text()` 统一转换异常为 UI 消息 | `live/errors.py`、`native/bridge.py` |
| UI 公共层 | `theme`（35 个模块依赖）、`widgets`（21）、`dialog_common`、`ai_errors`（7）、`strategy_search` 集中复用 | `native/theme.py` 等 |
| 插件机制 | `ExchangeRegistry` 支持 `<data_dir>/plugins/exchanges/*.py` 自动发现；数据源/指标有注册与校验入口 | `adapters/__init__.py`、`docs/03-extension-interfaces.md` |

### 1.2 尚未完全统一的部分（内部接口，约 65 分）

| 问题 | 量化 | 影响 |
|---|---:|---|
| 内部错误约定两种 | `optimization` 抛 `BacktestValidationError`/`BacktestError`；`portfolio`、`replay` 返回 `{ok:false, error}`；由 `StrategyService.result_or_error` 统一归一 | 新增后端模块必须记得二选一并告知调用方；直接调用后端的代码需兼容两种 |
| `__all__` 覆盖不完整 | 88 / 131 模块有（67.2%）；43 个没有（含 `live/engine.py`、`backtest/engine.py`、`indicators/pine_parser.py` 等） | 模块对外边界不够显式，重构时易误删/误用 |
| 公共 API 文档不足 | 公共类/函数 1,529 个，仅 549 个有 docstring（35.9%） | 新功能接入主要依赖读源码与文档章节 |
| 重复 helper 名 | 55 组同名顶层函数；如 `_to_float`×5、`_num`×5、`_fmt_time`×3、`_dialog_geometry`×3 | 行为可能微差，修复需多处同步 |
| 返回结构差异 | 多数服务返回业务 dict；`latest_result` 返回 `{scheme_id, has_result, result}`；AI 函数返回 `{ok:true,...}` 或抛 `LiveError` | 调用方需按领域记约定，缺少统一 Result 类型 |
| 类型标注 | 参数标注率 **99.2%**（6,238/6,289），但返回类型/结构化 dict 的 schema 仍靠约定 | 静态检查友好，运行时契约仍靠测试 |

### 1.3 接口统一性评分

| 维度 | 得分 |
|---|---:|
| 对外协议一致性（API/Bridge/错误格式） | 90 |
| 策略服务与契约集中度 | 88 |
| UI 公共组件复用 | 78 |
| 内部后端错误/返回约定 | 65 |
| 模块边界显式性（`__all__`/docstring） | 62 |
| **加权综合** | **78** |

---

## 2. 客观规模与复杂度指标

| 指标 | 数值 |
|---|---:|
| Python 模块 | 131 |
| 总行数 | 101,951 |
| 类 / 函数（含嵌套、方法） | 200 / 4,185 |
| 参数类型标注率 | 99.2% |
| 模块 docstring | 100%（131/131） |
| 公共定义 docstring | 35.9%（549/1,529） |
| 显式 `__all__` | 67.2%（88/131） |
| 内部 import 边 | 401（104 个模块有内部依赖） |
| 循环依赖（SCC>1） | 6 组（多为延迟导入/兼容） |
| 最长函数 | 370 行（`chart._paint_kline`） |
| >100 行函数 / >150 行函数 | 113 / 48 |
| 重复顶层函数名 | 55 组 |
| HTTP API 路由 / Bridge 方法 | 49 / 73 |
| 测试函数 / 测试代码行 | 986 / 36,719 |
| 全量 pytest | 1,276 passed / 155.06s |
| 原生 shell 回归 | 915 / 915 |
| 测试源码直接引用的模块 | 97 / 131（静态近似，非行覆盖率） |

### 代码分布（维护重心）

| 区域 | 文件数 | 行数 | 占比 |
|---|---:|---:|---:|
| `native/`（UI） | 53 | 53,947 | **52.9%** |
| `indicators/` | 15 | 14,941 | 14.7% |
| `services/` | 13 | 8,687 | 8.5% |
| `adapters/` | 6 | 7,159 | 7.0% |
| `backtest/` | 8 | 4,113 | 4.0% |
| `factors/` | 6 | 2,863 | 2.8% |
| `live/` | 6 | 2,413 | 2.4% |
| `datasources/` | 5 | 1,756 | 1.7% |
| `risk/` | 3 | 1,248 | 1.2% |
| `api/` | 2 | 992 | 1.0% |
| `contracts/` | 2 | 526 | 0.5% |
| 根模块（app/config/klines_cache/utils 等） | 12 | 3,306 | 3.2% |

**解读**：后端领域（回测/因子/实盘/数据/适配器）合计约 19%，UI 层占一半以上；维护成本主要在 UI 状态与绘制，而不是量化算法。

### 当前最大的 10 个文件

| 文件 | 行数 |
|---|---:|
| `native/chart.py` | 8,782 |
| `native/studio.py` | 4,858 |
| `adapters/okx.py` | 3,139 |
| `native/main_window.py` | 2,871 |
| `native/backtest_view.py` | 2,654 |
| `services/controller.py` | 2,506 |
| `native/order_panel.py` | 2,017 |
| `native/ai_indicator_dialog.py` | 2,010 |
| `native/studio_graph.py` | 1,915 |
| `live/engine.py` | 1,789 |

### 依赖枢纽（改动影响面）

| 模块 | 被依赖数（fan-in） | 说明 |
|---|---:|---|
| `native.theme` | 35 | 改主题/配色影响面最大 |
| `utils` | 26 | 通用工具 |
| `timeframes` | 22 | 周期常量 |
| `native.widgets` | 21 | 基础控件 |
| `live.errors` | 18 | 错误模型 |
| `native.bridge` | 17 | UI 到控制器门面 |
| `indicators.custom_formula` | 10 | 公式引擎 |
| `contracts.strategy` | 9 | 策略契约 |

高扇出模块：`services.controller`（28）、`native.main_window`（15）、`native.chart`（13）、`native.studio`（11）。

### 循环依赖（6 组）

1. `adapters.okx_ws` ↔ `adapters.okx`（延迟导入）
2. `indicators.pine_strategy` ↔ `pine_runtime` ↔ `pine_parser` ↔ `pine_full` ↔ `pine_engine`（分派/共享）
3. `indicators.community` ↔ `indicators.custom_formula`
4. `datasources.okx_source` ↔ `datasources.builtin`
5. `services.strategy_ai` ↔ `services.ai_studio`（兼容包装）
6. `native.pine_worker` ↔ `native.chart`（Pine 子进程分派）

多数为延迟导入或兼容层，当前无导入错误；但会提高理解成本，建议逐步改为接口注入。

---

## 3. 可维护性评分（72 / 100，越高越好）

| 维度 | 权重 | 得分 | 依据 |
|---|---:|---:|---|
| 模块规模与函数复杂度 | 20 | **11** | 16 核心文件已降 40.3%；但 `chart.py` 仍 8,782 行，113 个函数 >100 行、48 个 >150 行 |
| 接口一致性 | 20 | **14** | API/Bridge/契约较统一；内部错误约定、`__all__`、docstring、重复 helper 仍不足 |
| 依赖结构 | 15 | **11** | 解耦后 mixin/回导清晰，无新增环；但 6 组既有环与 35 个 theme 依赖构成改动波及面 |
| 测试与回归保障 | 20 | **17** | 1,276 pytest + 915 shell；986 测试函数；97/131 模块被直接引用；无行覆盖率工具、无 git |
| 文档与可发现性 | 10 | **8** | 14 份文档、100% 模块 docstring、架构/模块/接口/风险章节完整；公共 API docstring 偏低 |
| 扩展性与契约 | 15 | **11** | `contracts/strategy`、`ExchangeRegistry`、datasources/base、AI 分层；新增 API/图表工具/UI 页仍需改大文件 |
| **合计** | **100** | **72** | |

### 维护与更新难度（100 = 最难；当前 28）

| 难度维度 | 权重 | 难度分 | 说明 |
|---|---:|---:|---|
| 改动定位与影响面 | 20 | 9 | 主题 35、bridge 17、controller 28 扇出；找入口容易，评估影响需看依赖图 |
| 单文件理解成本 | 20 | 9 | chart/studio 仍大；其余核心已降至 5k 以内 |
| 接口/约定不一致成本 | 20 | 6 | 两种错误约定、43 个无 `__all__`、55 组重复 helper |
| 回归成本 | 20 | 3 | 1,276 + 915 自动回归约 3 分钟（shell 约 25 分钟）；无行覆盖率 |
| 文档/上手成本 | 10 | 2 | 文档齐全、模块 docstring 100% |
| 依赖/循环成本 | 10 | 4 | 6 组环、hub 多 |
| **维护难度合计** | **100** | **28** | 对应可维护性 72 |

---

## 4. 后续新增功能可行性（78 / 100）

| 新增功能类型 | 可行性 | 预计改动面 | 难度 | 说明 |
|---|---:|---|---|---|
| 新增内置指标 / 因子 | **92** | `indicators/builtin.py` 或指标注册 + 测试 | 低 | 已有指标注册与校验；`FactorEngine` 自动可用 |
| 新增 Pine 标准库函数 | **80** | `pine_stdlib.py` + `pine_parser/pine_runtime/pine_engine` | 中 | 覆盖清单已是单一事实来源；需补语义测试 |
| 新增回测/寻优目标函数 | **82** | `contracts/strategy.py` + `backtest/optimization.py` + `strategy_service.py` + 实验室 UI | 中 | 目标函数集中；UI/契约需同步 |
| 新增图表绘图工具 | **78** | `chart_drawings.py` + `chart_drawing_mixin.py` + 工具栏/交互 + 测试 | 中 | 模型/模板/吸附已分离；绘制主循环仍在 `chart.py` |
| 新增 HTTP API 端点 | **85** | `api/server.py` 路由 + controller + bridge + 测试 | 低-中 | `_Route` 表统一；错误/鉴权现成 |
| 新增交易所适配器 | **88** | `adapters/base.py` 契约 + 插件文件 + 配置 | 低 | `ExchangeRegistry` 支持目录插件 |
| 新增数据源 | **86** | `datasources/base.py` + 注册 + 配置 | 低 | 现有 synthetic/jsonfile/okx 示例 |
| 新增 AI 能力/模型供应商 | **82** | `ai_studio_helpers.py`（`_call_chat`）+ prompts + 配置 | 中 | 传输集中；多轮对照与校验已有框架 |
| 新增底部 Dock 页面/面板 | **72** | `dock_tabs.py` + 新页面模块 + `main_window.py` 注册 | 中 | 页面已模块化；仍需改主窗与主题 |
| 新增复杂实盘策略/多标的保证金 | **65** | `live/engine.py` + `risk` + `backtest` + UI | 中-高 | 实盘核心保守拆分，成交/风控语义需谨慎回归 |

**可行性综合 78/100**：常规"加指标、加数据源、加 API、加回测目标"属于低到中等成本；"改图表绘制、加复杂实盘/多标的策略、加新 UI 面板"成本中等偏高，需要补黄金截图/行为测试。

---

## 5. 优先改进建议（按投入产出排序）

| 优先级 | 建议 | 预期收益 |
|---:|---|---|
| P1 | 继续拆 `chart.py`（绘制/布局/回放）与 `studio.py`（`FactorStudioDialog` 状态机）为 mixin/子模块 | 最大文件降至 5k 左右，可维护性 +4~6 |
| P1 | 统一内部后端错误契约：定义 `StrategyResult`/错误适配，让 `optimization/portfolio/replay` 采用同一模式 | 接口一致性 +4~5，新增后端模块成本下降 |
| P2 | 为 43 个模块补 `__all__`，为公共 API 补 docstring（至少公开入口） | 边界显式，接口分 +3~4 |
| P2 | 收敛重复 helper：`_to_float/_num/_fmt_time/_dialog_geometry` 等集中到 `utils`/`contracts` | 减少行为漂移与重复修复 |
| P2 | 逐步消除 6 组循环依赖（延迟导入改接口注入/回调） | 依赖分 +2~3 |
| P3 | 引入 `pytest-cov` 行覆盖率与 UI 黄金截图回归 | 维护难度进一步下降，回归更可信 |
| P3 | 把 `theme`/`widgets` 变更纳入可视化回归清单 | 降低 35 个依赖模块的改动风险 |

---

## 6. 评估方法与限制

1. **静态指标**：用 Python `ast` 扫描 131 个模块，统计模块/类/函数、参数标注、docstring、`__all__`、函数长度、重名、导入边与强连通分量（Tarjan）。
2. **接口证据**：人工核对 `api/server.py`（49 路由）、`native/bridge.py`（73 方法）、`services/strategy_service.py`、`contracts/strategy.py`、`backtest/{optimization,portfolio,replay}.py`。
3. **测试证据**：解耦后全量 `pytest -q` = 1,276 passed / 155.06s；shell T1–T26 = 915/915；新增 15 个拆分测试文件、293 项。
4. **限制**：
   - 未安装 `coverage`/`pytest-cov`，未测行覆盖率；"97/131 模块被测试源码直接引用"只是静态近似。
   - 无 git 仓库，无法做提交级 churn/历史缺陷分析。
   - 评分为**基于客观指标的工程 rubric 估算**，不是统计保证；不同团队经验会带来 ±5 分主观差异。
   - UI 验证为 offscreen/shell 自动化，未做真实多显示器人工验收。

> 结论：**接口对外统一性良好（78/100），可维护性 72/100，维护更新难度 28/100，新功能可行性 78/100。** 当前代码已具备持续迭代基础；下一步最值得投入的是继续拆 `chart.py`/`studio.py` 与统一内部后端错误契约。
