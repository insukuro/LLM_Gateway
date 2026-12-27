import json
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

import app.main as main
import app.tasks.service as service
from app.api_models import CheckRequest
from app.core.auth import ClientAuthenticator
from app.core.config import Settings
from app.errors import ApiError
from app.tasks.store import TaskStore, Tombstone
from tests.helpers import FakeClock, wait_done

PATH = "/interop/v1/check"
TOKENS = {"a": "test-client-a-token", "b": "test-client-b-token"}
HEADERS = {name: {"Authorization": f"Bearer {token}"} for name, token in TOKENS.items()}


def payload(text="private.user@example.com", request_id="shared"):
    return {
        "request_id": request_id,
        "fragments": [{"id": "first", "text": text}, {"id": "second", "text": ""}],
    }


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_CLIENT_TOKENS", SecretStr(json.dumps(TOKENS)))
    with TestClient(main.app) as client:
        yield client


def test_clients_are_isolated(api):
    for client, text in (("a", "a@example.org"), ("b", "b@example.org")):
        assert (
            api.post(PATH, json=payload(text, client), headers=HEADERS[client]).status_code == 202
        )
    for owner, other in (("a", "b"), ("b", "a")):
        response = api.get(f"{PATH}/{owner}", headers=HEADERS[other])
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"
        assert response.json()["request_id"] == owner
    assert api.post(PATH, json=payload("a@example.org"), headers=HEADERS["a"]).status_code == 202
    assert api.post(PATH, json=payload("b@example.org"), headers=HEADERS["b"]).status_code == 202
    a = wait_done(api, "shared", HEADERS["a"])
    b = wait_done(api, "shared", HEADERS["b"])
    assert a["status"] == b["status"] == "done"
    assert api.post(PATH, json=payload("changed"), headers=HEADERS["a"]).status_code == 409
    assert api.post(PATH, json=payload("b@example.org"), headers=HEADERS["b"]).json() == b
    assert api.get(PATH + "/shared", headers=HEADERS["a"]).json() == a


@pytest.mark.parametrize(
    "authorization",
    [
        None,
        "",
        "Bearer",
        "Bearer ",
        "Basic test-client-a-token",
        "Bearer wrong",
        "Bearer  test-client-a-token",
        "Bearer test-client-a-token extra",
    ],
)
def test_invalid_authorization(api, authorization):
    headers = {} if authorization is None else {"Authorization": authorization}
    response = api.post(PATH, content=b"{", headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


def test_environment_secrets_and_instance_separation(monkeypatch, caplog):
    monkeypatch.setenv("DLP_CLIENT_TOKENS", json.dumps(TOKENS))
    monkeypatch.setenv("DLP_HMAC_KEY", "environment-key-" + "x" * 32)
    monkeypatch.delenv("DLP_SERVICE_TOKEN", raising=False)
    settings = Settings(_env_file=None)
    auth = ClientAuthenticator.from_settings(settings)
    assert auth.authenticate(b"Bearer test-client-a-token") == "a"
    assert settings.DLP_HMAC_KEY.get_secret_value().startswith("environment-key-")
    assert all(token not in repr(settings) for token in TOKENS.values())
    # Explicitly avoid inheriting the environment mapping for the other instance.
    monkeypatch.delenv("DLP_CLIENT_TOKENS")
    dlp1 = ClientAuthenticator.from_settings(
        Settings(_env_file=None, DLP_SERVICE_TOKEN="dlp1-only-token")
    )
    assert dlp1.authenticate(b"Bearer dlp1-only-token") == "router"
    for instance, token in ((auth, b"dlp1-only-token"), (dlp1, b"test-client-a-token")):
        with pytest.raises(ApiError) as error:
            instance.authenticate(b"Bearer " + token)
        assert error.value.status_code == 401
    for token in (*TOKENS.values(), "dlp1-only-token", "environment-key-"):
        assert token not in caplog.text


@pytest.mark.parametrize(
    "mapping",
    [
        '{"a":"same","b":"same"}',
        '{"a":"first","a":"second"}',
        '{"a":""}',
        '{"a":"bad token"}',
        "invalid-json",
        "{}",
    ],
)
def test_invalid_client_configuration_fails_readiness(monkeypatch, mapping):
    monkeypatch.setattr(main.settings, "DLP_CLIENT_TOKENS", SecretStr(mapping))
    with TestClient(main.app) as client:
        assert client.get("/health/ready").status_code == 503
        assert client.post(PATH, json=payload(), headers=HEADERS["a"]).status_code == 503


def test_tokens_and_input_do_not_appear_in_logs(api, caplog):
    with caplog.at_level(logging.DEBUG):
        response = api.post(PATH, json=payload(), headers=HEADERS["a"])
        assert response.status_code == 202
        wait_done(api, "shared", HEADERS["a"])
        api.post(PATH, content=b"{", headers=HEADERS["b"])
        api.get(PATH + "/shared", headers={"Authorization": "Bearer invalid-secret"})
    for secret in (*TOKENS.values(), "invalid-secret", "private.user@example.com"):
        assert secret not in caplog.text


def test_ttl_boundaries_and_tombstone_priority(api):
    clock = FakeClock()
    store = main.app.state.tasks.store
    store._clock = clock
    data = payload()
    assert api.post(PATH, json=data, headers=HEADERS["a"]).status_code == 202
    done = wait_done(api, "shared", HEADERS["a"])
    clock.advance(1799)
    assert api.get(PATH + "/shared", headers=HEADERS["a"]).json() == done
    assert api.post(PATH, json=data, headers=HEADERS["a"]).json() == done
    clock.advance(1)
    store.purge_expired()
    entry = store._entries[("a", "shared")]
    assert isinstance(entry, Tombstone)
    assert set(vars(entry)) == {"delete_at"}
    for changed in (
        data,
        payload("changed"),
        {**data, "fragments": [{"id": "same", "text": "a"}, {"id": "same", "text": "b"}]},
        {**data, "fragments": list(reversed(data["fragments"]))},
        {**data, "fragments": [{"id": "other", "text": "changed"}]},
    ):
        response = api.post(PATH, json=changed, headers=HEADERS["a"])
        assert response.status_code == 410
        assert response.json()["error"]["code"] == "EXPIRED"
    assert api.get(PATH + "/shared", headers=HEADERS["a"]).status_code == 410
    assert api.get(PATH + "/shared", headers=HEADERS["b"]).status_code == 404
    clock.advance(86399)
    assert api.get(PATH + "/shared", headers=HEADERS["a"]).status_code == 410
    clock.advance(1)
    store.purge_expired()
    assert not store._entries
    assert api.get(PATH + "/shared", headers=HEADERS["a"]).status_code == 404
    assert api.post(PATH, json=payload("new"), headers=HEADERS["a"]).status_code == 202


def test_twenty_identical_requests_start_one_worker(api, monkeypatch):
    barrier, entered, release = Barrier(20), Event(), Event()
    calls = []
    original = service.process

    def blocked(request):
        calls.append(request.request_id)
        entered.set()
        assert release.wait(10)
        return original(request)

    def send(_):
        barrier.wait(timeout=10)
        return api.post(PATH, json=payload(), headers=HEADERS["a"])

    monkeypatch.setattr(service, "process", blocked)
    try:
        with ThreadPoolExecutor(max_workers=20) as executor:
            responses = list(executor.map(send, range(20)))
        assert entered.wait(2)
        assert all(r.status_code == 202 for r in responses)
        assert all(r.json() == {"request_id": "shared", "status": "pending"} for r in responses)
        assert calls == ["shared"]
    finally:
        release.set()
    assert wait_done(api, "shared", HEADERS["a"])["status"] == "done"


def test_concurrent_changed_requests_conflict(api):
    barrier = Barrier(20)

    def send(index):
        barrier.wait(timeout=10)
        return api.post(PATH, json=payload(f"variant-{index % 2}"), headers=HEADERS["a"])

    with ThreadPoolExecutor(max_workers=20) as executor:
        responses = list(executor.map(send, range(20)))
    for parity in (0, 1):
        assert len({r.status_code == 409 for r in responses[parity::2]}) == 1
    assert sum(r.status_code == 409 for r in responses) == 10


def test_cleanup_and_creation_are_atomic():
    clock = FakeClock()
    store = TaskStore(b"k" * 32, 1800, 86400, clock)
    request = CheckRequest.model_validate(payload())
    _, old = store.create_or_get("a", request, True)
    clock.advance(1800 + 86400)
    barrier = Barrier(20)

    def race(index):
        barrier.wait(timeout=10)
        if index % 2:
            store.purge_expired()
            return None
        return store.create_or_get("a", request, True)[1]

    with ThreadPoolExecutor(max_workers=20) as executor:
        records = list(executor.map(race, range(20)))
    assert sum(record is not None for record in records) == 1
    assert old is not None
    store.complete("a", "shared", old, {"status": "done"})
    assert store.get("a", "shared")["status"] == "pending"


def test_store_cannot_complete_another_clients_task():
    store = TaskStore(b"k" * 32, 1800, 86400)
    request = CheckRequest.model_validate(payload())
    _, a = store.create_or_get("a", request, True)
    _, b = store.create_or_get("b", request, True)
    assert a is not None and b is not None
    store.complete("b", "shared", a, {"status": "done"})
    assert store.get("a", "shared")["status"] == "pending"
    assert store.get("b", "shared")["status"] == "pending"
    store.complete("a", "shared", a, {"status": "done"})
    assert store.get("b", "shared")["status"] == "pending"
