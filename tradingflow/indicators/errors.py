"""指标层的统一异常。"""
from __future__ import annotations

from typing import Any, Optional


class IndicatorError(Exception):
    """指标配置 / 计算 / 外部钩子失败。

    ``code`` 供 API 层映射错误码；``message`` 为中文可读信息（不含密钥）。
    """

    def __init__(
        self,
        message: str,
        code: str = "INDICATOR_ERROR",
        details: Any = None,
        indicator_id: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details
        self.indicator_id = indicator_id

    def to_dict(self) -> dict:
        return {"error": self.code, "message": self.message, "details": self.details}

    def __str__(self) -> str:
        return self.message
