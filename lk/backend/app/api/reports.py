"""Сводка и инциденты. Оба отчёта используют одинаковые фильтры и границы периода."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime
from sqlalchemy import text

from app.api.admin import admin
from app.api.auth import Account
from app.api.common import Page, Pager, check
from app.schemas import Alert, UsageGroup

router = APIRouter(prefix="/api/v1/admin", tags=["Отчёты"])


class Filters:
    def __init__(
        self,
        user_id: UUID | None = None,
        chat_id: UUID | None = None,
        start: Annotated[AwareDatetime | None, Query(alias="from")] = None,
        end: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    ) -> None:
        check(not start or not end or start < end, 422)
        self.params: dict[str, object] = {}
        clauses = []
        for key, value, condition in [
            ("user_id", user_id, "user_id=:user_id"),
            ("chat_id", chat_id, "chat_id=:chat_id"),
            ("start", start, "occurred_at>=:start"),
            ("end", end, "occurred_at<:end"),
        ]:
            if value is not None:
                clauses.append(condition)
                self.params[key] = value
        self.where = " AND ".join(clauses) or "TRUE"


@router.get("/alerts")
def alerts(
    request: Request, user: Account, paging: Pager, filters: Annotated[Filters, Depends()]
) -> Page[Alert]:
    with admin(request, user, "alerts.read") as (db, access):
        rows = db.execute(
            text(f"""
                SELECT event_id::text, request_id, user_id::text, chat_id::text,
                       verdict, entity_counts, policy_ids, occurred_at
                FROM incidents
                WHERE {filters.where}
                ORDER BY occurred_at DESC, event_id
                LIMIT :limit OFFSET :offset
            """),
            dict(
                **filters.params,
                limit=paging.limit + 1,
                offset=paging.offset(access.user_id),
            ),
        )
        return paging.page(
            access.user_id,
            [Alert.model_validate(row) for row in rows.mappings()],
            already_paged=True,
        )


@router.get("/usage")
def usage(
    request: Request,
    user: Account,
    paging: Pager,
    filters: Annotated[Filters, Depends()],
    group_by: Literal["user", "chat", "none"] = "none",
) -> Page[UsageGroup]:
    group = {"user": "user_id::text", "chat": "chat_id::text", "none": "NULL::text"}[
        group_by
    ]
    grouping = "" if group_by == "none" else "GROUP BY 1"
    # UNION ALL сохраняет инцидент даже до получения события о расходе.
    query = text(f"""
        WITH events AS (
            SELECT user_id, chat_id, input_tokens, output_tokens,
                   provider_outcome, 0 AS alert
            FROM usage_records WHERE {filters.where}
            UNION ALL
            SELECT user_id, chat_id, NULL, NULL, NULL, 1
            FROM incidents WHERE {filters.where}
        )
        SELECT {group} AS group_id,
            count(*) FILTER (WHERE alert = 0) AS requests,
            coalesce(sum(input_tokens), 0) AS input_tokens_known,
            coalesce(sum(output_tokens), 0) AS output_tokens_known,
            count(*) FILTER (
                WHERE provider_outcome IN ('accepted', 'unknown')
                AND (input_tokens IS NULL OR output_tokens IS NULL)
            ) AS unknown_usage_requests,
            coalesce(sum(alert), 0) AS alerts
        FROM events
        {grouping}
        ORDER BY 1
        LIMIT :limit OFFSET :offset
    """)
    with admin(request, user, "usage.read") as (db, access):
        rows = db.execute(
            query,
            dict(
                **filters.params,
                limit=paging.limit + 1,
                offset=paging.offset(access.user_id),
            ),
        )
        items = []
        for row in rows.mappings():
            summary = dict(row)
            group_id = summary.pop("group_id")
            items.append(
                UsageGroup.model_validate(dict(group_id=group_id, summary=summary))
            )
        return paging.page(access.user_id, items, already_paged=True)
