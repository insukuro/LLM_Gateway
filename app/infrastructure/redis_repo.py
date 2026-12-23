from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from redis.asyncio import Redis

from app.application.ports import CheckRepository, StoredRecord
from app.core.errors import EngineError, GoneError
from app.core.logging import get_logger
from app.domain.types import TaskStatus

log = get_logger(__name__)


def _active_key(request_id: str) -> str:
    return f"dlp:check:{request_id}"


def _tombstone_key(request_id: str) -> str:
    return f"dlp:tombstone:{request_id}"


class RedisCheckRepository(CheckRepository):
    def __init__(
        self,
        redis: Redis,
        *,
        tombstone_ttl_seconds: int = 600,
    ):
        self.redis = redis
        self.tombstone_ttl_seconds = tombstone_ttl_seconds

    async def reserve(
        self, *, request_id: str, content_hash: str, ttl_seconds: int
    ) -> tuple[StoredRecord | None, bool]:
        now = datetime.now(timezone.utc)
        pending_record = {
            "request_id": request_id,
            "content_hash": content_hash,
            "status": TaskStatus.PENDING.value,
            "payload": {"request_id": request_id, "status": "pending"},
            "input": None,  # filled by the caller via attach_input?  — see below
            "created_at": now.isoformat(),
            "expires_at": None,
        }
        # NOTE: input is attached in `attach_input` before enqueue; see use case ordering.
        serialized = json.dumps(pending_record)

        created = await self.redis.set(
            _active_key(request_id), serialized, ex=ttl_seconds, nx=True
        )
        if created:
            await self.redis.set(
                _tombstone_key(request_id),
                "1",
                ex=ttl_seconds + self.tombstone_ttl_seconds,
                nx=True,
            )
            return None, True

        raw = await self.redis.get(_active_key(request_id))
        if raw is not None:
            return self._deserialize(raw), False

        # Race: active key vanished between SET NX and GET (e.g. concurrent delete).
        if await self.redis.exists(_tombstone_key(request_id)):
            raise GoneError("result expired", request_id=request_id)

        created = await self.redis.set(
            _active_key(request_id), serialized, ex=ttl_seconds, nx=True
        )
        if created:
            await self.redis.set(
                _tombstone_key(request_id),
                "1",
                ex=ttl_seconds + self.tombstone_ttl_seconds,
                nx=True,
            )
            return None, True

        raise EngineError("reserve race", request_id=request_id)

    async def attach_input(self, request_id: str, *, fragments: list[dict[str, str]]) -> None:
        """Persist original fragments for the worker. Called after successful reserve."""
        raw = await self.redis.get(_active_key(request_id))
        if raw is None:
            log.warning("attach_input: record vanished request_id=%s", request_id)
            return
        data = json.loads(raw)
        data["input"] = {"fragments": fragments}
        # Preserve TTL — use KEEPTTL
        await self.redis.set(_active_key(request_id), json.dumps(data), keepttl=True)

    async def get(self, request_id: str) -> StoredRecord | None:
        raw = await self.redis.get(_active_key(request_id))
        if raw is not None:
            return self._deserialize(raw)
        if await self.redis.exists(_tombstone_key(request_id)):
            raise GoneError("result expired", request_id=request_id)
        return None

    async def get_input(self, request_id: str) -> list[dict[str, str]] | None:
        raw = await self.redis.get(_active_key(request_id))
        if raw is None:
            return None
        data = json.loads(raw)
        inp = data.get("input")
        if not inp:
            return None
        return inp.get("fragments")

    async def finalize(
        self, request_id: str, *, payload: dict[str, Any], expires_at: datetime
    ) -> None:
        raw = await self.redis.get(_active_key(request_id))
        if raw is None:
            log.warning("finalize: record vanished request_id=%s", request_id)
            return

        record = json.loads(raw)
        record["status"] = payload["status"]
        record["payload"] = payload
        record["expires_at"] = expires_at.isoformat()
        record["input"] = None  # original text no longer needed

        now = datetime.now(timezone.utc)
        ttl = max(int((expires_at - now).total_seconds()), 1)
        tombstone_ttl = ttl + self.tombstone_ttl_seconds

        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.set(_active_key(request_id), json.dumps(record), ex=ttl)
            pipe.expire(_tombstone_key(request_id), tombstone_ttl)
            await pipe.execute()

    async def delete(self, request_id: str) -> None:
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.delete(_active_key(request_id))
            pipe.delete(_tombstone_key(request_id))
            await pipe.execute()

    def _deserialize(self, raw: str | bytes) -> StoredRecord:
        data = json.loads(raw)
        exp = data.get("expires_at")
        return StoredRecord(
            request_id=data["request_id"],
            content_hash=data["content_hash"],
            status=TaskStatus(data["status"]),
            payload=data["payload"],
            created_at=datetime.fromisoformat(data["created_at"]),
            expires_at=datetime.fromisoformat(exp) if exp else None,
        )