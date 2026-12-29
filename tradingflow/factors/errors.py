"""因子 / 方案 / 仓库异常。"""
from __future__ import annotations

from typing import Any, Iterable, List, Optional


class FactorError(Exception):
    """因子层统一异常基类。"""

    def __init__(self, message: str, code: str = "FACTOR_ERROR", details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details

    def to_dict(self) -> dict:
        data: dict = {"error": self.code, "message": self.message}
        if self.details is not None:
            data["details"] = self.details
        return data

    def __str__(self) -> str:
        return self.message


class FactorValidationError(FactorError, ValueError):
    """方案校验失败；``errors`` 为中文错误列表。"""

    def __init__(self, errors: Iterable[str], message: Optional[str] = None) -> None:
        if isinstance(errors, str):
            error_list: List[str] = [errors]
        else:
            error_list = [str(item) for item in (errors or [])]
        self.errors: List[str] = error_list
        text = message
        if not text:
            shown = "；".join(error_list[:8])
            more = f"（另有 {len(error_list) - 8} 条）" if len(error_list) > 8 else ""
            text = f"方案校验失败：{shown}{more}" if shown else "方案校验失败"
        super().__init__(text, code="SCHEME_INVALID", details={"errors": error_list})


class RepositoryError(FactorError):
    """方案 / 结果仓库读写失败。"""

    def __init__(self, message: str, code: str = "REPOSITORY_ERROR", details: Any = None) -> None:
        super().__init__(message, code=code, details=details)


class SchemeNotFoundError(RepositoryError):
    def __init__(self, scheme_id: str) -> None:
        super().__init__(
            f"方案不存在：{scheme_id}",
            code="SCHEME_NOT_FOUND",
            details={"scheme_id": scheme_id},
        )
        self.scheme_id = scheme_id


class SchemeExistsError(RepositoryError):
    def __init__(self, scheme_id: str) -> None:
        super().__init__(
            f"方案已存在：{scheme_id}",
            code="SCHEME_EXISTS",
            details={"scheme_id": scheme_id},
        )
        self.scheme_id = scheme_id


class FactorEvaluationError(FactorError, ValueError):
    """无法评估（例如 K 线不足 2 根、数据结构非法）。"""

    def __init__(self, message: str, code: str = "EVALUATION_ERROR", details: Any = None) -> None:
        super().__init__(message, code=code, details=details)


__all__ = [
    "FactorError",
    "FactorValidationError",
    "FactorEvaluationError",
    "RepositoryError",
    "SchemeNotFoundError",
    "SchemeExistsError",
]
