"""Локальный Router для синтетических данных. Запускается отдельным процессом."""

import hashlib
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from time import time
from typing import Annotated, Literal
from uuid import UUID, uuid5

from app.domain.models import (
    AutoModel,
    Blocked,
    Done,
    ErrorBody,
    Failed,
    Model,
    ModelCatalog,
    NonEmptyStr,
    OpaqueId,
    Pending,
    RequiredModel,
    Strict,
    Usage,
)
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from pydantic import UUID4, Field
from redis.asyncio import Redis
from redis.exceptions import RedisError


class Message(Strict):
    role: Literal["user", "assistant"]
    content: str


class Attachment(Strict):
    attachment_id: OpaqueId
    text: NonEmptyStr


class Snapshot(Strict):
    request_id: UUID4
    chat_id: OpaqueId
    text: str
    context: Annotated[list[Message], Field(max_length=20)]
    attachments: Annotated[list[Attachment], Field(max_length=4)]
    model_preference: AutoModel | RequiredModel
    allowed_model_ids: list[OpaqueId]


SCENARIOS = {
    "demo-model": "Обычный ответ",
    "demo-block": "Блокировка правилами DLP",
    "demo-mask-error": "Маскирование и ошибка модели",
}


class Operation(Strict):
    fingerprint: str
    created_at: float
    result: Done | Blocked | Failed

    def check_expiry(self) -> None:
        # Идентификатор хранится сутки, но сам ответ доступен только десять минут.
        if time() - self.created_at >= 600:
            raise HTTPException(410)


def select_model(body: Snapshot) -> str:
    preference = body.model_preference
    if preference.mode == "required":
        selected = preference.model_id
    else:
        selected = next((key for key in SCENARIOS if key in body.allowed_model_ids), "")
    if selected not in SCENARIOS or selected not in body.allowed_model_ids:
        raise HTTPException(422)
    return selected


def make_operation(body: Snapshot, model: str) -> Operation:
    ids = dict(request_id=str(body.request_id), chat_id=body.chat_id)
    result: Done | Blocked | Failed
    if model == "demo-block":
        result = Blocked(**ids, status="blocked", reason_code="DLP_POLICY")
    elif model == "demo-mask-error":
        result = Failed(
            **ids,
            status="failed",
            error=ErrorBody(code="PROVIDER_ERROR", message="Тестовая ошибка модели"),
        )
    else:
        result = Done(
            **ids,
            status="done",
            answer="Ответ локальной заглушки",
            model_id=model,
            usage=Usage(input_tokens=1, output_tokens=1),
        )
    # В Redis заглушки сохраняем только результат и отпечаток, без переписки и вложений.
    fingerprint = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
    return Operation(fingerprint=fingerprint, created_at=time(), result=result)


def make_events(body: Snapshot, uid: str, model: str, operation: Operation) -> list[str]:
    result = operation.result
    common = dict(
        schema_version="2.0.0",
        producer="router",
        occurred_at=datetime.now(UTC).isoformat(),
        request_id=str(body.request_id),
        user_id=uid,
        chat_id=body.chat_id,
    )

    def encode_event(event_type: str, payload: dict[str, object]) -> str:
        # При повторной доставке тот же идентификатор не даст учесть событие дважды.
        return json.dumps(
            {
                **common,
                "event_id": str(uuid5(body.request_id, event_type)),
                "event_type": event_type,
                "payload": payload,
            }
        )

    events = []
    blocked = result.status == "blocked"
    if result.status != "done":
        incident = encode_event(
            "security.incident",
            {
                "verdict": "block" if blocked else "mask",
                "entity_counts": {"DEMO": 1},
                "policy_ids": ["DEMO_POLICY"],
                "blocked_entity_types": ["DEMO"] if blocked else [],
            },
        )
        events.append(incident)

    outcome = {"done": "accepted", "failed": "unknown", "blocked": "not_sent"}
    usage = (
        result.usage
        if result.status == "done"
        else Usage(input_tokens=None, output_tokens=None)
    )
    summary = encode_event(
        "request.finished",
        {
            "model_id": None if blocked else model,
            "status": result.status,
            "provider_outcome": outcome[result.status],
            "usage": usage.model_dump(),
        },
    )
    events.append(summary)
    return events


# В одной операции Redis записывает результат и публикует события ровно для первой отправки.
PUBLISH = """
local previous = redis.call('GET', KEYS[1])
if previous then
    return previous
end

redis.call('SET', KEYS[1], ARGV[1], 'EX', 86400)
for index = 2, #ARGV do
    redis.call('XADD', KEYS[2], '*', 'event', ARGV[index])
end
return nil
"""


class Operations:
    """Общий Redis на стенде или память одного экземпляра в контрактных тестах."""

    def __init__(self, storage: Redis | None) -> None:
        self.storage = storage
        self.memory: dict[str, Operation] = {}

    async def submit(self, uid: str, body: Snapshot) -> bool:
        """Возвращает True только при первой отправке."""
        key = f"stub:{uid}:{body.request_id}"
        model = select_model(body)
        operation = make_operation(body, model)
        if self.storage is None:
            previous = self.memory.get(key)
            self.memory.setdefault(key, operation)
        else:
            try:
                raw = await self.storage.execute_command(
                    "EVAL",
                    PUBLISH,
                    2,
                    key,
                    "gateway:events:v2",
                    operation.model_dump_json(),
                    *make_events(body, uid, model, operation),
                )
            except RedisError:
                raise HTTPException(503) from None
            previous = Operation.model_validate_json(raw) if raw else None

        if previous is None:
            return True
        if previous.fingerprint != operation.fingerprint:
            raise HTTPException(409)
        previous.check_expiry()
        return False

    async def get(self, uid: str, request_id: UUID) -> Operation:
        key = f"stub:{uid}:{request_id}"
        if self.storage is None:
            operation = self.memory.get(key)
        else:
            try:
                raw = await self.storage.get(key)
            except RedisError:
                raise HTTPException(503) from None
            operation = Operation.model_validate_json(raw) if raw else None

        if operation is None:
            raise HTTPException(404)
        operation.check_expiry()
        return operation


def create_stub() -> FastAPI:
    url = os.getenv("EVENTS_REDIS_URL")
    storage = (
        Redis.from_url(url, socket_timeout=3, socket_connect_timeout=3) if url else None
    )
    token = os.environ["ROUTER_TOKEN"]
    if not token:
        raise ValueError("ROUTER_TOKEN")

    def actor(
        authorization: Annotated[str, Header()], x_actor_id: Annotated[OpaqueId, Header()]
    ) -> str:
        if authorization != "Bearer " + token:
            raise HTTPException(401)
        return x_actor_id

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if storage:
            await storage.aclose()

    app = FastAPI(dependencies=[Depends(actor)], lifespan=lifespan)
    operations = Operations(storage)

    @app.get("/v1/models")
    async def models() -> ModelCatalog:
        return ModelCatalog(
            models=[
                Model(
                    model_id=key,
                    provider_id="stub",
                    display_name=title,
                    available=True,
                    context_window=None,
                    max_output_tokens=None,
                )
                for key, title in SCENARIOS.items()
            ]
        )

    @app.post("/v1/requests", status_code=202)
    async def submit(
        body: Snapshot, response: Response, uid: str = Depends(actor)
    ) -> Pending:
        if not await operations.submit(uid, body):
            response.status_code = 200
        return Pending(
            request_id=str(body.request_id), chat_id=body.chat_id, status="pending"
        )

    @app.get("/v1/requests/{request_id}")
    async def result(
        request_id: UUID, uid: str = Depends(actor)
    ) -> Done | Blocked | Failed:
        operation = await operations.get(uid, request_id)
        return operation.result

    return app
