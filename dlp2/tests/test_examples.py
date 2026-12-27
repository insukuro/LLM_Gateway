"""Прогон синтетических примеров K2 через API (POST 202 -> GET done)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main
from tests.helpers import wait_done

EXAMPLES = json.loads(
    (Path(__file__).parent / "fixtures" / "k2_examples.json").read_text(encoding="utf-8")
)["examples"]
HEADERS = {"Authorization": "Bearer test-only-secret"}


@pytest.fixture
def client(monkeypatch, request):
    monkeypatch.setattr(main.settings, "DLP_SERVICE_TOKEN", "test-only-secret")
    for entity_type in getattr(request, "param", []):
        monkeypatch.setattr(main.settings, f"DLP_DETECT_{entity_type.upper()}", True)
    with TestClient(main.app) as test_client:
        yield test_client


@pytest.mark.parametrize(
    ("example", "client"),
    [(e, e.get("enabled_types", [])) for e in EXAMPLES],
    indirect=["client"],
    ids=[e["name"] for e in EXAMPLES],
)
def test_example(client, example):
    request = example["request"]
    expected = example["expected"]

    created = client.post("/interop/v1/check", json=request, headers=HEADERS)
    assert created.status_code == 202
    assert created.json()["status"] == "pending"

    result = wait_done(client, request["request_id"], HEADERS)
    assert result["status"] == "done"
    assert result["request_id"] == request["request_id"]
    assert result["verdict"] == expected["verdict"]
    assert [f["id"] for f in result["fragments"]] == expected["fragment_ids"]
    assert result["incident"]["entity_counts"] == expected["entity_counts"]
    assert result["expires_at"].endswith("Z")

    if expected.get("fragments_unchanged"):
        assert result["fragments"] == request["fragments"]

    serialized = json.dumps(result, ensure_ascii=False)
    for value in expected.get("absent_values", []):
        assert value not in serialized
