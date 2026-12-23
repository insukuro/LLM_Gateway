from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.errors import AppError
from app.core.logging import get_logger

log = get_logger(__name__)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError):
        body: dict = {
            "status": "failed",
            "error": {"code": exc.code, "message": exc.message},
        }
        if exc.request_id:
            body["request_id"] = exc.request_id
        return JSONResponse(body, status_code=exc.http_status)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            {
                "status": "failed",
                "error": {"code": "invalid_request", "message": "invalid request structure"},
            },
            status_code=400,
        )

    @app.exception_handler(Exception)
    async def generic_handler(request: Request, exc: Exception):
        log.exception("unhandled error")
        return JSONResponse(
            {
                "status": "failed",
                "error": {"code": "internal_error", "message": "internal error"},
            },
            status_code=500,
        )