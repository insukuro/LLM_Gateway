from __future__ import annotations

from arq.connections import RedisSettings
from redis.asyncio import Redis

from app.application.processor import CheckProcessor
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.infrastructure.blacklist_loader import load_blacklist
from app.infrastructure.redis_repo import RedisCheckRepository
from app.workers.check_worker import check_job
from app.infrastructure.regex_filters import REGEX_FILTERS

log = get_logger(__name__)

_settings = get_settings()


async def startup(ctx) -> None:
    configure_logging()

    redis = Redis(
        host=_settings.redis_host,
        port=_settings.redis_port,
        db=_settings.redis_db,
        password=_settings.redis_password,
        decode_responses=True,
    )

    resolved_blacklist_path = _settings.blacklist_path.resolve()
    blacklist = load_blacklist(resolved_blacklist_path)
    log.info(
        "blacklist path: %s (exists=%s, terms=%d)",
        resolved_blacklist_path,
        resolved_blacklist_path.exists(),
        len(blacklist.patterns),
    )

    ctx["redis"] = redis
    ctx["settings"] = _settings
    ctx["repo"] = RedisCheckRepository(
        redis, tombstone_ttl_seconds=_settings.tombstone_ttl_seconds
    )
    ctx["processor"] = CheckProcessor(
        blacklist=load_blacklist(resolved_blacklist_path),
        filters=REGEX_FILTERS,
    )
    log.info("regex filters registered: %d", len(REGEX_FILTERS))

    log.info(
        "worker started: max_jobs=%d job_timeout=%d max_tries=%d",
        WorkerSettings.max_jobs,
        WorkerSettings.job_timeout,
        WorkerSettings.max_tries,
    )


async def shutdown(ctx) -> None:
    log.info("worker stopping")
    redis = ctx.get("redis")
    if redis is not None:
        await redis.close()


class WorkerSettings:
    functions = [check_job]
    on_startup = startup
    on_shutdown = shutdown

    redis_settings = RedisSettings(
        host=_settings.redis_host,
        port=_settings.redis_port,
        database=_settings.redis_db,
        password=_settings.redis_password,
    )

    max_jobs = _settings.worker_max_jobs
    job_timeout = _settings.worker_job_timeout
    max_tries = _settings.worker_max_tries
    keep_result = _settings.worker_keep_result