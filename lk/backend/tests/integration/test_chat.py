"""Списки чатов, история, файлы и лимиты."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from .helpers import CHATS, RESULT, Session, create_chat, mock_router, run_delivery


@pytest.mark.parametrize("default_read", [True, False])
def test_chat_pages_respect_overrides(session: Session, default_read: bool) -> None:
    c = session.client
    uid = session.user_id
    # В обоих случаях должны быть видны одни и те же три чата.
    with session.engine.begin() as db:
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
                text("DELETE FROM role_permissions WHERE permission_key='chat.read_own'")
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

    first = c.get(CHATS, params={"limit": 2}).json()
    assert [chat["title"] for chat in first["items"]] == ["2", "4"]
    second = c.get(CHATS, params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert [chat["title"] for chat in second["items"]] == ["7"]
    assert second["next_cursor"] is None


def test_chat_cursor_survives_changes(session: Session) -> None:
    c = session.client
    # Одинаковое время проверяет второй ключ сортировки и точность курсора.
    with session.engine.begin() as db:
        db.execute(
            text("""
                INSERT INTO chats (id, owner_id, title, updated_at)
                SELECT gen_random_uuid(), users.id, n::text,
                       date_trunc('second', now()) - interval '1.123456 seconds'
                FROM users CROSS JOIN generate_series(1, 4) AS n
            """)
        )

    ids = [row["chat_id"] for row in c.get(CHATS).json()["items"]]
    first = c.get(CHATS, params={"limit": 2}).json()
    assert [row["chat_id"] for row in first["items"]] == ids[:2]
    params = {"limit": 2, "cursor": first["next_cursor"]}

    def check_next_page() -> None:
        page = c.get(CHATS, params=params).json()
        assert [row["chat_id"] for row in page["items"]] == ids[2:]
        assert page["next_cursor"] is None

    create_chat(c, "Новый")
    check_next_page()
    boundary = f"{CHATS}/{ids[1]}"
    assert c.patch(boundary, json={"title": "Перемещён"}).status_code == 200
    check_next_page()
    assert c.delete(boundary).status_code == 204
    check_next_page()
    assert c.get(CHATS, params={"cursor": first["next_cursor"] + "x"}).status_code == 422


def test_context_excludes_blocked_turns(session: Session) -> None:
    c = session.client
    sent = mock_router(session.app)
    chat = create_chat(c)
    url = f"{CHATS}/{chat}/requests"
    for index in range(17):
        message = "blocked" if index == 15 else str(index)
        assert (
            c.post(url, json=dict(request_id=str(index), text=message)).status_code == 202
        )
        run_delivery(session.app, steps=2)
    assert c.get(RESULT + "15").json()["status"] == "blocked"
    context = sent[-1].context
    assert len(context) == 20
    assert [m.content for m in context if m.role == "user"] == [
        str(i) for i in range(5, 15)
    ]


def test_file_snapshot(session: Session, tmp_path: Path) -> None:
    c = session.client
    session.app.state.settings.upload_dir = str(tmp_path)
    session.app.state.settings.demo = "true"
    sent = mock_router(session.app)
    chat = CHATS + "/" + create_chat(c)
    url = chat + "/attachments"
    fake_pdf = ("a.pdf", b"txt", "application/pdf")
    oversized = ("a.txt", b"x" * (10 * 1024**2 + 20000), "text/plain")
    assert c.post(url, files={"file": fake_pdf}).status_code == 415
    assert c.post(url, files={"file": oversized}).status_code == 413
    extra = [
        ("file", ("first.txt", b"a", "text/plain")),
        ("file", ("other.txt", b"b", "text/plain")),
    ]
    assert c.post(url, files=extra).status_code == 422
    # Отправляем четыре файла в обратном порядке. Имена остаются в ЛК.
    contents = ["Привет!", "два", "три", "четыре"]
    ids = []
    for index, content in enumerate(contents):
        file = (f"private-{index}.txt", content.encode(), "text/plain")
        upload = c.post(url, files={"file": file})
        assert upload.status_code == 202
        ids.append(upload.json()["attachment_id"])

    send = chat + "/requests"
    body = dict(text="", request_id="attach", attachment_ids=ids[::-1])
    assert c.post(send, json=body).status_code == 409
    with session.engine.begin() as db:
        db.execute(
            text(
                "UPDATE attachments SET state='ready', extracted_text=:content WHERE id=:id"
            ),
            [dict(id=file_id, content=value) for file_id, value in zip(ids, contents)],
        )

    assert c.post(send, json=body).status_code == 202
    attachment = url + "/" + ids[0]
    assert c.delete(attachment).status_code == 409
    run_delivery(session.app, steps=2)
    files = sent[0].attachments
    assert [file.attachment_id for file in files] == ids[::-1]
    assert [file.text for file in files] == contents[::-1]
    assert "private-" not in sent[0].model_dump_json()
    with session.engine.connect() as db:
        used = db.scalar(text("SELECT used_chars FROM demo_usage"))
        assert used == sum(map(len, contents))

    # Файл исчез во время загрузки каталога. Второй запрос не должен сохраниться.
    def remove_file(response: httpx.Response) -> None:
        with session.engine.begin() as db:
            db.execute(text("DELETE FROM attachments WHERE id=:id"), {"id": ids[-1]})

    session.app.state.http.event_hooks["response"].append(remove_file)
    body["request_id"] = "deleted"
    assert c.post(send, json=body).status_code == 404
    assert c.get(RESULT + "deleted").status_code == 404
    assert c.delete(attachment).status_code == 204
    assert c.get(attachment).status_code == 404


def test_demo_limit_and_concurrent_requests(session: Session) -> None:
    c = session.client
    settings = session.app.state.settings
    settings.demo = "true"
    sent = mock_router(session.app)

    # Расход накапливается по всем чатам. Оставляем ровно один символ.
    for index, size in enumerate([25000, 25000, 25000, 24999]):
        data = dict(request_id=str(index), text="я" * size)
        assert c.post(f"{CHATS}/{create_chat(c)}/requests", json=data).status_code == 202
        run_delivery(session.app, steps=2)

    urls = [f"{CHATS}/{create_chat(c)}/requests" for _ in range(2)]

    def send(i: int) -> int:
        response = c.post(urls[i], json=dict(request_id=f"last-{i}", text="😀"))
        if response.status_code == 429:
            assert response.json()["error"]["code"] == "DEMO_LIMIT_EXCEEDED"
        return response.status_code

    # Если запросы конкурируют за остаток, списание проходит один раз.
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(send, range(2)))
    assert sorted(codes) == [202, 429]
    assert send(codes.index(202)) == 200
    rejected = codes.index(429)
    assert c.get(RESULT + f"last-{rejected}").status_code == 404
    with session.engine.connect() as db:
        assert db.scalar(text("SELECT used_chars FROM demo_usage")) == 100000
        assert db.scalar(text("SELECT count(*) FROM requests")) == 5
    run_delivery(session.app, steps=2)
    assert len(sent) == 5

    # С выключенным DEMO тот же запрос принимается сверх 100 000 символов.
    settings.demo = "false"
    assert send(rejected) == 202
    run_delivery(session.app, steps=2)
    assert len(sent) == 6
    with session.engine.connect() as db:
        assert db.scalar(text("SELECT used_chars FROM demo_usage")) == 100000
