"""Wire limits, TLS, token rotation and safe logging."""

import asyncio
import json
import logging
import socket
import ssl
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
import trustme
import uvicorn
from fastapi.testclient import TestClient

import app.main as main
import app.tasks.service as service
from app.core.auth import ClientAuthenticator
from app.core.config import Settings
from app.healthcheck import check as healthcheck
from app.serve import server_config, tls_context
from scripts.router_sim import valid_service_url
from tests.helpers import wait_done

PATH = "/interop/v1/check"
HEADERS = {"Authorization": "Bearer synthetic-test-token"}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "synthetic-test-token")
    with TestClient(main.app) as client:
        yield client


def payload(texts, request_id="limit"):
    return {
        "request_id": request_id,
        "fragments": [{"id": str(i), "text": text} for i, text in enumerate(texts)],
    }


def assert_large(response):
    assert response.status_code == 413
    assert response.json()["status"] == "failed"
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_fragment_limit_boundary(api, monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_MAX_FRAGMENTS", 25)
    assert api.post(PATH, json=payload([""] * 25), headers=HEADERS).status_code == 202
    assert len(wait_done(api, "limit", HEADERS)["fragments"]) == 25
    assert_large(api.post(PATH, json=payload([""] * 26, "over"), headers=HEADERS))
    assert api.get(PATH + "/over", headers=HEADERS).status_code == 404


def test_utf8_aggregate_limit_and_no_truncation(api, monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_MAX_TEXT_BYTES", 65_536)
    text = "я" * 32_768
    response = api.post(PATH, json=payload([text]), headers=HEADERS)
    assert response.status_code == 202
    assert wait_done(api, "limit", HEADERS)["fragments"][0]["text"] == text
    assert_large(api.post(PATH, json=payload([text, "x"], "over"), headers=HEADERS))
    assert api.get(PATH + "/over", headers=HEADERS).status_code == 404
    assert (
        api.post(
            PATH, json=payload(["я" * 16_384, "я" * 16_384], "split"), headers=HEADERS
        ).status_code
        == 202
    )


def test_json_escapes_use_decoded_utf8_bytes(api, monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_MAX_TEXT_BYTES", 65_536)
    text = "я" * 32_765 + "\n😀x"
    data = payload([text])
    escaped = json.dumps(data, ensure_ascii=True).encode()
    literal = json.dumps(data, ensure_ascii=False).encode()
    assert len(escaped) > len(literal)
    headers = {**HEADERS, "Content-Type": "application/json"}
    assert api.post(PATH, content=escaped, headers=headers).status_code == 202
    done = wait_done(api, "limit", HEADERS)
    assert done["fragments"][0]["text"] == text
    assert api.post(PATH, content=literal, headers=headers).json() == done
    assert_large(
        api.post(PATH, content=json.dumps(payload([text + "x"], "over")).encode(), headers=headers)
    )


def test_http_body_limit_boundary(api, monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_MAX_REQUEST_BYTES", 524_288)
    body = json.dumps(payload(["safe"])).encode()
    headers = {**HEADERS, "Content-Type": "application/json"}
    at_limit = body + b" " * (524_288 - len(body))
    assert api.post(PATH, content=at_limit, headers=headers).status_code == 202
    assert wait_done(api, "limit", HEADERS)["fragments"][0]["text"] == "safe"
    assert_large(api.post(PATH, content=at_limit + b" ", headers=headers))


def test_body_rejected_before_full_read(monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_MAX_REQUEST_BYTES", 524_288)
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "synthetic-test-token")
    auth = ClientAuthenticator.from_settings(main.settings)
    scope = {
        "type": "http",
        "path": PATH,
        "method": "POST",
        "app": SimpleNamespace(state=SimpleNamespace(auth=auth)),
        "headers": [(b"authorization", b"Bearer synthetic-test-token")],
    }

    async def unreachable_app(*args):
        raise AssertionError("Oversized body reached the application")

    async def run(headers, chunks):
        received = []
        sent = []

        async def receive():
            received.append(True)
            if not chunks:
                raise AssertionError("Read past the limit")
            return chunks.pop(0)

        async def send(message):
            sent.append(message)

        await main.RequestGuard(unreachable_app)({**scope, "headers": headers}, receive, send)
        assert sent[0]["status"] == 413
        return len(received)

    assert asyncio.run(run(scope["headers"] + [(b"content-length", b"524289")], [])) == 0
    chunks = [
        {"type": "http.request", "body": b"x" * 524_288, "more_body": True},
        {"type": "http.request", "body": b"x", "more_body": True},
    ]
    assert asyncio.run(run(scope["headers"], chunks)) == 2


def test_token_rotation_on_restart(monkeypatch):
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "old-synthetic-token")
    with TestClient(main.app) as client:
        assert (
            client.get(
                PATH + "/r", headers={"Authorization": "Bearer old-synthetic-token"}
            ).status_code
            == 404
        )
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "new-synthetic-token")
    with TestClient(main.app) as client:
        assert (
            client.post(
                PATH,
                json=payload(["safe"]),
                headers={"Authorization": "Bearer new-synthetic-token"},
            ).status_code
            == 202
        )
        assert (
            client.get(
                PATH + "/r", headers={"Authorization": "Bearer new-synthetic-token"}
            ).status_code
            == 404
        )
        assert (
            client.get(
                PATH + "/r", headers={"Authorization": "Bearer old-synthetic-token"}
            ).status_code
            == 401
        )


def test_logs_do_not_contain_input_output_or_credentials(api, monkeypatch, caplog):
    raw = "private.user@example.com"
    safe_text = "synthetic response text for audit"
    with caplog.at_level(logging.DEBUG):
        assert api.post(PATH, json=payload([raw, safe_text]), headers=HEADERS).status_code == 202
        wait_done(api, "limit", HEADERS)

        def fail(_):
            raise RuntimeError(raw + safe_text + "synthetic-test-token")

        monkeypatch.setattr(service, "process", fail)
        assert api.post(PATH, json=payload([raw], "failure"), headers=HEADERS).status_code == 202
        assert wait_done(api, "failure", HEADERS)["status"] == "failed"
        api.post(PATH, content=raw, headers={**HEADERS, "Content-Type": "application/json"})
        api.post(
            PATH, json=payload([raw]), headers={"Authorization": "Bearer wrong-synthetic-token"}
        )
    for secret in (raw, safe_text, "synthetic-test-token", "wrong-synthetic-token"):
        assert secret not in caplog.text


def test_https_verifies_ca_and_hostname(monkeypatch, tmp_path):
    ca = trustme.CA()
    cert = ca.issue_cert("localhost")
    cert_path, key_path, ca_path = (tmp_path / name for name in ("server.pem", "key.pem", "ca.pem"))
    cert.cert_chain_pems[0].write_to_path(cert_path)
    cert.private_key_pem.write_to_path(key_path)
    ca.cert_pem.write_to_path(ca_path)
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "synthetic-test-token")
    monkeypatch.setattr(main.settings, "DLP_TLS_CERT_FILE", str(cert_path))
    monkeypatch.setattr(main.settings, "DLP_TLS_KEY_FILE", str(key_path))
    monkeypatch.setattr(main.settings, "DLP_TLS_CA_FILE", str(ca_path))
    monkeypatch.setattr(main.settings, "DLP_TLS_SERVER_NAME", "localhost")
    assert tls_context(main.settings).minimum_version.name == "TLSv1_2"
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    port = sock.getsockname()[1]
    monkeypatch.setattr(main.settings, "DLP_HTTPS_PORT", port)
    config = server_config(main.settings)
    assert config.ssl.minimum_version == ssl.TLSVersion.TLSv1_2
    assert not config.access_log
    server = uvicorn.Server(config)
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started
        assert healthcheck(main.settings)
        trusted = ssl.create_default_context(cadata=ca.cert_pem.bytes().decode())
        with httpx.Client(verify=trusted, trust_env=False) as client:
            assert client.get(f"https://localhost:{port}/health/ready").status_code == 200
            with pytest.raises(httpx.ConnectError):
                client.get(f"https://127.0.0.1:{port}/health/ready")
        other_ca = trustme.CA()
        untrusted = ssl.create_default_context(cadata=other_ca.cert_pem.bytes().decode())
        with httpx.Client(verify=untrusted, trust_env=False) as client:
            with pytest.raises(httpx.ConnectError):
                client.get(f"https://localhost:{port}/health/ready")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
    assert not thread.is_alive()


def test_tls_requires_real_provisioned_files():
    config = Settings(_env_file=None, DLP_TLS_CERT_FILE=None, DLP_TLS_KEY_FILE=None)
    with pytest.raises(ValueError, match="required"):
        tls_context(config)


def test_router_sim_requires_https_for_remote_hosts():
    assert valid_service_url("https://dlp.example.invalid")
    assert valid_service_url("http://127.0.0.1:8000")
    assert not valid_service_url("http://dlp.example.invalid")
    assert not valid_service_url("https://user:password@dlp.example.invalid")


def test_invalid_unicode_is_rejected_safely(api):
    headers = {**HEADERS, "Content-Type": "application/json"}
    for data in (
        payload(["\ud800"]),
        {"request_id": "\ud800", "fragments": [{"id": "f", "text": "safe"}]},
        {"request_id": "id", "fragments": [{"id": "\ud800", "text": "safe"}]},
    ):
        response = api.post(PATH, content=json.dumps(data).encode(), headers=headers)
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "INVALID_REQUEST"
