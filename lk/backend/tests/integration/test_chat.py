"""Списки чатов, история, файлы и лимиты."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import event, text

from .helpers import (
    CHATS,
    RESULT,
    STAND,
    client,
    login,
    mock_router,
    run_delivery_step,
)


@pytest.mark.parametrize("default_read", [True, False])
def test_chat_pages_respect_overrides(stand: STAND, default_read: bool) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        uid = login(c, name, old)
        # В обоих случаях должны быть видны одни и те же три чата.
        with engine.begin() as db:
            db.execute(
                text("""
                INSERT INTO chats (id, owner_id, title, updated_at)
                SELECT gen_random_uuid(), :uid, n::text, now() - n * interval '1 second'
                FROM generate_series(1,1000) AS n
            """),
                {"uid": uid},
            )
            if not default_read:
                db.execute(
                    text(
                        "DELETE FROM role_permissions WHERE permission_key='chat.read_own'"
                    )
                )
            db.execute(
                text("""
                INSERT INTO resource_overrides
                    (scope_type,scope_id,subject_type,subject_id,permission_key,effect)
                SELECT 'chat',id::text,'user',owner_id,'chat.read_own',:effect
                FROM chats WHERE (title IN ('2','4','7')) <> :base
            """),
                {"effect": "deny" if default_read else "allow", "base": default_read},
            )
            db.execute(text("UPDATE rbac_revision SET version=version+1"))

        counts: list[int] = []

        def count_rows(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
            if "FROM active_chats" in statement:
                counts.append(cursor.rowcount)

        event.listen(app.state.engine, "after_cursor_execute", count_rows)
        try:
            first = c.get(CHATS, params={"limit": 2}).json()
            assert [chat["title"] for chat in first["items"]] == ["2", "4"]
            second = c.get(
                CHATS, params={"limit": 2, "cursor": first["next_cursor"]}
            ).json()
            assert [chat["title"] for chat in second["items"]] == ["7"]
            assert second["next_cursor"] is None
        finally:
            event.remove(app.state.engine, "after_cursor_execute", count_rows)
        # Одна лишняя строка позволяет определить, нужна ли следующая страница.
        assert counts == [3, 1]


def test_context_excludes_blocked_turns(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock_router(app)
        login(c, name, old)
        chat = c.post(CHATS, json={"title": "History"}).json()["chat_id"]
        url = f"{CHATS}/{chat}/requests"
        for index in range(17):
            message = "blocked" if index == 15 else str(index)
            assert (
                c.post(url, json=dict(request_id=str(index), text=message)).status_code
                == 202
            )
            run_delivery_step(app)
            run_delivery_step(app)
        assert c.get(RESULT + "15").json()["status"] == "blocked"
        context = sent[-1]["context"]
        assert len(context) == 20
        assert [m["content"] for m in context if m["role"] == "user"] == [
            str(i) for i in range(5, 15)
        ]


def test_file_snapshot(stand: STAND, tmp_path: Path) -> None:
    app, engine, name, old = stand
    app.state.settings.upload_dir = str(tmp_path)
    app.state.settings.demo = "true"
    with client(app) as c:
        sent = mock_router(app)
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
        run_delivery_step(app)
        run_delivery_step(app)
        assert sent[0]["attachments"] == [dict(attachment_id=file, text=content)]
        assert "private.txt" not in json.dumps(sent)
        with engine.connect() as db:
            assert db.scalar(text("SELECT used_chars FROM demo_usage")) == len(content)
        assert c.delete(url + "/" + file).status_code == 204
        assert c.get(url + "/" + file).status_code == 404


def test_attachment_reads(stand: STAND, tmp_path: Path) -> None:
    app, engine, name, old = stand
    app.state.settings.upload_dir = str(tmp_path)
    with client(app) as c:
        sent = mock_router(app)
        login(c, name, old)
        chat = CHATS + "/" + c.post(CHATS, json={"title": "batch"}).json()["chat_id"]
        ids = []
        for i in range(4):
            file = (f"{i}.txt", b"sample", "text/plain")
            response = c.post(chat + "/attachments", files={"file": file})
            ids.append(response.json()["attachment_id"])
        with engine.begin() as db:
            db.execute(
                text(
                    "UPDATE attachments SET state='ready', extracted_text=original_filename"
                )
            )
        reads: list[str] = []

        def track(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
            sql = " ".join(statement.lower().split())
            if "from attachments" in sql:
                reads.append(sql.split(" from ")[0])

        event.listen(app.state.engine, "before_cursor_execute", track)
        try:
            body = dict(request_id="batch", text="", attachment_ids=ids[::-1])
            assert c.post(chat + "/requests", json=body).status_code == 202
        finally:
            event.remove(app.state.engine, "before_cursor_execute", track)

        run_delivery_step(app)
        assert [a["text"] for a in sent[0]["attachments"]] == [
            "3.txt",
            "2.txt",
            "1.txt",
            "0.txt",
        ]
        assert len(reads) == 2, reads
        assert "extracted_text" not in reads[0] and "*" not in reads[0]
        assert "extracted_text" in reads[1]

        # Между проверкой вложений и сохранением снимка файл мог исчезнуть.
        run_delivery_step(app)

        def remove_file(response: httpx.Response) -> None:
            with engine.begin() as db:
                db.execute(text("DELETE FROM attachments WHERE id=:id"), {"id": ids[0]})

        app.state.http.event_hooks["response"].append(remove_file)
        body["request_id"] = "deleted"
        assert c.post(chat + "/requests", json=body).status_code == 404
        assert c.get(RESULT + "deleted").status_code == 404


def test_demo(stand: STAND) -> None:
    app, engine, name, old = stand
    app.state.settings.demo = "true"
    with client(app) as c:
        mock_router(app)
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


@pytest.mark.parametrize("demo", ["true", "false"])
def test_demo_boundary(stand: STAND, demo: str) -> None:
    app, engine, name, old = stand
    app.state.settings.demo = demo
    with client(app) as c:
        sent = mock_router(app)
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
            run_delivery_step(app)
            run_delivery_step(app)
        assert len(sent) == (4 if demo == "true" else 5)
