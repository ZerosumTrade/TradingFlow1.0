#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TradingFlow 打包产物冒烟测试（仅标准库；对真实 exe 进程操作）。

原生桌面版（PySide6）对打包后的绿色版/安装版 exe 执行：
  A. 无界面自动化 API 模式（`--no-open --port <随机空闲端口> --data-dir <临时目录>`）：
     1. 轮询 /api/health，校验 /api/bootstrap、/api/snapshot；
     2. 校验根路径为 API-only JSON（无旧 Web 页面/静态资源），旧 /api/orderflow 已移除；
     3. 校验 /api/klines、/api/orderbook、/api/trades、/api/sparklines、/api/instruments（全量 OKX 目录）、
        /api/config/ui（新 MT5 原生主题）；
     4. 运行回测（当前 active 方案、内置指标）；
     5. 校验外部 Python 指标 worker（直接调用 exe --indicator-worker + liquidity_pulse 回测）；
     6. 导入 examples 里的示例方案并回测（验证示例 JSON 与导入接口）；
     7. Paper 安全流程：未 armed 开仓被拒(409) → 短语武装 → 限价挂单/撤单 → 市价开多 → 持仓 → 平多 → 关闭；
     8. 切换回测/实盘模式（/api/mode）并校验安全闸门复位；
     9. /api/shutdown 正常退出，校验数据目录写入临时目录、发行目录未生成 data/、无 secrets.local.json。
  B. 原生窗口模式（默认启动方式，不传 --no-open）：
    10. 启动真实 exe（独立临时数据目录），确认进程存活、主窗口存在或日志出现“原生桌面界面已启动”；
    11. 确认原生默认启动不监听 API 端口（--port 仅是 API 模式参数）；
    12. 用 Win32 WM_CLOSE 关闭原生窗口，确认进程正常退出（退出码 0）、无 fatal.log。
    若测试环境无交互桌面，可加 --skip-native 跳过 B（交互桌面验证由 lead 人工确认）。

不访问外网、不接触 OKX、不使用任何真实凭证；全部在临时数据目录中进行。
退出码：0 全部通过；1 有失败；2 启动失败/参数错误。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

# 统一以 UTF-8 输出中文（避免 Windows 管道/控制台默认 GBK 造成乱码）
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EXE = ROOT / "release" / "TradingFlow-portable" / "TradingFlow.exe"
CREATE_NO_WINDOW = int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if os.name == "nt" else 0


def _version() -> str:
    try:
        text = (ROOT / "tradingflow" / "version.py").read_text(encoding="utf-8")
        import re
        m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
        if m:
            return m.group(1)
    except Exception:
        pass
    return "1.0.0"


class HttpResult:
    __slots__ = ("status", "obj", "text", "headers")

    def __init__(self, status, obj, text, headers):
        self.status = status
        self.obj = obj
        self.text = text
        self.headers = headers


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def call(self, method: str, path: str, body=None, timeout: float = 90.0) -> HttpResult:
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Accept", "application/json, text/html, */*")
        if data is not None:
            req.add_header("Content-Type", "application/json; charset=utf-8")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                status = resp.status
                headers = dict(resp.headers.items())
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = exc.code
            headers = dict(exc.headers.items()) if exc.headers else {}
        text = raw.decode("utf-8", errors="replace")
        try:
            obj = json.loads(text)
        except Exception:
            obj = None
        return HttpResult(status, obj, text, headers)


class Checks:
    def __init__(self):
        self.failures = []
        self.passed = 0
        self.notes = []

    def check(self, name: str, cond, detail: str = "") -> bool:
        ok = bool(cond)
        line = ("  [PASS] " if ok else "  [FAIL] ") + name
        if detail:
            line += " — " + str(detail)[:360]
        print(line, flush=True)
        if ok:
            self.passed += 1
        else:
            self.failures.append(name)
        return ok

    def note(self, text: str) -> None:
        self.notes.append(text)
        print("  [信息] " + text, flush=True)


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _load_scheme_file(exe_dir: Path, rel: str):
    candidates = [exe_dir / rel, exe_dir / "_internal" / rel, ROOT / rel]
    for cand in candidates:
        if cand.is_file():
            try:
                return json.loads(cand.read_text(encoding="utf-8-sig")), cand
            except Exception:
                continue
    return None, None


def _worker_selftest(exe: Path, checks: Checks, timeout: float = 60.0):
    """直接验证冻结 exe 的 --indicator-worker JSONL 协议（stdout 管道）。"""
    script = exe.parent / "_internal" / "examples" / "indicators" / "smart_money_pulse.py"
    if not script.is_file():
        script = exe.parent / "examples" / "indicators" / "smart_money_pulse.py"
    if not script.is_file():
        checks.check("外部指标 worker：脚本资源存在", False, str(script))
        return
    base_ms = 1766563200000
    klines = []
    for i in range(80):
        px = 100.0 + 2.0 * (i % 7) + 0.1 * i
        klines.append({
            "time": base_ms + i * 300000,
            "open": round(px - 0.4, 4), "high": round(px + 0.9, 4),
            "low": round(px - 0.9, 4), "close": round(px + 0.3, 4),
            "volume": round(1000 + 150 * (i % 5), 2),
        })
    request = {
        "jsonrpc": "2.0", "id": "1", "method": "calculate",
        "params": {
            "indicator": "smart_money_pulse",
            "params": {"period": 8, "volume_window": 20},
            "symbol": "BTC-USDT-SWAP", "timeframe": "5m", "klines": klines,
        },
    }
    payload = (json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        proc = subprocess.run(
            [str(exe), "--indicator-worker", str(script)],
            input=payload, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, cwd=str(exe.parent), creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        checks.check("外部指标 worker：冻结 exe 直接调用", False, "超时 %ss" % timeout)
        return
    except Exception as exc:
        checks.check("外部指标 worker：冻结 exe 直接调用", False, "%s: %s" % (type(exc).__name__, exc))
        return
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    err = proc.stderr.decode("utf-8", errors="replace").strip()
    parsed = None
    for line in out.splitlines():
        try:
            cand = json.loads(line)
            if isinstance(cand, dict) and ("result" in cand or "error" in cand):
                parsed = cand
                break
        except Exception:
            continue
    ok = bool(parsed and "result" in parsed and isinstance(parsed["result"].get("values"), list)
              and len(parsed["result"]["values"]) == len(klines) and proc.returncode == 0)
    detail = ""
    if not ok:
        detail = "rc=%s stdout=%r stderr=%r" % (proc.returncode, out[-200:], err[-300:])
    elif parsed is not None:
        vals = parsed["result"]["values"]
        detail = "values=%d，非空=%d" % (len(vals), sum(1 for v in vals if v is not None))
    checks.check("外部指标 worker：冻结 exe --indicator-worker JSONL 往返", ok, detail)


def _dump_logs(data_dir: Path, label: str = "诊断"):
    logs = sorted((data_dir / "logs").glob("*")) if (data_dir / "logs").is_dir() else []
    print("  [%s] 数据目录日志：%s" % (label, ", ".join(p.name for p in logs) or "（空）"))
    for p in logs[-3:]:
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]
        except Exception:
            continue
        for line in lines:
            print("    | " + line[:300])


WM_CLOSE = 0x0010


def _enum_top_windows(pid: int):
    """枚举属于指定进程的顶层窗口（仅 Windows；无交互桌面时返回空列表）。"""
    if os.name != "nt":
        return []
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return []
    try:
        user32 = ctypes.windll.user32
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    except Exception:
        return []
    found = []

    def _callback(hwnd, _lparam):
        try:
            owner = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value != pid:
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            title = ""
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            rect = wintypes.RECT()
            area = 0
            try:
                if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
            except Exception:
                pass
            found.append({
                "hwnd": int(hwnd),
                "title": title,
                "class": cls.value,
                "visible": bool(user32.IsWindowVisible(hwnd)),
                "area": area,
            })
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(enum_proc(_callback), 0)
    except Exception:
        return found
    return found


def _post_close(hwnd: int) -> bool:
    """向原生主窗口发送 WM_CLOSE（等价于点击窗口关闭按钮）。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        return bool(user32.PostMessageW(int(hwnd), WM_CLOSE, 0, 0))
    except Exception:
        return False


def _pick_window(wins):
    """从进程的可见顶层窗口里挑主窗口：优先面积最大的（对话框/提示框通常更小）。"""
    if not wins:
        return None
    return max(wins, key=lambda w: (int(w.get("area") or 0), 1 if w.get("title") else 0))


def _read_logs_text(data_dir: Path) -> str:
    """读取数据目录 logs/ 下全部 JSONL 日志（用于探测启动标记）。"""
    logs_dir = data_dir / "logs"
    chunks = []
    if logs_dir.is_dir():
        for p in sorted(logs_dir.glob("*.jsonl*")):
            try:
                chunks.append(p.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
    return "\n".join(chunks)


def _native_window_probe(exe: Path, probe_dir: Path, checks: Checks, timeout: float = 60.0) -> None:
    """默认（原生窗口）启动 exe：验证进程存活/窗口/启动日志、无 API 端口、WM_CLOSE 优雅退出。"""
    exe_dir = exe.parent
    probe_dir.mkdir(parents=True, exist_ok=True)
    probe_port = _free_port()
    console_log = probe_dir / "_native_process.log"
    data_before = (exe_dir / "data").exists()
    env = os.environ.copy()
    for key in ("TRADINGFLOW_DATA_DIR", "TRADINGFLOW_PORTABLE", "TRADINGFLOW_LIVE_CONFIRM", "QT_QPA_PLATFORM"):
        env.pop(key, None)
    cmd = [str(exe), "--data-dir", str(probe_dir), "--port", str(probe_port)]
    print("")
    print("[native] 原生窗口启动冒烟（默认启动方式，不传 --no-open）")
    print("[native] 命令     : %s" % " ".join('"%s"' % c for c in cmd))
    print("[native] 数据目录 : %s" % probe_dir)
    proc = None
    fh = None
    started = False
    window = None
    fatal_text = ""
    try:
        fh = open(console_log, "wb")
        proc = subprocess.Popen(cmd, cwd=str(exe_dir), stdout=fh, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env=env)
        deadline = time.time() + max(15.0, float(timeout))
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            joined = _read_logs_text(probe_dir)
            wins = [w for w in _enum_top_windows(proc.pid) if w["visible"]]
            if wins:
                window = _pick_window(wins)
            fatal = probe_dir / "logs" / "fatal.log"
            if fatal.is_file():
                try:
                    fatal_text = fatal.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    fatal_text = "（fatal.log 存在）"
                if fatal_text.strip():
                    break
            if "原生桌面界面已启动" in joined:
                started = True
                break
            if window is not None and window.get("title"):
                # 窗口已出现：再等日志落盘（最多约 2 秒），但不阻塞判定
                started = True
                break
            time.sleep(0.4)
        # 给启动日志/窗口枚举留一点余量
        if started and proc.poll() is None:
            for _ in range(8):
                joined = _read_logs_text(probe_dir)
                if "原生桌面界面已启动" in joined:
                    break
                wins = [w for w in _enum_top_windows(proc.pid) if w["visible"]]
                if wins and window is None:
                    window = _pick_window(wins)
                time.sleep(0.25)
        alive = proc.poll() is None
        joined = _read_logs_text(probe_dir)
        log_started = "原生桌面界面已启动" in joined
        win_desc = ("hwnd=%s title=%r class=%s" % (window.get("hwnd"), window.get("title"), window.get("class"))) if window else "未枚举到可见顶层窗口"
        checks.check("原生窗口启动：进程存活且主窗口/启动日志出现",
                     bool(alive and (log_started or window is not None)),
                     "pid=%s exited=%s log_started=%s window=%s" % (
                         proc.pid, proc.poll(), log_started, win_desc))
        if log_started:
            checks.note("原生启动日志含“原生桌面界面已启动”（数据目录 logs/）")
        elif window is not None:
            checks.note("通过 Win32 EnumWindows 发现原生主窗口：" + win_desc)
        else:
            checks.note("未在日志/窗口枚举中看到启动标记（可能为无交互桌面或启动尚未完成）")
        if fatal_text.strip():
            checks.check("原生启动无 fatal.log", False, fatal_text.strip().splitlines()[-1][:260])
        else:
            checks.check("原生启动无 fatal.log", True)
        # 原生默认模式不启动本地 API（--port 仅 API 模式使用）
        api_answered = False
        if alive:
            for _ in range(3):
                try:
                    rr = Client("http://127.0.0.1:%d" % probe_port).call("GET", "/api/health", timeout=1.5)
                    if rr.status:
                        api_answered = True
                        break
                except Exception:
                    pass
                time.sleep(0.3)
        checks.check("原生默认启动不开放本地 API 端口", alive and not api_answered,
                     "port=%d api_answered=%s" % (probe_port, api_answered))
        # 关闭：优先 WM_CLOSE（等价点击关闭按钮），等待应用自行退出
        if alive and window is not None:
            if _post_close(window["hwnd"]):
                deadline = time.time() + 20.0
                while time.time() < deadline and proc.poll() is None:
                    time.sleep(0.25)
                exited = proc.poll() is not None
                checks.check("原生窗口 WM_CLOSE 后进程自动退出", exited,
                             "returncode=%s（20 秒内）" % proc.poll())
                checks.check("原生窗口退出码为 0", exited and proc.poll() == 0,
                             "returncode=%s" % proc.poll())
            else:
                checks.check("向原生主窗口发送 WM_CLOSE", False, win_desc)
        elif alive:
            checks.note("未获得窗口句柄，跳过 WM_CLOSE；改用 terminate 结束原生进程")
        # 数据目录隔离：默认原生启动也应写 --data-dir 指定目录
        data_after = (exe_dir / "data").exists()
        checks.check("原生启动未在程序目录生成 data/", data_before == data_after,
                     "before=%s after=%s" % (data_before, data_after))
        checks.check("原生启动日志写入临时数据目录", bool(list((probe_dir / "logs").glob("*.jsonl*"))) or log_started,
                     str(probe_dir / "logs"))
        if not started or fatal_text.strip():
            _dump_logs(probe_dir, "原生启动诊断")
            try:
                tail = console_log.read_text(encoding="utf-8", errors="replace")[-700:]
                if tail.strip():
                    print("  [原生进程输出尾部] " + tail.replace("\n", " | ")[-650:])
            except Exception:
                pass
    except Exception as exc:
        print("  [异常] 原生窗口冒烟中止：%s: %s" % (type(exc).__name__, exc), flush=True)
        checks.check("原生窗口启动冒烟未抛异常", False, "%s: %s" % (type(exc).__name__, exc))
        _dump_logs(probe_dir, "原生启动诊断")
    finally:
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass


def run(exe: Path, data_dir: Path, timeout: float, keep_data: bool,
        skip_native: bool = False, native_timeout: float = 60.0) -> int:
    checks = Checks()
    exe_dir = exe.parent
    port = _free_port()
    base = "http://127.0.0.1:%d" % port
    client = Client(base)
    data_dir.mkdir(parents=True, exist_ok=True)
    console_log = data_dir / "_smoke_process.log"
    before_data_dir = (exe_dir / "data").exists()

    env = os.environ.copy()
    env.pop("TRADINGFLOW_DATA_DIR", None)
    env.pop("TRADINGFLOW_PORTABLE", None)
    env.pop("TRADINGFLOW_LIVE_CONFIRM", None)  # 确保走 Paper，不触发真实资金环境闸门

    cmd = [str(exe), "--no-open", "--port", str(port), "--data-dir", str(data_dir)]
    print("[smoke] exe      : %s" % exe)
    print("[smoke] 数据目录 : %s" % data_dir)
    print("[smoke] 监听地址 : %s" % base)
    print("[smoke] 命令     : %s" % " ".join('"%s"' % c for c in cmd))
    print("")

    proc = None
    fh = None
    shutdown_called = False
    exit_code = 1
    try:
        fh = open(console_log, "wb")
        proc = subprocess.Popen(cmd, cwd=str(exe_dir), stdout=fh, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env=env, creationflags=CREATE_NO_WINDOW)
        deadline = time.time() + timeout
        health = None
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                r = client.call("GET", "/api/health", timeout=3.0)
                if r.status == 200 and isinstance(r.obj, dict) and r.obj.get("ok"):
                    health = r.obj
                    break
            except Exception:
                pass
            time.sleep(0.35)

        if health is None:
            rc = proc.poll()
            checks.check("启动并响应 /api/health（%ss 内）" % timeout, False,
                         "进程退出码=%s；日志见 %s" % (rc, console_log))
            _dump_logs(data_dir)
            try:
                tail = console_log.read_text(encoding="utf-8", errors="replace")[-800:]
                if tail.strip():
                    print("  [进程输出尾部] " + tail.replace("\n", " | ")[-700:])
            except Exception:
                pass
            return 2

        checks.check("启动并响应 /api/health", True,
                     "version=%s mode=%s" % (health.get("version"), health.get("mode")))
        checks.check("/api/health 版本号", health.get("version") == _version(),
                     "期望 %s，实际 %s" % (_version(), health.get("version")))

        # ---------------- 根路径：API-only（原生版已无 Web 页面/静态资源） ----------------
        r = client.call("GET", "/", timeout=20)
        root_obj = r.obj if isinstance(r.obj, dict) else {}
        ct = (r.headers.get("Content-Type") or "").lower()
        checks.check("GET / 返回 API-only JSON（非 Web 页面）",
                     r.status == 200 and root_obj.get("mode") == "api-only" and "html" not in ct
                     and "<html" not in r.text.lower(),
                     "status=%s type=%s mode=%s" % (r.status, ct, root_obj.get("mode")))
        rhtml = client.call("GET", "/index.html", timeout=20)
        checks.check("旧 Web 入口 /index.html 不再返回页面",
                     rhtml.status in (200, 404) and "<html" not in rhtml.text.lower(),
                     "status=%s" % rhtml.status)
        for old_asset in ("/css/app.css", "/js/app.js", "/js/api.js"):
            ra = client.call("GET", old_asset, timeout=20)
            checks.check("旧静态资源 %s 已移除（非 200 或非 JS/CSS）" % old_asset,
                         ra.status == 404 or ("javascript" not in (ra.headers.get("Content-Type") or "").lower()
                                              and "text/css" not in (ra.headers.get("Content-Type") or "").lower()),
                         "status=%s type=%s" % (ra.status, ra.headers.get("Content-Type")))
        ro = client.call("GET", "/api/orderflow?symbol=SOL-USDT-SWAP&timeframe=5m&limit=60", timeout=30)
        checks.check("旧 /api/orderflow 已移除（404）", ro.status == 404,
                     "status=%s error=%s" % (ro.status, (ro.obj or {}).get("error") if isinstance(ro.obj, dict) else None))

        # ---------------- bootstrap ----------------
        rb = client.call("GET", "/api/bootstrap", timeout=60)
        b = rb.obj if isinstance(rb.obj, dict) else {}
        checks.check("GET /api/bootstrap", rb.status == 200 and isinstance(b, dict) and "version" in b,
                     "status=%s keys=%d" % (rb.status, len(b)))
        active_id = b.get("active_scheme_id")
        scheme_ids = [s.get("id") for s in (b.get("schemes") or []) if isinstance(s, dict)]
        checks.check("bootstrap 含当前方案", bool(active_id) and active_id in scheme_ids,
                     "active=%s schemes=%s" % (active_id, scheme_ids))
        checks.check("bootstrap 内置方案 trend_momentum / mean_reversion 存在",
                     "trend_momentum" in scheme_ids and "mean_reversion" in scheme_ids, str(scheme_ids))
        checks.check("bootstrap 指标与适配器清单", len(b.get("indicators") or []) >= 8
                     and {"paper", "okx"} <= {a.get("id") or a.get("adapter_id") for a in (b.get("adapters") or [])},
                     "indicators=%d adapters=%s" % (len(b.get("indicators") or []),
                                                    [a.get("id") or a.get("adapter_id") for a in (b.get("adapters") or [])]))
        live_b = b.get("live") or {}
        checks.check("bootstrap live 安全状态：Paper / 未 armed / 未 auto",
                     live_b.get("adapter") == "paper" and live_b.get("is_real_money") is False
                     and live_b.get("armed") is False and live_b.get("auto_trading") is False,
                     "adapter=%s env=%s armed=%s auto=%s" % (live_b.get("adapter"), live_b.get("environment"),
                                                              live_b.get("armed"), live_b.get("auto_trading")))
        phrase = str(live_b.get("confirm_phrase") or "")
        checks.check("bootstrap 提供确认短语", bool(phrase), "len=%d" % len(phrase))
        ds = b.get("data_source") or {}
        checks.check("默认数据源为 synthetic 演示数据", ds.get("active") == "synthetic" and ds.get("is_demo") is True,
                     "data_source=%s" % ds)
        checks.check("bootstrap 含快照（账户/行情）", isinstance(b.get("snapshot"), dict)
                     and isinstance((b.get("snapshot") or {}).get("tickers"), dict),
                     "tickers=%d" % len(((b.get("snapshot") or {}).get("tickers") or {})))
        boot_ui = b.get("ui") if isinstance(b.get("ui"), dict) else {}
        boot_theme = boot_ui.get("theme") if isinstance(boot_ui.get("theme"), dict) else {}
        checks.check("bootstrap 携带新原生 UI 配置（MT5 主题，无旧 footprint）",
                     bool(boot_theme.get("name")) and "footprint" not in json.dumps(boot_ui, ensure_ascii=False).lower()
                     and "orderflow" not in json.dumps(boot_ui, ensure_ascii=False).lower(),
                     "theme=%s keys=%s" % (boot_theme.get("name"), sorted(boot_ui.keys())[:12]))
        catalog = b.get("catalog") if isinstance(b.get("catalog"), dict) else {}
        checks.check("bootstrap 携带全量 OKX 标的目录摘要（instruments.json）",
                     int(catalog.get("total") or 0) >= 2000 and catalog.get("available") is True,
                     "total=%s available=%s counts=%s" % (
                         catalog.get("total"), catalog.get("available"), catalog.get("counts")))
        checks.note("首次自动回测种子 latest_result：%s" % ("有" if b.get("latest_result") else "无（后续手动回测验证）"))

        # ---------------- 行情接口 ----------------
        rk = client.call("GET", "/api/klines?symbol=SOL-USDT-SWAP&timeframe=5m&limit=120", timeout=60)
        klines = (rk.obj or {}).get("klines") if isinstance(rk.obj, dict) else None
        k_ok = bool(isinstance(klines, list) and len(klines) >= 100 and all(
            all(key in k for key in ("time", "open", "high", "low", "close", "volume")) for k in klines[:5]))
        ascending = bool(klines) and all(klines[i]["time"] <= klines[i + 1]["time"] for i in range(len(klines) - 1))
        checks.check("GET /api/klines（Paper 实时行情）", rk.status == 200 and k_ok and ascending,
                     "status=%s bars=%s ascending=%s" % (rk.status, len(klines or []), ascending))

        rbook = client.call("GET", "/api/orderbook?symbol=SOL-USDT-SWAP", timeout=30)
        book = rbook.obj if isinstance(rbook.obj, dict) else {}
        asks = book.get("asks") or []
        bids = book.get("bids") or []
        checks.check("GET /api/orderbook（10 档盘口）", rbook.status == 200 and len(asks) >= 5 and len(bids) >= 5,
                     "status=%s asks=%d bids=%d" % (rbook.status, len(asks), len(bids)))

        rt = client.call("GET", "/api/trades?symbol=SOL-USDT-SWAP&limit=30", timeout=30)
        trades = (rt.obj or {}).get("trades") if isinstance(rt.obj, dict) else None
        trade_ok = bool(isinstance(trades, list) and len(trades) >= 10 and all(
            all(k in t for k in ("price", "size", "side", "ts")) for t in trades[:5]))
        checks.check("GET /api/trades（逐笔成交）", rt.status == 200 and trade_ok,
                     "status=%s trades=%s" % (rt.status, len(trades or [])))

        rsp = client.call("GET", "/api/sparklines", timeout=60)
        sparks = (rsp.obj or {}).get("sparklines") if isinstance(rsp.obj, dict) else None
        spark_ok = bool(isinstance(sparks, dict) and len(sparks) >= 2 and all(
            isinstance(v, dict) and len(v.get("closes") or []) >= 2 for v in sparks.values()))
        checks.check("GET /api/sparklines（自选缩略图）", rsp.status == 200 and spark_ok,
                     "status=%s symbols=%s" % (rsp.status, len(sparks or {})))

        ri = client.call("GET", "/api/instruments?limit=20", timeout=60)
        ins = ri.obj if isinstance(ri.obj, dict) else {}
        ins_rows = ins.get("instruments") or []
        checks.check("GET /api/instruments（全量 OKX 标的目录，分页）",
                     ri.status == 200 and int(ins.get("total") or 0) >= 2000 and len(ins_rows) == 20
                     and all(isinstance(x, dict) and x.get("symbol") for x in ins_rows[:5]),
                     "status=%s total=%s matched=%s returned=%s first=%s" % (
                         ri.status, ins.get("total"), ins.get("matched"), len(ins_rows),
                         (ins_rows[0] or {}).get("symbol") if ins_rows else None))

        rui = client.call("GET", "/api/config/ui", timeout=20)
        ui_obj = (rui.obj or {}).get("ui") if isinstance(rui.obj, dict) else None
        ui_theme = (ui_obj or {}).get("theme") if isinstance(ui_obj, dict) else {}
        ui_low = json.dumps(ui_obj or {}, ensure_ascii=False).lower()
        checks.check("GET /api/config/ui（新 MT5 原生主题，无 footprint/orderflow）",
                     rui.status == 200 and isinstance(ui_obj, dict) and bool(ui_theme.get("name"))
                     and "footprint" not in ui_low and "orderflow" not in ui_low
                     and all(k in (ui_obj or {}) for k in ("layout", "chart", "depth", "order")),
                     "status=%s theme=%s keys=%s" % (
                         rui.status, ui_theme.get("name"), sorted((ui_obj or {}).keys())[:14]))

        rs = client.call("GET", "/api/snapshot", timeout=30)
        # 注意：GET /api/snapshot 直接返回快照对象（mode/adapter/account/... 在顶层），
        # 不是 {snapshot: {...}} 包装；bootstrap 里的 snapshot 字段才是包装后的快照。
        snap = rs.obj if isinstance(rs.obj, dict) else {}
        acct = snap.get("account") or {}
        checks.check("GET /api/snapshot（Paper 账户/持仓）", rs.status == 200 and snap.get("mode") == "live"
                     and float(acct.get("equity") or 0) > 0 and isinstance(snap.get("positions"), list)
                     and isinstance(snap.get("tickers"), dict),
                     "status=%s equity=%s positions=%d" % (rs.status, acct.get("equity"), len(snap.get("positions") or [])))

        # ---------------- 回测（内置指标）----------------
        scheme = b.get("active_scheme") or {}
        bt_tf = scheme.get("timeframe") or "5m"
        t0 = time.time()
        rbt = client.call("POST", "/api/backtest/run", {"scheme_id": active_id, "timeframe": bt_tf, "bars": 300}, timeout=180)
        res = (rbt.obj or {}).get("result") if isinstance(rbt.obj, dict) else None
        metrics = (res or {}).get("metrics") or {}
        checks.check("POST /api/backtest/run（active 方案，内置指标）",
                     rbt.status == 200 and isinstance(res, dict) and bool(res.get("result_id"))
                     and isinstance(metrics, dict) and "total_return_pct" in metrics
                     and len(res.get("equity_curve") or []) > 0,
                     "status=%s %.2fs trades=%s return=%s%%" % (rbt.status, time.time() - t0,
                                                                 metrics.get("total_trades"), metrics.get("total_return_pct")))
        checks.check("回测返回交易/标记/权益曲线结构",
                     isinstance(res, dict) and isinstance(res.get("trades"), list)
                     and isinstance(res.get("markers"), list) and isinstance(res.get("warnings"), list),
                     "trades=%d markers=%d" % (len((res or {}).get("trades") or []), len((res or {}).get("markers") or [])))
        rl = client.call("GET", "/api/backtest/latest?scheme_id=" + str(active_id), timeout=30)
        checks.check("GET /api/backtest/latest 返回已保存结果", rl.status == 200 and bool((rl.obj or {}).get("has_result")),
                     "status=%s has_result=%s" % (rl.status, (rl.obj or {}).get("has_result")))

        # ---------------- 外部指标 worker ----------------
        _worker_selftest(exe, checks)
        if "liquidity_pulse" in scheme_ids:
            lp_scheme = None
            rlp = client.call("GET", "/api/schemes/liquidity_pulse", timeout=30)
            if rlp.status == 200 and isinstance(rlp.obj, dict):
                lp_scheme = rlp.obj.get("scheme") or rlp.obj
            lp_tf = (lp_scheme or {}).get("timeframe") or "5m"
            t0 = time.time()
            rlpbt = client.call("POST", "/api/backtest/run",
                                {"scheme_id": "liquidity_pulse", "timeframe": lp_tf, "bars": 300}, timeout=240)
            lp_res = (rlpbt.obj or {}).get("result") if isinstance(rlpbt.obj, dict) else None
            lp_m = (lp_res or {}).get("metrics") or {}
            lp_err = (rlpbt.obj or {}).get("message") if isinstance(rlpbt.obj, dict) else ""
            checks.check("外部指标回测（liquidity_pulse → smart_money_pulse worker）",
                         rlpbt.status == 200 and isinstance(lp_res, dict) and bool(lp_m),
                         "status=%s %.2fs trades=%s err=%s" % (rlpbt.status, time.time() - t0,
                                                              lp_m.get("total_trades"), str(lp_err)[:120]))
            trades = int(lp_m.get("total_trades") or 0)
            if trades > 0:
                checks.note("liquidity_pulse 在 300 根合成 5m K 线上产生 %d 笔交易" % trades)
            else:
                checks.note("liquidity_pulse 本次回测 0 笔交易（worker 是否生效需结合日志确认；不直接判失败）")
        else:
            checks.note("配置中未找到 liquidity_pulse 方案，跳过外部指标回测（已用 --indicator-worker 直接验证）")

        # ---------------- 示例方案导入 ----------------
        example, example_path = _load_scheme_file(exe_dir, "examples/schemes/example_ema_rsi.json")
        checks.check("examples/schemes/example_ema_rsi.json 随包存在", example is not None,
                     str(example_path or "未找到"))
        if example is not None:
            rimp = client.call("POST", "/api/schemes/import", {"payload": example, "overwrite": True}, timeout=60)
            imp = rimp.obj if isinstance(rimp.obj, dict) else {}
            checks.check("POST /api/schemes/import（示例方案）",
                         rimp.status == 200 and (imp.get("id") == "example_ema_rsi"
                                                 or (imp.get("scheme") or {}).get("id") == "example_ema_rsi"),
                         "status=%s id=%s err=%s" % (rimp.status, imp.get("id"), str(imp.get("message") or "")[:120]))
            if rimp.status == 200:
                rimpbt = client.call("POST", "/api/backtest/run",
                                     {"scheme_id": "example_ema_rsi", "timeframe": "5m", "bars": 300}, timeout=180)
                ex_res = (rimpbt.obj or {}).get("result") if isinstance(rimpbt.obj, dict) else None
                ex_m = (ex_res or {}).get("metrics") or {}
                checks.check("示例方案回测可运行", rimpbt.status == 200 and isinstance(ex_res, dict) and bool(ex_m),
                             "status=%s trades=%s return=%s%%" % (rimpbt.status, ex_m.get("total_trades"), ex_m.get("total_return_pct")))
                checks.note("示例方案 example_ema_rsi：%s 笔交易（合成数据，仅演示）" % ex_m.get("total_trades"))
                # 方案切换接口（/api/strategy/select）
                rsel = client.call("POST", "/api/strategy/select", {"scheme_id": "example_ema_rsi"}, timeout=40)
                rboot2 = client.call("GET", "/api/bootstrap", timeout=60)
                checks.check("POST /api/strategy/select 切换方案",
                             rsel.status == 200 and (rboot2.obj or {}).get("active_scheme_id") == "example_ema_rsi",
                             "status=%s active_after=%s" % (rsel.status, (rboot2.obj or {}).get("active_scheme_id")))
                if active_id:
                    client.call("POST", "/api/strategy/select", {"scheme_id": active_id}, timeout=40)
            else:
                checks.note("示例方案导入失败，跳过其回测与切换测试")

        # ---------------- Paper 安全流程 ----------------
        # 1) 未 armed 开仓应被拒（409 LIVE_NOT_ARMED）
        runarmed = client.call("POST", "/api/orders",
                               {"symbol": "SOL-USDT-SWAP", "action": "open_long", "order_type": "market",
                                "lots": 1, "confirm": True}, timeout=30)
        ua_code = (runarmed.obj or {}).get("error") if isinstance(runarmed.obj, dict) else None
        checks.check("未 armed 开仓被拒绝（安全闸门）", runarmed.status == 409 and ua_code == "LIVE_NOT_ARMED",
                     "status=%s error=%s" % (runarmed.status, ua_code))

        # 2) 错误短语被拒、正确短语武装
        rwrong = client.call("POST", "/api/live/master", {"enabled": True, "confirmation": "__wrong_phrase__"}, timeout=30)
        checks.check("错误确认短语被拒", rwrong.status == 400, "status=%s error=%s" % (rwrong.status, (rwrong.obj or {}).get("error")))
        rarm = client.call("POST", "/api/live/master", {"enabled": True, "confirmation": phrase}, timeout=40)
        arm_live = (rarm.obj or {}).get("live") if isinstance(rarm.obj, dict) else {}
        checks.check("正确短语开启实盘总开关（Paper，仅内存模拟）",
                     rarm.status == 200 and (arm_live or {}).get("armed") is True and (arm_live or {}).get("auto_trading") is False,
                     "status=%s live=%s" % (rarm.status, arm_live))

        armed_ok = rarm.status == 200 and (arm_live or {}).get("armed") is True
        if armed_ok:
            # 当前 SOL 参考价（用于限价单，偏离 < 1.5% 以通过风控）
            rsol = client.call("GET", "/api/snapshot", timeout=30)
            sol_snap = rsol.obj if isinstance(rsol.obj, dict) else {}
            sol_ticker = ((sol_snap.get("tickers") or {}).get("SOL-USDT-SWAP") or {})
            mark = float(sol_ticker.get("price") or sol_ticker.get("last") or 0) or 164.5
            limit_px = round(mark * 0.99, 4)

            # 3) 限价挂单（低于市价 1%）→ 应为 open；再撤单
            rlim = client.call("POST", "/api/orders",
                               {"symbol": "SOL-USDT-SWAP", "action": "open_long", "order_type": "limit",
                                "lots": 1, "price": limit_px, "confirm": True}, timeout=40)
            lim_order = (rlim.obj or {}).get("order") if isinstance(rlim.obj, dict) else None
            lim_ok = rlim.status == 200 and isinstance(lim_order, dict)
            checks.check("Paper 限价挂单（限价 %s）" % limit_px, lim_ok,
                         "status=%s id=%s state=%s err=%s" % (rlim.status, (lim_order or {}).get("id"),
                                                              (lim_order or {}).get("status"),
                                                              str((rlim.obj or {}).get("message") or "")[:120]))
            if lim_ok:
                oid = lim_order.get("id")
                if lim_order.get("status") == "open":
                    rcan = client.call("POST", "/api/orders/cancel", {"order_id": oid, "symbol": "SOL-USDT-SWAP"}, timeout=40)
                    cancel_order = (rcan.obj or {}).get("order") if isinstance(rcan.obj, dict) else None
                    checks.check("Paper 撤销限价委托", rcan.status == 200 and (cancel_order or {}).get("status") in ("canceled", "cancelled"),
                                 "status=%s order_state=%s" % (rcan.status, (cancel_order or {}).get("status")))
                else:
                    checks.note("限价单立即成交（status=%s），跳过撤单检查" % lim_order.get("status"))

            # 4) 市价开多 1 手 SOL（合约面值 1.0 → qty 1.0）
            ropen = client.call("POST", "/api/orders",
                                {"symbol": "SOL-USDT-SWAP", "action": "open_long", "order_type": "market",
                                 "lots": 1, "confirm": True}, timeout=40)
            open_order = (ropen.obj or {}).get("order") if isinstance(ropen.obj, dict) else None
            open_snap = (ropen.obj or {}).get("snapshot") or {}
            open_positions = open_snap.get("positions") or []
            sol_pos = [p for p in open_positions if p.get("symbol") == "SOL-USDT-SWAP"]
            checks.check("Paper 市价开多 1 手 SOL（armed）",
                         ropen.status == 200 and isinstance(open_order, dict)
                         and open_order.get("status") == "filled" and float(open_order.get("filled_qty") or 0) > 0
                         and any(p.get("side") == "long" for p in sol_pos),
                         "status=%s filled_qty=%s avg=%s positions=%s" % (ropen.status, (open_order or {}).get("filled_qty"),
                                                                           (open_order or {}).get("avg_price"),
                                                                           [(p.get("symbol"), p.get("side"), p.get("qty")) for p in open_positions]))

            # 5) 平多（未 armed 也允许，但此时仍 armed；平仓应全部平掉）
            rclose = client.call("POST", "/api/orders",
                                 {"symbol": "SOL-USDT-SWAP", "action": "close_long", "order_type": "market",
                                  "lots": 1, "confirm": True}, timeout=40)
            close_order = (rclose.obj or {}).get("order") if isinstance(rclose.obj, dict) else None
            close_snap = (rclose.obj or {}).get("snapshot") or {}
            remain = [p for p in (close_snap.get("positions") or []) if p.get("symbol") == "SOL-USDT-SWAP"]
            checks.check("Paper 市价平多（reduce-only，全平）",
                         rclose.status == 200 and isinstance(close_order, dict)
                         and str(close_order.get("status")) == "filled" and len(remain) == 0,
                         "status=%s filled_qty=%s remaining=%s" % (rclose.status, (close_order or {}).get("filled_qty"), remain))

            # 6) 无持仓再次平仓 → NO_POSITION（400）
            ragn = client.call("POST", "/api/orders",
                               {"symbol": "SOL-USDT-SWAP", "action": "close_long", "order_type": "market",
                                "lots": 1, "confirm": True}, timeout=30)
            checks.check("无持仓再次平仓返回 NO_POSITION", ragn.status == 400 and (ragn.obj or {}).get("error") == "NO_POSITION",
                         "status=%s error=%s" % (ragn.status, (ragn.obj or {}).get("error")))

            # 7) 关闭实盘总开关 → armed/auto 均 false
            rdis = client.call("POST", "/api/live/master", {"enabled": False}, timeout=30)
            dis_live = (rdis.obj or {}).get("live") if isinstance(rdis.obj, dict) else {}
            checks.check("关闭实盘总开关（auto 同步关闭）",
                         rdis.status == 200 and (dis_live or {}).get("armed") is False and (dis_live or {}).get("auto_trading") is False,
                         "status=%s live=%s" % (rdis.status, dis_live))
        else:
            checks.note("未能开启实盘总开关，跳过 Paper 下单/撤单流程")
            client.call("POST", "/api/live/master", {"enabled": False}, timeout=20)

        # ---------------- 模式切换（/api/mode）----------------
        rm1 = client.call("POST", "/api/mode", {"mode": "backtest"}, timeout=60)
        rs1 = client.call("GET", "/api/snapshot", timeout=30)
        checks.check("POST /api/mode → backtest", rm1.status == 200 and (rs1.obj or {}).get("mode") == "backtest",
                     "status=%s mode=%s err=%s" % (rm1.status, (rs1.obj or {}).get("mode"),
                                                    str((rm1.obj or {}).get("message") or (rm1.obj or {}).get("error") or "")[:120]))
        # 回测模式下开仓应被拒（409 WRONG_MODE）
        rbt_order = client.call("POST", "/api/orders",
                                {"symbol": "SOL-USDT-SWAP", "action": "open_long", "order_type": "market",
                                 "lots": 1, "confirm": True}, timeout=30)
        checks.check("回测模式下下单被拒", rbt_order.status in (400, 409) and bool((rbt_order.obj or {}).get("error")),
                     "status=%s error=%s" % (rbt_order.status, (rbt_order.obj or {}).get("error")))
        rm2 = client.call("POST", "/api/mode", {"mode": "live"}, timeout=60)
        time.sleep(0.8)
        rs2 = client.call("GET", "/api/snapshot", timeout=30)
        snap2 = rs2.obj if isinstance(rs2.obj, dict) else {}
        checks.check("POST /api/mode → live（Paper 引擎重启，armed/auto 保持关闭）",
                     rm2.status == 200 and (rs2.obj or {}).get("mode") == "live"
                     and (snap2.get("live") or {}).get("armed") is False and (snap2.get("live") or {}).get("auto_trading") is False,
                     "status=%s mode=%s live=%s err=%s" % (rm2.status, (rs2.obj or {}).get("mode"), snap2.get("live"),
                                                            str((rm2.obj or {}).get("message") or (rm2.obj or {}).get("error") or "")[:120]))

        # ---------------- 日志接口 ----------------
        rlog = client.call("GET", "/api/logs?limit=20", timeout=30)
        log_items = (rlog.obj or {}).get("logs") if isinstance(rlog.obj, dict) else None
        checks.check("GET /api/logs 有运行日志", rlog.status == 200 and isinstance(log_items, list) and len(log_items) > 0,
                     "status=%s entries=%d" % (rlog.status, len(log_items or [])))

        # ---------------- 关闭 ----------------
        rsh = client.call("POST", "/api/shutdown", {"confirm": True}, timeout=20)
        shutdown_called = rsh.status == 200
        checks.check("POST /api/shutdown 接受退出", shutdown_called,
                     "status=%s body=%s" % (rsh.status, rsh.text[:120]))
        deadline = time.time() + 15
        while time.time() < deadline and proc.poll() is None:
            time.sleep(0.25)
        exited = proc.poll() is not None
        checks.check("进程在 15 秒内退出", exited, "returncode=%s" % proc.poll())
        if not exited:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        # ---------------- 数据目录隔离 ----------------
        after_data_dir = (exe_dir / "data").exists()
        checks.check("指定 --data-dir 后未在程序目录生成 data/", before_data_dir == after_data_dir,
                     "before=%s after=%s" % (before_data_dir, after_data_dir))
        checks.check("数据目录已写入运行期配置（config/app.json）", (data_dir / "config" / "app.json").is_file(),
                     str(data_dir / "config" / "app.json"))
        secret_files = list(data_dir.rglob("secrets.local.json")) + list(data_dir.rglob(".env"))
        checks.check("临时数据目录未生成任何凭证文件", len(secret_files) == 0, str([str(p) for p in secret_files]))
        logs_written = list((data_dir / "logs").glob("*.jsonl")) + list((data_dir / "logs").glob("fatal.log"))
        checks.check("运行日志写入数据目录 logs/", len(logs_written) > 0,
                     ", ".join(p.name for p in logs_written[:5]))

        # ---------------- 原生窗口模式（默认启动方式） ----------------
        if skip_native:
            checks.note("已跳过原生窗口启动冒烟（--skip-native；交互桌面验证由 lead 人工确认）")
        else:
            _native_window_probe(exe, data_dir / "_native", checks, native_timeout)

        exit_code = 0 if not checks.failures else 1
        return exit_code
    except Exception as exc:
        import traceback
        print("  [异常] 冒烟测试提前中止：%s: %s" % (type(exc).__name__, exc), flush=True)
        traceback.print_exc()
        _dump_logs(data_dir)
        return 1
    finally:
        if proc is not None and proc.poll() is None:
            try:
                if not shutdown_called:
                    try:
                        Client(base).call("POST", "/api/shutdown", {"confirm": True}, timeout=5)
                    except Exception:
                        pass
                    time.sleep(0.5)
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except Exception:
                        proc.kill()
            except Exception:
                pass
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass
        # 清理临时数据目录（失败时保留以便排查；--keep-data 保留）
        if exit_code == 0 and not keep_data:
            try:
                shutil.rmtree(data_dir, ignore_errors=True)
            except Exception:
                pass
        elif exit_code != 0:
            print("  [诊断] 失败现场保留：%s" % data_dir)
        # 失败时补充打印数据目录日志
        if exit_code != 0:
            _dump_logs(data_dir)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="TradingFlow 打包产物冒烟测试（真实启动 exe）")
    parser.add_argument("--exe", default=str(DEFAULT_EXE), help="打包后的 TradingFlow.exe（默认 green 版）")
    parser.add_argument("--data-dir", default="", help="测试用数据目录（默认在系统临时目录新建）")
    parser.add_argument("--timeout", type=float, default=90.0, help="等待 /api/health 的超时秒数（默认 90）")
    parser.add_argument("--keep-data", action="store_true", help="成功后也保留临时数据目录")
    parser.add_argument("--skip-native", action="store_true",
                        help="跳过原生窗口启动冒烟（无交互桌面环境；API 冒烟仍执行）")
    parser.add_argument("--native-timeout", type=float, default=60.0,
                        help="等待原生窗口/启动日志出现的超时秒数（默认 60）")
    args = parser.parse_args(argv)

    exe = Path(args.exe).resolve()
    if not exe.is_file():
        print("[smoke] 找不到 exe：%s" % exe, file=sys.stderr)
        return 2
    if args.data_dir:
        data_dir = Path(args.data_dir).resolve()
        if data_dir.exists() and any(data_dir.iterdir()):
            # 允许传入已有空目录；非空目录拒绝，避免污染用户数据
            print("[smoke] --data-dir 必须为空目录或不存在：%s" % data_dir, file=sys.stderr)
            return 2
        data_dir.mkdir(parents=True, exist_ok=True)
    else:
        data_dir = Path(tempfile.mkdtemp(prefix="tradingflow_smoke_"))

    print("=" * 74)
    print(" TradingFlow 打包产物冒烟测试 · v%s" % _version())
    print("=" * 74)
    t0 = time.time()
    code = run(exe, data_dir, args.timeout, args.keep_data,
               skip_native=args.skip_native, native_timeout=args.native_timeout)
    elapsed = time.time() - t0
    print("")
    print("=" * 74)
    if code == 0:
        print(" 冒烟测试全部通过（%.1f 秒）" % elapsed)
        if args.keep_data or args.data_dir:
            print(" 测试数据目录：%s" % data_dir)
    else:
        print(" 冒烟测试失败（exit=%s，%.1f 秒）。请查看上方 [FAIL]/[异常] 与日志。" % (code, elapsed))
    print("=" * 74)
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
