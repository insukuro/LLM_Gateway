"""Сборка FastAPI, подключение к сервисам и обработка ошибок."""

import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis import Redis, RedisError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.accounts import hasher
from app.api import admin, auth, chats, files, overrides, reports, requests, roles, users
from app.router_client import client
from app.settings import Settings

ERRORS = {
    400: ("BAD_JSON", "Неверный JSON"),
    401: ("UNAUTHORIZED", "Требуется авторизация"),
    403: ("FORBIDDEN", "Доступ запрещён"),
    404: ("NOT_FOUND", "Объект не найден"),
    405: ("METHOD_NOT_ALLOWED", "Метод недоступен"),
    409: ("CONFLICT", "Запрос конфликтует с существующей операцией"),
    410: ("RESULT_EXPIRED", "Результат больше недоступен"),
    412: ("STALE_VERSION", "Порядок ролей изменился"),
    413: ("TOO_LARGE", "Превышен размер запроса"),
    415: ("INVALID_FILE", "Файл не поддерживается"),
    422: ("INVALID_INPUT", "Проверьте поля запроса"),
    429: ("RATE_LIMITED", "Слишком много попыток"),
    503: ("UNAVAILABLE", "Сервис временно недоступен"),
}


def error(status: int) -> JSONResponse:
    code, msg = ERRORS.get(status, ("INTERNAL_ERROR", "Внутренняя ошибка"))
    return JSONResponse({"error": {"code": code, "message": msg}}, status_code=status)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = app.state.settings
    app.state.engine = create_engine(
        str(settings.database_url),
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": 4},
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
        yield
    finally:
        app.state.http.close()
        app.state.cache.close()
        app.state.engine.dispose()


def create_app() -> FastAPI:
    settings = Settings()
    app = FastAPI(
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
        try:
            response = await call_next(req)
        except (SQLAlchemyError, RedisError):
            response = error(503)
        except Exception:
            response = error(500)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(req: Request, exc: HTTPException) -> Response:
        if exc.status_code == 429 and exc.detail == "DEMO_LIMIT_EXCEEDED":
            return JSONResponse(
                {
                    "error": {
                        "code": "DEMO_LIMIT_EXCEEDED",
                        "message": "Лимит демонстрации исчерпан",
                    }
                },
                status_code=429,
            )
        return error(exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(req: Request, exc: RequestValidationError) -> Response:
        invalid_json = any(item["type"] == "json_invalid" for item in exc.errors())
        return error(400 if invalid_json else 422)

    @app.get("/health/live")
    def health() -> dict[str, str]:
        with app.state.engine.connect() as db:
            db.execute(text("SELECT 1"))
        app.state.cache.ping()
        return {"status": "ok"}

    for module in (auth, admin, users, roles, overrides, reports, chats, files, requests):
        app.include_router(module.router)

    return app
