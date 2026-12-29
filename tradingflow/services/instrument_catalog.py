"""OKX 全量标的目录（``config/instruments.json``，schema=tradingflow.instruments.v1）。

* 只读目录：加载 2,135 个 OKX SPOT / SWAP / FUTURES 标的元数据；不把它们全部加入
  交易引擎的 active symbols（active 仍由 ``symbols.json`` + 按需 ``activate_symbol`` 决定）。
* 文件查找顺序：``<data_dir>/config/instruments.json`` → ``<resource_root>/config/instruments.json``
  → ``<app_dir>/config/instruments.json`` → 项目 ``config/instruments.json``。
* 缺失/损坏时返回空目录（不崩溃），由调用方展示“目录不可用”。
* 本模块只读文件，绝不写配置；不包含任何密钥。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

__all__ = ["InstrumentCatalog", "CATALOG_FILENAME", "CATALOG_SCHEMA"]

CATALOG_FILENAME = "instruments.json"
CATALOG_SCHEMA = "tradingflow.instruments.v1"
_DEFAULT_TRADING_SCOPE = "仅 USDT 线性永续（SWAP, ctType=linear, settleCcy=USDT）可下单；现货/交割/反向永续仅行情。"


def _to_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if out != out or out in (float("inf"), float("-inf")):
        return default
    return out


def _positive(value: Any, default: float) -> float:
    num = _to_float(value, None)
    if num is None or num <= 0:
        return default
    return float(num)


def _normalize_row(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """把目录行规范为 Paper / OKX / 交易引擎可直接使用的 meta（缺省字段补默认值）。"""
    if not isinstance(raw, dict):
        return None
    symbol = str(raw.get("symbol") or "").strip()
    if not symbol:
        return None
    row = dict(raw)
    row["symbol"] = symbol
    base = str(row.get("base") or symbol.split("-")[0] or symbol)
    quote = str(row.get("quote") or (symbol.split("-")[1] if "-" in symbol else "USDT"))
    inst_type = str(row.get("inst_type") or row.get("instType") or "").strip().upper()
    if not inst_type:
        inst_type = "SWAP" if symbol.endswith("-SWAP") else "SPOT"
    row["base"] = base
    row["quote"] = quote
    row["inst_type"] = inst_type
    row["type_label"] = str(row.get("type_label") or {"SWAP": "永续", "SPOT": "现货", "FUTURES": "交割"}.get(inst_type, "品种"))
    row["display"] = str(row.get("display") or "%s/%s" % (base, quote))
    row["name"] = str(row.get("name") or row["display"])
    row["inst_family"] = str(row.get("inst_family") or "%s-%s" % (base, quote))
    row["settle_ccy"] = str(row.get("settle_ccy") or quote)
    row["ct_type"] = str(row.get("ct_type") or ("spot" if inst_type == "SPOT" else "linear"))
    row["category"] = str(row.get("category") or "")
    row["contract_size"] = _positive(row.get("contract_size"), 1.0)
    row["contract_ccy"] = str(row.get("contract_ccy") or base)
    row["price_precision"] = max(0, min(10, int(_to_float(row.get("price_precision"), 2) or 2)))
    row["qty_precision"] = max(0, min(12, int(_to_float(row.get("qty_precision"), 2) or 2)))
    row["tick_size"] = _positive(row.get("tick_size"), 10.0 ** (-row["price_precision"]))
    row["lot_step"] = _positive(row.get("lot_step"), 0.01)
    row["min_lots"] = _positive(row.get("min_lots"), row["lot_step"])
    row["max_lots"] = _positive(row.get("max_lots"), 1_000_000_000.0)
    row["max_leverage"] = _positive(row.get("max_leverage"), 1.0)
    row["tradable"] = bool(row.get("tradable") is True)
    row["trade_note"] = str(row.get("trade_note") or ("可交易" if row["tradable"] else "仅行情，不支持下单"))
    # Paper 合成行情/交易所需字段：目录中已给出（reference_price/volatility/base_volume/color）；
    # 个别缺失时给出安全默认值，保证任意目录标的都能生成行情。
    row["reference_price"] = _positive(row.get("reference_price"), 100.0)
    row["volatility"] = _positive(row.get("volatility"), 0.0015)
    row["base_volume"] = _positive(row.get("base_volume"), 5000.0)
    row["color"] = str(row.get("color") or "#F0B969")
    row["state"] = str(row.get("state") or "live")
    row["source"] = str(row.get("source") or "okx")
    if "expiry" not in row:
        row["expiry"] = None
    row.setdefault("display_kind", row["type_label"])
    return row


class InstrumentCatalog:
    """标的目录只读服务。线程安全（加载后只读；文件 mtime 变化时自动重载）。"""

    def __init__(self, paths: Any = None, logger: Any = None) -> None:
        self.paths = paths
        self.logger = logger
        self.path: Optional[Path] = None
        self.schema: str = CATALOG_SCHEMA
        self.source: str = ""
        self.captured_at: Optional[str] = None
        self.trading_scope: str = _DEFAULT_TRADING_SCOPE
        self.counts: Dict[str, int] = {"SPOT": 0, "SWAP": 0, "FUTURES": 0, "TOTAL": 0, "TRADABLE_SWAP_USDT": 0}
        self.rows: List[Dict[str, Any]] = []
        self.map: Dict[str, Dict[str, Any]] = {}
        self._mtime_ns: int = 0
        self._error: Optional[str] = None
        self._load()

    # ------------------------------------------------------------ 查找 / 加载
    def _candidate_paths(self) -> List[Path]:
        candidates: List[Path] = []
        paths = self.paths
        if paths is not None:
            for attr, rel in (
                ("config_dir", CATALOG_FILENAME),
                ("resource_root", "config/" + CATALOG_FILENAME),
                ("app_dir", "config/" + CATALOG_FILENAME),
                ("data_dir", "config/" + CATALOG_FILENAME),
            ):
                root = getattr(paths, attr, None)
                if root:
                    candidates.append(Path(root) / rel)
        # 源码树兜底：tradingflow/services/instrument_catalog.py → <project>/config/instruments.json
        try:
            candidates.append(Path(__file__).resolve().parents[2] / "config" / CATALOG_FILENAME)
        except Exception:
            pass
        seen = set()
        out: List[Path] = []
        for item in candidates:
            try:
                key = str(item)
            except Exception:
                continue
            if key not in seen:
                seen.add(key)
                out.append(item)
        return out

    def _find_file(self) -> Optional[Path]:
        for candidate in self._candidate_paths():
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
        return None

    def _load(self) -> None:
        path = self._find_file()
        self.path = path
        if path is None:
            self._error = "未找到 instruments.json（config/instruments.json）"
            self._log_warning("未找到标的目录 instruments.json，目录为空（不影响核心 6 标的交易）", {"searched": [str(p) for p in self._candidate_paths()]})
            return
        try:
            mtime_ns = path.stat().st_mtime_ns
        except OSError:
            mtime_ns = 0
        import json

        try:
            with path.open("r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
        except Exception as exc:
            self._error = "标的目录读取失败：%s" % exc
            self._log_warning("标的目录 instruments.json 读取失败（目录为空）", {"path": str(path), "error": str(exc)})
            return
        if not isinstance(data, dict):
            self._error = "标的目录格式异常（顶层必须为对象）"
            self._log_warning("标的目录 instruments.json 格式异常", {"path": str(path)})
            return
        raw_rows = data.get("instruments")
        if not isinstance(raw_rows, list):
            raw_rows = data.get("rows") if isinstance(data.get("rows"), list) else []
        rows: List[Dict[str, Any]] = []
        seen = set()
        for raw in raw_rows:
            row = _normalize_row(raw)
            if row is None or row["symbol"] in seen:
                continue
            seen.add(row["symbol"])
            rows.append(row)
        self.schema = str(data.get("schema") or CATALOG_SCHEMA)
        self.source = str(data.get("source") or "")
        self.captured_at = data.get("captured_at")
        self.trading_scope = str(data.get("trading_scope") or _DEFAULT_TRADING_SCOPE)
        raw_counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
        counts: Dict[str, int] = {}
        for key in ("SPOT", "SWAP", "FUTURES"):
            counts[key] = int(_to_float(raw_counts.get(key), 0) or 0) or sum(1 for r in rows if r["inst_type"] == key)
        counts["TOTAL"] = len(rows)
        counts["TRADABLE_SWAP_USDT"] = sum(1 for r in rows if r.get("tradable") is True)
        self.counts = counts
        self.rows = rows
        self.map = {r["symbol"]: r for r in rows}
        self._mtime_ns = mtime_ns
        self._error = None
        self._log_info(
            "标的目录已加载：%d 个（SPOT %d / SWAP %d / FUTURES %d，可交易 %d）"
            % (counts["TOTAL"], counts["SPOT"], counts["SWAP"], counts["FUTURES"], counts["TRADABLE_SWAP_USDT"]),
            {"path": str(path), "schema": self.schema, "captured_at": self.captured_at},
        )

    def refresh_if_changed(self) -> bool:
        """文件 mtime 变化时自动重载（可选；目录通常只读一次）。"""
        path = self.path or self._find_file()
        if path is None:
            return False
        try:
            mtime_ns = path.stat().st_mtime_ns
        except OSError:
            return False
        if mtime_ns != self._mtime_ns:
            self._load()
            return True
        return False

    # ------------------------------------------------------------ 日志（无密钥）
    def _log_info(self, message: str, data: Optional[Dict[str, Any]] = None) -> None:
        if self.logger is not None:
            try:
                self.logger.info("system", message, data or {})
            except Exception:
                pass

    def _log_warning(self, message: str, data: Optional[Dict[str, Any]] = None) -> None:
        if self.logger is not None:
            try:
                self.logger.warning("system", message, data or {})
            except Exception:
                pass

    # ------------------------------------------------------------ 查询
    @property
    def rows(self) -> List[Dict[str, Any]]:
        return self._rows

    @rows.setter
    def rows(self, value: List[Dict[str, Any]]) -> None:
        self._rows = value

    @property
    def map(self) -> Dict[str, Dict[str, Any]]:
        return self._map

    @map.setter
    def map(self, value: Dict[str, Dict[str, Any]]) -> None:
        self._map = value

    @property
    def error(self) -> Optional[str]:
        return self._error

    def get(self, symbol: Any) -> Optional[Dict[str, Any]]:
        sym = str(symbol or "").strip()
        if not sym:
            return None
        row = self._map.get(sym)
        return dict(row) if isinstance(row, dict) else None

    def summary(self) -> Dict[str, Any]:
        """bootstrap.catalog 使用的精简摘要（不携带 2135 行明细）。"""
        return {
            "total": int(self.counts.get("TOTAL") or len(self._rows)),
            "counts": dict(self.counts),
            "tradable": int(self.counts.get("TRADABLE_SWAP_USDT") or 0),
            "captured_at": self.captured_at,
            "source": self.source,
            "schema": self.schema,
            "trading_scope": self.trading_scope,
            "available": bool(self._rows),
            "error": self._error,
        }

    def list(
        self,
        *,
        search: Optional[str] = None,
        inst_type: Optional[str] = None,
        tradable: Optional[bool] = None,
        quote: Optional[str] = None,
        offset: int = 0,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        self.refresh_if_changed()
        rows = self._rows
        needle = str(search or "").strip().lower()
        type_filter = str(inst_type or "").strip().upper()
        quote_filter = str(quote or "").strip().upper()
        matched: List[Dict[str, Any]] = []
        for row in rows:
            if type_filter and row.get("inst_type") != type_filter:
                continue
            if quote_filter and str(row.get("quote") or "").upper() != quote_filter:
                continue
            if tradable is not None and bool(row.get("tradable")) != bool(tradable):
                continue
            if needle:
                hay = " ".join(
                    str(row.get(k) or "")
                    for k in ("symbol", "display", "name", "base", "quote", "inst_family", "type_label", "category")
                ).lower()
                if needle not in hay:
                    continue
            matched.append(row)
        try:
            off = max(0, int(offset or 0))
        except (TypeError, ValueError):
            off = 0
        if limit is None or str(limit).strip() == "":
            selected = matched[off:]
        else:
            try:
                lim = max(0, int(limit))
            except (TypeError, ValueError):
                lim = 0
            selected = matched[off:off + lim]
        return {
            "instruments": [dict(r) for r in selected],
            "count": len(selected),
            "matched": len(matched),
            "total": len(rows),
            "offset": off,
            "limit": limit,
            "counts": dict(self.counts),
            "tradable": int(self.counts.get("TRADABLE_SWAP_USDT") or 0),
            "captured_at": self.captured_at,
            "source": self.source,
            "schema": self.schema,
            "trading_scope": self.trading_scope,
        }


__all__ = ["InstrumentCatalog", "CATALOG_FILENAME", "CATALOG_SCHEMA"]
