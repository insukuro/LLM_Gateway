"""Общие проверки HTTP API и разбиение списков на страницы."""

import hmac
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.engine import Connection, RowMapping

from app.api.v1.schemas import ErrorEnvelope
from app.application import authorization
from app.core.errors import ERRORS
from app.domain.models import Strict
from app.infrastructure.access import Access


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Указываем реальную схему ошибки ЛК вместо стандартной ошибки FastAPI."""
    return {
        status: {"model": ErrorEnvelope, "description": ERRORS[status][1]}
        for status in statuses
    }


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None


class Paging:
    def __init__(
        self,
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        cursor: str | None = None,
    ) -> None:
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
        # Время в курсоре чатов может содержать точку перед микросекундами.
        value, _, signature = cursor.rpartition(".")
        if not value or len(value) > 80 or len(signature) != 64:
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

    def params(self, user_id: UUID) -> dict[str, int]:
        # Одна лишняя строка заменяет отдельный COUNT(*) для следующей страницы.
        return {"limit": self.limit + 1, "offset": self.offset(user_id)}

    def page[T: Strict](self, user_id: UUID, items: list[T]) -> Page[T]:
        cursor = None
        if len(items) > self.limit:
            cursor = self.sign(user_id, self.offset(user_id) + self.limit)
        return Page(items=items[: self.limit], next_cursor=cursor)


Pager = Annotated[Paging, Depends()]


def authorize(
    db: Connection, user: RowMapping, request: Request, *, write: bool = False
) -> Access:
    return authorization.authorize(db, user, request.app.state.cache, write=write)
