# TradingFlow V5.5 更新总结

- 日期：2026-12-29
- 状态：代码、测试、解耦/文档与截图完成；未打包，最终打包等待指令。
- 产品：TradingFlow（Python 包 `tradingflow`，AppId/EXE 同名）
- 版本：产品版本 1.0.0，发行迭代 v5.5

## 1. 全工程重命名

- `Polaris Quant / polaris / POLARIS` → `TradingFlow / tradingflow / TRADINGFLOW`。
- Python 包、导入、AppId、EXE、配置目录、构建脚本、Inno/PyInstaller 配置、文档全部更新。
- 默认安装数据目录：`%LOCALAPPDATA%\\TradingFlow`。
- 兼容回退：`POLARIS_DATA_DIR`、`POLARIS_PORTABLE`、旧 `%LOCALAPPDATA%\\PolarisQuant`（新目录不存在时）。
- 源码工作区文件夹仍为 `polaris-quant`，仅影响本机路径，不影响产品/包命名。

## 2. Pine V5.5

- 新增 `pine_stdlib.py`：273 项覆盖清单（full 117 / partial 117 / unsupported 39）；不支持项明确报错。
- 新增 `pine_strategy.py`：`strategy()`、entry/order/close/exit/cancel、下一根 bar 撮合、佣金/滑点、pyramiding/default_qty、部分平仓、权益/交易/订单/指标、RiskManager。
- `request.security`：多 symbol、HTF/LTF、lookahead/gaps、动态 input、tuple/map、数组动态下标、函数 return。
- 复杂脚本兼容增强；保持现有 SMC/指标/绘图测试通过。
- 边界：不是 TradingView 全量 Pine；月周期/UTC 边界、TA seed/pivot、intrabar、多标的保证金等仍有差异。
- 完整清单：[pine-compatibility.md](<E:/Workcore/polaris-quant/reports/v5.5/pine-compatibility.md>)

## 3. K 线绘图与多图

- 趋势线、水平线、矩形、椭圆、斐波那契、文本框、橡皮擦、删除、选择。
- 拖拽创建、选中移动、端点缩放、Delete/Backspace、Esc、双击文本编辑。
- JSON 持久化；颜色/线宽/透明度/填充/线型；用户模板 + 4 个内置模板。
- 多品种叠加：归一化涨跌幅或独立价格轴、图例、开关、删除、共享时间轴。
- 1/2/4 图网格；独立 symbol/timeframe；时间范围、十字光标、指标同步；detach 跨屏窗口。
- DPR 物理像素清晰度保留；绘图交互走动态覆盖层，不逐帧重建底图。

## 4. UI 响应式与品牌

- 标的列表默认宽度 258 → **220**，有效下限 200–204；可拖动恢复。
- 覆盖 1366×768、1536×864、1920×1080、1180×720 与 DPR 1.0/1.25/1.5。
- 下单票纵向滚动；Dock/回测/策略工坊/实验室/设置/风控页横纵滚动与固定 footer。
- 新 Logo：黑底、白色原创上升 K 线趋势（细网格 + 5 根白 K + 上升箭头），不复制现有券商 Logo。
- 资源：`assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`。

## 5. 测试

- 全量 pytest：**964 passed / 135.63s，0 失败**。
- Pine 专项：199 passed。
- 绘图/网格/生命周期：132 passed。
- 响应式：69 passed。
- 原生 shell：**T1–T26 = 915/915，0 失败**（watchlist 220、strategy 已支持、网格 parent 关系等断言已更新）。

## 7. 截图

- `_v55_main_brand.png`：TradingFlow 主界面与新 Logo。
- `_v55_drawing_tools.png`：K 线绘图工具、斐波那契、文本框、区间与品种叠加。
- `_v55_grid4.png`：四图网格。
- `_v55_detached_chart.png`：跨屏独立图表窗口。
- `_v55_responsive_1366.png`：1366×768 响应式布局。

## 8. 图表画布增量优化

- 新增「量叠」：成交量叠加主图底部 22%，所有成交量柱统一 50% 不透明度。
- 独立成交量副图默认高度比例 0.22 → 0.18，价格区获得更多空间。
- 顶部标的/OHLC/MA 数据层可折叠；折叠后仅保留无背景黑色标的名与右侧同高圆角方形 +/- 开关。
- 折叠状态持久化到 `ui.chart.header_collapsed`；叠加开关持久化到 `ui.chart.volume_overlay`。
- 版本号保持 v5.5 不变。
- 回归：全量 pytest 969 passed；shell T1/T11/T14/T25 158/158。
- 截图：`_chart_volume_separate.png`、`_chart_volume_overlay.png`、`_chart_header_collapsed.png`、`_chart_volume_header_main.png`。

## 9. 左侧绘图工具栏与 F2 全屏

- 绘图悬浮窗改为 K 线左侧垂直工具栏，新增折叠按钮；折叠后在标的物文本左下方显示圆角展开键。
- 新增 F2 无边框全屏开关；旧配置缺少热键时自动回退 F2。
- 进入全屏后中央显示黑底白字提示「全屏模式使用F2热键打开或关闭」，背景 50% 不透明、文字 100%，1.5 秒自动关闭。
- 设置 → 图表新增「进入全屏模式时显示 F2 操作提醒」开关，并同步支持成交量叠加主图选项。
- 版本号保持 v5.5；更新已并入现有 CHANGELOG.md 与 docs/CHANGELOG.md。
- 截图：`_chart_left_toolbar.png`、`_chart_left_toolbar_collapsed.png`、`_chart_fullscreen_hint.png`、`_chart_fullscreen_setting.png`。

## 10. 全屏时间轴与 OHLC 绘图吸附

- 全屏模式下 ←/→ 平移 K 线时间轴，长按每 120ms 匀速移动一根；非全屏不响应方向键，也不弹全屏提醒。
- 进入全屏自动展开绘图工具栏，保持左侧锁定。
- 左侧工具栏新增「吸附」开关与开盘/收盘/最高/最低锚点选择。
- 新建、移动、缩放图形时按锚点吸附；图形 JSON 新增 `snap_anchor`。
- 画图后长按图形可重新选择锚点或关闭该图形吸附，并继续拖动。
- 吸附仅作用于绘图对象；图表本体不参与吸附。时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点。
- 截图：`_chart_snap_toolbar.png`、`_chart_snap_drawing.png`、`_chart_snap_anchor_menu.png`。

## 11. 全屏范围纠正：仅 K 线工作区

- 主程序窗口不再进入全屏；F2 只把 K 线工作区临时提升到独立无边框全屏窗口。
- 主窗口保持正常大小和标题栏；工作区原位置显示 F2 返回提示占位，退出后恢复原 splitter 索引与尺寸。
- F2、方向键长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开均仅作用于工作区全屏窗口。
- 新增 `tradingflow/native/chart_fullscreen.py`。
- 修复 reparent 后工作区保留旧几何的问题；全屏时图表画布实际放大铺满工作区窗口。
- 截图：`_chart_workspace_fullscreen_hint.png`、`_chart_workspace_fullscreen.png`、`_main_window_normal_after_workspace_fullscreen.png`。

## 6. 交付状态

- 未打包、未生成新的 TradingFlow 安装/便携产物。
- 旧 release 签名产物保持不变。
- 最终打包等待用户指令。

## 12. 源码解耦（第二轮）

- 16 个核心文件合计 62,979 → 37,575 行（-40.3%）；新增 34 个功能模块；`tradingflow/` Python 文件 97 → 131。
- 覆盖 chart、studio、pine_full、backtest_view、okx、controller、dialogs、main_window、order_panel、live/engine、studio_graph、strategy_lab、ai_indicator_dialog、pine_engine、ai_studio、dock_tabs。
- 原模块回导全部旧名字、`__all__` 不变；controller/main_window/live engine 使用 mixin 保持公共 API；`okx`/`ai_studio` 保留 monkeypatch 同步兼容。
- 修复既有 `_open_overlay_dialog` 的 `add`/`remove` 未定义名缺陷，叠加对话框可正常打开/添加/删除。
- 全量 pytest 1,276 passed / 155.06s，0 失败；新增 15 个拆分测试文件、293 项。
- 详情见 [decoupling-round2.md](<E:/Workcore/polaris-quant/reports/v5.5/decoupling-round2.md>)。
- 版本仍 v5.5，未打包；本轮未重新生成源码 ZIP。

## 13. 接口统一性与可维护性量化评估

- 接口统一性 78/100；可维护性 72/100；维护与更新难度 28/100（越低越容易）；后续新功能可行性 78/100。
- 详见 [maintainability-assessment.md](<E:/Workcore/polaris-quant/reports/v5.5/maintainability-assessment.md>)，原始指标见 `maintainability-metrics.json`。
