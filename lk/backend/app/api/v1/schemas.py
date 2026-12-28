"""Форматы запросов и ответов HTTP API."""

from datetime import datetime
from typing import Any, Literal

from pydantic import model_validator

from app.domain.models import (
    Count,
    Effect,
    ErrorBody,
    NonEmptyStr,
    OpaqueId,
    Permission,
    Strict,
)


class Login(Strict):
    username: NonEmptyStr
    password: NonEmptyStr


class ChangePassword(Strict):
    old_password: NonEmptyStr
    new_password: NonEmptyStr


class ChatWrite(Strict):
    title: NonEmptyStr


class ErrorEnvelope(Strict):
    error: ErrorBody


class User(Strict):
    user_id: OpaqueId
    username: NonEmptyStr
    active: bool
    role_ids: list[OpaqueId]
    must_change_password: bool


class UserCreate(Strict):
    username: NonEmptyStr
    temporary_password: NonEmptyStr
    role_ids: list[OpaqueId]


class UserUpdate(Strict):
    """Поле можно не прислать, но null недопустим."""

    active: bool | None = None
    role_ids: list[OpaqueId] | None = None

    @model_validator(mode="before")
    @classmethod
    def no_nulls(cls, data: Any) -> Any:
        if isinstance(data, dict) and None in data.values():
            raise ValueError("null is not allowed")
        return data


class PasswordReset(Strict):
    temporary_password: NonEmptyStr


class RoleWrite(Strict):
    name: NonEmptyStr
    position: Count
    permissions: dict[Permission, Effect]


class Override(Strict):
    subject_type: Literal["role", "user"]
    subject_id: OpaqueId
    permissions: dict[Permission, Effect]


class OverrideList(Strict):
    items: list[Override]


class Role(RoleWrite):
    role_id: OpaqueId


class PermissionCatalog(Strict):
    permissions: list[NonEmptyStr]


class ChatMessage(Strict):
    message_id: OpaqueId
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    request_id: OpaqueId | None


class AuditEntry(Strict):
    audit_id: OpaqueId
    actor_id: OpaqueId
    action: NonEmptyStr
    target_id: OpaqueId
    outcome: Literal["allowed", "denied"]
    occurred_at: datetime


class Attachment(Strict):
    attachment_id: OpaqueId
    chat_id: OpaqueId
    filename: NonEmptyStr
    status: Literal["pending", "ready", "failed"]
    error: ErrorBody | None


class UsageSummary(Strict):
    requests: Count
    input_tokens_known: Count
    output_tokens_known: Count
    unknown_usage_requests: Count
    alerts: Count


class Alert(Strict):
    event_id: OpaqueId
    request_id: OpaqueId
    chat_id: OpaqueId
    user_id: OpaqueId
    verdict: Literal["mask", "block"]
    entity_counts: dict[str, Count]
    policy_ids: list[NonEmptyStr]
    occurred_at: datetime


class UsageGroup(Strict):
    group_id: str | None
    summary: UsageSummary
