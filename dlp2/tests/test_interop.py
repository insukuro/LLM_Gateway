import pytest
from fastapi.testclient import TestClient

import app.main as main


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DATABASE_PATH", tmp_path / "checks.sqlite3")
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "test-only-secret")
    # Entering TestClient runs FastAPI lifespan and initializes SQLite.
    with TestClient(main.app) as test_client:
        yield test_client


def _headers():
    return {"Authorization": "Bearer test-only-secret"}


def test_k2_mask_and_get_are_idempotent(client):
    payload = {
        "request_id": "req-1",
        "fragments": [
            {"id": "first", "text": "Email user@example.com"},
            {"id": "second", "text": "Plain text"},
        ],
    }

    created = client.post("/interop/v1/check", json=payload, headers=_headers())
    assert created.status_code == 202
    assert created.json() == {"request_id": "req-1", "status": "pending"}

    first_get = client.get("/interop/v1/check/req-1", headers=_headers())
    assert first_get.status_code == 200
    body = first_get.json()
    assert body["status"] == "done"
    assert body["verdict"] == "mask"
    assert [fragment["id"] for fragment in body["fragments"]] == ["first", "second"]
    assert "user@example.com" not in body["fragments"][0]["text"]
    assert body["incident"] == {"detected": True, "entity_counts": {"email": 1}}
    assert body["expires_at"].endswith("Z")

    repeated = client.post("/interop/v1/check", json=payload, headers=_headers())
    fetched = client.get("/interop/v1/check/req-1", headers=_headers())
    assert repeated.status_code == 200
    assert repeated.json() == body
    assert fetched.json() == body


def test_k2_counterparty_is_not_block(client):
    """Чёрный список и block удалены: текст проходит без block."""
    response = client.post(
        "/interop/v1/check",
        json={
            "request_id": "req-cp",
            "fragments": [{"id": "f1", "text": "ООО Рогатые Копыта"}],
        },
        headers=_headers(),
    )
    assert response.status_code == 202
    result = client.get("/interop/v1/check/req-cp", headers=_headers()).json()
    assert result["status"] == "done"
    assert result["verdict"] != "block"
    assert result["fragments"]
    assert result["fragments"][0]["id"] == "f1"


def test_k2_duplicate_fragment_ids_rejected(client):
    response = client.post(
        "/interop/v1/check",
        json={
            "request_id": "req-dup",
            "fragments": [
                {"id": "same", "text": "one"},
                {"id": "same", "text": "two"},
            ],
        },
        headers=_headers(),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_k2_conflicting_payload_rejected(client):
    first = {
        "request_id": "req-conflict",
        "fragments": [{"id": "f1", "text": "first"}],
    }
    second = {
        "request_id": "req-conflict",
        "fragments": [{"id": "f1", "text": "changed"}],
    }
    assert client.post("/interop/v1/check", json=first, headers=_headers()).status_code == 202
    response = client.post("/interop/v1/check", json=second, headers=_headers())
    assert response.status_code == 409


def test_k2_authentication_fails_closed(client):
    payload = {
        "request_id": "req-auth",
        "fragments": [{"id": "f1", "text": "safe"}],
    }
    assert client.post("/interop/v1/check", json=payload).status_code == 401
    assert client.post(
        "/interop/v1/check",
        json=payload,
        headers={"Authorization": "Bearer wrong"},
    ).status_code == 401


def test_k2_unknown_request_is_404(client):
    response = client.get("/interop/v1/check/unknown", headers=_headers())
    assert response.status_code == 404

