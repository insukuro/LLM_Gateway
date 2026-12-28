import re
import secrets
from uuid import uuid4

from app.accounts import session_key
from sqlalchemy import text

from .helpers import ADMIN, AUTH, CHATS, STAND, client, login


def test_login(stand: STAND) -> None:
    app, engine, name, old = stand
    new = secrets.token_urlsafe()
    with client(app) as c:
        auth = "/api/v1/auth/"
        login_url = auth + "login"
        me = auth + "me"
        chat = "/api/v1/chats"
        data = {"username": name.upper(), "password": old}
        assert c.get("/health/live").status_code == 200
        assert c.get(me).status_code == 401
        assert c.post(chat, json={"title": "Hi"}).status_code == 401
        assert (
            c.post(login_url, json=data, headers={"origin": "https://other"}).status_code
            == 403
        )
        assert (
            c.post(
                login_url, content="{", headers={"content-type": "application/json"}
            ).status_code
            == 400
        )
        invalid = c.post(login_url, json={**data, "extra": old})
        assert invalid.status_code == 422 and old not in invalid.text
        other = {**data, "username": uuid4().hex}
        unknown = c.post(login_url, json=other)
        assert unknown.status_code == 401
        assert (
            c.post(login_url, json={**data, "password": "wrong"}).json() == unknown.json()
        )
        for _ in range(4):
            assert c.post(login_url, json=other).status_code == 401
        assert c.post(login_url, json=other).status_code == 429
        first = c.post(login_url, json=data)
        assert first.status_code == 200 and first.json()["must_change_password"]
        assert all(
            x in first.headers["set-cookie"] for x in ("HttpOnly", "Secure", "SameSite=lax")
        )
        first_token = c.cookies["gateway_session"]
        assert c.post(login_url, json=data).status_code == 200
        assert first_token != c.cookies["gateway_session"]
        assert c.get(me).headers["cache-control"] == "no-store"
        csrf = {"X-CSRF-Token": c.get(auth + "csrf").json()["csrf_token"]}
        assert c.post(chat, json={"title": "Hi"}, headers=csrf).status_code == 403
        assert (
            c.post(
                chat, content="{", headers={**csrf, "content-type": "application/json"}
            ).status_code
            == 403
        )
        change = {"old_password": old, "new_password": new}
        assert c.post(auth + "password", json=change).status_code == 403
        assert c.post(auth + "password", json=change, headers=csrf).status_code == 204
        assert (
            c.get(me, headers={"cookie": "gateway_session=" + first_token}).status_code
            == 401
        )
        data["password"] = new
        assert c.post(login_url, json=data).status_code == 200
        csrf = {"X-CSRF-Token": c.get(auth + "csrf").json()["csrf_token"]}
        assert c.post(chat, json={"title": "Hi"}, headers=csrf).status_code == 201
        assert c.post(auth + "logout", headers=csrf).status_code == 204
        assert c.get(me).status_code == 401
        assert c.post(login_url, json=data).status_code == 200
        token = c.cookies["gateway_session"]
        assert 0 < app.state.cache.ttl(session_key(token)) <= 1800
        with engine.begin() as db:
            db.execute(text("UPDATE users SET active=false"))
        assert c.get(me).status_code == 401
        app.state.cache.hset(session_key(token), "expires", 0)
        assert c.get(me).status_code == 401 and not app.state.cache.exists(
            session_key(token)
        )


def test_all_protected_routes_require_login(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        paths = app.openapi()["paths"]
        assert sum(len(methods) for methods in paths.values()) == 35
        for path, methods in paths.items():
            if path in {AUTH + "/login", "/health/live"}:
                continue
            url = re.sub(r"{[^}]+}", "example", path)
            for method in methods:
                response = c.request(method, url)
                assert response.status_code == 401, (method, path, response.status_code)
                assert response.headers["cache-control"] == "no-store"
                assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_api_parameters(stand: STAND) -> None:
    app, _, name, old = stand
    with client(app) as c:
        login(c, name, old)
        for path in [
            CHATS + "?extra=yes",
            ADMIN + "/usage?user_ids=other",
            ADMIN + "/alerts?group_by=chat",
            ADMIN + "/usage?limit=1&limit=2",
        ]:
            assert c.get(path).status_code == 422
        filters = {
            "from": "2026-01-01T00:00:00Z",
            "to": "2026-02-01T00:00:00Z",
            "limit": "1",
        }
        assert c.get(ADMIN + "/usage", params=filters).status_code == 200
        duplicate = [("X-CSRF-Token", c.headers["X-CSRF-Token"]), ("X-CSRF-Token", "wrong")]
        assert (
            c.post(CHATS, json={"title": "duplicate"}, headers=duplicate).status_code == 403
        )
