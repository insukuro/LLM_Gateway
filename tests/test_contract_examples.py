from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from tests.contract_runner import Case, evaluate, submit_and_wait

DATA_FILE = Path(__file__).parent / "data" / "phone_email_examples.json"


def _load_cases() -> list[Case]:
    raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return [
        Case(name=e["name"], request=e["request"], expected=e["expected"])
        for e in raw["examples"]
    ]


CASES = _load_cases()


# Кейсы, которые корпус ожидает как allow.
# Поднимаем вопрос перед командой-автором корпуса; пока помечаем xfail.
KNOWN_POLICY_CONFLICTS = {
    "phone_neg_01": (
        "89000000020 — 8+10 цифр структурно неотличим от российского мобильного. "
        "По политике перебдеть маскируется; корпус ожидает allow."
    ),
}

@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
async def test_contract_example(case: Case, service_stack, http_client, request):
    if case.name in KNOWN_POLICY_CONFLICTS:
        request.applymarker(pytest.mark.xfail(
            strict=True, reason=KNOWN_POLICY_CONFLICTS[case.name]
        ))

    body = await submit_and_wait(http_client, case.request, timeout_s=10.0)

    failures = evaluate(case, case.request, body)
    assert not failures, "\n".join(failures)