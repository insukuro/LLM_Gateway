"""Полный цикл через HTTPS и отдельный процесс worker на временной базе."""

import os
import secrets
import ssl
import subprocess
import time
from uuid import uuid4

import httpx
import pytest


@pytest.mark.skipif(
    os.getenv("LK_CONTAINERS") != "1", reason="Нужны образы ЛК и Docker Compose"
)
def test_containers() -> None:
    # У тестового проекта собственные сеть, базы и тома. Порты назначает Docker.
    project = "lk-test-" + uuid4().hex
    env = dict(os.environ, PUBLIC_ORIGIN="https://localhost:8443")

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
        tls = ssl.create_default_context(cafile="../.tls/cert.pem")
        with httpx.Client(
            base_url="https://127.0.0.1:" + port,
            verify=tls,
            trust_env=False,
            headers={"Origin": env["PUBLIC_ORIGIN"]},
        ) as c:
            for _ in range(60):
                try:
                    if c.get("/health/live").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.2)
            else:
                pytest.fail("API не запустился")
            auth = "/api/v1/auth/"
            new = secrets.token_urlsafe()
            for pwd in (old, new):
                assert (
                    c.post(
                        auth + "login", json=dict(username=name, password=pwd)
                    ).status_code
                    == 200
                )
                c.headers["X-CSRF-Token"] = c.get(auth + "csrf").json()["csrf_token"]
                if pwd == old:
                    assert (
                        c.post(
                            auth + "password", json=dict(old_password=old, new_password=new)
                        ).status_code
                        == 204
                    )
            model = c.get("/api/v1/models").json()["models"][0]["model_id"]
            cid = c.post("/api/v1/chats", json={"title": "Smoke"}).json()["chat_id"]
            chat = "/api/v1/chats/" + cid
            files = chat + "/attachments"
            upload = c.post(
                files, files={"file": ("test.txt", "Текст файла".encode(), "text/plain")}
            )
            assert upload.status_code == 202
            file_id = upload.json()["attachment_id"]
            for _ in range(50):
                state = c.get(files + "/" + file_id).json()["status"]
                if state != "pending":
                    break
                time.sleep(0.2)
            assert state == "ready"
            assert not compose("exec", "-T", "coordinator", "ls", "-A", "/uploads")
            assert not compose("exec", "-T", "ocr", "ls", "-A", "/jobs")
            compose(
                "exec",
                "-T",
                "ocr",
                "python",
                "-c",
                # Docker Desktop оставляет неактивные туннельные интерфейсы.
                "import os; from pathlib import Path; assert os.geteuid()!=0; "
                "assert all(not int(p.read_text(),16)&1 for p in Path('/sys/class/net').glob('*/flags') "
                "if p.parent.name!='lo'); assert len(Path('/proc/net/route').read_text().splitlines())==1",
            )
            # Событие должно пережить остановку получателя и перезапуск Redis.
            compose("stop", "events")
            rid = uuid4().hex
            payload = dict(
                request_id=rid,
                text="Привет",
                attachment_ids=[file_id],
                model_preference=dict(mode="required", model_id=model),
            )
            assert c.post(chat + "/requests", json=payload).status_code == 202
            cookies = c.cookies
        # Пока браузер закрыт, ответ должен попасть в историю ровно один раз.
        time.sleep(2)
        with httpx.Client(
            base_url="https://127.0.0.1:" + port,
            verify=tls,
            trust_env=False,
            cookies=cookies,
        ) as viewer:
            for _ in range(40):
                answer = viewer.get("/api/v1/requests/" + rid).json()
                if answer.get("status") != "pending":
                    break
                time.sleep(0.25)
            assert answer["status"] == "done" and answer["request_id"] == rid
            history = viewer.get(chat + "/messages").json()["items"]
            assert [m["role"] for m in history] == ["user", "assistant"]
            assert history[1]["content"] == answer["answer"] == "Ответ локальной заглушки"
            compose("restart", "events-redis")
            compose("start", "events")
            for _ in range(60):
                usage = viewer.get("/api/v1/admin/usage").json()["items"][0]["summary"]
                if usage["requests"]:
                    break
                time.sleep(0.2)
            assert usage["requests"] == 1 and usage["input_tokens_known"] == 1
            viewer.headers["Origin"] = env["PUBLIC_ORIGIN"]
            viewer.headers["X-CSRF-Token"] = viewer.get(auth + "csrf").json()["csrf_token"]
            for model_id, expected in [
                ("demo-block", "blocked"),
                ("demo-mask-error", "failed"),
            ]:
                request_id = uuid4().hex
                command = dict(
                    request_id=request_id,
                    text="Проверка",
                    model_preference=dict(mode="required", model_id=model_id),
                )
                assert viewer.post(chat + "/requests", json=command).status_code == 202
                for _ in range(50):
                    state = viewer.get("/api/v1/requests/" + request_id).json()["status"]
                    if state != "pending":
                        break
                    time.sleep(0.2)
                assert state == expected
                assert viewer.post(chat + "/requests", json=command).status_code == 200
            for _ in range(30):
                report = viewer.get("/api/v1/admin/usage").json()["items"][0]["summary"]
                if report["requests"] == 3:
                    break
                time.sleep(0.2)
            assert report == dict(
                requests=3,
                input_tokens_known=1,
                output_tokens_known=1,
                unknown_usage_requests=1,
                alerts=2,
            )
            incidents = viewer.get("/api/v1/admin/alerts").json()["items"]
            assert sorted(item["verdict"] for item in incidents) == ["block", "mask"]
        logs = compose("logs", "--no-color")
        for marker in (old, new, "Текст файла", "Привет", cookies["gateway_session"]):
            if marker in logs:
                pytest.fail("Обнаружены чувствительные данные в журнале")
    finally:
        compose("down", "--volumes", "--timeout", "3")
