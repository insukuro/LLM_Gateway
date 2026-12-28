from uuid import uuid4

import pytest
from app.domain.models import Done, ModelCatalog, Pending
from fastapi.testclient import TestClient
from stubs import router as router_stub
from stubs.router import create_stub


def test_router(monkeypatch: pytest.MonkeyPatch) -> None:
    token = str(uuid4())
    monkeypatch.setenv("ROUTER_TOKEN", token)
    monkeypatch.delenv("EVENTS_REDIS_URL", raising=False)
    clock = 0
    monkeypatch.setattr(router_stub, "time", lambda: clock)
    with TestClient(
        create_stub(), headers={"Authorization": "Bearer " + token, "X-Actor-Id": "demo"}
    ) as c:
        ModelCatalog.model_validate(c.get("/v1/models").json())
        path = "/v1/requests"
        rid = str(uuid4())
        body = dict(
            request_id=rid,
            chat_id="1",
            text="Тест",
            attachments=[],
            context=[],
            model_preference={"mode": "auto"},
            allowed_model_ids=["demo-model"],
        )
        res = c.post(path, json=body)
        assert res.status_code == 202
        Pending.model_validate(res.json())
        assert c.post(path, json=body).status_code == 200
        assert c.post(path, json={**body, "text": "Другое"}).status_code == 409
        assert c.get(path + "/" + rid, headers={"X-Actor-Id": "other"}).status_code == 404
        assert Done.model_validate(c.get(path + "/" + rid).json()).request_id == rid
        clock = 600
        assert c.get(path + "/" + rid).status_code == 410
        assert c.post(path, json=body).status_code == 410
