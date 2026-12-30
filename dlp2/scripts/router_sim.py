"""Router-имитатор для проверки DLP по K2 Interop 1.0.0 и общего теста двух сборок (694).

Отправляет POST /interop/v1/check, опрашивает GET до done/failed (250 мс -> 1 с с jitter,
дедлайн 20 с из LIMITS.md). Тексты и токен не печатаются. Между сборками меняется только URL.

Два набора:
- общий корпус email и phone (tests/fixtures/shared_phone_email.json) - основа сравнения;
- дополнительные типы из tests/corpus/validation.jsonl - расхождением сборок не считаются.

Запуск:
    DLP_SERVICE_TOKEN=<токен> DLP_TLS_CA_FILE=<ca.crt> \
        python -m scripts.router_sim --url https://<адрес> --build <версия> --output protocol.md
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
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

TESTS = Path(__file__).resolve().parents[1] / "tests"
SHARED_PATH = TESTS / "fixtures" / "shared_phone_email.json"
EXTRA_PATH = TESTS / "corpus" / "validation.jsonl"
DISABLED = (
    "person,address,birth_certificate,military_id,vehicle_sts,vehicle_pts,mtpl,employment_book"
)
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


def check(client: httpx.Client, fragments: list[dict]) -> dict:
    """Один цикл Router: POST, затем опрос GET до done/failed."""
    request_id = str(uuid.uuid4())
    deadline = time.monotonic() + DEADLINE_S
    try:
        response = client.post(
            "/interop/v1/check", json={"request_id": request_id, "fragments": fragments}
        )
        delay = POLL_START_S
        while response.status_code in (200, 202):
            body = response.json()
            if body.get("status") in {"done", "failed"}:
                return body
            if time.monotonic() >= deadline:
                return {"status": "failed", "error": {"code": "DLP_TIMEOUT"}}
            time.sleep(delay + random.uniform(0, delay / 2))
            delay = min(delay * 2, POLL_MAX_S)
            response = client.get(f"/interop/v1/check/{request_id}")
        return {"status": "failed", "error": {"code": f"HTTP_{response.status_code}"}}
    except (httpx.HTTPError, ValueError) as exc:
        return {"status": "failed", "error": {"code": type(exc).__name__}}


def problems(result: dict, verdict: str, hidden: list[str], counts: dict | None) -> list[str]:
    """Расхождения ответа с ожиданием. Значения не включаются."""
    if result.get("status") != "done":
        return [f"ошибка {result.get('error', {}).get('code', 'без кода')}"]
    found = []
    if result.get("verdict") != verdict:
        found.append(f"вердикт {result.get('verdict')} вместо {verdict}")
    output = " ".join(item["text"] for item in result.get("fragments", []))
    if any(value in output for value in hidden):
        found.append("значение не скрыто")
    got = result.get("incident", {}).get("entity_counts", {})
    if counts is not None and got != counts:
        found.append(f"entity_counts {got} вместо {counts}")
    return found


def shared_cases() -> list[tuple[str, list[dict], str, list[str], dict]]:
    cases = []
    for example in json.loads(SHARED_PATH.read_text(encoding="utf-8"))["examples"]:
        expected = example["expected"]
        cases.append(
            (
                example["name"],
                example["request"]["fragments"],
                expected["verdict"],
                expected.get("absent_values", []),
                expected.get("entity_counts", {}),
            )
        )
    return cases


def extra_cases(disabled: set[str]) -> list[tuple[str, list[dict], str, list[str], None]]:
    cases = []
    for line in EXTRA_PATH.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        types = {entity["type"] for entity in row["entities"]} | {row.get("target")}
        if row["kind"] == "known_gap" or types & disabled or types <= {"email", "phone"}:
            continue
        values = [entity["value"] for entity in row["entities"]]
        cases.append(
            (row["id"], row["fragments"], "mask" if values else "allow", values, None)
        )
    return cases


def run(client: httpx.Client, title: str, cases: list) -> tuple[list[str], int]:
    mismatches = []
    for name, fragments, verdict, hidden, counts in cases:
        found = problems(check(client, fragments), verdict, hidden, counts)
        if found:
            mismatches.append(f"| {name} | {'; '.join(found)} | [ошибка / различие / вопрос] |")
    lines = [f"## {title}", "", f"Совпало: {len(cases) - len(mismatches)} из {len(cases)}."]
    if mismatches:
        lines += ["", "| Пример | Расхождение | Разбор |", "|---|---|---|", *mismatches]
    return [*lines, ""], len(mismatches)


def main() -> int:
    parser = argparse.ArgumentParser(description="Router-имитатор")
    parser.add_argument("--url", default=os.getenv("DLP_URL", "https://localhost"))
    parser.add_argument("--build", default="[версия сборки]", help="проверяемая сборка")
    parser.add_argument("--disabled", default=DISABLED, help="выключенные типы через запятую")
    parser.add_argument("--output", type=Path, help="файл протокола")
    args = parser.parse_args()
    if not valid_service_url(args.url):
        print("Используйте HTTPS или HTTP на loopback для локальной разработки", file=sys.stderr)
        return 2

    token = os.getenv("DLP_SERVICE_TOKEN")
    if not token:
        print("Укажите DLP_SERVICE_TOKEN", file=sys.stderr)
        return 2

    disabled = {item for item in args.disabled.split(",") if item}
    tls = ssl.create_default_context(cafile=os.getenv("DLP_TLS_CA_FILE") or None)
    headers = {"Authorization": f"Bearer {token}"}
    with httpx.Client(base_url=args.url, headers=headers, timeout=5.0, verify=tls) as client:
        shared, shared_bad = run(client, "Общий корпус: email и phone", shared_cases())
        extra, extra_bad = run(client, "Дополнительные типы", extra_cases(disabled))

    text = "\n".join(
        [
            "# Протокол прогона через Router-имитатор",
            "",
            f"- Дата: {datetime.now().astimezone():%d.%m.%Y %H:%M %z}",
            f"- Адрес: {args.url}",
            f"- Сборка: {args.build}",
            f"- Выключенные типы, не проверялись: {', '.join(sorted(disabled)) or 'нет'}",
            "",
            *shared,
            *extra,
        ]
    )
    print(text)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    return 1 if shared_bad or extra_bad else 0


if __name__ == "__main__":
    sys.exit(main())
