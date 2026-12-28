"""Общие адреса, вход в ЛК и имитация ответов Router."""

import json
import secrets
from typing import Any

import httpx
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


def login(
    c: TestClient | httpx.Client, name: str, old: str, *, new_password: str | None = None
) -> str:
    data = {"username": name, "password": old}
    first = c.post(AUTH + "/login", json=data)
    assert first.status_code == 200
    c.headers["X-CSRF-Token"] = c.get(AUTH + "/csrf").json()["csrf_token"]
    data["password"] = new_password or secrets.token_urlsafe()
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


def mock_router(app: FastAPI) -> list[dict[str, Any]]:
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


def run_delivery_step(app: FastAPI) -> None:
    with app.state.engine.begin() as db:
        db.execute(
            text("UPDATE requests SET lease_until=now() WHERE delivery_state='pending'")
        )
    tick(app.state.engine, app.state.http, app.state.settings)
