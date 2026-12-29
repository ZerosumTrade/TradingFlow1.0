"""TradingFlow · TradingFlow 交易终端。

一个以 Python 标准库为核心、分层解耦、可插拔扩展的本地量化研究与交易终端。
详细架构与扩展方式见项目 docs/ 目录。
"""

from .version import __version__, APP_NAME, APP_ID

__all__ = ["__version__", "APP_NAME", "APP_ID"]
