# -*- coding: utf-8 -*-
"""TradingFlow 数据源插件示例模板（可运行，不会自动加载）。

用途
====
把本文件复制到运行数据目录的 ``plugins/datasources/`` 下，并准备好 CSV 行情文件：

    <data_dir>/plugins/datasources/template_datasource.py
    <data_dir>/market_data/csv/BTC-USDT-SWAP_5m.csv

``<data_dir>`` 在源码运行时是 ``var/``，绿色版是 ``<app>/data``，安装版是
``%LOCALAPPDATA%\\TradingFlow``。复制后无需重启：注册表按文件内容摘要扫描，
下次 ``list_sources()`` / ``create()`` 会自动加载（也可调用 ``refresh()``）。
**本文件放在 ``examples/`` 中不会自动加载。**

然后在 ``<data_dir>/config/data_sources.json`` 的 ``sources`` 中加入（也可以直接
在界面/配置里切换 ``active``）：

```json
{
  "active": "template_csv",
  "sources": {
    "template_csv": {
      "source_id": "template_csv",
      "display_name": "Template CSV 本地行情",
      "dir": "market_data/csv"
    }
  }
}
```

CSV 格式（UTF-8，带表头，第一行必须是表头）::

    time,open,high,low,close,volume
    1766558400000,68250.0,68310.5,68190.2,68280.1,120.5
    ...

* ``time`` 为 UTC 毫秒（也兼容 ISO-8601，例如 ``2026-12-24T00:00:00Z``）。
* 文件名为 ``<symbol>_<timeframe>.csv``，例如 ``BTC-USDT-SWAP_5m.csv``。
* K 线需按时间升序；本模板会排序并校验 OHLC 合法性，坏行直接报错而不是静默跳过。
* 仅用于回测/研究数据源；实时模式默认退化为"返回文件最后 limit 根"。若需要真正
  的实时推送/轮询，请重写 ``get_realtime``。

设计要点（写真实数据源时请对照）
================================
1. 继承 ``tradingflow.datasources.base.KlineDataSource``，设置类属性 ``source_id``
   （唯一，不能与内置 synthetic/jsonfile/sqlite/http 重复）、``display_name``、
   ``is_demo``。注册表会传入 ``(config=, symbols=, data_dir=, logger=)``。
2. K 线字段固定为 ``{time, open, high, low, close, volume}``（升序，UTC 毫秒）；
   时间只能是整数毫秒，不能是字符串，否则因子/回测会报错。
3. 失败时抛 ``DataSourceError(..., code=...)``，便于 API 返回可读错误。
4. 不要硬编码绝对路径：相对路径应基于 ``self.data_dir`` 解析；无 ``data_dir``
   时退化为当前工作目录或插件目录。
5. 插件在每次 ``create()`` 时实例化并调用 ``connect()``；请在 ``close()`` 释放
   文件句柄/连接。不要做网络请求以外的重副作用。
6. 上线真实数据前确认数据许可、复权/合约切换、时区与缺失根的处理。
"""
from __future__ import annotations

import csv
import datetime as _dt
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from tradingflow.datasources.base import DataSourceError, KlineDataSource

_HEADERS = ("time", "open", "high", "low", "close", "volume")


def _parse_time(value: Any) -> int:
    """把毫秒整数或 ISO-8601 字符串转换为 UTC 毫秒。"""
    if isinstance(value, (int, float)):
        num = int(value)
        return num
    text = str(value or "").strip()
    if not text:
        raise ValueError("time 为空")
    if text.isdigit():
        return int(text)
    iso = text.replace("Z", "+00:00")
    try:
        dt = _dt.datetime.fromisoformat(iso)
    except ValueError:
        raise ValueError("time 既不是毫秒也不是 ISO-8601: %r" % (text,))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return int(dt.timestamp() * 1000)


class TemplateCsvSource(KlineDataSource):
    """从 CSV 文件读取 K 线的最小示例数据源（只读、本地、无网络）。"""

    source_id = "template_csv"
    display_name = "Template CSV 本地行情"
    is_demo = False
    supports_realtime = False  # 实时查询退化为文件尾部；UI 不会标"实时"

    def __init__(self, config=None, symbols=None, data_dir=None, logger=None, **kwargs):
        super().__init__(config=config or {}, symbols=symbols or [], data_dir=data_dir, logger=logger)
        self.dir_name = str(self.config.get("dir") or "market_data/csv")
        self.max_rows = int(self.config.get("max_rows") or 200000)
        self._cache: Dict[str, List[Dict[str, Any]]] = {}
        self._cache_mtime: Dict[str, float] = {}

    # ------------------------------------------------------------------ 路径与读取
    def _base_dir(self) -> Path:
        raw = Path(self.dir_name).expanduser()
        if raw.is_absolute():
            return raw
        root = self.data_dir if self.data_dir is not None else Path.cwd()
        return Path(root) / raw

    def _path_for(self, symbol: str, timeframe: str) -> Path:
        # 只允许在配置目录内取文件；禁止通过 symbol/timeframe 穿越到其它目录。
        safe_symbol = str(symbol).replace("/", "_").replace("\\", "_").replace("..", "_")
        safe_tf = str(timeframe).replace("/", "_").replace("\\", "_").replace("..", "_")
        return self._base_dir() / ("%s_%s.csv" % (safe_symbol, safe_tf))

    def _read_file(self, path: Path) -> List[Dict[str, Any]]:
        """读取并校验 CSV；按 mtime 缓存已解析结果。"""
        if not path.is_file():
            raise DataSourceError(
                "数据文件不存在：%s" % path.name,
                code="DATA_NOT_FOUND",
                details={"file": path.name},
            )
        try:
            mtime = os.path.getmtime(path)
        except OSError as exc:
            raise DataSourceError("无法访问数据文件：%s" % path.name, code="DATA_IO_ERROR", details={"reason": str(exc)})
        key = str(path)
        if key in self._cache and self._cache_mtime.get(key) == mtime:
            return self._cache[key]

        rows: List[Dict[str, Any]] = []
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh)
                if reader.fieldnames is None:
                    raise DataSourceError("CSV 缺少表头：%s" % path.name, code="DATA_INVALID")
                fieldnames = [str(name or "").strip().lower() for name in reader.fieldnames]
                missing = [name for name in _HEADERS if name not in fieldnames]
                if missing:
                    raise DataSourceError(
                        "CSV 缺少列：%s" % ", ".join(missing),
                        code="DATA_INVALID",
                        details={"file": path.name},
                    )
                for line_no, raw in enumerate(reader, start=2):
                    # DictReader 的键保持原始大小写；这里按小写映射一次
                    row = {(k or "").strip().lower(): v for k, v in raw.items()}
                    if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
                        continue  # 跳过完全空行
                    try:
                        time_ms = _parse_time(row.get("time"))
                        open_px = float(row["open"])
                        high_px = float(row["high"])
                        low_px = float(row["low"])
                        close_px = float(row["close"])
                        volume = float(row["volume"])
                    except (TypeError, ValueError, KeyError) as exc:
                        raise DataSourceError(
                            "CSV 第 %d 行解析失败：%s" % (line_no, exc),
                            code="DATA_INVALID",
                            details={"file": path.name, "line": line_no},
                        )
                    if min(open_px, high_px, low_px, close_px) <= 0:
                        raise DataSourceError(
                            "CSV 第 %d 行价格必须大于 0" % line_no,
                            code="DATA_INVALID",
                            details={"file": path.name, "line": line_no},
                        )
                    if high_px < max(open_px, close_px) or low_px > min(open_px, close_px):
                        raise DataSourceError(
                            "CSV 第 %d 行 OHLC 不合法（high/low 与 open/close 矛盾）" % line_no,
                            code="DATA_INVALID",
                            details={"file": path.name, "line": line_no},
                        )
                    if volume < 0:
                        raise DataSourceError(
                            "CSV 第 %d 行 volume 不能为负" % line_no,
                            code="DATA_INVALID",
                            details={"file": path.name, "line": line_no},
                        )
                    rows.append(
                        {
                            "time": int(time_ms),
                            "open": open_px,
                            "high": high_px,
                            "low": low_px,
                            "close": close_px,
                            "volume": volume,
                        }
                    )
                    if len(rows) > self.max_rows:
                        raise DataSourceError(
                            "CSV 行数超过上限 %d，请拆分文件或调大 max_rows" % self.max_rows,
                            code="DATA_TOO_LARGE",
                            details={"file": path.name},
                        )
        except DataSourceError:
            raise
        except OSError as exc:
            raise DataSourceError("读取 CSV 失败：%s" % exc, code="DATA_IO_ERROR", details={"file": path.name})
        except UnicodeDecodeError as exc:
            raise DataSourceError(
                "CSV 不是 UTF-8 编码：%s" % exc,
                code="DATA_ENCODING_ERROR",
                details={"file": path.name},
            )

        if not rows:
            raise DataSourceError("CSV 没有数据行：%s" % path.name, code="DATA_EMPTY", details={"file": path.name})

        # 校验时间唯一并排序（文件顺序不保证升序时也能工作）
        rows.sort(key=lambda r: r["time"])
        deduped: List[Dict[str, Any]] = []
        for row in rows:
            if deduped and deduped[-1]["time"] == row["time"]:
                # 同一时间重复：以后出现的为准（覆盖）
                deduped[-1] = row
            else:
                deduped.append(row)
        if len(deduped) > self.max_rows:
            raise DataSourceError("CSV 行数超过上限", code="DATA_TOO_LARGE", details={"file": path.name})

        self._cache[key] = deduped
        self._cache_mtime[key] = mtime
        return deduped

    # ------------------------------------------------------------------ 接口实现
    def get_historical(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit or 1), 5000))
        rows = self._read_file(self._path_for(symbol, timeframe))
        if end_time is not None:
            end_ms = int(end_time)
            rows = [row for row in rows if row["time"] <= end_ms]
        if not rows:
            raise DataSourceError(
                "在指定时间之前没有数据：%s %s" % (symbol, timeframe),
                code="DATA_NOT_FOUND",
                details={"symbol": symbol, "timeframe": timeframe, "end_time": end_time},
            )
        return [dict(row) for row in rows[-limit:]]

    def get_realtime(self, symbol: str, timeframe: str, limit: int = 100) -> List[Dict[str, Any]]:
        """演示用实时：返回文件最后 limit 根；真实实时源请重写此方法。"""
        limit = max(1, min(int(limit or 1), 5000))
        rows = self._read_file(self._path_for(symbol, timeframe))
        return [dict(row) for row in rows[-limit:]]

    def close(self) -> None:
        self._cache.clear()
        self._cache_mtime.clear()

    def health(self) -> Dict[str, Any]:
        info = super().health()
        info["dir"] = str(self._base_dir())
        info["cached_files"] = len(self._cache)
        return info
