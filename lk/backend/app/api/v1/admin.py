"""Доступ к административным операциям и журнал действий."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, get_args
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping
from sqlalchemy.exc import IntegrityError

from app.api.v1.auth import Account, SessionRoute
from app.api.v1.chats import message_page
from app.api.v1.common import Page, Pager, authorize
from app.api.v1.schemas import AuditEntry, ChatMessage
from app.core.errors import check, identifier
from app.domain.models import Permission
from app.infrastructure.access import Access, audit

router = APIRouter(
    route_class=SessionRoute, prefix="/api/v1/admin", tags=["Администрирование"]
)


@contextmanager
def admin(
    request: Request, user: RowMapping, permission: str, target: UUID | str | None = None
) -> Iterator[tuple[Connection, Access]]:
    """Изменения и успешный аудит фиксируются вместе. Отказ записываем после отката."""
    uid = user["id"]
    request.state.audit_target = target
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

            audit(db, uid, action, target or uid, "allowed")
    except IntegrityError:
        raise HTTPException(422) from None


def record_denial(request: Request) -> None:
    """После отката записываем и те отказы, которые возникли до вызова admin()."""
    actor = request.state.user["id"]
    params = request.path_params
    target = getattr(request.state, "audit_target", None)
    if target is None and params:
        if "model_id" in params:
            model = params["model_id"]
            target = model if len(model) <= 128 and chr(0) not in model else "invalid"
        else:
            try:
                target = UUID(next(iter(params.values())))
            except ValueError:
                target = "invalid"
    action = request.scope["endpoint"].__name__
    reason = request.headers.get("x-audit-reason")
    with request.app.state.audit_engine.begin() as db:
        audit(
            db,
            actor,
            action,
            target or actor,
            "denied",
            reason if action == "read_history" and reason in AUDIT_REASONS else None,
        )


ROLES = """
    SELECT r.*, COALESCE((
        SELECT jsonb_object_agg(permission_key, effect)
        FROM role_permissions
        WHERE role_id = r.id
    ), '{}') AS permissions
    FROM roles AS r
"""


def check_target_user(db: Connection, access: Access, target: UUID) -> Access:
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
    return other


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
                AND (occurred_at, id) < (
                    SELECT occurred_at, id FROM audit_log WHERE id = :last
                )
            """

        rows = db.execute(
            text(f"""
                SELECT id::text AS audit_id, actor_id::text, action,
                       target_id::text, outcome, occurred_at
                FROM audit_log
                WHERE occurred_at > current_timestamp - interval '90 days'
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
    with request.app.state.engine.begin() as db:
        access = authorize(db, user, request)
        check(access.can("admin.access") and access.can("chat.read_any"))
        check(len(request.headers.getlist("x-audit-reason")) == 1, 422)
        check(x_audit_reason in AUDIT_REASONS, 422)
        paging.offset(access.user_id)
        exists = db.scalar(
            text("SELECT 1 FROM active_chats WHERE id = :id FOR SHARE"),
            dict(id=target),
        )
        check(exists, 404)

        # Удерживаем блокировки прав и чата до чтения. Аудит фиксируем независимо,
        # чтобы между записью и чтением нельзя было удалить чат или отозвать доступ.
        with request.app.state.audit_engine.begin() as journal:
            audit(
                journal, access.user_id, "read_history", target, "allowed", x_audit_reason
            )
        return message_page(db, target, access.user_id, paging)
