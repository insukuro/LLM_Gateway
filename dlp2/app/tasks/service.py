"""Bounded in-process execution of tasks."""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.api_models import CheckRequest, Done
from app.core.config import settings
from app.detector.person import person_recognizer
from app.detector.stub import decide_fragments
from app.tasks.store import JsonObject, TaskRecord, TaskStore


def process(request: CheckRequest) -> JsonObject:
    decision = decide_fragments([fragment.model_dump() for fragment in request.fragments])
    result: dict[str, Any] = {
        "request_id": request.request_id,
        "status": "done",
        "verdict": decision["verdict"],
        "fragments": decision["fragments"],
        "incident": decision["incident"],
    }
    return Done.model_validate(result).model_dump(exclude_none=True)


class WorkItem:
    """Release queued input on cancellation, even before the executor dequeues it."""

    def __init__(self, request: CheckRequest) -> None:
        self._request: CheckRequest | None = request
        self._lock = threading.Lock()

    def clear(self) -> None:
        with self._lock:
            self._request = None

    def run(self) -> JsonObject | None:
        with self._lock:
            request, self._request = self._request, None
        if request is None:
            return None
        try:
            return process(request)
        except Exception:
            # Do not let a traceback retaining request data escape into the future.
            return None


class TaskService:
    """Submit on the application event loop. Store operations are independently locked."""

    def __init__(self, store: TaskStore) -> None:
        self.store = store
        self.executor = ThreadPoolExecutor(max_workers=settings.DLP_WORKERS)
        self.inflight = 0
        self.monitors: set[asyncio.Task[None]] = set()
        self.closed = False
        self.changed = asyncio.Event()
        self.maintenance = asyncio.create_task(self._maintain())

    def ready(self) -> bool:
        return not self.closed and self.store.ready

    def get(self, principal: str, request_id: str) -> JsonObject:
        return self.store.get(principal, request_id)

    async def _maintain(self) -> None:
        while True:
            self.changed.clear()
            self.store.purge_expired()
            delay = min(30, self.store.seconds_until_cleanup())
            try:
                await asyncio.wait_for(self.changed.wait(), timeout=delay)
            except TimeoutError:
                pass

    def submit(self, principal: str, request: CheckRequest) -> JsonObject:
        capacity = settings.DLP_WORKERS + settings.DLP_QUEUE_SIZE
        result, record = self.store.create_or_get(
            principal,
            request,
            not self.closed
            and (not settings.DLP_DETECT_PERSON or person_recognizer.loaded)
            and self.inflight < capacity,
        )
        if record is None:
            return result
        self.changed.set()
        loop = asyncio.get_running_loop()
        item = WorkItem(request)
        try:
            future = self.executor.submit(item.run)
        except RuntimeError:
            item.clear()
            self.store.complete(principal, request.request_id, record, None)
            raise
        self.inflight += 1

        def release(_: object) -> None:
            if not loop.is_closed():
                loop.call_soon_threadsafe(self._release)

        future.add_done_callback(release)
        monitor = asyncio.create_task(
            self._monitor(principal, request.request_id, record, item, asyncio.wrap_future(future))
        )
        self.monitors.add(monitor)
        monitor.add_done_callback(self.monitors.discard)
        return result

    def _release(self) -> None:
        self.inflight -= 1

    async def _monitor(
        self,
        principal: str,
        request_id: str,
        record: TaskRecord,
        item: WorkItem,
        future: asyncio.Future[JsonObject | None],
    ) -> None:
        result: JsonObject | None = None
        message: str | None = None
        try:
            result = await asyncio.wait_for(
                asyncio.shield(future), timeout=settings.DLP_PROCESSING_TIMEOUT_SECONDS
            )
        except TimeoutError:
            message = "Task processing timed out"
        except asyncio.CancelledError:
            raise
        except Exception:
            message = "Task processing failed"
        finally:
            item.clear()
            if not future.done():
                future.cancel()
        self.store.complete(principal, request_id, record, result, message)

    async def close(self) -> None:
        self.closed = True
        self.maintenance.cancel()
        for monitor in self.monitors:
            monitor.cancel()
        await asyncio.gather(self.maintenance, *self.monitors, return_exceptions=True)
        self.store.clear()
        self.executor.shutdown(wait=False, cancel_futures=True)
