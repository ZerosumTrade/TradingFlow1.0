"""K 线数据源抽象接口（所有本地库 / 远程行情库 / 合成源共同遵守）。

统一协议
========
* K 线：``{"time": int_ms, "open": float, "high": float, "low": float, "close": float, "volume": float}``，
  按时间升序；``time`` 为该周期开盘的 UTC 毫秒时间戳。
* 历史查询：``get_historical(symbol, timeframe, limit=300, end_time=None)``，
  返回截至 ``end_time``（含）最近的 ``limit`` 根已收盘 K 线。
* 实时查询：``get_realtime(symbol, timeframe, limit=100)``，返回截至当前的最近 K 线，
  最后一根可以是未收盘的实时 K 线（若数据源支持）。
* 新增数据源：实现本类并注册到 ``DataSourceRegistry``；外部插件放进
  ``<data_dir>/plugins/datasources/*.py``，设置类属性 ``source_id``、``display_name``。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional


class DataSourceError(Exception):
    """数据源统一异常。API 层据此返回可读错误，不泄漏底层敏感信息。"""

    def __init__(self, message: str, code: str = "DATA_SOURCE_ERROR", details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details

    def to_dict(self) -> dict:
        return {"error": self.code, "message": self.message, "details": self.details}


class KlineDataSource(ABC):
    source_id: str = ""
    display_name: str = "自定义数据源"
    is_demo: bool = False
    supports_realtime: bool = True

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        symbols: Optional[List[Dict[str, Any]]] = None,
        data_dir: Optional[Any] = None,
        logger: Any = None,
    ) -> None:
        self.config: Dict[str, Any] = dict(config or {})
        self.symbols: List[Dict[str, Any]] = list(symbols or [])
        self.data_dir: Optional[Path] = Path(data_dir) if data_dir else None
        self.logger = logger

    def connect(self) -> None:
        """建立连接 / 校验配置（默认无操作）。"""

    def close(self) -> None:
        """释放连接（默认无操作）。"""

    @abstractmethod
    def get_historical(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """查询已收盘历史 K 线（升序）。"""

    def get_realtime(self, symbol: str, timeframe: str, limit: int = 100) -> List[Dict[str, Any]]:
        """实时查询；默认回退到历史查询（不支持实时更新的源可继承默认实现）。"""
        return self.get_historical(symbol, timeframe, limit=limit)

    def list_symbols(self) -> List[str]:
        return [str(row.get("symbol")) for row in self.symbols if row.get("symbol")]

    def health(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "source_id": self.source_id,
            "display_name": self.display_name,
            "is_demo": self.is_demo,
            "supports_realtime": self.supports_realtime,
        }
