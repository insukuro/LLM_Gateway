"""Приём сообщений и выдача результата. Запрос отправляет workers/delivery.py."""

import hmac
import json
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.access import Access
from app.api.auth import Account
from app.api.chats import check_chat_idle, require_owned_chat
from app.api.common import authorize, check, identifier
from app.api.files import find_attachment
from app.messages import (
    append_message,
    charge_demo,
    load_context,
    previous_request,
    save_request,
)
from app.router_client import catalog
from app.schemas import (
    ModelCatalog,
    Pending,
    Result,
    SendMessage,
)

router = APIRouter(prefix="/api/v1", tags=["Запросы к модели"])
result_adapter = TypeAdapter(Result)


def load_catalog(request: Request, user_id: UUID) -> ModelCatalog:
    try:
        return catalog(request.app.state.http, user_id)
    except (httpx.HTTPError, ValidationError):
        raise HTTPException(503) from None


def visible(models: ModelCatalog, access: Access) -> ModelCatalog:
    return ModelCatalog(
        models=[m for m in models.models if access.can("model.use", "model", m.model_id)]
    )


@router.get("/models")
def models(user: Account, request: Request) -> ModelCatalog:
    available = load_catalog(request, user["id"])

    with request.app.state.engine.begin() as db:
        return visible(available, authorize(db, user, request))


def result(row: RowMapping) -> Result:
    check(row["delivery_state"] != "expired", 410)
    if row["result"]:
        return result_adapter.validate_python(row["result"])
    return Pending(
        status="pending", chat_id=str(row["chat_id"]), request_id=row["request_id"]
    )


@router.get("/requests/{request_id:path}")
def get_result(user: Account, request: Request, request_id: str) -> Result:
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        query = text("""
            SELECT * FROM requests
            WHERE request_id = :request_id AND user_id = :user_id
        """)
        rows = db.execute(query, {"request_id": request_id, "user_id": access.user_id})
        row = rows.mappings().one_or_none()

        if row is None:
            raise HTTPException(404)
        require_owned_chat(db, access, row["chat_id"])
        return result(row)


def ready_files(
    db: Connection, access: Access, chat_id: UUID, ids: list[str]
) -> list[dict[str, str]]:
    attachments = []
    if ids:
        check(access.can("attachment.upload", "chat", str(chat_id)))
    for file_id in ids:
        row = find_attachment(db, chat_id, identifier(file_id), access.user_id)
        check(row["state"] == "ready", 409)
        attachments.append({"attachment_id": str(row["id"]), "text": row["extracted_text"]})
    return attachments


def check_model_access(access: Access, body: SendMessage) -> None:
    preference = body.model_preference
    if preference.mode == "required":
        check(access.can("model.use", "model", preference.model_id))
    else:
        check(access.can("model.auto"))


def select_models(available: ModelCatalog, access: Access, body: SendMessage) -> list[str]:
    preference = body.model_preference
    check_model_access(access, body)
    allowed = sorted(
        model.model_id for model in visible(available, access).models if model.available
    )
    check(allowed, 422)
    if preference.mode == "required":
        check(preference.model_id in allowed, 422)
    return allowed


def make_snapshot(
    body: SendMessage,
    chat_id: UUID,
    server_id: UUID,
    history: list[dict[str, str]],
    attachments: list[dict[str, str]],
    models: list[str],
) -> str:
    # Router ограничивает размер в байтах UTF-8, демо-режим считает символы.
    text_size = len(body.text.encode())
    history_size = sum(len(item["content"].encode()) for item in history)
    files_size = sum(len(file["text"].encode()) for file in attachments)
    check(text_size + history_size + files_size <= 64 * 1024, 413)

    # При повторе передаём тот же набор сообщений и файлов, даже если чат изменился.
    snapshot = json.dumps(
        dict(
            request_id=str(server_id),
            chat_id=str(chat_id),
            text=body.text,
            context=history,
            attachments=attachments,
            model_preference=body.model_preference.model_dump(),
            allowed_model_ids=models,
        ),
        ensure_ascii=False,
    )
    check(len(snapshot.encode()) <= 512 * 1024, 413)
    return snapshot


def check_submission(
    db: Connection, user: RowMapping, request: Request, chat: UUID, request_id: str
) -> tuple[Access, RowMapping | None]:
    access = authorize(db, user, request)
    require_owned_chat(db, access, chat, "chat.send", lock=True)
    previous = previous_request(db, request_id)
    if previous is None:
        check_chat_idle(db, chat)
    return access, previous


def repeated(
    previous: RowMapping, user_id: UUID, chat: UUID, fingerprint: str, response: Response
) -> Result:
    check(previous["user_id"] == user_id, 404)
    check(
        previous["chat_id"] == chat and previous["client_payload_hmac"] == fingerprint, 409
    )
    response.status_code = 200
    return result(previous)


@router.post("/chats/{chat_id}/requests", status_code=202, response_model=Result)
def submit(
    user: Account, request: Request, chat_id: str, body: SendMessage, response: Response
) -> Result:
    chat = identifier(chat_id)
    settings = request.app.state.settings
    request_id = body.request_id
    check("\0" not in body.text + request_id, 422)
    fingerprint = hmac.digest(
        settings.payload_hmac_key.encode(), body.model_dump_json().encode(), "sha256"
    ).hex()

    # Сетевой запрос не должен задерживать отзыв прав и блокировать чат.
    # Повтор уже принятой команды работает и во время сбоя каталога.
    with request.app.state.engine.begin() as db:
        access, previous = check_submission(db, user, request, chat, request_id)
        if previous is not None:
            return repeated(previous, access.user_id, chat, fingerprint, response)
        ready_files(db, access, chat, body.attachment_ids)
        check_model_access(access, body)

    available = load_catalog(request, user["id"])

    with request.app.state.engine.begin() as db:
        # Пока Router отвечал, другой процесс мог принять запрос или удалить файл.
        access, previous = check_submission(db, user, request, chat, request_id)
        if previous is not None:
            return repeated(previous, access.user_id, chat, fingerprint, response)

        attachments = ready_files(db, access, chat, body.attachment_ids)
        allowed = select_models(available, access, body)

        # Внешний идентификатор не зависит от того, какой request_id прислал клиент.
        server_id = uuid4()
        snapshot = make_snapshot(
            body, chat, server_id, load_context(db, chat), attachments, allowed
        )

        # Списание и создание запроса откатываются вместе при любой ошибке записи.
        if settings.demo == "true":
            characters = len(body.text) + sum(len(file["text"]) for file in attachments)
            if not charge_demo(db, access.user_id, characters):
                raise HTTPException(429, "DEMO_LIMIT_EXCEEDED")

        save_request(
            db,
            request_id=request_id,
            chat_id=chat,
            user_id=access.user_id,
            fingerprint=fingerprint,
            server_id=server_id,
            snapshot=snapshot,
            attachments=attachments,
        )
        append_message(db, chat, request_id, "user", body.text)
        return Pending(request_id=request_id, chat_id=str(chat), status="pending")
