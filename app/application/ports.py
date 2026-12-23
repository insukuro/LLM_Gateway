from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.domain.types import TaskStatus


@dataclass(frozen=True)
class StoredRecord:
    request_id: str
    content_hash: str
    status: TaskStatus
    payload: dict[str, Any]
    created_at: datetime
    expires_at: datetime | None


class CheckRepository(ABC):
    """Persistence for check tasks."""

    @abstractmethod
    async def reserve(
        self, *, request_id: str, content_hash: str, ttl_seconds: int
    ) -> tuple[StoredRecord | None, bool]:
        """Atomically reserve request_id for a new pending task.

        Returns (existing_record, created):
          - created=True  → new pending record inserted, existing_record is None
          - created=False → existing_record holds the previous state
        Raises GoneError if tombstone is present.
        """

    @abstractmethod
    async def get(self, request_id: str) -> StoredRecord | None:
        """Return the record, None if absent, GoneError if tombstone."""

    @abstractmethod
    async def get_input(self, request_id: str) -> list[dict[str, str]] | None:
        """Return original fragments (for the worker)."""

    @abstractmethod
    async def finalize(
        self, request_id: str, *, payload: dict[str, Any], expires_at: datetime
    ) -> None:
        """Save done/failed result. Sets TTLs, clears input."""

    @abstractmethod
    async def delete(self, request_id: str) -> None:
        """Remove record + tombstone (used to roll back on enqueue failure)."""


class TaskQueue(ABC):
    @abstractmethod
    async def enqueue_check(self, *, request_id: str) -> None: ...

    @abstractmethod
    async def ping(self) -> bool: ...