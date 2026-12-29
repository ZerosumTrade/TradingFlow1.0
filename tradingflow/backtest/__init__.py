"""回测子系统：事件驱动回测引擎、绩效指标。"""

from .engine import BacktestEngine, BacktestError, BacktestValidationError
from . import metrics

__all__ = ["BacktestEngine", "BacktestError", "BacktestValidationError", "metrics"]
