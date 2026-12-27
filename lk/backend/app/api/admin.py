"""Доступ к административным операциям и журнал действий."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, get_args
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping
from sqlalchemy.exc import IntegrityError

from app.access import Access
from app.api.auth import Account
from app.api.chats import message_page
from app.api.common import Page, Pager, authorize, check, identifier
from app.schemas import (
    AuditEntry,
    ChatMessage,
    Permission,
)

router = APIRouter(prefix="/api/v1/admin", tags=["Администрирование"])


def audit(
    db: Connection,
    uid: UUID,
    action: str,
    target: UUID,
    outcome: str,
    reason: str | None = None,
) -> None:
    db.execute(
        text("""
            INSERT INTO audit_log (id, actor_id, action, target_id, outcome, reason_code)
            VALUES (:id, :uid, :action, :target, :outcome, :reason)
        """),
        dict(
            id=uuid4(),
            uid=uid,
            action=action,
            target=target,
            outcome=outcome,
            reason=reason,
        ),
    )


@contextmanager
def admin(
    request: Request, user: RowMapping, permission: str, target: UUID | None = None
) -> Iterator[tuple[Connection, Access]]:
    """Изменения и успешный аудит фиксируются вместе. Отказ записываем после отката."""
    uid = user["id"]
    write = request.method != "GET"
    action = request.scope["endpoint"].__name__
    try:
        with request.app.state.engine.begin() as db:
            rights = authorize(db, user, request, write=write)
            check(rights.can("admin.access"))
            # Управление пользователями или ролями включает чтение этого раздела.
            allowed = rights.can("admin." + permission)
            if permission in {"users.read", "roles.read"}:
                section = permission.split(".")[0]
                allowed = allowed or rights.can(f"admin.{section}.manage")
            check(allowed)

            yield db, rights

            if write:
                db.execute(text("UPDATE rbac_revision SET version = version + 1"))
            audit(db, uid, action, target or uid, "allowed")
    except (HTTPException, IntegrityError) as exc:
        with request.app.state.engine.begin() as db:
            audit(db, uid, action, target or uid, "denied")
        if isinstance(exc, IntegrityError):
            raise HTTPException(422) from None
        raise


ROLES = """
    SELECT r.*, COALESCE((
        SELECT jsonb_object_agg(permission_key, effect)
        FROM role_permissions
        WHERE role_id = r.id
    ), '{}') AS permissions
    FROM roles AS r
"""


def check_target_user(db: Connection, access: Access, target: UUID) -> None:
    """Запрещаем управлять собой и пользователями с более широкими правами."""
    position = db.scalar(
        text("""
            SELECT max(position)
            FROM roles
            JOIN user_roles ON roles.id = role_id
            WHERE user_id = :target
        """),
        {"target": target},
    )
    check(position is not None, 404)
    check(target != access.user_id and position < access.highest_position)

    # Сброс пароля мог бы дать оператору права подчинённого, включая исключения.
    other = Access(db, target)
    for permission in get_args(Permission):
        if other.can(permission):
            check(access.can(permission))

    for scope, resource, permission in other.overrides:
        if other.can(permission, scope, resource):
            check(access.can(permission, scope, resource))


def check_target_role(db: Connection, access: Access, role_uuid: UUID) -> RowMapping:
    query = text(ROLES + " WHERE r.id = :role_id")
    role = db.execute(query, {"role_id": role_uuid}).mappings().one_or_none()
    if role is None:
        raise HTTPException(422)

    check(not role["protected"])
    check(role["position"] < access.highest_position)
    check(role_uuid not in access.role_ids)
    for permission in role["permissions"]:
        check(access.can(permission))
    return role


@router.get("/audit")
def audit_entries(request: Request, user: Account, paging: Pager) -> Page[AuditEntry]:
    with admin(request, user, "audit.read") as (db, access):
        # Чтение журнала само добавляет запись. Смещение здесь повторяло бы страницы.
        boundary = ""
        params: dict[str, object] = {"limit": paging.limit + 1}
        if paging.cursor is not None:
            params["last"] = identifier(paging.position(access.user_id), 422)
            boundary = """
                WHERE (occurred_at, id) < (
                    SELECT occurred_at, id FROM audit_log WHERE id = :last
                )
            """

        rows = db.execute(
            text(f"""
                SELECT id::text AS audit_id, actor_id::text, action,
                       target_id::text, outcome, occurred_at
                FROM audit_log
                {boundary}
                ORDER BY occurred_at DESC, id DESC
                LIMIT :limit
            """),
            params,
        )
        items = [AuditEntry.model_validate(row) for row in rows.mappings()]
        cursor = None
        if len(items) > paging.limit:
            cursor = paging.sign(access.user_id, UUID(items[paging.limit - 1].audit_id))
        return Page(items=items[: paging.limit], next_cursor=cursor)


AUDIT_REASONS = {"SECURITY_REVIEW", "SUPPORT_CASE", "COMPLIANCE"}


@router.get("/chats/{chat_id}/messages")
def read_history(
    request: Request,
    user: Account,
    chat_id: str,
    paging: Pager,
    x_audit_reason: Annotated[str | None, Header()] = None,
) -> Page[ChatMessage]:
    """Журнал должен подтвердить запись до первого SELECT из messages."""
    target = identifier(chat_id)
    reason = x_audit_reason if x_audit_reason in AUDIT_REASONS else None
    engine = request.app.state.engine
    with engine.begin() as db:
        access = authorize(db, user, request)
        permitted = access.can("admin.access") and access.can("chat.read_any")
        outcome = "allowed" if permitted and reason else "denied"
        audit(db, access.user_id, "read_history", target, outcome, reason)

    check(permitted)
    check(reason, 422)

    # После фиксации аудита проверяем права повторно в новой транзакции.
    with engine.begin() as db:
        access = authorize(db, user, request)
        check(access.can("admin.access") and access.can("chat.read_any"))
        check(
            db.scalar(
                text("SELECT 1 FROM chats WHERE id = :id AND deleted_at IS NULL FOR SHARE"),
                dict(id=target),
            ),
            404,
        )
        return message_page(db, target, access.user_id, paging)
