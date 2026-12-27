"""Доставка сохранённых запросов. Сетевые вызовы выполняются вне транзакций."""

import signal
from datetime import UTC, datetime
from threading import Event
from typing import Any

import httpx
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine, RowMapping
from sqlalchemy.exc import SQLAlchemyError

from app.access import Access, revision
from app.messages import append_message
from app.router_client import client, headers
from app.schemas import ErrorBody, Failed, Result
from app.settings import RouterSettings

adapter = TypeAdapter(Result)


def still_allowed(db: Connection, job: RowMapping) -> bool:
    # Между постановкой в очередь и первой отправкой доступ могли отозвать.
    revision(db)
    user_id = job["user_id"]
    chat_id = str(job["chat_id"])
    active = db.scalar(
        text("""
            SELECT u.active AND NOT u.must_change_password
            FROM users AS u
            JOIN chats AS c ON c.owner_id = u.id
            WHERE u.id = :user_id AND c.id = :chat_id AND c.deleted_at IS NULL
        """),
        {"user_id": user_id, "chat_id": job["chat_id"]},
    )
    if not active:
        return False

    access = Access(db, user_id)
    snapshot = job["snapshot"]
    if not access.can("chat.send", "chat", chat_id):
        return False
    if snapshot["attachments"] and not access.can("attachment.upload", "chat", chat_id):
        return False
    if snapshot["model_preference"]["mode"] == "auto" and not access.can("model.auto"):
        return False

    return all(
        access.can("model.use", "model", model_id)
        for model_id in snapshot["allowed_model_ids"]
    )


def failed(job: RowMapping, code: str) -> Failed:
    return Failed(
        request_id=job["request_id"],
        chat_id=str(job["chat_id"]),
        status="failed",
        error=ErrorBody(code=code, message="Не удалось обработать запрос"),
    )


def finish(db: Connection, job: RowMapping, outcome: Result | None) -> None:
    request_id = job["request_id"]
    chat_uuid = job["chat_id"]
    if outcome is not None:
        outcome.request_id = request_id
    model = outcome.model_id if outcome and outcome.status == "done" else None
    changed = db.execute(
        text("""
            UPDATE requests
            SET processing_state = coalesce(:status, processing_state),
                delivery_state = :delivery,
                result = CAST(:result AS jsonb),
                snapshot = NULL,
                terminal_at = now(),
                safe_error = :error,
                model_id = :model
            WHERE request_id = :request_id
              AND generation = :generation
              AND delivery_state = 'pending'
        """),
        dict(
            status=outcome.status if outcome else None,
            delivery="delivered" if outcome else "expired",
            result=outcome.model_dump_json() if outcome else None,
            model=model,
            error=outcome.error.code if isinstance(outcome, Failed) else None,
            request_id=request_id,
            generation=job["generation"],
        ),
    )
    # Если аренда уже перешла другому процессу, его поколение не даст записать ответ дважды.
    if changed.rowcount and outcome and outcome.status == "done":
        append_message(db, chat_uuid, request_id, "assistant", outcome.answer)


def claim(engine: Engine) -> RowMapping | None:
    """Берём один запрос на 30 секунд. Занятые другими процессами строки пропускаем."""
    query = text("""
        WITH candidate AS (
            SELECT request_id
            FROM requests
            WHERE delivery_state = 'pending' AND lease_until <= now()
            ORDER BY lease_until
            LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        UPDATE requests
        SET generation = generation + 1,
            lease_until = now() + interval '30 seconds'
        FROM candidate
        WHERE requests.request_id = candidate.request_id
        RETURNING requests.*
    """)
    with engine.begin() as db:
        job = db.execute(query).mappings().one_or_none()
        if job is None or job["first_sent_at"]:
            return job

        if not still_allowed(db, job):
            finish(db, job, failed(job, "MODEL_FORBIDDEN"))
            return None

        db.execute(
            text("UPDATE requests SET first_sent_at = now() WHERE request_id = :id"),
            {"id": job["request_id"]},
        )
        return job


def retry(db: Connection, job: RowMapping, accepted: bool) -> None:
    # Первый опрос после приёма запроса делаем быстро. Затем ждём до 10 секунд.
    if accepted and not job["accepted"]:
        delay = 0.25
    else:
        attempt = min(5, job["generation"] - 1)
        delay = min(10, 0.5 * 2**attempt)

    db.execute(
        text("""
            UPDATE requests
            SET accepted = :accepted, lease_until = now() + :delay * interval '1 second'
            WHERE request_id = :request_id
              AND generation = :generation
              AND delivery_state = 'pending'
        """),
        {
            "accepted": accepted,
            "delay": delay,
            "request_id": job["request_id"],
            "generation": job["generation"],
        },
    )


def parse_result(job: RowMapping, response: httpx.Response) -> Result:
    """Ответ принимается только для исходного чата, запроса и выбранной модели."""
    try:
        result = adapter.validate_json(response.content)
    except ValidationError:
        return failed(job, "INTERNAL_ERROR")

    if result.request_id != str(job["router_request_id"]) or result.chat_id != str(
        job["chat_id"]
    ):
        return failed(job, "INTERNAL_ERROR")
    if result.status == "failed":
        # Внешний текст ошибки может содержать фрагменты запроса.
        return failed(job, result.error.code)
    if result.status == "done":
        snapshot = job["snapshot"]
        preference = snapshot["model_preference"]
        if result.model_id not in snapshot["allowed_model_ids"] or "\0" in result.answer:
            return failed(job, "INTERNAL_ERROR")
        if preference["mode"] == "required" and result.model_id != preference["model_id"]:
            return failed(job, "MODEL_FORBIDDEN")
    return result


def exchange(http: httpx.Client, job: RowMapping) -> httpx.Response:
    auth = headers(job["user_id"])
    if job["accepted"]:
        return http.get(f"/v1/requests/{job['router_request_id']}", headers=auth)
    return http.post("/v1/requests", headers=auth, json=job["snapshot"])


def handle_response(
    db: Connection, job: RowMapping, response: httpx.Response, can_retry: bool
) -> None:
    status = response.status_code
    outcome: Result | None

    # После подтверждения Router разрешён только опрос. Повторный POST не нужен.
    if status == 410 or (job["accepted"] and status == 404):
        outcome = None
    elif status in {429, 503}:
        if can_retry:
            retry(db, job, job["accepted"])
            return
        outcome = failed(job, "TIMEOUT")
    elif status in {200, 202}:
        outcome = parse_result(job, response)
        if outcome.status == "pending":
            retry(db, job, accepted=True)
            return
    else:
        outcome = failed(job, "INTERNAL_ERROR")

    # Чат блокируем только на время записи результата и сообщения в историю.
    db.execute(
        text("SELECT id FROM chats WHERE id = :id FOR UPDATE"), {"id": job["chat_id"]}
    )
    finish(db, job, outcome)


def tick(engine: Engine, http: httpx.Client, settings: RouterSettings) -> bool:
    """Один шаг доставки. Сетевой вызов не удерживает блокировки PostgreSQL."""
    job = claim(engine)
    if job is None:
        return False

    started = job["first_sent_at"]
    age = (datetime.now(UTC) - started).total_seconds() if started else 0

    # Через сутки Router уже может считать повтор новой платной операцией.
    if age >= 86_400:
        with engine.begin() as db:
            finish(db, job, None)
        return True

    try:
        response = exchange(http, job)
    except httpx.HTTPError:
        with engine.begin() as db:
            retry(db, job, job["accepted"])
        return True

    can_retry = job["accepted"] or age < settings.router_submit_wait_seconds
    with engine.begin() as db:
        handle_response(db, job, response, can_retry)
    return True


def main() -> None:
    stop = Event()

    def halt(*_: Any) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, halt)
    signal.signal(signal.SIGINT, halt)
    settings = RouterSettings()
    engine = create_engine(
        str(settings.database_url),
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": 4},
    )
    with client(settings) as http:
        while not stop.is_set():
            try:
                if not tick(engine, http, settings):
                    stop.wait(0.3)
            except SQLAlchemyError:
                print(
                    '{"service":"lk","event":"delivery_error","code":"DATABASE"}',
                    flush=True,
                )
                stop.wait(2)
    engine.dispose()


if __name__ == "__main__":
    main()
