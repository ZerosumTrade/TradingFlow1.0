"""风控模块：``from tradingflow.risk import RiskManager, RiskError``。"""
from .manager import DEFAULT_RISK_CONFIG, RISK_ERROR_CODES, RiskError, RiskManager
from .schema import (
    DEFAULT_MAX_ORDERS_PER_SECOND,
    OKX_ORDER_LIMITS,
    RISK_LOCKED_KEY,
    RISK_PARAM_KEYS,
    RISK_PARAM_SPECS,
    AUTO_ORDER_TYPES,
    ORDER_SIZE_MODES,
    compute_auto_order_lots,
    describe_order_sizing,
    merge_risk_settings,
    validate_risk_params,
)

__all__ = [
    "RiskManager", "RiskError", "DEFAULT_RISK_CONFIG", "RISK_ERROR_CODES",
    "OKX_ORDER_LIMITS", "DEFAULT_MAX_ORDERS_PER_SECOND", "RISK_PARAM_SPECS", "RISK_PARAM_KEYS",
    "RISK_LOCKED_KEY", "validate_risk_params", "merge_risk_settings",
    "AUTO_ORDER_TYPES", "ORDER_SIZE_MODES", "compute_auto_order_lots", "describe_order_sizing",
]
