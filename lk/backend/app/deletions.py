"""Журнал на отдельном томе переживает откат PostgreSQL к старой копии."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine


def journal(db: Connection, *, restore: bool = False) -> sqlite3.Connection:
    identity, initialized = db.execute(
        text("SELECT id, initialized FROM deletion_journal FOR UPDATE")
    ).one()
    directory = Path(os.getenv("DELETION_DIR", "/deletions"))
    path = directory / f"{identity}.sqlite"
    # После первого запуска пропавший том нельзя молча заменить пустым журналом.
    if restore or initialized:
        return sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)

    log = sqlite3.connect(path)
    log.execute("""CREATE TABLE IF NOT EXISTS deleted (
        kind TEXT NOT NULL, object_id TEXT NOT NULL, PRIMARY KEY(kind, object_id)
    )""")
    db.execute(text("UPDATE deletion_journal SET initialized = true"))
    return log


def flush(engine: Engine) -> None:
    """Сначала фиксируем SQLite. При сбое PostgreSQL повторная выгрузка безопасна."""
    with engine.begin() as db, closing(journal(db)) as log:
        rows = db.execute(
            text("DELETE FROM pending_deletions RETURNING kind, object_id::text")
        )
        with log:
            log.executemany(
                "INSERT OR IGNORE INTO deleted VALUES (?, ?)", (tuple(row) for row in rows)
            )


def replay(engine: Engine) -> None:
    """Запускать на восстановленной базе до подключения API и обработчиков."""
    with engine.begin() as db, closing(journal(db, restore=True)) as log:
        db.execute(text("CREATE TEMP TABLE removed (kind text, id uuid) ON COMMIT DROP"))
        cursor = log.execute("SELECT kind, object_id FROM deleted")
        while batch := cursor.fetchmany(1000):
            db.execute(
                text("INSERT INTO removed VALUES (:kind, :id)"),
                [dict(kind=kind, id=identity) for kind, identity in batch],
            )

        # Связи с файлами исчезнут по CASCADE. Сначала исключаем повторную отправку.
        db.execute(
            text("""
                UPDATE requests SET snapshot=NULL, result=NULL, delivery_state='expired'
                WHERE chat_id IN (SELECT id FROM removed WHERE kind='chat')
                   OR (delivery_state='pending' AND request_id IN (
                       SELECT request_id FROM request_attachments
                       WHERE attachment_id IN (SELECT id FROM removed WHERE kind='file')
                   ))
            """)
        )
        db.execute(
            text("""
                DELETE FROM attachments WHERE id IN (SELECT id FROM removed WHERE kind='file')
                    OR chat_id IN (SELECT id FROM removed WHERE kind='chat')
            """)
        )
        db.execute(
            text("""
                DELETE FROM messages WHERE chat_id IN (SELECT id FROM removed WHERE kind='chat')
            """)
        )
        overrides = db.execute(
            text("""
                DELETE FROM resource_overrides WHERE scope_type='chat'
                    AND scope_id IN (SELECT id::text FROM removed WHERE kind='chat')
            """)
        )
        db.execute(
            text("""
                UPDATE chats SET title='', deleted_at=now() WHERE deleted_at IS NULL
                    AND id IN (SELECT id FROM removed WHERE kind='chat')
            """)
        )
        if overrides.rowcount:
            db.execute(text("UPDATE rbac_revision SET version=version+1"))
        db.execute(text("SELECT public.expire_lk_data()"))
    flush(engine)
