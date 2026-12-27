"""Общие проверки HTTP API и разбиение списков на страницы."""

import hmac
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.access import Access, revision
from app.schemas import Strict


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None


class Paging:
    def __init__(
        self,
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        cursor: str | None = None,
    ):
        self.limit = limit
        self.cursor = cursor
        self.key = request.app.state.settings.cursor_key.encode()

        # Курсор одной выборки нельзя перенести в другую, даже в рамках одного метода.
        filters = sorted(
            (key, value)
            for key, value in request.query_params.multi_items()
            if key not in {"limit", "cursor"}
        )
        self.path = f"{request.url.path}:{filters!r}"

    def sign(self, uid: UUID, position: int | UUID | str) -> str:
        value = str(position)
        digest = hmac.digest(
            self.key, f"{uid}:{self.path}:{value}".encode(), "sha256"
        ).hex()
        return f"{value}.{digest}"

    def position(self, user_id: UUID) -> str:
        cursor = self.cursor or ""
        value, _, signature = cursor.partition(".")
        if not value or len(value) > 36 or not signature:
            raise HTTPException(422)

        expected = self.sign(user_id, value)
        if not hmac.compare_digest(cursor.encode(), expected.encode()):
            raise HTTPException(422)
        return value

    def offset(self, user_id: UUID) -> int:
        if self.cursor is None:
            return 0
        value = self.position(user_id)
        if not value.isdecimal() or len(value) > 18:
            raise HTTPException(422)
        return int(value)

    def page[T: Strict](
        self, user_id: UUID, items: list[T], *, already_paged: bool = False
    ) -> Page[T]:
        """Для SQL с OFFSET пропускаем уже выданные строки только в самой базе."""
        start = self.offset(user_id)
        if not already_paged:
            items = items[start:]

        # Запрашиваем одну лишнюю строку, чтобы обойтись без COUNT(*).
        next_cursor = None
        if len(items) > self.limit:
            next_cursor = self.sign(user_id, start + self.limit)

        return Page(items=items[: self.limit], next_cursor=next_cursor)


Pager = Annotated[Paging, Depends()]


def check(condition: object, status: int = 403) -> None:
    if not condition:
        raise HTTPException(status)


def identifier(value: str, status: int = 404) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise HTTPException(status) from None


def authorize(
    db: Connection, user: RowMapping, request: Request, *, write: bool = False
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
    return Access(db, user["id"], request.app.state.cache, cache_version)
