"""Права ролей и их порядок в иерархии."""

from typing import Annotated, get_args
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, Request, Response
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.access import Access, revision
from app.api.admin import ROLES, admin, check_target_role
from app.api.auth import Account
from app.api.common import Page, Pager, check, identifier
from app.schemas import (
    Permission,
    PermissionCatalog,
    Role,
    RoleWrite,
)

router = APIRouter(prefix="/api/v1/admin", tags=["Роли"])


def role(row: RowMapping) -> Role:
    return Role(
        role_id=str(row["id"]),
        name=row["name"],
        position=row["position"],
        permissions=row["permissions"],
    )


@router.get("/permissions")
def permissions(request: Request, user: Account) -> PermissionCatalog:
    with admin(request, user, "roles.read"):
        return PermissionCatalog(permissions=list(get_args(Permission)))


@router.get("/roles")
def roles(request: Request, user: Account, response: Response, paging: Pager) -> Page[Role]:
    with admin(request, user, "roles.read") as (db, access):
        response.headers["ETag"] = f'"{revision(db)}"'
        rows = db.execute(text(ROLES + " ORDER BY position")).mappings()
        return paging.page(access.user_id, [role(row) for row in rows])


def validate_role(access: Access, body: RoleWrite) -> None:
    check(body.position < access.highest_position)
    check(body.position > 0, 422)
    check(body.name.strip() and "\0" not in body.name, 422)

    for permission, effect in body.permissions.items():
        if effect != "inherit":
            check(access.can(permission))


def move_role(db: Connection, role_id: UUID, old: int, new: int) -> None:
    """Сдвигаем только те роли, через которые перемещается текущая."""
    if old == new:
        return

    # Позиции снова станут уникальными после обновления самой роли.
    db.execute(text("SET CONSTRAINTS roles_position_key DEFERRED"))
    db.execute(
        text("""
            UPDATE roles
            SET position = position + :shift, version = version + 1
            WHERE position BETWEEN :low AND :high AND id <> :id
        """),
        {
            "id": role_id,
            "shift": 1 if old > new else -1,
            "low": min(old, new),
            "high": max(old, new),
        },
    )


def save_permissions(db: Connection, role_id: UUID, body: RoleWrite) -> Role:
    for permission, effect in body.permissions.items():
        if effect == "inherit":
            continue

        db.execute(
            text("""
                INSERT INTO role_permissions (role_id, permission_key, effect)
                VALUES (:id, :permission, :effect)
            """),
            {"id": role_id, "permission": permission, "effect": effect},
        )

    query = text(ROLES + " WHERE r.id = :id")
    row = db.execute(query, {"id": role_id}).mappings().one()
    return role(row)


@router.post("/roles", status_code=201)
def create_role(request: Request, user: Account, body: RoleWrite) -> Role:
    role_uuid = uuid4()
    with admin(request, user, "roles.manage", role_uuid) as (db, access):
        validate_role(access, body)
        db.execute(
            text("""
                INSERT INTO roles (id, name, position, protected)
                VALUES (:id, :name, :position, false)
            """),
            {"id": role_uuid, "name": body.name, "position": body.position},
        )
        return save_permissions(db, role_uuid, body)


@router.put("/roles/{role_id}")
def edit_role(
    request: Request,
    user: Account,
    role_id: str,
    body: RoleWrite,
    if_match: Annotated[str | None, Header()] = None,
) -> Role:
    role_uuid = identifier(role_id)
    with admin(request, user, "roles.manage", role_uuid) as (db, access):
        # Не перезаписываем изменения, сделанные после загрузки списка ролей.
        check(if_match == f'"{revision(db)}"', 412)
        validate_role(access, body)
        current = check_target_role(db, access, role_uuid)
        move_role(db, role_uuid, current["position"], body.position)

        db.execute(
            text("""
                UPDATE roles
                SET position = :position, name = :name, version = version + 1
                WHERE id = :id
            """),
            {"id": role_uuid, "name": body.name, "position": body.position},
        )
        db.execute(
            text("DELETE FROM role_permissions WHERE role_id = :id"), {"id": role_uuid}
        )
        return save_permissions(db, role_uuid, body)


@router.delete("/roles/{role_id}", status_code=204)
def delete_role(request: Request, user: Account, role_id: str) -> None:
    role_uuid = identifier(role_id)
    with admin(request, user, "roles.manage", role_uuid) as (db, access):
        check(
            not db.scalar(
                text("SELECT protected FROM roles WHERE id = :id"), dict(id=role_uuid)
            ),
            409,
        )
        check_target_role(db, access, role_uuid)
        db.execute(
            text("""
                DELETE FROM resource_overrides
                WHERE subject_type = 'role' AND subject_id = :id
            """),
            dict(id=role_uuid),
        )
        db.execute(text("DELETE FROM user_roles WHERE role_id = :id"), dict(id=role_uuid))
        db.execute(
            text("DELETE FROM role_permissions WHERE role_id = :id"), dict(id=role_uuid)
        )
        db.execute(text("DELETE FROM roles WHERE id = :id"), dict(id=role_uuid))
