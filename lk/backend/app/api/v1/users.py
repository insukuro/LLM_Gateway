"""Управление пользователями, их ролями и временными паролями."""

from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.api.v1.admin import admin, check_target_role, check_target_user
from app.api.v1.auth import Account, SessionRoute, public_user
from app.api.v1.common import Page, Pager, error_responses
from app.api.v1.schemas import PasswordReset, User, UserCreate, UserUpdate
from app.application.accounts import acceptable, hasher, normalize
from app.core.errors import check, identifier
from app.infrastructure.access import Access, bump_revision

router = APIRouter(route_class=SessionRoute, prefix="/api/v1/admin", tags=["Пользователи"])


USERS = """
    SELECT u.id, u.username, u.active, u.must_change_password,
           ARRAY(
               SELECT role_id FROM user_roles WHERE user_id = u.id ORDER BY role_id
           ) AS roles
    FROM users AS u
"""


def single_user(db: Connection, user_id: UUID) -> User:
    query = text(USERS + " WHERE u.id = :id")
    row = db.execute(query, {"id": user_id}).mappings().one()
    return public_user(row)


def assign_roles(
    db: Connection,
    access: Access,
    user_id: UUID,
    role_ids: list[str],
    current_roles: set[UUID] | None = None,
) -> None:
    # Базовая роль обязательна, даже если клиент прислал пустой список.
    everyone = db.execute(text("SELECT id FROM roles WHERE position = 0")).scalar_one()
    roles = {identifier(role_id, 422) for role_id in role_ids}
    roles.add(everyone)
    if roles == current_roles:
        return

    # Проверяем права на отдельные ресурсы до замены существующих ролей.
    overrides = text("""
        SELECT scope_type, scope_id, permission_key
        FROM resource_overrides
        WHERE subject_type = 'role' AND subject_id = :role_id
    """)
    for role_id in roles - {everyone}:
        check_target_role(db, access, role_id)
        for scope, resource, permission in db.execute(overrides, {"role_id": role_id}):
            check(access.can(permission, scope, resource))

    # У новой учётной записи ещё нет кэша прав и прежних назначений.
    if current_roles is not None:
        db.execute(text("DELETE FROM user_roles WHERE user_id = :id"), {"id": user_id})
        bump_revision(db)
    db.execute(
        text("INSERT INTO user_roles (user_id, role_id) VALUES (:user_id, :role_id)"),
        [{"user_id": user_id, "role_id": role_id} for role_id in roles],
    )


@router.get("/users")
def users(request: Request, user: Account, paging: Pager) -> Page[User]:
    with admin(request, user, "users.read") as (db, access):
        rows = db.execute(
            text(USERS + " ORDER BY username LIMIT :limit OFFSET :offset"),
            paging.params(access.user_id),
        )
        return paging.page(
            access.user_id,
            [public_user(row) for row in rows.mappings()],
        )


@router.post("/users", status_code=201, responses=error_responses(400))
def create_user(request: Request, user: Account, body: UserCreate) -> User:
    uid = uuid4()
    with admin(request, user, "users.manage", uid) as (db, access):
        name = normalize(body.username)
        check(name and "\0" not in name and acceptable(body.temporary_password), 422)
        db.execute(
            text(
                "INSERT INTO users (id, username, password_hash) VALUES (:id, :name, :hash)"
            ),
            dict(id=uid, name=name, hash=hasher.hash(body.temporary_password)),
        )
        assign_roles(db, access, uid, body.role_ids)
        return single_user(db, uid)


@router.patch("/users/{user_id}", responses=error_responses(400))
def update_user(request: Request, user: Account, user_id: str, body: UserUpdate) -> User:
    uid = identifier(user_id)
    with admin(request, user, "users.manage", uid) as (db, access):
        target = check_target_user(db, access, uid)

        if body.role_ids is not None:
            assign_roles(db, access, uid, body.role_ids, target.role_ids)

        # При изменении статуса отзываем все ранее выданные сессии.
        if body.active is not None:
            db.execute(
                text("""
                    UPDATE users
                    SET active = :active, authz_version = authz_version + 1
                    WHERE id = :uid AND active <> :active
                """),
                dict(uid=uid, active=body.active),
            )
        return single_user(db, uid)


@router.post("/users/{user_id}/password", status_code=204, responses=error_responses(400))
def reset_password(
    request: Request, user: Account, user_id: str, body: PasswordReset
) -> None:
    uid = identifier(user_id)
    with admin(request, user, "users.manage", uid) as (db, access):
        check_target_user(db, access, uid)
        check(acceptable(body.temporary_password), 422)
        db.execute(
            text("""
                UPDATE users
                SET password_hash = :hash, must_change_password = true,
                    authz_version = authz_version + 1
                WHERE id = :uid
            """),
            dict(uid=uid, hash=hasher.hash(body.temporary_password)),
        )
