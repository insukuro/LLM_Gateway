"""Bounded in-process execution with durable task state in SQLite."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.api_models import CheckRequest, Done
from app.core.config import settings
from app.detector.person import person_recognizer
from app.detector.stub import decide_fragments
from app.errors import ApiError
from app.tasks.store import JsonObject, TaskStore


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


class TaskService:
    def __init__(self, store: TaskStore) -> None:
        self.store = store
        self.executor = ThreadPoolExecutor(max_workers=settings.DLP_WORKERS)
        self.inflight = 0
        self.monitors: set[asyncio.Task[None]] = set()
        self.closed = False
        self.initialized = False
        self.init_lock = threading.Lock()
        self.maintenance = asyncio.create_task(self._maintain())

    def initialize(self) -> bool:
        with self.init_lock:
            if self.initialized:
                return True
            try:
                self.store.initialize()
            except (sqlite3.Error, OSError):
                return False
            self.initialized = True
            return True

    def ready(self) -> bool:
        return not self.closed and self.initialize() and self.store.ready()

    def get(self, principal: str, request_id: str) -> JsonObject:
        if not self.initialize():
            raise ApiError(503, request_id)
        return self.store.get(principal, request_id)

    async def _maintain(self) -> None:
        while True:
            await asyncio.sleep(30)
            if not self.initialized:
                continue
            try:
                self.store.purge_expired()
            except sqlite3.Error:
                continue

    def submit(self, principal: str, request: CheckRequest) -> JsonObject:
        if not self.initialize():
            raise ApiError(503, request.request_id)
        capacity = settings.DLP_WORKERS + settings.DLP_QUEUE_SIZE
        result, created = self.store.create_or_get(
            principal,
            request,
            not self.closed and person_recognizer.loaded and self.inflight < capacity,
        )
        if not created:
            return result
        loop = asyncio.get_running_loop()
        try:
            future = self.executor.submit(process, request)
        except RuntimeError:
            self.store.complete(principal, request.request_id, None)
            raise
        self.inflight += 1

        def release(_: object) -> None:
            if not loop.is_closed():
                loop.call_soon_threadsafe(self._release)

        future.add_done_callback(release)
        monitor = asyncio.create_task(
            self._monitor(principal, request.request_id, asyncio.wrap_future(future))
        )
        self.monitors.add(monitor)
        monitor.add_done_callback(self.monitors.discard)
        return result

    def _release(self) -> None:
        self.inflight -= 1

    async def _monitor(
        self, principal: str, request_id: str, future: asyncio.Future[JsonObject]
    ) -> None:
        result: JsonObject | None = None
        message: str | None = None
        try:
            result = await asyncio.wait_for(
                asyncio.shield(future), timeout=settings.DLP_PROCESSING_TIMEOUT_SECONDS
            )
        except TimeoutError:
            future.cancel()
            message = "Task processing timed out"
        except asyncio.CancelledError:
            raise
        except Exception:
            message = "Task processing failed"
        # A late worker cannot overwrite a timeout or a recovered task.
        while True:
            try:
                self.store.complete(principal, request_id, result, message)
                return
            except sqlite3.Error:
                # Retry terminal persistence after a transient storage failure.
                await asyncio.sleep(0.5)

    async def close(self) -> None:
        self.closed = True
        self.maintenance.cancel()
        for monitor in self.monitors:
            monitor.cancel()
        await asyncio.gather(self.maintenance, *self.monitors, return_exceptions=True)
        try:
            if self.initialized:
                self.store.fail_pending()
        except sqlite3.Error:
            # Recovery will fail pending tasks on the next successful startup.
            pass
        finally:
            self.executor.shutdown(wait=False, cancel_futures=True)
