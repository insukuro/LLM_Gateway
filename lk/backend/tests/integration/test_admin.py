"""Управление пользователями, роли и аудит."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from app.api.v1 import admin
from app.workers.maintenance import set_history_access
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
    Session,
    client,
    create_chat,
    login,
    mock_router,
    run_delivery,
)


def test_access_and_revocation(session: Session) -> None:
    c = session.client
    sent = mock_router(session.app)
    assert c.patch(f"{USERS}/{session.user_id}", json={"active": False}).status_code == 403
    grants = ["chat.create", "chat.read_own", "chat.send", "model.use", "model.auto"]
    role = dict(name="reader", position=1, permissions=dict.fromkeys(grants, "allow"))
    forbidden = {**role, "permissions": {"chat.read_any": "allow"}}
    assert c.post(ROLES, json=forbidden).status_code == 403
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

    uname, temp = uuid4().hex, secrets.token_urlsafe()
    account = dict(username=uname, temporary_password=temp, role_ids=[rid])
    created = c.post(USERS, json=account)
    assert created.status_code == 201
    target = created.json()["user_id"]
    member = client(session.app)
    login(member, uname, temp)
    assert member.get(USERS).status_code == 403
    cursor = c.get(USERS + "?limit=1").json()["next_cursor"]
    assert c.get(USERS, params=dict(cursor=cursor)).status_code == 200
    assert c.get(ROLES, params=dict(cursor=cursor)).status_code == 422

    cid = create_chat(member)
    url = CHATS + "/" + cid
    assert c.get(url).status_code == 404
    assert member.patch(url, json={"title": "New"}).status_code == 200
    assert member.get(CHATS).json()["items"][0]["title"] == "New"
    command = dict(request_id="r", text="hi")
    assert member.post(url + "/requests", json=command).status_code == 202
    assert member.get(RESULT + "r").status_code == 200
    assert c.get(RESULT + "r").status_code == 404

    model_rules = ADMIN + "/models/demo/overrides"
    subject = dict(subject_id=target, subject_type="user")
    deny_model = dict(**subject, permissions={"model.use": "deny"})
    assert c.put(model_rules, json={"items": [deny_model]}).status_code == 200
    assert member.get(BASE + "/models").json() == {"models": []}
    another = create_chat(member)
    direct = dict(
        request_id="denied",
        text="test",
        model_preference=dict(mode="required", model_id="demo"),
    )
    assert member.post(f"{CHATS}/{another}/requests", json=direct).status_code == 403
    assert c.put(model_rules, json={"items": []}).status_code == 200

    # Воркер должен заметить отзыв прав до отправки уже принятого сообщения.
    rules = f"{ADMIN}/chats/{cid}/overrides"
    deny = dict(**subject, permissions={"chat.read_own": "deny"})
    assert c.put(rules, json={"items": [deny]}).status_code == 200
    assert member.get(RESULT + "r").status_code == 403
    run_delivery(session.app)
    assert sent == []
    assert c.put(rules, json={"items": []}).status_code == 200
    assert member.get(RESULT + "r").json()["status"] == "failed"
    assert c.patch(USERS + "/" + target, json={"active": False}).status_code == 200
    assert member.get(RESULT + "r").status_code == 401
    assert any(e["outcome"] == "denied" for e in c.get(ADMIN + "/audit").json()["items"])
    member.close()


def rights_version(engine: Engine) -> int:
    with engine.connect() as db:
        return int(db.execute(text("SELECT version FROM rbac_revision")).scalar_one())


def test_role_version_and_access_cache(session: Session) -> None:
    """Изменения доступа обновляют кэш, а ETag меняется только при правке самих ролей."""
    c = session.client
    role = dict(name="reader", position=1, permissions={"chat.create": "allow"})
    rid = c.post(ROLES, json=role).json()["role_id"]
    account = dict(
        username=uuid4().hex, temporary_password=secrets.token_urlsafe(), role_ids=[]
    )
    target = USERS + "/" + c.post(USERS, json=account).json()["user_id"]
    etag = c.get(ROLES).headers["ETag"]

    reset = {"temporary_password": secrets.token_urlsafe()}
    assert c.post(target + "/password", json=reset).status_code == 204
    for active in (False, True):
        assert c.patch(target, json={"active": active}).status_code == 200
    assert c.get(ROLES).headers["ETag"] == etag

    rules = ADMIN + "/models/demo/overrides"
    version = rights_version(session.engine)
    assert c.put(rules, json={"items": []}).status_code == 200
    assert rights_version(session.engine) == version
    rule = dict(subject_type="role", subject_id=rid, permissions={"model.use": "deny"})

    # При повторном сохранении тех же данных версия прав не растёт.
    for _ in range(2):
        assert c.put(rules, json={"items": [rule]}).status_code == 200
        assert rights_version(session.engine) == version + 1
    for _ in range(2):
        assert c.patch(target, json={"role_ids": [rid]}).status_code == 200
        assert rights_version(session.engine) == version + 2
    assert c.get(ROLES).headers["ETag"] == etag

    url = f"{ROLES}/{rid}"
    role["name"] = "editor"
    headers = {"If-Match": etag}
    assert c.put(url, headers=headers, json=role).status_code == 200
    assert c.put(url, headers=headers, json=role).status_code == 412
    updated = c.get(ROLES).headers["ETag"]
    assert updated != etag
    assert c.put(url, headers={"If-Match": updated}, json=role).status_code == 200
    assert c.get(ROLES).headers["ETag"] == updated
    assert c.delete(url).status_code == 204
    assert c.get(ROLES).headers["ETag"] != updated
    assert c.get(rules).json()["items"] == []


def test_early_checks_and_audit(stand: STAND) -> None:
    app, engine, name, old = stand
    path = ADMIN + "/models/demo/overrides"
    headers = {"content-type": "application/json"}
    with client(app) as c:
        assert c.put(path, content="{", headers=headers).status_code == 401
        foreign = {**headers, "origin": "https://other"}
        assert c.post(AUTH + "/login", content="{", headers=foreign).status_code == 403
        uid = login(c, name, old)
        invalid_csrf = {**headers, "X-CSRF-Token": "wrong"}
        assert c.put(path, content="{", headers=invalid_csrf).status_code == 403
        assert c.put(path, content="{", headers=headers).status_code == 400
        assert c.put(path, json={"items": []}).status_code == 200
        with engine.begin() as db:
            set_history_access(db, UUID(uid), True)
        missing = str(uuid4())
        history = f"{ADMIN}/chats/{missing}/messages"
        reason = {"X-Audit-Reason": "COMPLIANCE"}
        assert c.get(history, headers=reason).status_code == 404

        outcomes = text(
            "SELECT outcome FROM audit_log WHERE target_id=:id ORDER BY occurred_at"
        )
        with engine.connect() as db:
            actual = db.scalars(outcomes, {"id": "demo"}).all()
            assert actual == ["denied", "denied", "allowed"]
            assert db.scalars(outcomes, {"id": missing}).all() == ["denied"]


@pytest.mark.parametrize(("error", "status"), [(SQLAlchemyError, 503), (RuntimeError, 500)])
def test_admin_failure_is_not_denial(
    session: Session, monkeypatch: pytest.MonkeyPatch, error: type[Exception], status: int
) -> None:
    c = session.client

    def unavailable(*args: Any, **kwargs: Any) -> None:
        raise error()

    monkeypatch.setattr(admin, "authorize", unavailable)
    assert c.get(ROLES).status_code == status
    with session.engine.connect() as db:
        assert not db.scalar(text("SELECT count(*) FROM audit_log WHERE action='roles'"))


def test_audit_cursor(session: Session) -> None:
    """Само чтение добавляет строку в журнал, но не сдвигает следующую страницу."""
    c = session.client
    with session.engine.connect() as db:
        query = text("SELECT id::text FROM audit_log ORDER BY occurred_at DESC, id DESC")
        expected = db.scalars(query).all()
        assert expected
    params = {"limit": "1"}
    for expected_id in expected:
        page = c.get(ADMIN + "/audit", params=params).json()
        assert [item["audit_id"] for item in page["items"]] == [expected_id]
        params["cursor"] = page["next_cursor"]
    assert params["cursor"] is None


def test_reports_and_audit(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    c = session.client
    mock_router(session.app)
    uid = session.user_id
    cid = create_chat(c)
    data = dict(request_id="first", text="private")
    assert c.post(f"{CHATS}/{cid}/requests", json=data).status_code == 202
    history = ADMIN + "/chats/" + cid + "/messages"
    headers = {"X-Audit-Reason": "SECURITY_REVIEW"}
    assert c.get(history, headers=headers).status_code == 403
    with session.engine.begin() as db:
        set_history_access(db, UUID(uid), True)
    assert c.get(history).status_code == 422
    duplicate = [("X-Audit-Reason", "COMPLIANCE"), ("X-Audit-Reason", "SUPPORT_CASE")]
    assert c.get(history, headers=duplicate).status_code == 422

    # Независимое соединение видит только уже зафиксированную запись.
    original = admin.message_page

    def audited_page(*args: Any) -> Any:
        query = text("""
            SELECT count(*) FROM audit_log
            WHERE action='read_history' AND target_id=:id AND outcome='allowed'
              AND reason_code='SECURITY_REVIEW'
        """)
        with session.engine.connect() as observer:
            assert observer.scalar(query, {"id": cid}) == 1
        return original(*args)

    monkeypatch.setattr(admin, "message_page", audited_page)
    assert c.get(history, headers=headers).json()["items"][0]["content"] == "private"
    with session.app.state.engine.connect() as db:
        for action in ("UPDATE", "DELETE"):
            assert not db.scalar(
                text("SELECT has_table_privilege('audit_log', :action)"), {"action": action}
            )
    with session.engine.begin() as db:
        db.execute(text("REVOKE INSERT ON audit_log FROM lk_app"))
    failure = c.get(history, headers=headers)
    assert failure.status_code == 503 and "private" not in failure.text
    with session.engine.begin() as db:
        db.execute(text("GRANT INSERT ON audit_log TO lk_app"))
        set_history_access(db, UUID(uid), False)
    assert c.get(history, headers=headers).status_code == 403
