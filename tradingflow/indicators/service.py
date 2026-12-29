"""指标服务：内置指标注册表 + 外部指标程序钩子（python_worker / command / http）。

外部指标协议
============
* 请求（JSON-RPC 2.0，单行 JSON）：``{"jsonrpc":"2.0","id":"1","method":"calculate","params":payload}``；
  ``payload = {"indicator","params","symbol","timeframe","klines"}``。
* 响应：``{"jsonrpc":"2.0","id":"1","result":{"values":[...],"meta":{...}}}`` 或 ``{"error":{...}}``。
* ``python_worker``：每次计算启动独立子进程，源码运行用
  ``[sys.executable, <root>/main.py, "--indicator-worker", <script>]``；冻结后
  ``[sys.executable, "--indicator-worker", <script>]``。若 main.py 尚不存在（或未声明该参数），
  回退到 ``[sys.executable, "-m", "tradingflow.indicators.worker", <script>]``，保证核心层可独立测试。
* ``command``：启动配置中的命令（字符串或数组），同样通过 stdin/stdout 走 JSONL。
* ``http``：向配置的 url POST 同一个 JSON-RPC 请求，响应体为 JSON。

配置热重载：每次公开调用检查 ``indicators.json`` 的 mtime/size；变化后重新加载 external 列表。
配置损坏时保留上一次成功加载的外部指标并记录日志，不拖垮内置指标。
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import shlex
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .builtin import BUILTIN_IDS, BUILTIN_SPECS, compute_builtin
from .errors import IndicatorError

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_INDICATOR_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_TRANSPORTS = ("python_worker", "command", "http")
_MISSING = object()
_DEFAULT_TIMEOUT = 8.0


def _coerce_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _normalize_param_schema(raw: Any) -> Optional[Dict[str, Any]]:
    """把外部配置里的参数描述规范成统一结构；非法返回 None。"""
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        return None
    ptype = raw.get("type") if raw.get("type") in ("int", "float", "select") else "float"
    spec: Dict[str, Any] = {
        "name": name,
        "label": str(raw.get("label") or name),
        "type": ptype,
    }
    if ptype == "select":
        options: List[Dict[str, Any]] = []
        raw_options = raw.get("options") or []
        if isinstance(raw_options, list):
            for option in raw_options:
                if isinstance(option, dict) and "value" in option:
                    options.append(
                        {"value": option["value"], "label": str(option.get("label") or option["value"])}
                    )
                elif isinstance(option, (str, int, float)) and not isinstance(option, bool):
                    options.append({"value": option, "label": str(option)})
        spec["options"] = options
        allowed = [option["value"] for option in options]
        default = raw.get("default")
        if default is None and allowed:
            default = allowed[0]
        spec["default"] = default if default in allowed else (allowed[0] if allowed else None)
        return spec
    for key in ("min", "max", "step"):
        if raw.get(key) is not None:
            numeric = _coerce_float(raw.get(key))
            if numeric is not None:
                spec[key] = int(numeric) if ptype == "int" else numeric
    if ptype == "int":
        default = raw.get("default")
        if default is None:
            default = spec.get("min", 0)
        numeric = _coerce_float(default)
        if numeric is None or not numeric.is_integer():
            spec["default"] = int(spec.get("min", 0)) if "min" in spec else 0
        else:
            spec["default"] = int(numeric)
    else:
        default = raw.get("default")
        if default is None:
            default = spec.get("min", 0.0)
        numeric = _coerce_float(default)
        spec["default"] = numeric if numeric is not None else 0.0
    return spec


class IndicatorService:
    """指标注册表与计算入口。线程安全；``indicators.json`` 变更自动热重载。"""

    def __init__(
        self,
        config_path: Any,
        search_dirs: Optional[Sequence[Any]] = None,
        logger: Any = None,
    ) -> None:
        self.config_path = Path(config_path)
        self.logger = logger
        self._lock = threading.RLock()
        self._loaded = False
        self._config_sig: Optional[Tuple[int, int]] = None
        self._external: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._load_error: Optional[str] = None
        self._closed = False
        self._main_worker_cache: Optional[Tuple[int, bool]] = None
        self._search_dirs = self._resolve_search_dirs(search_dirs)
        self._builtin_meta: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        for spec in BUILTIN_SPECS:
            self._builtin_meta[spec["id"]] = {
                "id": spec["id"],
                "name": spec["name"],
                "kind": "builtin",
                "description": spec["description"],
                "params": copy.deepcopy(spec["params"]),
                "transport": "builtin",
                "external_kind": None,
                "timeout_sec": None,
            }
        try:
            self._ensure_loaded()
        except Exception as exc:  # pragma: no cover - _load_config 内部已兜底
            self._load_error = str(exc)
            self._log("warning", f"指标配置加载失败: {exc}")

    # ------------------------------------------------------------------ 目录 / 日志
    @staticmethod
    def _expand_dir(directory: Path) -> List[Path]:
        try:
            expanded = directory.expanduser()
        except Exception:
            expanded = directory
        return [expanded / "plugins" / "indicators", expanded]

    def _default_search_dirs(self) -> List[Path]:
        try:
            cfg_dir = self.config_path.expanduser().resolve().parent
            data_dir = cfg_dir.parent
        except Exception:
            cfg_dir = _PROJECT_ROOT
            data_dir = _PROJECT_ROOT
        frozen = bool(getattr(sys, "frozen", False))
        root = Path(getattr(sys, "_MEIPASS", str(_PROJECT_ROOT))) if frozen else _PROJECT_ROOT
        app_dir = Path(sys.executable).resolve().parent if frozen else _PROJECT_ROOT
        # 约定顺序：data_dir/plugins/indicators、data_dir、resource_root、app_dir；
        # 额外兼容配置文件不在 <data_dir>/config/ 下的场景（把配置所在目录也作为候选）。
        return [
            data_dir / "plugins" / "indicators",
            data_dir,
            cfg_dir / "plugins" / "indicators",
            cfg_dir,
            root,
            app_dir,
        ]

    def _resolve_search_dirs(self, search_dirs: Optional[Sequence[Any]]) -> List[Path]:
        dirs: List[Path] = []
        if search_dirs is not None:
            raw_items: List[Any]
            if isinstance(search_dirs, (str, os.PathLike)):
                raw_items = [search_dirs]
            elif hasattr(search_dirs, "plugins_dir") and hasattr(search_dirs, "data_dir"):
                # 兼容直接传入 AppPaths 对象
                raw_items = [
                    Path(getattr(search_dirs, "plugins_dir")) / "indicators",
                    Path(getattr(search_dirs, "data_dir")),
                    Path(getattr(search_dirs, "resource_root")),
                    Path(getattr(search_dirs, "app_dir")),
                ]
            else:
                try:
                    raw_items = list(search_dirs)
                except TypeError:
                    raw_items = [search_dirs]
            for item in raw_items:
                if isinstance(item, os.PathLike) or isinstance(item, str):
                    dirs.extend(self._expand_dir(Path(item)))
        # 契约约定的四个默认位置始终作为兜底（显式 search_dirs 优先）。
        for directory in self._default_search_dirs():
            dirs.extend(self._expand_dir(directory))
        seen = set()
        out: List[Path] = []
        for directory in dirs:
            key = str(directory)
            if key in seen:
                continue
            seen.add(key)
            out.append(directory)
        return out

    def _log(self, level: str, message: str, data: Optional[Dict[str, Any]] = None) -> None:
        logger = self.logger
        if logger is None:
            return
        fn = getattr(logger, level, None)
        if fn is None:
            return
        payload: Dict[str, Any] = {"module": "indicators"}
        if data:
            payload.update(data)
        try:
            fn("indicators", message, payload)
        except TypeError:
            try:
                fn(message)
            except Exception:
                pass
        except Exception:
            pass

    # ------------------------------------------------------------------ 配置加载 / 热重载
    def _read_config_bytes(self) -> Tuple[Optional[str], Optional[bytes]]:
        """返回 (内容摘要, 原始字节)；文件不存在时为 (None, None)。

        用内容摘要而非 mtime 判断变化：即使同一秒内写入等长内容也能触发热重载。
        """
        try:
            raw = self.config_path.read_bytes()
        except OSError:
            return None, None
        return hashlib.sha1(raw).hexdigest(), raw

    def _ensure_loaded(self) -> None:
        with self._lock:
            sig, raw = self._read_config_bytes()
            if not self._loaded or sig != self._config_sig:
                self._load_config(sig, raw)

    def _load_config(self, sig: Optional[str], raw: Optional[bytes] = None) -> None:
        self._loaded = True
        self._config_sig = sig
        if sig is None:
            if self._external:
                self._log("info", "指标配置已移除，外部指标已清空")
            self._external = OrderedDict()
            self._load_error = None
            return
        try:
            if raw is None:
                raw = self.config_path.read_bytes()
            raw_obj = json.loads(raw.decode("utf-8-sig"))
        except Exception as exc:
            self._load_error = f"指标配置解析失败: {exc}"
            self._log("warning", self._load_error, {"path": str(self.config_path)})
            return
        if not isinstance(raw_obj, dict):
            self._load_error = "指标配置必须是 JSON 对象"
            self._log("warning", self._load_error, {"path": str(self.config_path)})
            return
        raw_external = raw_obj.get("external", [])
        if raw_external is None:
            raw_external = []
        if not isinstance(raw_external, list):
            self._load_error = "指标配置的 external 字段必须是数组"
            self._log("warning", self._load_error)
            return
        new_external: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        seen = set(BUILTIN_IDS)
        for index, item in enumerate(raw_external):
            meta, error = self._build_external_meta(item, index, seen)
            if error:
                self._log("warning", error, {"index": index})
                continue
            new_external[meta["id"]] = meta
            seen.add(meta["id"])
        self._external = new_external
        self._load_error = None

    def _build_external_meta(
        self, item: Any, index: int, seen: set
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        if not isinstance(item, dict):
            return None, f"外部指标 external[{index}] 必须是对象"
        ind_id = str(item.get("id") or "").strip()
        if not _INDICATOR_ID_RE.match(ind_id):
            return None, f"外部指标 external[{index}] 的 id 非法: {ind_id!r}"
        if ind_id in seen:
            return None, f"外部指标 id 重复或与内置指标冲突: {ind_id}"
        kind = item.get("kind")
        if kind is None:
            if item.get("script"):
                kind = "python_worker"
            elif item.get("command"):
                kind = "command"
            elif item.get("url"):
                kind = "http"
        if kind not in _TRANSPORTS:
            return None, f"外部指标 {ind_id} 的 kind 非法（应为 python_worker / command / http）"
        script = item.get("script")
        command = item.get("command")
        url = item.get("url")
        if kind == "python_worker" and not (isinstance(script, str) and script.strip()):
            return None, f"外部指标 {ind_id} 缺少 script"
        if kind == "command" and not (
            (isinstance(command, (str, list)) and command)
            or (isinstance(script, str) and script.strip())
        ):
            return None, f"外部指标 {ind_id} 缺少 command"
        if kind == "http" and not (isinstance(url, str) and url.strip()):
            return None, f"外部指标 {ind_id} 缺少 url"
        raw_params = item.get("params")
        if raw_params is None:
            raw_params = []
        if not isinstance(raw_params, list):
            return None, f"外部指标 {ind_id} 的 params 必须是数组"
        params: List[Dict[str, Any]] = []
        names = set()
        for p_index, raw_param in enumerate(raw_params):
            schema = _normalize_param_schema(raw_param)
            if schema is None:
                return None, f"外部指标 {ind_id} 的参数定义非法（第 {p_index + 1} 项）"
            if schema["name"] in names:
                return None, f"外部指标 {ind_id} 的参数名重复: {schema['name']}"
            names.add(schema["name"])
            params.append(schema)
        timeout = _coerce_float(item.get("timeout_sec"))
        if timeout is None or timeout <= 0:
            timeout = _DEFAULT_TIMEOUT
        timeout = max(0.1, min(timeout, 300.0))
        hook: Dict[str, Any] = {
            "kind": kind,
            "script": script.strip() if isinstance(script, str) else None,
            "command": command,
            "url": url.strip() if isinstance(url, str) else None,
            "token_env": item.get("token_env"),
            "cwd": item.get("cwd"),
            "headers": item.get("headers") if isinstance(item.get("headers"), dict) else None,
        }
        meta: Dict[str, Any] = {
            "id": ind_id,
            "name": str(item.get("name") or ind_id),
            "kind": "external",
            "description": str(item.get("description") or ""),
            "params": params,
            "transport": kind,
            "external_kind": kind,
            "timeout_sec": timeout,
            "_hook": hook,
        }
        return meta, None

    def refresh(self) -> None:
        """强制重新读取 ``indicators.json``（通常无需手动调用，mtime 自动触发）。"""
        with self._lock:
            sig, raw = self._read_config_bytes()
            self._load_config(sig, raw)

    def close(self) -> None:
        """释放资源。当前实现不持有长连接/常驻子进程，幂等。"""
        self._closed = True

    # ------------------------------------------------------------------ 查询
    def _lookup(self, indicator_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            builtin = self._builtin_meta.get(indicator_id)
            if builtin is not None:
                return builtin
            return self._external.get(indicator_id)

    @staticmethod
    def _public(meta: Dict[str, Any]) -> Dict[str, Any]:
        return {
            key: copy.deepcopy(value)
            for key, value in meta.items()
            if not str(key).startswith("_")
        }

    def list_indicators(self) -> List[Dict[str, Any]]:
        self._ensure_loaded()
        with self._lock:
            metas = list(self._builtin_meta.values()) + list(self._external.values())
            return [self._public(meta) for meta in metas]

    def get_indicator(self, indicator_id: str) -> Optional[Dict[str, Any]]:
        self._ensure_loaded()
        meta = self._lookup(str(indicator_id))
        return self._public(meta) if meta is not None else None

    # ------------------------------------------------------------------ 参数校验
    def validate_params(self, indicator_id: str, params: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """返回补全默认值并规范类型后的参数；非法抛 ``IndicatorError``。"""
        if not isinstance(indicator_id, str) or not indicator_id.strip():
            raise IndicatorError("指标 id 不能为空", code="INDICATOR_NOT_FOUND")
        indicator_id = indicator_id.strip()
        self._ensure_loaded()
        meta = self._lookup(indicator_id)
        if meta is None:
            raise IndicatorError(
                f"未知指标: {indicator_id}", code="INDICATOR_NOT_FOUND", indicator_id=indicator_id
            )
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise IndicatorError(
                f"指标 {indicator_id} 的参数必须是对象", code="PARAM_INVALID", indicator_id=indicator_id
            )
        schema: List[Dict[str, Any]] = meta.get("params") or []
        known = {spec["name"] for spec in schema}
        for key in params:
            if key not in known:
                raise IndicatorError(
                    f"指标 {indicator_id} 不支持参数：{key}（可用参数：{', '.join(sorted(known)) or '无'}）",
                    code="PARAM_INVALID",
                    indicator_id=indicator_id,
                )
        normalized: Dict[str, Any] = {}
        for spec in schema:
            name = spec["name"]
            provided = params.get(name, _MISSING)
            if provided is _MISSING or provided is None:
                provided = spec.get("default")
            normalized[name] = self._coerce_param(indicator_id, spec, provided)
        self._check_cross_params(indicator_id, normalized)
        return normalized

    def _coerce_param(self, indicator_id: str, spec: Dict[str, Any], value: Any) -> Any:
        name = spec["name"]
        label = spec.get("label") or name
        ptype = spec.get("type", "float")

        def fail(reason: str) -> IndicatorError:
            return IndicatorError(
                f"指标 {indicator_id} 的参数 {name}（{label}）{reason}",
                code="PARAM_INVALID",
                details={"param": name, "value": value},
                indicator_id=indicator_id,
            )

        if ptype == "select":
            options = spec.get("options") or []
            allowed = [option.get("value") for option in options]
            if value in allowed:
                return value
            for option in allowed:
                if str(option) == str(value):
                    return option
            raise fail(f"取值非法：{value!r}，可选：{', '.join(str(item) for item in allowed)}")

        if ptype == "int":
            if isinstance(value, bool):
                raise fail("必须是整数")
            if isinstance(value, int):
                out_int = value
            elif isinstance(value, float):
                if not math.isfinite(value) or not value.is_integer():
                    raise fail("必须是整数")
                out_int = int(value)
            elif isinstance(value, str):
                text = value.strip()
                try:
                    out_int = int(text)
                except ValueError:
                    try:
                        numeric = float(text)
                    except ValueError:
                        raise fail("必须是整数")
                    if not math.isfinite(numeric) or not numeric.is_integer():
                        raise fail("必须是整数")
                    out_int = int(numeric)
            else:
                raise fail("必须是整数")
            if spec.get("min") is not None and out_int < spec["min"]:
                raise fail(f"超出范围：最小 {spec['min']}，当前 {out_int}")
            if spec.get("max") is not None and out_int > spec["max"]:
                raise fail(f"超出范围：最大 {spec['max']}，当前 {out_int}")
            return out_int

        if isinstance(value, bool):
            raise fail("必须是数字")
        try:
            out_float = float(value)
        except (TypeError, ValueError):
            raise fail("必须是数字")
        if not math.isfinite(out_float):
            raise fail("必须是有限数字")
        if spec.get("min") is not None and out_float < float(spec["min"]):
            raise fail(f"超出范围：最小 {spec['min']}，当前 {out_float:g}")
        if spec.get("max") is not None and out_float > float(spec["max"]):
            raise fail(f"超出范围：最大 {spec['max']}，当前 {out_float:g}")
        return out_float

    @staticmethod
    def _check_cross_params(indicator_id: str, params: Dict[str, Any]) -> None:
        if indicator_id == "macd_hist":
            if params.get("fast", 0) >= params.get("slow", 0):
                raise IndicatorError(
                    f"MACD 参数非法：fast（{params.get('fast')}）必须小于 slow（{params.get('slow')}）",
                    code="PARAM_INVALID",
                    indicator_id=indicator_id,
                )

    # ------------------------------------------------------------------ 计算
    def compute(
        self,
        factor: Dict[str, Any],
        klines: List[Dict[str, Any]],
        context: Optional[Dict[str, Any]] = None,
    ) -> List[Optional[float]]:
        """按因子定义计算指标，返回与 K 线等长的 ``list[float | None]``。"""
        if isinstance(factor, str):
            factor = {"indicator": factor}
        if not isinstance(factor, dict):
            raise IndicatorError("因子配置必须是对象", code="FACTOR_INVALID")
        indicator_id = factor.get("indicator") or factor.get("indicator_id")
        if not isinstance(indicator_id, str) or not indicator_id.strip():
            raise IndicatorError("因子缺少 indicator 字段", code="FACTOR_INVALID")
        indicator_id = indicator_id.strip()
        params = self.validate_params(indicator_id, factor.get("params"))
        self._ensure_loaded()
        meta = self._lookup(indicator_id)
        if meta is None:
            raise IndicatorError(
                f"未知指标: {indicator_id}", code="INDICATOR_NOT_FOUND", indicator_id=indicator_id
            )
        kind = meta["kind"]
        factor_kind = factor.get("kind")
        if factor_kind is not None:
            allowed = {kind}
            if meta.get("transport"):
                allowed.add(meta["transport"])
            if factor_kind not in allowed:
                raise IndicatorError(
                    f"因子 kind={factor_kind!r} 与指标 {indicator_id} 的注册类型 {kind!r} 不一致",
                    code="INDICATOR_KIND_MISMATCH",
                    details={"expected": kind, "got": factor_kind},
                    indicator_id=indicator_id,
                )
        if klines is None:
            raise IndicatorError("K 线数据不能为空", code="DATA_INVALID", indicator_id=indicator_id)
        if not isinstance(klines, (list, tuple)):
            raise IndicatorError("K 线数据必须是数组", code="DATA_INVALID", indicator_id=indicator_id)
        bars = list(klines)
        if kind == "builtin":
            values = compute_builtin(indicator_id, params, bars)
        else:
            ctx = context if isinstance(context, dict) else {}
            symbol = ctx.get("symbol", factor.get("symbol"))
            timeframe = ctx.get("timeframe", factor.get("timeframe"))
            values = self._compute_external(meta, indicator_id, params, bars, symbol, timeframe)
        return self._validate_values(values, len(bars), indicator_id)

    @staticmethod
    def _validate_values(values: Any, expected: int, indicator_id: str) -> List[Optional[float]]:
        if not isinstance(values, (list, tuple)):
            raise IndicatorError(
                f"指标 {indicator_id} 的返回值必须是数组（或 values 数组）",
                code="EXTERNAL_PROTOCOL",
                indicator_id=indicator_id,
            )
        if len(values) != expected:
            raise IndicatorError(
                f"指标 {indicator_id} 返回长度不符：期望 {expected}，实际 {len(values)}",
                code="EXTERNAL_PROTOCOL",
                details={"expected": expected, "actual": len(values)},
                indicator_id=indicator_id,
            )
        out: List[Optional[float]] = []
        for index, item in enumerate(values):
            if item is None:
                out.append(None)
                continue
            if isinstance(item, bool):
                raise IndicatorError(
                    f"指标 {indicator_id} 的返回值非法：第 {index + 1} 项不是数字",
                    code="EXTERNAL_PROTOCOL",
                    indicator_id=indicator_id,
                )
            try:
                numeric = float(item)
            except (TypeError, ValueError):
                raise IndicatorError(
                    f"指标 {indicator_id} 的返回值非法：第 {index + 1} 项不是数字",
                    code="EXTERNAL_PROTOCOL",
                    indicator_id=indicator_id,
                )
            if not math.isfinite(numeric):
                raise IndicatorError(
                    f"指标 {indicator_id} 的返回值非法：第 {index + 1} 项不是有限数字",
                    code="EXTERNAL_PROTOCOL",
                    indicator_id=indicator_id,
                )
            out.append(numeric)
        return out

    # ------------------------------------------------------------------ 外部钩子
    def _main_supports_worker(self, main_py: Path) -> bool:
        try:
            mtime = main_py.stat().st_mtime_ns
        except OSError:
            return False
        cached = self._main_worker_cache
        if cached is not None and cached[0] == mtime:
            return cached[1]
        try:
            text = main_py.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        supported = "--indicator-worker" in text or "run_indicator_worker" in text
        self._main_worker_cache = (mtime, supported)
        return supported

    def _script_bases(self) -> List[Path]:
        bases: List[Path] = []
        seen = set()
        for directory in self._search_dirs:
            for base in (directory / "plugins" / "indicators", directory):
                key = str(base)
                if key in seen:
                    continue
                seen.add(key)
                bases.append(base)
        return bases

    def _resolve_script(self, script: str) -> Optional[Path]:
        raw = Path(os.path.expandvars(str(script))).expanduser()
        try:
            if raw.is_absolute():
                return raw.resolve() if raw.is_file() else None
        except OSError:
            return None
        for base in self._script_bases():
            candidate = base / raw
            try:
                if candidate.is_file():
                    return candidate.resolve()
            except OSError:
                continue
        return None

    def _resolve_worker_script(self, hook: Dict[str, Any]) -> str:
        script = hook.get("script")
        if not script:
            raise IndicatorError("外部指标缺少 script", code="EXTERNAL_NOT_FOUND")
        script_path = self._resolve_script(script)
        if script_path is None:
            raise IndicatorError(
                f"找不到外部指标脚本：{script}（搜索目录：{', '.join(str(d) for d in self._search_dirs)}）",
                code="EXTERNAL_NOT_FOUND",
                details={"script": script},
            )
        return str(script_path)

    def _build_worker_command(self, hook: Dict[str, Any]) -> Tuple[List[str], Path]:
        script_path = self._resolve_worker_script(hook)
        frozen = bool(getattr(sys, "frozen", False))
        if frozen:
            root = Path(getattr(sys, "_MEIPASS", str(_PROJECT_ROOT)))
            return [sys.executable, "--indicator-worker", script_path], root
        main_py = _PROJECT_ROOT / "main.py"
        if main_py.is_file() and self._main_supports_worker(main_py):
            return [sys.executable, str(main_py), "--indicator-worker", script_path], _PROJECT_ROOT
        # 兼容：main.py 尚未就绪时用模块入口，协议与 main.py --indicator-worker 完全一致。
        return [sys.executable, "-m", "tradingflow.indicators.worker", script_path], _PROJECT_ROOT

    def _build_command(self, hook: Dict[str, Any]) -> Tuple[List[str], Path]:
        script_path: Optional[str] = None
        raw_script = hook.get("script")
        if isinstance(raw_script, str) and raw_script.strip():
            resolved = self._resolve_script(raw_script)
            if resolved is None:
                raise IndicatorError(
                    f"找不到外部指标脚本：{raw_script}", code="EXTERNAL_NOT_FOUND"
                )
            script_path = str(resolved)
        command = hook.get("command")
        if command is None and script_path is not None:
            command = [sys.executable, script_path]
        if isinstance(command, str):
            text = command
            if script_path is not None:
                text = text.replace("{script}", script_path)
            try:
                argv = shlex.split(text, posix=(os.name != "nt"))
            except ValueError as exc:
                raise IndicatorError(
                    f"外部指标 command 解析失败：{exc}", code="EXTERNAL_CONFIG_INVALID"
                )
            if os.name == "nt":
                argv = [arg[1:-1] if len(arg) >= 2 and arg[0] == arg[-1] == '"' else arg for arg in argv]
        elif isinstance(command, list):
            argv = []
            for arg in command:
                text = str(arg)
                if script_path is not None:
                    text = text.replace("{script}", script_path)
                argv.append(text)
        else:
            raise IndicatorError("外部指标 command 必须是字符串或数组", code="EXTERNAL_CONFIG_INVALID")
        if not argv:
            raise IndicatorError("外部指标 command 不能为空", code="EXTERNAL_CONFIG_INVALID")
        return argv, _PROJECT_ROOT

    def _process_cwd(self, hook: Dict[str, Any], default: Path) -> Path:
        cwd = hook.get("cwd")
        if isinstance(cwd, str) and cwd.strip():
            path = Path(os.path.expandvars(cwd)).expanduser()
            if path.is_absolute():
                return path
            candidate = default / path
            if candidate.is_dir():
                return candidate
        return default

    def _run_process(
        self,
        argv: List[str],
        request: Dict[str, Any],
        timeout: float,
        indicator_id: str,
        cwd: Path,
    ) -> Tuple[str, str, int]:
        try:
            body = json.dumps(request, ensure_ascii=False, allow_nan=False) + "\n"
        except (TypeError, ValueError) as exc:
            raise IndicatorError(
                f"外部指标 {indicator_id} 的请求无法序列化：{exc}",
                code="EXTERNAL_PROTOCOL",
                indicator_id=indicator_id,
            )
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        existing = env.get("PYTHONPATH") or ""
        parts = [str(_PROJECT_ROOT)]
        if existing:
            parts.append(existing)
        env["PYTHONPATH"] = os.pathsep.join(parts)
        kwargs: Dict[str, Any] = {
            "input": body.encode("utf-8"),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "timeout": timeout,
            "cwd": str(cwd),
            "env": env,
        }
        if os.name == "nt":
            kwargs["creationflags"] = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            proc = subprocess.run(argv, **kwargs)
        except subprocess.TimeoutExpired as exc:
            raise IndicatorError(
                f"外部指标 {indicator_id} 执行超时（{timeout:g} 秒）",
                code="EXTERNAL_TIMEOUT",
                details={"timeout_sec": timeout},
                indicator_id=indicator_id,
            )
        except FileNotFoundError as exc:
            raise IndicatorError(
                f"无法启动外部指标 {indicator_id}：命令或解释器不存在",
                code="EXTERNAL_FAILED",
                details={"error": str(exc)},
                indicator_id=indicator_id,
            )
        except OSError as exc:
            raise IndicatorError(
                f"无法启动外部指标 {indicator_id}：{exc}",
                code="EXTERNAL_FAILED",
                details={"error": str(exc)},
                indicator_id=indicator_id,
            )
        stdout = proc.stdout.decode("utf-8", errors="replace") if proc.stdout else ""
        stderr = proc.stderr.decode("utf-8", errors="replace") if proc.stderr else ""
        return stdout, stderr, int(proc.returncode if proc.returncode is not None else 0)

    def _parse_response(self, stdout: str, stderr: str, returncode: int, indicator_id: str) -> Any:
        candidates: List[Dict[str, Any]] = []

        def consider(text: str) -> None:
            text = text.strip()
            if not text:
                return
            try:
                obj = json.loads(text)
            except Exception:
                return
            if isinstance(obj, dict) and ("result" in obj or "error" in obj):
                candidates.append(obj)

        consider(stdout)
        if not candidates:
            for line in stdout.splitlines():
                consider(line)
        chosen: Optional[Dict[str, Any]] = None
        for candidate in candidates:
            if str(candidate.get("id")) == "1":
                chosen = candidate
                break
        if chosen is None and candidates:
            chosen = candidates[-1]
        if chosen is None:
            snippet = (stderr or stdout or "").strip()
            if snippet:
                snippet = snippet[-500:]
            message = f"外部指标 {indicator_id} 返回了无法解析的响应"
            if snippet:
                message += f"：{snippet}"
            raise IndicatorError(
                message,
                code="EXTERNAL_PROTOCOL",
                details={
                    "exit_code": returncode,
                    "stderr": (stderr or "")[-1000:],
                    "stdout": (stdout or "")[-1000:],
                },
                indicator_id=indicator_id,
            )
        if chosen.get("error") is not None:
            error = chosen.get("error")
            if isinstance(error, dict):
                error_message = str(error.get("message") or error)
                rpc_code = error.get("code")
            else:
                error_message = str(error)
                rpc_code = None
            raise IndicatorError(
                f"外部指标 {indicator_id} 计算失败：{error_message}",
                code="EXTERNAL_ERROR",
                details={"rpc_error": error, "rpc_code": rpc_code, "exit_code": returncode},
                indicator_id=indicator_id,
            )
        result = chosen.get("result")
        if isinstance(result, dict):
            if "values" not in result:
                raise IndicatorError(
                    f"外部指标 {indicator_id} 的响应缺少 result.values",
                    code="EXTERNAL_PROTOCOL",
                    details={"result_keys": sorted(result.keys())[:20]},
                    indicator_id=indicator_id,
                )
            return result.get("values")
        return result

    def _call_http(
        self, hook: Dict[str, Any], request: Dict[str, Any], timeout: float, indicator_id: str
    ) -> Any:
        url = hook.get("url")
        if not isinstance(url, str) or not url:
            raise IndicatorError(
                f"外部指标 {indicator_id} 缺少 url", code="EXTERNAL_CONFIG_INVALID"
            )
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "TradingFlow/1.0 (indicator-http)",
        }
        token_env = hook.get("token_env")
        if isinstance(token_env, str) and token_env:
            token = os.environ.get(token_env)
            if token:
                headers["Authorization"] = "Bearer " + token
        extra_headers = hook.get("headers")
        if isinstance(extra_headers, dict):
            for key, value in extra_headers.items():
                if isinstance(key, str) and key:
                    headers[key] = str(value)
        try:
            body = json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise IndicatorError(
                f"外部指标 {indicator_id} 的请求无法序列化：{exc}",
                code="EXTERNAL_PROTOCOL",
                indicator_id=indicator_id,
            )
        http_request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(http_request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise IndicatorError(
                f"外部指标 {indicator_id} 的 HTTP 服务返回错误状态 {exc.code}",
                code="EXTERNAL_HTTP_ERROR",
                details={"status": exc.code},
                indicator_id=indicator_id,
            )
        except (socket.timeout, TimeoutError):
            raise IndicatorError(
                f"外部指标 {indicator_id} 的 HTTP 请求超时（{timeout:g} 秒）",
                code="EXTERNAL_TIMEOUT",
                details={"timeout_sec": timeout},
                indicator_id=indicator_id,
            )
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise IndicatorError(
                    f"外部指标 {indicator_id} 的 HTTP 请求超时（{timeout:g} 秒）",
                    code="EXTERNAL_TIMEOUT",
                    details={"timeout_sec": timeout},
                    indicator_id=indicator_id,
                )
            raise IndicatorError(
                f"无法连接外部指标 {indicator_id} 的 HTTP 服务：{reason}",
                code="EXTERNAL_CONNECTION_ERROR",
                details={"error": str(reason)},
                indicator_id=indicator_id,
            )
        except OSError as exc:
            raise IndicatorError(
                f"外部指标 {indicator_id} 的 HTTP 请求失败：{exc}",
                code="EXTERNAL_CONNECTION_ERROR",
                details={"error": str(exc)},
                indicator_id=indicator_id,
            )
        text = raw.decode("utf-8", errors="replace") if raw else ""
        return self._parse_response(text, "", 0, indicator_id)

    def _compute_external(
        self,
        meta: Dict[str, Any],
        indicator_id: str,
        params: Dict[str, Any],
        klines: List[Dict[str, Any]],
        symbol: Any,
        timeframe: Any,
    ) -> Any:
        hook = meta.get("_hook") or {}
        transport = meta.get("transport")
        timeout = float(meta.get("timeout_sec") or _DEFAULT_TIMEOUT)
        payload = {
            "indicator": indicator_id,
            "params": params,
            "symbol": symbol,
            "timeframe": timeframe,
            "klines": klines,
        }
        request = {"jsonrpc": "2.0", "id": "1", "method": "calculate", "params": payload}
        if transport == "http":
            return self._call_http(hook, request, timeout, indicator_id)
        if transport == "python_worker":
            argv, default_cwd = self._build_worker_command(hook)
        elif transport == "command":
            argv, default_cwd = self._build_command(hook)
        else:  # pragma: no cover - 加载时已限制
            raise IndicatorError(
                f"外部指标 {indicator_id} 的 kind 非法：{transport}",
                code="EXTERNAL_CONFIG_INVALID",
                indicator_id=indicator_id,
            )
        cwd = self._process_cwd(hook, default_cwd)
        stdout, stderr, returncode = self._run_process(argv, request, timeout, indicator_id, cwd)
        return self._parse_response(stdout, stderr, returncode, indicator_id)

    # ------------------------------------------------------------------ 调试辅助
    def last_load_error(self) -> Optional[str]:
        """最近一次配置加载错误（成功加载后为 None）。"""
        with self._lock:
            return self._load_error


__all__ = ["IndicatorService"]
