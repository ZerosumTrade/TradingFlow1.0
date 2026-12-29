"""跨层数据契约（TypedDict 仅用于说明与 IDE 提示，运行期均为普通 dict）。

所有时间戳单位均为 UTC 毫秒；数量 ``qty`` 统一为 **基础币数量（base quantity）**，
``lots`` 只是界面手数 = qty / symbol.contract_size。
"""
from __future__ import annotations

from typing import Dict, List, Optional, TypedDict

MODE_LIVE = "live"
MODE_BACKTEST = "backtest"
VALID_MODES = (MODE_LIVE, MODE_BACKTEST)

ORDER_STATUS_OPEN = "open"
ORDER_STATUS_FILLED = "filled"
ORDER_STATUS_CANCELED = "canceled"
ORDER_STATUS_REJECTED = "rejected"

SIGNAL_ACTIONS = ("BUY", "SELL", "EXIT_LONG", "EXIT_SHORT", "HOLD")


class Kline(TypedDict):
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class Ticker(TypedDict, total=False):
    symbol: str
    price: float
    bid: float
    ask: float
    change_pct_24h: float
    high_24h: float
    low_24h: float
    volume_24h: float
    ts: int
    simulated: bool


class Orderbook(TypedDict, total=False):
    symbol: str
    asks: List[Dict[str, float]]
    bids: List[Dict[str, float]]
    ts: int
    simulated: bool


class Trade(TypedDict, total=False):
    id: str
    symbol: str
    price: float
    size: float
    side: str  # buy / sell
    ts: int


class Account(TypedDict, total=False):
    balance: float       # 钱包余额（已实现盈亏后、未含浮盈亏）
    equity: float        # 权益 = balance + unrealized_pnl
    available: float     # 可用 = equity - margin_used
    margin_used: float
    unrealized_pnl: float
    currency: str
    leverage: float
    simulated: bool


class Position(TypedDict, total=False):
    symbol: str
    side: str            # long / short
    qty: float
    lots: float
    entry_price: float
    mark_price: float
    unrealized_pnl: float
    unrealized_pnl_pct: float
    leverage: float
    margin: float
    opened_at: int
    liquidation_price: Optional[float]
    simulated: bool


class Order(TypedDict, total=False):
    id: str
    client_order_id: Optional[str]
    symbol: str
    side: str            # buy / sell
    order_type: str      # market / limit
    qty: float
    lots: float
    price: Optional[float]
    filled_qty: float
    avg_price: Optional[float]
    fee: float
    status: str          # open / filled / canceled / rejected
    reduce_only: bool
    position_side: Optional[str]  # 平仓目标持仓方向 long / short；开仓为 None
    source: str          # manual / strategy / risk_stop / risk_take_profit
    reason: str
    created_at: int
    updated_at: int
    simulated: bool


class FactorEvaluation(TypedDict, total=False):
    scheme_id: str
    symbol: str
    timeframe: str
    time: int
    price: float
    action: str
    flags: Dict[str, bool]
    reasons: List[str]
    values: Dict[str, Optional[float]]
