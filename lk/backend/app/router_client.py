"""Соединение с Router и чтение каталога моделей."""

from uuid import UUID

import httpx

from app.schemas import ModelCatalog
from app.settings import RouterSettings


def client(settings: RouterSettings) -> httpx.Client:
    return httpx.Client(
        base_url=settings.router_base_url,
        trust_env=False,
        timeout=5,
        headers={"Authorization": "Bearer " + settings.router_token},
    )


def headers(uid: UUID) -> dict[str, str]:
    return {"X-Actor-Id": str(uid)}


def catalog(http: httpx.Client, uid: UUID) -> ModelCatalog:
    response = http.get("/v1/models", headers=headers(uid))
    response.raise_for_status()
    return ModelCatalog.model_validate_json(response.content)
