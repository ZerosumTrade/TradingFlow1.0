# v5.3 解耦前性能基线

- 测量开始：`2026-12-29T00:08:28.047129+08:00`
- 测量结束：`2026-12-29T00:12:25+0800`
- 基准脚本执行：`2026-12-29T00:09:54+0800` — `2026-12-29T00:11:26+0800`
- 仓库：`E:\Workcore\polaris-quant`（无 `.git`，不能绑定 commit）
- 约束：未改源码、未打包、未启动可见桌面程序；Qt 使用 offscreen + `show=False`。

## 环境

- OS：`Windows-10-10.0.26100-SP0`
- Python：`3.9.0 (tags/v3.9.0:9cf6752, Oct  5 2020, 15:34:40) [MSC v.1927 64 bit (AMD64)]`
- 解释器：`E:\Workcore\polaris-quant\.venv\Scripts\python.exe`
- CPU 标识：`AMD64 Family 23 Model 96 Stepping 1, AuthenticAMD`；逻辑处理器：`16`
- 依赖：pytest 8.3.4 / PySide6 6.8.3 / numpy 2.0.2 / websockets 13.1 / Pillow 11.0.0
- 数据：`release/PolarisQuant-portable/data/klines_cache/okx/BTC-USDT-SWAP/15m.csv, copied read-only into TemporaryDirectory for writes`
- 说明：CPU identifier and logical processor count from environment. WMI/CIM hardware inventory denied by sandbox; GPU model and physical RAM unavailable.

## 命令

```powershell
# pytest_requested
QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m pytest -q
# pytest_actual_plain
QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m pytest -q --junitxml=reports/v5.3-decoupling/baseline-pytest.xml
# pytest_importlib_workaround
QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m pytest -q --import-mode=importlib --junitxml=reports/v5.3-decoupling/baseline-pytest-importlib.xml
# benchmark
QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe reports/v5.3-decoupling/baseline_bench.py
```

Qt 参考：`.tools/native/lead/_probe_v521.py` 仅阅读；探针复制其 full paint / hover / pan 方法到报告目录，未修改原文件。

## 1. pytest 全量

### 原始 `pytest -q`（带 JUnit 输出参数）

- 退出码：**2**；收集错误：**7**；tests=0；PowerShell 墙钟 **3.477s**
- 汇总：`7 errors in 2.88s`
- 原因：`tests/` 与 `patches/strategy-lab-v5.3/files/tests/` 中存在同名测试模块，默认 prepend 导入模式触发 import file mismatch。
- 证据：`baseline-pytest.log` / `baseline-pytest.xml`

### 不修改文件的全量重测：`--import-mode=importlib`

- 退出码：**1**；PowerShell 墙钟 **168.467s**；totals：`{'tests': 1018.0, 'errors': 0.0, 'failures': 2.0, 'skipped': 0.0, 'time': 167.421}`
- 汇总：`2 failed, 1016 passed in 167.48s (0:02:47)`
- 失败明细：
  - `tests/test_ai_studio.py::test_generate_indicator_success_parsing_fences_id_uniqueness_and_prompt`
  - `tests/test_ai_studio.py::test_generate_factor_success_real_mock_and_engine_usable`
- 两个失败均表现为自动生成 ID 后缀为 `_3` 而测试期望 `_2`；未修改测试或源码。
- 证据：`baseline-pytest-importlib.log` / `baseline-pytest-importlib.xml`

> 原始命令失败也属于解耦前基线事实；importlib 结果作为补充可运行性证据，不替代原始命令记录。

## 2. 关键模块 import

每个模块在全新子进程中测量，3 次；仅计时 `import` 语句。

| 模块 | P50 | P95 | min | max |
|---|---:|---:|---:|---:|
| `polaris.services.controller` | 0.166425s | 0.168268s | 0.164508s | 0.168473s |
| `polaris.backtest.engine` | 0.030482s | 0.034858s | 0.029269s | 0.035345s |
| `polaris.native.studio` | 0.321145s | 0.329527s | 0.313110s | 0.330458s |
| `polaris.native.strategy_lab` | 0.291060s | 0.292228s | 0.286238s | 0.292358s |
| `polaris.services.ai_studio` | 0.172021s | 0.172489s | 0.168442s | 0.172541s |

## 3. K 线缓存

release 15m CSV：**246,654 bars / 13,278,719 bytes**；只读复制 CSV/meta 到 temp，每项 5 次。
源 CSV SHA-256：`086058fd96917243a00ed812751b6ebdb238419c4f693267019a19d46afc442e`

| 操作 | P50 | P95 | min | max |
|---|---:|---:|---:|---:|
| full load | 578.900ms | 614.542ms | 574.934ms | 615.026ms |
| tail(1500) | 5.481ms | 6.187ms | 5.198ms | 6.283ms |
| live load (1500) | 4.803ms | 5.075ms | 4.248ms | 5.098ms |
| live save (1500) | 13.446ms | 13.931ms | 12.471ms | 14.007ms |
| full+live view | 1333.451ms | 1393.634ms | 1302.350ms | 1405.519ms |

store stats：`{"loads": 10, "hits": 10, "misses": 0, "corrupt": 0, "saves": 0, "migrations": 0, "tail_reads": 5, "hits_tail": 5, "live_loads": 10, "live_hits": 10, "live_misses": 0, "live_saves": 5, "csv_loads": 10, "json_loads": 0}`

## 4. 回测

synthetic 确定性 OHLCV；preloaded 输入；每个规模 3 次计时 + 1 次 tracemalloc。

| bars | symbols | duration P50 | duration P95 | tracemalloc peak | process peak RSS* | trades |
|---:|---:|---:|---:|---:|---:|---:|
| 600 | 1 | 0.064767s | 0.065963s | 0.666 MiB | 33.9 MiB | 3 |
| 600 | 3 | 0.152060s | 0.153319s | 1.413 MiB | 36.0 MiB | 5 |
| 1500 | 1 | 0.146269s | 0.146874s | 1.664 MiB | 36.9 MiB | 3 |
| 1500 | 3 | 0.357219s | 0.357337s | 3.547 MiB | 41.9 MiB | 3 |
| 5000 | 1 | 0.483189s | 0.496510s | 5.193 MiB | 47.5 MiB | 3 |
| 5000 | 3 | 1.147180s | 1.153522s | 11.164 MiB | 62.6 MiB | 18 |

* process peak RSS 是进程生命周期高水位，非每个 case 的独立峰值。

## 5. 参数寻优

1 参数 × 12 组合，1500 bars，1 symbol，3 次。实际 trials：`[12, 12, 12]`

- duration：n=3, P50=1.747, P95=1.760, min=1.736, max=1.762
- trials/s：P50 **6.867**，P95 **6.909**；samples=`[6.913685346311402, 6.867415333210147, 6.811724612872656]`

## 6. 组合回测与逐笔回放

| 场景 | 规模 | duration P50 | duration P95 | 原始 samples (s) |
|---|---|---:|---:|---|
| 组合回测 | 3 legs × 1500 bars, trades=0 | 0.451271s | 0.453612s | `[0.4538726000000004, 0.44939580000000134, 0.45127079999999964]` |
| 逐笔回放 | 10000 events / 2000 bars, trades=0 | 0.210015s | 0.211612s | `[0.2117892000000019, 0.20950269999999804, 0.21001469999999856]` |

逐笔吞吐：n=3, P50=47615.715 events/s, P95=47720.445 events/s, min=47216.761 events/s, max=47732.082 events/s

## 7. Qt chart (offscreen)

- 环境：`offscreen`，visible=False，window=[1536, 864]，chart=[970, 485]
- 数据：release 真实 **1518 bars + SMC**，SMC labels=195；show_boll=true，sub_indicator=atr。

| 操作 | P50 (ms) | P95 (ms) | min (ms) | max (ms) | n |
|---|---:|---:|---:|---:|---:|
| full paint (cache invalidated) | 17.670 | 25.647 | 16.713 | 29.287 | 8 |
| hover overlay | 2.351 | 3.154 | 2.070 | 3.366 | 8 |
| pan event + paint | 2.906 | 3.750 | 2.581 | 3.956 | 12 |

pan 后 right_offset=20.57142857142857，dragging=False。

说明：`QWidget.grab()` 触发同步绘制；pan 包含 QMouseEvent 分发、事件处理与 grab。offscreen 渲染不等于真实 GPU 合成/呈现帧时间。

### 探针执行说明

首次组合运行中 cache 探针把文件复制到了临时根目录而非 `klines_cache/<source>/<symbol>/`，导致 `full load returned None`；这是探针路径错误，不是源码缓存失败。已修正报告目录内的探针并单独重测 cache，同时在修复 Windows 进程峰值读取后重测 backtests。最终 `baseline-metrics.json` 与 `baseline.json` 采用修正后的结果；首次运行日志保留为 `baseline-bench.log` / `baseline-bench-utf8.log`。

## 结论

- Plain `pytest -q` cannot collect: 7 duplicate-module import mismatches between `tests/` and `patches/strategy-lab-v5.3/files/tests/`; no source or cache files were modified to mask this baseline condition.
- With `--import-mode=importlib`, full suite collected 1018 tests in 167.421s pytest-reported time: 2 failed, 1016 passed. Failures are AI Studio ID-uniqueness assertions (expected suffix `_2`, actual `_3`); retained as pre-change baseline failures.
- CSV cache: full load 578.90ms P50 vs tail(1500) 5.48ms P50 (105.6x), 246,654 bars; live load/save 4.80/13.45ms P50. full+live merge view 1.333s P50.
- Backtest P50 single-symbol 0.0648–0.4832s for 600–5000 bars; 3-symbol 0.1521–1.1472s.
- Qt offscreen chart (1518 bars + SMC): full paint 17.67ms P50/25.65ms P95; hover 2.35ms P50; pan event+paint 2.91ms P50.
- No source files were edited, no artifacts were packaged, and no visible desktop application was launched. Temporary cache/harness data were removed or confined to scratch locations; only reports/v5.3-decoupling/baseline* files were intentionally produced.

## 证据文件

- `baseline.json`：环境、命令、pytest 汇总、全部原始指标、P50/P95、结论。
- `baseline-metrics.json`：探针原始返回值、逐次 samples、错误 traceback。
- `baseline_bench.py`：可复现测量脚本（仅报告目录）。
- `baseline_report.py`：报告生成脚本。
- `baseline-pytest*.log/.xml`：pytest 原始日志与 JUnit。

## 方法学与限制

Wall-clock perf_counter; P50/P95 use linear interpolation over observed samples. tracemalloc covers Python allocations only, not native/Qt allocations. Process peak RSS via Windows GetProcessMemoryInfo is cumulative process high-water mark. Measurements are single-machine observations, not statistical guarantees.

Qt 探针在隐藏窗口中运行；某些布局/绘制路径可能与真实可见窗口不同。合成回测不代表真实收益，仅用于计算性能比较。所有数值应在相同机器/电源/后台负载条件下复测。
