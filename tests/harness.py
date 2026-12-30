"""Orchestrates Redis + API + worker as subprocesses for integration tests.

Single context manager `services()` starts everything, waits until the API
reports /health/ready=200, and tears everything down on exit (even on error).
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVICE_TOKEN = "test-token-please-change"
STARTUP_TIMEOUT_S = 30.0


@dataclass
class Services:
    redis_container: str
    api_proc: subprocess.Popen
    worker_proc: subprocess.Popen
    redis_port: int
    api_port: int
    token: str
    base_url: str = field(init=False)

    def __post_init__(self) -> None:
        self.base_url = f"http://127.0.0.1:{self.api_port}"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_port(host: str, port: int, timeout: float = STARTUP_TIMEOUT_S) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"port {host}:{port} did not open in {timeout}s")


def _wait_for_http(url: str, timeout: float = STARTUP_TIMEOUT_S) -> None:
    deadline = time.monotonic() + timeout
    last_status: int | None = None
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=1.0)
            last_status = r.status_code
            if r.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise RuntimeError(f"URL {url} did not become ready in {timeout}s (last={last_status})")


def _env(redis_port: int, token: str) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "DLP_SERVICE_TOKEN": token,
            "DLP_REDIS_HOST": "127.0.0.1",
            "DLP_REDIS_PORT": str(redis_port),
            "DLP_REDIS_DB": "0",
            "DLP_REDIS_PASSWORD": "",
            "DLP_BLACKLIST_PATH": str(REPO_ROOT / "config" / "blacklist.yaml"),
            # Изоляция от внешнего .env: явные значения выше перекрывают файл.
            "PYTHONPATH": str(REPO_ROOT),
            "DLP_WORKER_POLL_DELAY": "0.02",
        }
    )
    return env


def _start_redis() -> tuple[str, int]:
    if shutil.which("docker") is None:
        raise RuntimeError("docker is required to run integration tests")
    port = _free_port()
    name = f"dlp-test-redis-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        [
            "docker", "run", "-d", "--rm",
            "--name", name,
            "-p", f"127.0.0.1:{port}:6379",
            "redis:7-alpine",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    try:
        _wait_for_port("127.0.0.1", port)
    except Exception:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        raise
    return name, port


def _start_api(redis_port: int, token: str) -> tuple[subprocess.Popen, int]:
    port = _free_port()
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "app.main:app",
            "--host", "127.0.0.1", "--port", str(port),
            "--log-level", "warning",
        ],
        cwd=str(REPO_ROOT),
        env=_env(redis_port, token),
    )
    _wait_for_http(f"http://127.0.0.1:{port}/health/ready")
    return proc, port


def _start_worker(redis_port: int, token: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "arq", "app.workers.settings.WorkerSettings"],
        cwd=str(REPO_ROOT),
        env=_env(redis_port, token),
    )


def _terminate(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


@contextmanager
def services():
    redis_container: str | None = None
    api_proc: subprocess.Popen | None = None
    worker_proc: subprocess.Popen | None = None
    try:
        redis_container, redis_port = _start_redis()
        api_proc, api_port = _start_api(redis_port, SERVICE_TOKEN)
        worker_proc = _start_worker(redis_port, SERVICE_TOKEN)
        yield Services(
            redis_container=redis_container,
            api_proc=api_proc,
            worker_proc=worker_proc,
            redis_port=redis_port,
            api_port=api_port,
            token=SERVICE_TOKEN,
        )
    finally:
        _terminate(worker_proc)
        _terminate(api_proc)
        if redis_container:
            subprocess.run(["docker", "rm", "-f", redis_container], capture_output=True)