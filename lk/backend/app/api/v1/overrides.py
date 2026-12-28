"""Индивидуальные права на конкретную модель или чат."""

from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.api.v1.admin import admin, check_target_role, check_target_user
from app.api.v1.auth import Account, SessionRoute
from app.api.v1.common import error_responses
from app.api.v1.schemas import Override, OverrideList
from app.core.errors import check, identifier
from app.domain.models import OpaqueId
from app.infrastructure.access import Access, bump_revision

router = APIRouter(
    route_class=SessionRoute, prefix="/api/v1/admin", tags=["Исключения прав"]
)


RESOURCE_PERMISSIONS = {
    "model": {"model.use"},
    "chat": {
        "chat.read_own",
        "chat.send",
        "chat.delete",
        "attachment.upload",
        "attachment.delete",
    },
}


def read_rules(db: Connection, scope: str, resource: str) -> OverrideList:
    rows = db.execute(
        text("""
            SELECT subject_type, subject_id::text,
                   jsonb_object_agg(permission_key, effect) AS permissions
            FROM resource_overrides
            WHERE scope_type = :scope AND scope_id = :resource
            GROUP BY subject_type, subject_id
            ORDER BY subject_type, subject_id
        """),
        {"scope": scope, "resource": resource},
    )
    return OverrideList(items=[Override.model_validate(row) for row in rows.mappings()])


def check_rules(
    db: Connection, access: Access, scope: str, resource: str, rules: list[Override]
) -> None:
    is_owner = db.scalar(
        text("SELECT protected AND position > 0 FROM roles WHERE position = :position"),
        {"position": access.highest_position},
    )
    everyone = db.scalar(text("SELECT id FROM roles WHERE position = 0"))

    checked: set[tuple[str, UUID]] = set()
    for rule in rules:
        subject_id = identifier(rule.subject_id, 422)
        check(set(rule.permissions) <= RESOURCE_PERMISSIONS[scope], 422)

        # Владелец может снять локальный запрет, если право есть у него в базовой роли.
        for permission in rule.permissions:
            if not access.can(permission, scope, resource):
                check(is_owner and access.can(permission))

        # В старых и новых правилах часто встречается один и тот же адресат.
        subject = (rule.subject_type, subject_id)
        if subject in checked:
            continue
        checked.add(subject)
        if rule.subject_type == "user":
            check_target_user(db, access, subject_id)
        elif subject_id == everyone:
            check(is_owner)
        else:
            check_target_role(db, access, subject_id)


def rule_rows(rules: OverrideList) -> list[tuple[str, UUID, str, str]]:
    """Порядок правил и явное inherit не меняют набор записей в базе."""
    return sorted(
        (rule.subject_type, identifier(rule.subject_id, 422), key, effect)
        for rule in rules.items
        for key, effect in rule.permissions.items()
        if effect != "inherit"
    )


def replace_rules(
    db: Connection, scope: str, resource: str, rows: list[tuple[str, UUID, str, str]]
) -> None:
    db.execute(
        text("""
            DELETE FROM resource_overrides
            WHERE scope_type = :scope AND scope_id = :resource
        """),
        {"scope": scope, "resource": resource},
    )
    if rows:
        db.execute(
            text("""
                INSERT INTO resource_overrides (
                    scope_type, scope_id, subject_type, subject_id, permission_key, effect
                )
                VALUES (:scope, :resource, :kind, :subject_id, :permission, :effect)
            """),
            [
                dict(
                    scope=scope,
                    resource=resource,
                    kind=kind,
                    subject_id=subject,
                    permission=key,
                    effect=effect,
                )
                for kind, subject, key, effect in rows
            ],
        )
    bump_revision(db)


def overrides(
    request: Request,
    user: RowMapping,
    scope: str,
    resource: str,
    body: OverrideList | None = None,
) -> OverrideList:
    chat_id = identifier(resource) if scope == "chat" else None
    check(chr(0) not in resource, 422)
    with admin(request, user, "overrides.manage", chat_id or resource) as (db, access):
        if chat_id is not None:
            resource = str(chat_id)
            exists = db.scalar(
                text("SELECT 1 FROM active_chats WHERE id = :id"),
                {"id": chat_id},
            )
            check(exists, 404)

        current = read_rules(db, scope, resource)
        if body is None:
            return current

        # Снятие запрета тоже открывает доступ. Проверяем старые и новые правила вместе.
        check_rules(db, access, scope, resource, current.items + body.items)
        rows = rule_rows(body)
        if rows == rule_rows(current):
            return current

        replace_rules(db, scope, resource, rows)
        return read_rules(db, scope, resource)


@router.get("/chats/{chat_id}/overrides")
def chat_rules(request: Request, user: Account, chat_id: str) -> OverrideList:
    return overrides(request, user, "chat", chat_id)


@router.put("/chats/{chat_id}/overrides", responses=error_responses(400))
def set_chat_rules(
    request: Request, user: Account, chat_id: str, body: OverrideList
) -> OverrideList:
    return overrides(request, user, "chat", chat_id, body)


@router.get("/models/{model_id}/overrides")
def model_rules(request: Request, user: Account, model_id: OpaqueId) -> OverrideList:
    return overrides(request, user, "model", model_id)


@router.put("/models/{model_id}/overrides", responses=error_responses(400))
def set_model_rules(
    request: Request, user: Account, model_id: OpaqueId, body: OverrideList
) -> OverrideList:
    return overrides(request, user, "model", model_id, body)
