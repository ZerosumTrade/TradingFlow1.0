"""K 线数据源注册表：内置四类 + 外部插件热加载。

外部插件：``<data_dir>/plugins/datasources/*.py``（或构造函数 ``plugin_dirs`` 指定目录），
定义 ``KlineDataSource`` 子类并设置类属性 ``source_id`` / ``display_name``。
注册表按文件内容摘要（sha1）扫描，新增 / 修改 / 删除后 ``refresh()`` 或下次
``list_sources()`` / ``create()`` 自动生效，无需重启进程。插件实例化时传入
``(config=, symbols=, data_dir=, logger=)`` 并调用 ``connect()``。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import types
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .base import DataSourceError, KlineDataSource
from .builtin import (
    BUILTIN_SOURCE_CLASSES,
    BUILTIN_SOURCE_DESCRIPTIONS,
    _normalize_symbols,
)


def _as_dirs(value: Any) -> List[Path]:
    """把 plugin_dirs 规范成 Path 列表；兼容 AppPaths / 单个路径。"""
    if value is None:
        return []
    if isinstance(value, (str, os.PathLike)):
        return [Path(value)]
    if hasattr(value, "plugins_dir"):
        return [Path(getattr(value, "plugins_dir")) / "datasources"]
    out: List[Path] = []
    try:
        items = list(value)
    except TypeError:
        return []
    for item in items:
        if isinstance(item, (str, os.PathLike)):
            out.append(Path(item))
        elif hasattr(item, "plugins_dir"):
            out.append(Path(getattr(item, "plugins_dir")) / "datasources")
    return out


class DataSourceRegistry:
    """数据源工厂；线程安全，插件变更自动生效。"""

    def __init__(self, plugin_dirs: Optional[Sequence[Any]] = None, logger: Any = None) -> None:
        self.logger = logger
        self._lock = threading.RLock()
        self._plugin_dirs: List[Path] = _as_dirs(plugin_dirs)
        self._data_dir: Optional[Path] = None
        self._plugin_entries: Dict[str, Dict[str, Any]] = {}
        self._plugin_registry: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._plugin_errors: Dict[str, str] = {}
        self._plugin_order: List[str] = []
        self._builtin_classes = dict(BUILTIN_SOURCE_CLASSES)
        self._scan_plugins()

    # ------------------------------------------------------------------ 日志
    def _log(self, level: str, message: str, data: Optional[Dict[str, Any]] = None) -> None:
        logger = self.logger
        if logger is None:
            return
        fn = getattr(logger, level, None)
        if fn is None:
            return
        payload: Dict[str, Any] = {"module": "datasources"}
        if data:
            payload.update(data)
        try:
            fn("system", message, payload)
        except TypeError:
            try:
                fn(message)
            except Exception:
                pass
        except Exception:
            pass

    # ------------------------------------------------------------------ 插件扫描
    def _all_plugin_dirs(self) -> List[Path]:
        dirs: List[Path] = []
        seen = set()
        for directory in list(self._plugin_dirs):
            key = str(directory)
            if key not in seen:
                seen.add(key)
                dirs.append(directory)
        if self._data_dir is not None:
            extra = Path(self._data_dir) / "plugins" / "datasources"
            if str(extra) not in seen:
                seen.add(str(extra))
                dirs.append(extra)
        return dirs

    def _ordered_plugin_paths(self) -> List[Path]:
        paths: List[Path] = []
        seen = set()
        for directory in self._all_plugin_dirs():
            try:
                if not directory.is_dir():
                    continue
                candidates = sorted(directory.glob("*.py"), key=lambda p: p.name.lower())
            except OSError:
                continue
            for path in candidates:
                if not path.is_file() or path.name.startswith("_"):
                    continue
                key = str(path)
                if key in seen:
                    continue
                seen.add(key)
                paths.append(path)
        return paths

    @staticmethod
    def _load_plugin_classes(path: Path, digest: str) -> List[Tuple[str, Any]]:
        """执行插件模块，返回其定义的 ``(source_id, class)`` 列表。

        直接读取源码 ``compile`` + ``exec``（不走 importlib 的 .pyc 缓存），确保
        同一秒内、文件大小相同的热更新也能立即生效。
        """
        module_name = "tradingflow_datasource_plugin_" + hashlib.sha1(
            (str(path) + "|" + digest).encode("utf-8")
        ).hexdigest()[:20]
        source = path.read_text(encoding="utf-8-sig")
        code = compile(source, str(path), "exec")
        module = types.ModuleType(module_name)
        module.__file__ = str(path)
        module.__package__ = ""
        module.__dict__["__builtins__"] = __builtins__
        sys.modules[module_name] = module
        try:
            exec(code, module.__dict__)
        except Exception:
            sys.modules.pop(module_name, None)
            raise
        classes: List[Tuple[str, Any]] = []
        seen_ids = set()
        for attr_name, obj in vars(module).items():
            if not isinstance(obj, type) or obj is KlineDataSource:
                continue
            try:
                if not issubclass(obj, KlineDataSource):
                    continue
            except TypeError:
                continue
            if getattr(obj, "__module__", None) != module.__name__:
                continue
            source_id = getattr(obj, "source_id", None)
            if not isinstance(source_id, str) or not source_id.strip():
                continue
            source_id = source_id.strip()
            if source_id in seen_ids:
                continue
            seen_ids.add(source_id)
            classes.append((source_id, obj))
        classes.sort(key=lambda item: item[0])
        return classes

    def _scan_plugins(self) -> None:
        """扫描插件目录：新增 / 修改 / 删除即时生效（修改失败保留上一可用版本）。"""
        with self._lock:
            paths = self._ordered_plugin_paths()
            current = {str(path) for path in paths}
            for path in paths:
                key = str(path)
                try:
                    raw = path.read_bytes()
                except OSError as exc:
                    if key not in self._plugin_entries:
                        self._plugin_errors[key] = str(exc)
                    continue
                digest = hashlib.sha1(raw).hexdigest()
                previous = self._plugin_entries.get(key)
                if previous is not None and previous.get("digest") == digest:
                    continue
                # 同一份损坏内容只尝试一次（保留上一可用版本并记录错误），避免每次调用都刷日志。
                if previous is not None and previous.get("last_bad_digest") == digest:
                    continue
                try:
                    classes = self._load_plugin_classes(path, digest)
                except Exception as exc:
                    self._plugin_errors[key] = f"{type(exc).__name__}: {exc}"
                    if previous is not None:
                        # 保留上一可用版本，避免一次写坏插件导致数据源全部消失。
                        previous["last_bad_digest"] = digest
                        self._log(
                            "error",
                            f"外部数据源插件加载失败，保留上一版本：{path.name}",
                            {"error": str(exc)},
                        )
                    else:
                        # 记录 digest，避免同一坏文件每次调用都重复执行/刷日志。
                        self._plugin_entries[key] = {
                            "digest": digest,
                            "classes": [],
                            "failed": True,
                        }
                        self._log(
                            "error",
                            f"外部数据源插件加载失败：{path.name}",
                            {"error": str(exc)},
                        )
                    continue
                self._plugin_entries[key] = {
                    "digest": digest,
                    "classes": classes,
                    "failed": False,
                }
                self._plugin_errors.pop(key, None)
                if classes:
                    self._log(
                        "info",
                        f"外部数据源插件已加载：{path.name}",
                        {"sources": [source_id for source_id, _ in classes]},
                    )
            # 删除已不存在的插件记录
            for key in list(self._plugin_entries.keys()):
                if key not in current:
                    self._plugin_entries.pop(key, None)
                    self._plugin_errors.pop(key, None)
            self._plugin_order = [str(path) for path in paths]
            self._rebuild_plugin_registry()

    def _rebuild_plugin_registry(self) -> None:
        registry: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        for key in self._plugin_order:
            entry = self._plugin_entries.get(key)
            if not entry or entry.get("failed"):
                continue
            path = Path(key)
            for source_id, cls in entry.get("classes") or []:
                if source_id in self._builtin_classes:
                    self._log(
                        "warning",
                        f"外部数据源 id 与内置数据源冲突，已忽略：{source_id}（{path.name}）",
                        {"source_id": source_id},
                    )
                    continue
                if source_id in registry:
                    self._log(
                        "warning",
                        f"外部数据源 id 重复，已忽略后出现的插件：{source_id}（{path.name}）",
                        {"source_id": source_id},
                    )
                    continue
                registry[source_id] = {"class": cls, "path": path}
        self._plugin_registry = registry

    # ------------------------------------------------------------------ 查询
    def _describe_builtin(self, source_id: str, cls: Any) -> Dict[str, Any]:
        return {
            "id": source_id,
            "source_id": source_id,
            "display_name": str(getattr(cls, "display_name", source_id)),
            "description": BUILTIN_SOURCE_DESCRIPTIONS.get(source_id, ""),
            "kind": "builtin",
            "is_demo": bool(getattr(cls, "is_demo", False)),
            "supports_realtime": bool(getattr(cls, "supports_realtime", True)),
        }

    def _describe_all(self) -> List[Dict[str, Any]]:
        sources: List[Dict[str, Any]] = []
        for source_id, cls in self._builtin_classes.items():
            sources.append(self._describe_builtin(source_id, cls))
        for source_id, entry in self._plugin_registry.items():
            cls = entry["class"]
            path: Path = entry["path"]
            sources.append(
                {
                    "id": source_id,
                    "source_id": source_id,
                    "display_name": str(getattr(cls, "display_name", source_id) or source_id),
                    "description": str(
                        getattr(cls, "description", "") or "外部数据源插件（KlineDataSource 子类）"
                    ),
                    "kind": "plugin",
                    "is_demo": bool(getattr(cls, "is_demo", False)),
                    "supports_realtime": bool(getattr(cls, "supports_realtime", True)),
                    "plugin": path.name,
                }
            )
        return sources

    def list_sources(self) -> List[Dict[str, Any]]:
        """列出内置 + 插件数据源描述；调用前自动扫描插件变化。"""
        with self._lock:
            self._scan_plugins()
            return self._describe_all()

    def refresh(self) -> List[Dict[str, Any]]:
        """强制重新扫描插件目录（mtime/摘要变化时自动调用；可显式调用）。"""
        with self._lock:
            self._scan_plugins()
            return self._describe_all()

    def plugin_errors(self) -> Dict[str, str]:
        """当前加载失败的插件文件 → 错误信息（诊断用）。"""
        with self._lock:
            return dict(self._plugin_errors)

    # ------------------------------------------------------------------ 工厂
    def _effective_data_dir(self, data_dir: Any) -> Optional[Path]:
        if data_dir is not None:
            return Path(data_dir)
        return self._data_dir

    def _prepare_config(
        self, source_id: str, config: Any, data_dir: Optional[Path]
    ) -> Dict[str, Any]:
        if config is None:
            # 未显式给配置时，尝试从 <data_dir>/config/data_sources.json 取该数据源块。
            if data_dir is not None:
                candidate = Path(data_dir) / "config" / "data_sources.json"
                try:
                    raw = json.loads(candidate.read_text(encoding="utf-8-sig"))
                    block = (raw.get("sources") or {}).get(source_id) if isinstance(raw, dict) else None
                    if isinstance(block, dict):
                        return dict(block)
                except Exception:
                    pass
            return {}
        if not isinstance(config, dict):
            raise DataSourceError("数据源配置必须是 JSON 对象", code="INVALID_CONFIG")
        sources = config.get("sources")
        if isinstance(sources, dict) and (
            "active" in config or source_id in sources or "sources" in config
        ):
            block = sources.get(source_id)
            if isinstance(block, dict):
                return dict(block)
            return {}
        return dict(config)

    def create(
        self,
        source_id: str,
        config: Optional[Dict[str, Any]] = None,
        symbols: Optional[Sequence[Any]] = None,
        data_dir: Optional[Any] = None,
    ) -> KlineDataSource:
        """实例化数据源并调用 ``connect()``。

        ``config`` 可以是该数据源的配置块，也可以是整个 ``data_sources`` 配置（自动取
        ``sources[source_id]``）；``symbols`` 可传 symbols.json 的 dict 列表或字符串列表。
        """
        with self._lock:
            if data_dir is not None:
                self._data_dir = Path(data_dir)
            self._scan_plugins()
            source_key = str(source_id or "").strip()
            if not source_key:
                raise DataSourceError("source_id 不能为空", code="DATA_SOURCE_NOT_FOUND")
            if source_key in self._builtin_classes:
                cls = self._builtin_classes[source_key]
            elif source_key in self._plugin_registry:
                cls = self._plugin_registry[source_key]["class"]
            else:
                raise DataSourceError(
                    f"未知数据源：{source_key}",
                    code="DATA_SOURCE_NOT_FOUND",
                    details={"source_id": source_key},
                )
            effective_dir = self._effective_data_dir(data_dir)
            cfg = self._prepare_config(source_key, config, effective_dir)
            normalized_symbols = _normalize_symbols(symbols)
        try:
            instance = cls(
                config=cfg,
                symbols=normalized_symbols,
                data_dir=effective_dir,
                logger=self.logger,
            )
        except DataSourceError:
            raise
        except Exception as exc:
            raise DataSourceError(
                f"创建数据源 {source_key} 失败：{type(exc).__name__}: {exc}",
                code="DATA_SOURCE_INIT_FAILED",
                details={"source_id": source_key},
            )
        connect = getattr(instance, "connect", None)
        if callable(connect):
            try:
                connect()
            except DataSourceError:
                raise
            except Exception as exc:
                raise DataSourceError(
                    f"数据源 {source_key} 初始化失败：{type(exc).__name__}: {exc}",
                    code="DATA_SOURCE_INIT_FAILED",
                    details={"source_id": source_key},
                )
        return instance


__all__ = ["DataSourceRegistry"]
