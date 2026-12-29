"""Замеры DLP 2 по контракту K2: холодный старт, память, p50 и p95, ошибки.

Отправляет синтетические пакеты и измеряет время от POST до done.
Тексты фрагментов и токен в вывод не попадают.

Запуск:
    DLP_SERVICE_TOKEN=<токен> python scripts/measure.py --url https://<имя-сервиса>
"""

from __future__ import annotations

import argparse
import math
import os
import shlex
import ssl
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx

SIZES_KIB = (1, 16, 64)
CONCURRENCY = (1, 5, 20)
FRAGMENT_BYTES = 4096
DEADLINE_S = 20.0

# Значения вымышленные: домен .invalid, нулевые номера, тестовый номер карты.
SENTENCE = (
    "Подготовьте ответ клиенту по обращению о сроках поставки и условиях договора. "
    "Почта для связи user@example.invalid, телефон +7 900 000-00-00, "
    "карта 4111 1111 1111 1111. "
)
UNITS = {"b": 1, "kb": 1000, "kib": 1024, "mb": 1000**2, "mib": 1024**2, "gib": 1024**3}


@dataclass
class Level:
    size_kib: int
    concurrency: int
    times_ms: list[float] = field(default_factory=list)
    errors: Counter[str] = field(default_factory=Counter)


def make_fragments(size_bytes: int) -> list[dict[str, str]]:
    """Фрагменты с суммарным размером текста ровно size_bytes в UTF-8."""
    fragments = []
    left = size_bytes
    while left > 0:
        limit = min(left, FRAGMENT_BYTES)
        repeats = limit // len(SENTENCE.encode()) + 1
        text = (SENTENCE * repeats).encode()[:limit].decode(errors="ignore")
        text += " " * (limit - len(text.encode()))
        fragments.append({"id": f"f{len(fragments) + 1}", "text": text})
        left -= limit
    return fragments


def percentile(values: list[float], share: float) -> float:
    """Перцентиль методом ближайшего ранга."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def parse_memory(value: str) -> int:
    """'123.4MiB / 7.6GiB' -> байты занятой памяти."""
    used = value.split("/")[0].strip().lower()
    number = used.rstrip("bikmg")
    return int(float(number) * UNITS[used[len(number) :]])


class MemorySampler:
    """Опрашивает docker stats в фоне и запоминает наибольшее значение."""

    def __init__(self, docker: list[str], container: str) -> None:
        self.command = [*docker, "stats", "--no-stream", "--format", "{{.MemUsage}}", container]
        if docker[0] == "ssh":
            # Удалённая оболочка разбирает строку повторно: фигурные скобки берём в кавычки.
            self.command[-2] = "'{{.MemUsage}}'"
        self.peak = 0
        self.samples = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def sample(self) -> None:
        try:
            done = subprocess.run(
                self.command, capture_output=True, text=True, timeout=15, check=True
            )
            used = parse_memory(done.stdout)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            return
        self.peak = max(self.peak, used)
        self.samples += 1

    def _run(self) -> None:
        while not self._stop.wait(0.5):
            self.sample()

    def __enter__(self) -> MemorySampler:
        self.sample()
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(timeout=20)
        self.sample()


def send(client: httpx.Client, fragments: list[dict[str, str]], interval: float) -> str:
    """Один запрос от POST до done. Возвращает 'ok' или код ошибки."""
    request_id = str(uuid.uuid4())
    deadline = time.monotonic() + DEADLINE_S
    try:
        response = client.post(
            "/interop/v1/check", json={"request_id": request_id, "fragments": fragments}
        )
        while True:
            if response.status_code not in {200, 202}:
                return f"HTTP_{response.status_code}"
            body = response.json()
            if body.get("status") == "done":
                return "ok"
            if body.get("status") != "pending":
                return str(body.get("error", {}).get("code", "FAILED"))
            if time.monotonic() >= deadline:
                return "DEADLINE"
            time.sleep(interval)
            response = client.get(f"/interop/v1/check/{request_id}")
    except (httpx.HTTPError, ValueError) as exc:
        return type(exc).__name__


def run_level(client: httpx.Client, level: Level, total: int, interval: float) -> None:
    fragments = make_fragments(level.size_kib * 1024)

    def one(_: int) -> None:
        started = time.perf_counter()
        outcome = send(client, fragments, interval)
        elapsed = (time.perf_counter() - started) * 1000
        if outcome == "ok":
            level.times_ms.append(elapsed)
        else:
            level.errors[outcome] += 1

    with ThreadPoolExecutor(max_workers=level.concurrency) as pool:
        list(pool.map(one, range(total)))


def is_ready(client: httpx.Client) -> bool:
    try:
        return client.get("/health/ready").status_code == 200
    except httpx.HTTPError:
        return False


def cold_start(
    client: httpx.Client, docker: list[str], container: str, interval: float
) -> str:
    """Перезапускает контейнер и измеряет время до готовности и первого ответа."""
    started = time.perf_counter()
    subprocess.run(
        [*docker, "restart", container], check=True, capture_output=True, timeout=120
    )
    limit = time.monotonic() + 120
    while not is_ready(client):
        if time.monotonic() >= limit:
            return "сервис не стал готов за 120 с"
        time.sleep(0.1)
    ready = time.perf_counter() - started
    first_started = time.perf_counter()
    outcome = send(client, make_fragments(1024), interval)
    first = (time.perf_counter() - first_started) * 1000
    return (
        f"перезапуск до готовности {ready:.1f} с, "
        f"первый запрос 1 KiB {first:.0f} мс ({outcome})"
    )


def report(levels: list[Level], header: list[str]) -> str:
    lines = [*header, "", "| Пакет, KiB | Параллельно | Успешно | p50, мс | p95, мс | Ошибки |"]
    lines.append("|---|---|---|---|---|---|")
    for level in levels:
        ok = len(level.times_ms)
        p50 = f"{percentile(level.times_ms, 0.50):.0f}" if ok else "—"
        p95 = f"{percentile(level.times_ms, 0.95):.0f}" if ok else "—"
        errors = ", ".join(f"{code}: {count}" for code, count in sorted(level.errors.items()))
        lines.append(
            f"| {level.size_kib} | {level.concurrency} | {ok} | {p50} | {p95} | {errors or '0'} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Замеры DLP 2")
    parser.add_argument("--url", default=os.getenv("DLP_URL", "https://localhost"))
    parser.add_argument("--requests", type=int, default=100, help="запросов на уровень")
    parser.add_argument("--poll-interval", type=float, default=0.05, help="интервал GET, с")
    parser.add_argument("--container", help="имя контейнера для замера памяти")
    parser.add_argument("--docker", default="docker", help='например "ssh user@host docker"')
    parser.add_argument("--cold-start", action="store_true", help="перезапустить контейнер")
    parser.add_argument("--output", type=Path, help="файл для отчёта")
    args = parser.parse_args()

    token = os.getenv("DLP_SERVICE_TOKEN")
    if not token:
        print("Укажите DLP_SERVICE_TOKEN", file=sys.stderr)
        return 2
    if args.requests < 1 or args.poll_interval <= 0:
        print("--requests и --poll-interval должны быть больше нуля", file=sys.stderr)
        return 2
    if args.cold_start and not args.container:
        print("Для --cold-start укажите --container", file=sys.stderr)
        return 2

    docker = shlex.split(args.docker)
    tls = ssl.create_default_context(cafile=os.getenv("DLP_TLS_CA_FILE") or None)
    limits = httpx.Limits(max_connections=max(CONCURRENCY) + 1)
    levels = [Level(size, parallel) for size in SIZES_KIB for parallel in CONCURRENCY]
    header = [
        f"# Замеры DLP 2 от {datetime.now().astimezone():%d.%m.%Y %H:%M %z}",
        "",
        f"- Адрес: {args.url}",
        f"- Запросов на уровень: {args.requests}",
        f"- Интервал опроса GET: {args.poll_interval * 1000:.0f} мс (входит в измеренное время)",
    ]

    with httpx.Client(
        base_url=args.url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=DEADLINE_S,
        verify=tls,
        limits=limits,
    ) as client:
        if args.cold_start:
            try:
                result = cold_start(client, docker, args.container, args.poll_interval)
            except (OSError, subprocess.SubprocessError):
                print("Не удалось перезапустить контейнер", file=sys.stderr)
                return 2
            header.append(f"- Холодный старт: {result}")
        else:
            header.append("- Холодный старт: не измерялся")
        if not is_ready(client):
            print("Сервис не готов: проверьте адрес и /health/ready", file=sys.stderr)
            return 2

        sampler = MemorySampler(docker, args.container) if args.container else None
        if sampler:
            sampler.__enter__()
        try:
            for level in levels:
                print(f"{level.size_kib} KiB, параллельно {level.concurrency}", file=sys.stderr)
                run_level(client, level, args.requests, args.poll_interval)
        finally:
            if sampler:
                sampler.__exit__()

    if sampler and sampler.samples:
        header.append(
            f"- Пиковая память контейнера: {sampler.peak / 1024**2:.0f} MiB "
            f"(наибольшее из {sampler.samples} опросов docker stats)"
        )
    else:
        header.append("- Пиковая память контейнера: не измерялась")

    text = report(levels, header)
    print(text)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    return 1 if any(level.errors for level in levels) else 0


if __name__ == "__main__":
    sys.exit(main())
