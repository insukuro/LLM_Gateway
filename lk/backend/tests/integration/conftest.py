import os
import secrets
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from app.main import create_app
from app.workers.maintenance import bootstrap
from dotenv import dotenv_values
from sqlalchemy import URL

from .helpers import ORIGIN, STAND, Session, client, login, temporary_database


@pytest.fixture
def stand(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[STAND]:
    if os.getenv("LK_INTEGRATION") != "1":
        pytest.skip("Требуются контейнеры ЛК")
    monkeypatch.setenv("DELETION_DIR", str(tmp_path))
    env = dotenv_values("../.env")
    admin = URL.create(
        "postgresql+psycopg",
        username="postgres",
        password=env["POSTGRES_PASSWORD"],
        host="127.0.0.1",
        port=55439,
    )
    with temporary_database(admin) as engine:
        name = engine.url.database
        assert name
        monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
        monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:56379/14")
        monkeypatch.setenv("PUBLIC_ORIGIN", ORIGIN)
        config = Config("alembic.ini")
        command.upgrade(config, "001")
        old = secrets.token_urlsafe()
        with engine.begin() as db:
            bootstrap(db, name, old)
        command.upgrade(config, "head")

        # Приложение получает обычные права. Администратор нужен только для тестовых данных.
        user = engine.url.set(username="lk_app", password=env["APP_PASSWORD"])
        monkeypatch.setenv("DATABASE_URL", user.render_as_string(hide_password=False))
        yield create_app(), engine, name, old


@pytest.fixture
def session(stand: STAND) -> Iterator[Session]:
    """Для сценариев, где первый вход и смена пароля уже пройдены."""
    app, engine, name, old = stand
    with client(app) as c:
        uid = login(c, name, old)
        yield Session(c, app, engine, uid)
