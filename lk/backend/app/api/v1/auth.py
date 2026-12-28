"""Вход, проверка текущей сессии, смена пароля и выход."""

import secrets
from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.dependencies.utils import get_flat_params
from fastapi.params import Query
from fastapi.routing import APIRoute
from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from starlette.concurrency import run_in_threadpool

from app.api.v1.common import error_responses
from app.api.v1.schemas import ChangePassword, Login, User
from app.application import accounts
from app.infrastructure.access import audit


class SessionRoute(APIRoute):
    """FastAPI читает JSON и multipart до зависимостей. Проверяем доступ ещё раньше."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()
        # Используем тот же список параметров, что и при сборке схемы OpenAPI.
        allowed = {
            field.alias
            for field in get_flat_params(self.dependant)
            if isinstance(field.field_info, Query)
        }

        async def guarded(request: Request) -> Response:
            if self.endpoint is login:
                origin(request)
            else:
                await run_in_threadpool(authenticate, request)
            # Все поля в текущем API одиночные. Два значения одного фильтра
            # неоднозначны, а опечатка в фильтре может расширить выборку.
            params = request.query_params
            unknown = params.keys() - allowed
            repeated = len(params.multi_items()) != len(params)
            if unknown or repeated:
                raise HTTPException(422)
            return await handle(request)

        return guarded


router = APIRouter(route_class=SessionRoute, prefix="/api/v1", tags=["Вход и сессии"])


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


def current(request: Request) -> RowMapping:
    return request.state.user


def authenticate(request: Request) -> None:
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

    request.state.user = row
    if request.method not in {"GET", "HEAD"}:
        origin(request)
        tokens = request.headers.getlist("x-csrf-token")
        if len(tokens) != 1 or not secrets.compare_digest(
            tokens[0].encode(), csrf.encode()
        ):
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


Account = Annotated[RowMapping, Depends(current)]


@router.post("/auth/login", responses=error_responses(400, 429))
def login(body: Login, request: Request, response: Response) -> User:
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


@router.post("/auth/password", status_code=204, responses=error_responses(400))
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
        audit(db, user["id"], "password_change", user["id"])
    clear(response)
