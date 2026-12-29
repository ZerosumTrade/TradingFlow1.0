"""K 线数据源：内置 synthetic / jsonfile / sqlite / http + 外部插件注册表。"""
from __future__ import annotations

from .base import DataSourceError, KlineDataSource
from .builtin import (
    BUILTIN_SOURCE_CLASSES,
    BUILTIN_SOURCE_DESCRIPTIONS,
    HttpDataSource,
    JsonFileDataSource,
    SqliteDataSource,
    SyntheticDataSource,
)
from .registry import DataSourceRegistry

__all__ = [
    "DataSourceRegistry",
    "DataSourceError",
    "KlineDataSource",
    "SyntheticDataSource",
    "JsonFileDataSource",
    "SqliteDataSource",
    "HttpDataSource",
    "BUILTIN_SOURCE_CLASSES",
    "BUILTIN_SOURCE_DESCRIPTIONS",
]
