"""内置 K 线数据源：synthetic / jsonfile / sqlite / http。

统一约定见 ``tradingflow.datasources.base``：K 线升序、时间 UTC 毫秒（周期开盘时间）、
``get_historical`` 截至 ``end_time``（含）取最后 ``limit`` 根，``get_realtime`` 不加
``end_time`` 过滤并尽量包含当前未收盘周期。
"""
from __future__ import annotations

import json
import os
import re
import socket
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..synthetic import generate_for_symbol
from ..timeframes import TF_MS
from .base import DataSourceError, KlineDataSource
from .okx_source import OkxMarketDataSource

_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_HTTP_TIMEOUT_DEFAULT = 8.0


# --------------------------------------------------------------------------- 通用校验
def _require_symbol(symbol: Any) -> str:
    if not isinstance(symbol, str) or not symbol.strip():
        raise DataSourceError("symbol 不能为空", code="INVALID_SYMBOL")
    return symbol.strip()


def _require_timeframe(timeframe: Any) -> str:
    if not isinstance(timeframe, str) or timeframe not in TF_MS:
        raise DataSourceError(
            f"不支持的周期：{timeframe!r}（可选：{', '.join(TF_MS.keys())}）",
            code="INVALID_TIMEFRAME",
            details={"timeframe": timeframe},
        )
    return timeframe


def _clamp_limit(limit: Any, default: int = 300, maximum: int = 10000) -> int:
    try:
        numeric = int(limit)
    except (TypeError, ValueError):
        return default
    return max(1, min(numeric, maximum))


def _coerce_end_time(end_time: Any) -> Optional[int]:
    if end_time is None:
        return None
    if isinstance(end_time, bool):
        raise DataSourceError("end_time 必须是毫秒时间戳", code="INVALID_ARGUMENT")
    try:
        numeric = float(end_time)
    except (TypeError, ValueError):
        raise DataSourceError("end_time 必须是毫秒时间戳", code="INVALID_ARGUMENT")
    if not (numeric == numeric) or numeric in (float("inf"), float("-inf")):
        raise DataSourceError("end_time 必须是有限数字", code="INVALID_ARGUMENT")
    return int(numeric)


def _normalize_symbols(symbols: Any) -> List[Dict[str, Any]]:
    """兼容 ``["BTC-USDT-SWAP"]`` 与 symbols.json 的 dict 列表。"""
    out: List[Dict[str, Any]] = []
    if not isinstance(symbols, (list, tuple)):
        return out
    for item in symbols:
        if isinstance(item, dict) and item.get("symbol"):
            out.append(dict(item))
        elif isinstance(item, str) and item.strip():
            out.append({"symbol": item.strip()})
    return out


def _normalize_klines(rows: Any, source_name: str = "数据源") -> List[Dict[str, Any]]:
    """校验并归一化 K 线数组：统一字段、转 float、按 time 升序。

    数值字段允许是数字字符串（常见于 HTTP JSON / SQLite），但拒绝布尔、NaN / Inf 与缺失。
    """
    if not isinstance(rows, (list, tuple)):
        raise DataSourceError(
            f"{source_name} 的 K 线数据必须是数组", code="DATA_INVALID"
        )
    out: List[Dict[str, Any]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise DataSourceError(
                f"{source_name} 的 K 线第 {index + 1} 行不是对象", code="DATA_INVALID"
            )
        raw_time = row.get("time", row.get("ts"))
        if raw_time is None or isinstance(raw_time, bool):
            raise DataSourceError(
                f"{source_name} 的 K 线第 {index + 1} 行缺少有效 time", code="DATA_INVALID"
            )
        try:
            time_value = float(raw_time)
        except (TypeError, ValueError):
            raise DataSourceError(
                f"{source_name} 的 K 线第 {index + 1} 行 time 不是数字", code="DATA_INVALID"
            )
        if time_value != time_value or time_value in (float("inf"), float("-inf")):
            raise DataSourceError(
                f"{source_name} 的 K 线第 {index + 1} 行 time 不是有限数字", code="DATA_INVALID"
            )
        bar: Dict[str, Any] = {"time": int(time_value)}
        for field in ("open", "high", "low", "close", "volume"):
            raw = row.get(field)
            if raw is None or isinstance(raw, bool):
                raise DataSourceError(
                    f"{source_name} 的 K 线第 {index + 1} 行缺少有效字段 {field}",
                    code="DATA_INVALID",
                )
            try:
                value = float(raw)
            except (TypeError, ValueError):
                raise DataSourceError(
                    f"{source_name} 的 K 线第 {index + 1} 行 {field} 不是数字",
                    code="DATA_INVALID",
                )
            if value != value or value in (float("inf"), float("-inf")):
                raise DataSourceError(
                    f"{source_name} 的 K 线第 {index + 1} 行 {field} 不是有限数字",
                    code="DATA_INVALID",
                )
            bar[field] = value
        if bar["volume"] < 0:
            raise DataSourceError(
                f"{source_name} 的 K 线第 {index + 1} 行 volume 不能为负",
                code="DATA_INVALID",
            )
        out.append(bar)
    out.sort(key=lambda item: item["time"])
    return out


def _slice_rows(
    rows: List[Dict[str, Any]], limit: int, end_time: Optional[int], include_end: bool = True
) -> List[Dict[str, Any]]:
    """已按 time 升序的 rows → 过滤 end_time 后取最后 limit 根。"""
    selected = rows
    if include_end and end_time is not None:
        selected = [row for row in rows if row["time"] <= end_time]
    return selected[-limit:] if limit > 0 else []


def _http_timeout(value: Any) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return _HTTP_TIMEOUT_DEFAULT
    if numeric != numeric or numeric in (float("inf"), float("-inf")):
        return _HTTP_TIMEOUT_DEFAULT
    return max(0.05, min(numeric, 120.0))


# --------------------------------------------------------------------------- synthetic
class SyntheticDataSource(KlineDataSource):
    """确定性合成研究行情；``is_demo=True``。"""

    source_id = "synthetic"
    display_name = "Synthetic 合成研究行情"
    is_demo = True
    supports_realtime = True

    def __init__(self, config=None, symbols=None, data_dir=None, logger=None) -> None:
        super().__init__(config=config, symbols=symbols, data_dir=data_dir, logger=logger)
        self.symbols = _normalize_symbols(symbols)
        try:
            self.seed = int(self.config.get("seed", 20261224))
        except (TypeError, ValueError):
            self.seed = 20261224
        self.is_demo = True

    def get_historical(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        symbol = _require_symbol(symbol)
        timeframe = _require_timeframe(timeframe)
        lim = _clamp_limit(limit, 300, 1000)
        end = _coerce_end_time(end_time)
        try:
            return generate_for_symbol(
                self.symbols,
                symbol,
                timeframe,
                lim,
                seed=self.seed,
                end_time=end,
            )
        except ValueError as exc:
            raise DataSourceError(str(exc), code="INVALID_TIMEFRAME")
        except Exception as exc:
            raise DataSourceError(f"生成合成 K 线失败：{exc}", code="DATA_SOURCE_ERROR")

    def get_realtime(self, symbol: str, timeframe: str, limit: int = 100) -> List[Dict[str, Any]]:
        # end_time=None → 以当前时间为末根，天然包含当前周期。
        return self.get_historical(symbol, timeframe, limit=limit, end_time=None)

    def health(self) -> Dict[str, Any]:
        info = super().health()
        info.update({"ok": True, "seed": self.seed, "simulated": True})
        return info


# --------------------------------------------------------------------------- jsonfile
class JsonFileDataSource(KlineDataSource):
    """读取 ``<dir>/<symbol>_<timeframe>.json``（K 线数组或 ``{"klines":[...]}``）。"""

    source_id = "jsonfile"
    display_name = "JSON 本地行情库"
    is_demo = False
    supports_realtime = True

    def __init__(self, config=None, symbols=None, data_dir=None, logger=None) -> None:
        super().__init__(config=config, symbols=symbols, data_dir=data_dir, logger=logger)
        self.symbols = _normalize_symbols(symbols)
        self.is_demo = bool(self.config.get("is_demo", False))
        self.dir_value = str(self.config.get("dir") or "market_data/json")

    def _directory(self) -> Path:
        raw = Path(os.path.expandvars(self.dir_value)).expanduser()
        if raw.is_absolute():
            return raw
        base = Path(self.data_dir) if self.data_dir is not None else Path.cwd()
        return base / raw

    def _file_for(self, symbol: str, timeframe: str) -> Path:
        if any(ch in symbol for ch in ("/", "\\", ":")) or ".." in symbol:
            raise DataSourceError(f"非法标的代码：{symbol!r}", code="INVALID_SYMBOL")
        return self._directory() / f"{symbol}_{timeframe}.json"

    def _load(self, symbol: str, timeframe: str) -> List[Dict[str, Any]]:
        timeframe = _require_timeframe(timeframe)
        symbol = _require_symbol(symbol)
        path = self._file_for(symbol, timeframe)
        if not path.is_file():
            raise DataSourceError(
                f"K 线文件不存在：{path.name}",
                code="DATA_NOT_FOUND",
                details={"symbol": symbol, "timeframe": timeframe},
            )
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise DataSourceError(
                f"K 线文件不是合法 JSON：{path.name}",
                code="DATA_INVALID",
                details={"error": str(exc)},
            )
        except (OSError, UnicodeDecodeError) as exc:
            raise DataSourceError(
                f"读取 K 线文件失败：{path.name}",
                code="DATA_READ_ERROR",
                details={"error": str(exc)},
            )
        if isinstance(raw, dict):
            rows = raw.get("klines")
            if rows is None:
                rows = raw.get("data")
        else:
            rows = raw
        if rows is None:
            raise DataSourceError(
                f"K 线文件缺少 klines 数组：{path.name}", code="DATA_INVALID"
            )
        return _normalize_klines(rows, source_name=path.name)

    def get_historical(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        rows = self._load(symbol, timeframe)
        lim = _clamp_limit(limit, 300)
        end = _coerce_end_time(end_time)
        return _slice_rows(rows, lim, end, include_end=True)

    def get_realtime(self, symbol: str, timeframe: str, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self._load(symbol, timeframe)
        lim = _clamp_limit(limit, 100)
        return _slice_rows(rows, lim, None, include_end=False)

    def health(self) -> Dict[str, Any]:
        info = super().health()
        directory = self._directory()
        info.update({"ok": directory.is_dir(), "dir": str(directory), "files": 0})
        try:
            info["files"] = len([p for p in directory.glob("*.json") if p.is_file()])
        except OSError:
            pass
        return info


# --------------------------------------------------------------------------- sqlite
class SqliteDataSource(KlineDataSource):
    """读取 SQLite 表 ``klines(symbol,timeframe,time,open,high,low,close,volume)``。"""

    source_id = "sqlite"
    display_name = "SQLite 本地 K 线数据库"
    is_demo = False
    supports_realtime = True

    def __init__(self, config=None, symbols=None, data_dir=None, logger=None) -> None:
        super().__init__(config=config, symbols=symbols, data_dir=data_dir, logger=logger)
        self.symbols = _normalize_symbols(symbols)
        self.is_demo = bool(self.config.get("is_demo", False))
        self.path_value = str(self.config.get("path") or "market_data/klines.sqlite3")
        self.table = str(self.config.get("table") or "klines")
        self.timeout_sec = _http_timeout(self.config.get("timeout_sec", 5.0))

    def _file(self) -> Path:
        raw = Path(os.path.expandvars(self.path_value)).expanduser()
        if raw.is_absolute():
            return raw
        base = Path(self.data_dir) if self.data_dir is not None else Path.cwd()
        return base / raw

    def _connect(self) -> sqlite3.Connection:
        path = self._file()
        if not path.is_file():
            raise DataSourceError(
                f"SQLite 数据库不存在：{path.name}",
                code="DATA_NOT_FOUND",
                details={"path": str(path)},
            )
        try:
            uri = path.resolve().as_uri() + "?mode=ro"
            return sqlite3.connect(uri, uri=True, timeout=self.timeout_sec)
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise DataSourceError(
                f"无法打开 SQLite 数据库：{exc}", code="SQLITE_ERROR"
            )

    def _query(
        self,
        symbol: str,
        timeframe: str,
        limit: int,
        end_time: Optional[int],
        include_end: bool,
    ) -> List[Dict[str, Any]]:
        symbol = _require_symbol(symbol)
        timeframe = _require_timeframe(timeframe)
        lim = _clamp_limit(limit, 300)
        end = _coerce_end_time(end_time)
        if not _TABLE_RE.match(self.table):
            raise DataSourceError(
                f"SQLite 表名非法：{self.table!r}", code="INVALID_CONFIG"
            )
        sql = (
            f'SELECT time, open, high, low, close, volume FROM "{self.table}" '
            "WHERE symbol = ? AND timeframe = ?"
        )
        params: List[Any] = [symbol, timeframe]
        if include_end and end is not None:
            sql += " AND time <= ?"
            params.append(end)
        sql += " ORDER BY time DESC LIMIT ?"
        params.append(lim)
        connection = self._connect()
        try:
            fetched = connection.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise DataSourceError(
                f"查询 SQLite K 线失败：{exc}",
                code="SQLITE_ERROR",
                details={"table": self.table},
            )
        finally:
            try:
                connection.close()
            except Exception:
                pass
        rows = [
            {
                "time": row[0],
                "open": row[1],
                "high": row[2],
                "low": row[3],
                "close": row[4],
                "volume": row[5],
            }
            for row in fetched
        ]
        return _normalize_klines(rows, source_name="SQLite")

    def get_historical(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        return self._query(symbol, timeframe, limit, end_time, include_end=True)

    def get_realtime(self, symbol: str, timeframe: str, limit: int = 100) -> List[Dict[str, Any]]:
        return self._query(symbol, timeframe, limit, None, include_end=False)

    def health(self) -> Dict[str, Any]:
        info = super().health()
        path = self._file()
        info.update({"ok": path.is_file(), "path": str(path), "table": self.table})
        return info


# --------------------------------------------------------------------------- http
class HttpDataSource(KlineDataSource):
    """通过 HTTP GET 查询远程 K 线 JSON。

    请求：``GET {base_url}{klines_path}?symbol&timeframe&limit[&end_time]``；
    实时查询附加 ``realtime=1`` 且不传 ``end_time``。
    响应接受 ``{"data":[...]}`` / ``{"klines":[...]}`` / 裸数组。
    ``token_env`` 指定的环境变量存在时附加 ``Authorization: Bearer <token>``（不落日志）。
    """

    source_id = "http"
    display_name = "HTTP 远程行情库"
    is_demo = False
    supports_realtime = True

    def __init__(self, config=None, symbols=None, data_dir=None, logger=None) -> None:
        super().__init__(config=config, symbols=symbols, data_dir=data_dir, logger=logger)
        self.symbols = _normalize_symbols(symbols)
        self.is_demo = bool(self.config.get("is_demo", False))
        self.base_url = str(self.config.get("base_url") or "").strip()
        self.klines_path = str(self.config.get("klines_path") if self.config.get("klines_path") is not None else "/klines")
        self.token_env = self.config.get("token_env")
        self.timeout_sec = _http_timeout(self.config.get("timeout_sec", _HTTP_TIMEOUT_DEFAULT))
        self.headers = self.config.get("headers") if isinstance(self.config.get("headers"), dict) else {}

    def _build_url(
        self, symbol: str, timeframe: str, limit: int, end_time: Optional[int], realtime: bool
    ) -> str:
        if not self.base_url:
            raise DataSourceError("HTTP 数据源缺少 base_url", code="INVALID_CONFIG")
        base = self.base_url.rstrip("/")
        path = self.klines_path.strip()
        if path and not path.startswith("/"):
            path = "/" + path
        url = base + path
        params: List[Tuple[str, str]] = [
            ("symbol", symbol),
            ("timeframe", timeframe),
            ("limit", str(limit)),
        ]
        if end_time is not None and not realtime:
            params.append(("end_time", str(end_time)))
        if realtime:
            params.append(("realtime", "1"))
        separator = "&" if "?" in url else "?"
        return url + separator + urllib.parse.urlencode(params)

    def _fetch(
        self,
        symbol: str,
        timeframe: str,
        limit: int,
        end_time: Optional[int],
        realtime: bool,
    ) -> List[Dict[str, Any]]:
        symbol = _require_symbol(symbol)
        timeframe = _require_timeframe(timeframe)
        lim = _clamp_limit(limit, 300)
        end = _coerce_end_time(end_time)
        url = self._build_url(symbol, timeframe, lim, end, realtime)
        headers = {
            "Accept": "application/json",
            "User-Agent": "TradingFlow/1.0 (data-source-http)",
        }
        if isinstance(self.token_env, str) and self.token_env:
            token = os.environ.get(self.token_env)
            if token:
                headers["Authorization"] = "Bearer " + token
        for key, value in self.headers.items():
            if isinstance(key, str) and key:
                headers[key] = str(value)
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_sec) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise DataSourceError(
                f"HTTP 数据源返回错误状态 {exc.code}",
                code="DATA_HTTP_ERROR",
                details={"status": exc.code},
            )
        except (socket.timeout, TimeoutError):
            raise DataSourceError(
                f"HTTP 数据源请求超时（{self.timeout_sec:g} 秒）",
                code="DATA_TIMEOUT",
                details={"timeout_sec": self.timeout_sec},
            )
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise DataSourceError(
                    f"HTTP 数据源请求超时（{self.timeout_sec:g} 秒）",
                    code="DATA_TIMEOUT",
                    details={"timeout_sec": self.timeout_sec},
                )
            raise DataSourceError(
                f"无法连接 HTTP 数据源：{reason}",
                code="DATA_CONNECTION_ERROR",
                details={"error": str(reason)},
            )
        except OSError as exc:
            raise DataSourceError(
                f"HTTP 数据源请求失败：{exc}",
                code="DATA_CONNECTION_ERROR",
                details={"error": str(exc)},
            )
        text = raw.decode("utf-8-sig", errors="replace") if raw else ""
        try:
            payload = json.loads(text)
        except Exception as exc:
            raise DataSourceError(
                "HTTP 数据源返回的不是合法 JSON",
                code="DATA_INVALID",
                details={"error": str(exc)},
            )
        if isinstance(payload, list):
            rows: Any = payload
        elif isinstance(payload, dict):
            rows = payload.get("data")
            if rows is None:
                rows = payload.get("klines")
            if rows is None:
                raise DataSourceError(
                    "HTTP 数据源响应缺少 data / klines 数组", code="DATA_INVALID"
                )
        else:
            raise DataSourceError(
                "HTTP 数据源响应必须是对象或数组", code="DATA_INVALID"
            )
        clean = _normalize_klines(rows, source_name="HTTP 数据源")
        if realtime:
            return clean[-lim:]
        if end is not None:
            clean = [bar for bar in clean if bar["time"] <= end]
        return clean[-lim:]

    def get_historical(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        return self._fetch(symbol, timeframe, limit, end_time, realtime=False)

    def get_realtime(self, symbol: str, timeframe: str, limit: int = 100) -> List[Dict[str, Any]]:
        return self._fetch(symbol, timeframe, limit, None, realtime=True)

    def health(self) -> Dict[str, Any]:
        info = super().health()
        info.update({"ok": bool(self.base_url), "base_url": self.base_url})
        return info


BUILTIN_SOURCE_CLASSES = {
    "synthetic": SyntheticDataSource,
    "jsonfile": JsonFileDataSource,
    "sqlite": SqliteDataSource,
    "http": HttpDataSource,
    "okx": OkxMarketDataSource,
}

BUILTIN_SOURCE_DESCRIPTIONS = {
    "synthetic": "离线、可复现的合成研究行情；仅用于演示与测试，不代表真实市场。",
    "jsonfile": '读取 <dir>/<symbol>_<timeframe>.json 中的 K 线数组或 {"klines":[...]}。',
    "sqlite": "读取 SQLite klines 表（symbol,timeframe,time,open,high,low,close,volume），参数化查询。",
    "http": "GET {base_url}{klines_path} 查询远程 K 线 JSON（接受 data / klines / 裸数组）。",
    "okx": "通过 OKX 公共行情接口实时读取 K 线；回测使用已收盘 K 线；支持全部历史分页。",
}

__all__ = [
    "SyntheticDataSource",
    "JsonFileDataSource",
    "SqliteDataSource",
    "HttpDataSource",
    "OkxMarketDataSource",
    "BUILTIN_SOURCE_CLASSES",
    "BUILTIN_SOURCE_DESCRIPTIONS",
    "_normalize_klines",
    "_normalize_symbols",
]
