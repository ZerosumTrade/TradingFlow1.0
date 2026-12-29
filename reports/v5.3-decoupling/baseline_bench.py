"""Read-only pre-decoupling performance baseline. Writes only reports/v5.3-decoupling/baseline*."""
import argparse
import copy
import csv
import gc
import json
import math
import os
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "reports" / "v5.3-decoupling"
sys.path.insert(0, str(ROOT))
RESULTS = {"started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "root": str(ROOT), "python": sys.version, "executable": sys.executable, "platform": platform.platform(), "items": {}}
if "--only" in sys.argv and (OUT / "baseline-metrics.json").exists():
    previous = json.loads((OUT / "baseline-metrics.json").read_text(encoding="utf-8"))
    RESULTS["started_at"] = previous["started_at"]
    RESULTS["items"] = previous["items"]


def peak_rss_bytes():
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
    counters = Counters(); counters.cb = ctypes.sizeof(counters)
    ctypes.windll.kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    ctypes.windll.psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    handle = ctypes.windll.kernel32.GetCurrentProcess()
    if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        return int(counters.PeakWorkingSetSize)
    return None


def save():
    tmp = OUT / "baseline-metrics.json.tmp"
    tmp.write_text(json.dumps(RESULTS, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    tmp.replace(OUT / "baseline-metrics.json")


def pct(values, p):
    vals = sorted(values)
    if not vals:
        return None
    pos = (len(vals) - 1) * p
    lo = int(math.floor(pos)); hi = int(math.ceil(pos))
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def summary(values, peak_bytes=None):
    d = {"count": len(values), "min": min(values), "max": max(values), "mean": statistics.fmean(values), "p50": pct(values, .50), "p95": pct(values, .95), "samples": values}
    if peak_bytes is not None:
        d["tracemalloc_peak_bytes"] = peak_bytes
        d["process_peak_rss_bytes"] = peak_rss_bytes()
    return d


def run_item(name, fn):
    started = time.perf_counter()
    try:
        data = fn()
        RESULTS["items"][name] = {"status": "ok", **data, "wall_seconds": time.perf_counter() - started}
        print("OK", name, json.dumps(data, ensure_ascii=False, default=str)[:1200], flush=True)
    except Exception as exc:
        RESULTS["items"][name] = {"status": "error", "error": repr(exc), "traceback": traceback.format_exc(), "wall_seconds": time.perf_counter() - started}
        print("ERROR", name, repr(exc), flush=True)
    save()


def synthetic(n, symbol="BTC-USDT-SWAP", seed=42):
    rng = random.Random(seed)
    base = {"BTC-USDT-SWAP": 60000., "ETH-USDT-SWAP": 3000., "SOL-USDT-SWAP": 150.}[symbol]
    px = base; out = []; t = 1576476000000
    for i in range(n):
        o = px
        c = max(.01, o * math.exp(rng.gauss(0, .0012) + .00003 * math.sin(i / 40)))
        h = max(o, c) * (1 + abs(rng.gauss(0, .0005)))
        lo = min(o, c) * (1 - abs(rng.gauss(0, .0005)))
        out.append({"time": t + i * 300000, "open": o, "high": h, "low": lo, "close": c, "volume": rng.uniform(1, 100)})
        px = c
    return out


def measure_imports():
    modules = ["polaris.services.controller", "polaris.backtest.engine", "polaris.native.studio", "polaris.native.strategy_lab", "polaris.services.ai_studio"]
    result = {"modules": {}, "repeats": 3, "method": "fresh subprocess perf_counter around import only; no PySide6 QApplication"}
    code = "import sys,time,json;sys.path.insert(0,sys.argv[1]);t=time.perf_counter();__import__(sys.argv[2]);print(json.dumps({'seconds':time.perf_counter()-t}))"
    for mod in modules:
        vals = []
        for _ in range(3):
            cp = subprocess.run([sys.executable, "-c", code, str(ROOT), mod], cwd=str(ROOT), capture_output=True, text=True)
            if cp.returncode:
                raise RuntimeError(cp.stderr[-2000:])
            vals.append(json.loads(cp.stdout.strip().splitlines()[-1])["seconds"])
        result["modules"][mod] = summary(vals)
    return result


def measure_cache():
    from polaris.klines_cache import KlineCacheStore
    src = ROOT / "release/PolarisQuant-portable/data/klines_cache/okx/BTC-USDT-SWAP"
    with tempfile.TemporaryDirectory(prefix="polaris-baseline-cache-") as td:
        td = Path(td)
        cache_dir = td / "klines_cache/okx/BTC-USDT-SWAP"
        cache_dir.mkdir(parents=True)
        for suffix in ("15m.csv", "15m.meta.json", "15m.meta.bak.json"):
            shutil.copy2(src / suffix, cache_dir / suffix)
        store = KlineCacheStore(td, max_total_mb=1024)
        full_times = []; tail_times = []; live_load_times = []; live_save_times = []; full_live_times = []
        expected = None
        for i in range(5):
            gc.collect(); t = time.perf_counter(); full = store.load("okx", "BTC-USDT-SWAP", "15m"); full_times.append(time.perf_counter() - t)
            if full is None: raise RuntimeError("full load returned None")
            expected = full["bars"]
            gc.collect(); t = time.perf_counter(); tail = store.load_tail("okx", "BTC-USDT-SWAP", "15m", 1500); tail_times.append(time.perf_counter() - t)
            if len(tail["bars"]) != 1500 or tail["bars"] != expected[-1500:]: raise RuntimeError("tail mismatch")
            live = expected[-1500:]
            gc.collect(); t = time.perf_counter(); saved = store.save_live("okx", "BTC-USDT-SWAP", "15m", live, keep_bars=1500); live_save_times.append(time.perf_counter() - t)
            if saved is None: raise RuntimeError("live save failed")
            gc.collect(); t = time.perf_counter(); got = store.load_live("okx", "BTC-USDT-SWAP", "15m"); live_load_times.append(time.perf_counter() - t)
            if got["bars"] != live: raise RuntimeError("live mismatch")
            gc.collect(); t = time.perf_counter(); view = store.load_full_live_view("okx", "BTC-USDT-SWAP", "15m"); full_live_times.append(time.perf_counter() - t)
            if len(view["bars"]) != len(expected): raise RuntimeError("full+live mismatch")
        return {"source": str(src), "bars": len(expected), "csv_bytes": (src / "15m.csv").stat().st_size, "repeats": 5, "full_load": summary(full_times), "tail_1500": summary(tail_times), "live_load_1500": summary(live_load_times), "live_save_1500": summary(live_save_times), "full_live_view": summary(full_live_times), "stats": store.stats, "sha256_source_csv": __import__("hashlib").sha256((src / "15m.csv").read_bytes()).hexdigest()}


def make_engine(symbols):
    from polaris.backtest.engine import BacktestEngine
    from polaris.factors.engine import FactorEngine
    from polaris.indicators.service import IndicatorService
    indicators = IndicatorService(ROOT / "config/indicators.json")
    factors = FactorEngine(indicators)
    metas = [{"symbol": s, "reference_price": 100., "volatility": .001, "base_volume": 1000.} for s in symbols]
    return BacktestEngine(factor_engine=factors, backtest_config={"initial_balance": 100000., "fee_rate": .0005, "slippage_bps": 2., "position_size_pct": 25., "leverage": 5., "allow_reversal": True, "max_equity_points": 400}, symbols=metas, data_dir=None)


def load_scheme():
    scheme = json.loads((ROOT / "config/schemes/trend_momentum.json").read_text(encoding="utf-8"))
    scheme["symbols"] = ["BTC-USDT-SWAP"]
    scheme["timeframe"] = "5m"
    return scheme


def timed_backtest(engine, scheme, klines, n, symbols, use_trace=False):
    import tracemalloc
    loaded = {"klines": {s: klines[s] for s in symbols}, "timeframe": "5m", "source": "synthetic", "warnings": []}
    gc.collect()
    if use_trace: tracemalloc.start()
    t = time.perf_counter(); result = engine.run_preloaded(scheme, loaded, symbols=symbols, timeframe="5m"); elapsed = time.perf_counter() - t
    peak = tracemalloc.get_traced_memory()[1] if use_trace else None
    if use_trace: tracemalloc.stop()
    if not result.get("ok", True): raise RuntimeError(str(result)[:1000])
    return {"duration_seconds": elapsed, "tracemalloc_peak_bytes": peak, "process_peak_rss_bytes": peak_rss_bytes(), "symbols": len(symbols), "bars": n, "trade_count": len(result.get("trades") or []), "equity_points": len(result.get("equity_curve") or [])}


def measure_backtests():
    scheme = load_scheme(); all_data = {"BTC-USDT-SWAP": synthetic(5000), "ETH-USDT-SWAP": synthetic(5000, "ETH-USDT-SWAP", 43), "SOL-USDT-SWAP": synthetic(5000, "SOL-USDT-SWAP", 44)}
    cases = {}
    for n in (600, 1500, 5000):
        for count in (1, 3):
            symbols = list(all_data)[:count]
            engine = make_engine(symbols)
            data = {s: all_data[s][-n:] for s in symbols}
            runs = [timed_backtest(engine, scheme, data, n, symbols) for _ in range(3)]
            traced = timed_backtest(engine, scheme, data, n, symbols, True)
            cases[f"{n}_bars_{count}_symbols"] = {"runs": runs, "duration": summary([r["duration_seconds"] for r in runs]), "memory": {"tracemalloc_peak_bytes": traced["tracemalloc_peak_bytes"], "process_peak_rss_bytes": traced["process_peak_rss_bytes"]}, "trade_count": traced["trade_count"]}
    return {"cases": cases, "method": "preloaded synthetic, warm indicator registry, 3 timed runs + 1 tracemalloc run"}


def measure_optimization():
    from polaris.backtest.optimization import run_parameter_optimization
    symbols = ["BTC-USDT-SWAP"]; engine = make_engine(symbols); scheme = load_scheme()
    data = synthetic(1500)
    loaded = {"klines": {symbols[0]: data}, "timeframe": "5m", "source": "synthetic"}
    engine.load_history = lambda **kwargs: copy.deepcopy(loaded)
    payload = {"symbols": symbols, "timeframe": "5m", "bars": 1500, "objective": "total_return_pct", "max_trials": 12, "sampling": "grid", "search_space": [{"factor_id": "ema_fast", "param": "period", "values": [3, 5, 7, 9, 12, 15, 18, 21, 24, 30, 40, 60]}]}
    times = []; trial_counts = []
    for _ in range(3):
        t = time.perf_counter(); res = run_parameter_optimization(engine, scheme, payload); times.append(time.perf_counter() - t)
        if not res.get("ok"): raise RuntimeError(str(res)[:1000])
        trial_counts.append(len(res["trials"]))
    return {"repeats": 3, "bars_per_symbol": 1500, "symbols": 1, "dimensions": 1, "requested_max_trials": 12, "actual_trials": trial_counts, "duration": summary(times), "trials_per_second": [n / t for n, t in zip(trial_counts, times)]}


def measure_portfolio():
    from polaris.backtest.portfolio import run_portfolio_backtest
    symbols = list(make_engine(["BTC-USDT-SWAP"]).symbol_meta) + ["ETH-USDT-SWAP", "SOL-USDT-SWAP"]
    engine = make_engine(symbols); base = load_scheme()
    data = {s: synthetic(1500, s, 42 + i) for i, s in enumerate(symbols)}
    loaded = {"klines": data, "timeframe": "5m", "source": "synthetic"}
    engine.run = lambda scheme, **kwargs: engine.run_preloaded(scheme, loaded, **kwargs)
    legs = []
    for i, s in enumerate(symbols):
        sc = copy.deepcopy(base); sc["id"] = "leg_" + s.split("-")[0].lower(); sc["symbols"] = [s]
        legs.append({"scheme": sc, "symbols": [s], "weight": 1.0})
    times = []
    for _ in range(3):
        t = time.perf_counter(); res = run_portfolio_backtest(engine, legs, {"bars": 1500, "initial_balance": 300000.}); times.append(time.perf_counter() - t)
        if not res.get("ok"): raise RuntimeError(str(res)[:1000])
    return {"legs": 3, "bars_per_leg": 1500, "duration": summary(times), "trade_count": len(res["portfolio"].get("trades") or [])}


def measure_replay():
    from polaris.backtest.replay import run_event_replay
    symbols = ["BTC-USDT-SWAP"]; engine = make_engine(symbols); scheme = load_scheme()
    events = []
    for i in range(10000):
        events.append({"time": 1576476000000 + (i // 5) * 300000 + (i % 5) * 1000, "price": 60000. + math.sin(i / 17) * 100 + i * .01, "qty": 1. + (i % 3) * .1, "kind": "trade", "side": "buy" if i % 2 else "sell", "symbol": symbols[0]})
    times = []
    for _ in range(3):
        t = time.perf_counter(); res = run_event_replay(engine, scheme, events, {"symbol": symbols[0], "timeframe": "5m"}); times.append(time.perf_counter() - t)
        if not res.get("ok"): raise RuntimeError(str(res)[:1000])
    return {"input_events": 10000, "aggregated_bars": res["bars"], "trade_count": len(res.get("trades") or []), "duration": summary(times), "events_per_second": summary([10000 / t for t in times])}


def measure_qt():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_SCALE_FACTOR"] = "1"
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
    sys.path.insert(0, str(ROOT / ".tools/native/shell"))
    import harness as H
    from PySide6.QtCore import QPointF, QEvent, Qt, QPoint
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    from polaris.indicators import pine_engine as pe
    env = None
    try:
        env = H.make_env("t_baseline_v53", clean=True, seed=True, size=(1536, 864), show=False)
        w = env["window"]
        H.wait_until(lambda: w.latest_result is not None, timeout=30)
        H.wait_until(lambda: "K线更新" in w.chart_status.text(), timeout=15)
        w.resize(1536, 864); w._apply_layout_sizes(); H.pump(.8)
        ch = w.chart
        code = (Path("E:/zhibiao/SMC_Terminology_marks.pine")).read_text(encoding="utf-8")
        spec = pe.normalize_pine_indicator({"id": "smc_marks", "name": "SMC Marks", "engine": "pine", "kind": "overlay", "pine_code": code, "enabled": True, "source": "user"})
        src = ROOT / "release/PolarisQuant-portable/data/klines_cache/okx/BTC-USDT-SWAP/15m.csv"
        with src.open(encoding="utf-8") as fh:
            bars = [{"time": int(r["time"]), "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"]), "volume": float(r["volume"])} for r in csv.DictReader(fh)][-1518:]
        if len(bars) != 1518: raise RuntimeError("expected 1518 bars")
        ch._on_kline_ok = lambda *a, **k: None
        for tn in ("_kline_timer", "_depth_timer", "_anim_timer", "_replay_timer", "_all_history_timeout_timer"):
            try: getattr(ch, tn).stop()
            except Exception: pass
        ui = copy.deepcopy(w.ui); cfg = dict(ui.get("chart") or {})
        cfg["custom_indicators"] = [spec]; cfg["history_bars"] = 1500; cfg["show_boll"] = True; cfg["sub_indicator"] = "atr"
        ui["chart"] = cfg; w.ui = ui; ch._ui = ui
        ch._klines = bars; ch._bar_times = [b["time"] for b in bars]; ch._klines_key = ("baseline",)
        ch._klines_sig = ch._sig_for_bars(bars); ch._klines_loaded = True; ch._kline_meta = {}
        ch._custom_cache_key = None; ch._base_cache_key = None
        ch.apply_ui_config(ui); H.pump(.2)
        H.wait_until(lambda: bool(ch._custom_pine_drawings), timeout=25, label="SMC")
        H.pump(.3)
        full = []
        for _ in range(8):
            ch._base_cache_key = None; t = time.perf_counter(); ch.grab(); full.append((time.perf_counter() - t) * 1000)
        ch._hover_pos = QPointF(520, 220); H.pump(.15); ch.grab()
        hover = []
        for i in range(8):
            ch._hover_pos = QPointF(470 + i * 9, 220); t = time.perf_counter(); ch.grab(); hover.append((time.perf_counter() - t) * 1000)
        ch._hover_pos = None; ch.grab()
        def ev(tp, xx, yy, button, buttons):
            gp = QPointF(ch.mapToGlobal(QPoint(int(round(xx)), int(round(yy)))))
            return QMouseEvent(tp, QPointF(xx, yy), gp, button, buttons, Qt.KeyboardModifier.NoModifier)
        cx = ch.width() * .5; cy = ch.height() * .45
        QApplication.sendEvent(ch, ev(QEvent.Type.MouseButtonPress, cx, cy, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)); H.pump(.08)
        pan = []
        for k in range(1, 13):
            t = time.perf_counter(); QApplication.sendEvent(ch, ev(QEvent.Type.MouseMove, cx + k * 18, cy, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)); QApplication.processEvents(); ch.grab(); pan.append((time.perf_counter() - t) * 1000)
        QApplication.sendEvent(ch, ev(QEvent.Type.MouseButtonRelease, cx + 12 * 18, cy, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)); H.pump(.2)
        return {"qpa": "offscreen", "window_visible": w.isVisible(), "window_size": [w.width(), w.height()], "chart_size": [ch.width(), ch.height()], "bars": len(bars), "smc_labels": len(ch._custom_pine_drawings[0]["drawings"].get("labels") or []), "full_paint_ms": summary(full), "hover_ms": summary(hover), "pan_event_paint_ms": summary(pan), "right_offset": ch._right_offset, "dragging": ch._dragging, "method": "adapted reference _probe_v521.py; offscreen, show=False, direct QMouseEvent + QWidget.grab"}
    finally:
        if env is not None: H.close_env(env)


def main():
    parser = argparse.ArgumentParser(); parser.add_argument("--only"); args = parser.parse_args()
    funcs = {"imports": measure_imports, "cache": measure_cache, "backtests": measure_backtests, "optimization": measure_optimization, "portfolio": measure_portfolio, "replay": measure_replay, "qt": measure_qt}
    for name, fn in funcs.items():
        if args.only and name != args.only: continue
        run_item(name, fn)
    RESULTS["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z"); save()


if __name__ == "__main__": main()
