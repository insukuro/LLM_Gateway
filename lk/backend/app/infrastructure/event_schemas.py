"""Контракт событий Router 2.0.0. Неизвестные поля отклоняются до записи в БД."""

from datetime import timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    UUID4,
    UUID5,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    model_validator,
)

from app.domain.models import NonEmptyStr

Count = Annotated[int, Field(ge=0, le=2**63 - 1)]


class StrictEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Envelope(StrictEvent):
    event_id: UUID5
    schema_version: Literal["2.0.0"]
    producer: Literal["router"]
    occurred_at: AwareDatetime
    request_id: UUID4
    chat_id: UUID
    user_id: UUID

    @model_validator(mode="after")
    def utc_only(self) -> Self:
        if self.occurred_at.utcoffset() != timedelta():
            raise ValueError("Ожидается время UTC")
        return self


class Usage(StrictEvent):
    input_tokens: Count | None
    output_tokens: Count | None


class FinishedPayload(StrictEvent):
    model_id: str | None
    status: Literal["done", "blocked", "failed"]
    usage: Usage
    provider_outcome: Literal["not_sent", "rejected", "accepted", "unknown"]

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if self.status == "done" and self.provider_outcome != "accepted":
            raise ValueError("Модель не приняла запрос")
        if self.status == "blocked" and (
            self.provider_outcome != "not_sent"
            or self.usage.input_tokens is not None
            or self.usage.output_tokens is not None
        ):
            raise ValueError("Заблокированный запрос не расходует токены")
        return self


class IncidentPayload(StrictEvent):
    verdict: Literal["mask", "block"]
    entity_counts: dict[str, Count]
    policy_ids: list[NonEmptyStr]
    blocked_entity_types: list[str]


class Finished(Envelope):
    event_type: Literal["request.finished"]
    payload: FinishedPayload


class Incident(Envelope):
    event_type: Literal["security.incident"]
    payload: IncidentPayload


Event = Annotated[Finished | Incident, Field(discriminator="event_type")]
parse_event = TypeAdapter(Event).validate_json
