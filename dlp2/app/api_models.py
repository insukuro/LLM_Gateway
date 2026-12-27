"""K2 request and response models."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Fragment(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1, repr=False)
    text: str = Field(repr=False)


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    request_id: str = Field(min_length=1, repr=False)
    fragments: list[Fragment] = Field(min_length=1)


class Pending(BaseModel):
    request_id: str
    status: Literal["pending"] = "pending"


class Incident(BaseModel):
    detected: bool
    entity_counts: dict[str, int]


class FailedError(BaseModel):
    code: str
    message: str


class Failed(BaseModel):
    request_id: str | None
    status: Literal["failed"] = "failed"
    error: FailedError
    expires_at: str | None = None


class Done(BaseModel):
    request_id: str
    status: Literal["done"] = "done"
    verdict: Literal["allow", "mask", "block"]
    fragments: list[Fragment]
    incident: Incident
    expires_at: str | None = None
