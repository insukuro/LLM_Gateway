import os
import secrets
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.main import create_app
from app.maintenance import bootstrap
from dotenv import dotenv_values
from fastapi import FastAPI
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine


@pytest.fixture
def stand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[FastAPI, Engine, str, str]]:
    if os.getenv("LK_INTEGRATION") != "1":
        pytest.skip("Требуются контейнеры ЛК")
    monkeypatch.setenv("DELETION_DIR", str(tmp_path))
    env = dotenv_values("../.env")
    prefix = "postgresql+psycopg://"
    admin = f"{prefix}postgres:{env['POSTGRES_PASSWORD']}@127.0.0.1:55439/"
    name = "test_" + uuid4().hex
    root = create_engine(admin + "postgres", isolation_level="AUTOCOMMIT")
    with root.connect() as db:
        db.execute(text(f"CREATE DATABASE {name}"))
    engine = create_engine(admin + name)
    try:
        origin = "https://localhost"
        monkeypatch.setenv("DATABASE_URL", admin + name)
        monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:56379/14")
        monkeypatch.setenv("PUBLIC_ORIGIN", origin)
        command.upgrade(Config("alembic.ini"), "001")
        old = secrets.token_urlsafe()
        with engine.begin() as db:
            bootstrap(db, name, old)
        with (
            pytest.raises(ValueError, match="Первый администратор уже создан"),
            engine.begin() as db,
        ):
            bootstrap(db, name, old)
        command.upgrade(Config("alembic.ini"), "head")
        monkeypatch.setenv(
            "DATABASE_URL", f"{prefix}lk_app:{env['APP_PASSWORD']}@127.0.0.1:55439/{name}"
        )
        app = create_app()
        yield app, engine, name, old
    finally:
        engine.dispose()
        with root.connect() as db:
            db.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        root.dispose()
