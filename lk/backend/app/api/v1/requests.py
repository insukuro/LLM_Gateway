"""Приём сообщений и выдача результата. Запрос отправляет workers/delivery.py."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1.auth import Account, SessionRoute
from app.api.v1.common import authorize, error_responses
from app.api.v1.schemas import ErrorEnvelope
from app.application import requests
from app.application.authorization import require_owned_chat
from app.core.errors import identifier
from app.domain.models import ModelCatalog, Pending, Result, SendMessage

router = APIRouter(route_class=SessionRoute, prefix="/api/v1", tags=["Запросы к модели"])


@router.get("/models")
def models(user: Account, request: Request) -> ModelCatalog:
    available = requests.load_catalog(request.app.state.http, user["id"])

    with request.app.state.engine.begin() as db:
        return requests.visible(available, authorize(db, user, request))


@router.get("/requests/{request_id:path}", responses=error_responses(410))
def get_result(user: Account, request: Request, request_id: str) -> Result:
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        query = text("""
            SELECT request_id, chat_id, delivery_state, result FROM requests
            WHERE request_id = :request_id AND user_id = :user_id
        """)
        rows = db.execute(query, {"request_id": request_id, "user_id": access.user_id})
        row = rows.mappings().one_or_none()

        if row is None:
            raise HTTPException(404)
        require_owned_chat(db, access, row["chat_id"])
        return requests.result(row)


@router.post(
    "/chats/{chat_id}/requests",
    status_code=202,
    response_model=Pending,
    responses={
        200: {"model": Result, "description": "Повтор запроса с тем же ID и содержимым"},
        429: {
            "model": ErrorEnvelope,
            "description": "Демо-лимит исчерпан (DEMO_LIMIT_EXCEEDED)",
        },
        **error_responses(400, 409, 410, 413),
    },
)
def submit(
    user: Account, request: Request, chat_id: str, body: SendMessage
) -> Result | JSONResponse:
    state = request.app.state
    submission = requests.submit(
        identifier(chat_id),
        body,
        user,
        engine=state.engine,
        cache=state.cache,
        http=state.http,
        settings=state.settings,
    )
    # При повторе возвращаем текущее состояние, включая уже готовый ответ.
    if submission.repeated:
        return JSONResponse(submission.result.model_dump(mode="json"))
    return submission.result
