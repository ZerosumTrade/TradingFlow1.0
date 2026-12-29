"""HTTP API 层（可选的无界面自动化模式）：ThreadingHTTPServer + 全部 JSON 端点；无静态网页。"""

from .server import (
    MAX_BODY_BYTES,
    TradingFlowHTTPServer,
    ROUTES,
    bind_server_with_fallback,
    create_server,
    shutdown_server,
    start_server_thread,
)

__all__ = [
    "TradingFlowHTTPServer",
    "ROUTES",
    "MAX_BODY_BYTES",
    "create_server",
    "bind_server_with_fallback",
    "start_server_thread",
    "shutdown_server",
]
