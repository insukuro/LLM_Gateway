import json
import re
import secrets
from uuid import uuid4

import pytest
from app.application.accounts import session_key
from app.workers.maintenance import bootstrap
from sqlalchemy import text

from .helpers import ADMIN, AUTH, CHATS, STAND, Session, client


@pytest.mark.parametrize(("mode", "code"), [("true", "DEMO_ON"), ("false", "DEMO_OFF")])
def test_demo_startup_log(
    stand: STAND, capsys: pytest.CaptureFixture[str], mode: str, code: str
) -> None:
    app, *_ = stand
    app.state.settings.demo = mode
    with client(app):
        record = json.loads(capsys.readouterr().out)
        assert record == {"service": "lk", "event": "startup", "code": code}


def test_bootstrap_only_once(stand: STAND) -> None:
    _, engine, name, old = stand
    with (
        pytest.raises(ValueError, match="Первый администратор уже создан"),
        engine.begin() as db,
    ):
        bootstrap(db, name, old)


def test_login(stand: STAND) -> None:
    app, engine, name, old = stand
    new = secrets.token_urlsafe()
    with client(app) as c:
        auth = AUTH + "/"
        login_url = auth + "login"
        me = auth + "me"
        data = {"username": name.upper(), "password": old}
        foreign = {"origin": "https://other"}
        json_headers = {"content-type": "application/json"}
        assert c.get("/health/live").status_code == 200
        assert c.post(login_url, json=data, headers=foreign).status_code == 403
        assert c.post(login_url, content="{", headers=json_headers).status_code == 400
        invalid = c.post(login_url, json={**data, "extra": old})
        assert invalid.status_code == 422 and old not in invalid.text
        other = {**data, "username": uuid4().hex}
        unknown = c.post(login_url, json=other)
        assert unknown.status_code == 401
        wrong = c.post(login_url, json={**data, "password": "wrong"})
        assert wrong.status_code == 401 and wrong.json() == unknown.json()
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
        assert c.post(CHATS, json={"title": "Hi"}, headers=csrf).status_code == 403
        # До смены пароля доступ закрыт ещё до разбора тела запроса.
        malformed = c.post(CHATS, content="{", headers={**csrf, **json_headers})
        assert malformed.status_code == 403
        change = {"old_password": old, "new_password": new}
        assert c.post(auth + "password", json=change).status_code == 403
        assert c.post(auth + "password", json=change, headers=csrf).status_code == 204
        old_session = {"cookie": "gateway_session=" + first_token}
        assert c.get(me, headers=old_session).status_code == 401

        data["password"] = new
        assert c.post(login_url, json=data).status_code == 200
        csrf = {"X-CSRF-Token": c.get(auth + "csrf").json()["csrf_token"]}
        assert c.post(CHATS, json={"title": "Hi"}, headers=csrf).status_code == 201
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


def test_protected_routes_and_openapi(stand: STAND) -> None:
    app, *_ = stand
    paths = app.openapi()["paths"]
    with client(app) as c:
        assert c.post(CHATS, json={"title": "Тест"}).status_code == 401
        for path, methods in paths.items():
            url = re.sub(r"{[^}]+}", "example", path)
            for method, operation in methods.items():
                for code, response_spec in operation["responses"].items():
                    if int(code) >= 400:
                        schema = response_spec["content"]["application/json"]["schema"]
                        assert schema["$ref"] == "#/components/schemas/ErrorEnvelope"

                headers = {
                    p["name"].lower(): p["required"]
                    for p in operation.get("parameters", [])
                    if p["in"] == "header"
                }
                if method == "get" or path == AUTH + "/login":
                    assert "x-csrf-token" not in headers
                else:
                    assert headers["x-csrf-token"]
                if path == ADMIN + "/roles/{role_id}" and method == "put":
                    assert headers["if-match"] and "412" in operation["responses"]
                if path == ADMIN + "/chats/{chat_id}/messages":
                    assert headers["x-audit-reason"]

                if path in {AUTH + "/login", "/health/live"}:
                    continue
                response = c.request(method, url)
                assert response.status_code == 401, (method, path)
                assert response.headers["cache-control"] == "no-store"
                assert response.json()["error"]["code"] == "UNAUTHORIZED"

    # Фронтенд различает новую отправку, повтор и конфликт содержимого.
    assert "ETag" in paths[ADMIN + "/roles"]["get"]["responses"]["200"]["headers"]
    responses = paths[CHATS + "/{chat_id}/requests"]["post"]["responses"]
    expected = {200, 202, 400, 401, 403, 404, 409, 410, 413, 422, 429, 503}
    assert expected <= set(map(int, responses))
    accepted = responses["202"]["content"]["application/json"]["schema"]
    repeated = responses["200"]["content"]["application/json"]["schema"]
    assert accepted["$ref"] == "#/components/schemas/Pending"
    states = repeated["discriminator"]["mapping"]
    assert set(states) == {"pending", "done", "blocked", "failed"}


def test_api_parameters(session: Session) -> None:
    c = session.client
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
    assert c.post(CHATS, json={"title": "duplicate"}, headers=duplicate).status_code == 403
