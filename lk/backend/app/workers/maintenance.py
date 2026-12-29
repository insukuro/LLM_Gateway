"""Служебные команды для владельца базы. Никаких паролей в аргументах процесса."""

import argparse
import signal
import sqlite3
import sys
from getpass import getpass
from threading import Event
from typing import get_args
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import SQLAlchemyError

from app.application import deletions
from app.application.accounts import acceptable, hasher, normalize
from app.core.safe_log import log
from app.core.settings import DatabaseSettings
from app.domain.models import Permission
from app.infrastructure.access import audit, bump_revision, revision


def owner_role(db: Connection, actor: UUID, *, recovery: bool = False) -> UUID:
    role = db.scalar(
        text("""
            SELECT roles.id
            FROM users
            JOIN user_roles ON users.id = user_id
            JOIN roles ON roles.id = role_id
            WHERE users.id = :actor AND (users.active OR :recovery)
              AND roles.protected AND roles.name = 'owner'
        """),
        dict(actor=actor, recovery=recovery),
    )
    if role is None:
        raise ValueError("Укажите UUID владельца")
    return role


def bootstrap(db: Connection, username: str, password: str) -> None:
    name = normalize(username)
    if not name or not acceptable(password):
        raise ValueError("Укажите имя и пароль длиной 12–256 символов")
    user_id = uuid4()
    owner = uuid4()
    everyone = uuid4()

    # При одновременном запуске двух экземпляров владелец должен появиться один раз.
    db.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))
    if db.scalar(text("SELECT EXISTS(SELECT FROM users)")):
        raise ValueError("Первый администратор уже создан")
    db.execute(
        text("INSERT INTO users (id, username, password_hash) VALUES (:id, :name, :hash)"),
        dict(id=user_id, name=name, hash=hasher.hash(password)),
    )
    db.execute(
        text("""
            INSERT INTO roles (id, name, position, protected)
            VALUES (:id, :name, :pos, true)
        """),
        [
            dict(id=owner, name="owner", pos=1000),
            dict(id=everyone, name="@everyone", pos=0),
        ],
    )
    db.execute(
        text("INSERT INTO user_roles VALUES (:uid, :role)"),
        [dict(uid=user_id, role=role_id) for role_id in (owner, everyone)],
    )

    # Даже владельцу право чтения чужих чатов выдаётся отдельно.
    db.execute(
        text("INSERT INTO role_permissions VALUES (:role, :key, 'allow')"),
        [
            dict(role=owner, key=permission)
            for permission in get_args(Permission)
            if permission != "chat.read_any"
        ],
    )
    audit(db, user_id, "bootstrap", user_id)


def reset_demo(db: Connection, actor: UUID, user: UUID) -> None:
    owner_role(db, actor)
    if not db.scalar(text("SELECT 1 FROM users WHERE id = :id"), dict(id=user)):
        raise ValueError("Неизвестный пользователь")
    db.execute(
        text("UPDATE demo_usage SET used_chars = 0 WHERE user_id = :id"), dict(id=user)
    )
    audit(db, actor, "demo_reset", user)


def set_history_access(db: Connection, actor: UUID, grant: bool) -> None:
    """Отдельное назначение для защищённой роли владельца. По умолчанию права нет."""
    revision(db, write=True)
    role = owner_role(db, actor)
    if grant:
        changed = db.execute(
            text("""
                INSERT INTO role_permissions VALUES (:role, 'chat.read_any', 'allow')
                ON CONFLICT(role_id, permission_key) DO UPDATE SET effect = 'allow'
                WHERE role_permissions.effect <> 'allow'
            """),
            dict(role=role),
        )
    else:
        changed = db.execute(
            text("""
                DELETE FROM role_permissions
                WHERE role_id = :role AND permission_key = 'chat.read_any'
            """),
            dict(role=role),
        )
    if changed.rowcount:
        bump_revision(db, roles_changed=True)
    audit(db, actor, "grant_history" if grant else "revoke_history", role)


def recover_owner(db: Connection, actor: UUID, password: str) -> None:
    if not acceptable(password):
        raise ValueError("Укажите временный пароль длиной 12–256 символов")
    owner_role(db, actor, recovery=True)
    db.execute(
        text("""
            UPDATE users
            SET active = true, password_hash = :encoded, must_change_password = true,
                authz_version = authz_version + 1
            WHERE id = :actor
        """),
        dict(actor=actor, encoded=hasher.hash(password)),
    )
    audit(db, actor, "owner_recovery", actor)


def cleanup(db: Connection) -> None:
    db.execute(text("SELECT public.expire_lk_data()"))


def run_cleanup_loop(engine: Engine) -> None:
    """Каждый проход открывает отдельную транзакцию. Во время ожидания база свободна."""
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    while not stop.is_set():
        try:
            with engine.begin() as db:
                db.execute(text("SET LOCAL lock_timeout='3s'"))
                cleanup(db)
            deletions.flush(engine)
            stop.wait(3600)
        except (SQLAlchemyError, sqlite3.Error):
            log("cleanup", code="DATABASE")
            stop.wait(60)


def restore_database(engine: Engine) -> None:
    """Обновляем схему копии перед повторным применением удалений."""
    with engine.begin() as db:
        # У дампов до 005 нет идентификатора журнала. Миграция создала бы
        # новый пустой журнал, который ничего не знает о прошлых удалениях.
        if db.scalar(text("SELECT to_regclass('public.deletion_journal')")) is None:
            raise ValueError(
                "Копия до схемы 005 без журнала удалений. Автовосстановление невозможно."
            )
        config = Config("alembic.ini")
        config.attributes["connection"] = db
        command.upgrade(config, "head")
    deletions.replay(engine)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("bootstrap", help="Создать первого владельца")
    commands.add_parser(
        "flush-deletions", help="Записать удаления в журнал перед копированием"
    )
    restore = commands.add_parser(
        "replay-deletions", help="Применить журнал к отдельной восстановленной базе"
    )
    restore.add_argument("database")
    clean = commands.add_parser("cleanup", help="Удалить данные с истёкшим сроком хранения")
    clean.add_argument("--watch", action="store_true", help="Повторять очистку каждый час")

    for action in ("reset-demo", "grant-history", "revoke-history", "recover-owner"):
        command = commands.add_parser(action)
        command.add_argument("actor", type=UUID)
        if action == "reset-demo":
            command.add_argument("user", type=UUID)

    return parser.parse_args()


def execute_command(db: Connection, args: argparse.Namespace) -> None:
    match args.command:
        case "bootstrap":
            # На стенде две строки приходят из закрытого файла через stdin.
            if sys.stdin.isatty():
                username = input("Логин: ")
                password = getpass("Временный пароль: ")
            else:
                username = input()
                password = input()
            bootstrap(db, username, password)
        case "cleanup":
            cleanup(db)
        case "reset-demo":
            reset_demo(db, args.actor, args.user)
        case "recover-owner":
            recover_owner(db, args.actor, getpass("Новый временный пароль: "))
        case "grant-history" | "revoke-history":
            set_history_access(db, args.actor, args.command == "grant-history")


def main() -> None:
    args = parse_args()
    url = make_url(str(DatabaseSettings().database_url))
    if args.command == "replay-deletions":
        if not args.database.startswith("restore_") or not args.database.isidentifier():
            raise ValueError("Имя отдельной базы должно начинаться с restore_")
        url = url.set(database=args.database)

    engine = create_engine(url, hide_parameters=True, pool_pre_ping=True)
    try:
        if args.command == "replay-deletions":
            restore_database(engine)
        elif args.command == "flush-deletions":
            deletions.flush(engine)
        elif args.command == "cleanup" and args.watch:
            run_cleanup_loop(engine)
        else:
            with engine.begin() as db:
                execute_command(db, args)
            if args.command == "cleanup":
                deletions.flush(engine)
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except EOFError:
        raise SystemExit("Ожидаются логин и пароль на отдельных строках") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
