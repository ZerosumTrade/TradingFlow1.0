# v5.3 全面代码审查记录（解耦前）

- 日期：2026-12-29
- 范围：策略工坊新功能、控制器/桥接/API、回测/寻优/组合/回放、AI 自动对照、Pine 子进程、Qt 策略实验室。
- 方法：静态只读审查 + 全量测试 + 性能基线；未修改 release、未打包。

## 规模与耦合

- `polaris/services/controller.py`：约 4219 行（策略功能集成前）。
- `polaris/native/studio.py`：约 8162 行。
- `polaris/native/chart.py`：约 8498 行。
- `polaris/services/ai_studio.py`：约 2196 行。
- `polaris/native/strategy_lab.py`：约 2025 行。
- 主要依赖环：`controller → ai_studio → controller.optimize_strategy/run_backtest`；`studio → strategy_lab → backtest_view` 私有函数；`studio → bridge.controller` 穿透门面。

## P0（已修）

1. **非回环 HTTP API 无鉴权**
   - 原问题：仅校验 Host/Origin，非回环绑定可被 LAN 客户端访问下单/撤单/风控/退出接口。
   - 修复：默认拒绝非回环绑定；显式远程模式必须 `allow_remote=true` 且配置 Bearer token；除 health 外所有 `/api/*` 强制鉴权；收紧 Host/Origin 白名单。
2. **Pine 子进程未认证 TCP + pickle**
   - 原问题：父进程 accept 后直接反序列化 pickle，本地竞态可形成 RCE 面。
   - 修复：一次性 capability token 握手，ACK 前绝不反序列化；token 不写日志；失败关闭并终止 worker。

## P1（已修）

1. AI 多轮对照 best 回退：改为与 incumbent 比较，全局最优单调；history 记录 round/global best。
2. AI 对照上下文不锁定：强制 symbols/timeframe/bars/source/range/risk 一致，proposal 越界拒绝。
3. 合成回放 UI 使用 sin 伪造价格：改为后端 normalized events / 同一 OHLCV 四笔规则，fills 绑定 event_index。
4. 回放仓位比例 100 倍单位错误：UI ratio 明确转百分比。
5. 真实事件不足静默合成：live/auto/provided 不足返回 `REPLAY_INSUFFICIENT_REAL_EVENTS`，合成仅显式请求。
6. Pine 单 pending 槽导致多指标卡住：改为 seq→request 映射、deferred 队列、乱序排空、逐请求超时与失败回退。
7. 参数寻优保留所有完整 result：最多保留 top5 完整结果，返回仅 best/forward best，轻量 trials 全量保留。
8. UI 主线程大表/重计算：本轮先限制表格与结果规模；studio bootstrap 全量异步化列入后续，不在本轮高风险重写。

## P2（已修或明确边界）

- 前向零基准误报 robust：改为 `robust=null / robustness_defined=false`，保留绝对退化。
- orderflow 溢出静默变 0：返回 `NUMERIC_OVERFLOW`。
- 组合 UI 重复腿/过期保存：添加去重，payload/result SHA256 绑定，变更要求重跑。
- `save_result` 类型不严格：严格 bool；事件上限明确错误。
- AI auto scheme_id 注入不一致：复用统一 resolver。
- 重复 search_space 校验：了解耦阶段抽取 `native/strategy_search.py` 与 `contracts/strategy.py`。
- 跨视图私有 AI helper 导入：了解耦阶段抽取 `native/ai_errors.py`。

## 性能基线（解耦前）

详见 `baseline.md` / `baseline.json`：

- pytest：原始 `-q` 被补丁快照中的同名测试收集冲突阻断；`--import-mode=importlib` 为 1016 passed / 2 failed（AI ID 测试隔离问题，已修）。新增 `pytest.ini` 后普通收集为 798 项。
- K 线缓存 246,654 bars：full load 578.90ms P50；tail(1500) 5.48ms P50；live load/save 4.80/13.45ms。
- 回测 P50：600/1500/5000 bars 单标的 64.8/146.3/483.2ms；3 标的 152.1/357.2/1147.2ms。
- 参数寻优 12 组合：1.747s P50，约 6.87 trials/s。
- 组合 3 腿×1500 bars：451.27ms P50。
- 逐笔回放 10000 events：210.01ms P50，约 47,616 events/s。
- Qt offscreen 1518 bars + SMC：full paint 17.67ms P50 / 25.65ms P95；hover 2.35ms；pan 2.91ms。

## 解耦原则

1. 新功能先保存独立补丁快照：`patches/strategy-lab-v5.3/`。
2. 先修正确性与安全，再抽模块；不回退金融成交/风控语义。
3. 每轮保持 public API / objectName / signal 兼容。
4. 解耦后用同一性能脚本复测并输出对照报告。
