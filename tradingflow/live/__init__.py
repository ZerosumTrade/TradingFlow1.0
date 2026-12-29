"""实盘 / Paper 运行时：LiveEngine、合成盘口兜底、应用控制器。"""

from .errors import LiveError
from .engine import LiveEngine
from .depth import synthetic_orderbook, synthetic_trades

__all__ = [
    "LiveEngine",
    "LiveError",
    "synthetic_orderbook",
    "synthetic_trades",
]


def __getattr__(name):
    # AppController 位于 tradingflow.services；延迟导入避免循环依赖。
    if name == "AppController":
        from ..services.controller import AppController

        return AppController
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
