# -*- coding: utf-8 -*-
"""Assemble baseline.json / baseline.md from measured raw evidence (report-only)."""
import json
import os
import platform
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "reports/v5.3-decoupling"
metrics = json.loads((OUT / "baseline-metrics.json").read_text(encoding="utf-8"))


def read_log(name):
    raw = (OUT / name).read_bytes()
    return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", errors="replace")


def junit(name):
    path = OUT / name
    if not path.exists(): return {"xml": name, "status": "missing"}
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
    result = {"xml": name, "suites": [{k: s.get(k) for k in ("tests", "errors", "failures", "skipped", "time", "timestamp")} for s in suites]}
    totals = {k: sum(float(s.get(k, 0) or 0) for s in suites) for k in ("tests", "errors", "failures", "skipped", "time")}
    result["totals"] = totals
    log_name = name.replace(".xml", ".log")
    text = read_log(log_name)
    result["summary_line"] = next((line.strip() for line in reversed(text.splitlines()) if line.strip() and not line.startswith("generated xml")), "")
    result["log"] = log_name
    return result


env = {
    "repository": str(ROOT),
    "git_commit": None,
    "git_note": "No .git directory present; baseline cannot bind to a commit hash.",
    "os": platform.platform(),
    "python": sys.version,
    "executable": sys.executable,
    "processor_identifier": os.environ.get("PROCESSOR_IDENTIFIER"),
    "logical_processors": int(os.environ.get("NUMBER_OF_PROCESSORS", "0")),
    "qt_qpa_platform": "offscreen",
    "dependencies": {"pytest": "8.3.4", "PySide6": "6.8.3", "numpy": "2.0.2", "websockets": "13.1", "Pillow": "11.0.0"},
    "hardware_note": "CPU identifier and logical processor count from environment. WMI/CIM hardware inventory denied by sandbox; GPU model and physical RAM unavailable.",
    "data_source": "release/PolarisQuant-portable/data/klines_cache/okx/BTC-USDT-SWAP/15m.csv, copied read-only into TemporaryDirectory for writes",
    "measurement_note": "Wall-clock perf_counter; P50/P95 use linear interpolation over observed samples. tracemalloc covers Python allocations only, not native/Qt allocations. Process peak RSS via Windows GetProcessMemoryInfo is cumulative process high-water mark. Measurements are single-machine observations, not statistical guarantees.",
}
commands = {
    "pytest_requested": "QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m pytest -q",
    "pytest_actual_plain": "QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m pytest -q --junitxml=reports/v5.3-decoupling/baseline-pytest.xml",
    "pytest_importlib_workaround": "QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m pytest -q --import-mode=importlib --junitxml=reports/v5.3-decoupling/baseline-pytest-importlib.xml",
    "benchmark": "QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe reports/v5.3-decoupling/baseline_bench.py",
    "qt_reference": ".tools/native/lead/_probe_v521.py (read only; benchmark adapts its full-paint/hover/pan sequence)",
}
pytest = {"plain": {**junit("baseline-pytest.xml"), "exit_code": 2, "powershell_wall_seconds": 3.4771885}, "importlib": {**junit("baseline-pytest-importlib.xml"), "exit_code": 1, "powershell_wall_seconds": 168.4674128, "failed_tests": ["tests/test_ai_studio.py::test_generate_indicator_success_parsing_fences_id_uniqueness_and_prompt", "tests/test_ai_studio.py::test_generate_factor_success_real_mock_and_engine_usable"]}}

items = metrics["items"]
conclusions = []
if pytest["plain"]["totals"]["errors"]:
    conclusions.append(f"Plain `pytest -q` cannot collect: {int(pytest['plain']['totals']['errors'])} duplicate-module import mismatches between `tests/` and `patches/strategy-lab-v5.3/files/tests/`; no source or cache files were modified to mask this baseline condition.")
if pytest["importlib"].get("totals", {}).get("tests"):
    conclusions.append(f"With `--import-mode=importlib`, full suite collected {int(pytest['importlib']['totals']['tests'])} tests in {pytest['importlib']['totals']['time']:.3f}s pytest-reported time: {int(pytest['importlib']['totals']['failures'])} failed, {int(pytest['importlib']['totals']['tests'])-int(pytest['importlib']['totals']['failures'])-int(pytest['importlib']['totals']['errors'])-int(pytest['importlib']['totals']['skipped'])} passed. Failures are AI Studio ID-uniqueness assertions (expected suffix `_2`, actual `_3`); retained as pre-change baseline failures.")
if items.get("cache", {}).get("status") == "ok":
    c = items["cache"]
    conclusions.append(f"CSV cache: full load {c['full_load']['p50']*1000:.2f}ms P50 vs tail(1500) {c['tail_1500']['p50']*1000:.2f}ms P50 ({c['full_load']['p50']/max(c['tail_1500']['p50'],1e-12):.1f}x), {c['bars']:,} bars; live load/save {c['live_load_1500']['p50']*1000:.2f}/{c['live_save_1500']['p50']*1000:.2f}ms P50. full+live merge view {c['full_live_view']['p50']:.3f}s P50.")
if items.get("backtests", {}).get("status") == "ok":
    cases = items["backtests"]["cases"]
    one = [v["duration"]["p50"] for k, v in cases.items() if k.endswith("_1_symbols")]
    three = [v["duration"]["p50"] for k, v in cases.items() if k.endswith("_3_symbols")]
    conclusions.append(f"Backtest P50 single-symbol {min(one):.4f}–{max(one):.4f}s for 600–5000 bars; 3-symbol {min(three):.4f}–{max(three):.4f}s.")
if items.get("qt", {}).get("status") == "ok":
    q = items["qt"]
    conclusions.append(f"Qt offscreen chart (1518 bars + SMC): full paint {q['full_paint_ms']['p50']:.2f}ms P50/{q['full_paint_ms']['p95']:.2f}ms P95; hover {q['hover_ms']['p50']:.2f}ms P50; pan event+paint {q['pan_event_paint_ms']['p50']:.2f}ms P50.")
conclusions.append("No source files were edited, no artifacts were packaged, and no visible desktop application was launched. Temporary cache/harness data were removed or confined to scratch locations; only reports/v5.3-decoupling/baseline* files were intentionally produced.")
for name, item in items.items():
    if item["status"] != "ok": conclusions.append(f"{name}: skipped/failed — {item.get('error')}; see raw traceback in baseline-metrics.json.")

generated_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
started_at = pytest["plain"]["suites"][0]["timestamp"]
report = {"schema_version": 1, "title": "v5.3 decoupling pre-change performance baseline", "started_at": started_at, "finished_at": generated_at, "benchmark_started_at": metrics["started_at"], "benchmark_finished_at": metrics.get("finished_at"), "report_generated_at": generated_at, "environment": env, "commands": commands, "pytest": pytest, "metrics": items, "conclusions": conclusions, "raw_metrics_file": "baseline-metrics.json", "methodology": env["measurement_note"]}
(OUT / "baseline.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def fmt_seconds(x): return f"{x:.6f}s"
def fmt_ms(x): return f"{x*1000:.3f}ms"
def fmt_summary(s, scale=1.0, unit=""):
    return f"n={s['count']}, P50={s['p50']*scale:.3f}{unit}, P95={s['p95']*scale:.3f}{unit}, min={s['min']*scale:.3f}{unit}, max={s['max']*scale:.3f}{unit}"


def percentile(values, p):
    vals = sorted(values); pos = (len(vals) - 1) * p; lo = int(pos); hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)

lines = ["# v5.3 解耦前性能基线", "", f"- 测量开始：`{started_at}`", f"- 测量结束：`{generated_at}`", f"- 基准脚本执行：`{metrics['started_at']}` — `{metrics.get('finished_at')}`", f"- 仓库：`{ROOT}`（无 `.git`，不能绑定 commit）", "- 约束：未改源码、未打包、未启动可见桌面程序；Qt 使用 offscreen + `show=False`。", "", "## 环境", "", f"- OS：`{env['os']}`", f"- Python：`{sys.version.splitlines()[0]}`", f"- 解释器：`{sys.executable}`", f"- CPU 标识：`{env['processor_identifier']}`；逻辑处理器：`{env['logical_processors']}`", "- 依赖：pytest 8.3.4 / PySide6 6.8.3 / numpy 2.0.2 / websockets 13.1 / Pillow 11.0.0", f"- 数据：`{env['data_source']}`", f"- 说明：{env['hardware_note']}", "", "## 命令", "", "```powershell"]
for key, cmd in commands.items():
    if key != "qt_reference": lines.append(f"# {key}\n{cmd}")
lines += ["```", "", "Qt 参考：`.tools/native/lead/_probe_v521.py` 仅阅读；探针复制其 full paint / hover / pan 方法到报告目录，未修改原文件。", "", "## 1. pytest 全量", ""]
p = pytest["plain"]; q = pytest["importlib"]
lines += [f"### 原始 `pytest -q`（带 JUnit 输出参数）", "", f"- 退出码：**2**；收集错误：**{int(p['totals']['errors'])}**；tests=0；PowerShell 墙钟 **{p['powershell_wall_seconds']:.3f}s**", f"- 汇总：`{p['summary_line']}`", "- 原因：`tests/` 与 `patches/strategy-lab-v5.3/files/tests/` 中存在同名测试模块，默认 prepend 导入模式触发 import file mismatch。", f"- 证据：`{p['log']}` / `{p['xml']}`", "", "### 不修改文件的全量重测：`--import-mode=importlib`", "", f"- 退出码：**{q['exit_code']}**；PowerShell 墙钟 **{q['powershell_wall_seconds']:.3f}s**；totals：`{q.get('totals')}`", f"- 汇总：`{q.get('summary_line')}`", "- 失败明细：", *[f"  - `{name}`" for name in q["failed_tests"]], "- 两个失败均表现为自动生成 ID 后缀为 `_3` 而测试期望 `_2`；未修改测试或源码。", f"- 证据：`{q.get('log')}` / `{q.get('xml')}`", "", "> 原始命令失败也属于解耦前基线事实；importlib 结果作为补充可运行性证据，不替代原始命令记录。", "", "## 2. 关键模块 import", "", "每个模块在全新子进程中测量，3 次；仅计时 `import` 语句。", "", "| 模块 | P50 | P95 | min | max |", "|---|---:|---:|---:|---:|"]
im = items.get("imports", {})
if im.get("status") == "ok":
    for mod, s in im["modules"].items(): lines.append(f"| `{mod}` | {fmt_seconds(s['p50'])} | {fmt_seconds(s['p95'])} | {fmt_seconds(s['min'])} | {fmt_seconds(s['max'])} |")
else: lines.append(f"| SKIPPED/ERROR | {im.get('error')} | | | |")
lines += ["", "## 3. K 线缓存", ""]
c = items.get("cache", {})
if c.get("status") == "ok":
    lines += [f"release 15m CSV：**{c['bars']:,} bars / {c['csv_bytes']:,} bytes**；只读复制 CSV/meta 到 temp，每项 5 次。", f"源 CSV SHA-256：`{c['sha256_source_csv']}`", "", "| 操作 | P50 | P95 | min | max |", "|---|---:|---:|---:|---:|"]
    for key, label in (("full_load", "full load"), ("tail_1500", "tail(1500)"), ("live_load_1500", "live load (1500)"), ("live_save_1500", "live save (1500)"), ("full_live_view", "full+live view")):
        s = c[key]; lines.append(f"| {label} | {fmt_ms(s['p50'])} | {fmt_ms(s['p95'])} | {fmt_ms(s['min'])} | {fmt_ms(s['max'])} |")
    lines += ["", f"store stats：`{json.dumps(c['stats'], ensure_ascii=False)}`"]
else: lines.append(f"跳过：`{c.get('error')}`")
lines += ["", "## 4. 回测", "", "synthetic 确定性 OHLCV；preloaded 输入；每个规模 3 次计时 + 1 次 tracemalloc。", "", "| bars | symbols | duration P50 | duration P95 | tracemalloc peak | process peak RSS* | trades |", "|---:|---:|---:|---:|---:|---:|---:|"]
b = items.get("backtests", {})
if b.get("status") == "ok":
    for name, v in b["cases"].items():
        n, syms = name.split("_bars_"); d = v["duration"]; m = v["memory"]
        lines.append(f"| {n} | {syms.split('_')[0]} | {fmt_seconds(d['p50'])} | {fmt_seconds(d['p95'])} | {m['tracemalloc_peak_bytes']/1048576:.3f} MiB | {m['process_peak_rss_bytes']/1048576:.1f} MiB | {v['trade_count']} |")
else: lines.append(f"跳过：`{b.get('error')}`")
lines += ["", "* process peak RSS 是进程生命周期高水位，非每个 case 的独立峰值。", "", "## 5. 参数寻优", ""]
o = items.get("optimization", {})
if o.get("status") == "ok":
    lines += [f"1 参数 × 12 组合，1500 bars，1 symbol，3 次。实际 trials：`{o['actual_trials']}`", "", f"- duration：{fmt_summary(o['duration'])}", f"- trials/s：P50 **{percentile(o['trials_per_second'], .5):.3f}**，P95 **{percentile(o['trials_per_second'], .95):.3f}**；samples=`{o['trials_per_second']}`"]
else: lines.append(f"跳过：`{o.get('error')}`")
lines += ["", "## 6. 组合回测与逐笔回放", "", "| 场景 | 规模 | duration P50 | duration P95 | 原始 samples (s) |", "|---|---|---:|---:|---|"]
for name, label, scale in (("portfolio", "组合回测", 1), ("replay", "逐笔回放", 1)):
    v = items.get(name, {})
    if v.get("status") == "ok":
        s = v["duration"]
        if name == "portfolio": count = f"3 legs × 1500 bars, trades={v['trade_count']}"
        else: count = f"{v['input_events']} events / {v['aggregated_bars']} bars, trades={v['trade_count']}"
        lines.append(f"| {label} | {count} | {fmt_seconds(s['p50'])} | {fmt_seconds(s['p95'])} | `{v['duration']['samples']}` |")
    else: lines.append(f"| {label} | 跳过：`{v.get('error')}` | | | |")
if items.get("replay", {}).get("status") == "ok":
    lines += ["", f"逐笔吞吐：{fmt_summary(items['replay']['events_per_second'], 1, ' events/s')}"]
qt = items.get("qt", {})
lines += ["", "## 7. Qt chart (offscreen)", ""]
if qt.get("status") == "ok":
    lines += [f"- 环境：`{qt['qpa']}`，visible={qt['window_visible']}，window={qt['window_size']}，chart={qt['chart_size']}", f"- 数据：release 真实 **{qt['bars']} bars + SMC**，SMC labels={qt['smc_labels']}；show_boll=true，sub_indicator=atr。", "", "| 操作 | P50 (ms) | P95 (ms) | min (ms) | max (ms) | n |", "|---|---:|---:|---:|---:|---:|"]
    for key, label in (("full_paint_ms", "full paint (cache invalidated)"), ("hover_ms", "hover overlay"), ("pan_event_paint_ms", "pan event + paint")):
        s = qt[key]; lines.append(f"| {label} | {s['p50']:.3f} | {s['p95']:.3f} | {s['min']:.3f} | {s['max']:.3f} | {s['count']} |")
    lines += ["", f"pan 后 right_offset={qt['right_offset']}，dragging={qt['dragging']}。", "", "说明：`QWidget.grab()` 触发同步绘制；pan 包含 QMouseEvent 分发、事件处理与 grab。offscreen 渲染不等于真实 GPU 合成/呈现帧时间。"]
else: lines.append(f"跳过/失败：`{qt.get('error')}`；完整 traceback 见 `baseline-metrics.json`。")
lines += ["", "### 探针执行说明", "", "首次组合运行中 cache 探针把文件复制到了临时根目录而非 `klines_cache/<source>/<symbol>/`，导致 `full load returned None`；这是探针路径错误，不是源码缓存失败。已修正报告目录内的探针并单独重测 cache，同时在修复 Windows 进程峰值读取后重测 backtests。最终 `baseline-metrics.json` 与 `baseline.json` 采用修正后的结果；首次运行日志保留为 `baseline-bench.log` / `baseline-bench-utf8.log`。", "", "## 结论", ""]
for x in conclusions: lines.append(f"- {x}")
lines += ["", "## 证据文件", "", "- `baseline.json`：环境、命令、pytest 汇总、全部原始指标、P50/P95、结论。", "- `baseline-metrics.json`：探针原始返回值、逐次 samples、错误 traceback。", "- `baseline_bench.py`：可复现测量脚本（仅报告目录）。", "- `baseline_report.py`：报告生成脚本。", "- `baseline-pytest*.log/.xml`：pytest 原始日志与 JUnit。", "", "## 方法学与限制", "", env["measurement_note"], "", "Qt 探针在隐藏窗口中运行；某些布局/绘制路径可能与真实可见窗口不同。合成回测不代表真实收益，仅用于计算性能比较。所有数值应在相同机器/电源/后台负载条件下复测。"]
(OUT / "baseline.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(json.dumps({"baseline_json": str(OUT / "baseline.json"), "baseline_md": str(OUT / "baseline.md"), "conclusions": conclusions}, ensure_ascii=False, indent=2))
