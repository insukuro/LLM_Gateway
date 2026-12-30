import hashlib
import hmac
import json

from fastapi.testclient import TestClient
from pydantic import SecretStr

import app.main as main
from app.api_models import CheckRequest
from app.core.auth import hmac_key
from app.tasks.fingerprint import fingerprint
from app.tasks.service import WorkItem
from app.tasks.store import TaskStore, Tombstone
from tests.helpers import FakeClock, wait_done


def request(fragments):
    return CheckRequest.model_validate({"request_id": "id", "fragments": fragments})


def test_hmac_canonical_and_configured(monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_HMAC_KEY", SecretStr("a" * 32))
    key = hmac_key(main.settings)
    assert key == b"a" * 32
    fragments = [{"id": "a", "text": "текст|x"}, {"id": "b", "text": '["y"]'}]
    original = request(fragments)
    encoded = json.dumps(
        [["a", "текст|x"], ["b", '["y"]']], ensure_ascii=False, separators=(",", ":")
    ).encode()
    digest = fingerprint(original, key)
    assert digest == hmac.new(key, encoded, hashlib.sha256).hexdigest()
    assert digest != hashlib.sha256(encoded).hexdigest()
    assert digest == fingerprint(request(fragments), key)
    assert digest != fingerprint(request([{**fragments[0], "text": "other"}, fragments[1]]), key)
    assert digest != fingerprint(request(list(reversed(fragments))), key)
    assert digest != fingerprint(request([{**fragments[0], "id": "other"}, fragments[1]]), key)
    assert digest != fingerprint(original, b"b" * 32)
    assert fingerprint(request([{"id": "a|b", "text": "c"}]), key) != fingerprint(
        request([{"id": "a", "text": "b|c"}]), key
    )


def test_missing_hmac_key_disables_readiness_and_creation(monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "test-token")
    monkeypatch.setattr(main.settings, "DLP_HMAC_KEY", None)
    with TestClient(main.app) as client:
        assert client.get("/health/ready").status_code == 503
        response = client.post(
            "/interop/v1/check",
            headers={"Authorization": "Bearer test-token"},
            json={"request_id": "r", "fragments": [{"id": "f", "text": "private"}]},
        )
        assert response.status_code == 503


def test_store_and_work_item_do_not_retain_input():
    clock = FakeClock()
    store = TaskStore(b"k" * 32, 1800, 86400, clock)
    raw = "private.user@example.com"
    original = request([{"id": "f", "text": raw}])
    item = WorkItem(original)
    item.clear()
    assert item.run() is None
    assert item._request is None
    _, record = store.create_or_get("client", original, True)
    assert record is not None
    assert raw not in repr(store._entries)
    store.complete("client", "id", record, None)
    assert raw not in repr(store._entries)
    clock.advance(1800)
    store.purge_expired()
    assert isinstance(store._entries[("client", "id")], Tombstone)
    assert raw not in repr(store._entries)
    assert record.fingerprint not in repr(store._entries)
    clock.advance(86400)
    store.purge_expired()
    assert not store._entries


def test_api_creates_no_files_and_only_stores_required_result(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "test-token")
    headers = {"Authorization": "Bearer test-token"}
    raw = "private.user@example.com"
    with TestClient(main.app) as client:
        response = client.post(
            "/interop/v1/check",
            headers=headers,
            json={"request_id": "r", "fragments": [{"id": "f", "text": raw}]},
        )
        assert response.status_code == 202
        result = wait_done(client, "r", headers)
        assert result["status"] == "done"
        assert raw not in repr(main.app.state.tasks.store._entries)
    assert list(tmp_path.iterdir()) == []
