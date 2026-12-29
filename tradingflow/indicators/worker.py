"""外部 Python 指标程序的 JSONL 工作进程。

由 ``main.py --indicator-worker <script>`` 调用::

    from tradingflow.indicators.worker import run_indicator_worker
    raise SystemExit(run_indicator_worker(args.indicator_worker))

协议（stdin/stdout 每行一个 JSON）::

    请求: {"jsonrpc":"2.0","id":"1","method":"calculate","params":{...}}
    成功: {"jsonrpc":"2.0","id":"1","result":{"values":[...],"meta":{...}}}
    失败: {"jsonrpc":"2.0","id":"1","error":{"code":-32000,"message":"..."}}

脚本只需提供 ``calculate(payload) -> list | {"values": list, "meta": dict}``；
payload 为 ``{"indicator","params","symbol","timeframe","klines"}``。
脚本自行 print 的内容会被重定向到 stderr，避免污染 JSONL 协议。
本模块只依赖标准库，可被独立调用（``python -m tradingflow.indicators.worker <script>``）。
"""
from __future__ import annotations

import json
import math
import sys
import traceback
import types
from typing import Any, Dict, List, Optional, Tuple


def _reconfigure_stdio() -> None:
    """尽量把标准流切到 UTF-8，避免 Windows 管道默认 GBK 导致中文报错。"""
    for name, kwargs in (
        ("stdin", {"encoding": "utf-8", "errors": "replace"}),
        ("stdout", {"encoding": "utf-8", "errors": "replace", "newline": "\n"}),
        ("stderr", {"encoding": "utf-8", "errors": "replace"}),
    ):
        stream = getattr(sys, name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(**kwargs)
            except Exception:
                pass


def _load_calculate(script_path: str):
    """加载外部脚本并返回其 ``calculate`` 可调用对象。

    直接读取源码 ``compile`` + ``exec``，不走 .pyc 缓存：每次调用都是新子进程，
    即使脚本在同一秒内被修改且文件大小不变，也能读到最新代码。
    """
    import os

    path = os.path.abspath(os.path.expanduser(script_path))
    if not os.path.isfile(path):
        raise FileNotFoundError(f"指标脚本不存在: {path}")
    script_dir = os.path.dirname(path)
    if script_dir and script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    module_name = "tradingflow_external_indicator_" + str(abs(hash(path)) % (10**12))
    with open(path, "r", encoding="utf-8-sig") as handle:
        source = handle.read()
    code = compile(source, path, "exec")
    module = types.ModuleType(module_name)
    module.__file__ = path
    module.__package__ = ""
    sys.modules[module_name] = module
    try:
        exec(code, module.__dict__)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    calculate = getattr(module, "calculate", None)
    if not callable(calculate):
        raise AttributeError("指标脚本必须提供可调用的 calculate(payload) 函数")
    return calculate


def _normalize_result(out: Any) -> Dict[str, Any]:
    """把脚本返回值规范成 ``{"values":[...]}``（长度由调用方校验）。"""
    values: Any = out
    meta: Any = None
    if isinstance(out, dict):
        if "values" not in out:
            raise ValueError("脚本返回的对象必须包含 values 字段")
        values = out.get("values")
        meta = out.get("meta")
    if not isinstance(values, (list, tuple)):
        raise ValueError("脚本返回的 values 必须是数组")
    clean: List[Optional[float]] = []
    for index, item in enumerate(values):
        if item is None:
            clean.append(None)
            continue
        if isinstance(item, bool):
            raise ValueError(f"values 第 {index + 1} 项不是数字: {item!r}")
        try:
            numeric = float(item)
        except (TypeError, ValueError):
            raise ValueError(f"values 第 {index + 1} 项不是数字: {item!r}")
        if not math.isfinite(numeric):
            raise ValueError(f"values 第 {index + 1} 项不是有限数字: {item!r}")
        clean.append(numeric)
    result: Dict[str, Any] = {"values": clean}
    if meta is not None:
        result["meta"] = meta
    return result


def _error_response(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": int(code), "message": str(message)},
    }


def _handle_request(request: Any, calculate: Any, load_error: Optional[str]) -> Dict[str, Any]:
    if not isinstance(request, dict):
        return _error_response(None, -32600, "无效请求：必须是 JSON 对象")
    req_id = request.get("id")
    method = request.get("method", "calculate")
    if method != "calculate":
        return _error_response(req_id, -32601, f"不支持的方法: {method}")
    if load_error is not None or calculate is None:
        return _error_response(req_id, -32000, f"指标脚本加载失败: {load_error}")
    params = request.get("params")
    if not isinstance(params, dict):
        return _error_response(req_id, -32602, "params 必须是对象")
    payload: Dict[str, Any] = {
        "indicator": params.get("indicator"),
        "params": params.get("params") if isinstance(params.get("params"), dict) else {},
        "symbol": params.get("symbol"),
        "timeframe": params.get("timeframe"),
        "klines": params.get("klines") if isinstance(params.get("klines"), list) else [],
    }
    try:
        # 脚本的 print 一律去 stderr，保持 stdout 只有 JSON-RPC 响应。
        with _redirect_stdout(sys.stderr):
            output = calculate(payload)
        result = _normalize_result(output)
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:  # 脚本异常 → JSON-RPC error（含可读信息）
        detail = f"{type(exc).__name__}: {exc}"
        try:
            sys.stderr.write("[tradingflow-indicator-worker] calculate 失败\n")
            sys.stderr.write(traceback.format_exc())
            sys.stderr.flush()
        except Exception:
            pass
        return _error_response(req_id, -32000, detail)


class _redirect_stdout:
    """轻量 redirect_stdout（避免 import contextlib 之外无谓依赖）。"""

    def __init__(self, target: Any) -> None:
        self._target = target
        self._saved: Any = None

    def __enter__(self):
        self._saved = sys.stdout
        sys.stdout = self._target
        return self

    def __exit__(self, exc_type, exc, tb):
        sys.stdout = self._saved
        return False


def run_indicator_worker(script_path: str) -> int:
    """读取 stdin 上的 JSONL 请求，加载 ``script_path`` 并逐条响应。返回进程退出码。"""
    _reconfigure_stdio()
    calculate: Any = None
    load_error: Optional[str] = None
    try:
        calculate = _load_calculate(str(script_path))
    except Exception as exc:
        load_error = f"{type(exc).__name__}: {exc}"
        try:
            sys.stderr.write(f"[tradingflow-indicator-worker] 无法加载指标脚本 {script_path}: {load_error}\n")
            sys.stderr.flush()
        except Exception:
            pass

    handled = 0
    while True:
        try:
            line = sys.stdin.readline()
        except Exception:
            break
        if line == "":
            break
        line = line.strip()
        if not line:
            continue
        handled += 1
        try:
            request = json.loads(line)
        except Exception as exc:
            response = _error_response(None, -32700, f"无法解析 JSON 请求: {exc}")
        else:
            response = _handle_request(request, calculate, load_error)
        try:
            text = json.dumps(response, ensure_ascii=False, allow_nan=False)
        except Exception as exc:  # meta 不可序列化等
            req_id = response.get("id") if isinstance(response, dict) else None
            text = json.dumps(
                _error_response(req_id, -32000, f"响应无法序列化: {exc}"),
                ensure_ascii=False,
            )
        try:
            sys.stdout.write(text + "\n")
            sys.stdout.flush()
        except Exception:
            break
    if load_error is not None and handled == 0:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover - 由 main.py / 测试触发
    if len(sys.argv) < 2:
        sys.stderr.write("用法: python -m tradingflow.indicators.worker <script.py>\n")
        raise SystemExit(2)
    raise SystemExit(run_indicator_worker(sys.argv[1]))


__all__ = ["run_indicator_worker"]
