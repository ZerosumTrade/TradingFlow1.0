"""Framework-independent contracts shared by services and strategy backends."""

from .strategy import (
    COMPARISON_RISK_KEYS,
    MAX_OPTIMIZATION_TRIALS,
    MAX_PORTFOLIO_LEGS,
    MAX_REPLAY_EVENTS,
    POSITION_SIZE_PCT_MAX,
    POSITION_SIZE_PCT_MIN,
    POSITION_SIZE_PCT_UNIT,
    STRATEGY_OBJECTIVES,
    StrategyErrorCode,
    SearchSpaceError,
    expand_search_space_values,
    extract_search_space,
    resolve_strategy_scheme,
    validate_position_size_pct,
    validate_search_space,
)

__all__ = [
    "COMPARISON_RISK_KEYS",
    "MAX_OPTIMIZATION_TRIALS",
    "MAX_PORTFOLIO_LEGS",
    "MAX_REPLAY_EVENTS",
    "POSITION_SIZE_PCT_MAX",
    "POSITION_SIZE_PCT_MIN",
    "POSITION_SIZE_PCT_UNIT",
    "STRATEGY_OBJECTIVES",
    "StrategyErrorCode",
    "SearchSpaceError",
    "expand_search_space_values",
    "extract_search_space",
    "resolve_strategy_scheme",
    "validate_position_size_pct",
    "validate_search_space",
]
