"""Личные чаты и история сообщений."""

from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import deletions
from app.access import Access, bump_revision
from app.api.auth import Account, SessionRoute
from app.api.common import Page, Pager, Paging, authorize, check, identifier
from app.schemas import (
    Chat,
    ChatMessage,
    ChatWrite,
)

router = APIRouter(route_class=SessionRoute, prefix="/api/v1", tags=["Чаты"])


CHAT = """
    SELECT id::text AS chat_id, title, created_at
    FROM active_chats
    WHERE owner_id = :uid
"""


def require_owned_chat(
    db: Connection,
    access: Access,
    chat_uuid: UUID,
    permission: str = "chat.read_own",
    lock: bool = False,
) -> Chat:
    # Для записи блокируем чат целиком, чтения могут выполняться одновременно.
    lock_mode = "FOR UPDATE" if lock else "FOR SHARE"
    query = text(f"{CHAT} AND id = :chat_uuid {lock_mode}")
    rows = db.execute(query, {"uid": access.user_id, "chat_uuid": chat_uuid})
    row = rows.mappings().one_or_none()

    check(row is not None, 404)
    check(access.can(permission, "chat", str(chat_uuid)))
    return Chat.model_validate(row)


@router.post("/chats", status_code=201)
def create(body: ChatWrite, user: Account, request: Request) -> Chat:
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        check(access.can("chat.create"))
        check("\0" not in body.title, 422)
        chat_uuid = uuid4()
        created = db.scalar(
            text("""
                INSERT INTO chats (id, owner_id, title)
                VALUES (:id, :uid, :title)
                RETURNING created_at
            """),
            dict(id=chat_uuid, uid=access.user_id, title=body.title),
        )
        return Chat(chat_id=str(chat_uuid), title=body.title, created_at=created)


@router.get("/chats")
def chats(user: Account, request: Request, paging: Pager) -> Page[Chat]:
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        # Ограничиваем выборку до LIMIT, иначе скрытые чаты займут места на странице.
        readable = access.can("chat.read_own")
        exceptions = access.chat_read_exceptions(readable)
        visibility = "id <> ALL(:exceptions)" if readable else "id = ANY(:exceptions)"
        query = text(f"""
            {CHAT} AND {visibility}
            ORDER BY updated_at DESC, id
            LIMIT :limit OFFSET :offset
        """)
        rows = db.execute(
            query,
            dict(
                uid=access.user_id, exceptions=exceptions, **paging.params(access.user_id)
            ),
        )
        return paging.page(
            access.user_id, [Chat.model_validate(row) for row in rows.mappings()]
        )


@router.get("/chats/{chat_id}")
def get_chat(user: Account, request: Request, chat_id: str) -> Chat:
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        return require_owned_chat(db, access, identifier(chat_id))


@router.patch("/chats/{chat_id}")
def rename(user: Account, request: Request, chat_id: str, body: ChatWrite) -> Chat:
    with request.app.state.engine.begin() as db:
        chat_uuid = identifier(chat_id)
        access = authorize(db, user, request)
        chat = require_owned_chat(db, access, chat_uuid, "chat.send", lock=True)

        check("\0" not in body.title, 422)
        db.execute(
            text(
                "UPDATE chats SET title = :title, updated_at = now() WHERE id = :chat_uuid"
            ),
            dict(title=body.title, chat_uuid=chat_uuid),
        )
        chat.title = body.title
        return chat


def check_chat_idle(db: Connection, chat_uuid: UUID) -> None:
    pending = db.scalar(
        text("SELECT 1 FROM requests WHERE chat_id = :id AND delivery_state = 'pending'"),
        {"id": chat_uuid},
    )
    check(not pending, 409)


@router.delete("/chats/{chat_id}", status_code=204)
def delete_chat(user: Account, request: Request, chat_id: str) -> None:
    with request.app.state.engine.begin() as db:
        chat_uuid = identifier(chat_id)
        access = authorize(db, user, request, write=True)
        require_owned_chat(db, access, chat_uuid, "chat.delete", lock=True)
        check_chat_idle(db, chat_uuid)

        # Убираем содержимое, сохраняя идентификаторы для отчётов и аудита.
        db.execute(text("DELETE FROM messages WHERE chat_id = :id"), dict(id=chat_uuid))
        db.execute(
            text("UPDATE requests SET snapshot = null, result = null WHERE chat_id = :id"),
            dict(id=chat_uuid),
        )
        db.execute(
            text("UPDATE chats SET title = '', deleted_at = now() WHERE id = :id"),
            dict(id=chat_uuid),
        )
        originals = db.scalars(
            text("DELETE FROM attachments WHERE chat_id = :id RETURNING internal_path"),
            dict(id=chat_uuid),
        ).all()
        changed = db.execute(
            text("""
                DELETE FROM resource_overrides
                WHERE scope_type = 'chat' AND scope_id = :id
            """),
            dict(id=str(chat_uuid)),
        )
        if changed.rowcount:
            bump_revision(db)

    deletions.flush(request.app.state.engine)
    # После отката транзакции файлы должны остаться доступными.
    for original in originals:
        (Path(request.app.state.settings.upload_dir) / original).unlink(missing_ok=True)


@router.get("/chats/{chat_id}/messages")
def history(
    user: Account, request: Request, chat_id: str, paging: Pager
) -> Page[ChatMessage]:
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        chat_uuid = identifier(chat_id)
        require_owned_chat(db, access, chat_uuid)
        return message_page(db, chat_uuid, access.user_id, paging)


def message_page(
    db: Connection, chat_id: UUID, viewer_id: UUID, paging: Paging
) -> Page[ChatMessage]:
    rows = db.execute(
        text("""
            SELECT id::text AS message_id, role, content, created_at, request_id
            FROM messages
            WHERE chat_id = :id
            ORDER BY seq
            LIMIT :limit OFFSET :offset
        """),
        dict(id=chat_id, **paging.params(viewer_id)),
    )
    return paging.page(
        viewer_id,
        [ChatMessage.model_validate(r) for r in rows.mappings()],
    )
