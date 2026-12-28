"""Общие типы чатов, прав и сообщений для API, Router и фоновых задач."""

from datetime import datetime
from typing import Annotated, Literal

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


class ErrorBody(Strict):
    code: NonEmptyStr
    message: NonEmptyStr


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
