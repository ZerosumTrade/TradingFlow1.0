"""LiveEngine 的账户杠杆 mixin（从 engine.py 保守拆分）。

本模块只承载与账户实际杠杆相关的方法：``_catalog_max_leverage`` / ``_leverage_for`` /
``_refresh_leverages`` / ``set_symbol_leverage``。订单提交、平仓结算、风控与策略循环
仍保留在 ``engine.py`` 的 ``LiveEngine`` 中，本次拆分不改动成交核心语义。

约定
====
* 本模块**不得** import ``engine.py``（防止循环导入）；仅依赖 ``engine_helpers``、
  ``LiveError``、适配器异常类型与 ``now_ms``。
* 所有 ``self.*`` 状态由 ``LiveEngine.__init__`` 初始化：``adapter`` / ``symbol_map`` /
  ``symbol_list`` / ``_state_lock`` / ``_exec_lock`` / ``leverage_map`` /
  ``leverage_updated_at_ms`` / ``_leverage_loaded_at`` / ``_risk_leverage``；宿主方法
  ``_log`` / ``_throttled`` / ``_is_running`` / ``_is_hedge_mode`` /
  ``_adapt_exchange_error`` 仍由 ``LiveEngine`` 提供。
* 方法体与拆分前一致（仅模块级名称改为从 ``engine_helpers`` 导入），锁、日志、错误码、
  返回值与状态更新顺序均未改变。
"""

from __future__ import annotations

import copy
import math
import time
from typing import Any, Dict, Optional

from ..adapters.base import ExchangeAuthError
from ..utils import now_ms
from .engine_helpers import _LEVERAGE_TTL_SEC, _to_float
from .errors import LiveError


class LiveEngineLeverageMixin:
    """账户实际杠杆（OKX per-symbol / per-side）方法；由 ``LiveEngine`` 继承。"""

    # ------------------------------------------------------------------ 账户实际杠杆（OKX per-symbol / per-side）
    def _catalog_max_leverage(self, symbol: str) -> Optional[float]:
        """max_leverage 回退：symbols meta → 适配器的 instruments.json 目录 helper。"""
        meta = self.symbol_map.get(str(symbol)) or {}
        lev = _to_float(meta.get("max_leverage"), None)
        if lev is not None and lev > 0:
            return float(lev)
        helper = getattr(self.adapter, "_catalog_max_leverage", None)
        if callable(helper):
            try:
                lev = _to_float(helper(symbol), None)
                if lev is not None and lev > 0:
                    return float(lev)
            except Exception:
                pass
        return None

    def _leverage_for(self, symbol: str, side: Optional[str] = None) -> float:
        """返回该标的该方向应使用的杠杆（>0）。

        优先 ``leverage_map[symbol][side]``（``long``/``short``；兼容 ``buy``/``sell``），
        其次该标的综合 ``leverage``，再次单边字段；未知标的/无 map/值无效 →
        回退 ``_risk_leverage``（Paper 及旧行为完全不变）。
        """
        fallback = self._risk_leverage if (self._risk_leverage and self._risk_leverage > 0) else 5.0
        sym = str(symbol or "")
        with self._state_lock:
            row = self.leverage_map.get(sym)
            row = dict(row) if isinstance(row, dict) else None
        if not row:
            return float(fallback)
        side_key = str(side or "").strip().lower()
        if side_key in ("buy", "long"):
            side_key = "long"
        elif side_key in ("sell", "short"):
            side_key = "short"
        if side_key in ("long", "short", "net"):
            val = _to_float(row.get(side_key), None)
            if val is not None and val > 0:
                return float(val)
        val = _to_float(row.get("leverage"), None)
        if val is not None and val > 0:
            return float(val)
        for key in ("long", "short", "net"):
            val = _to_float(row.get(key), None)
            if val is not None and val > 0:
                return float(val)
        return float(fallback)

    def _refresh_leverages(self, force: bool = False) -> bool:
        """同步账户实际杠杆到 ``self.leverage_map``（OKX /account/leverage-info）。

        * 适配器无 ``get_leverages``（Paper/旧插件）→ 直接返回 False，不改任何状态；
        * 正常轮询按 ``_LEVERAGE_TTL_SEC``（20s）节流，不每次轮询都打请求；``force=True`` 立即刷新；
        * 失败只记 throttled WARNING 并保留旧值，绝不抛出/不阻塞启动与交易；
        * 逐标的映射字段受限：symbol/long/short/net/leverage/max_leverage/mgn_mode/source/updated_at_ms；
        * max_leverage 若适配器未给：从 symbol_map（controller/bootstrap 补的 catalog meta）
          或适配器目录 helper 回退补全。
        """
        getter = getattr(self.adapter, "get_leverages", None)
        if not callable(getter):
            return False
        now = time.time()
        if not force and self._leverage_loaded_at and (now - self._leverage_loaded_at) < _LEVERAGE_TTL_SEC:
            return False
        with self._state_lock:
            wanted = list(self.symbol_list)
        if not wanted:
            return False
        self._leverage_loaded_at = now
        try:
            try:
                raw = getter(wanted, force=bool(force))
            except TypeError:
                raw = getter(wanted)
        except Exception as exc:
            self._throttled(
                "leverages",
                "刷新账户杠杆失败，保留旧值",
                {"error": str(getattr(exc, "message", exc) or exc)[:200], "adapter": getattr(self.adapter, "adapter_id", None)},
                category="errors",
                level="WARNING",
                interval=20.0,
            )
            return False
        if not isinstance(raw, dict):
            self._throttled("leverages_format", "账户杠杆返回格式异常，保留旧值", {"type": type(raw).__name__})
            return False
        normalized: Dict[str, Dict[str, Any]] = {}
        for sym in wanted:
            entry = raw.get(sym)
            if not isinstance(entry, dict):
                continue
            long_v = _to_float(entry.get("long"), None)
            short_v = _to_float(entry.get("short"), None)
            net_v = _to_float(entry.get("net"), None)
            long_v = float(long_v) if (long_v is not None and long_v > 0) else None
            short_v = float(short_v) if (short_v is not None and short_v > 0) else None
            net_v = float(net_v) if (net_v is not None and net_v > 0) else None
            lev = _to_float(entry.get("leverage"), None)
            if lev is None or lev <= 0:
                if long_v is not None and short_v is not None:
                    lev = long_v if abs(long_v - short_v) < 1e-9 else max(long_v, short_v)
                elif long_v is not None:
                    lev = long_v
                elif short_v is not None:
                    lev = short_v
                else:
                    lev = net_v
            if lev is None or lev <= 0:
                continue
            max_lev = _to_float(entry.get("max_leverage"), None)
            if max_lev is None or max_lev <= 0:
                max_lev = self._catalog_max_leverage(sym)
            try:
                updated_i = int(entry.get("updated_at_ms")) if entry.get("updated_at_ms") is not None else 0
            except (TypeError, ValueError):
                updated_i = 0
            normalized[sym] = {
                "symbol": str(entry.get("symbol") or sym),
                "long": long_v,
                "short": short_v,
                "net": net_v,
                "leverage": float(lev),
                "max_leverage": float(max_lev) if (max_lev is not None and max_lev > 0) else None,
                "mgn_mode": str(entry.get("mgn_mode") or getattr(self.adapter, "td_mode", "cross") or "cross"),
                "source": str(entry.get("source") or "okx_account"),
                "updated_at_ms": updated_i or now_ms(),
            }
        if not normalized:
            self._throttled(
                "leverages_empty",
                "账户杠杆刷新未返回有效数据，保留旧值",
                {"symbols": len(wanted), "returned": len(raw)},
            )
            return False
        with self._state_lock:
            old = dict(self.leverage_map)
            merged = dict(self.leverage_map)
            merged.update(normalized)
            self.leverage_map = merged
            self.leverage_updated_at_ms = now_ms()
            updated_at = self.leverage_updated_at_ms
        changed: Dict[str, Dict[str, Any]] = {}
        for sym, item in normalized.items():
            prev = old.get(sym) or {}
            if (prev.get("long"), prev.get("short"), prev.get("leverage"), prev.get("max_leverage")) != (
                item["long"], item["short"], item["leverage"], item["max_leverage"],
            ):
                changed[sym] = {
                    "long": item["long"],
                    "short": item["short"],
                    "leverage": item["leverage"],
                    "max_leverage": item["max_leverage"],
                }
        if changed:
            sample = list(changed.items())[:12]
            self._log(
                "market",
                "账户杠杆已同步：%d 个标的（%s%s）"
                % (
                    len(normalized),
                    ", ".join("%s=%gx" % (s, v["leverage"]) for s, v in sample),
                    " 等" if len(changed) > len(sample) else "",
                ),
                {
                    "source": "okx_account",
                    "count": len(normalized),
                    "changed": len(changed),
                    "updated": {s: v for s, v in sample},
                    "leverage_updated_at_ms": updated_at,
                },
            )
        return True

    def set_symbol_leverage(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """修改当前 active 标的的账户实际杠杆（OKX ``/account/set-leverage``；Paper 不支持）。

        payload：``{symbol, leverage}``；须引擎运行、symbol 为 active 且 tradable。
        leverage 必须为 1..max 的整数（整数值 float / 数字字符串可接受；max = leverage_map 的
        max_leverage → meta.max_leverage → 100）；非法抛 ``LiveError("INVALID_LEVERAGE", 400)``。

        * adapter 无 ``set_leverage``（Paper）→ ``LiveError("LEVERAGE_NOT_SUPPORTED", 400)``，
          消息说明 Paper 杠杆由 ``live.paper.leverage`` 决定（当前 X×）。
        * adapter 异常经 ``_adapt_exchange_error`` 映射；认证/权限类（ExchangeAuthError，或
          code 含 AUTH/PERMISSION/CREDENTIALS、消息含“权限”）在消息后追加只读/无权限 Key 提示，
          保留原 code/status/details。
        * **仅成功时**更新 ``self.leverage_map[sym]`` 与 ``self.leverage_updated_at_ms``；
          失败/并发异常保持旧 map。成功写 system 日志（不含密钥），返回
          ``{ok, symbol, leverage, long, short, max_leverage, mgn_mode, leverage_map, leverage_updated_at_ms}``。
        """
        payload = payload if isinstance(payload, dict) else {}
        with self._exec_lock:
            if not self._is_running():
                raise LiveError("实盘引擎未运行（当前可能为回测模式）", "LIVE_ENGINE_UNAVAILABLE", 503)
            sym = str(payload.get("symbol") or "").strip()
            if not sym:
                raise LiveError("缺少标的 symbol", "INVALID_SYMBOL", 400)
            meta = self.symbol_map.get(sym)
            if not isinstance(meta, dict):
                raise LiveError("未知或未激活的标的：%s" % sym, "INVALID_SYMBOL", 400, {"symbol": sym})
            if meta.get("tradable", True) is False:
                raise LiveError(
                    "该品种仅提供行情，不支持设置杠杆（当前仅支持 USDT 线性永续）",
                    "INSTRUMENT_NOT_TRADABLE",
                    400,
                    {"symbol": sym, "inst_type": meta.get("inst_type")},
                )
            old_entry = self.leverage_map.get(sym)
            old_entry = dict(old_entry) if isinstance(old_entry, dict) else {}
            max_lev = _to_float(old_entry.get("max_leverage"), None)
            if max_lev is None or max_lev <= 0:
                max_lev = _to_float(meta.get("max_leverage"), None)
            if max_lev is None or max_lev <= 0:
                max_lev = 100.0
            max_lev = float(max_lev)
            raw = payload.get("leverage")
            lev = _to_float(raw, None)
            if (
                isinstance(raw, bool)
                or lev is None
                or not math.isfinite(lev)
                or abs(lev - round(lev)) > 1e-9
            ):
                raise LiveError(
                    "杠杆必须为 1..%g 的整数" % max_lev,
                    "INVALID_LEVERAGE",
                    400,
                    {
                        "symbol": sym,
                        "leverage": (str(raw)[:60] if isinstance(raw, (str, int, float, type(None))) else type(raw).__name__),
                        "max_leverage": max_lev,
                    },
                )
            lev_i = int(round(lev))
            if lev_i < 1 or lev_i > max_lev + 1e-9:
                raise LiveError(
                    "杠杆必须为 1..%g 的整数（当前请求 %d）" % (max_lev, lev_i),
                    "INVALID_LEVERAGE",
                    400,
                    {"symbol": sym, "leverage": lev_i, "max_leverage": max_lev},
                )
            setter = getattr(self.adapter, "set_leverage", None)
            if not callable(setter):
                # Paper / 无杠杆接口的适配器：保持旧行为，不修改任何状态。
                raise LiveError(
                    "Paper 模拟盘杠杆由配置 live.paper.leverage 决定（当前 %g×），不支持逐标的修改；仅 OKX 账户支持切换杠杆。"
                    % (self._risk_leverage or 5.0),
                    "LEVERAGE_NOT_SUPPORTED",
                    400,
                )
            try:
                res = setter(sym, lev_i)
            except LiveError:
                raise
            except Exception as exc:
                err = self._adapt_exchange_error(exc)
                code_u = str(getattr(err, "code", "") or "").upper()
                msg_s = str(getattr(err, "message", "") or "")
                is_auth = isinstance(exc, ExchangeAuthError) or any(
                    token in code_u for token in ("AUTH", "PERMISSION", "CREDENTIALS")
                ) or ("权限" in msg_s)
                if is_auth:
                    err = LiveError(
                        msg_s + "（修改杠杆需要交易权限的 API Key；当前只读/无权限 Key 无法设置）",
                        code=err.code,
                        status=err.status,
                        details=err.details,
                    )
                # 失败：map / leverage_updated_at_ms 保持旧值，仅记录不含密钥的告警。
                self._log(
                    "system",
                    "设置标的杠杆失败：%s（%s）" % (sym, err.code),
                    {"symbol": sym, "leverage": lev_i, "code": err.code, "adapter": getattr(self.adapter, "adapter_id", None)},
                    "WARNING",
                )
                raise err from exc
            if not isinstance(res, dict):
                raise LiveError("设置杠杆返回格式异常", "LEVERAGE_SET_FAILED", 502, {"symbol": sym})
            if res.get("ok") is False:
                raise LiveError(
                    str(res.get("message") or res.get("error") or "设置杠杆失败"),
                    str(res.get("code") or "LEVERAGE_SET_FAILED"),
                    400,
                    {"symbol": sym},
                )
            eff = _to_float(res.get("leverage"), None)
            if eff is None or eff <= 0:
                eff = float(lev_i)
            eff = float(eff)
            long_v = _to_float(res.get("long"), None)
            short_v = _to_float(res.get("short"), None)
            long_v = float(long_v) if (long_v is not None and long_v > 0) else eff
            short_v = float(short_v) if (short_v is not None and short_v > 0) else eff
            net_v = _to_float(res.get("net"), None)
            if net_v is not None and net_v <= 0:
                net_v = None
            if net_v is None:
                old_net = _to_float(old_entry.get("net"), None)
                if self._is_hedge_mode():
                    net_v = float(old_net) if (old_net is not None and old_net > 0) else None
                else:
                    # net / Paper 类：净仓杠杆即该值（Paper 不会走到这里）
                    net_v = eff
            max_final = _to_float(res.get("max_leverage"), None)
            if max_final is None or max_final <= 0:
                max_final = max_lev
            max_final = float(max_final)
            mgn = str(res.get("mgn_mode") or old_entry.get("mgn_mode") or getattr(self.adapter, "td_mode", "cross") or "cross")
            try:
                updated_i = int(res.get("updated_at_ms")) if res.get("updated_at_ms") is not None else 0
            except (TypeError, ValueError):
                updated_i = 0
            now_i = now_ms()
            entry = {
                "symbol": sym,
                "long": long_v,
                "short": short_v,
                "net": (float(net_v) if net_v is not None else None),
                "leverage": eff,
                "max_leverage": max_final,
                "mgn_mode": mgn,
                "source": "okx_account",
                "updated_at_ms": updated_i or now_i,
            }
            with self._state_lock:
                merged = dict(self.leverage_map)
                merged[sym] = dict(entry)
                self.leverage_map = merged
                self.leverage_updated_at_ms = now_i
                self._leverage_loaded_at = time.time()
            self._log(
                "system",
                "标的杠杆已更新：%s → %g×（long=%g×, short=%g×，最大 %g×）" % (sym, eff, long_v, short_v, max_final),
                {
                    "symbol": sym,
                    "leverage": eff,
                    "long": long_v,
                    "short": short_v,
                    "max_leverage": max_final,
                    "mgn_mode": mgn,
                    "source": "okx_account",
                    "leverage_updated_at_ms": now_i,
                    "adapter": getattr(self.adapter, "adapter_id", None),
                },
            )
            return {
                "ok": True,
                "symbol": sym,
                "leverage": eff,
                "long": long_v,
                "short": short_v,
                "max_leverage": max_final,
                "mgn_mode": mgn,
                "leverage_map": copy.deepcopy(entry),
                "leverage_updated_at_ms": now_i,
            }
