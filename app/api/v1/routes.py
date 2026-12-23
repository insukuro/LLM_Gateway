from __future__ import annotations

from datetime import timezone

from fastapi import APIRouter, Depends, Response, status

from app.api.v1.deps import get_get_usecase, get_submit_usecase, require_service
from app.api.v1.dto import (
    CheckRequestDTO,
    DoneDTO,
    FailedDTO,
    FragmentDTO,
    IncidentDTO,
    PendingDTO,
)
from app.application.get_check import GetCheckUseCase
from app.application.submit_check import SubmitCheckUseCase
from app.domain.types import (
    CheckRequest,
    DoneResult,
    FailedResult,
    Fragment,
    PendingResult,
)

router = APIRouter(prefix="/interop/v1", tags=["interop"])


def _format_utc(dt) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _done_to_dto(r: DoneResult) -> DoneDTO:
    return DoneDTO(
        request_id=r.request_id,
        verdict=r.verdict.value,
        fragments=[FragmentDTO(id=f.id, text=f.text) for f in r.fragments],
        incident=IncidentDTO(
            detected=r.incident.detected,
            entity_counts=r.incident.entity_counts,
        ),
        expires_at=_format_utc(r.expires_at),
    )


def _failed_to_dto(r: FailedResult) -> FailedDTO:
    return FailedDTO(
        request_id=r.request_id,
        error={"code": r.code, "message": r.message},
        expires_at=_format_utc(r.expires_at) if r.expires_at else None,
    )


@router.post("/check", response_model=None)
async def check(
    body: CheckRequestDTO,
    response: Response,
    _principal: str = Depends(require_service),
    use_case: SubmitCheckUseCase = Depends(get_submit_usecase),
):
    request = CheckRequest(
        request_id=body.request_id,
        fragments=tuple(Fragment(id=f.id, text=f.text) for f in body.fragments),
    )
    result = await use_case.execute(request)

    if isinstance(result, PendingResult):
        response.status_code = status.HTTP_202_ACCEPTED
        return PendingDTO(request_id=result.request_id)

    if isinstance(result, DoneResult):
        response.status_code = status.HTTP_200_OK
        return _done_to_dto(result)

    if isinstance(result, FailedResult):
        response.status_code = status.HTTP_200_OK
        return _failed_to_dto(result)

    response.status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    return {"status": "failed", "error": {"code": "internal_error", "message": "unexpected"}}


@router.get("/check/{request_id}", response_model=None)
async def get_check(
    request_id: str,
    _principal: str = Depends(require_service),
    use_case: GetCheckUseCase = Depends(get_get_usecase),
):
    result = await use_case.execute(request_id)

    if isinstance(result, PendingResult):
        return PendingDTO(request_id=result.request_id)
    if isinstance(result, DoneResult):
        return _done_to_dto(result)
    if isinstance(result, FailedResult):
        return _failed_to_dto(result)

    return {"status": "failed", "error": {"code": "internal_error", "message": "unexpected"}}