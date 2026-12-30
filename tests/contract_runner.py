from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass
class Case:
    name: str
    request: dict[str, Any]
    expected: dict[str, Any]


async def submit_and_wait(
    client: httpx.AsyncClient,
    request: dict[str, Any],
    *,
    timeout_s: float = 10.0,
    poll_interval_s: float = 0.05,
) -> dict[str, Any]:
    resp = await client.post("/interop/v1/check", json=request)
    resp.raise_for_status()
    body = resp.json()
    if resp.status_code != 202 and body.get("status") != "pending":
        return body

    request_id = request["request_id"]
    deadline = time.monotonic() + timeout_s
    while True:
        r = await client.get(f"/interop/v1/check/{request_id}")
        r.raise_for_status()
        b = r.json()
        if b.get("status") in {"done", "failed"}:
            return b
        if time.monotonic() > deadline:
            raise TimeoutError(f"timeout waiting for done: {request_id}")
        await asyncio.sleep(poll_interval_s)


def _normalize_counts(counts: dict[str, Any]) -> dict[str, int]:
    return {str(k).lower(): int(v) for k, v in counts.items() if int(v)}


def evaluate(case: Case, request: dict[str, Any], body: dict[str, Any]) -> list[str]:
    """Return list of failure descriptions (empty == pass)."""
    failures: list[str] = []
    expected = case.expected

    if body.get("status") != "done":
        return [f"status != done: got {body.get('status')!r}"]

    if "verdict" in expected and body.get("verdict") != expected["verdict"]:
        failures.append(
            f"verdict: expected={expected['verdict']!r} actual={body.get('verdict')!r}"
        )

    frags = body.get("fragments") or []

    if "fragment_ids" in expected:
        actual_ids = [f.get("id") for f in frags]
        if actual_ids != expected["fragment_ids"]:
            failures.append(
                f"fragment_ids: expected={expected['fragment_ids']!r} actual={actual_ids!r}"
            )

    if expected.get("fragments_unchanged"):
        req_frags = request["fragments"]
        same = (
            len(frags) == len(req_frags)
            and all(
                a.get("id") == b.get("id") and a.get("text") == b.get("text")
                for a, b in zip(frags, req_frags)
            )
        )
        if not same:
            failures.append("fragments differ from request but should be unchanged")

    for v in expected.get("absent_values", []):
        hit = next((f.get("id") for f in frags if v in (f.get("text") or "")), None)
        if hit is not None:
            failures.append(f"value {v!r} still present in fragment {hit!r}")

    if "entity_counts" in expected:
        exp = _normalize_counts(expected["entity_counts"])
        act = _normalize_counts((body.get("incident") or {}).get("entity_counts") or {})
        if exp != act:
            failures.append(f"entity_counts: expected={exp!r} actual={act!r}")

    return failures