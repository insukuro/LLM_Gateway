"""Доставка в Router, повторные запросы и учёт событий."""

import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID, uuid5

import httpx
import pytest
from app.maintenance import cleanup, reset_demo
from app.router_client import exchange
from app.safe_log import log
from app.workers import events
from app.workers.delivery import idle_delay
from sqlalchemy import text
from sqlalchemy.engine import RowMapping

from .helpers import (
    ADMIN,
    CHATS,
    RESULT,
    STAND,
    client,
    login,
    mock_router,
    run_delivery_step,
)


def test_idle_delay() -> None:
    assert idle_delay(0) == idle_delay(0.99) == 0.05
    assert idle_delay(1) == idle_delay(4.99) == 0.15
    assert idle_delay(5) == idle_delay(3600) == 0.3


def test_delivery(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock_router(app)
        login(c, name, old)
        cid = c.post(CHATS, json=dict(title="Test")).json()["chat_id"]
        url = CHATS + "/" + cid
        send = url + "/requests"
        data = dict(request_id="first", text="lost")
        assert c.post(send, json={**data, "user_id": "bad"}).status_code == 422
        assert c.post(send, json={**data, "text": "я" * 32769}).status_code == 413

        def submit(i: int) -> int:
            return c.post(send, json=data).status_code

        with ThreadPoolExecutor(10) as pool:
            codes = list(pool.map(submit, range(10)))
        assert sorted(codes) == [200] * 9 + [202]
        assert c.post(send, json={**data, "text": "another"}).status_code == 409
        assert c.delete(url).status_code == 409
        for _ in range(3):
            run_delivery_step(app)
        assert len(sent) == 2 and sent[0] == sent[1] and sent[0]["request_id"] != "first"
        assert c.get(RESULT + "first").json()["answer"] == "Ответ"
        assert len(c.get(url + "/messages").json()["items"]) == 2
        assert c.post(send, json=dict(request_id="next", text="expired")).status_code == 202
        run_delivery_step(app)
        run_delivery_step(app)
        assert len(sent[-1]["context"]) == 2
        assert c.get(RESULT + "next").status_code == 410
        assert c.delete(url).status_code == 204
        assert c.get(RESULT + "first").status_code == 404
        with engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM messages")) == 0
            assert (
                db.scalar(
                    text(
                        "SELECT count(*) FROM requests WHERE snapshot IS NOT NULL OR result IS NOT NULL"
                    )
                )
                == 0
            )


def test_expired_delivery(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock_router(app)
        login(c, name, old)
        cid = c.post(CHATS, json={"title": "T"}).json()["chat_id"]
        url = CHATS + "/" + cid + "/requests"

        def send(i: int) -> int:
            return c.post(url, json=dict(request_id=str(i), text="a" * 65536)).status_code

        with ThreadPoolExecutor(5) as pool:
            assert sorted(pool.map(send, range(5))) == [202, 409, 409, 409, 409]
        with engine.begin() as db:
            rid = db.scalar(
                text(
                    "UPDATE requests SET first_sent_at=now()-interval '25 hours' RETURNING request_id"
                )
            )
        run_delivery_step(app)
        assert not sent
        assert c.get(RESULT + rid).status_code == 410


@pytest.mark.parametrize("status", [429, 503])
def test_submit_deadline(stand: STAND, status: int) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        mock_router(app)
        login(c, name, old)
        chat = c.post(CHATS, json={"title": "timeout"}).json()["chat_id"]
        url = CHATS + "/" + chat + "/requests"
        assert c.post(url, json=dict(request_id="busy", text="test")).status_code == 202
        calls = []

        def busy(request: httpx.Request) -> httpx.Response:
            calls.append(request.method)
            return httpx.Response(status)

        app.state.http.close()
        app.state.http = httpx.Client(
            transport=httpx.MockTransport(busy), base_url="https://router"
        )
        run_delivery_step(app)
        with engine.begin() as db:
            db.execute(text("UPDATE requests SET first_sent_at=now()-interval '2 hours'"))
        run_delivery_step(app)
        assert calls == ["POST"]
        assert c.get(RESULT + "busy").json()["error"]["code"] == "TIMEOUT"


def finished_event(server: UUID, chat: str, uid: str) -> dict[str, object]:
    return dict(
        schema_version="2.0.0",
        producer="router",
        occurred_at=datetime.now(UTC).isoformat(),
        request_id=str(server),
        chat_id=chat,
        user_id=uid,
        event_id=str(uuid5(server, "finished")),
        event_type="request.finished",
        payload=dict(
            status="done",
            provider_outcome="accepted",
            model_id="demo",
            usage=dict(input_tokens=2, output_tokens=None),
        ),
    )


@pytest.mark.parametrize(
    ("early_event", "reply_status", "message", "expected"),
    [
        (True, 200, "ok", "delivered"),
        (False, 200, "expired", "expired"),
        (True, 500, "ok", "delivered"),
        (False, 502, "ok", "delivered"),
        (True, 422, "ok", "delivered"),
    ],
)
def test_finished_with_broken_response(
    stand: STAND,
    monkeypatch: pytest.MonkeyPatch,
    early_event: bool,
    reply_status: int,
    message: str,
    expected: str,
) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock_router(app)
        uid = login(c, name, old)
        chat = c.post(CHATS, json={"title": "delivery"}).json()["chat_id"]
        url = CHATS + "/" + chat
        body = dict(request_id="first", text=message)
        assert c.post(url + "/requests", json=body).status_code == 202

        def store_event() -> None:
            event = finished_event(UUID(sent[0]["request_id"]), chat, uid)
            with engine.begin() as db:
                assert events.store(db, "1-0", json.dumps(event).encode())

        # Router принял POST, но до ЛК дошёл повреждённый ответ или ошибка прокси.
        def broken_post(http: httpx.Client, job: RowMapping) -> httpx.Response:
            exchange(http, job)
            if early_event:
                store_event()
            return httpx.Response(reply_status, content=b"{")

        with monkeypatch.context() as patch:
            patch.setattr("app.workers.delivery.exchange", broken_post)
            run_delivery_step(app)
        if not early_event:
            store_event()

        assert c.get(RESULT + "first").json()["status"] == "pending"
        run_delivery_step(app)
        assert len(sent) == 1
        with engine.connect() as db:
            query = text("""
                SELECT processing_state, delivery_state, u.status, safe_error
                FROM requests JOIN usage_records u USING (request_id)
            """)
            row = db.execute(query).one()
        assert tuple(row) == ("done", expected, "done", None)

        result = c.get(RESULT + "first")
        history = c.get(url + "/messages").json()["items"]
        if expected == "delivered":
            assert result.json()["answer"] == "Ответ"
            assert [m["role"] for m in history] == ["user", "assistant"]
        else:
            assert result.status_code == 410
            assert [m["role"] for m in history] == ["user"]


def test_finished_before_post_response(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock_router(app)
        uid = login(c, name, old)
        chat = c.post(CHATS, json={"title": "lost"}).json()["chat_id"]
        url = CHATS + "/" + chat + "/requests"
        assert c.post(url, json=dict(request_id="lost", text="lost")).status_code == 202
        run_delivery_step(app)
        server = UUID(sent[0]["request_id"])
        event = finished_event(server, chat, uid)
        with engine.begin() as db:
            assert events.store(db, "1-0", json.dumps(event).encode())
        run_delivery_step(app)
        assert len(sent) == 1
        assert c.get(RESULT + "lost").json()["status"] == "done"
        summary = c.get(
            ADMIN + "/usage", params={"group_by": "chat", "chat_id": chat}
        ).json()["items"][0]["summary"]
        assert summary == dict(
            requests=1,
            input_tokens_known=2,
            output_tokens_known=0,
            unknown_usage_requests=1,
            alerts=0,
        )


def test_router_error_is_private(stand: STAND, capsys: pytest.CaptureFixture[str]) -> None:
    app, engine, name, old = stand
    secret = "private-provider-message"
    with client(app) as c:
        mock_router(app)
        login(c, name, old)
        chat = c.post(CHATS, json={"title": "provider"}).json()["chat_id"]
        url = CHATS + "/" + chat + "/requests"
        assert c.post(url, json=dict(request_id="provider", text="test")).status_code == 202

        def rejected(request: httpx.Request) -> httpx.Response:
            command = json.loads(request.content)
            return httpx.Response(
                200,
                json=dict(
                    status="failed",
                    request_id=command["request_id"],
                    chat_id=chat,
                    error=dict(code=secret, message=secret),
                ),
            )

        app.state.http.close()
        app.state.http = httpx.Client(
            transport=httpx.MockTransport(rejected), base_url="https://router"
        )
        run_delivery_step(app)
        result = c.get(RESULT + "provider")
        assert result.json()["error"]["code"] == "INTERNAL_ERROR"
        assert secret not in result.text
        with engine.connect() as db:
            assert db.scalar(text("SELECT safe_error FROM requests")) == "INTERNAL_ERROR"
    assert secret not in capsys.readouterr().out


def test_key_rotation_and_logs(stand: STAND, capsys: pytest.CaptureFixture[str]) -> None:
    app, engine, name, old = stand
    settings = app.state.settings
    with client(app) as c:
        mock_router(app)
        login(c, name, old)
        url = (
            CHATS
            + "/"
            + c.post(CHATS, json={"title": "secret-title"}).json()["chat_id"]
            + "/requests"
        )
        body = {"request_id": "secret-id", "text": "secret-text"}
        assert c.post(url, json=body).status_code == 202
        settings.payload_hmac_previous_keys = {1: settings.payload_hmac_key}
        settings.payload_hmac_version = 2
        settings.payload_hmac_key = secrets.token_urlsafe()
        assert c.post(url, json=body).status_code == 200
        assert c.post(url, json={**body, "text": "other"}).status_code == 409
        settings.payload_hmac_previous_keys = {}
        assert c.post(url, json=body).status_code == 503
        run_delivery_step(app)
        run_delivery_step(app)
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
    for row in records:
        assert row.keys() <= {
            "service",
            "event",
            "duration_ms",
            "request_id",
            "status",
            "code",
        }


def test_event_reports_and_retention(stand: STAND, monkeypatch: pytest.MonkeyPatch) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        mock_router(app)
        uid = login(c, name, old)
        cid = c.post(CHATS, json={"title": "Test"}).json()["chat_id"]
        url = CHATS + "/" + cid
        assert (
            c.post(
                url + "/requests", json=dict(request_id="first", text="private")
            ).status_code
            == 202
        )
        with engine.connect() as db:
            server = db.scalar(text("SELECT router_request_id FROM requests"))
        # Событие приходит после отправки, пока браузер ещё ждёт ответ.
        run_delivery_step(app)
        envelope = dict(
            schema_version="2.0.0",
            producer="router",
            occurred_at=datetime.now(UTC).isoformat(),
            request_id=str(server),
            chat_id=cid,
            user_id=uid,
        )
        incident = dict(
            **envelope,
            event_id=str(uuid5(server, "incident")),
            event_type="security.incident",
            payload=dict(
                verdict="mask",
                entity_counts={"name": 1},
                policy_ids=["P1"],
                blocked_entity_types=[],
            ),
        )
        finished = dict(
            **envelope,
            event_id=str(uuid5(server, "finished")),
            event_type="request.finished",
            payload=dict(
                status="failed",
                provider_outcome="unknown",
                model_id=None,
                usage=dict(input_tokens=None, output_tokens=None),
            ),
        )
        malformed = {**incident, "payload": {**incident["payload"], "policy_ids": [""]}}
        conflict = {**finished, "event_id": str(uuid5(server, "second-finish"))}
        stream = "test:" + name
        monkeypatch.setattr(events, "STREAM", stream)
        cache = app.state.cache
        cache.xgroup_create(stream, events.GROUP, id="0", mkstream=True)
        try:
            for entry in [
                {"bad": "private"},
                malformed,
                incident,
                finished,
                conflict,
                finished,
            ]:
                cache.xadd(stream, {"event": json.dumps(entry)})
            batch = cache.xreadgroup(events.GROUP, "test", {stream: ">"})[0][1]
            # Имитируем остановку после COMMIT перед XACK. Следующая доставка повторит запись.
            key, fields = batch[-1]
            with app.state.engine.begin() as db:
                assert events.store(db, key, fields["event"].encode())
            assert cache.xpending(stream, events.GROUP)["pending"] == len(batch)
            for key, fields in batch:
                assert events.consume(
                    app.state.engine, cache, key, fields["event"].encode()
                )
            assert cache.xpending(stream, events.GROUP)["pending"] == 0
        finally:
            cache.delete(stream)
        with engine.connect() as db:
            assert sorted(db.scalars(text("SELECT error_code FROM event_dlq"))) == [
                "DUPLICATE_RESULT",
                "INVALID_EVENT",
                "INVALID_EVENT",
            ]
            assert db.scalar(text("SELECT count(*) FROM usage_records")) == 1
            assert db.scalar(text("SELECT count(*) FROM event_inbox")) == 2
        report = c.get(ADMIN + "/usage", params={"chat_id": cid, "group_by": "user"})
        assert report.status_code == 200
        assert report.json()["items"] == [
            dict(
                group_id=uid,
                summary=dict(
                    requests=1,
                    input_tokens_known=0,
                    output_tokens_known=0,
                    unknown_usage_requests=1,
                    alerts=1,
                ),
            )
        ]
        assert c.get(ADMIN + "/usage").json()["items"][0]["summary"]["requests"] == 1
        assert c.get(ADMIN + "/alerts").json()["items"][0]["request_id"] == "first"
        # Заглушка на GET отдаёт done, хотя событие сообщило failed.
        # Не сохраняем противоречащий ответ в истории и ждём до истечения срока.
        run_delivery_step(app)
        assert c.get(RESULT + "first").json()["status"] == "pending"
        with engine.begin() as db:
            assert db.scalar(text("SELECT processing_state FROM requests")) == "failed"
            assert db.scalar(text("SELECT count(*) FROM messages")) == 1
            db.execute(text("UPDATE requests SET first_sent_at=now()-interval '25 hours'"))
        run_delivery_step(app)
        assert c.get(RESULT + "first").status_code == 410
        with engine.begin() as db:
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
        with app.state.engine.begin() as db:
            cleanup(db)
            assert not db.scalar(
                text(
                    "SELECT count(*) FROM audit_log WHERE occurred_at < now() - interval '90 days'"
                )
            )
            for table in (
                "usage_records",
                "incidents",
                "messages",
                "event_dlq",
            ):
                assert not db.scalar(text(f"SELECT count(*) FROM {table}"))
