"""交易所适配器抽象接口（OKX / Paper / 外部插件共用）。

核心约定
========
* **数量统一为基础币数量（qty）**；OKX 永续的「张」换算由 OKX 适配器自己完成。
  ``lots`` 仅是界面手数（qty = lots × symbol.contract_size）。
* 所有方法返回普通 JSON 兼容 dict；时间戳 UTC 毫秒。
* 方法应线程安全（Paper 内部加锁；OKX 使用独立 HTTP 会话）。
* 失败统一抛 ``ExchangeError`` 子类；不得在异常信息中泄漏密钥。
* 新增适配器：继承 ``ExchangeAdapter``，设置唯一 ``adapter_id``，注册到
  ``ExchangeRegistry``；可在 ``<data_dir>/plugins/exchanges/*.py`` 放置外部插件。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class ExchangeError(Exception):
    def __init__(
        self,
        message: str,
        code: str = "EXCHANGE_ERROR",
        details: Any = None,
        http_status: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details
        self.http_status = http_status

    def to_dict(self) -> dict:
        return {"error": self.code, "message": self.message, "details": self.details}


class ExchangeAuthError(ExchangeError):
    def __init__(self, message: str, code: str = "EXCHANGE_AUTH_ERROR", details: Any = None, http_status: Optional[int] = None):
        super().__init__(message, code, details, http_status)


class ExchangeRateLimitError(ExchangeError):
    def __init__(self, message: str, code: str = "EXCHANGE_RATE_LIMIT", details: Any = None, http_status: Optional[int] = None):
        super().__init__(message, code, details, http_status)


class ExchangeNotSupportedError(ExchangeError):
    def __init__(self, message: str, code: str = "EXCHANGE_NOT_SUPPORTED", details: Any = None):
        super().__init__(message, code, details)


class ExchangeConnectionError(ExchangeError):
    def __init__(self, message: str, code: str = "EXCHANGE_NETWORK_ERROR", details: Any = None):
        super().__init__(message, code, details)


class ExchangeAdapter(ABC):
    adapter_id: str = ""
    display_name: str = "自定义交易所"
    environment: str = "simulated"   # simulated / demo / live
    is_simulated: bool = True
    is_real_money: bool = False
    supports_websocket: bool = False

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        symbols: Optional[List[Dict[str, Any]]] = None,
        logger: Any = None,
    ) -> None:
        self.config: Dict[str, Any] = dict(config or {})
        self.symbols: List[Dict[str, Any]] = list(symbols or [])
        self.logger = logger
        # live.json 的 paper 参数会由注册中心/应用合并进 config["paper"]，供 PaperExchange 使用。

    # ------------------------------------------------------------ 生命周期
    @abstractmethod
    def connect(self) -> None:
        """建立连接并校验凭证/合约规格；失败抛 ExchangeError。"""

    @abstractmethod
    def disconnect(self) -> None:
        """停止后台线程 / 关闭连接（必须幂等）。"""

    def is_connected(self) -> bool:
        return bool(getattr(self, "_connected", False))

    # ------------------------------------------------------------ 行情读取
    @abstractmethod
    def get_ticker(self, symbol: str) -> Dict[str, Any]:
        """单标的 24h 行情快照。"""

    def get_tickers(self, symbols: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
        """批量行情（默认逐标的调用；OKX 覆盖为一次批量请求以节省限频）。"""
        wanted = list(symbols) if symbols else [row["symbol"] for row in self.symbols if row.get("symbol")]
        out: Dict[str, Dict[str, Any]] = {}
        for symbol in wanted:
            try:
                out[symbol] = self.get_ticker(symbol)
            except ExchangeError:
                raise
        return out

    @abstractmethod
    def get_klines(self, symbol: str, timeframe: str, limit: int = 300) -> List[Dict[str, Any]]:
        """最近 K 线（升序，最后一根可为未收盘实时 K 线）。"""

    @abstractmethod
    def get_orderbook(self, symbol: str, depth: int = 10) -> Dict[str, Any]:
        """盘口快照：``{"symbol","asks":[{"price","size"}],"bids":[...],"ts","simulated"}``。"""

    def get_recent_trades(self, symbol: str, limit: int = 50) -> List[Dict[str, Any]]:
        """最近逐笔成交（可选）；不支持时返回空列表。"""
        return []

    # ------------------------------------------------------------ 账户与持仓
    @abstractmethod
    def get_balance(self) -> Dict[str, Any]:
        """账户快照：balance / equity / available / margin_used / unrealized_pnl / currency / leverage。"""

    @abstractmethod
    def get_positions(self) -> List[Dict[str, Any]]:
        """当前持仓列表。"""

    # ------------------------------------------------------------ 订单
    @abstractmethod
    def place_order(self, request: Dict[str, Any]) -> Dict[str, Any]:
        """下单。request 字段：
        symbol, side(buy/sell), order_type(market/limit), qty(base), price(限价),
        reduce_only(bool), position_side(long/short/None), lots, client_order_id,
        source, reason。
        """

    @abstractmethod
    def cancel_order(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """撤单并返回最新订单对象。"""

    @abstractmethod
    def get_order(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """查询单笔订单。"""

    @abstractmethod
    def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """当前未成交委托列表。"""

    def close_position(
        self,
        symbol: str,
        position_side: Optional[str] = None,
        lots: Optional[float] = None,
    ) -> Dict[str, Any]:
        """市价平掉指定标的持仓（默认实现：查持仓后发 reduce-only 市价单）。

        返回订单对象；无持仓时抛 ``ExchangeError("NO_POSITION")``。
        """
        target = None
        for pos in self.get_positions():
            if pos.get("symbol") != symbol:
                continue
            if position_side is None or pos.get("side") == position_side:
                target = pos
                break
        if target is None:
            raise ExchangeError("当前没有可平持仓", "NO_POSITION")
        side = "sell" if target.get("side") == "long" else "buy"
        qty = float(target.get("qty") or 0.0)
        if lots is not None:
            meta = next((s for s in self.symbols if s.get("symbol") == symbol), {})
            qty = min(qty, float(lots) * float(meta.get("contract_size", 1.0)))
        return self.place_order(
            {
                "symbol": symbol,
                "side": side,
                "order_type": "market",
                "qty": qty,
                "price": None,
                "reduce_only": True,
                "position_side": target.get("side"),
                "lots": target.get("lots"),
                "source": "manual",
                "reason": "close_position",
            }
        )

    # ------------------------------------------------------------ 元信息
    def health(self) -> Dict[str, Any]:
        return {
            "connected": self.is_connected(),
            "adapter_id": self.adapter_id,
            "display_name": self.display_name,
            "environment": self.environment,
            "is_simulated": self.is_simulated,
            "is_real_money": self.is_real_money,
            "supports_websocket": self.supports_websocket,
        }

    def server_time_ms(self) -> int:
        from ..utils import now_ms

        return now_ms()
