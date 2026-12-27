"""Чтение Redis Streams с подтверждением после фиксации транзакции."""

import json
import socket
import time
from typing import Any

from pydantic import ValidationError
from redis import Redis
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

from app.event_schemas import Event, Finished, parse_event
from app.settings import EventSettings

STREAM = "gateway:events:v2"
GROUP = "lk-events"


def save(db: Connection, event: Event, request_id: str) -> None:
    inserted = db.scalar(
        text("""
            INSERT INTO event_inbox (event_id, event_type) VALUES (:id, :kind)
            ON CONFLICT DO NOTHING RETURNING event_id
        """),
        dict(id=event.event_id, kind=event.event_type),
    )
    if not inserted:
        return

    common = dict(
        request=request_id,
        user=event.user_id,
        chat=event.chat_id,
        occurred=event.occurred_at,
    )
    if isinstance(event, Finished):
        finish = event.payload
        db.execute(
            text("""
                INSERT INTO usage_records (
                    request_id, user_id, chat_id, model_id, status,
                    input_tokens, output_tokens, provider_outcome, occurred_at
                )
                VALUES (
                    :request, :user, :chat, :model, :status,
                    :input, :output, :outcome, :occurred
                )
                ON CONFLICT DO NOTHING
            """),
            dict(
                **common,
                model=finish.model_id,
                status=finish.status,
                input=finish.usage.input_tokens,
                output=finish.usage.output_tokens,
                outcome=finish.provider_outcome,
            ),
        )
        # Событие подтверждает обработку, но ответ ещё нужно получить отдельно.
        db.execute(
            text("""
                UPDATE requests SET processing_state = :status
                WHERE request_id = :request AND processing_state = 'pending'
            """),
            dict(request=request_id, status=finish.status),
        )
    else:
        incident = event.payload
        db.execute(
            text("""
                INSERT INTO incidents (
                    event_id, request_id, user_id, chat_id, verdict,
                    entity_counts, policy_ids, occurred_at
                )
                VALUES (
                    :id, :request, :user, :chat, :verdict,
                    CAST(:counts AS jsonb), CAST(:policies AS jsonb), :occurred
                )
                ON CONFLICT DO NOTHING
            """),
            dict(
                **common,
                id=event.event_id,
                verdict=incident.verdict,
                counts=json.dumps(incident.entity_counts),
                policies=json.dumps(incident.policy_ids),
            ),
        )


def reject_event(db: Connection, stream_id: str, reason: str) -> None:
    # Не сохраняем исходный текст ошибочного события. В нём могут быть личные данные.
    db.execute(
        text("""
            INSERT INTO event_dlq (stream_id, error_code) VALUES (:id, :reason)
            ON CONFLICT DO NOTHING
        """),
        {"id": stream_id, "reason": reason},
    )


def store(db: Connection, stream_id: str, raw: bytes) -> bool:
    """Вернуть False, если событие нужно прочитать повторно."""
    try:
        event = parse_event(raw)
        if "\\u0000" in event.model_dump_json():
            raise ValueError
    except (ValidationError, ValueError):
        reject_event(db, stream_id, "INVALID_EVENT")
        return True

    row = db.execute(
        text("""
            SELECT request_id, user_id, chat_id
            FROM requests
            WHERE router_request_id = :server
        """),
        dict(server=event.request_id),
    ).one_or_none()
    if row is None:
        # Запрос мог ещё не появиться в локальной базе. Оставляем событие в очереди.
        return False

    if row.user_id != event.user_id or row.chat_id != event.chat_id:
        reject_event(db, stream_id, "WRONG_OWNER")
        return True

    save(db, event, row.request_id)
    return True


def consume(engine: Engine, cache: Redis, stream_id: str, raw: bytes) -> bool:
    with engine.begin() as db:
        if not store(db, stream_id, raw):
            return False
    # При падении после COMMIT повтор узнаётся по event_id.
    cache.xack(STREAM, GROUP, stream_id)
    with engine.begin() as db:
        db.execute(
            text("""
                INSERT INTO event_ack (stream_id, consumer_group) VALUES (:id, :group)
                ON CONFLICT DO NOTHING
            """),
            dict(id=stream_id, group=GROUP),
        )
    return True


def main() -> None:
    settings = EventSettings()
    engine = create_engine(
        str(settings.database_url), hide_parameters=True, pool_pre_ping=True
    )
    cache = Redis.from_url(
        str(settings.events_redis_url), socket_timeout=5, socket_connect_timeout=3
    )
    consumer = socket.gethostname()
    cursor = b"0-0"
    retry_at = 0.0
    delay = 1
    while True:
        streams: Any = cache.xreadgroup(
            GROUP, consumer, {STREAM: ">"}, count=50, block=1000
        )
        for _, entries in streams:
            for key, fields in entries:
                consume(engine, cache, key.decode(), fields.get(b"event", b""))

        # Подбираем сообщения, которые остались без подтверждения после сбоя.
        if time.monotonic() < retry_at:
            continue
        claimed: Any = cache.xautoclaim(
            STREAM, GROUP, consumer, 5000, start_id=cursor, count=50
        )
        cursor = claimed[0]
        postponed = False
        for key, fields in claimed[1]:
            if not consume(engine, cache, key.decode(), fields.get(b"event", b"")):
                postponed = True
        delay = min(delay * 2, 60) if postponed else 1
        retry_at = time.monotonic() + delay


if __name__ == "__main__":
    main()
