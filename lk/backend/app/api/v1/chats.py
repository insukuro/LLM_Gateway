"""Личные чаты и история сообщений."""

from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.api.v1.auth import Account, SessionRoute
from app.api.v1.common import Page, Pager, Paging, authorize, error_responses
from app.api.v1.schemas import ChatMessage, ChatWrite
from app.application import deletions
from app.application.authorization import check_chat_idle, require_owned_chat
from app.core.errors import check, identifier
from app.domain.models import Chat
from app.infrastructure.access import bump_revision

router = APIRouter(route_class=SessionRoute, prefix="/api/v1", tags=["Чаты"])


@router.post("/chats", status_code=201, responses=error_responses(400))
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


def chat_boundary(paging: Paging, user_id: UUID) -> tuple[datetime, UUID]:
    # Храним обе части сортировки. Даже если чат удалят, граница страницы останется.
    timestamp, _, chat_id = paging.position(user_id).partition("|")
    try:
        return datetime.fromisoformat(timestamp), UUID(chat_id)
    except ValueError:
        # Старые курсоры со смещением нельзя надёжно перевести в новую позицию.
        raise HTTPException(422) from None


@router.get("/chats")
def chats(user: Account, request: Request, paging: Pager) -> Page[Chat]:
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        # Ограничиваем выборку до LIMIT, иначе скрытые чаты займут места на странице.
        readable = access.can("chat.read_own")
        exceptions = access.chat_read_exceptions(readable)
        visibility = "id <> ALL(:exceptions)" if readable else "id = ANY(:exceptions)"
        params: dict[str, object] = {
            "uid": access.user_id,
            "exceptions": exceptions,
            "limit": paging.limit + 1,
        }
        boundary = ""
        if paging.cursor is not None:
            params["time"], params["id"] = chat_boundary(paging, access.user_id)
            # Время убывает, а при равном времени UUID возрастают.
            boundary = "AND (updated_at < :time OR (updated_at = :time AND id > :id))"

        query = text(f"""
            SELECT id, title, created_at, updated_at
            FROM active_chats
            WHERE owner_id = :uid AND {visibility} {boundary}
            ORDER BY updated_at DESC, id
            LIMIT :limit
        """)
        rows = db.execute(query, params).all()
        cursor = None
        if len(rows) > paging.limit:
            last = rows[paging.limit - 1]
            cursor = paging.sign(access.user_id, f"{last.updated_at.isoformat()}|{last.id}")

        items = [
            Chat(chat_id=str(row.id), title=row.title, created_at=row.created_at)
            for row in rows[: paging.limit]
        ]
        return Page(items=items, next_cursor=cursor)


@router.get("/chats/{chat_id}")
def get_chat(user: Account, request: Request, chat_id: str) -> Chat:
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        return require_owned_chat(db, access, identifier(chat_id))


@router.patch("/chats/{chat_id}", responses=error_responses(400))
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


@router.delete("/chats/{chat_id}", status_code=204, responses=error_responses(409))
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
