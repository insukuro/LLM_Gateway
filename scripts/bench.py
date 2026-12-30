#!/usr/bin/env python3
"""Benchmark DLP service: startup, sequential, parallel, sizes, many fragments."""

from __future__ import annotations

import asyncio
import statistics
import time
import uuid
from dataclasses import dataclass

import httpx

from tests.harness import services


@dataclass
class Result:
    ok: bool
    latency_s: float
    status: int
    verdict: str | None = None
    error: str | None = None


def _make_request(prefix: str) -> dict:
    return {
        "request_id": f"bench-{prefix}-{uuid.uuid4().hex[:8]}",
        "fragments": [
            {"id": "f1", "text": "Почта: user@example.com, тел: +7 900 000-00-01"}
        ],
    }


async def _one(
    client: httpx.AsyncClient,
    req: dict,
    *,
    poll_interval: float = 0.01,
    timeout_s: float = 15.0,
) -> Result:
    """Отправить, дождаться done/failed. Никаких assert — 4xx/5xx → Result(ok=False)."""
    t0 = time.monotonic()

    try:
        r = await client.post("/interop/v1/check", json=req)
    except httpx.HTTPError as e:
        return Result(False, time.monotonic() - t0, 0, error=f"POST: {e}")

    if r.status_code >= 400:
        body = None
        try:
            body = r.json()
        except ValueError:
            body = r.text[:200]
        return Result(False, time.monotonic() - t0, r.status_code, error=str(body))

    if r.status_code == 202:
        rid = req["request_id"]
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            g = await client.get(f"/interop/v1/check/{rid}")
            if g.status_code >= 400:
                return Result(
                    False, time.monotonic() - t0, g.status_code,
                    error=f"GET: {g.status_code}",
                )
            j = g.json()
            if j.get("status") != "pending":
                return Result(
                    True, time.monotonic() - t0, 200, verdict=j.get("verdict")
                )
            await asyncio.sleep(poll_interval)
        return Result(False, time.monotonic() - t0, 0, error="timeout")

    # 200 — done сразу (idempotent repeat)
    j = r.json()
    return Result(True, time.monotonic() - t0, 200, verdict=j.get("verdict"))


def _fmt(res: Result) -> str:
    if res.ok:
        return f"{res.latency_s * 1000:.1f}ms  verdict={res.verdict}"
    return f"HTTP {res.status}  {res.error}"


async def bench_sequential(client: httpx.AsyncClient, n: int) -> list[Result]:
    return [await _one(client, _make_request(f"seq-{i}")) for i in range(n)]


async def bench_parallel(
    client: httpx.AsyncClient, n: int, concurrency: int
) -> tuple[float, list[Result]]:
    sem = asyncio.Semaphore(concurrency)

    async def limited(i: int) -> Result:
        async with sem:
            return await _one(client, _make_request(f"par-{i}"))

    t0 = time.monotonic()
    results = await asyncio.gather(*(limited(i) for i in range(n)))
    return time.monotonic() - t0, results


def _stats(results: list[Result]) -> str:
    times = sorted(r.latency_s for r in results if r.ok)
    if not times:
        return "все запросы провалились"
    return (
        f"ok={len(times)}/{len(results)} "
        f"mean={statistics.mean(times) * 1000:.1f}ms "
        f"median={statistics.median(times) * 1000:.1f}ms "
        f"p95={times[int(len(times) * 0.95)] * 1000:.1f}ms "
        f"max={times[-1] * 1000:.1f}ms"
    )


def _unit_bytes() -> bytes:
    return "Почта: user@example.com, тел: +7 900 000-00-01. ".encode("utf-8")


def _make_of_bytes(n_bytes: int) -> str:
    unit = _unit_bytes()
    buf = (unit * (n_bytes // len(unit) + 1))[:n_bytes]
    return buf.decode("utf-8", errors="ignore")


async def bench_sizes(client: httpx.AsyncClient) -> None:
    print("\n--- sizes ---")
    for label, n in [
        ("50B", 50),
        ("1KB", 1_000),
        ("10KB", 10_000),
        ("50KB", 50_000),
        ("99KB", 99_000),
        ("100KB+1", 100_001),  # должно дать 413
    ]:
        text = _make_of_bytes(n)
        req = {
            "request_id": f"size-{label}-{uuid.uuid4().hex[:8]}",
            "fragments": [{"id": "f1", "text": text}],
        }
        res = await _one(client, req)
        print(f"size {label:8s} ({len(text.encode('utf-8')):>6}B): {_fmt(res)}")


async def bench_many_fragments(client: httpx.AsyncClient) -> None:
    print("\n--- many fragments ---")

    # 100 × 8KB = 800KB — в пределах max_total_bytes=1_000_000
    text = _make_of_bytes(8_000)
    req_ok = {
        "request_id": f"many-ok-{uuid.uuid4().hex[:8]}",
        "fragments": [{"id": f"f{i}", "text": text} for i in range(100)],
    }
    total_b = sum(len(f["text"].encode("utf-8")) for f in req_ok["fragments"])
    res = await _one(client, req_ok)
    print(f"100 × 8KB  (total {total_b}B): {_fmt(res)}")

    # 100 × 11KB = 1.1MB — должно дать 413 (by design)
    text_big = _make_of_bytes(11_000)
    req_over = {
        "request_id": f"many-over-{uuid.uuid4().hex[:8]}",
        "fragments": [{"id": f"f{i}", "text": text_big} for i in range(100)],
    }
    total_b2 = sum(len(f["text"].encode("utf-8")) for f in req_over["fragments"])
    res2 = await _one(client, req_over)
    print(f"100 × 11KB (total {total_b2}B): {_fmt(res2)}")


async def main() -> None:
    t0 = time.monotonic()
    with services() as svc:
        startup = time.monotonic() - t0
        print(f"startup: {startup:.2f}s")

        async with httpx.AsyncClient(
            base_url=svc.base_url,
            headers={"Authorization": f"Bearer {svc.token}"},
            timeout=20.0,
        ) as client:
            # warmup
            await _one(client, _make_request("warmup"))

            n = 20
            seq = await bench_sequential(client, n)
            print(f"\nsequential  n={n}: total={sum(r.latency_s for r in seq):.2f}s  {_stats(seq)}")

            for conc in (10, 20):
                total, par = await bench_parallel(client, n, concurrency=conc)
                print(f"parallel×{conc:<2} n={n}: total={total:.2f}s  {_stats(par)}")

            await bench_sizes(client)
            await bench_many_fragments(client)


if __name__ == "__main__":
    asyncio.run(main())