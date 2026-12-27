"""Форматы запросов и ответов HTTP API."""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

OpaqueId = Annotated[str, Field(min_length=1, max_length=128)]
NonEmptyStr = Annotated[str, Field(min_length=1)]
Count = Annotated[int, Field(ge=0)]
Effect = Literal["allow", "deny", "inherit"]
Permission = Literal[
    "chat.create",
    "chat.read_own",
    "chat.send",
    "chat.delete",
    "chat.read_any",
    "attachment.upload",
    "attachment.delete",
    "model.use",
    "model.auto",
    "admin.access",
    "admin.users.read",
    "admin.users.manage",
    "admin.roles.read",
    "admin.roles.manage",
    "admin.overrides.manage",
    "admin.usage.read",
    "admin.alerts.read",
    "admin.audit.read",
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class Login(Strict):
    username: NonEmptyStr
    password: NonEmptyStr


class ChangePassword(Strict):
    old_password: NonEmptyStr
    new_password: NonEmptyStr


class ChatWrite(Strict):
    title: NonEmptyStr


# Ответы


class ErrorBody(Strict):
    code: NonEmptyStr
    message: NonEmptyStr


class ErrorEnvelope(Strict):
    error: ErrorBody


class User(Strict):
    user_id: OpaqueId
    username: NonEmptyStr
    active: bool
    role_ids: list[OpaqueId]
    must_change_password: bool


class Model(Strict):
    model_id: OpaqueId
    provider_id: OpaqueId
    display_name: NonEmptyStr
    available: bool
    context_window: Count | None
    max_output_tokens: Count | None


class ModelCatalog(Strict):
    models: list[Model]


class Chat(Strict):
    chat_id: OpaqueId
    title: NonEmptyStr
    created_at: datetime


class Usage(Strict):
    input_tokens: Count | None
    output_tokens: Count | None


class Pending(Strict):
    request_id: OpaqueId
    chat_id: OpaqueId
    status: Literal["pending"]


class Done(Strict):
    request_id: OpaqueId
    chat_id: OpaqueId
    status: Literal["done"]
    answer: str
    model_id: OpaqueId
    usage: Usage


class AutoModel(Strict):
    mode: Literal["auto"] = "auto"


class RequiredModel(Strict):
    mode: Literal["required"]
    model_id: OpaqueId


class SendMessage(Strict):
    request_id: OpaqueId
    text: str
    attachment_ids: Annotated[list[OpaqueId], Field(max_length=4)] = []
    model_preference: Annotated[AutoModel | RequiredModel, Field(discriminator="mode")] = (
        AutoModel()
    )

    @model_validator(mode="after")
    def has_content(self) -> "SendMessage":
        if not self.text and not self.attachment_ids:
            raise ValueError("text or attachment is required")
        return self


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


class Blocked(Strict):
    request_id: OpaqueId
    chat_id: OpaqueId
    status: Literal["blocked"]
    reason_code: NonEmptyStr


class Failed(Strict):
    request_id: OpaqueId
    chat_id: OpaqueId
    status: Literal["failed"]
    error: ErrorBody


Result = Annotated[Pending | Done | Blocked | Failed, Field(discriminator="status")]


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
