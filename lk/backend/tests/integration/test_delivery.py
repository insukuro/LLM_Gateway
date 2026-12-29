"""Доставка в Router, повторные запросы и учёт событий."""

import json
import secrets
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid5

import httpx
import pytest
from app.api.v1.schemas import ErrorEnvelope
from app.core.safe_log import log
from app.domain.models import Done, ErrorBody, Failed, Pending, Usage
from app.workers import delivery, events
from app.workers.maintenance import cleanup, reset_demo
from sqlalchemy import text
from stubs.router import Snapshot, make_events, make_operation

from .helpers import (
    ADMIN,
    CHATS,
    RESULT,
    STAND,
    Session,
    client,
    create_chat,
    login,
    mock_router,
    run_delivery,
)


def test_delivery(session: Session) -> None:
    c = session.client
    sent = mock_router(session.app)
    cid = create_chat(c)
    url = CHATS + "/" + cid
    send = url + "/requests"
    data = dict(request_id="first", text="lost")
    assert c.post(send, json={**data, "user_id": "bad"}).status_code == 422
    assert c.post(send, json={**data, "text": "я" * 32769}).status_code == 413

    def submit(_: int) -> int:
        response = c.post(send, json=data)
        Pending.model_validate(response.json())
        return response.status_code

    # До первого шага доставки все ответы должны иметь статус pending.
    with ThreadPoolExecutor(10) as pool:
        assert sorted(pool.map(submit, range(10))) == [200] * 9 + [202]

    def check_conflict() -> None:
        conflict = c.post(send, json={**data, "text": "another"})
        assert conflict.status_code == 409
        ErrorEnvelope.model_validate(conflict.json())

    # Менять текст при том же ID нельзя ни до доставки, ни после неё.
    check_conflict()
    assert c.delete(url).status_code == 409
    run_delivery(session.app, steps=3)
    assert len(sent) == 2 and sent[0] == sent[1]
    repeated = c.post(send, json=data)
    assert repeated.status_code == 200
    assert Done.model_validate(repeated.json()).answer == "Ответ локальной заглушки"
    assert repeated.json() == c.get(RESULT + "first").json()
    check_conflict()
    assert len(c.get(url + "/messages").json()["items"]) == 2

    assert c.post(send, json=dict(request_id="next", text="expired")).status_code == 202
    run_delivery(session.app, steps=2)
    assert len(sent[-1].context) == 2
    assert c.get(RESULT + "next").status_code == 410
    assert c.delete(url).status_code == 204
    assert c.get(RESULT + "first").status_code == 404
    with session.engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM messages")) == 0
        remaining = text(
            "SELECT count(*) FROM requests WHERE snapshot IS NOT NULL OR result IS NOT NULL"
        )
        assert db.scalar(remaining) == 0


def test_queue_priority_and_warning(
    session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    c = session.client
    sent = mock_router(session.app)
    for name in ("fresh", "old", "busy"):
        url = f"{CHATS}/{create_chat(c)}/requests"
        assert c.post(url, json=dict(request_id=name, text=name)).status_code == 202
    delivery.check_queue_age(session.engine)
    assert "QUEUE_DELAY" not in capsys.readouterr().out

    # Самое старое задание уже обрабатывается. Для двух доступных заданий
    # порядок создания противоположен порядку истечения аренды.
    with session.engine.begin() as db:
        older = text("""
            UPDATE requests SET created_at = now() - interval '2 minutes'
            WHERE request_id = 'old'
        """)
        db.execute(older)
        busy = text("""
            UPDATE requests
            SET created_at = now() - interval '8 minutes',
                lease_until = now() + interval '30 seconds'
            WHERE request_id = 'busy'
        """)
        db.execute(busy)
    delivery.check_queue_age(session.engine)
    warning = json.loads(capsys.readouterr().out)
    assert warning["code"] == "QUEUE_DELAY"
    assert 480 <= warning["age_seconds"] < 600
    delivery.tick(session.engine, session.app.state.http, session.app.state.settings)
    assert [job.text for job in sent] == ["old"]


def test_expired_delivery(session: Session) -> None:
    c = session.client
    sent = mock_router(session.app)
    url = f"{CHATS}/{create_chat(c)}/requests"

    def send(i: int) -> int:
        return c.post(url, json=dict(request_id=str(i), text="a" * 65536)).status_code

    with ThreadPoolExecutor(5) as pool:
        assert sorted(pool.map(send, range(5))) == [202, 409, 409, 409, 409]
    with session.engine.begin() as db:
        rid = db.scalar(
            text(
                "UPDATE requests SET first_sent_at=now()-interval '25 hours' RETURNING request_id"
            )
        )
    run_delivery(session.app)
    assert not sent
    assert c.get(RESULT + rid).status_code == 410


@pytest.mark.parametrize("status", [429, 503])
def test_submit_deadline(session: Session, status: int) -> None:
    c = session.client
    sent = mock_router(session.app, lambda body: httpx.Response(status))
    url = f"{CHATS}/{create_chat(c)}/requests"
    assert c.post(url, json=dict(request_id="busy", text="test")).status_code == 202
    run_delivery(session.app)
    with session.engine.begin() as db:
        db.execute(text("UPDATE requests SET first_sent_at=now()-interval '2 hours'"))
    run_delivery(session.app)
    assert len(sent) == 1
    assert c.get(RESULT + "busy").json()["error"]["code"] == "TIMEOUT"


def finished_event(body: Snapshot, uid: str, output_tokens: int | None = None) -> bytes:
    operation = make_operation(body, "demo")
    assert isinstance(operation.result, Done)
    # При потере ответа Router может знать только число входных токенов.
    operation.result.usage = Usage(input_tokens=2, output_tokens=output_tokens)
    [event] = make_events(body, uid, "demo", operation)
    return event.encode()


@pytest.mark.parametrize(
    ("early", "status", "expired"),
    [
        pytest.param(True, 200, False, id="event-before-invalid-json"),
        pytest.param(False, 200, True, id="expired-after-invalid-json"),
        pytest.param(True, 500, False, id="event-before-500"),
        pytest.param(False, 502, False, id="event-after-502"),
        pytest.param(True, 422, False, id="event-before-422"),
        pytest.param(False, None, False, id="event-after-timeout"),
    ],
)
def test_finished_with_broken_response(
    session: Session, early: bool, status: int | None, expired: bool
) -> None:
    c = session.client
    chat = create_chat(c)
    url = f"{CHATS}/{chat}"

    def store_event(job: Snapshot) -> None:
        with session.engine.begin() as db:
            assert events.store(db, "1-0", finished_event(job, session.user_id))

    # Router принял команду. Событие может обогнать HTTP-ответ или прийти после сбоя.
    def broken_post(job: Snapshot) -> httpx.Response:
        if early:
            store_event(job)
        if status is None:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(status, content=b"{")

    sent = mock_router(session.app, broken_post)
    body = dict(request_id="first", text="expired" if expired else "ok")
    assert c.post(url + "/requests", json=body).status_code == 202
    run_delivery(session.app)
    if not early:
        store_event(sent[0])

    assert c.get(RESULT + "first").json()["status"] == "pending"
    run_delivery(session.app)
    assert len(sent) == 1
    states = text("""
        SELECT processing_state, delivery_state, u.status, safe_error
        FROM requests JOIN usage_records u USING (request_id)
    """)
    with session.engine.connect() as db:
        delivery = "expired" if expired else "delivered"
        assert db.execute(states).one() == ("done", delivery, "done", None)

    result = c.get(RESULT + "first")
    history = c.get(url + "/messages").json()["items"]
    if expired:
        assert result.status_code == 410
        assert [m["role"] for m in history] == ["user"]
    else:
        assert Done.model_validate(result.json()).answer == "Ответ локальной заглушки"
        assert [m["role"] for m in history] == ["user", "assistant"]

    filters = {"group_by": "chat", "chat_id": chat}
    report = c.get(ADMIN + "/usage", params=filters).json()["items"]
    assert report[0]["summary"] == dict(
        requests=1,
        input_tokens_known=2,
        output_tokens_known=0,
        unknown_usage_requests=1,
        alerts=0,
    )


def test_router_error_is_private(
    session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "private-provider-message"

    def rejected(job: Snapshot) -> httpx.Response:
        result = make_operation(job, "demo-mask-error").result
        assert isinstance(result, Failed)
        result.error = ErrorBody(code=secret, message=secret)
        return httpx.Response(200, json=result.model_dump(mode="json"))

    c = session.client
    mock_router(session.app, rejected)
    url = f"{CHATS}/{create_chat(c)}/requests"
    assert c.post(url, json=dict(request_id="provider", text="test")).status_code == 202
    run_delivery(session.app)
    result = c.get(RESULT + "provider")
    assert result.json()["error"]["code"] == "INTERNAL_ERROR"
    assert secret not in result.text
    with session.engine.connect() as db:
        assert db.scalar(text("SELECT safe_error FROM requests")) == "INTERNAL_ERROR"
    assert secret not in capsys.readouterr().out


def test_key_rotation_and_logs(stand: STAND, capsys: pytest.CaptureFixture[str]) -> None:
    app, engine, name, old = stand
    settings = app.state.settings
    with client(app) as c:
        mock_router(app)
        login(c, name, old)
        url = CHATS + "/" + create_chat(c, "secret-title") + "/requests"
        body = {"request_id": "secret-id", "text": "secret-text"}
        assert c.post(url, json=body).status_code == 202
        settings.payload_hmac_previous_keys = {1: settings.payload_hmac_key}
        settings.payload_hmac_version = 2
        settings.payload_hmac_key = secrets.token_urlsafe()
        assert c.post(url, json=body).status_code == 200
        assert c.post(url, json={**body, "text": "other"}).status_code == 409
        settings.payload_hmac_previous_keys = {}
        assert c.post(url, json=body).status_code == 503
        run_delivery(app, steps=2)
        assert c.post(url, json={**body, "request_id": "next"}).status_code == 202
        with engine.connect() as db:
            assert db.scalars(
                text("SELECT payload_hmac_version FROM requests ORDER BY created_at")
            ).all() == [1, 2]
    log("secret-title", code="secret-id")
    log("events", code="secret-text")
    output = capsys.readouterr().out
    for secret in (
        old,
        name,
        "secret-",
        settings.payload_hmac_key,
        c.headers["X-CSRF-Token"],
    ):
        assert secret not in output
    records = [json.loads(line) for line in output.splitlines()]
    assert {"http", "router", "catalog"} <= {row["event"] for row in records}
    allowed = {"service", "event", "duration_ms", "request_id", "status", "code"}
    for row in records:
        assert row.keys() <= allowed


@pytest.fixture
def stream(session: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """У каждого теста свой поток Redis и своя группа потребителей."""
    name = "test:" + session.user_id
    monkeypatch.setattr(events, "STREAM", name)
    cache = session.app.state.cache
    cache.xgroup_create(name, events.GROUP, id="0", mkstream=True)
    try:
        yield name
    finally:
        cache.delete(name)


def start_request(session: Session) -> Snapshot:
    """Отправляем запрос и оставляем его в ожидании результата."""
    sent = mock_router(session.app)
    url = f"{CHATS}/{create_chat(session.client)}/requests"
    data = dict(request_id="first", text="private")
    assert session.client.post(url, json=data).status_code == 202
    run_delivery(session.app)
    return sent[0]


@pytest.mark.parametrize("after_ack", [False, True])
def test_recover_event_ack(
    session: Session, stream: str, monkeypatch: pytest.MonkeyPatch, after_ack: bool
) -> None:
    job = start_request(session)
    raw = finished_event(job, session.user_id, output_tokens=1)
    cache = session.app.state.cache
    key = cache.xadd(stream, {"event": raw})
    cache.xreadgroup(events.GROUP, "test", {stream: ">"})
    xack = cache.xack

    def interrupted(stream: str, group: str, key: str) -> None:
        # Сбой возможен до отправки команды или после её выполнения в Redis.
        if after_ack:
            assert xack(stream, group, key) == 1
        raise ConnectionError

    with monkeypatch.context() as patch:
        patch.setattr(cache, "xack", interrupted)
        with pytest.raises(ConnectionError):
            events.consume(session.app.state.engine, cache, key, raw)
    assert cache.xpending(stream, events.GROUP)["pending"] == int(not after_ack)
    with session.engine.connect() as db:
        assert db.scalar(text("SELECT stream_id FROM pending_event_ack")) == key
        assert db.scalar(text("SELECT count(*) FROM event_ack")) == 0

    # Восстановление не зависит от повторной доставки самого события.
    events.recover_acks(session.app.state.engine, cache)
    events.recover_acks(session.app.state.engine, cache)
    assert cache.xpending(stream, events.GROUP)["pending"] == 0
    with session.engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM pending_event_ack")) == 0
        assert db.scalar(text("SELECT stream_id FROM event_ack")) == key
        assert db.scalar(text("SELECT count(*) FROM usage_records")) == 1


def test_event_reports_and_retention(session: Session, stream: str) -> None:
    c = session.client
    body = start_request(session)
    uid, cid = session.user_id, body.chat_id
    model = "demo-mask-error"
    operation = make_operation(body, model)
    incident, finished = map(json.loads, make_events(body, uid, model, operation))
    finished["payload"]["model_id"] = None

    # Повтор того же события допустим, другой итог для того же запроса попадёт в DLQ.
    malformed = {**incident, "payload": {**incident["payload"], "policy_ids": [""]}}
    conflict = {**finished, "event_id": str(uuid5(body.request_id, "second-finish"))}
    cache = session.app.state.cache
    batch_data = [{"bad": "private"}, malformed, incident, finished, conflict, finished]
    for entry in batch_data:
        cache.xadd(stream, {"event": json.dumps(entry)})
    batch = cache.xreadgroup(events.GROUP, "test", {stream: ">"})[0][1]
    # Имитируем остановку после COMMIT перед XACK. Следующая доставка повторит запись.
    key, fields = batch[-1]
    with session.app.state.engine.begin() as db:
        assert events.store(db, key, fields["event"].encode())
    assert cache.xpending(stream, events.GROUP)["pending"] == len(batch)
    for key, fields in batch:
        assert events.consume(
            session.app.state.engine, cache, key, fields["event"].encode()
        )
    assert cache.xpending(stream, events.GROUP)["pending"] == 0

    with session.engine.connect() as db:
        assert sorted(db.scalars(text("SELECT error_code FROM event_dlq"))) == [
            "DUPLICATE_RESULT",
            "INVALID_EVENT",
            "INVALID_EVENT",
        ]
        assert db.scalar(text("SELECT count(*) FROM usage_records")) == 1
        assert db.scalar(text("SELECT count(*) FROM event_inbox")) == 2
    report = c.get(ADMIN + "/usage", params={"chat_id": cid, "group_by": "user"})
    summary = dict(
        requests=1,
        input_tokens_known=0,
        output_tokens_known=0,
        unknown_usage_requests=1,
        alerts=1,
    )
    assert report.json()["items"] == [dict(group_id=uid, summary=summary)]
    assert c.get(ADMIN + "/usage").json()["items"][0]["summary"]["requests"] == 1
    assert c.get(ADMIN + "/alerts").json()["items"][0]["request_id"] == "first"
    # Заглушка на GET отдаёт done, хотя событие сообщило failed.
    # Не сохраняем противоречащий ответ в истории и ждём до истечения срока.
    run_delivery(session.app)
    assert c.get(RESULT + "first").json()["status"] == "pending"
    with session.engine.begin() as db:
        assert db.scalar(text("SELECT processing_state FROM requests")) == "failed"
        assert db.scalar(text("SELECT count(*) FROM messages")) == 1
        db.execute(text("UPDATE requests SET first_sent_at=now()-interval '25 hours'"))
    run_delivery(session.app)
    assert c.get(RESULT + "first").status_code == 410
    with session.engine.begin() as db:
        reset_demo(db, UUID(uid), UUID(uid))
        for table in ("usage_records", "incidents", "audit_log"):
            db.execute(text(f"UPDATE {table} SET occurred_at=now()-interval '91 days'"))
        db.execute(text("UPDATE event_dlq SET received_at=now()-interval '8 days'"))
        db.execute(text("UPDATE chats SET created_at=now()-interval '31 days'"))
    # Между истечением срока и фоновой очисткой данные уже скрыты.
    assert not c.get(ADMIN + "/alerts").json()["items"]
    assert not c.get(ADMIN + "/usage?group_by=chat").json()["items"]
    actions = {row["action"] for row in c.get(ADMIN + "/audit").json()["items"]}
    assert actions == {"alerts", "usage"}
    with session.app.state.engine.begin() as db:
        cleanup(db)
        assert not db.scalar(
            text(
                "SELECT count(*) FROM audit_log WHERE occurred_at < now() - interval '90 days'"
            )
        )
        for table in ("usage_records", "incidents", "messages", "event_dlq"):
            assert not db.scalar(text(f"SELECT count(*) FROM {table}"))
