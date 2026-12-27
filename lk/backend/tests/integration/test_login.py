import secrets
from uuid import uuid4

from app.accounts import session_key
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine


def test_login(stand: tuple[FastAPI, Engine, str, str]) -> None:
    app, engine, name, old = stand
    new = secrets.token_urlsafe()
    origin = "https://localhost"
    with TestClient(app, base_url=origin, headers={"Origin": origin}) as c:
        auth = "/api/v1/auth/"
        login = auth + "login"
        me = auth + "me"
        chat = "/api/v1/chats"
        data = {"username": name.upper(), "password": old}
        assert c.get("/health/live").status_code == 200
        assert c.get(me).status_code == 401
        assert c.post(chat, json={"title": "Hi"}).status_code == 401
        assert (
            c.post(login, json=data, headers={"origin": "https://other"}).status_code == 403
        )
        assert (
            c.post(
                login, content="{", headers={"content-type": "application/json"}
            ).status_code
            == 400
        )
        invalid = c.post(login, json={**data, "extra": old})
        assert invalid.status_code == 422 and old not in invalid.text
        other = {**data, "username": uuid4().hex}
        unknown = c.post(login, json=other)
        assert unknown.status_code == 401
        assert c.post(login, json={**data, "password": "wrong"}).json() == unknown.json()
        for _ in range(4):
            assert c.post(login, json=other).status_code == 401
        assert c.post(login, json=other).status_code == 429
        first = c.post(login, json=data)
        assert first.status_code == 200 and first.json()["must_change_password"]
        assert all(
            x in first.headers["set-cookie"] for x in ("HttpOnly", "Secure", "SameSite=lax")
        )
        first_token = c.cookies["gateway_session"]
        assert c.post(login, json=data).status_code == 200
        assert first_token != c.cookies["gateway_session"]
        assert c.get(me).headers["cache-control"] == "no-store"
        csrf = {"X-CSRF-Token": c.get(auth + "csrf").json()["csrf_token"]}
        assert c.post(chat, json={"title": "Hi"}, headers=csrf).status_code == 403
        change = {"old_password": old, "new_password": new}
        assert c.post(auth + "password", json=change).status_code == 403
        assert c.post(auth + "password", json=change, headers=csrf).status_code == 204
        assert (
            c.get(me, headers={"cookie": "gateway_session=" + first_token}).status_code
            == 401
        )
        data["password"] = new
        assert c.post(login, json=data).status_code == 200
        csrf = {"X-CSRF-Token": c.get(auth + "csrf").json()["csrf_token"]}
        assert c.post(chat, json={"title": "Hi"}, headers=csrf).status_code == 201
        assert c.post(auth + "logout", headers=csrf).status_code == 204
        assert c.get(me).status_code == 401
        assert c.post(login, json=data).status_code == 200
        token = c.cookies["gateway_session"]
        assert 0 < app.state.cache.ttl(session_key(token)) <= 1800
        with engine.begin() as db:
            db.execute(text("UPDATE users SET active=false"))
        assert c.get(me).status_code == 401
        app.state.cache.hset(session_key(token), "expires", 0)
        assert c.get(me).status_code == 401 and not app.state.cache.exists(
            session_key(token)
        )
