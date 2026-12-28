"""Управление пользователями, роли и аудит."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from app.api import admin
from app.maintenance import set_history_access
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .helpers import (
    ADMIN,
    AUTH,
    BASE,
    CHATS,
    RESULT,
    ROLES,
    STAND,
    USERS,
    client,
    login,
    mock_router,
    run_delivery_step,
)


def test_access_and_revocation(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        sent = mock_router(app)
        uid = login(c, name, old)
        assert c.patch(USERS + "/" + uid, json={"active": False}).status_code == 403
        role = dict(
            name="reader",
            position=1,
            permissions={
                p: "allow"
                for p in (
                    "chat.create",
                    "chat.read_own",
                    "chat.send",
                    "model.use",
                    "model.auto",
                )
            },
        )
        assert (
            c.post(
                ROLES, json={**role, "permissions": {"chat.read_any": "allow"}}
            ).status_code
            == 403
        )
        r = c.post(ROLES, json=role)
        assert r.status_code == 201
        rid = r.json()["role_id"]
        other = c.post(ROLES, json={**role, "position": 2, "name": "second"})
        assert other.status_code == 201
        etag = c.get(ROLES).headers["ETag"]
        role["position"] = 2

        def move_role(new_name: str) -> int:
            data = {**role, "name": new_name}
            response = c.put(ROLES + "/" + rid, headers={"If-Match": etag}, json=data)
            return response.status_code

        # Обе формы открыты с одной версией. Сохраниться должна только одна.
        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(move_role, ["first", "reader"])) == [200, 412]
        assert [x["position"] for x in c.get(ROLES).json()["items"]] == [0, 1, 2, 1000]
        temp = secrets.token_urlsafe()
        uname = uuid4().hex
        created = c.post(
            USERS, json=dict(username=uname, temporary_password=temp, role_ids=[rid])
        )
        assert created.status_code == 201
        target = created.json()["user_id"]
        member = client(app)
        login(member, uname, temp)
        assert member.get(USERS).status_code == 403
        cursor = c.get(USERS + "?limit=1").json()["next_cursor"]
        assert c.get(USERS, params=dict(cursor=cursor)).status_code == 200
        assert c.get(ROLES, params=dict(cursor=cursor)).status_code == 422
        cid = member.post(CHATS, json={"title": "Test"}).json()["chat_id"]
        url = CHATS + "/" + cid
        assert c.get(url).status_code == 404
        assert member.patch(url, json={"title": "New"}).status_code == 200
        assert member.get(CHATS).json()["items"][0]["title"] == "New"
        assert (
            member.post(url + "/requests", json=dict(request_id="r", text="hi")).status_code
            == 202
        )
        assert member.get(RESULT + "r").status_code == 200
        assert c.get(RESULT + "r").status_code == 404
        model_rules = ADMIN + "/models/demo/overrides"
        deny_model = dict(
            subject_id=target, subject_type="user", permissions={"model.use": "deny"}
        )
        assert c.put(model_rules, json={"items": [deny_model]}).status_code == 200
        assert member.get(BASE + "/models").json() == {"models": []}
        another = member.post(CHATS, json={"title": "Test"}).json()["chat_id"]
        direct = dict(
            request_id="denied",
            text="test",
            model_preference=dict(mode="required", model_id="demo"),
        )
        assert member.post(f"{CHATS}/{another}/requests", json=direct).status_code == 403
        assert c.put(model_rules, json={"items": []}).status_code == 200
        rules = ADMIN + "/chats/" + cid + "/overrides"
        deny = dict(
            subject_id=target, subject_type="user", permissions={"chat.read_own": "deny"}
        )
        assert c.put(rules, json={"items": [deny]}).status_code == 200
        assert member.get(RESULT + "r").status_code == 403
        run_delivery_step(app)
        assert sent == []
        assert c.put(rules, json={"items": []}).status_code == 200
        assert member.get(RESULT + "r").json()["status"] == "failed"
        assert c.patch(USERS + "/" + target, json={"active": False}).status_code == 200
        assert member.get(RESULT + "r").status_code == 401
        assert any(
            e["outcome"] == "denied" for e in c.get(ADMIN + "/audit").json()["items"]
        )
        member.close()


def rights_version(engine: Engine) -> int:
    with engine.connect() as db:
        return int(db.execute(text("SELECT version FROM rbac_revision")).scalar_one())


def test_overrides_preserve_role_version(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        login(c, name, old)
        role = dict(name="reader", position=1, permissions={"chat.create": "allow"})
        rid = c.post(ROLES, json=role).json()["role_id"]
        etag = c.get(ROLES).headers["ETag"]
        version = rights_version(engine)
        rules = ADMIN + "/models/demo/overrides"

        assert c.put(rules, json={"items": []}).status_code == 200
        assert rights_version(engine) == version
        rule = dict(subject_type="role", subject_id=rid, permissions={"model.use": "deny"})
        for _ in range(2):
            assert c.put(rules, json={"items": [rule]}).status_code == 200
            assert rights_version(engine) == version + 1
            assert c.get(ROLES).headers["ETag"] == etag

        # Сохранить форму можно, пока другой администратор не изменил сами роли.
        role["name"] = "editor"
        headers = {"If-Match": etag}
        assert c.put(ROLES + "/" + rid, headers=headers, json=role).status_code == 200
        assert c.put(ROLES + "/" + rid, headers=headers, json=role).status_code == 412
        updated = c.get(ROLES).headers["ETag"]
        assert (
            c.put(ROLES + "/" + rid, headers={"If-Match": updated}, json=role).status_code
            == 200
        )
        assert c.get(ROLES).headers["ETag"] == updated
        assert c.delete(ROLES + "/" + rid).status_code == 204
        assert c.get(ROLES).headers["ETag"] != updated
        assert c.get(rules).json()["items"] == []


def test_account_changes_preserve_role_version(stand: STAND) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        login(c, name, old)
        role = dict(name="reader", position=1, permissions={"chat.create": "allow"})
        rid = c.post(ROLES, json=role).json()["role_id"]
        temporary = secrets.token_urlsafe()
        account = dict(username=uuid4().hex, temporary_password=temporary, role_ids=[])
        target = USERS + "/" + c.post(USERS, json=account).json()["user_id"]
        etag = c.get(ROLES).headers["ETag"]

        reset = {"temporary_password": secrets.token_urlsafe()}
        assert c.post(target + "/password", json=reset).status_code == 204
        assert c.get(ROLES).headers["ETag"] == etag
        assert c.patch(target, json={"active": False}).status_code == 200
        assert c.patch(target, json={"active": True}).status_code == 200
        assert c.get(ROLES).headers["ETag"] == etag

        # Сохранение формы, открытой до сброса пароля, не должно дать ложный 412.
        role["name"] = "updated"
        assert (
            c.put(ROLES + "/" + rid, headers={"If-Match": etag}, json=role).status_code
            == 200
        )
        updated = c.get(ROLES).headers["ETag"]
        assert updated != etag
        version = rights_version(engine)
        for _ in range(2):
            assert c.patch(target, json={"role_ids": [rid]}).status_code == 200
            assert rights_version(engine) == version + 1
            assert c.get(ROLES).headers["ETag"] == updated


def test_early_checks_and_audit(stand: STAND) -> None:
    app, engine, name, old = stand
    path = ADMIN + "/models/demo/overrides"
    headers = {"content-type": "application/json"}
    with client(app) as c:
        assert c.put(path, content="{", headers=headers).status_code == 401
        assert (
            c.post(
                AUTH + "/login", content="{", headers={**headers, "origin": "https://other"}
            ).status_code
            == 403
        )
        uid = login(c, name, old)
        assert (
            c.put(
                path, content="{", headers={**headers, "X-CSRF-Token": "wrong"}
            ).status_code
            == 403
        )
        assert c.put(path, content="{", headers=headers).status_code == 400
        assert c.put(path, json={"items": []}).status_code == 200
        with engine.begin() as db:
            set_history_access(db, UUID(uid), True)
        missing = str(uuid4())
        assert (
            c.get(
                ADMIN + "/chats/" + missing + "/messages",
                headers={"X-Audit-Reason": "COMPLIANCE"},
            ).status_code
            == 404
        )
        with engine.connect() as db:
            assert db.scalars(
                text(
                    "SELECT outcome FROM audit_log WHERE target_id='demo' ORDER BY occurred_at"
                )
            ).all() == ["denied", "denied", "allowed"]
            assert db.scalars(
                text("SELECT outcome FROM audit_log WHERE target_id=:id"), {"id": missing}
            ).all() == ["denied"]


@pytest.mark.parametrize(("error", "status"), [(SQLAlchemyError, 503), (RuntimeError, 500)])
def test_admin_failure_is_not_denial(
    stand: STAND, monkeypatch: pytest.MonkeyPatch, error: type[Exception], status: int
) -> None:
    app, engine, name, old = stand

    def unavailable(*args: Any, **kwargs: Any) -> None:
        raise error()

    with client(app) as c:
        login(c, name, old)
        monkeypatch.setattr(admin, "authorize", unavailable)
        assert c.get(ROLES).status_code == status
        with engine.connect() as db:
            assert (
                db.scalars(text("SELECT outcome FROM audit_log WHERE action='roles'")).all()
                == []
            )


def test_audit_cursor(stand: STAND) -> None:
    """Само чтение добавляет строку в журнал, но не сдвигает следующую страницу."""
    app, engine, name, old = stand
    with client(app) as c:
        login(c, name, old)
        with engine.connect() as db:
            expected = list(
                db.scalars(
                    text("SELECT id::text FROM audit_log ORDER BY occurred_at DESC,id DESC")
                )
            )
        params = {"limit": "1"}
        for expected_id in expected:
            page = c.get(ADMIN + "/audit", params=params).json()
            assert [item["audit_id"] for item in page["items"]] == [expected_id]
            params["cursor"] = page["next_cursor"]
        assert params["cursor"] is None


def test_reports_and_audit(stand: STAND, monkeypatch: pytest.MonkeyPatch) -> None:
    app, engine, name, old = stand
    with client(app) as c:
        mock_router(app)
        uid = login(c, name, old)
        cid = c.post(CHATS, json={"title": "Test"}).json()["chat_id"]
        url = CHATS + "/" + cid
        assert (
            c.post(
                url + "/requests", json=dict(request_id="first", text="private")
            ).status_code
            == 202
        )
        history = ADMIN + "/chats/" + cid + "/messages"
        headers = {"X-Audit-Reason": "SECURITY_REVIEW"}
        assert c.get(history, headers=headers).status_code == 403
        with engine.begin() as db:
            set_history_access(db, UUID(uid), True)
        assert c.get(history).status_code == 422
        duplicate = [("X-Audit-Reason", "COMPLIANCE"), ("X-Audit-Reason", "SUPPORT_CASE")]
        assert c.get(history, headers=duplicate).status_code == 422

        # Независимое соединение видит только уже зафиксированную запись.
        original = admin.message_page

        def audited_page(*args: Any) -> Any:
            with engine.connect() as observer:
                assert (
                    observer.scalar(
                        text("""
                    SELECT count(*) FROM audit_log
                    WHERE action='read_history' AND target_id=:id AND outcome='allowed'
                      AND reason_code='SECURITY_REVIEW'
                """),
                        {"id": cid},
                    )
                    == 1
                )
            return original(*args)

        monkeypatch.setattr(admin, "message_page", audited_page)
        assert c.get(history, headers=headers).json()["items"][0]["content"] == "private"
        with app.state.engine.begin() as db:
            assert not db.scalar(
                text(
                    "SELECT has_table_privilege('audit_log','UPDATE') OR has_table_privilege('audit_log','DELETE')"
                )
            )
        with engine.begin() as db:
            db.execute(text("REVOKE INSERT ON audit_log FROM lk_app"))
        failure = c.get(history, headers=headers)
        assert failure.status_code == 503 and "private" not in failure.text
        with engine.begin() as db:
            db.execute(text("GRANT INSERT ON audit_log TO lk_app"))
            set_history_access(db, UUID(uid), False)
        assert c.get(history, headers=headers).status_code == 403
