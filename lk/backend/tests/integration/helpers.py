"""Общие адреса, вход в ЛК и имитация ответов Router."""

import secrets
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import uuid4

import httpx
from app.workers.delivery import tick
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Engine
from stubs.router import Snapshot, make_operation

ORIGIN = "https://localhost"
BASE = "/api/v1"
ADMIN = BASE + "/admin"
AUTH = BASE + "/auth"
CHATS = BASE + "/chats"
ROLES = ADMIN + "/roles"
USERS = ADMIN + "/users"
RESULT = BASE + "/requests/"
STAND = tuple[FastAPI, Engine, str, str]


@contextmanager
def temporary_database(url: URL) -> Iterator[Engine]:
    """База создаётся отдельно для каждого теста и для проверки восстановления."""
    name = "test_" + uuid4().hex
    root = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    engine = create_engine(url.set(database=name))
    try:
        with root.connect() as db:
            db.execute(text(f"CREATE DATABASE {name}"))
            try:
                yield engine
            finally:
                engine.dispose()
                db.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    finally:
        root.dispose()


@dataclass
class Session:
    client: TestClient
    app: FastAPI
    engine: Engine
    user_id: str


def create_chat(c: TestClient | httpx.Client, title: str = "Тест") -> str:
    response = c.post(CHATS, json={"title": title})
    assert response.status_code == 201
    return str(response.json()["chat_id"])


def set_csrf(c: TestClient | httpx.Client) -> None:
    c.headers["X-CSRF-Token"] = c.get(AUTH + "/csrf").json()["csrf_token"]


def login(
    c: TestClient | httpx.Client, name: str, old: str, *, new_password: str | None = None
) -> str:
    data = {"username": name, "password": old}
    first = c.post(AUTH + "/login", json=data)
    assert first.status_code == 200
    set_csrf(c)
    data["password"] = new_password or secrets.token_urlsafe()
    change = dict(old_password=old, new_password=data["password"])
    assert c.post(AUTH + "/password", json=change).status_code == 204
    assert c.post(AUTH + "/login", json=data).status_code == 200
    set_csrf(c)
    return str(first.json()["user_id"])


def client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url=ORIGIN, headers={"origin": ORIGIN})


def mock_router(
    app: FastAPI, on_submit: Callable[[Snapshot], httpx.Response] | None = None
) -> list[Snapshot]:
    """Проверяем каждую отправку по схеме Router. Для сбоев можно подменить ответ POST."""
    sent: list[Snapshot] = []

    def router(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v1/models":
            model = dict(
                model_id="demo",
                provider_id="stub",
                display_name="Demo",
                available=True,
                context_window=None,
                max_output_tokens=None,
            )
            return httpx.Response(200, json={"models": [model]})

        if req.method == "POST":
            body = Snapshot.model_validate_json(req.content)
            sent.append(body)
            if on_submit:
                return on_submit(body)
            if body.text == "lost" and len(sent) == 1:
                raise httpx.ReadTimeout("timeout")
            pending = dict(
                request_id=str(body.request_id), chat_id=body.chat_id, status="pending"
            )
            return httpx.Response(202, json=pending)

        request_id = req.url.path.split("/")[-1]
        job = next(j for j in sent if str(j.request_id) == request_id)
        if job.text == "expired":
            return httpx.Response(410)
        model_id = "demo-block" if job.text == "blocked" else "demo"
        result = make_operation(job, model_id).result
        return httpx.Response(200, json=result.model_dump(mode="json"))

    app.state.http.close()
    app.state.http = httpx.Client(
        transport=httpx.MockTransport(router), base_url="https://router"
    )
    return sent


def run_delivery(app: FastAPI, *, steps: int = 1) -> None:
    """Сдвигаем срок аренды перед каждым шагом, чтобы не ждать повтора в реальном времени."""
    for _ in range(steps):
        with app.state.engine.begin() as db:
            db.execute(
                text("UPDATE requests SET lease_until=now() WHERE delivery_state='pending'")
            )
        tick(app.state.engine, app.state.http, app.state.settings)
