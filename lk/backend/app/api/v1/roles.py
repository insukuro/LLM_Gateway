"""Права ролей и их порядок в иерархии."""

from typing import Annotated, get_args
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, Request, Response
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.api.v1.admin import ROLES, admin, check_target_role
from app.api.v1.auth import Account, SessionRoute
from app.api.v1.common import Page, Pager, error_responses
from app.api.v1.schemas import PermissionCatalog, Role, RoleWrite
from app.core.errors import check, identifier
from app.domain.models import Permission
from app.infrastructure.access import Access, bump_revision

router = APIRouter(route_class=SessionRoute, prefix="/api/v1/admin", tags=["Роли"])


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


def role_etag(db: Connection) -> str:
    # authorize уже удерживает блокировку строки версий до конца транзакции.
    version = db.scalar(text("SELECT roles_version FROM rbac_revision"))
    return f'"{version}"'


@router.get(
    "/roles",
    responses={
        200: {
            "headers": {
                "ETag": {
                    "description": "Версия списка ролей для If-Match",
                    "schema": {"type": "string"},
                }
            }
        }
    },
)
def roles(request: Request, user: Account, response: Response, paging: Pager) -> Page[Role]:
    with admin(request, user, "roles.read") as (db, access):
        response.headers["ETag"] = role_etag(db)
        query = text(ROLES + " ORDER BY position LIMIT :limit OFFSET :offset")
        rows = db.execute(query, paging.params(access.user_id)).mappings()
        return paging.page(access.user_id, [role(row) for row in rows])


def validate_role(access: Access, role_id: UUID, body: RoleWrite) -> Role:
    check(body.position < access.highest_position)
    check(body.position > 0, 422)
    check(body.name.strip() and "\0" not in body.name, 422)

    # В базе наследование означает отсутствие явного права.
    permissions = {}
    for permission, effect in body.permissions.items():
        if effect != "inherit":
            check(access.can(permission))
            permissions[permission] = effect

    return Role(
        role_id=str(role_id),
        name=body.name,
        position=body.position,
        permissions=permissions,
    )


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


def save_permissions(db: Connection, value: Role) -> None:
    if value.permissions:
        db.execute(
            text("""
                INSERT INTO role_permissions (role_id, permission_key, effect)
                VALUES (:id, :permission, :effect)
            """),
            [
                {"id": value.role_id, "permission": key, "effect": effect}
                for key, effect in value.permissions.items()
            ],
        )
    bump_revision(db, roles_changed=True)


@router.post("/roles", status_code=201, responses=error_responses(400))
def create_role(request: Request, user: Account, body: RoleWrite) -> Role:
    role_uuid = uuid4()
    with admin(request, user, "roles.manage", role_uuid) as (db, access):
        updated = validate_role(access, role_uuid, body)
        db.execute(
            text("""
                INSERT INTO roles (id, name, position, protected)
                VALUES (:id, :name, :position, false)
            """),
            {"id": role_uuid, "name": body.name, "position": body.position},
        )
        save_permissions(db, updated)
        return updated


@router.put("/roles/{role_id}", responses=error_responses(400, 412))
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
        check(if_match == role_etag(db), 412)
        updated = validate_role(access, role_uuid, body)
        current = check_target_role(db, access, role_uuid)
        if role(current) == updated:
            return updated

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
        save_permissions(db, updated)
        return updated


@router.delete("/roles/{role_id}", status_code=204, responses=error_responses(409))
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
        bump_revision(db, roles_changed=True)
