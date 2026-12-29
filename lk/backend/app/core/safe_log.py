"""Журнал приложения принимает только известные события и служебные значения."""

import json
from collections.abc import Callable
from time import monotonic
from uuid import UUID

EVENTS = {
    "startup",
    "http",
    "router",
    "catalog",
    "delivery",
    "ocr",
    "events",
    "cleanup",
    "worker",
}
CODES = {
    "DEMO_ON",
    "DEMO_OFF",
    "QUEUE_DELAY",
    "CONCURRENCY_LIMIT",
    "DATABASE",
    "NETWORK",
    "INVALID_EVENT",
    "DUPLICATE_RESULT",
    "WRONG_OWNER",
    "EXTRACTION_FAILED",
    "FAILED",
    "EXPIRED",
    "RETRY",
    "INTERNAL_ERROR",
}


def log(
    event: str,
    *,
    started: float | None = None,
    status: int | None = None,
    code: str | None = None,
    request_id: UUID | None = None,
    age_seconds: int | None = None,
) -> None:
    # Не принимаем произвольные поля, тексты исключений и клиентские request_id.
    if event not in EVENTS:
        return
    record: dict[str, str | int] = {"service": "lk", "event": event}
    if started is not None:
        record["duration_ms"] = max(0, round((monotonic() - started) * 1000))
    if type(status) is int and 100 <= status <= 599:
        record["status"] = status
    if type(age_seconds) is int and age_seconds >= 0:
        record["age_seconds"] = age_seconds
    if isinstance(request_id, UUID):
        record["request_id"] = str(request_id)
    if code in CODES and code is not None:
        record["code"] = code
    print(json.dumps(record), flush=True)


def run_worker(main: Callable[[], None]) -> None:
    # При аварии контейнер перезапустится без вывода трассировки с данными задания.
    try:
        main()
    except Exception:
        log("worker", code="INTERNAL_ERROR")
        raise SystemExit(1) from None
