"""TradingFlow 原生桌面界面（PySide6 / Qt Widgets）。

该包仅承载 UI：行情图表、深度图、自选、下单、策略工坊、回测报告、日志与设置。
业务逻辑全部复用 ``tradingflow.services.controller.AppController``，由 ``bridge.NativeBridge``
在同进程内调用；不依赖浏览器、不加载任何 Web 页面/静态资源。
"""

__all__ = []
