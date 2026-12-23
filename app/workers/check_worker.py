from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from app.application.ports import CheckRepository
from app.core.config import Settings
from app.core.logging import get_logger

from app.application.processor import CheckProcessor, ProcessOutcome

log = get_logger(__name__)


async def check_job(ctx, request_id: str) -> None:
    repo: CheckRepository = ctx["repo"]
    settings: Settings = ctx["settings"]
    processor: CheckProcessor = ctx["processor"]

    fragments = await repo.get_input(request_id)
    if fragments is None:
        log.warning("check_job: input vanished request_id=%s", request_id)
        return

    try:
        outcome: ProcessOutcome = await asyncio.to_thread(
            processor.process, fragments
        )
    except Exception:
        log.exception("check_job: processor crashed request_id=%s", request_id)
        await _finalize_failed(repo, request_id, settings)
        return

    await _finalize_done(repo, request_id, outcome, settings)


async def _finalize_done(
    repo: CheckRepository,
    request_id: str,
    outcome: ProcessOutcome,
    settings: Settings,
) -> None:
    expires_at = _expires_at(settings)
    payload = {
        "request_id": request_id,
        "status": "done",
        "verdict": outcome.verdict.value,
        "fragments": [{"id": f["id"], "text": f["text"]} for f in outcome.fragments],
        "incident": {
            "detected": outcome.detected,
            "entity_counts": dict(outcome.entity_counts),
        },
        "expires_at": expires_at.isoformat(),
    }
    await repo.finalize(request_id, payload=payload, expires_at=expires_at)


async def _finalize_failed(
    repo: CheckRepository,
    request_id: str,
    settings: Settings,
) -> None:
    expires_at = _expires_at(settings)
    payload = {
        "request_id": request_id,
        "status": "failed",
        "error": {"code": "engine_error", "message": "processing failed"},
        "expires_at": expires_at.isoformat(),
    }
    await repo.finalize(request_id, payload=payload, expires_at=expires_at)


def _expires_at(settings: Settings) -> datetime:
    return datetime.now(timezone.utc) + timedelta(seconds=settings.result_ttl_seconds)