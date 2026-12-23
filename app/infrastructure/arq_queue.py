from __future__ import annotations

from arq.connections import ArqRedis

from app.application.ports import TaskQueue


class ArqTaskQueue(TaskQueue):
    def __init__(self, pool: ArqRedis):
        self.pool = pool

    async def enqueue_check(self, *, request_id: str) -> None:
        await self.pool.enqueue_job("check_job", request_id)  # было "mask_check"

    async def ping(self) -> bool:
        try:
            await self.pool.ping()
            return True
        except Exception:
            return False