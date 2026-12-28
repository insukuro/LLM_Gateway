"""Полный цикл через HTTPS и отдельный процесс worker на временной базе."""

import base64
import json
import os
import secrets
import ssl
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any
from uuid import uuid4

import httpx
import pytest

from .helpers import ADMIN, AUTH, BASE, CHATS, RESULT, login

pytestmark = pytest.mark.skipif(
    os.getenv("LK_CONTAINERS") != "1", reason="Нужны образы ЛК и Docker Compose"
)
ORIGIN = "https://localhost:8443"
Compose = Callable[..., str]
Stack = tuple[Compose, str, httpx.Cookies]


def api_client(url: str, cookies: httpx.Cookies | None = None) -> httpx.Client:
    return httpx.Client(
        base_url=url,
        verify=ssl.create_default_context(cafile="../.tls/cert.pem"),
        trust_env=False,
        headers={"Origin": ORIGIN},
        cookies=cookies,
    )


def wait_for_api(client: httpx.Client) -> None:
    for _ in range(60):
        try:
            if client.get("/health/live").status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.2)
    pytest.fail("API не запустился")


def wait_for_result(client: httpx.Client, path: str, timeout: int = 10) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(path)
        response.raise_for_status()
        result: dict[str, Any] = response.json()
        if result["status"] != "pending":
            return result
        time.sleep(0.25)
    pytest.fail(f"За {timeout} с операция не завершилась")


def wait_for_usage(client: httpx.Client, expected: int) -> dict[str, int]:
    for _ in range(60):
        report: dict[str, int] = client.get(ADMIN + "/usage").json()["items"][0]["summary"]
        if report["requests"] == expected:
            return report
        time.sleep(0.2)
    pytest.fail(f"В отчёте ожидалось запросов: {expected}")


def check_ocr_recovery(compose: Compose, client: httpx.Client, files: str) -> None:
    """Останавливаем реальный дочерний процесс только в тестовом проекте Docker."""
    generate = """
from PIL import Image, ImageDraw, ImageFont
from io import BytesIO
import base64
page = Image.new("RGB", (850,220), "white")
ImageDraw.Draw(page).text((65,55),"HELLO WORLD", font=ImageFont.truetype("DejaVuSans.ttf",80),fill="black")
pdf = BytesIO()
page.save(pdf, "PDF", save_all=True, append_images=[page]*7)
print(base64.b64encode(pdf.getvalue()).decode())
"""
    pdf = base64.b64decode(compose("exec", "-T", "ocr", "python", "-c", generate))

    # SIGSTOP фиксирует момент обработки. Тест не зависит от скорости Tesseract.
    pause_child = r"""
import os, signal, time
from pathlib import Path
for _ in range(500):
    for proc in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = proc.read_bytes().split(b"\0")
            if len(args) == 4 and args[1].endswith(b"worker.py") and args[2].startswith(b"/jobs/"):
                pid = int(proc.parent.name)
                os.kill(pid, signal.SIGSTOP)
                print(pid)
                raise SystemExit
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    time.sleep(0.01)
raise SystemExit("Обработчик не начал распознавание")
"""

    def upload_and_pause() -> tuple[str, str]:
        answer = client.post(files, files={"file": ("scan.pdf", pdf, "application/pdf")})
        assert answer.status_code == 202
        url = files + "/" + answer.json()["attachment_id"]
        pid = compose("exec", "-T", "ocr", "python", "-c", pause_child)
        assert client.get(url).json()["status"] == "pending"
        return url, pid

    url, _ = upload_and_pause()
    compose("kill", "-s", "SIGKILL", "ocr")
    compose("start", "ocr")
    assert wait_for_result(client, url, timeout=90)["status"] == "ready"

    url, pid = upload_and_pause()
    assert client.delete(url).status_code == 204
    compose(
        "exec",
        "-T",
        "ocr",
        "python",
        "-c",
        f"import os,signal; os.kill({int(pid)},signal.SIGCONT)",
    )
    for _ in range(120):
        if not compose("exec", "-T", "ocr", "ls", "-A", "/jobs"):
            break
        time.sleep(0.25)
    else:
        pytest.fail("После удаления остались файлы задания")
    assert client.get(url).status_code == 404
    assert not compose("exec", "-T", "coordinator", "ls", "-A", "/uploads")


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    # У тестового проекта собственные сеть, базы и тома. Порты назначает Docker.
    project = "lk-test-" + uuid4().hex
    # Небольшой лимит позволяет проверить отказ Uvicorn на нескольких соединениях.
    env = dict(os.environ, PUBLIC_ORIGIN=ORIGIN, UVICORN_LIMIT_CONCURRENCY="6")

    def compose(*args: str, stdin: str = "") -> str:
        return subprocess.check_output(
            [
                "docker",
                "compose",
                "-p",
                project,
                "-f",
                "compose.yaml",
                "-f",
                "backend/tests/integration/compose.test.yaml",
                *args,
            ],
            cwd="..",
            env=env,
            input=stdin,
            text=True,
            timeout=90,
        ).strip()

    name = uuid4().hex
    old = secrets.token_urlsafe()
    try:
        compose("up", "-d", "--wait", "db", "cache")
        compose("run", "--rm", "-T", "manage")
        compose(
            "run",
            "--rm",
            "-T",
            "manage",
            "python",
            "-m",
            "app.maintenance",
            "bootstrap",
            stdin=name + "\n" + old + "\n",
        )
        compose("up", "-d", "--no-build")
        port = compose("port", "api", "8000").split(":")[-1]
        url = "https://127.0.0.1:" + port
        new = secrets.token_urlsafe()
        with api_client(url) as client:
            wait_for_api(client)
            login(client, name, old, new_password=new)
            cookies = client.cookies

        yield compose, url, cookies

        logs = compose("logs", "--no-color")
        for marker in (old, new, "Текст файла", "Привет", cookies["gateway_session"]):
            if marker in logs:
                pytest.fail("Обнаружены чувствительные данные в журнале")
    finally:
        compose("down", "--volumes", "--timeout", "3")


def new_chat(client: httpx.Client) -> str:
    client.headers["X-CSRF-Token"] = client.get(AUTH + "/csrf").json()["csrf_token"]
    response = client.post(CHATS, json={"title": "Проверка"})
    assert response.status_code == 201
    return CHATS + "/" + response.json()["chat_id"]


def test_uvicorn_overload(stack: Stack) -> None:
    compose, url, _ = stack
    with ExitStack() as connections:
        statuses = []
        # Каждый клиент оставляет своё HTTPS-соединение открытым до выхода из блока.
        for _ in range(8):
            client = connections.enter_context(api_client(url))
            statuses.append(client.get("/health/live").status_code)

    assert set(statuses) == {200, 503}
    with api_client(url) as client:
        wait_for_api(client)

    logs = compose("logs", "--no-log-prefix", "--no-color", "api")
    events = [json.loads(line) for line in logs.splitlines() if "CONCURRENCY_LIMIT" in line]
    expected = dict(service="lk", event="http", status=503, code="CONCURRENCY_LIMIT")
    assert events == [expected] * statuses.count(503)


def test_ocr_isolation_and_recovery(stack: Stack) -> None:
    compose, url, cookies = stack
    # Docker Desktop может оставлять неактивные туннельные интерфейсы.
    check_network = """
import os
from pathlib import Path

assert os.geteuid() != 0
for flags in Path("/sys/class/net").glob("*/flags"):
    if flags.parent.name != "lo":
        assert not int(flags.read_text(), 16) & 1
assert len(Path("/proc/net/route").read_text().splitlines()) == 1
"""
    compose("exec", "-T", "ocr", "python", "-c", check_network)
    with api_client(url, cookies) as client:
        files = new_chat(client) + "/attachments"
        check_ocr_recovery(compose, client, files)


def upload_text(compose: Compose, client: httpx.Client, chat: str) -> str:
    files = chat + "/attachments"
    upload = client.post(
        files, files={"file": ("test.txt", "Текст файла".encode(), "text/plain")}
    )
    assert upload.status_code == 202
    file_id: str = upload.json()["attachment_id"]
    assert wait_for_result(client, files + "/" + file_id)["status"] == "ready"
    assert not compose("exec", "-T", "coordinator", "ls", "-A", "/uploads")
    assert not compose("exec", "-T", "ocr", "ls", "-A", "/jobs")
    return file_id


def check_incidents(client: httpx.Client, chat: str) -> None:
    client.headers["X-CSRF-Token"] = client.get(AUTH + "/csrf").json()["csrf_token"]
    for model, expected in [("demo-block", "blocked"), ("demo-mask-error", "failed")]:
        request_id = uuid4().hex
        command = dict(
            request_id=request_id,
            text="Проверка",
            model_preference=dict(mode="required", model_id=model),
        )
        assert client.post(chat + "/requests", json=command).status_code == 202
        assert wait_for_result(client, RESULT + request_id)["status"] == expected
        assert client.post(chat + "/requests", json=command).status_code == 200

    assert wait_for_usage(client, 3) == dict(
        requests=3,
        input_tokens_known=1,
        output_tokens_known=1,
        unknown_usage_requests=1,
        alerts=2,
    )
    incidents = client.get(ADMIN + "/alerts").json()["items"]
    assert sorted(item["verdict"] for item in incidents) == ["block", "mask"]


def test_delivery_after_redis_restart(stack: Stack) -> None:
    compose, url, cookies = stack
    with api_client(url, cookies) as client:
        chat = new_chat(client)
        model = client.get(BASE + "/models").json()["models"][0]["model_id"]
        file_id = upload_text(compose, client, chat)

        # Событие должно пережить остановку получателя и перезапуск Redis.
        compose("stop", "events")
        request_id = uuid4().hex
        payload = dict(
            request_id=request_id,
            text="Привет",
            attachment_ids=[file_id],
            model_preference=dict(mode="required", model_id=model),
        )
        assert client.post(chat + "/requests", json=payload).status_code == 202

    # Во время обработки у пользователя нет открытого соединения с API.
    time.sleep(2)
    with api_client(url, cookies) as viewer:
        answer = wait_for_result(viewer, RESULT + request_id)
        assert answer["status"] == "done" and answer["request_id"] == request_id
        history = viewer.get(chat + "/messages").json()["items"]
        assert [m["role"] for m in history] == ["user", "assistant"]
        assert history[1]["content"] == answer["answer"] == "Ответ локальной заглушки"

        compose("restart", "events-redis")
        compose("start", "events")
        assert wait_for_usage(viewer, 1)["input_tokens_known"] == 1
        check_incidents(viewer, chat)
