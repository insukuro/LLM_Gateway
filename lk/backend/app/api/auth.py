"""Вход, проверка текущей сессии, смена пароля и выход."""

import secrets
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy import text
from sqlalchemy.engine import RowMapping

from app import accounts
from app.schemas import ChangePassword, Login, User

router = APIRouter(prefix="/api/v1", tags=["Вход и сессии"])


def public_user(row: RowMapping) -> User:
    return User(
        user_id=str(row["id"]),
        username=row["username"],
        active=row["active"],
        role_ids=list(map(str, row["roles"])),
        must_change_password=row["must_change_password"],
    )


def origin(request: Request) -> None:
    if request.headers.getlist("origin") != [request.app.state.settings.public_origin]:
        raise HTTPException(403)


def current(
    request: Request, x_csrf_token: Annotated[str | None, Header()] = None
) -> RowMapping:
    token = request.cookies.get(accounts.COOKIE, "")
    data = accounts.read_session(request.app.state.cache, token) if token else None
    if not data:
        raise HTTPException(401)
    # При смене пароля или блокировке в базе меняется версия всех сессий пользователя.
    user_id, version, csrf = data
    with request.app.state.engine.connect() as db:
        row = accounts.find_active_user(db, uid=user_id)
    if not row or str(row["authz_version"]) != version:
        raise HTTPException(401)

    if request.method not in {"GET", "HEAD"}:
        origin(request)
        provided = x_csrf_token or ""
        if not secrets.compare_digest(provided.encode(), csrf.encode()):
            raise HTTPException(403)

    # До смены временного пароля оставляем только действия с самой сессией.
    if row["must_change_password"] and request.scope["endpoint"] not in (
        me,
        csrf_token,
        password,
        logout,
    ):
        raise HTTPException(403)

    request.state.csrf = csrf
    return row


Account = Annotated[RowMapping, Depends(current)]


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response) -> User:
    origin(request)
    name = accounts.normalize(body.username)
    cache = request.app.state.cache
    client_ip = request.client.host if request.client else "unknown"
    if not accounts.login_allowed(cache, name, client_ip):
        raise HTTPException(429)
    if "\0" in name:
        raise HTTPException(422)

    with request.app.state.engine.connect() as db:
        row = accounts.find_active_user(db, name=name)

    # Проверяем хеш даже для неизвестного имени, чтобы время ответа не выдавало логин.
    password_hash = row["password_hash"] if row else request.app.state.dummy
    if not accounts.matches(password_hash, body.password) or not row:
        raise HTTPException(401)

    token = accounts.create_session(cache, str(row["id"]), row["authz_version"])
    response.set_cookie(
        accounts.COOKIE,
        token,
        secure=True,
        httponly=True,
        samesite="lax",
        max_age=accounts.MAX_AGE,
    )
    return public_user(row)


@router.get("/auth/me")
def me(user: Account) -> User:
    return public_user(user)


@router.get("/auth/csrf")
def csrf_token(request: Request, user: Account) -> dict[str, str]:
    return {"csrf_token": request.state.csrf}


def clear(response: Response) -> None:
    response.delete_cookie(accounts.COOKIE, secure=True, httponly=True, samesite="lax")


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, user: Account) -> None:
    token = request.cookies[accounts.COOKIE]
    request.app.state.cache.delete(accounts.session_key(token))
    clear(response)


@router.post("/auth/password", status_code=204)
def password(
    body: ChangePassword, request: Request, response: Response, user: Account
) -> None:
    if (
        not accounts.acceptable(body.new_password)
        or body.new_password == body.old_password
        or not accounts.matches(user["password_hash"], body.old_password)
    ):
        raise HTTPException(422)
    encoded = accounts.hasher.hash(body.new_password)
    with request.app.state.engine.begin() as db:
        # Смена версии отзывает все сессии без перебора ключей Redis.
        updated = db.execute(
            text("""
                UPDATE users
                SET password_hash = :password,
                    authz_version = authz_version + 1, must_change_password = false
                WHERE id = :uid AND active AND authz_version = :version
            """),
            dict(password=encoded, uid=user["id"], version=user["authz_version"]),
        )
        if updated.rowcount != 1:
            raise HTTPException(401)
        db.execute(
            text("""
                INSERT INTO audit_log (id, actor_id, action, target_id, outcome)
                VALUES (:id, :uid, 'password_change', :uid, 'allowed')
            """),
            dict(id=uuid4(), uid=user["id"]),
        )
    clear(response)
