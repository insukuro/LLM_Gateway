from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class FragmentDTO(_StrictModel):
    id: str = Field(..., min_length=1)
    text: str


class CheckRequestDTO(_StrictModel):
    request_id: str = Field(..., min_length=1)
    fragments: list[FragmentDTO] = Field(..., min_length=1)


class IncidentDTO(_StrictModel):
    detected: bool
    entity_counts: dict[str, int] = Field(default_factory=dict)


class PendingDTO(_StrictModel):
    request_id: str
    status: Literal["pending"] = "pending"


class DoneDTO(_StrictModel):
    request_id: str
    status: Literal["done"] = "done"
    verdict: Literal["allow", "mask", "block"]
    fragments: list[FragmentDTO]
    incident: IncidentDTO
    expires_at: str


class ErrorDTO(_StrictModel):
    code: str
    message: str


class FailedDTO(_StrictModel):
    request_id: str | None = None
    status: Literal["failed"] = "failed"
    error: ErrorDTO
    expires_at: str | None = None