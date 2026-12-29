"""外部配置仓库。

所有可调参数（交易所连接信息、标的、因子方案、风控、回测、UI 布局、热键等）
均来自数据目录下的 JSON 文件；本模块只负责**读取 / 热重载 / 原子写入**，不固化用户参数。
"""
from __future__ import annotations

import copy
import math
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .utils import atomic_write_json, deep_merge, read_json


class ConfigError(Exception):
    pass


class ConfigStore:
    def __init__(self, config_dir: Any) -> None:
        self.config_dir = Path(config_dir)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._cache: Dict[str, tuple] = {}

    # ------------------------------------------------------------ 基础读写
    def _path(self, name: str) -> Path:
        name = str(name).strip()
        if name.endswith(".json"):
            name = name[:-5]
        if not name or "/" in name or "\\" in name or ".." in name:
            raise ConfigError(f"非法配置名: {name!r}")
        return self.config_dir / f"{name}.json"

    def load(self, name: str, default: Any = None) -> Any:
        """读取配置，按 mtime 自动热重载，返回深拷贝避免调用方误改缓存。"""
        path = self._path(name)
        key = path.name
        with self._lock:
            try:
                mtime = path.stat().st_mtime_ns
            except OSError:
                return copy.deepcopy(default)
            cached = self._cache.get(key)
            if cached and cached[0] == mtime:
                return copy.deepcopy(cached[1])
            raw = read_json(path, None)
            if raw is None:
                return copy.deepcopy(default)
            self._cache[key] = (mtime, raw)
            return copy.deepcopy(raw)

    def save(self, name: str, data: Any) -> Any:
        """原子写入 JSON 并刷新缓存。"""
        path = self._path(name)
        with self._lock:
            atomic_write_json(path, data)
            try:
                mtime = path.stat().st_mtime_ns
            except OSError:
                mtime = 0
            self._cache[path.name] = (mtime, copy.deepcopy(data))
        return copy.deepcopy(data)

    def exists(self, name: str) -> bool:
        return self._path(name).exists()

    def template_restore(self, name: str, templates_dir: Any) -> Any:
        """从模板恢复单个配置文件（仅显式调用时）。"""
        src = Path(templates_dir) / f"{name}.json"
        data = read_json(src, None)
        if data is None:
            raise ConfigError(f"模板不存在: {src}")
        return self.save(name, data)

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    # ------------------------------------------------------------ 类型化访问
    def app(self) -> Dict[str, Any]:
        return self.load("app", {}) or {}

    def ui(self) -> Dict[str, Any]:
        return self.load("ui", {}) or {}

    def symbols(self) -> List[Dict[str, Any]]:
        raw = self.load("symbols", {"symbols": []}) or {}
        rows = raw.get("symbols", raw if isinstance(raw, list) else [])
        return [dict(row) for row in rows if isinstance(row, dict) and row.get("symbol")]

    def symbol_map(self) -> Dict[str, Dict[str, Any]]:
        return {row["symbol"]: row for row in self.symbols()}

    def risk(self) -> Dict[str, Any]:
        return self.load("risk", {}) or {}

    def backtest(self) -> Dict[str, Any]:
        return self.load("backtest", {}) or {}

    def live(self) -> Dict[str, Any]:
        return self.load("live", {}) or {}

    def exchanges(self) -> Dict[str, Any]:
        return self.load("exchanges", {"adapters": {}}) or {"adapters": {}}

    def data_sources(self) -> Dict[str, Any]:
        return self.load("data_sources", {"active": "synthetic", "sources": {}}) or {}

    def indicators(self) -> Dict[str, Any]:
        return self.load("indicators", {"external": []}) or {"external": []}

    def favorites(self) -> Dict[str, Any]:
        return self.load("favorites", {"groups": [], "items": {}}) or {"groups": [], "items": {}}

    # ------------------------------------------------------------ 写入辅助（UI / 收藏）
    def update_ui(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(patch, dict):
            raise ConfigError("UI 配置更新必须是 JSON 对象")
        self._assert_finite(patch)
        current = self.ui()
        merged = deep_merge(current, patch)
        self._validate_ui_shape(merged)
        self.save("ui", merged)
        return merged

    @classmethod
    def _assert_finite(cls, value: Any, path: str = "ui") -> None:
        """拒绝 NaN / Infinity，防止把非法 JSON 写进 ui.json 导致下次启动无法解析。"""
        if isinstance(value, dict):
            for key, item in value.items():
                cls._assert_finite(item, "%s.%s" % (path, key))
        elif isinstance(value, (list, tuple)):
            for idx, item in enumerate(value):
                cls._assert_finite(item, "%s[%d]" % (path, idx))
        elif isinstance(value, float) and not math.isfinite(value):
            raise ConfigError("%s 不能是 NaN 或 Infinity" % path)

    @staticmethod
    def _validate_ui_shape(ui: Dict[str, Any]) -> None:
        for key in ("theme", "layout", "chart", "level2", "hotkeys", "order"):
            if key in ui and not isinstance(ui[key], dict):
                raise ConfigError(f"ui.{key} 必须是对象")
        hotkeys = ui.get("hotkeys") or {}
        for name, value in hotkeys.items():
            if not isinstance(value, str) or len(value) > 12:
                raise ConfigError(f"热键 {name} 配置非法")
        layout = ui.get("layout") or {}
        for key in ("watchlist_open", "order_panel_open", "dock_open"):
            if key in layout and not isinstance(layout[key], bool):
                raise ConfigError(f"layout.{key} 必须是布尔值")
        for key in ("watchlist_width", "order_panel_width", "dock_height"):
            if key in layout and not isinstance(layout[key], (int, float)):
                raise ConfigError(f"layout.{key} 必须是数字")

    def update_favorites(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ConfigError("收藏数据必须是 JSON 对象")
        groups = payload.get("groups", [])
        items = payload.get("items", {})
        if not isinstance(groups, list) or not isinstance(items, dict):
            raise ConfigError("favorites 结构错误：需要 groups 数组与 items 对象")
        known_symbols = set(self.symbol_map().keys())
        clean_groups: List[Dict[str, str]] = []
        seen_ids = set()
        for group in groups:
            if not isinstance(group, dict):
                raise ConfigError("收藏分组必须是对象")
            gid = str(group.get("id") or "").strip()
            name = str(group.get("name") or "").strip()
            if not gid or not name:
                raise ConfigError("收藏分组需要 id 与 name")
            if len(gid) > 32 or len(name) > 24:
                raise ConfigError("收藏分组 id/name 过长")
            if gid in seen_ids:
                raise ConfigError(f"收藏分组 id 重复: {gid}")
            seen_ids.add(gid)
            clean_groups.append({"id": gid, "name": name})
        clean_items: Dict[str, str] = {}
        for symbol, gid in items.items():
            if symbol not in known_symbols:
                raise ConfigError(f"收藏包含未知标的: {symbol}")
            if gid is not None and gid not in seen_ids:
                raise ConfigError(f"标的 {symbol} 指向不存在的分组: {gid}")
            if gid is not None:
                clean_items[symbol] = gid
        data = {"groups": clean_groups, "items": clean_items}
        self.save("favorites", data)
        return data
