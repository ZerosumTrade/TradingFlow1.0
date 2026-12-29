"""交易所适配器包与注册表（内置 paper/okx + 外部插件热加载）。

用法::

    from tradingflow.adapters import ExchangeRegistry

    registry = ExchangeRegistry(
        plugin_dirs=[paths.plugins_dir / "exchanges"],
        logger=logger,
        config_dir=paths.config_dir,   # OKX 读取 secrets.local.json 需要
        data_dir=paths.data_dir,
    )
    meta = registry.list_adapters()
    adapter = registry.create("paper", merged_config, symbols, logger=logger)
    adapter.connect()                  # create 不会自动 connect

外部插件：``<data_dir>/plugins/exchanges/*.py``，定义 ``ExchangeAdapter`` 子类并设置
类属性 ``adapter_id``（另可设 ``display_name`` / ``environment`` / ``is_simulated`` /
``is_real_money`` / ``description`` / ``supports_websocket``）。扫描 mtime，文件新增/
修改/删除后 ``list_adapters()``、``create()`` 或显式 ``refresh()`` 即自动生效，无需重启。
插件加载失败只记录日志，不影响内置适配器与其它插件。
"""
from __future__ import annotations

import hashlib
import inspect
import sys
import threading
import types
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .base import (
    ExchangeAdapter,
    ExchangeAuthError,
    ExchangeConnectionError,
    ExchangeError,
    ExchangeNotSupportedError,
    ExchangeRateLimitError,
)
from .okx import OkxExchange
from .paper import PaperExchange

__all__ = [
    "ExchangeRegistry",
    "ExchangeAdapter",
    "ExchangeError",
    "ExchangeAuthError",
    "ExchangeRateLimitError",
    "ExchangeNotSupportedError",
    "ExchangeConnectionError",
    "OkxExchange",
    "PaperExchange",
]

_BUILTINS = {"paper": PaperExchange, "okx": OkxExchange}
_BUILTIN_ORDER = ["paper", "okx"]

_BUILTIN_META: Dict[str, Dict[str, Any]] = {
    "paper": {
        "id": "paper",
        "display_name": "Paper 模拟交易所",
        "kind": "builtin",
        "environment": "simulated",
        "is_simulated": True,
        "is_real_money": False,
        "description": "内置纸面撮合交易所：合成行情、模拟账户与订单，不连接任何真实交易所。",
        "supports_websocket": False,
    },
    "okx": {
        "id": "okx",
        "display_name": "OKX 永续合约",
        "kind": "builtin",
        "environment": "demo",
        "is_simulated": False,
        "is_real_money": False,
        "description": "OKX API v5 永续合约适配器（net 模式）；environment=demo（默认，加 x-simulated-trading: 1）或 live（真实资金）。",
        "supports_websocket": True,
    },
}


def _err(logger: Any, level: str, message: str, data: Optional[dict] = None) -> None:
    """尽量兼容 StructuredLogger；日志失败不影响注册表。"""
    if logger is None:
        return
    payload = data or {}
    try:
        log_fn = getattr(logger, "log", None)
        if callable(log_fn):
            try:
                log_fn("system", message, payload, level=level)
            except TypeError:
                log_fn("system", message, payload)
            return
        fn = getattr(logger, str(level).lower(), None)
        if callable(fn):
            try:
                fn("system", message, payload)
            except TypeError:
                fn(message, payload)
    except Exception:
        pass


class ExchangeRegistry:
    """交易所适配器注册表（内置 paper/okx + 插件目录热加载）。"""

    def __init__(
        self,
        plugin_dirs: Any = None,
        logger: Any = None,
        *,
        config_dir: Any = None,
        data_dir: Any = None,
    ) -> None:
        self.logger = logger
        self.config_dir: Optional[Path] = Path(str(config_dir)) if config_dir else None
        self.data_dir: Optional[Path] = Path(str(data_dir)) if data_dir else None
        if self.data_dir is None and self.config_dir is not None and self.config_dir.name.lower() == "config":
            self.data_dir = self.config_dir.parent
        self._plugin_dirs: List[Path] = self._normalize_dirs(plugin_dirs)
        self._lock = threading.RLock()
        self._plugins: Dict[str, Dict[str, Any]] = {}
        self._file_state: Dict[str, Dict[str, Any]] = {}
        self._module_seq = 0
        self._refresh_locked()

    # ------------------------------------------------------------ 目录规范化
    def _normalize_dirs(self, plugin_dirs: Any) -> List[Path]:
        dirs: List[Path] = []
        if plugin_dirs is None:
            if self.data_dir is not None:
                dirs.append(self.data_dir / "plugins" / "exchanges")
        elif isinstance(plugin_dirs, (str, Path)):
            dirs.append(Path(plugin_dirs))
        else:
            for item in plugin_dirs:
                if item is None:
                    continue
                dirs.append(Path(item))
        out: List[Path] = []
        seen = set()
        for directory in dirs:
            candidates = [directory]
            # 宽松兼容：若传的是 plugins 根目录（含 exchanges 子目录），一并扫描。
            try:
                if directory.name.lower() != "exchanges" and (directory / "exchanges").is_dir():
                    candidates.append(directory / "exchanges")
            except OSError:
                pass
            for candidate in candidates:
                key = str(candidate)
                if key in seen:
                    continue
                seen.add(key)
                out.append(candidate)
        return out

    def _scan_files(self) -> List[Path]:
        files: List[Path] = []
        seen = set()
        for directory in self._plugin_dirs:
            try:
                if not directory.is_dir():
                    continue
                entries = sorted(directory.glob("*.py"), key=lambda p: p.name.lower())
            except OSError:
                continue
            for path in entries:
                try:
                    if not path.is_file():
                        continue
                except OSError:
                    continue
                name = path.name
                if name.startswith("_"):
                    continue
                try:
                    key = str(path.resolve())
                except OSError:
                    key = str(path)
                if key in seen:
                    continue
                seen.add(key)
                files.append(path)
        return files

    # ------------------------------------------------------------ 插件加载
    @staticmethod
    def _plugin_meta(adapter_id: str, cls: type) -> Dict[str, Any]:
        description = getattr(cls, "description", None)
        if not description:
            try:
                doc = inspect.getdoc(cls) or ""
            except Exception:
                doc = ""
            description = doc.strip().split("\n")[0].strip() if doc.strip() else ""
        env = getattr(cls, "environment", "simulated")
        return {
            "id": adapter_id,
            "display_name": str(getattr(cls, "display_name", "") or adapter_id),
            "kind": "plugin",
            "environment": str(env or "simulated"),
            "is_simulated": bool(getattr(cls, "is_simulated", str(env or "") in ("simulated", "demo"))),
            "is_real_money": bool(getattr(cls, "is_real_money", False)),
            "description": str(description or "外部交易所插件"),
            "supports_websocket": bool(getattr(cls, "supports_websocket", False)),
        }

    def _load_plugin_file(self, path: Path, mtime_ns: int) -> Tuple[List[Tuple[str, type]], Optional[str]]:
        """执行插件源码并收集 ExchangeAdapter 子类。返回 ([(adapter_id, cls)], 临时模块名)。"""
        source = path.read_text(encoding="utf-8")
        digest = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:8]
        self._module_seq += 1
        mod_name = f"tradingflow_plugin_exchange_{digest}_{mtime_ns}_{self._module_seq}"
        module = types.ModuleType(mod_name)
        module.__file__ = str(path)
        module.__package__ = ""
        sys.modules[mod_name] = module
        try:
            code = compile(source, str(path), "exec")
            exec(code, module.__dict__)
        except Exception:
            sys.modules.pop(mod_name, None)
            raise
        found: List[Tuple[str, type]] = []
        seen = set()
        for _name, obj in list(vars(module).items()):
            if not isinstance(obj, type):
                continue
            try:
                if obj is ExchangeAdapter or not issubclass(obj, ExchangeAdapter):
                    continue
                if inspect.isabstract(obj):
                    continue
            except Exception:
                continue
            aid = getattr(obj, "adapter_id", "")
            if not isinstance(aid, str) or not aid.strip():
                continue
            aid = aid.strip()
            if aid in seen:
                continue
            seen.add(aid)
            found.append((aid, obj))
        return found, mod_name

    def _refresh_locked(self) -> None:
        files = self._scan_files()
        seen_keys = set()
        any_change = False
        for path in files:
            key = str(path.resolve()) if path.exists() else str(path)
            try:
                mtime_ns = path.stat().st_mtime_ns
            except OSError:
                continue
            seen_keys.add(key)
            prev = self._file_state.get(key)
            if prev is not None and prev.get("mtime_ns") == mtime_ns:
                continue
            any_change = True
            try:
                found, mod_name = self._load_plugin_file(path, mtime_ns)
            except Exception as exc:
                # 加载失败：保留旧版本（若此前成功过），记录 mtime 避免每次重试刷日志。
                _err(
                    self.logger,
                    "error",
                    "加载交易所插件失败",
                    {"file": path.name, "error": type(exc).__name__, "detail": str(exc)[:300]},
                )
                old = prev or {"ids": [], "module": None}
                self._file_state[key] = {
                    "mtime_ns": mtime_ns,
                    "ids": list(old.get("ids") or []),
                    "module": old.get("module"),
                    "error": type(exc).__name__,
                }
                continue
            # 移除该文件旧版本注册的 adapter id
            old_ids = list((prev or {}).get("ids") or [])
            for old_id in old_ids:
                entry = self._plugins.get(old_id)
                if entry is not None and entry.get("file") == key:
                    self._plugins.pop(old_id, None)
            old_module = (prev or {}).get("module")
            if old_module and old_module != mod_name:
                sys.modules.pop(str(old_module), None)
            owned: List[str] = []
            for aid, cls in found:
                if aid in _BUILTINS:
                    _err(
                        self.logger,
                        "warning",
                        "交易所插件使用了内置保留 id，已忽略",
                        {"file": path.name, "adapter_id": aid},
                    )
                    continue
                existing = self._plugins.get(aid)
                if existing is not None and existing.get("file") != key:
                    _err(
                        self.logger,
                        "warning",
                        "交易所插件 adapter_id 重复，已忽略后者",
                        {"file": path.name, "adapter_id": aid},
                    )
                    continue
                try:
                    meta = self._plugin_meta(aid, cls)
                except Exception:
                    continue
                self._plugins[aid] = {"cls": cls, "meta": meta, "file": key}
                owned.append(aid)
            self._file_state[key] = {"mtime_ns": mtime_ns, "ids": owned, "module": mod_name, "error": None}
            _err(
                self.logger,
                "info",
                "已加载交易所插件",
                {"file": path.name, "adapter_ids": owned},
            )
        # 删除已不存在的插件文件
        for key in list(self._file_state.keys()):
            if key in seen_keys:
                continue
            any_change = True
            state = self._file_state.pop(key)
            for aid in state.get("ids") or []:
                entry = self._plugins.get(aid)
                if entry is not None and entry.get("file") == key:
                    self._plugins.pop(aid, None)
            mod_name = state.get("module")
            if mod_name:
                sys.modules.pop(str(mod_name), None)
            _err(self.logger, "info", "交易所插件文件已移除", {"file": Path(key).name})
        if any_change:
            _err(
                self.logger,
                "info",
                "交易所插件扫描完成",
                {"plugins": sorted(self._plugins.keys()), "files": len(files)},
            )

    def refresh(self) -> List[Dict[str, Any]]:
        """重新扫描插件目录（mtime 变化才重载）；返回最新适配器列表。"""
        with self._lock:
            self._refresh_locked()
            return self._list_locked()

    def _list_locked(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for aid in _BUILTIN_ORDER:
            out.append(dict(_BUILTIN_META[aid]))
        for aid in sorted(self._plugins.keys()):
            meta = self._plugins[aid].get("meta") or {}
            out.append(dict(meta))
        return out

    def list_adapters(self) -> List[Dict[str, Any]]:
        """内置 + 已加载插件；自动刷新插件目录。字段：id/display_name/kind/environment/
        is_simulated/is_real_money/description（另含 supports_websocket）。"""
        with self._lock:
            self._refresh_locked()
            return self._list_locked()

    def _plugin_dirs_public(self) -> List[str]:
        return [str(p) for p in self._plugin_dirs]

    # ------------------------------------------------------------ 创建实例
    @staticmethod
    def _call_constructor(cls: type, kwargs: Dict[str, Any]) -> Any:
        """按构造函数签名过滤 kwargs（插件可只接受 config/symbols/logger）。"""
        try:
            sig = inspect.signature(cls.__init__)
            params = list(sig.parameters.values())
            accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
            allowed = {
                p.name
                for p in params
                if p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
            }
        except (TypeError, ValueError):
            accepts_kwargs = True
            allowed = set()
        filtered: Dict[str, Any] = {}
        for key, value in kwargs.items():
            if key in allowed or accepts_kwargs:
                filtered[key] = value
        return cls(**filtered)

    def create(
        self,
        adapter_id: str,
        config: Optional[Dict[str, Any]] = None,
        symbols: Optional[List[Dict[str, Any]]] = None,
        logger: Any = None,
    ) -> ExchangeAdapter:
        """创建适配器实例（**不自动 connect**；调用方随后 ``adapter.connect()``）。

        * paper：``config`` 可直接传 live.paper 参数，或 ``{**live.paper, **adapters.paper}``，
          或带 ``paper`` 嵌套的合并配置 —— PaperExchange 均兼容。
        * okx：``config`` 传 ``exchanges.adapters.okx``；会自动注入 registry 的
          ``config_dir/data_dir``（SecretStore 读取 secrets.local.json 需要）。
        * 插件：按构造函数签名传入 ``config/symbols/logger``，若接受还会传
          ``data_dir/config_dir``；``config`` 内的 ``transport``/``clock``（若提供且被接受）
          也会透传，便于离线测试。
        """
        aid = str(adapter_id or "").strip()
        with self._lock:
            self._refresh_locked()
            entry: Optional[Dict[str, Any]] = None
            if aid in _BUILTINS:
                cls: type = _BUILTINS[aid]
                kind = "builtin"
            else:
                entry = self._plugins.get(aid)
                if entry is None:
                    raise ExchangeError(
                        f"未找到交易所适配器: {aid}",
                        code="ADAPTER_NOT_FOUND",
                        details={"adapter_id": aid, "available": [m["id"] for m in self._list_locked()]},
                    )
                cls = entry["cls"]
                kind = "plugin"

        cfg: Dict[str, Any] = dict(config) if isinstance(config, dict) else {}
        # 注入数据目录（不覆盖调用方显式传入的值）
        if self.config_dir is not None and "config_dir" not in cfg and "_config_dir" not in cfg:
            cfg["config_dir"] = str(self.config_dir)
        if self.data_dir is not None and "data_dir" not in cfg and "_data_dir" not in cfg:
            cfg["data_dir"] = str(self.data_dir)

        symbol_list = list(symbols) if symbols is not None else []
        kwargs: Dict[str, Any] = {"config": cfg, "symbols": symbol_list}
        if logger is not None:
            kwargs["logger"] = logger
        # 可注入依赖（常见于测试）：仅当调用方在 config 里给了才透传
        for extra in ("transport", "secret_store", "clock"):
            if extra in cfg and cfg[extra] is not None:
                if extra == "clock" and not callable(cfg[extra]):
                    continue
                kwargs[extra] = cfg[extra]
        if kind == "builtin" and aid == "okx":
            if self.config_dir is not None:
                kwargs["config_dir"] = self.config_dir
            if self.data_dir is not None:
                kwargs["data_dir"] = self.data_dir
        elif kind == "plugin":
            if self.config_dir is not None:
                kwargs["config_dir"] = str(self.config_dir)
            if self.data_dir is not None:
                kwargs["data_dir"] = str(self.data_dir)
        try:
            adapter = self._call_constructor(cls, kwargs)
        except ExchangeError:
            raise
        except Exception as exc:
            _err(
                self.logger,
                "error",
                "初始化交易所适配器失败",
                {"adapter_id": aid, "error": type(exc).__name__},
            )
            raise ExchangeError(
                f"初始化交易所适配器失败: {aid}（{type(exc).__name__}）",
                code="ADAPTER_INIT_FAILED",
                details={"adapter_id": aid, "error": type(exc).__name__},
            ) from exc
        if not isinstance(adapter, ExchangeAdapter):
            raise ExchangeError(
                f"适配器构造结果不是 ExchangeAdapter: {aid}", code="ADAPTER_INIT_FAILED", details={"adapter_id": aid}
            )
        return adapter
