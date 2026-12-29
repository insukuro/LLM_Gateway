"""Доставка сохранённых запросов. Сетевые вызовы выполняются вне транзакций."""

import signal
from threading import Event
from time import monotonic
from typing import Any

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine, RowMapping
from sqlalchemy.exc import SQLAlchemyError

from app.core.safe_log import log, run_worker
from app.core.settings import RouterSettings
from app.domain.models import Failed, Result
from app.infrastructure.access import Access, revision
from app.infrastructure.messages import append_message
from app.infrastructure.router_client import client, exchange, failed, parse_result

# Позже Router может рассматривать повтор как новую платную операцию.
ROUTER_TTL_SECONDS = 24 * 60 * 60
# Router хранит готовый ответ 10 минут. О возрасте очереди предупреждаем заранее.
QUEUE_WARNING_SECONDS = 8 * 60


def still_allowed(db: Connection, job: RowMapping) -> bool:
    # Между постановкой в очередь и первой отправкой доступ могли отозвать.
    revision(db)
    user_id = job["user_id"]
    chat_id = str(job["chat_id"])
    active = db.scalar(
        text("""
            SELECT u.active AND NOT u.must_change_password
            FROM users AS u
            JOIN active_chats AS c ON c.owner_id = u.id
            WHERE u.id = :user_id AND c.id = :chat_id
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


def finish(db: Connection, job: RowMapping, outcome: Result | None) -> None:
    request_id = job["request_id"]
    chat_uuid = job["chat_id"]
    if outcome is not None:
        outcome.request_id = request_id
    model = outcome.model_id if outcome and outcome.status == "done" else None
    # Пока шёл HTTP-запрос, событие могло подтвердить итог. Сверяем его прямо
    # в UPDATE, чтобы ошибка доставки не перезаписала уже учтённую операцию.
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
              AND (processing_state = 'pending' OR processing_state = :status
                   OR :delivery = 'expired')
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
    if not changed.rowcount:
        # При расхождении запрашиваем итог через GET. Для устаревшей аренды
        # retry ничего не меняет благодаря проверке поколения.
        if outcome is not None:
            retry(db, job, accepted=True)
        return
    if outcome is None or isinstance(outcome, Failed):
        log(
            "delivery",
            request_id=job["router_request_id"],
            code="EXPIRED" if outcome is None else "FAILED",
        )
    elif outcome.status == "done":
        append_message(db, chat_uuid, request_id, "assistant", outcome.answer)


def check_queue_age(engine: Engine) -> None:
    """Смотрим и на занятые задания. Само предупреждение не меняет срок доставки."""
    query = text("""
        SELECT extract(epoch FROM now() - min(created_at))
        FROM requests WHERE delivery_state = 'pending'
    """)
    with engine.connect() as db:
        age = db.scalar(query)
    if age is not None and age >= QUEUE_WARNING_SECONDS:
        log("delivery", code="QUEUE_DELAY", age_seconds=int(age))


def claim(db: Connection) -> RowMapping | None:
    """Берём один запрос на 30 секунд. Занятые другими процессами строки пропускаем."""
    query = text("""
        WITH candidate AS (
            SELECT request_id
            FROM requests
            WHERE delivery_state = 'pending' AND lease_until <= now()
            -- Среди доступных заданий первым обслуживаем самое старое.
            ORDER BY created_at, request_id
            LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        UPDATE requests
        SET generation = generation + 1,
            lease_until = now() + interval '30 seconds'
        FROM candidate
        WHERE requests.request_id = candidate.request_id
        RETURNING requests.*,
            coalesce(extract(epoch FROM now() - first_sent_at), 0)::float AS age_seconds,
            EXISTS (
                SELECT FROM active_chats c WHERE c.id = requests.chat_id
            ) AS chat_active
    """)
    return db.execute(query).mappings().one_or_none()


def prepare_delivery(db: Connection, job: RowMapping, wait_seconds: int) -> bool:
    """Решаем, можно ли выходить в сеть. Сроки и аренду считаем по часам PostgreSQL."""
    if not job["chat_active"]:
        finish(db, job, None)
        return False

    # После явного отказа POST запрос точно не принят. При обрыве связи это неизвестно.
    if job["submit_rejected"] and job["age_seconds"] >= wait_seconds:
        finish(db, job, failed(job, "TIMEOUT"))
        return False
    if job["age_seconds"] >= ROUTER_TTL_SECONDS:
        finish(db, job, None)
        return False
    if job["accepted"]:
        return True

    first_attempt = job["first_sent_at"] is None
    if first_attempt and not still_allowed(db, job):
        finish(db, job, failed(job, "MODEL_FORBIDDEN"))
        return False

    # Фиксируем начало до POST. При сбое после отправки исход снова неизвестен.
    if first_attempt or job["submit_rejected"]:
        db.execute(
            text("""
            UPDATE requests
            SET first_sent_at = coalesce(first_sent_at, now()), submit_rejected = false
            WHERE request_id = :id
        """),
            {"id": job["request_id"]},
        )
    return True


def retry(
    db: Connection, job: RowMapping, *, accepted: bool = False, rejected: bool = False
) -> None:
    # Первый опрос после приёма запроса делаем быстро. Затем ждём до 10 секунд.
    if accepted and not job["accepted"]:
        delay = 0.25
    else:
        attempt = min(5, job["generation"] - 1)
        delay = min(10, 0.5 * 2**attempt)

    db.execute(
        text("""
            UPDATE requests
            SET accepted = accepted OR :accepted,
                submit_rejected = :rejected AND NOT accepted,
                lease_until = now() + :delay * interval '1 second'
            WHERE request_id = :request_id
              AND generation = :generation
              AND delivery_state = 'pending'
        """),
        {
            "accepted": accepted,
            "rejected": rejected,
            "delay": delay,
            "request_id": job["request_id"],
            "generation": job["generation"],
        },
    )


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
            retry(db, job, rejected=not job["accepted"])
            return
        outcome = failed(job, "TIMEOUT")
    elif status >= 500:
        # При ошибке шлюза неизвестно, дошёл ли запрос. Как при обрыве связи,
        # сохраняем UUID, а полученное событие переключит следующую попытку на GET.
        retry(db, job)
        return
    elif status in {200, 202}:
        outcome = parse_result(job, response)
        # После 2xx повторяем только GET, даже если JSON оборвался.
        if outcome is None:
            log("delivery", request_id=job["router_request_id"], code="RETRY")
        if outcome is None or outcome.status == "pending":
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
    wait_seconds = settings.router_submit_wait_seconds
    with engine.begin() as db:
        job = claim(db)
        if job is None:
            return False
        if not prepare_delivery(db, job, wait_seconds):
            return True

    sent_at = monotonic()
    try:
        response = exchange(http, job)
    except httpx.HTTPError:
        log("router", started=sent_at, request_id=job["router_request_id"], code="NETWORK")
        with engine.begin() as db:
            retry(db, job)
        return True

    log(
        "router",
        started=sent_at,
        request_id=job["router_request_id"],
        status=response.status_code,
    )
    age = job["age_seconds"] + (monotonic() - sent_at)
    can_retry = job["accepted"] or age < wait_seconds
    with engine.begin() as db:
        handle_response(db, job, response, can_retry)
    return True


def idle_delay(idle_seconds: float) -> float:
    """После недавней работы проверяем очередь чаще, в простое бережём соединения БД."""
    if idle_seconds < 1:
        return 0.05
    if idle_seconds < 5:
        return 0.15
    return 0.3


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
        last_job = monotonic()
        next_check = 0.0
        while not stop.is_set():
            try:
                if monotonic() >= next_check:
                    check_queue_age(engine)
                    next_check = monotonic() + 60
                if tick(engine, http, settings):
                    last_job = monotonic()
                else:
                    # Ждём только при пустой выборке. Аренда задания задаёт срок повтора.
                    stop.wait(idle_delay(monotonic() - last_job))
            except SQLAlchemyError:
                log("delivery", code="DATABASE")
                stop.wait(2)
    engine.dispose()


if __name__ == "__main__":
    run_worker(main)
