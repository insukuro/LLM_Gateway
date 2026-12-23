from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request

from app.application.get_check import GetCheckUseCase
from app.application.ports import CheckRepository, TaskQueue
from app.application.submit_check import SubmitCheckUseCase
from app.core.config import get_settings
from app.core.errors import UnauthorizedError


async def require_service(
    authorization: Annotated[str | None, Header()] = None,
) -> str:
    settings = get_settings()
    if not settings.service_token:
        raise UnauthorizedError("service token is not configured")
    if not authorization or not authorization.startswith("Bearer "):
        raise UnauthorizedError("missing bearer token")
    token = authorization[len("Bearer "):]
    if token != settings.service_token:
        raise UnauthorizedError("invalid token")
    return settings.service_principal


def get_repo(request: Request) -> CheckRepository:
    return request.app.state.repo


def get_queue(request: Request) -> TaskQueue:
    return request.app.state.queue


def get_submit_usecase(
    repo: CheckRepository = Depends(get_repo),
    queue: TaskQueue = Depends(get_queue),
) -> SubmitCheckUseCase:
    return SubmitCheckUseCase(repo=repo, queue=queue, settings=get_settings())


def get_get_usecase(repo: CheckRepository = Depends(get_repo)) -> GetCheckUseCase:
    return GetCheckUseCase(repo=repo)