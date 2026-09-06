"""领域异常与 HTTP 错误信封。

服务层只抛这些异常；FastAPI 异常处理器统一转成
``{"detail": "<message>"}``（沿用 FastAPI 默认形状，前端只需读 detail）。
"""
import logging

from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class AppError(Exception):
    """带 HTTP 语义的领域异常。"""

    status_code = 400

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class NotFoundError(AppError, ValueError):
    """资源不存在：API 层映射 404；服务层可按 ValueError 捕获。"""

    status_code = 404


class ConflictError(AppError):
    status_code = 409


def not_found(message: str) -> NotFoundError:
    return NotFoundError(message)


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)


async def value_error_handler(_: Request, exc: ValueError) -> JSONResponse:
    """服务层沿用 ValueError 表达参数错误，统一映射成 400。"""
    return JSONResponse({"detail": str(exc)}, status_code=400)


async def unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error: %s", exc)
    return JSONResponse({"detail": f"服务器内部错误：{exc}"}, status_code=500)
