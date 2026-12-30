"""Work package 695: DLP 2 never releases unchecked text when something fails.

Every scenario ends in an error or in a correctly masked result. The input value must not
appear in any response, and no failure may produce the verdict allow or mask.
"""

import os
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import app.detector.engine as engine
import app.detector.stub as detector_pipeline
import app.main as main
import app.tasks.service as service_module
from app.detector.person import person_recognizer
from app.tasks.store import TaskStore
from tests.helpers import wait_done

TOKEN = "test-secret"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
PATH = "/interop/v1/check"
SECRET = "private.user@example.com"
DETECTORS = sorted(
    name for name in vars(engine) if name.startswith("detect_") and name != "detect_all"
)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", TOKEN)
    with TestClient(main.app) as client:
        yield client


def payload(request_id, text=SECRET):
    return {"request_id": request_id, "fragments": [{"id": "a", "text": text}]}


def post(client, request_id, text=SECRET):
    return client.post(PATH, json=payload(request_id, text), headers=HEADERS)


def assert_closed(response, status, code):
    body = response.json()
    assert response.status_code == status
    assert body["status"] == "failed"
    assert body["error"]["code"] == code
    assert "verdict" not in body
    assert "fragments" not in body
    assert SECRET not in response.text


def assert_failed_task(client, request_id):
    result = wait_done(client, request_id, HEADERS)
    assert result["status"] == "failed"
    assert result["error"]["code"] == "INTERNAL_ERROR"
    assert "verdict" not in result
    assert "fragments" not in result
    assert SECRET not in str(result)
    # The failure is final: a repeated POST does not start a new check.
    assert_closed(post(client, request_id), 500, "INTERNAL_ERROR")


# 1. Detector error


@pytest.mark.parametrize("detector", DETECTORS)
def test_error_in_any_detector_fails_the_package(api, monkeypatch, detector):
    def broken(*args, **kwargs):
        raise RuntimeError(SECRET)

    for name in type(main.settings).model_fields:
        if name.startswith("DLP_DETECT_"):
            monkeypatch.setattr(main.settings, name, True)
    monkeypatch.setattr(engine, detector, broken)
    assert post(api, "r1").status_code == 202
    assert_failed_task(api, "r1")
    assert_closed(api.get("/health/ready"), 503, "DLP_UNAVAILABLE")


def test_person_model_error_fails_the_package(api, monkeypatch):
    def broken(text):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(main.settings, "DLP_DETECT_PERSON", True)
    monkeypatch.setattr(person_recognizer, "detect", broken)
    assert post(api, "r1").status_code == 202
    assert_failed_task(api, "r1")


def test_error_in_one_fragment_hides_all_fragments(api, monkeypatch):
    original = detector_pipeline.detect_all

    def broken(text):
        if text == "second":
            raise RuntimeError("broken")
        return original(text)

    monkeypatch.setattr(detector_pipeline, "detect_all", broken)
    data = payload("r1")
    data["fragments"].append({"id": "b", "text": "second"})
    assert api.post(PATH, json=data, headers=HEADERS).status_code == 202
    result = wait_done(api, "r1", HEADERS)
    assert result["status"] == "failed"
    assert "fragments" not in result


def test_service_recovers_after_detector_error(api, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(engine, "detect_email", lambda text: 1 / 0)
        post(api, "broken")
        assert_failed_task(api, "broken")
    assert post(api, "next").status_code == 202
    result = wait_done(api, "next", HEADERS)
    assert result["verdict"] == "mask"
    assert SECRET not in str(result)


# 2. Storage is unavailable


def test_storage_unavailable_rejects_requests(api, monkeypatch):
    calls = []
    monkeypatch.setattr(service_module, "process", lambda request: calls.append(request))
    monkeypatch.setattr(TaskStore, "ready", property(lambda self: False))
    assert_closed(post(api, "r1"), 503, "DLP_UNAVAILABLE")
    assert_closed(api.get("/health/ready"), 503, "DLP_UNAVAILABLE")
    assert calls == []


@pytest.mark.parametrize("operation", ["create_or_get", "get"])
def test_storage_error_is_a_safe_response(api, monkeypatch, operation):
    def broken(*args, **kwargs):
        raise OSError(SECRET)

    monkeypatch.setattr(TaskStore, operation, broken)
    response = post(api, "r1") if operation == "create_or_get" else api.get(
        f"{PATH}/r1", headers=HEADERS
    )
    assert_closed(response, 500, "INTERNAL_ERROR")


def test_storage_error_on_completion_never_releases_text(api, monkeypatch):
    attempted = threading.Event()

    def broken(*args, **kwargs):
        attempted.set()
        raise OSError(SECRET)

    monkeypatch.setattr(TaskStore, "complete", broken)
    assert post(api, "r1").status_code == 202
    assert attempted.wait(5)
    response = api.get(f"{PATH}/r1", headers=HEADERS)
    assert response.json() == {"request_id": "r1", "status": "pending"}


# 3. Timeout


def test_timeout_includes_waiting_in_the_queue(api, monkeypatch):
    release = threading.Event()
    original = service_module.process
    processed = []

    def slow(request):
        processed.append(request.request_id)
        release.wait(10)
        return original(request)

    monkeypatch.setattr(service_module, "process", slow)
    monkeypatch.setattr(main.settings, "DLP_PROCESSING_TIMEOUT_SECONDS", 0.2)
    workers = main.settings.DLP_WORKERS
    ids = [f"r{number}" for number in range(workers + 2)]
    try:
        for request_id in ids:
            assert post(api, request_id).status_code == 202
        for request_id in ids:
            assert_failed_task(api, request_id)
        # Requests that expired in the queue are never processed.
        assert sorted(processed) == ids[:workers]
    finally:
        release.set()
    # A late result does not replace the failure, and the service works again.
    deadline = time.monotonic() + 5
    while main.app.state.tasks.inflight and time.monotonic() < deadline:
        time.sleep(0.01)
    for request_id in ids:
        assert_failed_task(api, request_id)
    monkeypatch.setattr(main.settings, "DLP_PROCESSING_TIMEOUT_SECONDS", 18)
    assert post(api, "next").status_code == 202
    assert wait_done(api, "next", HEADERS)["verdict"] == "mask"


# 4. Restart while a task is running


class Server:
    def __init__(self, delay):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.delay = delay
        self.process = None

    def start(self):
        root = Path(__file__).parents[1]
        env = {
            **os.environ,
            "PYTHONPATH": str(root),
            "DLP_SERVICE_TOKEN": TOKEN,
            "DLP_CLIENT_TOKENS": "",
            "DLP_HMAC_KEY": "test-hmac-key-" + "x" * 32,
            "DLP_DETECT_PERSON": "false",
        }
        self.process = subprocess.Popen(
            [sys.executable, "-m", "tests.failure_server", str(self.port), str(self.delay)],
            cwd=root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{self.url}/health/ready").status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.05)
        raise AssertionError("Service did not start")

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def stop(self, kill):
        self.process.kill() if kill else self.process.send_signal(signal.SIGTERM)
        output, _ = self.process.communicate(timeout=15)
        return output.decode("utf-8", "replace")


@pytest.mark.parametrize(
    "kill",
    [
        True,
        pytest.param(
            False,
            marks=pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals required"),
        ),
    ],
    ids=["crash", "graceful"],
)
def test_restart_during_processing_forgets_the_task(kill):
    server = Server(delay=2)
    text = f"slow-marker {SECRET}"
    server.start()
    try:
        with httpx.Client(base_url=server.url) as client:
            assert post(client, "r1", text).status_code == 202
            time.sleep(0.3)
            pending = client.get(f"{PATH}/r1", headers=HEADERS)
            assert pending.json() == {"request_id": "r1", "status": "pending"}
        assert SECRET not in server.stop(kill)
        server.start()
        with httpx.Client(base_url=server.url) as client:
            assert_closed(client.get(f"{PATH}/r1", headers=HEADERS), 404, "NOT_FOUND")
            # The same identifier may be submitted again and is checked from the beginning.
            assert post(client, "r1", text).status_code == 202
            result = wait_done(client, "r1", HEADERS)
            assert result["verdict"] == "mask"
            assert SECRET not in str(result)
    finally:
        if server.process.poll() is None:
            server.stop(kill=True)


# 5. Queue overflow


def test_queue_overflow_with_default_limits(api, monkeypatch):
    release = threading.Event()
    original = service_module.process

    def blocked(request):
        assert release.wait(15)
        return original(request)

    monkeypatch.setattr(service_module, "process", blocked)
    capacity = main.settings.DLP_WORKERS + main.settings.DLP_QUEUE_SIZE
    total = capacity + 14
    try:
        with ThreadPoolExecutor(max_workers=20) as pool:
            responses = list(pool.map(lambda n: post(api, f"r{n}"), range(total)))
        accepted = [f"r{n}" for n, r in enumerate(responses) if r.status_code == 202]
        rejected = [f"r{n}" for n, r in enumerate(responses) if r.status_code != 202]
        assert len(accepted) == capacity
        for request_id in rejected:
            assert_closed(responses[int(request_id[1:])], 503, "DLP_UNAVAILABLE")
            # A rejected request is not stored.
            assert_closed(api.get(f"{PATH}/{request_id}", headers=HEADERS), 404, "NOT_FOUND")
        # A repeated POST for an accepted task is still served when the queue is full.
        assert post(api, accepted[0]).status_code == 202
    finally:
        release.set()
    for request_id in accepted:
        result = wait_done(api, request_id, HEADERS)
        assert result["verdict"] == "mask"
        assert SECRET not in str(result)
    # Capacity is released: a previously rejected request can be submitted again.
    assert post(api, rejected[0]).status_code == 202
    assert wait_done(api, rejected[0], HEADERS)["verdict"] == "mask"
