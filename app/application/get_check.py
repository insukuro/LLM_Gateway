from __future__ import annotations

from app.application.ports import CheckRepository
from app.application.submit_check import deserialize_done, deserialize_failed
from app.core.errors import NotFoundError
from app.domain.types import DoneResult, FailedResult, PendingResult, TaskStatus


class GetCheckUseCase:
    def __init__(self, *, repo: CheckRepository):
        self.repo = repo

    async def execute(self, request_id: str) -> PendingResult | DoneResult | FailedResult:
        record = await self.repo.get(request_id)
        if record is None:
            raise NotFoundError("not found", request_id=request_id)

        if record.status == TaskStatus.PENDING:
            return PendingResult(request_id=request_id)
        if record.status == TaskStatus.DONE:
            return deserialize_done(record.payload)
        if record.status == TaskStatus.FAILED:
            return deserialize_failed(record.payload)

        raise NotFoundError("unknown state", request_id=request_id)