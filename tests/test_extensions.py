"""扩展机制测试：外部指标钩子（python_worker / command / http）、外部数据源插件、
四类内置数据源（synthetic / jsonfile / sqlite / http）、配置热重载。

全部离线：HTTP 全部指向 127.0.0.1 的临时本地服务器；不访问外网、不使用真实凭证。
"""
from __future__ import annotations

import ast
import copy
import json
import os
import runpy
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tradingflow.datasources import (
    DataSourceError,
    DataSourceRegistry,
    KlineDataSource,
)
from tradingflow.factors import FactorEngine, FactorRepository
from tradingflow.indicators import BUILTIN_IDS, IndicatorError, IndicatorService
from tradingflow.synthetic import generate_klines
from tradingflow.timeframes import align_time
from tradingflow.utils import now_ms

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
SCHEMES_DIR = CONFIG_DIR / "schemes"
SHIPPED_INDICATOR_CONFIG = CONFIG_DIR / "indicators.json"
ALL_SYMBOLS = [
    row["symbol"]
    for row in json.loads((CONFIG_DIR / "symbols.json").read_text(encoding="utf-8"))["symbols"]
]
END_TIME = 1_766_586_400_000


# --------------------------------------------------------------------------- 通用工具
def make_bars(closes, *, start=1_700_000_000_000, step=60_000):
    out = []
    for index, close in enumerate(closes):
        open_ = closes[index - 1] if index else close
        out.append(
            {
                "time": int(start + index * step),
                "open": float(open_),
                "high": float(max(open_, close) + 1.0),
                "low": float(min(open_, close) - 1.0),
                "close": float(close),
                "volume": float(10 + index),
            }
        )
    return out


def load_scheme(name: str):
    return json.loads((SCHEMES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def write_indicator_config(path: Path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"external": entries}, ensure_ascii=False, indent=2), encoding="utf-8")


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


# --------------------------------------------------------------------------- 外部指标脚本
DOUBLE_CLOSE_SRC = '''import json
import os


def calculate(payload):
    assert sorted(payload.keys()) == ["indicator", "klines", "params", "symbol", "timeframe"], sorted(payload.keys())
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "last_payload.json"), "w", encoding="utf-8") as handle:
        json.dump(
            {
                "indicator": payload["indicator"],
                "params": payload["params"],
                "symbol": payload["symbol"],
                "timeframe": payload["timeframe"],
                "times": [bar["time"] for bar in payload["klines"]],
            },
            handle,
        )
    mult = float(payload["params"].get("mult", 2.0))
    print("script stdout must not break the JSONL protocol")
    return {
        "values": [None if bar.get("close") is None else float(bar["close"]) * mult for bar in payload["klines"]],
        "meta": {"count": len(payload["klines"])},
    }
'''

CONST_SRC = '''def calculate(payload):
    return [1.0 for _ in payload.get("klines", [])]
'''

CMD_HOOK_SRC = '''import json
import sys


def main():
    line = sys.stdin.readline()
    req = json.loads(line)
    payload = req.get("params") or {}
    factor = float((payload.get("params") or {}).get("factor", 2.0))
    values = [float(k["close"]) * factor for k in (payload.get("klines") or [])]
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req.get("id"), "result": {"values": values}}) + "\\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
'''

WORKER_ECHO_SRC = '''def calculate(payload):
    if payload.get("params", {}).get("raise"):
        raise RuntimeError("intentional failure")
    return [float(bar["close"]) for bar in payload.get("klines", [])]
'''

WRONG_LEN_SRC = '''def calculate(payload):
    return [1.0]
'''

BOOM_SRC = '''def calculate(payload):
    raise ValueError("boom from external script")
'''

SLEEPY_SRC = '''import time


def calculate(payload):
    time.sleep(5.0)
    return [None for _ in payload.get("klines", [])]
'''


def _indicator_entry(indicator_id: str, script: str, **extra):
    entry = {
        "id": indicator_id,
        "name": indicator_id,
        "description": "测试外部指标",
        "kind": "python_worker",
        "script": script,
        "params": [
            {
                "name": "mult",
                "label": "倍数",
                "type": "float",
                "default": 2.0,
                "min": 0.5,
                "max": 10.0,
                "step": 0.5,
            }
        ],
        "timeout_sec": 8,
    }
    entry.update(extra)
    return entry


# --------------------------------------------------------------------------- 本地 HTTP 服务器
class IndicatorHttpServer:
    """本地模拟的外部指标 HTTP 服务（POST JSON-RPC）。"""

    def __init__(self):
        self.state = {"requests": [], "mode": "ok", "delay": 0.0}
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                try:
                    request = json.loads(raw.decode("utf-8"))
                except Exception:
                    request = None
                state["requests"].append(
                    {
                        "path": self.path,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                        "body": request,
                    }
                )
                if state["delay"]:
                    time.sleep(state["delay"])
                mode = state["mode"]
                request_id = request.get("id") if isinstance(request, dict) else None
                status = 200
                if mode == "http_error":
                    status = 500
                    body = b"server exploded"
                elif mode == "bad_json":
                    body = b"<html>not json</html>"
                elif mode == "rpc_error":
                    body = json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": request_id,
                            "error": {"code": -31999, "message": "http hook says no"},
                        }
                    ).encode("utf-8")
                elif mode == "bad_shape":
                    body = json.dumps(
                        {"jsonrpc": "2.0", "id": request_id, "result": {"meta": {}}}
                    ).encode("utf-8")
                else:
                    payload = request.get("params") if isinstance(request, dict) else {}
                    if not isinstance(payload, dict):
                        payload = {}
                    offset = float((payload.get("params") or {}).get("offset", 1.0))
                    klines = payload.get("klines") or []
                    values = [
                        None if bar.get("close") is None else float(bar["close"]) + offset
                        for bar in klines
                    ]
                    body = json.dumps(
                        {"jsonrpc": "2.0", "id": request_id, "result": {"values": values}}
                    ).encode("utf-8")
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def log_message(self, *args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%d/calc" % self.server.server_address[1]

    def close(self):
        self.state["delay"] = 0.0
        try:
            self.server.shutdown()
            self.server.server_close()
        finally:
            self.thread.join(timeout=3)


class DataHttpServer:
    """本地模拟的远程 K 线 HTTP 服务（GET）。"""

    def __init__(self):
        self.state = {"requests": [], "mode": "data", "delay": 0.0, "rows": []}
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                state["requests"].append(
                    {
                        "path": parsed.path,
                        "query": dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)),
                        "raw_query": parsed.query,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                    }
                )
                if state["delay"]:
                    time.sleep(state["delay"])
                mode = state["mode"]
                if mode == "http_error":
                    status = 503
                    body = b"upstream unavailable"
                elif mode == "bad_json":
                    status = 200
                    body = b"<html>not json</html>"
                elif mode == "bad_shape":
                    status = 200
                    body = json.dumps({"foo": []}).encode("utf-8")
                elif mode == "raw":
                    status = 200
                    body = json.dumps(state["rows"]).encode("utf-8")
                elif mode == "klines":
                    status = 200
                    body = json.dumps({"klines": state["rows"]}).encode("utf-8")
                else:
                    status = 200
                    body = json.dumps({"data": state["rows"]}).encode("utf-8")
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def log_message(self, *args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = "http://127.0.0.1:%d/api/v1" % self.server.server_address[1]

    def close(self):
        self.state["delay"] = 0.0
        try:
            self.server.shutdown()
            self.server.server_close()
        finally:
            self.thread.join(timeout=3)


@pytest.fixture()
def indicator_http():
    server = IndicatorHttpServer()
    yield server
    server.close()


@pytest.fixture()
def data_http():
    server = DataHttpServer()
    yield server
    server.close()


# =========================================================================== 外部指标
class TestExternalIndicators:
    def _setup(self, tmp_path):
        data_dir = tmp_path / "data"
        config = data_dir / "config" / "indicators.json"
        plugins = data_dir / "plugins" / "indicators"
        plugins.mkdir(parents=True, exist_ok=True)
        return data_dir, config, plugins

    def test_python_worker_contract_payload_and_script_hot_update(self, tmp_path):
        data_dir, config, plugins = self._setup(tmp_path)
        script = plugins / "double_close.py"
        script.write_text(DOUBLE_CLOSE_SRC, encoding="utf-8")
        write_indicator_config(
            config,
            [_indicator_entry("double_close", "double_close.py", name="双倍收盘")],
        )
        service = IndicatorService(config)
        try:
            listed = service.list_indicators()
            ids = [item["id"] for item in listed]
            assert ids == BUILTIN_IDS + ["double_close"]
            meta = service.get_indicator("double_close")
            assert meta["kind"] == "external"
            assert meta["transport"] == "python_worker" and meta["external_kind"] == "python_worker"
            assert meta["timeout_sec"] == 8
            # 脚本描述里的默认参数被规范化到元数据
            assert [p["name"] for p in meta["params"]] == ["mult"]
            assert meta["params"][0]["type"] == "float" and meta["params"][0]["default"] == 2.0
            assert meta["params"][0]["min"] == 0.5 and meta["params"][0]["max"] == 10.0
            # 参数校验：默认值 / 字符串数字 / 越界
            assert service.validate_params("double_close", {}) == {"mult": 2.0}
            assert service.validate_params("double_close", {"mult": "3"}) == {"mult": 3.0}
            with pytest.raises(IndicatorError) as excinfo:
                service.validate_params("double_close", {"mult": 100})
            assert excinfo.value.code == "PARAM_INVALID"
            with pytest.raises(IndicatorError):
                service.validate_params("double_close", {"bogus": 1})
            with pytest.raises(IndicatorError):
                service.validate_params("double_close", {"mult": True})

            bars = make_bars([10.0, 20.0, 30.0, 40.0])
            context = {"symbol": "BTC-USDT-SWAP", "timeframe": "5m"}
            values = service.compute(
                {"id": "dc", "indicator": "double_close", "kind": "external", "params": {"mult": 2}},
                bars,
                context,
            )
            assert values == [20.0, 40.0, 60.0, 80.0]
            payload = json.loads((plugins / "last_payload.json").read_text(encoding="utf-8"))
            assert payload["indicator"] == "double_close"
            assert payload["params"] == {"mult": 2.0}
            assert payload["symbol"] == "BTC-USDT-SWAP"
            assert payload["timeframe"] == "5m"
            assert payload["times"] == [bar["time"] for bar in bars]
            # 与长度相同的输入 → 前缀一致（无未来函数）
            prefix = service.compute(
                {"indicator": "double_close", "params": {"mult": 2}}, bars[:2], context
            )
            assert prefix == values[:2]
            # 每次计算都启动新子进程：脚本被修改后立即生效（同一进程内）
            script.write_text(
                DOUBLE_CLOSE_SRC.replace("* mult for bar", "* mult + 100.0 for bar"),
                encoding="utf-8",
            )
            updated = service.compute(
                {"indicator": "double_close", "params": {"mult": 2}}, bars, context
            )
            assert updated == [value + 100.0 for value in values]
            # kind 不一致仍报错（外部指标不能被标成 builtin）
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "double_close", "kind": "builtin", "params": {}}, bars)
            assert excinfo.value.code == "INDICATOR_KIND_MISMATCH"
        finally:
            service.close()
            service.close()  # 幂等

    def test_worker_module_jsonl_protocol(self, tmp_path):
        script = tmp_path / "worker_echo.py"
        script.write_text(WORKER_ECHO_SRC, encoding="utf-8")
        env = os.environ.copy()
        existing = env.get("PYTHONPATH") or ""
        env["PYTHONPATH"] = str(ROOT) + (os.pathsep + existing if existing else "")
        env["PYTHONIOENCODING"] = "utf-8"
        lines = [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": "1",
                    "method": "calculate",
                    "params": {
                        "indicator": "echo",
                        "params": {},
                        "symbol": "BTC-USDT-SWAP",
                        "timeframe": "5m",
                        "klines": make_bars([11, 12, 13]),
                    },
                }
            ),
            json.dumps({"jsonrpc": "2.0", "id": "2", "method": "ping", "params": {}}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": "3",
                    "method": "calculate",
                    "params": {"indicator": "echo", "params": {"raise": True}, "klines": []},
                }
            ),
            "this is not json",
        ]
        proc = subprocess.run(
            [sys.executable, "-m", "tradingflow.indicators.worker", str(script)],
            input=("\n".join(lines) + "\n").encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(ROOT),
            env=env,
            timeout=30,
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
        responses = [
            json.loads(line)
            for line in proc.stdout.decode("utf-8").splitlines()
            if line.strip()
        ]
        assert len(responses) == 4
        assert responses[0]["id"] == "1"
        assert responses[0]["result"]["values"] == [11.0, 12.0, 13.0]
        assert responses[1]["id"] == "2" and responses[1]["error"]["code"] == -32601
        assert responses[2]["id"] == "3"
        assert responses[2]["error"]["code"] == -32000
        assert "intentional failure" in responses[2]["error"]["message"]
        assert responses[3]["error"]["code"] == -32700
        # 脚本不存在：仍按 JSON-RPC 返回错误（服务层映射为 EXTERNAL_NOT_FOUND / EXTERNAL_ERROR）
        missing = subprocess.run(
            [sys.executable, "-m", "tradingflow.indicators.worker", str(tmp_path / "nope.py")],
            input=(
                json.dumps({"jsonrpc": "2.0", "id": "9", "method": "calculate", "params": {}}) + "\n"
            ).encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(ROOT),
            env=env,
            timeout=30,
        )
        missing_responses = [
            json.loads(line)
            for line in missing.stdout.decode("utf-8").splitlines()
            if line.strip()
        ]
        assert len(missing_responses) == 1
        assert missing_responses[0]["id"] == "9"
        assert "指标脚本不存在" in missing_responses[0]["error"]["message"]

    def test_command_hook_string_list_and_placeholder(self, tmp_path):
        data_dir, config, plugins = self._setup(tmp_path)
        cmd_script = plugins / "cmd_hook.py"
        cmd_script.write_text(CMD_HOOK_SRC, encoding="utf-8")
        entries = [
            {
                "id": "cmd_scale",
                "name": "命令缩放",
                "kind": "command",
                "command": '"%s" "{script}"' % sys.executable,
                "script": "cmd_hook.py",
                "params": [{"name": "factor", "type": "float", "default": 2.5}],
                "timeout_sec": 8,
            },
            {
                "id": "cmd_scale_list",
                "name": "命令缩放(数组)",
                "kind": "command",
                "command": [sys.executable, str(cmd_script)],
                "params": [{"name": "factor", "type": "float", "default": 1.5}],
                "timeout_sec": 8,
            },
        ]
        write_indicator_config(config, entries)
        service = IndicatorService(config)
        try:
            ids = [item["id"] for item in service.list_indicators()]
            assert ids == BUILTIN_IDS + ["cmd_scale", "cmd_scale_list"]
            bars = make_bars([10.0, 20.0, 30.0])
            vals = service.compute(
                {"indicator": "cmd_scale", "kind": "external", "params": {}}, bars
            )
            assert vals == [25.0, 50.0, 75.0]
            vals = service.compute(
                {"indicator": "cmd_scale", "params": {"factor": "3"}}, bars
            )
            assert vals == [30.0, 60.0, 90.0]
            listed = service.compute(
                {"indicator": "cmd_scale_list", "params": {}}, bars
            )
            assert listed == [15.0, 30.0, 45.0]
            # 命令输出错误 → EXTERNAL_ERROR
            bad_entry = {
                "id": "cmd_boom",
                "kind": "command",
                "command": [
                    sys.executable,
                    "-c",
                    'import json,sys; print(json.dumps({"jsonrpc":"2.0","id":"1","error":{"code":-1,"message":"cmd says no"}}))',
                ],
                "params": [],
                "timeout_sec": 8,
            }
            write_indicator_config(config, entries + [bad_entry])
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "cmd_boom", "params": {}}, bars)
            assert excinfo.value.code == "EXTERNAL_ERROR"
            assert "cmd says no" in excinfo.value.message
        finally:
            service.close()

    def test_external_error_modes_and_timeout(self, tmp_path):
        data_dir, config, plugins = self._setup(tmp_path)
        (plugins / "wrong_len.py").write_text(WRONG_LEN_SRC, encoding="utf-8")
        (plugins / "boom.py").write_text(BOOM_SRC, encoding="utf-8")
        (plugins / "sleepy.py").write_text(SLEEPY_SRC, encoding="utf-8")
        entries = [
            _indicator_entry("wrong_len", "wrong_len.py"),
            _indicator_entry("boom", "boom.py"),
            _indicator_entry("sleepy", "sleepy.py", timeout_sec=0.6),
            _indicator_entry("missing_script", "does_not_exist.py"),
            {
                "id": "junk_cmd",
                "kind": "command",
                "command": [sys.executable, "-c", "print('hello, no json here')"],
                "params": [],
                "timeout_sec": 8,
            },
            {"id": "bad_config", "kind": "http"},  # 缺 url → 被跳过
        ]
        write_indicator_config(config, entries)
        service = IndicatorService(config)
        bars = make_bars([1, 2, 3, 4, 5])
        try:
            ids = [item["id"] for item in service.list_indicators()]
            assert "bad_config" not in ids
            for indicator_id in ("wrong_len", "boom", "sleepy", "missing_script", "junk_cmd"):
                assert indicator_id in ids
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "wrong_len", "params": {}}, bars)
            assert excinfo.value.code == "EXTERNAL_PROTOCOL"
            assert "长度不符" in excinfo.value.message
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "boom", "params": {}}, bars)
            assert excinfo.value.code == "EXTERNAL_ERROR"
            assert "boom from external script" in excinfo.value.message
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "missing_script", "params": {}}, bars)
            assert excinfo.value.code == "EXTERNAL_NOT_FOUND"
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "junk_cmd", "params": {}}, bars)
            assert excinfo.value.code == "EXTERNAL_PROTOCOL"
            assert "无法解析" in excinfo.value.message
            started = time.time()
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "sleepy", "params": {}}, bars)
            elapsed = time.time() - started
            assert excinfo.value.code == "EXTERNAL_TIMEOUT"
            assert "超时" in excinfo.value.message
            assert elapsed < 4.0, "超时后应尽快终止子进程，实际 %.2fs" % elapsed
            # 超时后其他指标仍可正常调用（未污染状态）
            assert len(service.list_indicators()) == len(BUILTIN_IDS) + 5
        finally:
            service.close()

    def test_http_indicator_hook(self, tmp_path, indicator_http):
        data_dir, config, plugins = self._setup(tmp_path)
        write_indicator_config(
            config,
            [
                {
                    "id": "http_pulse",
                    "name": "HTTP 脉冲",
                    "description": "本地 HTTP 指标服务",
                    "kind": "http",
                    "url": indicator_http.url,
                    "params": [
                        {"name": "offset", "type": "float", "default": 1.0, "min": -100.0, "max": 100.0}
                    ],
                    "timeout_sec": 0.6,
                }
            ],
        )
        service = IndicatorService(config)
        bars = make_bars([10.0, 20.0, 30.0])
        context = {"symbol": "ETH-USDT-SWAP", "timeframe": "15m"}
        try:
            assert [item["id"] for item in service.list_indicators()] == BUILTIN_IDS + ["http_pulse"]
            meta = service.get_indicator("http_pulse")
            assert meta["kind"] == "external" and meta["transport"] == "http"
            values = service.compute({"indicator": "http_pulse", "params": {}}, bars, context)
            assert values == [11.0, 21.0, 31.0]
            values = service.compute({"indicator": "http_pulse", "params": {"offset": "2.5"}}, bars, context)
            assert values == [12.5, 22.5, 32.5]
            requests = indicator_http.state["requests"]
            assert len(requests) == 2
            first = requests[0]
            assert first["path"] == "/calc"
            assert first["headers"].get("content-type", "").startswith("application/json")
            body = first["body"]
            assert body["jsonrpc"] == "2.0" and body["id"] == "1" and body["method"] == "calculate"
            params = body["params"]
            assert sorted(params.keys()) == ["indicator", "klines", "params", "symbol", "timeframe"]
            assert params["indicator"] == "http_pulse"
            assert params["params"] == {"offset": 1.0}
            assert params["symbol"] == "ETH-USDT-SWAP" and params["timeframe"] == "15m"
            assert params["klines"] == bars
            assert requests[1]["body"]["params"]["params"] == {"offset": 2.5}

            # RPC error → EXTERNAL_ERROR
            indicator_http.state["mode"] = "rpc_error"
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "http_pulse", "params": {}}, bars)
            assert excinfo.value.code == "EXTERNAL_ERROR"
            assert "http hook says no" in excinfo.value.message
            # 缺少 result.values → EXTERNAL_PROTOCOL
            indicator_http.state["mode"] = "bad_shape"
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "http_pulse", "params": {}}, bars)
            assert excinfo.value.code == "EXTERNAL_PROTOCOL"
            # HTTP 500 → EXTERNAL_HTTP_ERROR
            indicator_http.state["mode"] = "http_error"
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "http_pulse", "params": {}}, bars)
            assert excinfo.value.code == "EXTERNAL_HTTP_ERROR"
            # 非 JSON 响应 → EXTERNAL_PROTOCOL
            indicator_http.state["mode"] = "bad_json"
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "http_pulse", "params": {}}, bars)
            assert excinfo.value.code == "EXTERNAL_PROTOCOL"
            # 超时 → EXTERNAL_TIMEOUT
            indicator_http.state["mode"] = "ok"
            indicator_http.state["delay"] = 1.2
            started = time.time()
            with pytest.raises(IndicatorError) as excinfo:
                service.compute({"indicator": "http_pulse", "params": {}}, bars)
            assert excinfo.value.code == "EXTERNAL_TIMEOUT"
            assert time.time() - started < 3.0
            indicator_http.state["delay"] = 0.0
            # 超时后恢复
            assert service.compute({"indicator": "http_pulse", "params": {}}, bars) == [11.0, 21.0, 31.0]
        finally:
            service.close()

    def test_external_config_hot_reload_and_script_search(self, tmp_path):
        data_dir, config, plugins = self._setup(tmp_path)
        (plugins / "const.py").write_text(CONST_SRC, encoding="utf-8")
        # 脚本放在 data_dir 根目录也能被 data_dir 候选找到
        (data_dir / "root_const.py").write_text(CONST_SRC, encoding="utf-8")
        write_indicator_config(config, [])
        service = IndicatorService(config)
        bars = make_bars([1, 2, 3])
        try:
            assert [item["id"] for item in service.list_indicators()] == BUILTIN_IDS
            write_indicator_config(
                config,
                [
                    {"id": "const_ind", "kind": "python_worker", "script": "const.py", "params": []},
                    {"id": "root_ind", "kind": "python_worker", "script": "root_const.py", "params": []},
                ],
            )
            # 不调用 refresh：内容摘要变化自动重载
            ids = [item["id"] for item in service.list_indicators()]
            assert ids == BUILTIN_IDS + ["const_ind", "root_ind"]
            assert service.compute({"indicator": "const_ind", "params": {}}, bars) == [1.0, 1.0, 1.0]
            assert service.compute({"indicator": "root_ind", "params": {}}, bars) == [1.0, 1.0, 1.0]
            # 用绝对路径也能解析脚本
            write_indicator_config(
                config,
                [
                    {
                        "id": "abs_ind",
                        "kind": "python_worker",
                        "script": str(plugins / "const.py"),
                        "params": [],
                    }
                ],
            )
            assert [item["id"] for item in service.list_indicators()] == BUILTIN_IDS + ["abs_ind"]
            assert service.compute({"indicator": "abs_ind", "params": {}}, bars) == [1.0, 1.0, 1.0]
            # 损坏的 JSON：保留上一次成功加载的外部指标
            config.write_text("{broken config", encoding="utf-8")
            assert [item["id"] for item in service.list_indicators()] == BUILTIN_IDS + ["abs_ind"]
            assert service.last_load_error()
            # 修复后自动恢复
            write_indicator_config(
                config,
                [{"id": "const_ind", "kind": "python_worker", "script": "const.py", "params": []}],
            )
            assert [item["id"] for item in service.list_indicators()] == BUILTIN_IDS + ["const_ind"]
            assert service.last_load_error() is None
            # 配置删除 → 外部指标清空，内置仍在
            config.unlink()
            assert [item["id"] for item in service.list_indicators()] == BUILTIN_IDS
        finally:
            service.close()

    def test_disabled_external_factor_not_computed(self, tmp_path):
        data_dir, config, plugins = self._setup(tmp_path)
        write_indicator_config(
            config,
            [
                {
                    "id": "ghost_ext",
                    "kind": "python_worker",
                    "script": "missing_script.py",
                    "params": [],
                }
            ],
        )
        service = IndicatorService(config)
        engine = FactorEngine(service)
        try:
            scheme = {
                "id": "disabled_ext_scheme",
                "name": "禁用外部因子",
                "timeframe": "5m",
                "symbols": ["BTC-USDT-SWAP"],
                "factors": [
                    {"id": "fast", "name": "快线", "kind": "builtin", "indicator": "sma", "params": {"period": 2}, "enabled": True},
                    {"id": "ghost", "name": "禁用外部", "kind": "external", "indicator": "ghost_ext", "params": {}, "enabled": False},
                ],
                "signals": {"long_entry": {"all": [{"left": "fast", "op": ">", "right": 0}]}},
            }
            assert engine.validate_scheme(scheme, ["BTC-USDT-SWAP"]) == []
            bars = make_bars([1, 2, 3, 4])
            series = engine.compute_series(scheme, bars)
            assert list(series) == ["fast"]
            assert "ghost" not in series
            # 引用禁用外部因子 → 校验错误
            bad = copy.deepcopy(scheme)
            bad["signals"]["long_entry"]["all"].append({"left": "ghost", "op": ">", "right": 0})
            errors = engine.validate_scheme(bad, ["BTC-USDT-SWAP"])
            assert any("已禁用" in error for error in errors)
        finally:
            service.close()


# =========================================================================== 随包外部指标
class TestShippedSmartMoneyPulse:
    def test_metadata_script_and_causality(self):
        script_path = ROOT / "examples" / "indicators" / "smart_money_pulse.py"
        assert script_path.is_file()
        source = script_path.read_text(encoding="utf-8")
        # 仅标准库（std-lib only）
        tree = ast.parse(source)
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.add((node.module or "").split(".")[0])
        assert imports <= {"__future__", "math", "typing", "json", "sys"}, imports
        namespace = runpy.run_path(str(script_path))
        assert callable(namespace["calculate"])
        assert namespace["DEFAULT_PERIOD"] == 8
        assert namespace["DEFAULT_VOLUME_WINDOW"] == 20

        config = json.loads(SHIPPED_INDICATOR_CONFIG.read_text(encoding="utf-8"))
        entry = next(item for item in config["external"] if item["id"] == "smart_money_pulse")
        assert entry["kind"] == "python_worker"
        assert entry["script"] == "examples/indicators/smart_money_pulse.py"
        assert entry["timeout_sec"] == 8
        params = {param["name"]: param for param in entry["params"]}
        assert set(params) == {"period", "volume_window"}
        assert params["period"]["default"] == namespace["DEFAULT_PERIOD"]
        assert params["period"]["min"] == namespace["MIN_PERIOD"]
        assert params["period"]["max"] == namespace["MAX_PERIOD"]
        assert params["volume_window"]["default"] == namespace["DEFAULT_VOLUME_WINDOW"]
        assert params["volume_window"]["min"] == namespace["MIN_VOLUME_WINDOW"]
        assert params["volume_window"]["max"] == namespace["MAX_VOLUME_WINDOW"]

        service = IndicatorService(SHIPPED_INDICATOR_CONFIG)
        try:
            meta = service.get_indicator("smart_money_pulse")
            assert meta is not None and meta["kind"] == "external"
            assert service.validate_params("smart_money_pulse", {}) == {
                "period": 8,
                "volume_window": 20,
            }
            bars = generate_klines(
                "BTC-USDT-SWAP", "5m", 300, base_price=68000.0, volatility=0.002, seed=21, end_time=END_TIME
            )
            context = {"symbol": "BTC-USDT-SWAP", "timeframe": "5m"}
            values = service.compute({"indicator": "smart_money_pulse", "params": {}}, bars, context)
            direct = namespace["calculate"](
                {
                    "indicator": "smart_money_pulse",
                    "params": {"period": 8, "volume_window": 20},
                    "symbol": "BTC-USDT-SWAP",
                    "timeframe": "5m",
                    "klines": bars,
                }
            )
            assert direct["meta"]["warmup"] == next(i for i, value in enumerate(values) if value is not None)
            assert len(values) == len(bars)
            numeric = [value for value in values if value is not None]
            assert len(numeric) > 100
            assert all(-100.0 <= value <= 100.0 for value in numeric)
            assert min(numeric) < -5.0 and max(numeric) > 5.0
            # 无未来函数：前缀结果一致
            prefix = service.compute({"indicator": "smart_money_pulse", "params": {}}, bars[:137], context)
            assert prefix == values[:137]
            # 参数生效（period=5）
            other = service.compute(
                {"indicator": "smart_money_pulse", "params": {"period": 5}}, bars[:137], context
            )
            assert len(other) == 137 and other != values[:137]
        finally:
            service.close()

    def test_liquidity_pulse_scheme_produces_signals(self):
        scheme = load_scheme("liquidity_pulse")
        assert scheme["id"] == "liquidity_pulse"
        factor = scheme["factors"][0]
        assert factor["indicator"] == "smart_money_pulse" and factor["kind"] == "external"
        service = IndicatorService(SHIPPED_INDICATOR_CONFIG)
        engine = FactorEngine(service)
        symbols_meta = {
            row["symbol"]: row
            for row in json.loads((CONFIG_DIR / "symbols.json").read_text(encoding="utf-8"))["symbols"]
        }
        try:
            assert engine.validate_scheme(scheme, ALL_SYMBOLS) == []
            entries = 0
            exits = 0
            for symbol in scheme["symbols"]:
                meta = symbols_meta[symbol]
                bars = generate_klines(
                    symbol,
                    scheme["timeframe"],
                    600,
                    base_price=float(meta["reference_price"]),
                    volatility=float(meta["volatility"]),
                    seed=20261224,
                    end_time=END_TIME,
                    base_volume=float(meta["base_volume"]),
                )
                series = engine.compute_series(scheme, bars)
                assert list(series) == ["pulse"]
                for index in range(len(bars)):
                    result = engine.evaluate_bar(scheme, series, index)
                    if result["flags"]["long_entry"] or result["flags"]["short_entry"]:
                        entries += 1
                        assert result["action"] in ("BUY", "SELL")
                        assert result["reasons"]
                    if result["flags"]["long_exit"] or result["flags"]["short_exit"]:
                        exits += 1
                latest = engine.evaluate_latest_closed(scheme, bars, symbol=symbol)
                assert latest["symbol"] == symbol and latest["index"] == len(bars) - 2
            assert entries >= 1, "liquidity_pulse 应能在合成行情上产生入场信号"
            assert exits >= 1
        finally:
            service.close()

    def test_liquidity_pulse_backtest_integration(self, tmp_path):
        """真实 BacktestEngine + 外部指标 + 固定合成行情：至少产生交易/标记。"""
        backtest_module = pytest.importorskip("tradingflow.backtest.engine")
        from tradingflow.config import ConfigStore

        data_dir = tmp_path
        plugin_dir = data_dir / "plugins" / "datasources"
        plugin_dir.mkdir(parents=True, exist_ok=True)
        (plugin_dir / "pinned_synthetic.py").write_text(
            '''
from tradingflow.datasources.base import KlineDataSource
from tradingflow.synthetic import generate_for_symbol


class PinnedSynthetic(KlineDataSource):
    source_id = "pinned_synthetic"
    display_name = "Pinned Synthetic"
    is_demo = True

    def get_historical(self, symbol, timeframe, limit=300, end_time=None):
        pinned = self.config.get("end_time")
        return generate_for_symbol(
            self.symbols,
            symbol,
            timeframe,
            min(int(limit), 1000),
            seed=20261224,
            end_time=int(pinned) if pinned else None,
        )
''',
            encoding="utf-8",
        )
        config = ConfigStore(CONFIG_DIR)
        service = IndicatorService(SHIPPED_INDICATOR_CONFIG)
        factor_engine = FactorEngine(service)
        registry = DataSourceRegistry(plugin_dirs=[plugin_dir])
        try:
            data_config = copy.deepcopy(config.data_sources())
            data_config.setdefault("sources", {})["pinned_synthetic"] = {"end_time": END_TIME}
            engine = backtest_module.BacktestEngine(
                registry,
                factor_engine,
                config.risk(),
                config.backtest(),
                data_config,
                config.symbols(),
                data_dir=data_dir,
                live_config=config.live(),
            )
            scheme = load_scheme("liquidity_pulse")
            result = engine.run(scheme, source_id="pinned_synthetic")
            metrics = result.get("metrics") or {}
            assert int(metrics.get("total_trades") or 0) >= 1, metrics
            assert result.get("markers"), "回测应输出图表标记"
            assert result.get("equity_curve")
            assert result.get("trades")
            assert any(marker.get("action") in ("BUY", "SELL") for marker in result["markers"])
            assert result.get("scheme_id") == "liquidity_pulse"
            assert result.get("source") == "pinned_synthetic"
            # 结果可被仓库持久化并合并到方案摘要
            repo = FactorRepository(data_dir / "schemes", data_dir / "results", max_results_per_scheme=3)
            repo.save_scheme(scheme)
            saved = repo.save_result("liquidity_pulse", result)
            assert saved["result_id"] == result["result_id"]
            assert repo.latest_result("liquidity_pulse")["result_id"] == result["result_id"]
            summary = repo.list_schemes()[0]
            assert summary["latest_metrics"]["total_trades"] == metrics["total_trades"]
        finally:
            service.close()

    def test_source_worker_command_prefers_main_py(self):
        """源码运行：worker 命令为 [python, <root>/main.py, --indicator-worker, <script>]。"""
        main_py = ROOT / "main.py"
        if not main_py.is_file() or "--indicator-worker" not in main_py.read_text(encoding="utf-8", errors="replace"):
            pytest.skip("main.py 尚未提供 --indicator-worker 入口")
        service = IndicatorService(SHIPPED_INDICATOR_CONFIG)
        try:
            argv, cwd = service._build_worker_command(
                {"script": "examples/indicators/smart_money_pulse.py"}
            )
            script = (ROOT / "examples" / "indicators" / "smart_money_pulse.py").resolve()
            assert argv == [sys.executable, str(main_py.resolve()), "--indicator-worker", str(script)]
            assert cwd == ROOT
        finally:
            service.close()

    def test_frozen_worker_command_uses_exe_flag_and_resource_root(self, tmp_path, monkeypatch):
        """冻结（PyInstaller）运行：worker 命令为 [exe, --indicator-worker, script]，
        脚本从 resource_root（sys._MEIPASS）下的 examples/... 解析。"""
        resource = tmp_path / "meipass"
        script_rel = Path("examples") / "indicators" / "smart_money_pulse.py"
        script = resource / script_rel
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("def calculate(payload):\n    return []\n", encoding="utf-8")
        service = IndicatorService(SHIPPED_INDICATOR_CONFIG, search_dirs=[resource])
        try:
            monkeypatch.setattr(sys, "frozen", True, raising=False)
            monkeypatch.setattr(sys, "_MEIPASS", str(resource), raising=False)
            argv, cwd = service._build_worker_command({"script": script_rel.as_posix()})
            assert argv == [sys.executable, "--indicator-worker", str(script.resolve())]
            assert Path(cwd) == resource
        finally:
            service.close()


# =========================================================================== 数据源
def _sample_rows(n=8, start=1_700_000_000_000, step=300_000):
    rows = []
    for index in range(n):
        close = 100.0 + index * 0.5
        rows.append(
            {
                "time": start + index * step,
                "open": close - 0.2,
                "high": close + 0.8,
                "low": close - 0.9,
                "close": close,
                "volume": 1000.0 + index,
            }
        )
    return rows


class TestDataSources:
    def test_registry_builtin_descriptors_and_create(self, tmp_path):
        registry = DataSourceRegistry(plugin_dirs=[tmp_path / "plugins" / "datasources"])
        sources = registry.list_sources()
        assert [item["id"] for item in sources] == ["synthetic", "jsonfile", "sqlite", "http", "okx"]
        for item in sources:
            assert item["id"] == item["source_id"]
            assert item["kind"] == "builtin"
            assert item["display_name"]
            assert isinstance(item["description"], str)
            assert item["supports_realtime"] is True
        by_id = {item["id"]: item for item in sources}
        assert by_id["synthetic"]["is_demo"] is True
        assert by_id["jsonfile"]["is_demo"] is False
        assert [item["id"] for item in registry.refresh()] == ["synthetic", "jsonfile", "sqlite", "http", "okx"]
        with pytest.raises(DataSourceError) as excinfo:
            registry.create("no_such_source", {})
        assert excinfo.value.code == "DATA_SOURCE_NOT_FOUND"
        # 整份 data_sources 配置也能被自动取 sources[id] 块；字符串 symbols 也能用
        sym = [{"symbol": "BTC-USDT-SWAP", "reference_price": 100.0, "volatility": 0.01, "base_volume": 1000.0}]
        from_dict = registry.create(
            "synthetic", {"active": "synthetic", "sources": {"synthetic": {"seed": 5}}}, symbols=sym, data_dir=tmp_path
        )
        direct = registry.create("synthetic", {"seed": 5}, symbols=sym, data_dir=tmp_path)
        assert from_dict.get_historical("BTC-USDT-SWAP", "5m", 5) == direct.get_historical("BTC-USDT-SWAP", "5m", 5)
        assert direct.list_symbols() == ["BTC-USDT-SWAP"]
        assert direct.health()["ok"] is True and direct.health()["source_id"] == "synthetic"
        # config=None 时从 <data_dir>/config/data_sources.json 读取块
        cfg_dir = tmp_path / "config"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "data_sources.json").write_text(
            json.dumps({"active": "synthetic", "sources": {"synthetic": {"seed": 99}}}), encoding="utf-8"
        )
        from_file = registry.create("synthetic", None, symbols=sym, data_dir=tmp_path)
        assert from_file.get_historical("BTC-USDT-SWAP", "5m", 3) == registry.create(
            "synthetic", {"seed": 99}, symbols=sym, data_dir=tmp_path
        ).get_historical("BTC-USDT-SWAP", "5m", 3)

    def test_synthetic_source(self, tmp_path):
        sym = [
            {"symbol": "BTC-USDT-SWAP", "reference_price": 100.0, "volatility": 0.01, "base_volume": 1000.0},
            {"symbol": "ETH-USDT-SWAP", "reference_price": 50.0, "volatility": 0.02, "base_volume": 500.0},
        ]
        registry = DataSourceRegistry()
        source = registry.create("synthetic", {"seed": 77}, symbols=sym, data_dir=tmp_path)
        assert source.is_demo is True and source.source_id == "synthetic"
        expected = generate_klines(
            "BTC-USDT-SWAP", "5m", 60, base_price=100.0, volatility=0.01, base_volume=1000.0, seed=77, end_time=END_TIME
        )
        got = source.get_historical("BTC-USDT-SWAP", "5m", 60, end_time=END_TIME)
        assert got == expected
        assert len(got) == 60
        assert [bar["time"] for bar in got] == sorted(bar["time"] for bar in got)
        assert got[-1]["time"] == align_time(END_TIME, "5m")
        assert all(bar["time"] <= END_TIME for bar in got)
        for bar in got:
            assert set(bar) == {"time", "open", "high", "low", "close", "volume"}
            assert bar["high"] >= max(bar["open"], bar["close"]) and bar["low"] <= min(bar["open"], bar["close"])
            assert bar["volume"] > 0
        # 跨 limit 尾部一致
        assert source.get_historical("BTC-USDT-SWAP", "5m", 10, end_time=END_TIME) == expected[-10:]
        # 实时：末根 = 当前周期
        before = now_ms()
        realtime = source.get_realtime("BTC-USDT-SWAP", "5m", 5)
        after = now_ms()
        assert len(realtime) == 5
        assert [bar["time"] for bar in realtime] == sorted(bar["time"] for bar in realtime)
        assert realtime[-1]["time"] in {align_time(before, "5m"), align_time(after, "5m")}
        assert realtime[-2]["time"] == realtime[-1]["time"] - 300_000
        # 不同 seed → 不同路径；非法参数 → DataSourceError
        other = registry.create("synthetic", {"seed": 78}, symbols=sym, data_dir=tmp_path)
        assert other.get_historical("BTC-USDT-SWAP", "5m", 20, end_time=END_TIME) != expected[-20:]
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("BTC-USDT-SWAP", "7m", 10)
        assert excinfo.value.code == "INVALID_TIMEFRAME"
        with pytest.raises(DataSourceError):
            source.get_historical("", "5m", 10)
        assert source.health()["ok"] is True
        assert set(source.list_symbols()) == {"BTC-USDT-SWAP", "ETH-USDT-SWAP"}

    def test_jsonfile_source(self, tmp_path):
        data_dir = tmp_path
        json_dir = data_dir / "market_data" / "json"
        json_dir.mkdir(parents=True, exist_ok=True)
        rows = _sample_rows(8)
        shuffled = [rows[i] for i in (5, 1, 7, 0, 3, 2, 6, 4)]
        (json_dir / "TEST-USDT-SWAP_5m.json").write_text(json.dumps(shuffled), encoding="utf-8")
        (json_dir / "WRAP-USDT-SWAP_5m.json").write_text(json.dumps({"klines": rows}), encoding="utf-8")
        (json_dir / "ALT-USDT-SWAP_5m.json").write_text(json.dumps({"data": rows}), encoding="utf-8")
        (json_dir / "BAD-USDT-SWAP_5m.json").write_text("{not json", encoding="utf-8")
        bad_rows = [dict(rows[0])]
        bad_rows[0].pop("close")
        (json_dir / "BADROW-USDT-SWAP_5m.json").write_text(json.dumps(bad_rows), encoding="utf-8")
        registry = DataSourceRegistry()
        source = registry.create(
            "jsonfile",
            {"dir": "market_data/json"},
            symbols=["TEST-USDT-SWAP", "WRAP-USDT-SWAP", "ALT-USDT-SWAP"],
            data_dir=data_dir,
        )
        assert source.is_demo is False
        end = rows[4]["time"]
        got = source.get_historical("TEST-USDT-SWAP", "5m", 3, end_time=end)
        assert got == rows[2:5]  # 过滤 <= end、升序、取最后 3 根
        assert got[-1]["time"] == end
        assert source.get_historical("TEST-USDT-SWAP", "5m", 100, end_time=end) == rows[:5]
        assert source.get_historical("TEST-USDT-SWAP", "5m", 2) == rows[-2:]  # 无 end_time → 全部
        assert source.get_historical("WRAP-USDT-SWAP", "5m", 3) == rows[-3:]
        assert source.get_historical("ALT-USDT-SWAP", "5m", 3) == rows[-3:]
        # 实时不加 end_time 过滤
        assert source.get_realtime("TEST-USDT-SWAP", "5m", 3) == rows[-3:]
        # 缺文件 → DATA_NOT_FOUND
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("NOPE-USDT-SWAP", "5m", 10)
        assert excinfo.value.code == "DATA_NOT_FOUND"
        # 坏 JSON → DATA_INVALID
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("BAD-USDT-SWAP", "5m", 10)
        assert excinfo.value.code == "DATA_INVALID"
        # 坏行 → DATA_INVALID
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("BADROW-USDT-SWAP", "5m", 10)
        assert excinfo.value.code == "DATA_INVALID"
        # 非法标的 / 周期
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("../secret", "5m", 10)
        assert excinfo.value.code == "INVALID_SYMBOL"
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("TEST-USDT-SWAP", "2m", 10)
        assert excinfo.value.code == "INVALID_TIMEFRAME"
        # 绝对目录
        absolute = registry.create("jsonfile", {"dir": str(json_dir)}, symbols=[], data_dir=tmp_path / "other")
        assert absolute.get_historical("TEST-USDT-SWAP", "5m", 2) == rows[-2:]
        health = source.health()
        assert health["ok"] is True and health["files"] >= 3
        assert set(source.list_symbols()) == {"TEST-USDT-SWAP", "WRAP-USDT-SWAP", "ALT-USDT-SWAP"}

    def test_sqlite_source(self, tmp_path):
        data_dir = tmp_path
        db_path = data_dir / "market_data" / "klines.sqlite3"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        rows = _sample_rows(6)
        other_rows = _sample_rows(3, start=1_700_000_000_000)
        connection = sqlite3.connect(str(db_path))
        try:
            connection.execute(
                "CREATE TABLE klines (symbol TEXT, timeframe TEXT, time INTEGER, open REAL, high REAL, low REAL, close REAL, volume REAL, PRIMARY KEY(symbol, timeframe, time))"
            )
            connection.executemany(
                "INSERT INTO klines VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    ("TEST-USDT-SWAP", "5m", row["time"], row["open"], row["high"], row["low"], row["close"], row["volume"])
                    for row in rows
                ]
                + [
                    ("OTHER-USDT-SWAP", "5m", row["time"], row["open"], row["high"], row["low"], row["close"], row["volume"])
                    for row in other_rows
                ]
                + [
                    ("TEST-USDT-SWAP", "15m", row["time"], row["open"], row["high"], row["low"], row["close"], row["volume"])
                    for row in rows[:2]
                ],
            )
            connection.execute(
                "CREATE TABLE candles (symbol TEXT, timeframe TEXT, time INTEGER, open REAL, high REAL, low REAL, close REAL, volume REAL)"
            )
            connection.execute(
                "INSERT INTO candles VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("TEST-USDT-SWAP", "5m", rows[0]["time"], 1.0, 2.0, 0.5, 1.5, 10.0),
            )
            connection.commit()
        finally:
            connection.close()
        registry = DataSourceRegistry()
        source = registry.create(
            "sqlite", {"path": "market_data/klines.sqlite3", "table": "klines"}, symbols=[], data_dir=data_dir
        )
        got = source.get_historical("TEST-USDT-SWAP", "5m", 3, end_time=rows[3]["time"])
        assert got == rows[1:4]
        assert source.get_historical("TEST-USDT-SWAP", "5m", 100, end_time=rows[3]["time"]) == rows[:4]
        assert source.get_historical("TEST-USDT-SWAP", "5m", 2) == rows[-2:]
        assert source.get_historical("OTHER-USDT-SWAP", "5m", 10) == other_rows
        assert source.get_historical("TEST-USDT-SWAP", "15m", 10) == rows[:2]
        assert source.get_realtime("TEST-USDT-SWAP", "5m", 2) == rows[-2:]
        assert source.get_historical("UNKNOWN-USDT-SWAP", "5m", 10) == []
        # 参数化查询：注入字符串不会被当成 SQL
        assert source.get_historical("TEST-USDT-SWAP' OR '1'='1", "5m", 100) == []
        # 自定义表名
        custom = registry.create(
            "sqlite", {"path": "market_data/klines.sqlite3", "table": "candles"}, symbols=[], data_dir=data_dir
        )
        custom_rows = custom.get_historical("TEST-USDT-SWAP", "5m", 10)
        assert len(custom_rows) == 1 and custom_rows[0]["close"] == 1.5
        # 表名非法 → INVALID_CONFIG（防注入）
        with pytest.raises(DataSourceError) as excinfo:
            registry.create(
                "sqlite", {"path": "market_data/klines.sqlite3", "table": "klines; DROP TABLE klines"}, data_dir=data_dir
            ).get_historical("TEST-USDT-SWAP", "5m", 1)
        assert excinfo.value.code == "INVALID_CONFIG"
        # 表不存在 → SQLITE_ERROR
        with pytest.raises(DataSourceError) as excinfo:
            registry.create("sqlite", {"path": "market_data/klines.sqlite3", "table": "nope"}, data_dir=data_dir).get_historical(
                "TEST-USDT-SWAP", "5m", 1
            )
        assert excinfo.value.code == "SQLITE_ERROR"
        # 数据库不存在 → DATA_NOT_FOUND，且不创建空库
        missing_path = data_dir / "market_data" / "missing.sqlite3"
        with pytest.raises(DataSourceError) as excinfo:
            registry.create("sqlite", {"path": "market_data/missing.sqlite3"}, data_dir=data_dir).get_historical(
                "TEST-USDT-SWAP", "5m", 1
            )
        assert excinfo.value.code == "DATA_NOT_FOUND"
        assert not missing_path.exists()
        assert source.health()["ok"] is True
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("TEST-USDT-SWAP", "2m", 1)
        assert excinfo.value.code == "INVALID_TIMEFRAME"

    def test_http_source(self, tmp_path, data_http, monkeypatch):
        monkeypatch.delenv("TRADINGFLOW_TEST_MARKET_TOKEN", raising=False)
        rows = _sample_rows(8)
        data_http.state["rows"] = rows
        registry = DataSourceRegistry()
        source = registry.create(
            "http",
            {
                "base_url": data_http.base_url,
                "klines_path": "/klines",
                "token_env": "TRADINGFLOW_TEST_MARKET_TOKEN",
                "timeout_sec": 3,
            },
            symbols=[{"symbol": "TEST-USDT-SWAP"}],
            data_dir=tmp_path,
        )
        end = rows[4]["time"]
        got = source.get_historical("TEST-USDT-SWAP", "5m", 3, end_time=end)
        assert got == rows[2:5]
        request = data_http.state["requests"][-1]
        assert request["path"] == "/api/v1/klines"
        assert request["query"] == {
            "symbol": "TEST-USDT-SWAP",
            "timeframe": "5m",
            "limit": "3",
            "end_time": str(end),
        }
        assert "realtime" not in request["query"]
        assert "authorization" not in request["headers"]
        # 实时请求：realtime=1、无 end_time、limit 用传入值；带 Bearer token
        monkeypatch.setenv("TRADINGFLOW_TEST_MARKET_TOKEN", "unit-test-token-not-real")
        realtime = source.get_realtime("TEST-USDT-SWAP", "5m", 2)
        assert realtime == rows[-2:]
        request = data_http.state["requests"][-1]
        assert request["query"] == {"symbol": "TEST-USDT-SWAP", "timeframe": "5m", "limit": "2", "realtime": "1"}
        assert request["headers"].get("authorization") == "Bearer unit-test-token-not-real"
        # 兼容 {"klines": [...]} / 裸数组 / 字符串数字
        data_http.state["mode"] = "klines"
        assert source.get_historical("TEST-USDT-SWAP", "5m", 2) == rows[-2:]
        data_http.state["mode"] = "raw"
        assert source.get_realtime("TEST-USDT-SWAP", "5m", 2) == rows[-2:]
        data_http.state["rows"] = [
            {
                "time": str(row["time"]),
                "open": str(row["open"]),
                "high": str(row["high"]),
                "low": str(row["low"]),
                "close": str(row["close"]),
                "volume": str(row["volume"]),
            }
            for row in rows
        ]
        coerced = source.get_historical("TEST-USDT-SWAP", "5m", 2)
        assert coerced == rows[-2:]
        data_http.state["rows"] = rows
        data_http.state["mode"] = "data"
        # 响应校验：缺字段 / 结构非法 / 非 JSON
        bad_row = dict(rows[0])
        bad_row.pop("volume")
        data_http.state["rows"] = [bad_row]
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("TEST-USDT-SWAP", "5m", 1)
        assert excinfo.value.code == "DATA_INVALID"
        data_http.state["rows"] = rows
        data_http.state["mode"] = "bad_shape"
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("TEST-USDT-SWAP", "5m", 1)
        assert excinfo.value.code == "DATA_INVALID"
        data_http.state["mode"] = "bad_json"
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("TEST-USDT-SWAP", "5m", 1)
        assert excinfo.value.code == "DATA_INVALID"
        # HTTP 错误 → DATA_HTTP_ERROR；错误信息/异常不泄露 token
        data_http.state["mode"] = "http_error"
        with pytest.raises(DataSourceError) as excinfo:
            source.get_historical("TEST-USDT-SWAP", "5m", 1)
        assert excinfo.value.code == "DATA_HTTP_ERROR"
        assert "unit-test-token-not-real" not in str(excinfo.value)
        assert "unit-test-token-not-real" not in str(excinfo.value.to_dict())
        # 超时 → DATA_TIMEOUT
        fast = registry.create(
            "http",
            {"base_url": data_http.base_url, "klines_path": "/klines", "timeout_sec": 0.25, "token_env": "TRADINGFLOW_TEST_MARKET_TOKEN"},
            data_dir=tmp_path,
        )
        data_http.state["mode"] = "data"
        data_http.state["delay"] = 1.2
        started = time.time()
        with pytest.raises(DataSourceError) as excinfo:
            fast.get_historical("TEST-USDT-SWAP", "5m", 1)
        assert excinfo.value.code == "DATA_TIMEOUT"
        assert time.time() - started < 2.5
        data_http.state["delay"] = 0.0
        assert fast.get_historical("TEST-USDT-SWAP", "5m", 1) == rows[-1:]
        # 连接失败
        dead_port = free_port()
        dead = registry.create(
            "http", {"base_url": "http://127.0.0.1:%d" % dead_port, "timeout_sec": 0.5}, data_dir=tmp_path
        )
        with pytest.raises(DataSourceError) as excinfo:
            dead.get_historical("TEST-USDT-SWAP", "5m", 1)
        assert excinfo.value.code in ("DATA_CONNECTION_ERROR", "DATA_TIMEOUT")
        # 参数校验 / health
        with pytest.raises(DataSourceError):
            source.get_historical("TEST-USDT-SWAP", "2m", 1)
        with pytest.raises(DataSourceError):
            source.get_historical("TEST-USDT-SWAP", "5m", 1, end_time="not-a-number")
        health = source.health()
        assert health["ok"] is True and health["base_url"] == data_http.base_url
        assert source.source_id == "http"

    def test_plugin_auto_discovery_and_hot_reload(self, tmp_path):
        plugin_dir = tmp_path / "plugins" / "datasources"
        plugin_dir.mkdir(parents=True, exist_ok=True)
        feed_a_src = '''from tradingflow.datasources.base import KlineDataSource


class FeedA(KlineDataSource):
    source_id = "feed_a"
    display_name = "Feed A v1"
    description = "测试外部数据源"

    def __init__(self, config=None, symbols=None, data_dir=None, logger=None):
        super().__init__(config=config, symbols=symbols, data_dir=data_dir, logger=logger)
        self.connected = False
        self.seen_data_dir = str(data_dir) if data_dir is not None else None

    def connect(self):
        self.connected = True

    def get_historical(self, symbol, timeframe, limit=300, end_time=None):
        mult = float(self.config.get("mult", 1.0))
        rows = [
            {
                "time": 1000 * i,
                "open": 10.0 * mult,
                "high": 11.0 * mult,
                "low": 9.0 * mult,
                "close": 10.5 * mult,
                "volume": 5.0,
            }
            for i in range(1, 6)
        ]
        return rows[: max(1, int(limit))]
'''
        feed_b_src = '''from tradingflow.datasources.base import KlineDataSource


class FeedB(KlineDataSource):
    source_id = "feed_b"
    display_name = "Feed B"

    def get_historical(self, symbol, timeframe, limit=300, end_time=None):
        return [{"time": 7, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 1.0}]
'''
        registry = DataSourceRegistry(plugin_dirs=[plugin_dir])
        assert [item["id"] for item in registry.list_sources()] == ["synthetic", "jsonfile", "sqlite", "http", "okx"]
        # 新插件文件：无需 refresh，下一次 list_sources 自动出现
        (plugin_dir / "feed_a.py").write_text(feed_a_src, encoding="utf-8")
        sources = registry.list_sources()
        assert [item["id"] for item in sources][-1] == "feed_a"
        descriptor = sources[-1]
        assert descriptor["kind"] == "plugin" and descriptor["display_name"] == "Feed A v1"
        assert descriptor["is_demo"] is False and descriptor["plugin"] == "feed_a.py"
        # create：传入 config / symbols / data_dir / logger（registry 已归一化字符串 symbols）
        instance = registry.create(
            "feed_a", {"mult": 2.0}, symbols=["ETH-USDT-SWAP"], data_dir=tmp_path
        )
        assert instance.source_id == "feed_a"
        assert instance.connected is True
        assert instance.seen_data_dir == str(tmp_path)
        assert instance.list_symbols() == ["ETH-USDT-SWAP"]
        rows = instance.get_historical("ETH-USDT-SWAP", "5m", 3)
        assert [row["close"] for row in rows] == [21.0, 21.0, 21.0]
        # 修改插件（等长内容、默认值 1.0 → 9.0、显示名变化）：下一次调用即生效
        (plugin_dir / "feed_a.py").write_text(
            feed_a_src.replace('"mult", 1.0', '"mult", 9.0').replace("Feed A v1", "Feed A v2"),
            encoding="utf-8",
        )
        assert registry.list_sources()[-1]["display_name"] == "Feed A v2"
        reloaded = registry.create("feed_a", {}, symbols=[], data_dir=tmp_path)
        assert reloaded.get_historical("ETH-USDT-SWAP", "5m", 1)[0]["close"] == 94.5
        # 另一个插件新增 → 自动出现；坏插件不影响已有插件
        (plugin_dir / "feed_b.py").write_text(feed_b_src, encoding="utf-8")
        ids = [item["id"] for item in registry.list_sources()]
        assert "feed_b" in ids and "feed_a" in ids
        assert registry.create("feed_b", {}, data_dir=tmp_path).get_historical("X", "5m")[0]["close"] == 1.5
        (plugin_dir / "broken.py").write_text("this is not valid python !!!", encoding="utf-8")
        ids = [item["id"] for item in registry.list_sources()]
        assert "feed_a" in ids and "feed_b" in ids and "broken" not in ids
        assert any("broken.py" in key for key in registry.plugin_errors())
        # 修改成坏文件：保留上一可用版本（数据源不消失）
        (plugin_dir / "feed_a.py").write_text("raise RuntimeError('broken update')", encoding="utf-8")
        ids = [item["id"] for item in registry.list_sources()]
        assert "feed_a" in ids
        kept = registry.create("feed_a", {}, symbols=[], data_dir=tmp_path)
        assert kept.get_historical("ETH-USDT-SWAP", "5m", 1)[0]["close"] == 94.5
        assert registry.plugin_errors()
        # 修复 broken.py → 出现；删除 feed_b.py → 消失
        (plugin_dir / "broken.py").write_text(feed_b_src.replace("FeedB", "BrokenFeed").replace('"feed_b"', '"feed_c"'), encoding="utf-8")
        ids = [item["id"] for item in registry.list_sources()]
        assert "feed_c" in ids
        (plugin_dir / "feed_b.py").unlink()
        ids = [item["id"] for item in registry.list_sources()]
        assert "feed_b" not in ids
        assert registry.create("feed_c", {}, data_dir=tmp_path).source_id == "feed_c"
        # 删除剩余插件 → 恢复为 4 个内置数据源
        for name in ("feed_a.py", "broken.py"):
            (plugin_dir / name).unlink()
        assert [item["id"] for item in registry.list_sources()] == ["synthetic", "jsonfile", "sqlite", "http", "okx"]
        with pytest.raises(DataSourceError) as excinfo:
            registry.create("feed_a", {}, data_dir=tmp_path)
        assert excinfo.value.code == "DATA_SOURCE_NOT_FOUND"

    def test_plugin_id_colliding_with_builtin_is_ignored(self, tmp_path):
        plugin_dir = tmp_path / "plugins" / "datasources"
        plugin_dir.mkdir(parents=True, exist_ok=True)
        (plugin_dir / "shadow.py").write_text(
            '''from tradingflow.datasources.base import KlineDataSource


class Shadow(KlineDataSource):
    source_id = "synthetic"
    display_name = "Shadow Synthetic"

    def get_historical(self, symbol, timeframe, limit=300, end_time=None):
        return []
''',
            encoding="utf-8",
        )
        registry = DataSourceRegistry(plugin_dirs=[plugin_dir])
        sources = registry.list_sources()
        synthetic = next(item for item in sources if item["id"] == "synthetic")
        assert synthetic["kind"] == "builtin"
        assert [item["id"] for item in sources] == ["synthetic", "jsonfile", "sqlite", "http", "okx"]
        instance = registry.create("synthetic", {"seed": 1}, symbols=[], data_dir=tmp_path)
        assert instance.__class__.__name__ == "SyntheticDataSource"
        assert instance.get_historical("X", "5m", 3)
        assert "Shadow" not in type(instance).__name__
