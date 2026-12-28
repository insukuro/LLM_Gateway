"""HTTP contract, lifecycle and failure tests against the running ASGI app."""

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

import app.detector.stub as detector_pipeline
import app.main as main
import app.tasks.service as service_module
from app.api_models import CheckRequest
from app.detector.models import Finding
from app.detector.person import person_recognizer
from app.errors import ApiError
from app.tasks.store import TaskStore, Tombstone
from tests.helpers import FakeClock, wait_done

HEADERS = {"Authorization": "Bearer test-secret"}
PATH = "/interop/v1/check"
SECRET = "private.user@example.com"
SCHEMA = yaml.safe_load(
    (Path(__file__).parents[1] / "K2-interop-1.0.0.openapi.yaml").read_text(encoding="utf-8")
)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "test-secret")
    with TestClient(main.app) as client:
        yield client


def payload(request_id="r1"):
    return {
        "request_id": request_id,
        "fragments": [{"id": "a", "text": SECRET}, {"id": "b", "text": ""}],
    }


def validate(name, body):
    schema = {"$ref": f"#/components/schemas/{name}", "components": SCHEMA["components"]}
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(body)


def assert_error(response, status, code, request_id):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"request_id", "status", "error"}
    assert body["request_id"] == request_id
    assert body["status"] == "failed"
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    assert set(body["error"]) == {"code", "message"}
    assert SECRET not in response.text
    if request_id:
        validate("Failed", body)


def test_post_get_and_k2_contract(api):
    data = payload()
    data["extra"] = "ignored"
    data["fragments"][0]["extra"] = "ignored"
    created = api.post(PATH, json=data, headers=HEADERS)
    assert created.status_code == 202
    validate("Pending", created.json())
    done = wait_done(api, "r1", HEADERS)
    validate("AsyncResult", done)
    assert done["verdict"] == "mask"
    assert done["fragments"][1]["text"] == ""
    assert SECRET not in json.dumps(done)
    assert "extra" not in done["fragments"][0]
    repeated = api.post(PATH, json=payload(), headers=HEADERS)
    assert repeated.status_code == 200
    assert repeated.json() == done


def test_published_openapi_has_no_422(api):
    schema = api.get("/openapi.json").json()
    post = schema["paths"][PATH]["post"]["responses"]
    assert "422" not in post
    assert post["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/Done")
    assert "422" not in schema["paths"][PATH + "/{request_id}"]["get"]["responses"]


@pytest.mark.parametrize("change", ["text", "order", "id"])
def test_conflicts(api, change):
    assert api.post(PATH, json=payload(), headers=HEADERS).status_code == 202
    changed = payload()
    if change == "text":
        changed["fragments"][0]["text"] = "changed"
    elif change == "order":
        changed["fragments"].reverse()
    else:
        changed["fragments"][0]["id"] = "other"
    assert_error(api.post(PATH, json=changed, headers=HEADERS), 409, "CONFLICT", "r1")


def test_expired_before_conflict(api):
    clock = FakeClock()
    store = main.app.state.tasks.store
    store._clock = clock
    api.post(PATH, json=payload(), headers=HEADERS)
    wait_done(api, "r1", HEADERS)
    clock.advance(main.settings.DLP_RESULT_TTL_SECONDS)
    changed = payload()
    changed["fragments"][0]["text"] = "changed"
    assert_error(api.post(PATH, json=changed, headers=HEADERS), 410, "EXPIRED", "r1")
    assert_error(api.get(PATH + "/r1", headers=HEADERS), 410, "EXPIRED", "r1")


def test_validation_auth_and_routing(api, monkeypatch):
    assert_error(api.post(PATH, content=b"{"), 401, "AUTH_REQUIRED", None)
    assert_error(
        api.post(PATH, json=payload(), headers={"Authorization": "Bearer wrong"}),
        401,
        "AUTH_REQUIRED",
        None,
    )
    assert_error(
        api.post(PATH, content=b"{", headers={**HEADERS, "Content-Type": "application/json"}),
        400,
        "INVALID_REQUEST",
        None,
    )
    assert_error(
        api.post(PATH, json={"request_id": "bad", "fragments": []}, headers=HEADERS),
        400,
        "INVALID_REQUEST",
        "bad",
    )
    duplicate = payload()
    duplicate["fragments"][1]["id"] = "a"
    assert_error(api.post(PATH, json=duplicate, headers=HEADERS), 400, "INVALID_REQUEST", "r1")
    assert_error(api.get("/unknown"), 404, "NOT_FOUND", None)
    assert_error(api.get(PATH + "/missing", headers=HEADERS), 404, "NOT_FOUND", "missing")
    monkeypatch.setattr(main.settings, "DLP_MAX_REQUEST_BYTES", 8)
    assert_error(api.post(PATH, json=payload(), headers=HEADERS), 413, "PAYLOAD_TOO_LARGE", None)


def test_forbidden_uses_shared_error(api, monkeypatch):
    def forbidden(*args):
        raise ApiError(403, "r1")

    monkeypatch.setattr(service_module.TaskService, "submit", forbidden)
    assert_error(api.post(PATH, json=payload(), headers=HEADERS), 403, "FORBIDDEN", "r1")


def test_queue_and_pending_are_idempotent(api, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = service_module.process

    def blocked(request):
        entered.set()
        assert release.wait(5)
        return original(request)

    monkeypatch.setattr(service_module, "process", blocked)
    service = main.app.state.tasks
    # Configure the executor before its first submission.
    service.executor.shutdown()
    service.executor = ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(main.settings, "DLP_WORKERS", 1)
    monkeypatch.setattr(main.settings, "DLP_QUEUE_SIZE", 1)
    try:
        assert api.post(PATH, json=payload("one"), headers=HEADERS).status_code == 202
        assert entered.wait(2)
        assert api.get(PATH + "/one", headers=HEADERS).json()["status"] == "pending"
        assert api.post(PATH, json=payload("two"), headers=HEADERS).status_code == 202
        assert api.post(PATH, json=payload("one"), headers=HEADERS).status_code == 202
        assert_error(
            api.post(PATH, json=payload("three"), headers=HEADERS), 503, "DLP_UNAVAILABLE", "three"
        )
        assert_error(api.get(PATH + "/three", headers=HEADERS), 404, "NOT_FOUND", "three")
    finally:
        release.set()
    assert wait_done(api, "one", HEADERS)["status"] == "done"
    assert wait_done(api, "two", HEADERS)["status"] == "done"


def test_concurrent_posts_run_once(api, monkeypatch):
    calls = []
    original = service_module.process

    def counted(request):
        calls.append(request.request_id)
        return original(request)

    monkeypatch.setattr(service_module, "process", counted)
    with ThreadPoolExecutor(max_workers=8) as executor:
        responses = list(
            executor.map(lambda _: api.post(PATH, json=payload(), headers=HEADERS), range(12))
        )
    assert all(r.status_code in {200, 202} for r in responses)
    assert wait_done(api, "r1", HEADERS)["status"] == "done"
    assert calls == ["r1"]


def test_get_never_creates_or_processes(api, monkeypatch):
    calls = []
    monkeypatch.setattr(service_module, "process", lambda request: calls.append(request))
    for _ in range(3):
        assert_error(api.get(PATH + "/absent", headers=HEADERS), 404, "NOT_FOUND", "absent")
    assert not main.app.state.tasks.store._entries
    assert calls == []


def test_failure_is_safe_and_replayed(api, monkeypatch, caplog):
    def fail(_):
        logging.getLogger("test.worker").debug("Processing failed")
        raise RuntimeError(SECRET)

    monkeypatch.setattr(service_module, "process", fail)
    with caplog.at_level(logging.DEBUG):
        api.post(PATH, json=payload(), headers=HEADERS)
        failed = wait_done(api, "r1", HEADERS)
        repeated = api.post(PATH, json=payload(), headers=HEADERS)
    assert failed["status"] == "failed"
    validate("AsyncResult", failed)
    assert repeated.status_code == 500
    assert repeated.json() == failed
    assert failed["error"]["code"] == "INTERNAL_ERROR"
    assert failed["error"]["message"]
    assert SECRET not in repeated.text
    assert SECRET not in caplog.text


def test_repeated_secret_is_masked_across_fragments(api, monkeypatch, caplog):
    """Пропущенный детектором повтор должен быть замаскирован."""

    def incomplete_detection(fragments):
        return {"a": [Finding("email", 0, len(SECRET), SECRET)], "b": []}

    monkeypatch.setattr(detector_pipeline, "_findings_for_fragments", incomplete_detection)

    data = {
        "request_id": "r1",
        "fragments": [
            {"id": "a", "text": SECRET},
            {"id": "b", "text": SECRET},
        ],
    }

    api.post(PATH, json=data, headers=HEADERS)
    done = wait_done(api, "r1", HEADERS)

    assert done["status"] == "done"
    assert SECRET not in json.dumps(done)
    assert SECRET not in caplog.text

    text1 = done["fragments"][0]["text"]
    text2 = done["fragments"][1]["text"]

    assert text1 == text2
    assert text1.startswith("{{DLP_EMAIL_")


def test_mask_integrity_failure_is_closed(api, monkeypatch, caplog):
    """При реальной ошибке маскирования исходные данные не возвращаются."""

    def broken_placeholder(entity_type, index, used):
        return SECRET

    monkeypatch.setattr(
        "app.detector.masking._make_placeholder",
        broken_placeholder,
    )

    data = {
        "request_id": "r1",
        "fragments": [
            {"id": "a", "text": SECRET},
        ],
    }

    api.post(PATH, json=data, headers=HEADERS)
    failed = wait_done(api, "r1", HEADERS)

    assert failed["status"] == "failed"
    assert SECRET not in json.dumps(failed)
    assert SECRET not in caplog.text


def test_missing_person_model_rejects_new_tasks(api, monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_DETECT_PERSON", True)
    monkeypatch.setattr(person_recognizer, "_pipeline", None)
    assert_error(api.post(PATH, json=payload(), headers=HEADERS), 503, "DLP_UNAVAILABLE", "r1")


def test_storage_unavailable_at_startup_recovers(monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "test-secret")
    original = TaskStore.ready
    monkeypatch.setattr(TaskStore, "ready", property(lambda self: False))
    with TestClient(main.app) as client:
        assert_error(client.get("/health/ready"), 503, "DLP_UNAVAILABLE", None)
        assert_error(
            client.post(PATH, json=payload(), headers=HEADERS), 503, "DLP_UNAVAILABLE", "r1"
        )
        monkeypatch.setattr(TaskStore, "ready", original)
        assert client.get("/health/ready").status_code == 200
        assert client.post(PATH, json=payload(), headers=HEADERS).status_code == 202
        assert wait_done(client, "r1", HEADERS)["status"] == "done"


def test_timeout_late_completion_and_replay(api, monkeypatch):
    release = threading.Event()
    original = service_module.process

    def slow(request):
        release.wait(5)
        return original(request)

    monkeypatch.setattr(service_module, "process", slow)
    monkeypatch.setattr(main.settings, "DLP_PROCESSING_TIMEOUT_SECONDS", 0.05)
    try:
        api.post(PATH, json=payload(), headers=HEADERS)
        failed = wait_done(api, "r1", HEADERS)
        assert failed["status"] == "failed"
        assert "timed out" in failed["error"]["message"]
        assert api.post(PATH, json=payload(), headers=HEADERS).json() == failed
    finally:
        release.set()
    time.sleep(0.1)
    assert api.get(PATH + "/r1", headers=HEADERS).json() == failed


def test_restart_forgets_tasks_and_late_completion_cannot_overwrite(monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "test-secret")
    with TestClient(main.app) as client:
        assert client.post(PATH, json=payload(), headers=HEADERS).status_code == 202
        wait_done(client, "r1", HEADERS)
    with TestClient(main.app) as client:
        assert_error(client.get(PATH + "/r1", headers=HEADERS), 404, "NOT_FOUND", "r1")
        assert client.post(PATH, json=payload(), headers=HEADERS).status_code == 202
        assert wait_done(client, "r1", HEADERS)["status"] == "done"


def test_expired_data_is_purged_but_id_remains(api):
    clock = FakeClock()
    store = main.app.state.tasks.store
    store._clock = clock
    api.post(PATH, json=payload(), headers=HEADERS)
    wait_done(api, "r1", HEADERS)
    clock.advance(main.settings.DLP_RESULT_TTL_SECONDS)
    store.purge_expired()
    assert isinstance(store._entries[("router", "r1")], Tombstone)
    assert SECRET not in repr(store._entries)
    assert_error(api.get(PATH + "/r1", headers=HEADERS), 410, "EXPIRED", "r1")
    assert_error(api.post(PATH, json=payload(), headers=HEADERS), 410, "EXPIRED", "r1")


def test_late_completion_cannot_overwrite_reused_id():
    clock = FakeClock()
    store = TaskStore(b"k" * 32, 1800, 86400, clock)
    request = CheckRequest.model_validate(payload())
    _, old = store.create_or_get("router", request, True)
    assert old is not None
    clock.advance(1800 + 86400)
    _, new = store.create_or_get("router", request, True)
    assert new is not None
    store.complete("router", "r1", old, {"status": "done"})
    assert store.get("router", "r1")["status"] == "pending"


@pytest.mark.parametrize("component", ["detectors", "config", "storage", "person"])
def test_readiness_checks_actual_components(api, monkeypatch, component):
    assert api.get("/health/ready").status_code == 200
    if component == "detectors":
        monkeypatch.setattr(main, "detectors_ready", lambda: False)
    elif component == "config":

        def broken_config():
            raise ValueError(SECRET)

        monkeypatch.setattr(main, "config_ready", broken_config)
    elif component == "storage":
        monkeypatch.setattr(TaskStore, "ready", property(lambda self: False))
    else:
        monkeypatch.setattr(main.settings, "DLP_DETECT_PERSON", True)
        monkeypatch.setattr(person_recognizer, "_pipeline", None)
    assert_error(api.get("/health/ready"), 503, "DLP_UNAVAILABLE", None)
