"""Индивидуальные права на конкретную модель или чат."""

from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.access import Access
from app.api.admin import admin, check_target_role, check_target_user
from app.api.auth import Account
from app.api.common import check, identifier
from app.schemas import (
    Override,
    OverrideList,
)

router = APIRouter(prefix="/api/v1/admin", tags=["Исключения прав"])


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

    for rule in rules:
        subject_id = identifier(rule.subject_id, 422)
        check(set(rule.permissions) <= RESOURCE_PERMISSIONS[scope], 422)

        # Владелец может снять локальный запрет, если право есть у него в базовой роли.
        for permission in rule.permissions:
            if not access.can(permission, scope, resource):
                check(is_owner and access.can(permission))

        if rule.subject_type == "user":
            check_target_user(db, access, subject_id)
        elif subject_id == everyone:
            check(is_owner)
        else:
            check_target_role(db, access, subject_id)


def replace_rules(db: Connection, scope: str, resource: str, rules: list[Override]) -> None:
    db.execute(
        text("""
            DELETE FROM resource_overrides
            WHERE scope_type = :scope AND scope_id = :resource
        """),
        {"scope": scope, "resource": resource},
    )
    insert_rule = text("""
        INSERT INTO resource_overrides (
            scope_type, scope_id, subject_type, subject_id, permission_key, effect
        )
        VALUES (:scope, :resource, :kind, :subject_id, :permission, :effect)
    """)

    # Отсутствие записи означает наследование прав.
    for rule in rules:
        for permission, effect in rule.permissions.items():
            if effect == "inherit":
                continue

            db.execute(
                insert_rule,
                {
                    "scope": scope,
                    "resource": resource,
                    "kind": rule.subject_type,
                    "subject_id": identifier(rule.subject_id),
                    "permission": permission,
                    "effect": effect,
                },
            )


def overrides(
    request: Request,
    user: RowMapping,
    scope: str,
    resource: str,
    body: OverrideList | None = None,
) -> OverrideList:
    chat_id = identifier(resource) if scope == "chat" else None
    with admin(request, user, "overrides.manage", chat_id) as (db, access):
        if chat_id is not None:
            resource = str(chat_id)
            exists = db.scalar(
                text("SELECT 1 FROM chats WHERE id = :id AND deleted_at IS NULL"),
                {"id": chat_id},
            )
            check(exists, 404)

        current = read_rules(db, scope, resource)
        if body is None:
            return current

        # Снятие запрета тоже открывает доступ. Проверяем старые и новые правила вместе.
        check_rules(db, access, scope, resource, current.items + body.items)
        replace_rules(db, scope, resource, body.items)
        return read_rules(db, scope, resource)


@router.get("/chats/{chat_id}/overrides")
def chat_rules(request: Request, user: Account, chat_id: str) -> OverrideList:
    return overrides(request, user, "chat", chat_id)


@router.put("/chats/{chat_id}/overrides")
def set_chat_rules(
    request: Request, user: Account, chat_id: str, body: OverrideList
) -> OverrideList:
    return overrides(request, user, "chat", chat_id, body)


@router.get("/models/{model_id}/overrides")
def model_rules(request: Request, user: Account, model_id: str) -> OverrideList:
    return overrides(request, user, "model", model_id)


@router.put("/models/{model_id}/overrides")
def set_model_rules(
    request: Request, user: Account, model_id: str, body: OverrideList
) -> OverrideList:
    return overrides(request, user, "model", model_id, body)
