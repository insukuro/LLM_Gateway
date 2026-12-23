from __future__ import annotations

from datetime import datetime

from app.application.ports import CheckRepository, StoredRecord, TaskQueue
from app.core.config import Settings
from app.core.errors import ConflictError, EngineError
from app.core.logging import get_logger
from app.domain.policy import compute_content_hash, validate_request
from app.domain.types import (
    CheckRequest,
    DoneResult,
    FailedResult,
    FragmentResult,
    Incident,
    PendingResult,
    TaskStatus,
    Verdict,
)

log = get_logger(__name__)


class SubmitCheckUseCase:
    def __init__(self, *, repo: CheckRepository, queue: TaskQueue, settings: Settings):
        self.repo = repo
        self.queue = queue
        self.settings = settings

    async def execute(
        self, request: CheckRequest
    ) -> PendingResult | DoneResult | FailedResult:
        validate_request(
            request,
            max_fragments=self.settings.max_fragments,
            max_total_bytes=self.settings.max_total_bytes,
            max_fragment_bytes=self.settings.max_fragment_bytes,
        )

        content_hash = compute_content_hash(request)

        record, created = await self.repo.reserve(
            request_id=request.request_id,
            content_hash=content_hash,
            ttl_seconds=self.settings.result_ttl_seconds,
        )

        if created:
            try:
                await self.repo.attach_input(
                    request.request_id,
                    fragments=[{"id": f.id, "text": f.text} for f in request.fragments],
                )
                await self.queue.enqueue_check(request_id=request.request_id)
            except Exception:
                log.exception("enqueue failed, rolling back request_id=%s", request.request_id)
                await self.repo.delete(request.request_id)
                raise EngineError("failed to enqueue task", request_id=request.request_id)
            return PendingResult(request_id=request.request_id)

        assert record is not None

        if record.content_hash != content_hash:
            raise ConflictError(
                "request_id already used with different content",
                request_id=request.request_id,
            )

        return self._materialize(record)

    def _materialize(
        self, record: StoredRecord
    ) -> PendingResult | DoneResult | FailedResult:
        if record.status == TaskStatus.PENDING:
            return PendingResult(request_id=record.request_id)
        if record.status == TaskStatus.DONE:
            return deserialize_done(record.payload)
        if record.status == TaskStatus.FAILED:
            return deserialize_failed(record.payload)
        raise EngineError("unknown record status", request_id=record.request_id)


def deserialize_done(payload: dict) -> DoneResult:
    return DoneResult(
        request_id=payload["request_id"],
        verdict=Verdict(payload["verdict"]),
        fragments=tuple(
            FragmentResult(id=f["id"], text=f["text"]) for f in payload["fragments"]
        ),
        incident=Incident(
            detected=payload["incident"]["detected"],
            entity_counts=dict(payload["incident"]["entity_counts"]),
        ),
        expires_at=datetime.fromisoformat(payload["expires_at"]),
    )


def deserialize_failed(payload: dict) -> FailedResult:
    exp = payload.get("expires_at")
    return FailedResult(
        request_id=payload["request_id"],
        code=payload["error"]["code"],
        message=payload["error"]["message"],
        expires_at=datetime.fromisoformat(exp) if exp else None,
    )