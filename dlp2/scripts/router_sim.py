"""Router-имитатор для локальной проверки DLP 2 по K2 Interop 1.0.0.

Отправляет POST /interop/v1/check для каждого примера из tests/fixtures/k2_examples.json,
опрашивает GET до done/failed (250 мс -> 1 с с jitter, дедлайн 20 с из LIMITS.md)
и печатает вердикт. Тексты фрагментов не печатаются.

Запуск:
    DLP_SERVICE_TOKEN=<токен> python scripts/router_sim.py [--url http://127.0.0.1:8000]
"""

from __future__ import annotations

import argparse
import json
import os
import random
import ssl
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx

EXAMPLES_PATH = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "k2_examples.json"
POLL_START_S = 0.25
POLL_MAX_S = 1.0
DEADLINE_S = 20.0


def valid_service_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
    except ValueError:
        return False
    if not hostname or parsed.username or parsed.password:
        return False
    return parsed.scheme == "https" or (
        parsed.scheme == "http" and hostname in {"localhost", "127.0.0.1", "::1"}
    )


def poll(client: httpx.Client, request_id: str) -> dict:
    delay = POLL_START_S
    deadline = time.monotonic() + DEADLINE_S
    while time.monotonic() < deadline:
        response = client.get(f"/interop/v1/check/{request_id}")
        if response.status_code != 200:
            return {"status": "failed", "error": {"code": f"HTTP_{response.status_code}"}}
        body = response.json()
        if body.get("status") in {"done", "failed"}:
            return body
        time.sleep(delay + random.uniform(0, delay / 2))
        delay = min(delay * 2, POLL_MAX_S)
    return {"status": "failed", "error": {"code": "DLP_TIMEOUT"}}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=os.getenv("DLP_URL", "https://localhost"))
    args = parser.parse_args()
    if not valid_service_url(args.url):
        print("Используйте HTTPS или HTTP на loopback для локальной разработки", file=sys.stderr)
        return 2

    token = os.getenv("DLP_SERVICE_TOKEN")
    if not token:
        print("Укажите DLP_SERVICE_TOKEN", file=sys.stderr)
        return 2

    examples = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))["examples"]
    failures = 0
    headers = {"Authorization": f"Bearer {token}"}

    tls = ssl.create_default_context(cafile=os.getenv("DLP_TLS_CA_FILE") or None)
    with httpx.Client(base_url=args.url, headers=headers, timeout=5.0, verify=tls) as client:
        for example in examples:
            request = dict(example["request"])
            # Новый request_id на каждый запуск, чтобы повтор не давал 409.
            request["request_id"] = f"{request['request_id']}-{uuid.uuid4().hex[:8]}"
            started = time.monotonic()
            created = client.post("/interop/v1/check", json=request)
            if created.status_code == 202:
                result = poll(client, request["request_id"])
            elif created.status_code == 200:
                result = created.json()
            else:
                result = {"status": "failed", "error": {"code": f"HTTP_{created.status_code}"}}
            elapsed_ms = int((time.monotonic() - started) * 1000)

            verdict = result.get("verdict", "-")
            expected = example["expected"]["verdict"]
            ok = result.get("status") == "done" and verdict == expected
            failures += 0 if ok else 1
            code = result.get("error", {}).get("code", "")
            print(
                f"{'OK  ' if ok else 'FAIL'} {example['name']:<36} "
                f"status={result.get('status')} verdict={verdict} expected={expected} "
                f"counts={result.get('incident', {}).get('entity_counts', {})} "
                f"{code} {elapsed_ms} ms"
            )

    print(f"Итого: {len(examples) - failures}/{len(examples)} сценариев совпали с ожиданием")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
