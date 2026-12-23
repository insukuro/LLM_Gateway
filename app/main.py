from __future__ import annotations

from contextlib import asynccontextmanager

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.api.v1.errors import register_error_handlers
from app.api.v1.routes import router as v1_router
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.infrastructure.arq_queue import ArqTaskQueue
from app.infrastructure.redis_repo import RedisCheckRepository

log = get_logger(__name__)


def _redis_settings(settings) -> RedisSettings:
    return RedisSettings(
        host=settings.redis_host,
        port=settings.redis_port,
        database=settings.redis_db,
        password=settings.redis_password,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    settings = get_settings()

    redis = Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_db,
        password=settings.redis_password,
        decode_responses=True,
    )
    arq_pool = await create_pool(_redis_settings(settings))

    app.state.redis = redis
    app.state.arq_pool = arq_pool
    app.state.repo = RedisCheckRepository(
        redis, tombstone_ttl_seconds=settings.tombstone_ttl_seconds
    )
    app.state.queue = ArqTaskQueue(arq_pool)

    log.info("dlp-service started")
    try:
        yield
    finally:
        log.info("dlp-service shutting down")
        await redis.close()
        await arq_pool.close()


def create_app() -> FastAPI:
    app = FastAPI(title="DLP Interoperability API", version="1.0.0", lifespan=lifespan)
    app.include_router(v1_router)
    register_error_handlers(app)

    @app.get("/health/ready")
    async def ready(request: Request):
        settings = get_settings()
        try:
            if not settings.service_token:
                return JSONResponse(
                    {"status": "not_ready", "reason": "no token configured"},
                    status_code=503,
                )
            await request.app.state.redis.ping()
            await request.app.state.arq_pool.ping()
        except Exception as exc:  # noqa: BLE001
            log.warning("readiness failed: %s", exc)
            return JSONResponse({"status": "not_ready"}, status_code=503)
        return {"status": "ready"}

    return app


app = create_app()