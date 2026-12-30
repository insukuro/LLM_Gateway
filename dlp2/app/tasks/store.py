"""Process-local task storage with atomic expiry, creation and completion."""

from __future__ import annotations

import hmac
import threading
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.api_models import CheckRequest
from app.errors import ERRORS, ApiError
from app.tasks.fingerprint import fingerprint

JsonObject = dict[str, Any]
TaskKey = tuple[str, str]
Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


def format_utc(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


@dataclass(eq=False)
class TaskRecord:
    fingerprint: str
    expires_at: datetime
    result: JsonObject | None = None


@dataclass(frozen=True)
class Tombstone:
    delete_at: datetime


class TaskStore:
    def __init__(
        self,
        key: bytes | None,
        result_ttl: int,
        tombstone_ttl: int,
        clock: Clock = utc_now,
    ) -> None:
        self._key = key
        self._result_ttl = timedelta(seconds=result_ttl)
        self._tombstone_ttl = timedelta(seconds=tombstone_ttl)
        self._clock = clock
        self._entries: dict[TaskKey, TaskRecord | Tombstone] = {}
        self._lock = threading.RLock()

    @property
    def ready(self) -> bool:
        return bool(
            self._key
            and self._result_ttl.total_seconds() > 0
            and self._tombstone_ttl.total_seconds() > 0
        )

    def _expire(self, key: TaskKey, now: datetime) -> None:
        entry = self._entries.get(key)
        if isinstance(entry, TaskRecord) and now >= entry.expires_at:
            delete_at = entry.expires_at + self._tombstone_ttl
            # Drop the result and fingerprint when the retention period ends.
            if now >= delete_at:
                del self._entries[key]
            else:
                self._entries[key] = Tombstone(delete_at)
        elif isinstance(entry, Tombstone) and now >= entry.delete_at:
            del self._entries[key]

    def purge_expired(self) -> None:
        with self._lock:
            now = self._clock()
            for key in list(self._entries):
                self._expire(key, now)

    def seconds_until_cleanup(self) -> float:
        with self._lock:
            now = self._clock()
            deadlines = [
                entry.expires_at if isinstance(entry, TaskRecord) else entry.delete_at
                for entry in self._entries.values()
            ]
            return max(0, (min(deadlines) - now).total_seconds()) if deadlines else 30

    @staticmethod
    def _result(record: TaskRecord, request_id: str) -> JsonObject:
        if record.result is None:
            return {"request_id": request_id, "status": "pending"}
        return deepcopy(record.result)

    def get(self, principal: str, request_id: str) -> JsonObject:
        key = (principal, request_id)
        with self._lock:
            self._expire(key, self._clock())
            entry = self._entries.get(key)
            if entry is None:
                raise ApiError(404, request_id)
            if isinstance(entry, Tombstone):
                raise ApiError(410, request_id)
            return self._result(entry, request_id)

    def create_or_get(
        self, principal: str, request: CheckRequest, capacity_available: bool
    ) -> tuple[JsonObject, TaskRecord | None]:
        if not self.ready or self._key is None:
            raise ApiError(503, request.request_id)
        key = (principal, request.request_id)
        with self._lock:
            now = self._clock()
            self._expire(key, now)
            entry = self._entries.get(key)
            if isinstance(entry, Tombstone):
                raise ApiError(410, request.request_id)
            ids = [fragment.id for fragment in request.fragments]
            if len(ids) != len(set(ids)):
                raise ApiError(400, request.request_id)
            digest = fingerprint(request, self._key)
            if entry is not None:
                if not hmac.compare_digest(entry.fingerprint, digest):
                    raise ApiError(409, request.request_id)
                return self._result(entry, request.request_id), None
            if not capacity_available:
                raise ApiError(503, request.request_id)
            record = TaskRecord(digest, now + self._result_ttl)
            self._entries[key] = record
            return self._result(record, request.request_id), record

    def complete(
        self,
        principal: str,
        request_id: str,
        record: TaskRecord,
        result: JsonObject | None,
        message: str | None = None,
    ) -> None:
        key = (principal, request_id)
        with self._lock:
            self._expire(key, self._clock())
            if self._entries.get(key) is not record or record.result is not None:
                return
            expires_at = format_utc(record.expires_at)
            if result is None:
                record.result = {
                    "request_id": request_id,
                    "status": "failed",
                    "error": {"code": ERRORS[500][0], "message": message or ERRORS[500][1]},
                    "expires_at": expires_at,
                }
            else:
                record.result = {**deepcopy(result), "expires_at": expires_at}

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
