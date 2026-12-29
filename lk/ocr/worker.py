"""Родитель ограничивает время обработки всего файла, включая дочерний Tesseract."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

JOBS = Path("/jobs")


def process(source: Path) -> None:
    temporary = source.with_suffix(".tmp")
    result = source.with_suffix(".result")
    child = subprocess.Popen(
        [sys.executable, __file__, str(source)],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        child.wait(timeout=60)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.wait()
    if child.returncode:
        temporary.write_bytes(b"")
    # Публикуем результат атомарно. Пустой файл означает отказ целиком.
    temporary.replace(result)
    source.unlink(missing_ok=True)


def run() -> None:
    while True:
        for ticket in JOBS.glob("*.ticket"):
            try:
                source = ticket.with_suffix(ticket.read_text())
                if source.is_file() and not source.with_suffix(".result").exists():
                    process(source)
                ticket.unlink(missing_ok=True)
            except OSError:
                continue
        time.sleep(0.2)


if __name__ == "__main__":
    # Проверяем настройки при старте, до чтения первого задания из очереди.
    try:
        from extract import extract
    except ValueError as exc:
        raise SystemExit(str(exc)) from None

    if len(sys.argv) == 1:
        run()
    else:
        path = Path(sys.argv[1])
        path.with_suffix(".tmp").write_text(extract(path), encoding="utf-8")
