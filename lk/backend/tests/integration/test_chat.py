import json
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4, uuid5

import httpx
import pytest
from app.maintenance import cleanup, recover_owner, reset_demo, set_history_access
from app.workers import events
from app.workers.delivery import tick
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

ORIGIN = "https://localhost"
BASE = "/api/v1"
ADMIN = BASE + "/admin"
AUTH = BASE + "/auth"
CHATS = BASE + "/chats"
ROLES = ADMIN + "/roles"
USERS = ADMIN + "/users"
RESULT = BASE + "/requests/"
STAND = tuple[FastAPI, Engine, str, str]


def login(c: TestClient, name: str, old: str) -> str:
    data = {"username": name, "password": old}
    first = c.post(AUTH + "/login", json=data)
    assert first.status_code == 200
    c.headers["X-CSRF-Token"] = c.get(AUTH + "/csrf").json()["csrf_token"]
    data["password"] = secrets.token_urlsafe()
    assert (
        c.post(
            AUTH + "/password", json=dict(old_password=old, new_password=data["password"])
        ).status_code
        == 204
    )
    assert c.post(AUTH + "/login", json=data).status_code == 200
    c.headers["X-CSRF-Token"] = c.get(AUTH + "/csrf").json()["csrf_token"]
    return str(first.json()["user_id"])


def client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url=ORIGIN, headers={"origin": ORIGIN})


def mock(app: FastAPI) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    def router(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={
                    "models": [
                        dict(
                            model_id="demo",
                            provider_id="stub",
                            display_name="Demo",
                            available=True,
                            context_window=None,
                            max_output_tokens=None,
                        )
                    ]
                },
            )
        if req.method == "POST":
            body = json.loads(req.content)
            sent.append(body)
            if body["text"] == "lost" and len(sent) == 1:
                raise httpx.ReadTimeout("timeout")
            return httpx.Response(
                202,
                json=dict(
                    request_id=body["request_id"], chat_id=body["chat_id"], status="pending"
                ),
            )
        job = next(j for j in sent if j["request_id"] == req.url.path.split("/")[-1])
        if job["text"] == "blocked":
            return httpx.Response(
                200,
                json=dict(
                    request_id=job["request_id"],
                    chat_id=job["chat_id"],
                    status="blocked",
                    reason_code="DLP_POLICY",
                ),
            )
        if job["text"] == "expired":
            return httpx.Response(410)
        return httpx.Response(
            200,
            json=dict(
                request_id=job["request_id"],
                chat_id=job["chat_id"],
                status="done",
                model_id="demo",
                answer="Ответ",
                usage=dict(input_tokens=2, output_tokens=1),
            ),
        )

    app.state.http.close()
    app.state.http = httpx.Client(
        transport=httpx.MockTransport(router), base_url="https://router"
    )
    return sent


def step(app: FastAPI) -> None:
    with app.state.engine.begin() as db:
        db.execute(
            text("UPDATE requests SET lease_until=now() WHERE delivery_state='pending'")
        )
    tick(app.state.engine, app.state.http, app.state.settings)


def test_access_and_revocation(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock(app)
        uid = login(c, name, old)
        assert c.patch(USERS + "/" + uid, json={"active": False}).status_code == 403
        role = dict(
            name="reader",
            position=1,
            permissions={
                p: "allow"
                for p in (
                    "chat.create",
                    "chat.read_own",
                    "chat.send",
                    "model.use",
                    "model.auto",
                )
            },
        )
        assert (
            c.post(
                ROLES, json={**role, "permissions": {"chat.read_any": "allow"}}
            ).status_code
            == 403
        )
        r = c.post(ROLES, json=role)
        assert r.status_code == 201
        rid = r.json()["role_id"]
        other = c.post(ROLES, json={**role, "position": 2, "name": "second"})
        assert other.status_code == 201
        etag = c.get(ROLES).headers["ETag"]
        role["position"] = 2
        for expected in [200, 412]:
            assert (
                c.put(ROLES + "/" + rid, headers={"If-Match": etag}, json=role).status_code
                == expected
            )
        assert [x["position"] for x in c.get(ROLES).json()["items"]] == [0, 1, 2, 1000]
        temp = secrets.token_urlsafe()
        uname = uuid4().hex
        created = c.post(
            USERS, json=dict(username=uname, temporary_password=temp, role_ids=[rid])
        )
        assert created.status_code == 201
        target = created.json()["user_id"]
        member = client(app)
        login(member, uname, temp)
        assert member.get(USERS).status_code == 403
        cursor = c.get(USERS + "?limit=1").json()["next_cursor"]
        assert c.get(USERS, params=dict(cursor=cursor)).status_code == 200
        assert c.get(ROLES, params=dict(cursor=cursor)).status_code == 422
        cid = member.post(CHATS, json={"title": "Test"}).json()["chat_id"]
        url = CHATS + "/" + cid
        assert c.get(url).status_code == 404
        assert member.patch(url, json={"title": "New"}).status_code == 200
        assert member.get(CHATS).json()["items"][0]["title"] == "New"
        assert (
            member.post(url + "/requests", json=dict(request_id="r", text="hi")).status_code
            == 202
        )
        assert member.get(RESULT + "r").status_code == 200
        assert c.get(RESULT + "r").status_code == 404
        model_rules = ADMIN + "/models/demo/overrides"
        deny_model = dict(
            subject_id=target, subject_type="user", permissions={"model.use": "deny"}
        )
        assert c.put(model_rules, json={"items": [deny_model]}).status_code == 200
        assert member.get(BASE + "/models").json() == {"models": []}
        another = member.post(CHATS, json={"title": "Test"}).json()["chat_id"]
        direct = dict(
            request_id="denied",
            text="test",
            model_preference=dict(mode="required", model_id="demo"),
        )
        assert member.post(f"{CHATS}/{another}/requests", json=direct).status_code == 403
        assert c.put(model_rules, json={"items": []}).status_code == 200
        rules = ADMIN + "/chats/" + cid + "/overrides"
        deny = dict(
            subject_id=target, subject_type="user", permissions={"chat.read_own": "deny"}
        )
        assert c.put(rules, json={"items": [deny]}).status_code == 200
        assert member.get(RESULT + "r").status_code == 403
        step(app)
        assert sent == []
        assert c.put(rules, json={"items": []}).status_code == 200
        assert member.get(RESULT + "r").json()["status"] == "failed"
        assert c.patch(USERS + "/" + target, json={"active": False}).status_code == 200
        assert member.get(RESULT + "r").status_code == 401
        assert any(
            e["outcome"] == "denied" for e in c.get(ADMIN + "/audit").json()["items"]
        )
        member.close()


def test_delivery(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock(app)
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
            step(app)
        assert len(sent) == 2 and sent[0] == sent[1] and sent[0]["request_id"] != "first"
        assert c.get(RESULT + "first").json()["answer"] == "Ответ"
        assert len(c.get(url + "/messages").json()["items"]) == 2
        assert c.post(send, json=dict(request_id="next", text="expired")).status_code == 202
        step(app)
        step(app)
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


def test_demo(stand: STAND) -> None:
    app, engine, name, old = stand
    app.state.settings.demo = "true"
    with client(app) as c:
        mock(app)
        uid = login(c, name, old)
        urls = [
            CHATS + "/" + c.post(CHATS, json={"title": "T"}).json()["chat_id"] + "/requests"
            for _ in range(2)
        ]
        with engine.begin() as db:
            db.execute(text("INSERT INTO demo_usage VALUES (:uid,99999)"), dict(uid=uid))

        def send(i: int) -> int:
            return c.post(urls[i], json=dict(request_id=str(i), text="😀")).status_code

        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(send, range(2)))
        assert sorted(codes) == [202, 429]
        assert send(codes.index(202)) == 200
        with engine.begin() as db:
            assert db.scalar(text("SELECT used_chars FROM demo_usage")) == 100000
            assert db.scalar(text("SELECT count(*) FROM requests")) == 1


def test_expired_delivery(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock(app)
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
        step(app)
        assert not sent
        assert c.get(RESULT + rid).status_code == 410


def test_reports_and_audit(stand: STAND, monkeypatch: pytest.MonkeyPatch) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        mock(app)
        uid = login(c, name, old)
        cid = c.post(CHATS, json={"title": "Test"}).json()["chat_id"]
        url = CHATS + "/" + cid
        assert (
            c.post(
                url + "/requests", json=dict(request_id="first", text="private")
            ).status_code
            == 202
        )
        history = ADMIN + "/chats/" + cid + "/messages"
        headers = {"X-Audit-Reason": "SECURITY_REVIEW"}
        assert c.get(history, headers=headers).status_code == 403
        with engine.begin() as db:
            set_history_access(db, UUID(uid), True)
            server = db.scalar(text("SELECT router_request_id FROM requests"))
        assert c.get(history).status_code == 422
        assert c.get(history, headers=headers).json()["items"][0]["content"] == "private"
        with app.state.engine.begin() as db:
            assert not db.scalar(
                text(
                    "SELECT has_table_privilege('audit_log','UPDATE') OR has_table_privilege('audit_log','DELETE')"
                )
            )
        with engine.begin() as db:
            db.execute(text("REVOKE INSERT ON audit_log FROM lk_app"))
        failure = c.get(history, headers=headers)
        assert failure.status_code == 503 and "private" not in failure.text
        with engine.begin() as db:
            db.execute(text("GRANT INSERT ON audit_log TO lk_app"))
            set_history_access(db, UUID(uid), False)
        assert c.get(history, headers=headers).status_code == 403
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
        stream = "test:" + name
        monkeypatch.setattr(events, "STREAM", stream)
        cache = app.state.cache
        cache.xgroup_create(stream, events.GROUP, id="0", mkstream=True)
        try:
            for entry in [{"bad": "private"}, incident, finished, finished, finished]:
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
            assert db.scalar(text("SELECT count(*) FROM event_dlq")) == 1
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
        step(app)
        step(app)
        with engine.begin() as db:
            reset_demo(db, UUID(uid), UUID(uid))
            for table in ("usage_records", "incidents", "audit_log"):
                db.execute(text(f"UPDATE {table} SET occurred_at=now()-interval '91 days'"))
            db.execute(text("UPDATE event_dlq SET received_at=now()-interval '8 days'"))
            db.execute(text("UPDATE chats SET created_at=now()-interval '31 days'"))
        with app.state.engine.begin() as db:
            cleanup(db)
            for table in (
                "usage_records",
                "incidents",
                "messages",
                "audit_log",
                "event_dlq",
            ):
                assert not db.scalar(text(f"SELECT count(*) FROM {table}"))


def test_file_snapshot(stand: STAND, tmp_path: Path) -> None:
    app, engine, name, old = stand
    app.state.settings.upload_dir = str(tmp_path)
    app.state.settings.demo = "true"
    with client(app) as c:
        sent = mock(app)
        login(c, name, old)
        chat = CHATS + "/" + c.post(CHATS, json={"title": "file"}).json()["chat_id"]
        url = chat + "/attachments"
        assert (
            c.post(url, files={"file": ("a.pdf", b"txt", "application/pdf")}).status_code
            == 415
        )
        assert (
            c.post(
                url, files={"file": ("a.txt", b"x" * (10 * 1024**2 + 20000), "text/plain")}
            ).status_code
            == 413
        )
        extra = [
            ("file", ("first.txt", b"a", "text/plain")),
            ("file", ("other.txt", b"b", "text/plain")),
        ]
        assert c.post(url, files=extra).status_code == 422
        content = "Привет!"
        response = c.post(
            url, files={"file": ("private.txt", content.encode(), "text/plain")}
        )
        assert response.status_code == 202
        file = response.json()["attachment_id"]
        data = dict(text="", request_id="attach", attachment_ids=[file])
        assert c.post(chat + "/requests", json=data).status_code == 409
        with engine.begin() as db:
            db.execute(
                text("UPDATE attachments SET state='ready',extracted_text=:value"),
                dict(value=content),
            )
        assert c.post(chat + "/requests", json=data).status_code == 202
        assert c.delete(url + "/" + file).status_code == 409
        step(app)
        step(app)
        assert sent[0]["attachments"] == [dict(attachment_id=file, text=content)]
        assert "private.txt" not in json.dumps(sent)
        with engine.connect() as db:
            assert db.scalar(text("SELECT used_chars FROM demo_usage")) == len(content)
        assert c.delete(url + "/" + file).status_code == 204
        assert c.get(url + "/" + file).status_code == 404


def test_audit_cursor(stand: STAND) -> None:
    """Само чтение добавляет строку в журнал, но не сдвигает следующую страницу."""
    app, engine, name, old = stand
    with client(app) as c:
        login(c, name, old)
        with engine.connect() as db:
            expected = list(
                db.scalars(
                    text("SELECT id::text FROM audit_log ORDER BY occurred_at DESC,id DESC")
                )
            )
        params = {"limit": "1"}
        for expected_id in expected:
            page = c.get(ADMIN + "/audit", params=params).json()
            assert [item["audit_id"] for item in page["items"]] == [expected_id]
            params["cursor"] = page["next_cursor"]
        assert params["cursor"] is None


def test_context_excludes_blocked_turns(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock(app)
        login(c, name, old)
        chat = c.post(CHATS, json={"title": "History"}).json()["chat_id"]
        url = f"{CHATS}/{chat}/requests"
        for index in range(17):
            message = "blocked" if index == 15 else str(index)
            assert (
                c.post(url, json=dict(request_id=str(index), text=message)).status_code
                == 202
            )
            step(app)
            step(app)
        assert c.get(RESULT + "15").json()["status"] == "blocked"
        context = sent[-1]["context"]
        assert len(context) == 20
        assert [m["content"] for m in context if m["role"] == "user"] == [
            str(i) for i in range(5, 15)
        ]


@pytest.mark.parametrize("demo", ["true", "false"])
def test_demo_boundary(stand: STAND, demo: str) -> None:
    app, engine, name, old = stand
    app.state.settings.demo = demo
    with client(app) as c:
        sent = mock(app)
        login(c, name, old)
        for index, size in enumerate([25000] * 4 + [1]):
            cid = c.post(CHATS, json={"title": "Test"}).json()["chat_id"]
            data = dict(request_id=str(index), text="я" * size)
            response = c.post(f"{CHATS}/{cid}/requests", json=data)
            if index == 4 and demo == "true":
                assert response.status_code == 429
                assert response.json()["error"]["code"] == "DEMO_LIMIT_EXCEEDED"
                assert c.get(RESULT + "4").status_code == 404
            else:
                assert response.status_code == 202
            step(app)
            step(app)
        assert len(sent) == (4 if demo == "true" else 5)


def test_all_protected_routes_require_login(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        paths = app.openapi()["paths"]
        assert sum(len(methods) for methods in paths.values()) == 35
        for path, methods in paths.items():
            if path in {AUTH + "/login", "/health/live"}:
                continue
            url = re.sub(r"{[^}]+}", "example", path)
            for method in methods:
                response = c.request(method, url)
                assert response.status_code == 401, (method, path, response.status_code)
                assert response.headers["cache-control"] == "no-store"
                assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_recovery_revokes_owner_sessions(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        uid = login(c, name, old)
        temporary = secrets.token_urlsafe()
        with engine.begin() as db:
            recover_owner(db, UUID(uid), temporary)
            assert (
                db.scalar(
                    text("SELECT count(*) FROM audit_log WHERE action='owner_recovery'")
                )
                == 1
            )
        assert c.get(AUTH + "/me").status_code == 401
        result = c.post(AUTH + "/login", json=dict(username=name, password=temporary))
        assert result.json()["must_change_password"] is True
