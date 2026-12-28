"""Проверка сессии, прав и доступности чата в текущей транзакции."""

from uuid import UUID

from redis import Redis
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.core.errors import check
from app.domain.models import Chat
from app.domain.permissions import Permissions
from app.infrastructure.access import Access, revision


def authorize(
    db: Connection, user: RowMapping, cache: Redis, *, write: bool = False
) -> Access:
    # Между проверкой сессии и началом транзакции учётную запись могли заблокировать.
    rights_version = revision(db, write)
    user_version = user["authz_version"]
    active = db.scalar(
        text("""
            SELECT active AND authz_version = :version AND NOT must_change_password
            FROM users
            WHERE id = :user_id
        """),
        {"user_id": user["id"], "version": user_version},
    )
    check(active, 401)

    cache_version = f"{rights_version}:{user_version}"
    return Access(db, user["id"], cache, cache_version)


CHAT = """
    SELECT id::text AS chat_id, title, created_at
    FROM active_chats
    WHERE owner_id = :uid
"""


def require_owned_chat(
    db: Connection,
    access: Permissions,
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


def check_chat_idle(db: Connection, chat_uuid: UUID) -> None:
    pending = db.scalar(
        text("SELECT 1 FROM requests WHERE chat_id = :id AND delivery_state = 'pending'"),
        {"id": chat_uuid},
    )
    check(not pending, 409)
