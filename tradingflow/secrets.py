"""本地密钥读取（只读、不落日志、不回显）。

查找顺序
========
1. 进程环境变量（非空值优先）；
2. ``<config_dir>/secrets.local.json`` 顶层同名键（键名 = 环境变量名）；
3. 同一文件中的嵌套段 ``okx_demo`` / ``okx_live``（``api_key`` / ``api_secret`` /
   ``passphrase``）。嵌套段无需知道环境变量名：既可以用 ``okx_demo.api_key``
   这样的点路径读取，也可以按环境变量名自动映射（``OKX_DEMO_API_KEY`` →
   ``okx_demo.api_key``，``OKX_API_KEY`` → ``okx_live.api_key`` 等）。

安全约定
========
* ``get`` 是唯一返回值的方法；``status`` 只返回 ``{"name", "present"}``；
* 不缓存明文到日志、异常、``repr``，也不把整个文件内容暴露给调用方；
* ``secrets.local.json`` 缺失/损坏时静默视为没有本地密钥（环境变量仍有效）。

该模块只依赖标准库；任何真实密钥都不应写入源码/配置模板/测试。
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

__all__ = ["SecretStore", "SECRETS_FILENAME", "nested_field_for_env_name", "nested_section_for_env_name"]

SECRETS_FILENAME = "secrets.local.json"

# 嵌套段的字段别名（用户可能写成 camelCase / 短名）。
_FIELD_ALIASES: Dict[str, Tuple[str, ...]] = {
    "api_key": ("api_key", "apiKey", "apikey", "key", "OKX_API_KEY", "OKX_DEMO_API_KEY"),
    "api_secret": ("api_secret", "apiSecret", "apisecret", "secret", "OKX_API_SECRET", "OKX_DEMO_API_SECRET"),
    "passphrase": ("passphrase", "pass_phrase", "passPhrase", "password", "OKX_API_PASSPHRASE", "OKX_DEMO_API_PASSPHRASE"),
}
_SECTION_NAMES = ("okx_demo", "okx_live")


def nested_field_for_env_name(name: str) -> Optional[str]:
    """由环境变量名推断 secrets.local.json 嵌套段里的字段名。"""
    up = str(name or "").upper()
    if "PASSPHRASE" in up or "PASS_PHRASE" in up or "PASS" in up:
        return "passphrase"
    if "SECRET" in up:
        return "api_secret"
    if "KEY" in up:
        return "api_key"
    return None


def nested_section_for_env_name(name: str) -> Optional[str]:
    """由环境变量名推断嵌套段（okx_demo / okx_live）。"""
    up = str(name or "").upper()
    if "DEMO" in up or "SIMULATED" in up or "PAPER" in up:
        return "okx_demo"
    if "OKX" in up:
        return "okx_live"
    return None


def _clean(value: Any) -> Optional[str]:
    """把候选值规范成非空字符串；空/无效返回 None（绝不回显原值）。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return str(value)
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


class SecretStore:
    """线程安全的只读密钥仓库。

    :param config_dir: 数据目录下的 ``config`` 目录（``secrets.local.json`` 所在处）。
    """

    def __init__(self, config_dir: Any = None) -> None:
        self.config_dir: Optional[Path] = Path(config_dir) if config_dir else None
        self._lock = threading.RLock()
        self._file_cache: Optional[Dict[str, Any]] = None
        self._file_mtime: Optional[int] = None

    # ------------------------------------------------------------ 文件加载
    @property
    def local_file(self) -> Optional[Path]:
        if self.config_dir is None:
            return None
        return self.config_dir / SECRETS_FILENAME

    def reload(self) -> None:
        """清空缓存；下次读取时按 mtime 重新加载（也用于测试注入后的刷新）。"""
        with self._lock:
            self._file_cache = None
            self._file_mtime = None

    def _file_data(self) -> Dict[str, Any]:
        path = self.local_file
        if path is None:
            return {}
        with self._lock:
            try:
                mtime = path.stat().st_mtime_ns
            except OSError:
                self._file_cache = {}
                self._file_mtime = None
                return {}
            if self._file_cache is not None and self._file_mtime == mtime:
                return self._file_cache
            data: Any = None
            try:
                with path.open("r", encoding="utf-8-sig") as fh:
                    data = json.load(fh)
            except (OSError, ValueError, json.JSONDecodeError):
                data = None
            if not isinstance(data, dict):
                data = {}
            self._file_cache = data
            self._file_mtime = mtime
            return data

    # ------------------------------------------------------------ 读取
    @staticmethod
    def _from_nested(data: Dict[str, Any], section: str, field: str) -> Optional[str]:
        node = data.get(section)
        if not isinstance(node, dict):
            return None
        for alias in _FIELD_ALIASES.get(field, (field,)):
            value = _clean(node.get(alias))
            if value is not None:
                return value
        return None

    def _lookup_file(self, name: str, section: Optional[str] = None) -> Optional[str]:
        data = self._file_data()
        if not data:
            return None
        # 1) 顶层同名键（= 环境变量名）
        value = _clean(data.get(name))
        if value is not None:
            return value
        # 2) 点路径 okx_demo.api_key / okx_live.passphrase
        if "." in name:
            head, _, tail = name.partition(".")
            if head in _SECTION_NAMES and tail:
                value = self._from_nested(data, head, tail)
                if value is not None:
                    return value
        # 3) 显式指定段（OKX 适配器按 environment 传入）
        field = nested_field_for_env_name(name)
        if section:
            guessed_for_section = nested_section_for_env_name(name)
            # 显式段优先：仅当环境变量名没有指向别的段（自定义名）或指向同一段时才按字段映射；
            # 例如 get("OKX_API_SECRET", section="okx_demo") 不会误读 demo 的 api_secret。
            if field and (guessed_for_section is None or guessed_for_section == section):
                value = self._from_nested(data, section, field)
                if value is not None:
                    return value
            # 段内直接以环境变量名为键的写法
            node = data.get(section)
            if isinstance(node, dict):
                value = _clean(node.get(name))
                if value is not None:
                    return value
            return None
        # 4) 按环境变量名自动映射到 okx_demo / okx_live
        guessed_section = nested_section_for_env_name(name)
        if field and guessed_section:
            value = self._from_nested(data, guessed_section, field)
            if value is not None:
                return value
            # 环境变量名已明确指向某一段（如 OKX_API_KEY → okx_live）时，绝不跨段读取
            # 另一段的密钥，避免 live 误用 demo 凭证。
            return None
        # 5) 仅有自定义变量名（无法判定段）时，依次尝试所有已知段
        if field and guessed_section is None:
            for candidate in _SECTION_NAMES:
                value = self._from_nested(data, candidate, field)
                if value is not None:
                    return value
        return None

    def get(self, name: str, default: Any = None, *, section: Optional[str] = None) -> Any:
        """读取密钥：环境变量 → secrets.local.json 顶层 → 嵌套段。

        :param name: 环境变量名（也接受 ``okx_demo.api_key`` 点路径）。
        :param section: 可选，显式指定嵌套段（如 ``okx_demo`` / ``okx_live``）。
        """
        key = str(name or "").strip()
        if not key:
            return default
        env_value = _clean(os.environ.get(key))
        if env_value is not None:
            return env_value
        file_value = self._lookup_file(key, section=section)
        if file_value is not None:
            return file_value
        return default

    def has(self, name: str, *, section: Optional[str] = None) -> bool:
        return self.get(name, None, section=section) is not None

    def status(self, names: Any = None, *, section: Optional[str] = None) -> List[Dict[str, Any]]:
        """仅返回每个名字是否存在，绝不返回值本身。

        返回 ``[{"name": <env var name>, "present": bool}, ...]``。
        """
        if names is None:
            return []
        if isinstance(names, str):
            ordered: List[str] = [names]
        elif isinstance(names, dict):
            ordered = [str(k) for k in names.keys()]
        else:
            ordered = [str(n) for n in names]
        return [{"name": name, "present": self.has(name, section=section)} for name in ordered]

    def describe(self) -> Dict[str, Any]:
        """安全自检信息：文件路径与是否可读，不含任何值。"""
        path = self.local_file
        exists = bool(path and path.is_file())
        return {"file": str(path) if path else None, "exists": exists}

    def __repr__(self) -> str:  # pragma: no cover - 仅用于调试
        return f"<SecretStore config_dir={str(self.config_dir) if self.config_dir else None!r}>"
