"""Срок жизни данных и восстановление после сбоев."""

import os
import secrets
import sqlite3
import subprocess
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from app import deletions
from app.maintenance import cleanup, recover_owner, set_history_access
from sqlalchemy import create_engine, text

from .helpers import (
    ADMIN,
    AUTH,
    CHATS,
    RESULT,
    STAND,
    client,
    login,
    mock_router,
    run_delivery_step,
)


@pytest.mark.skipif(os.getenv("LK_CONTAINERS") != "1", reason="Нужен pg_dump из контейнера")
def test_restore(stand: STAND, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, engine, name, old = stand
    app.state.settings.upload_dir = str(tmp_path)
    docker = ["docker", "compose", "exec", "-T", "db"]
    with client(app) as c:
        mock_router(app)
        login(c, name, old)
        removed = c.post(CHATS, json={"title": "removed"}).json()["chat_id"]
        kept = c.post(CHATS, json={"title": "keep"}).json()["chat_id"]
        chat = CHATS + "/" + kept
        files = chat + "/attachments"
        file = c.post(files, files={"file": ("a.txt", b"private", "text/plain")}).json()[
            "attachment_id"
        ]
        with engine.begin() as db:
            db.execute(
                text("UPDATE attachments SET state='ready',extracted_text='private'")
            )
        assert (
            c.post(
                chat + "/requests",
                json=dict(request_id="file", text="", attachment_ids=[file]),
            ).status_code
            == 202
        )
        assert (
            c.post(
                CHATS + "/" + removed + "/requests",
                json=dict(request_id="chat", text="private"),
            ).status_code
            == 202
        )
        dump = subprocess.check_output([*docker, "pg_dump", "-Fc", "-U", "postgres", name])
        for _ in range(4):
            run_delivery_step(app)
        assert c.delete(files + "/" + file).status_code == 204
        assert c.delete(CHATS + "/" + removed).status_code == 204

    # Восстанавливаем в отдельную базу, чтобы не затронуть даже исходную тестовую.
    target = "restore_" + uuid4().hex
    root = create_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    restored = create_engine(engine.url.set(database=target))
    with root.connect() as db:
        db.execute(text(f"CREATE DATABASE {target}"))
    try:
        subprocess.run(
            [*docker, "pg_restore", "-e", "-U", "postgres", "-d", target],
            input=dump,
            check=True,
        )
        # На копии с незавершёнными запросами проверяем переход с предыдущей схемы.
        with monkeypatch.context() as settings:
            settings.setenv(
                "DATABASE_URL", restored.url.render_as_string(hide_password=False)
            )
            config = Config("alembic.ini")
            command.downgrade(config, "005")
            with restored.begin() as db:
                db.execute(
                    text(
                        "UPDATE requests SET processing_state='done' WHERE request_id='file'"
                    )
                )
            command.upgrade(config, "head")
            with restored.connect() as db:
                assert db.scalar(
                    text("SELECT accepted FROM requests WHERE request_id='file'")
                )
                assert not db.scalar(
                    text("SELECT accepted FROM requests WHERE request_id='chat'")
                )
        for _ in range(2):
            deletions.replay(restored)
        with restored.connect() as db:
            assert db.scalars(
                text("SELECT title FROM chats WHERE deleted_at IS NULL")
            ).all() == ["keep"]
            assert not db.scalar(text("SELECT count(*) FROM attachments"))
            assert not db.scalar(
                text("SELECT count(*) FROM messages WHERE request_id='chat'")
            )
            assert not db.scalar(
                text(
                    "SELECT count(*) FROM requests WHERE snapshot IS NOT NULL OR delivery_state='pending'"
                )
            )
        next(tmp_path.glob("*.sqlite")).rename(tmp_path / "missing")
        with pytest.raises(sqlite3.Error):
            deletions.replay(restored)
    finally:
        restored.dispose()
        with root.connect() as db:
            db.execute(text(f"DROP DATABASE {target} WITH (FORCE)"))
        root.dispose()


def test_deletion_retry(stand: STAND, tmp_path: Path) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        login(c, name, old)
        chat = c.post(CHATS, json={"title": "retry"}).json()["chat_id"]
        journal = next(tmp_path.glob("*.sqlite"))
        offline = journal.rename(tmp_path / "offline")
        assert c.delete(CHATS + "/" + chat).status_code == 503
        with engine.connect() as db:
            assert db.scalar(text("SELECT object_id::text FROM pending_deletions")) == chat

        offline.rename(journal)
        deletions.flush(app.state.engine)
        with sqlite3.connect(journal) as log_db:
            assert log_db.execute("SELECT kind, object_id FROM deleted").fetchall() == [
                ("chat", chat)
            ]
        log_db.close()
        with engine.connect() as db:
            assert not db.scalar(text("SELECT count(*) FROM pending_deletions"))


def test_chat_expires_before_cleanup(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock_router(app)
        uid = login(c, name, old)
        cid = c.post(CHATS, json={"title": "expired"}).json()["chat_id"]
        url = CHATS + "/" + cid
        body = dict(request_id="old", text="private")
        assert c.post(url + "/requests", json=body).status_code == 202
        with engine.begin() as db:
            set_history_access(db, UUID(uid), True)
            db.execute(text("UPDATE chats SET created_at=now()-interval '30 days'"))
        assert not c.get(CHATS).json()["items"]
        for path in [
            url,
            url + "/messages",
            RESULT + "old",
            ADMIN + "/chats/" + cid + "/overrides",
            ADMIN + "/chats/" + cid + "/messages",
        ]:
            assert c.get(path, headers={"X-Audit-Reason": "COMPLIANCE"}).status_code == 404
        assert c.post(url + "/requests", json=body).status_code == 404
        assert c.patch(url, json={"title": "new"}).status_code == 404
        run_delivery_step(app)
        assert not sent
        with engine.begin() as db:
            cleanup(db)
            assert not db.scalar(text("SELECT count(*) FROM messages"))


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
