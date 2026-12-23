from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class Verdict(str, Enum):
    ALLOW = "allow"
    MASK = "mask"
    BLOCK = "block"


class TaskStatus(str, Enum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True)
class Fragment:
    id: str
    text: str


@dataclass(frozen=True)
class CheckRequest:
    request_id: str
    fragments: tuple[Fragment, ...]


@dataclass(frozen=True)
class FragmentResult:
    id: str
    text: str


@dataclass(frozen=True)
class Incident:
    detected: bool
    entity_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class DoneResult:
    request_id: str
    verdict: Verdict
    fragments: tuple[FragmentResult, ...]
    incident: Incident
    expires_at: datetime


@dataclass(frozen=True)
class PendingResult:
    request_id: str


@dataclass(frozen=True)
class FailedResult:
    request_id: str
    code: str
    message: str
    expires_at: datetime | None = None