"""Сборка FastAPI, подключение к сервисам и обработка ошибок."""

import argparse
import secrets
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from time import monotonic
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis import Redis, RedisError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from uvicorn import Config, Server
from uvicorn.server import ServerState

from app.api.v1 import admin, auth, chats, files, overrides, reports, requests, roles, users
from app.api.v1.common import error_responses
from app.api.v1.schemas import ErrorEnvelope
from app.application import deletions
from app.application.accounts import hasher
from app.core.errors import ERRORS, AppError
from app.core.safe_log import log
from app.core.settings import Settings
from app.domain.models import ErrorBody
from app.infrastructure.router_client import client


def error(status: int, *, demo_limit: bool = False) -> JSONResponse:
    if demo_limit:
        code, message = "DEMO_LIMIT_EXCEEDED", "Лимит демонстрации исчерпан"
    else:
        code, message = ERRORS.get(status, ("INTERNAL_ERROR", "Внутренняя ошибка"))
    body = ErrorEnvelope(error=ErrorBody(code=code, message=message))
    return JSONResponse(body.model_dump(), status_code=status)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = app.state.settings
    app.state.engine = create_engine(
        str(settings.database_url),
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": 4},
    )
    # Отдельный пул не даёт параллельным чтениям истории занять все соединения
    # и затем бесконечно ждать свободного соединения для записи аудита.
    app.state.audit_engine = create_engine(
        str(settings.database_url),
        pool_size=2,
        max_overflow=0,
        pool_timeout=4,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": 4, "options": "-c statement_timeout=4000"},
    )
    app.state.cache = Redis.from_url(
        str(settings.redis_url),
        decode_responses=True,
        socket_timeout=3,
        socket_connect_timeout=3,
    )
    app.state.http = client(settings)
    app.state.dummy = hasher.hash(secrets.token_urlsafe())
    try:
        await run_in_threadpool(deletions.flush, app.state.engine)
        log("startup", code="DEMO_ON" if settings.demo == "true" else "DEMO_OFF")
        yield
    finally:
        app.state.http.close()
        app.state.cache.close()
        app.state.audit_engine.dispose()
        app.state.engine.dispose()


class GatewayAPI(FastAPI):
    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is not None:
            return self.openapi_schema

        # Заголовки проверяются до разбора тела или после проверки прав.
        # Обычный обязательный Header изменил бы приоритет ответов 403, 412 и 422.
        schema = super().openapi()
        for path, methods in schema["paths"].items():
            for method, operation in methods.items():
                for param in operation.get("parameters", []):
                    if param["in"] != "header":
                        continue
                    name = param["name"].lower()
                    if name == "if-match":
                        param["name"] = "If-Match"
                        param["description"] = "ETag из ответа GET /api/v1/admin/roles"
                        param["schema"] = {"type": "string"}
                    elif name == "x-audit-reason":
                        param["name"] = "X-Audit-Reason"
                        param["schema"] = {
                            "type": "string",
                            "enum": sorted(admin.AUDIT_REASONS),
                        }
                    else:
                        continue
                    param["required"] = True

                if method == "get" or path == "/api/v1/auth/login":
                    continue
                operation.setdefault("parameters", []).append(
                    {
                        "in": "header",
                        "name": "X-CSRF-Token",
                        "required": True,
                        "schema": {"type": "string"},
                        "description": "Токен текущей сессии из GET /api/v1/auth/csrf",
                    }
                )
        return schema


def create_app() -> FastAPI:
    settings = Settings()
    app = GatewayAPI(
        title="ЛК",
        version="0.3.0",
        lifespan=lifespan,
        openapi_url="/openapi.json" if settings.local_docs else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.add_middleware(files.UploadLimit)

    @app.middleware("http")
    async def protect(
        req: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Учитываем keep-alive и активные задачи Uvicorn до чтения тела запроса.
        # Текущая задача уже добавлена в tasks, поэтому сравнение для неё строгое.
        state: ServerState | None = getattr(app.state, "server_state", None)
        limit = settings.uvicorn_limit_concurrency
        if state and (len(state.connections) >= limit or len(state.tasks) > limit):
            log("http", status=503, code="CONCURRENCY_LIMIT")
            overload = error(503)
            overload.headers["Connection"] = "close"
            overload.headers["Cache-Control"] = "no-store"
            return overload

        started = monotonic()
        try:
            response = await call_next(req)
        except (SQLAlchemyError, RedisError, sqlite3.Error):
            response = error(503)
        except Exception:
            response = error(500)
        if (
            # Сбой сервиса фиксируем в техническом журнале. Он не означает отказ в доступе.
            400 <= response.status_code < 500
            and hasattr(req.state, "user")
            and req.scope["path"].startswith("/api/v1/admin/")
        ):
            try:
                await run_in_threadpool(admin.record_denial, req)
            except SQLAlchemyError:
                response = error(503)
        log("http", started=started, status=response.status_code)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AppError)
    async def application_error(req: Request, exc: AppError) -> Response:
        return error(exc.status, demo_limit=exc.code == "DEMO_LIMIT_EXCEEDED")

    @app.exception_handler(HTTPException)
    async def http_error(req: Request, exc: HTTPException) -> Response:
        return error(exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(req: Request, exc: RequestValidationError) -> Response:
        invalid_json = any(item["type"] == "json_invalid" for item in exc.errors())
        return error(400 if invalid_json else 422)

    @app.get("/health/live", responses=error_responses(503))
    def health() -> dict[str, str]:
        with app.state.engine.connect() as db:
            db.execute(text("SELECT 1"))
        app.state.cache.ping()
        return {"status": "ok"}

    for module in (auth, admin, users, roles, overrides, reports, chats, files, requests):
        app.include_router(
            module.router, responses=error_responses(401, 403, 404, 422, 503)
        )

    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--tls", action="store_true", help="Использовать сертификат из /tls"
    )
    args = parser.parse_args()
    app = create_app()
    # Встроенный limit_concurrency отвечает plain text раньше приложения.
    # Передаём счётчики Uvicorn приложению ЛК для проверки до чтения тела.
    config = Config(
        app,
        host="0.0.0.0",
        port=8000,
        access_log=False,
        ssl_keyfile="/tls/key.pem" if args.tls else None,
        ssl_certfile="/tls/cert.pem" if args.tls else None,
    )
    server = Server(config)
    app.state.server_state = server.server_state
    server.run()
    if not server.started:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
