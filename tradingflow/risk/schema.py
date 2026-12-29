"""风控设置 schema：可调参数范围、默认值、OKX 下单限速依据与输入校验（v5.2）。

后端校验与原生「风控设置」UI 共用本模块，避免 UI 范围与后端接受范围不一致。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

__all__ = [
    "OKX_ORDER_LIMITS",
    "DEFAULT_MAX_ORDERS_PER_SECOND",
    "RISK_PARAM_SPECS",
    "RISK_PARAM_KEYS",
    "RISK_LOCKED_KEY",
    "ORDER_SIZE_MODES",
    "AUTO_ORDER_TYPES",
    "compute_auto_order_lots",
    "describe_order_sizing",
    "validate_risk_params",
    "merge_risk_settings",
    "risk_param_error_text",
]

# OKX API v5 下单相关限额（以官方文档为准；2026-12-27 核对）：
#   POST /api/v5/trade/order（单笔下单）: 60 requests / 2 seconds，User ID + Instrument ID
#   批量下单 POST /api/v5/trade/batch-orders: 300 orders / 2 seconds（每请求最多 20 单）
#   子账户维度: 1000 order requests / 2 seconds（新单 + 改单计入）
#   跟单带单（lead trader）标的: 4 orders / 2 seconds
# 说明：交易所限额按标的；本应用本地限额是账户级（跨标的）保护阈值。
OKX_ORDER_LIMITS: Dict[str, Any] = {
    "single_order_per_2s": 60,
    "single_order_per_second": 30.0,
    "batch_orders_per_2s": 300,
    "batch_max_orders_per_request": 20,
    "subaccount_order_requests_per_2s": 1000,
    "lead_trader_per_2s": 4,
    "rule_single": "User ID + Instrument ID（单笔下单接口）",
    "recommended_safety_ratio": 0.8,
    "recommended_per_second": 24,
    "hard_cap_per_second": 30,
    "checked_at": "2026-12-27",
    "source_url": "https://www.okx.com/docs-v5/en/#order-book-trading-trade-post-place-order",
    "overview_url": "https://www.okx.com/docs-v5/en/#overview",
    "note": "OKX 文档/限额可能调整，以交易所官方为准；本应用阈值是本地保护，不替代交易所限速或子账户/跟单规则。",
}
DEFAULT_MAX_ORDERS_PER_SECOND = int(OKX_ORDER_LIMITS["recommended_per_second"])

# v5.2 第 9 轮：每次下单仓位模式 / 自动交易订单类型（使用 API 提供的市价与限价两种订单模式）
ORDER_SIZE_MODES: Tuple[Dict[str, str], ...] = (
    {"value": "lots", "label": "固定手数（手）"},
    {"value": "notional", "label": "固定名义金额（USDT）"},
    {"value": "available_pct", "label": "可用保证金百分比（%）"},
    {"value": "equity_pct", "label": "账户权益百分比（%）"},
)
AUTO_ORDER_TYPES: Tuple[Dict[str, str], ...] = (
    {"value": "market", "label": "市价"},
    {"value": "limit", "label": "限价（带滑点保护）"},
)
_ORDER_SIZE_MODE_VALUES = tuple(str(x["value"]) for x in ORDER_SIZE_MODES)
_AUTO_ORDER_TYPE_VALUES = tuple(str(x["value"]) for x in AUTO_ORDER_TYPES)

# 参数顺序即 UI 默认顺序；min/max 同时用于后端校验与滑块范围。
# group: sizing=每次下单仓位与订单模式 / rate=频率与限速 / notional=名义与仓位 /
#        drawdown=回撤与熔断 / stop=止损止盈。
RISK_PARAM_SPECS: List[Dict[str, Any]] = [
    {
        "key": "order_size_mode", "label": "每次下单仓位模式", "kind": "enum",
        "default": "lots", "options": [dict(x) for x in ORDER_SIZE_MODES],
        "group": "sizing", "highlight": True,
        "desc": "自动交易每次开仓的仓位计算方式：固定手数 / 固定名义 / 可用保证金百分比 / 账户权益百分比；手动下单仍以交易面板手数为准（同样受最大可用仓位百分比约束）。",
    },
    {
        "key": "order_size_lots", "label": "每次下单手数", "kind": "float",
        "min": 0.001, "max": 1000000.0, "step": 0.001, "default": 1.0,
        "unit": "手", "group": "sizing", "highlight": True,
        "desc": "仓位模式=固定手数时，自动交易每次开仓使用的手数（按标的 lot_step 向下取整；不足最小手数或超过名义/仓位上限时自动缩量或跳过）。",
    },
    {
        "key": "order_size_notional", "label": "每次下单名义", "kind": "float",
        "min": 1.0, "max": 1000000.0, "step": 10.0, "default": 100.0,
        "unit": "USDT", "group": "sizing",
        "desc": "仓位模式=固定名义时，自动交易每次开仓的目标名义（qty × 标记价）；同时受单笔最大名义 / 最大持仓名义 / 最大可用仓位百分比约束。",
    },
    {
        "key": "order_size_available_pct", "label": "每次下单 · 可用保证金百分比", "kind": "float",
        "min": 0.1, "max": 100.0, "step": 0.5, "default": 10.0,
        "unit": "%", "group": "sizing",
        "desc": "仓位模式=可用保证金百分比时：本单保证金 = 可用资金 × 此百分比，名义 = 保证金 × 该标的该方向杠杆；同时受最大可用仓位百分比约束。",
    },
    {
        "key": "order_size_equity_pct", "label": "每次下单 · 账户权益百分比", "kind": "float",
        "min": 0.1, "max": 100.0, "step": 0.5, "default": 10.0,
        "unit": "%", "group": "sizing",
        "desc": "仓位模式=账户权益百分比时：本单保证金 = 账户权益 × 此百分比，名义 = 保证金 × 该标的该方向杠杆；同时受最大可用仓位百分比约束。",
    },
    {
        "key": "max_available_position_pct", "label": "最大可用仓位百分比", "kind": "float",
        "min": 1.0, "max": 100.0, "step": 1.0, "default": 100.0,
        "unit": "%", "group": "sizing", "highlight": True,
        "desc": "每笔开仓上限：本单名义（qty × 参考价）≤ 可用资金 × 杠杆 × 此百分比，即单笔最多占用「可用购买力」的比例；100%=最多用满全部可用保证金。手动与自动、市价与限价、net/hedge 两腿逐笔强制校验，超限拒单（RISK_POSITION_PCT）；自动开仓会据此自动缩量；与「最大持仓名义（已有 + 本单）」叠加生效。",
        "markers": [
            {"value": 50, "label": "稳健 50%", "role": "warn"},
            {"value": 100, "label": "100% 可用", "role": "danger"},
        ],
    },
    {
        "key": "auto_order_type", "label": "自动交易订单类型", "kind": "enum",
        "default": "market", "options": [dict(x) for x in AUTO_ORDER_TYPES],
        "group": "sizing",
        "desc": "API 提供的两种下单模式：市价或限价。自动交易开仓使用所选模式；限价开仓=可成交保护价（开多=标记价×(1+滑点%)，开空=标记价×(1−滑点%)），自动平仓/止损止盈始终市价确保离场。",
    },
    {
        "key": "auto_limit_offset_pct", "label": "自动限价滑点保护", "kind": "float",
        "min": 0.01, "max": 5.0, "step": 0.01, "default": 0.05,
        "unit": "%", "group": "sizing",
        "desc": "自动交易订单类型=限价时的可成交保护偏移：开多限价=标记价×(1+偏移%)，开空限价=标记价×(1−偏移%)；必须 ≤ 限价偏离上限（否则保存被拒）。",
    },
    {
        "key": "max_orders_per_second", "label": "每秒下单上限", "kind": "int",
        "min": 1, "max": 30, "step": 1, "default": DEFAULT_MAX_ORDERS_PER_SECOND,
        "unit": "笔/秒", "group": "rate", "highlight": True,
        "desc": "本地 1 秒滑动窗口；达到阈值后新开仓单立即被风控拒绝（RISK_RATE_LIMIT）。",
        "markers": [
            {"value": 24, "label": "推荐 24", "role": "warn"},
            {"value": 30, "label": "OKX 30/秒", "role": "danger"},
        ],
        "zones": [
            {"from": 1, "to": 24, "role": "safe"},
            {"from": 24, "to": 30, "role": "warn"},
        ],
    },
    {
        "key": "max_orders_per_minute", "label": "每分钟订单上限", "kind": "int",
        "min": 1, "max": 3600, "step": 10, "default": 12,
        "unit": "笔/分", "group": "rate",
        "desc": "最近 60 秒滑窗内的新开仓单上限（与每秒上限同时生效；reduce_only 平仓不计入）。",
        "markers": [],
    },
    {
        "key": "max_order_notional", "label": "单笔最大名义", "kind": "float",
        "min": 100.0, "max": 1000000.0, "step": 100.0, "default": 30000.0,
        "unit": "USDT", "group": "notional",
        "desc": "单笔委托名义价值（qty × 标记价）超过此值即拒绝。",
        "markers": [],
    },
    {
        "key": "max_position_notional", "label": "最大持仓名义", "kind": "float",
        "min": 100.0, "max": 5000000.0, "step": 100.0, "default": 60000.0,
        "unit": "USDT", "group": "notional",
        "desc": "单标的现有持仓 + 本单的名义合计上限（hedge 按两腿合计）。",
        "markers": [],
    },
    {
        "key": "min_order_notional", "label": "最小下单名义", "kind": "float",
        "min": 1.0, "max": 10000.0, "step": 1.0, "default": 5.0,
        "unit": "USDT", "group": "notional",
        "desc": "低于此名义的普通开仓单被拒绝；必须 ≤ 单笔最大名义。",
        "markers": [],
    },
    {
        "key": "max_price_deviation_pct", "label": "限价偏离上限", "kind": "float",
        "min": 0.1, "max": 20.0, "step": 0.1, "default": 1.5,
        "unit": "%", "group": "notional",
        "desc": "限价单价格相对标记价的最大偏离；市价单不参与。",
        "markers": [],
    },
    {
        "key": "max_drawdown_pct", "label": "最大回撤熔断", "kind": "float",
        "min": 1.0, "max": 100.0, "step": 0.5, "default": 12.0,
        "unit": "%", "group": "drawdown",
        "desc": "账户权益从峰值回撤达到此比例触发熔断，禁止新开仓（需开启「熔断保护」）。",
        "markers": [],
    },
    {
        "key": "max_consecutive_losses", "label": "连续亏损熔断", "kind": "int",
        "min": 1, "max": 100, "step": 1, "default": 3,
        "unit": "笔", "group": "drawdown",
        "desc": "连续亏损达到此笔数触发熔断（需开启「熔断保护」）。",
        "markers": [],
    },
    {
        "key": "breaker_cooldown_seconds", "label": "熔断冷却时间", "kind": "int",
        "min": 0, "max": 3600, "step": 30, "default": 300,
        "unit": "秒", "group": "drawdown",
        "desc": "任一熔断（最大回撤或连续亏损）触发后的最短冷却时长。仅在冷却结束且权益已高于熔断触发时权益后，下次权益更新/下单校验/平仓结算/快照读取才自动解除熔断，并以当前权益重置峰值、回撤、连亏与订单窗口；0 表示禁用自动解除，只能手动重置。",
        "markers": [],
    },
    {
        "key": "stop_loss_pct", "label": "止损比例", "kind": "float",
        "min": 0.1, "max": 50.0, "step": 0.1, "default": 1.2,
        "unit": "%", "group": "stop",
        "desc": "持仓相对开仓价的不利变动达到此比例触发止损（需开启「止损」）。",
        "markers": [],
    },
    {
        "key": "take_profit_pct", "label": "止盈比例", "kind": "float",
        "min": 0.1, "max": 100.0, "step": 0.1, "default": 2.4,
        "unit": "%", "group": "stop",
        "desc": "持仓相对开仓价的有利变动达到此比例触发止盈（需开启「止盈」）。",
        "markers": [],
    },
    {
        "key": "stop_loss_enabled", "label": "启用止损", "kind": "bool",
        "default": True, "group": "stop",
        "desc": "启用后按「止损比例」自动触发保护性平仓。",
    },
    {
        "key": "take_profit_enabled", "label": "启用止盈", "kind": "bool",
        "default": False, "group": "stop",
        "desc": "启用后按「止盈比例」自动触发保护性平仓。",
    },
    {
        "key": "circuit_breaker_enabled", "label": "启用熔断保护", "kind": "bool",
        "default": True, "group": "drawdown",
        "desc": "启用回撤 / 连续亏损熔断；关闭后仅保留名义、频率、偏离、保证金等校验。",
    },
]
RISK_PARAM_KEYS: Tuple[str, ...] = tuple(spec["key"] for spec in RISK_PARAM_SPECS)
_BY_KEY: Dict[str, Dict[str, Any]] = {spec["key"]: spec for spec in RISK_PARAM_SPECS}
RISK_LOCKED_KEY = "locked"
#: 不属于「风险参数」但允许出现在 risk.json 的元字段（锁/杠杆等）；校验/更新参数时忽略。
RISK_META_KEYS = ("locked", "leverage")


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _validate_one(key: str, value: Any) -> Tuple[Any, str]:
    spec = _BY_KEY.get(key)
    if spec is None:
        return None, "未知风控参数：%s" % key
    kind = spec["kind"]
    if kind == "enum":
        opts = [str(o.get("value")) for o in (spec.get("options") or []) if isinstance(o, dict)]
        if not isinstance(value, str) or value not in opts:
            return None, "%s 必须为以下之一：%s（当前 %r）" % (spec["label"], " / ".join(opts), value)
        return str(value), ""
    if kind == "bool":
        if not isinstance(value, (bool, int)) or isinstance(value, float):
            return None, "%s 必须为 true/false" % key
        return bool(value), ""
    if not _is_finite_number(value):
        return None, "%s 必须为有限数字" % key
    num = float(value)
    if kind == "int":
        if abs(num - round(num)) > 1e-9:
            return None, "%s 必须为整数" % key
        num = float(round(num))
    lo, hi = float(spec["min"]), float(spec["max"])
    if num < lo - 1e-9 or num > hi + 1e-9:
        unit = spec.get("unit", "")
        return None, "%s 需在 %s–%s %s 之间（当前 %s）" % (
            spec["label"], _fmt_bound(lo), _fmt_bound(hi), unit, _fmt_bound(num))
    if kind == "int":
        return int(round(num)), ""
    return round(num, 6), ""


def _fmt_bound(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else ("%.4f" % v).rstrip("0").rstrip(".")


def validate_risk_params(payload: Any, *, partial: bool = True) -> Tuple[Dict[str, Any], List[str]]:
    """校验风控参数更新。

    返回 ``(normalized, errors)``。partial=True 时只接受 payload 中出现的参数；
    空 payload 返回错误。未知键（含 locked 等元字段）一律报错，锁必须走专用接口。
    """
    errors: List[str] = []
    out: Dict[str, Any] = {}
    if not isinstance(payload, dict):
        return {}, ["风控参数更新必须为 JSON 对象"]
    if not payload:
        return {}, ["没有提供要修改的风控参数"]
    for key, raw in payload.items():
        if key not in _BY_KEY:
            errors.append("未知风控参数：%s" % key)
            continue
        val, err = _validate_one(str(key), raw)
        if err:
            errors.append(err)
        else:
            out[str(key)] = val
    if not partial:
        for key, spec in _BY_KEY.items():
            if key not in out:
                out[key] = spec["default"]
    return out, errors


def merge_risk_settings(current: Any) -> Dict[str, Any]:
    """把 risk.json 的当前值补齐为包含全部可调参数 + locked 的完整设置（不修改未知元字段）。"""
    raw = dict(current) if isinstance(current, dict) else {}
    out: Dict[str, Any] = {}
    for spec in RISK_PARAM_SPECS:
        key = spec["key"]
        val = raw.get(key, spec["default"])
        norm, err = _validate_one(key, val)
        out[key] = norm if not err else spec["default"]
    out[RISK_LOCKED_KEY] = bool(raw.get(RISK_LOCKED_KEY, False))
    out["leverage"] = raw.get("leverage", 1.0)
    return out


def _num(value: Any, default: float = 0.0) -> float:
    if value is None or isinstance(value, bool):
        return float(default)
    try:
        out = float(value)
    except (TypeError, ValueError):
        return float(default)
    return out if math.isfinite(out) else float(default)


def _floor_step(value: float, step: float) -> float:
    st = max(float(step or 0.0), 1e-12)
    return round(math.floor(max(0.0, float(value)) / st + 1e-9) * st, 10)


def describe_order_sizing(risk_cfg: Any) -> str:
    """给 UI/确认对话框使用的「每次下单仓位」摘要（纯函数，无副作用）。"""
    cfg = dict(risk_cfg) if isinstance(risk_cfg, dict) else {}
    mode = str(cfg.get("order_size_mode") or "lots")
    if mode == "notional":
        core = "固定名义 %s USDT/次" % _fmt_bound(_num(cfg.get("order_size_notional"), 100.0))
    elif mode == "available_pct":
        core = "可用保证金 %s%%/次" % _fmt_bound(_num(cfg.get("order_size_available_pct"), 10.0))
    elif mode == "equity_pct":
        core = "账户权益 %s%%/次" % _fmt_bound(_num(cfg.get("order_size_equity_pct"), 10.0))
    else:
        core = "固定手数 %s 手/次" % _fmt_bound(_num(cfg.get("order_size_lots"), 1.0))
    atype = "限价（滑点保护 %s%%）" % _fmt_bound(_num(cfg.get("auto_limit_offset_pct"), 0.05)) if str(cfg.get("auto_order_type") or "market") == "limit" else "市价"
    cap = _num(cfg.get("max_available_position_pct"), 100.0)
    return "%s；自动订单 %s；最大可用仓位 %s%%" % (core, atype, _fmt_bound(cap))


def compute_auto_order_lots(
    risk_cfg: Any,
    *,
    mark: float,
    contract_size: float,
    lot_step: float,
    min_lots: float,
    max_lots: float,
    leverage: float,
    available: float,
    equity: float,
    existing_qty: float = 0.0,
    ref_price: Optional[float] = None,
    fallback_lots: float = 1.0,
) -> Dict[str, Any]:
    """按风控「每次下单仓位」设置计算自动开仓手数（纯函数，供 LiveEngine 与测试共用）。

    支持 4 种仓位模式（固定手数 / 固定名义 / 可用保证金% / 账户权益%）；所有模式都会再按
    「单笔最大名义」「最大持仓名义（已有 + 本单）」「最大可用仓位百分比（本单名义 ≤ 可用 × 杠杆 × %）」「可用保证金」
    向下缩量到合法整手。``ref_price`` 为限价单参考价（缺省用标记价），用于名义上限换算。
    返回 ``ok``、``lots``、``raw_lots``、各上限与原因；不足最小手数时 ``ok=False``。
    """
    cfg = dict(risk_cfg) if isinstance(risk_cfg, dict) else {}
    mode = str(cfg.get("order_size_mode") or "lots").strip().lower()
    if mode not in _ORDER_SIZE_MODE_VALUES:
        mode = "lots"
    cs = max(_num(contract_size, 1.0), 1e-12)
    step = max(_num(lot_step, 0.01), 1e-12)
    mn = max(_num(min_lots, step), step)
    mx = max(_num(max_lots, mn), mn)
    mk = _num(mark, 0.0)
    rp = _num(ref_price, None) if ref_price is not None else None
    if rp is None or rp <= 0:
        rp = mk
    lev = max(_num(leverage, 1.0), 1e-9)
    avail = max(_num(available, 0.0), 0.0)
    eq = max(_num(equity, 0.0), 0.0)
    existing_qty_abs = abs(_num(existing_qty, 0.0))
    existing_notional = existing_qty_abs * mk

    def _lots_from_notional(notional_cap: float, existing: float = 0.0) -> float:
        room = max(0.0, float(notional_cap) - float(existing))
        if rp <= 0 or room <= 0:
            return 0.0
        return _floor_step((room / rp / cs) / step, 1.0) * step

    raw_lots: float
    if mode == "notional":
        target_notional = max(0.0, _num(cfg.get("order_size_notional"), 100.0))
        raw_lots = _floor_step(((target_notional / rp / cs) if rp > 0 else 0.0) / step, 1.0) * step
    elif mode == "available_pct":
        pct = max(0.0, min(100.0, _num(cfg.get("order_size_available_pct"), 10.0)))
        raw_lots = _floor_step(((avail * pct / 100.0 * lev * 0.998 / rp / cs) if rp > 0 else 0.0) / step, 1.0) * step
    elif mode == "equity_pct":
        pct = max(0.0, min(100.0, _num(cfg.get("order_size_equity_pct"), 10.0)))
        raw_lots = _floor_step(((eq * pct / 100.0 * lev * 0.998 / rp / cs) if rp > 0 else 0.0) / step, 1.0) * step
    else:
        v = _num(cfg.get("order_size_lots"), _num(fallback_lots, 1.0))
        if v <= 0:
            v = _num(fallback_lots, 1.0)
        raw_lots = _floor_step(v / step, 1.0) * step

    limits: Dict[str, float] = {
        "max_lots": mx,
        "available_margin": _lots_from_notional(avail * lev * 0.998, 0.0),
    }
    max_order = _num(cfg.get("max_order_notional"), 0.0)
    if max_order > 0:
        limits["max_order_notional"] = _lots_from_notional(max_order, 0.0)
    max_pos = _num(cfg.get("max_position_notional"), 0.0)
    if max_pos > 0:
        limits["max_position_notional"] = _lots_from_notional(max_pos, existing_notional)
    max_pct = _num(cfg.get("max_available_position_pct"), 100.0)
    if max_pct > 0:
        # 最大可用仓位百分比：按「本单」名义计（每笔开仓最多占用可用购买力的比例），不含已有持仓。
        limits["max_available_position_pct"] = _lots_from_notional(avail * lev * max_pct / 100.0, 0.0)

    lots = raw_lots
    for cap_lots in limits.values():
        lots = min(lots, cap_lots)
    lots = _floor_step(lots / step, 1.0) * step if step > 0 else 0.0
    lots = round(min(lots, mx), 10)
    ok = bool(lots > 0 and lots >= mn - 1e-9)
    reason = ""
    if not ok:
        reason = "手数不足最小手数或资金/仓位上限不足（mode=%s raw=%s lots=%s min=%s）" % (mode, raw_lots, lots, mn)
    return {
        "ok": ok,
        "mode": mode,
        "lots": lots,
        "raw_lots": raw_lots,
        "contract_size": cs,
        "mark": mk,
        "ref_price": rp,
        "leverage": lev,
        "available": avail,
        "equity": eq,
        "existing_qty": existing_qty_abs,
        "existing_notional": existing_notional,
        "min_lots": mn,
        "max_lots": mx,
        "limits": limits,
        "reason": reason,
    }


def risk_param_error_text(errors: List[str], limit: int = 6) -> str:
    return "；".join(str(e) for e in (errors or [])[:limit])
