"""Приём сообщений. Доставку после фиксации транзакции выполняет отдельный процесс."""

import hmac
import json
from dataclasses import dataclass
from time import monotonic
from uuid import UUID, uuid4

import httpx
from pydantic import TypeAdapter, ValidationError
from redis import Redis
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine, RowMapping

from app.application.authorization import authorize, check_chat_idle, require_owned_chat
from app.core.errors import AppError, check, identifier
from app.core.safe_log import log
from app.core.settings import Settings
from app.domain.models import ModelCatalog, Pending, Result, SendMessage
from app.domain.permissions import Permissions
from app.infrastructure.messages import (
    append_message,
    charge_demo,
    load_context,
    previous_request,
    save_request,
)
from app.infrastructure.router_client import catalog


@dataclass(frozen=True)
class Submission:
    result: Result
    repeated: bool


result_adapter = TypeAdapter(Result)


def load_catalog(http: httpx.Client, user_id: UUID) -> ModelCatalog:
    started = monotonic()
    try:
        available = catalog(http, user_id)
        log("catalog", started=started, status=200)
        return available
    except (httpx.HTTPError, ValidationError):
        log("catalog", started=started, code="FAILED")
        raise AppError(503) from None


def visible(models: ModelCatalog, access: Permissions) -> ModelCatalog:
    return ModelCatalog(
        models=[m for m in models.models if access.can("model.use", "model", m.model_id)]
    )


def result(row: RowMapping) -> Result:
    check(row["delivery_state"] != "expired", 410)
    if row["result"]:
        return result_adapter.validate_python(row["result"])
    return Pending(
        status="pending", chat_id=str(row["chat_id"]), request_id=row["request_id"]
    )


def ready_files(
    db: Connection,
    access: Permissions,
    chat_id: UUID,
    ids: list[str],
    *,
    include_text: bool,
) -> list[dict[str, str]]:
    if not ids:
        return []
    check(access.can("attachment.upload", "chat", str(chat_id)))
    file_ids = [identifier(value) for value in ids]

    # До обращения к Router проверяем только готовность. Для снимка заново
    # проверяем доступность всех файлов и читаем их текст одним запросом.
    columns = "id, state, extracted_text" if include_text else "id, state"
    query = text(f"""
        SELECT {columns} FROM attachments
        WHERE id = ANY(:ids) AND owner_id = :owner AND chat_id = :chat
          AND expires_at > now()
    """)
    rows = db.execute(query, dict(ids=file_ids, owner=access.user_id, chat=chat_id))
    files = {row.id: row for row in rows}

    # Порядок строк в SQL не гарантирован. Для модели сохраняем порядок из запроса.
    attachments = []
    for file_id in file_ids:
        if file_id not in files:
            raise AppError(404)
        row = files[file_id]
        check(row.state == "ready", 409)
        if include_text:
            attachments.append({"attachment_id": str(file_id), "text": row.extracted_text})
    return attachments


def check_model_access(access: Permissions, body: SendMessage) -> None:
    preference = body.model_preference
    if preference.mode == "required":
        check(access.can("model.use", "model", preference.model_id))
    else:
        check(access.can("model.auto"))


def select_models(
    available: ModelCatalog, access: Permissions, body: SendMessage
) -> list[str]:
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
    db: Connection, user: RowMapping, cache: Redis, chat: UUID, request_id: str
) -> tuple[Permissions, RowMapping | None]:
    access = authorize(db, user, cache)
    require_owned_chat(db, access, chat, "chat.send", lock=True)
    previous = previous_request(db, request_id)
    if previous is None:
        check_chat_idle(db, chat)
    return access, previous


def fingerprint(body: SendMessage, key: str) -> str:
    return hmac.digest(key.encode(), body.model_dump_json().encode(), "sha256").hex()


def repeated(
    previous: RowMapping,
    user_id: UUID,
    chat: UUID,
    body: SendMessage,
    settings: Settings,
) -> Submission:
    check(previous["user_id"] == user_id, 404)
    check(previous["chat_id"] == chat, 409)
    # Повтор сверяем ключом первого приёма, даже после ротации.
    version = previous["payload_hmac_version"]
    key = settings.payload_hmac_key
    if version != settings.payload_hmac_version:
        old_key = (settings.payload_hmac_previous_keys or {}).get(version)
        if old_key is None:
            raise AppError(503)
        key = old_key
    check(hmac.compare_digest(previous["client_payload_hmac"], fingerprint(body, key)), 409)
    return Submission(result(previous), repeated=True)


def submit(
    chat: UUID,
    body: SendMessage,
    user: RowMapping,
    *,
    engine: Engine,
    cache: Redis,
    http: httpx.Client,
    settings: Settings,
) -> Submission:
    request_id = body.request_id
    check("\0" not in body.text + request_id, 422)

    # Сетевой запрос не должен задерживать отзыв прав и блокировать чат.
    # Повтор уже принятой команды работает и во время сбоя каталога.
    with engine.begin() as db:
        access, previous = check_submission(db, user, cache, chat, request_id)
        if previous is not None:
            return repeated(previous, access.user_id, chat, body, settings)
        ready_files(db, access, chat, body.attachment_ids, include_text=False)
        check_model_access(access, body)

    available = load_catalog(http, user["id"])

    with engine.begin() as db:
        # Пока Router отвечал, другой процесс мог принять запрос или удалить файл.
        access, previous = check_submission(db, user, cache, chat, request_id)
        if previous is not None:
            return repeated(previous, access.user_id, chat, body, settings)

        attachments = ready_files(db, access, chat, body.attachment_ids, include_text=True)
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
                raise AppError(429, "DEMO_LIMIT_EXCEEDED")

        save_request(
            db,
            request_id=request_id,
            chat_id=chat,
            user_id=access.user_id,
            fingerprint=fingerprint(body, settings.payload_hmac_key),
            version=settings.payload_hmac_version,
            server_id=server_id,
            snapshot=snapshot,
            attachments=attachments,
        )
        append_message(db, chat, request_id, "user", body.text)
        pending = Pending(request_id=request_id, chat_id=str(chat), status="pending")
    return Submission(pending, repeated=False)
