"""实盘/应用层统一业务异常（携带 HTTP 状态码，API 层直接映射为 JSON）。"""
from __future__ import annotations

from typing import Any, Dict, Optional


class LiveError(Exception):
    def __init__(self, message: str, code: str = "LIVE_ERROR", status: int = 400, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = int(status)
        self.details = details

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"error": self.code, "message": self.message}
        if self.details is not None:
            out["details"] = self.details
        return out
