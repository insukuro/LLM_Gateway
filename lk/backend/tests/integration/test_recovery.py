"""Срок жизни данных и восстановление после сбоев."""

import os
import secrets
import shutil
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from app.application import deletions
from app.workers.maintenance import (
    cleanup,
    recover_owner,
    restore_database,
    set_history_access,
)
from sqlalchemy import text

from .helpers import (
    ADMIN,
    AUTH,
    CHATS,
    RESULT,
    STAND,
    Session,
    client,
    create_chat,
    login,
    mock_router,
    run_delivery,
    temporary_database,
)


@pytest.mark.skipif(os.getenv("LK_CONTAINERS") != "1", reason="Нужен pg_dump из контейнера")
def test_restore(session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, engine, c = session.app, session.engine, session.client
    app.state.settings.upload_dir = str(tmp_path)
    docker = ["docker", "compose", "exec", "-T", "db"]
    name = engine.url.database
    assert name
    mock_router(app)
    removed = create_chat(c, "removed")
    kept = create_chat(c, "keep")
    chat = CHATS + "/" + kept
    files = chat + "/attachments"
    upload = c.post(files, files={"file": ("a.txt", b"private", "text/plain")})
    assert upload.status_code == 202
    file = upload.json()["attachment_id"]
    with engine.begin() as db:
        db.execute(text("UPDATE attachments SET state='ready',extracted_text='private'"))
    with_file = dict(request_id="file", text="", attachment_ids=[file])
    plain = dict(request_id="chat", text="private")
    assert c.post(chat + "/requests", json=with_file).status_code == 202
    assert c.post(f"{CHATS}/{removed}/requests", json=plain).status_code == 202

    dump = subprocess.check_output([*docker, "pg_dump", "-Fc", "-U", "postgres", name])
    run_delivery(app, steps=4)
    assert c.delete(files + "/" + file).status_code == 204
    assert c.delete(CHATS + "/" + removed).status_code == 204

    with temporary_database(engine.url) as restored:
        target = restored.url.database
        assert target
        subprocess.run(
            [*docker, "pg_restore", "-e", "-U", "postgres", "-d", target],
            input=dump,
            check=True,
        )
        # На копии с незавершёнными запросами проверяем миграцию 006.
        monkeypatch.setenv(
            "DATABASE_URL", restored.url.render_as_string(hide_password=False)
        )
        config = Config("alembic.ini")
        command.downgrade(config, "005")
        with restored.begin() as db:
            mark_done = (
                "UPDATE requests SET processing_state='done' WHERE request_id='file'"
            )
            db.execute(text(mark_done))
        command.upgrade(config, "008")
        with restored.connect() as db:
            flags = db.execute(text("SELECT request_id, accepted FROM requests"))
            assert dict(flags.tuples().all()) == {"file": True, "chat": False}

        restore_database(restored)
        with restored.connect() as db:
            assert db.scalar(text("SELECT to_regclass('public.pending_event_ack')"))
        for _ in range(2):
            deletions.replay(restored)
        with restored.connect() as db:
            titles = text("SELECT title FROM chats WHERE deleted_at IS NULL")
            pending = text("""
                SELECT count(*) FROM requests
                WHERE snapshot IS NOT NULL OR delivery_state='pending'
            """)
            assert db.scalars(titles).all() == ["keep"]
            assert not db.scalar(text("SELECT count(*) FROM attachments"))
            assert not db.scalar(
                text("SELECT count(*) FROM messages WHERE request_id='chat'")
            )
            assert not db.scalar(pending)
        next(tmp_path.glob("*.sqlite")).rename(tmp_path / "missing")
        with pytest.raises(sqlite3.Error):
            deletions.replay(restored)


@pytest.mark.skipif(os.getenv("LK_CONTAINERS") != "1", reason="Нужны образы ЛК и Docker")
def test_encrypted_backup(tmp_path: Path) -> None:
    """Запускаем штатный скрипт с отдельными томами, ключами и каталогом архивов."""
    root = Path("..").resolve()
    shutil.copy(root / "backup.sh", tmp_path)
    env = dict(
        os.environ,
        HOME=str(tmp_path),
        DOCKER_CONFIG=os.environ.get("DOCKER_CONFIG", str(Path.home() / ".docker")),
        COMPOSE_PROJECT_NAME="lk-restore-" + uuid4().hex,
        COMPOSE_FILE=f"{root}/compose.yaml:{root}/backend/tests/integration/compose.test.yaml",
    )

    def run(*args: str) -> str:
        return subprocess.check_output(
            args, cwd=tmp_path, env=env, text=True, timeout=90
        ).strip()

    compose = ("docker", "compose")
    manage = (*compose, "run", "--rm", "-T", "manage")
    sql = (*compose, "exec", "-T", "db", "psql", "-U", "postgres", "-At", "-d")
    try:
        run(*compose, "up", "-d", "--wait", "db")
        run(*manage, "alembic", "upgrade", "004")
        seed = """
            INSERT INTO users (id, username, password_hash)
            VALUES (gen_random_uuid(), 'demo', 'test');
            INSERT INTO chats (id, owner_id, title)
            SELECT gen_random_uuid(), id, 'old' FROM users;
        """
        run(*sql, "lk", "-c", seed)
        run(*manage, "alembic", "upgrade", "008")
        flush = (*manage, "python", "-m", "app.workers.maintenance", "flush-deletions")
        run(*flush)
        archive = run("sh", "backup.sh")
        assert archive.endswith(".dump.cms")
        run(*sql, "lk", "-c", "UPDATE chats SET deleted_at=now()")
        run(*flush)

        # Удаление после создания архива должно примениться и к восстановленной копии.
        run("sh", "backup.sh", "restore", archive, "restore_test")
        version = "SELECT version_num FROM alembic_version"
        assert run(*sql, "lk", "-c", version) == "008"
        latest = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
        assert run(*sql, "restore_test", "-c", version) == latest
        cleared = "SELECT count(*) FROM chats WHERE deleted_at IS NOT NULL AND title=''"
        assert run(*sql, "restore_test", "-c", cleared) == "1"
    finally:
        run(*compose, "down", "--volumes", "--timeout", "3")


def test_old_backup_without_journal(stand: STAND, monkeypatch: pytest.MonkeyPatch) -> None:
    _, engine, *_ = stand
    with temporary_database(engine.url) as legacy:
        monkeypatch.setenv("DATABASE_URL", legacy.url.render_as_string(hide_password=False))
        command.upgrade(Config("alembic.ini"), "004")
        with pytest.raises(ValueError, match="005"):
            restore_database(legacy)
        with legacy.connect() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "004"


def test_deletion_retry(session: Session, tmp_path: Path) -> None:
    c = session.client
    chat = create_chat(c)
    journal = next(tmp_path.glob("*.sqlite"))
    offline = journal.rename(tmp_path / "offline")
    assert c.delete(CHATS + "/" + chat).status_code == 503
    with session.engine.connect() as db:
        assert db.scalar(text("SELECT object_id::text FROM pending_deletions")) == chat

    offline.rename(journal)
    deletions.flush(session.app.state.engine)
    with closing(sqlite3.connect(journal)) as log_db:
        assert log_db.execute("SELECT kind, object_id FROM deleted").fetchall() == [
            ("chat", chat)
        ]
    with session.engine.connect() as db:
        assert not db.scalar(text("SELECT count(*) FROM pending_deletions"))


def test_chat_expires_before_cleanup(session: Session) -> None:
    c = session.client
    sent = mock_router(session.app)
    uid = session.user_id
    cid = create_chat(c)
    url = CHATS + "/" + cid
    body = dict(request_id="old", text="private")
    assert c.post(url + "/requests", json=body).status_code == 202
    with session.engine.begin() as db:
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
    run_delivery(session.app)
    assert not sent
    with session.engine.begin() as db:
        cleanup(db)
        assert not db.scalar(text("SELECT count(*) FROM messages"))


def test_recovery_revokes_owner_sessions(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        uid = login(c, name, old)
        temporary = secrets.token_urlsafe()
        with engine.begin() as db:
            recover_owner(db, UUID(uid), temporary)
            query = text("SELECT count(*) FROM audit_log WHERE action='owner_recovery'")
            assert db.scalar(query) == 1
        assert c.get(AUTH + "/me").status_code == 401
        result = c.post(AUTH + "/login", json=dict(username=name, password=temporary))
        assert result.json()["must_change_password"] is True
