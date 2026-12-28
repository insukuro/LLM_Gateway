"""Контракт Router: каталог, отправка, опрос и проверка ответа."""

from uuid import UUID

import httpx
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.engine import RowMapping

from app.core.settings import RouterSettings
from app.domain.models import ErrorBody, Failed, ModelCatalog, Result

adapter = TypeAdapter(Result)

# Из внешней ошибки в БД и браузер попадает только код из контракта Router.
ROUTER_CODES = {
    "DLP_POLICY",
    "DLP_UNAVAILABLE",
    "DLP_INVALID_RESPONSE",
    "DLP_TIMEOUT",
    "DLP_EXPIRED",
    "CONTEXT_UNSAFE",
    "MODEL_FORBIDDEN",
    "MODEL_UNAVAILABLE",
    "UNSUPPORTED_CAPABILITY",
    "BUDGET_EXCEEDED",
    "PROVIDER_TIMEOUT",
    "PROVIDER_ERROR",
    "UNKNOWN_OUTCOME",
    "RESTORE_FAILED",
    "TIMEOUT",
    "INTERNAL_ERROR",
    "RESULT_EXPIRED",
}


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


def exchange(http: httpx.Client, job: RowMapping) -> httpx.Response:
    auth = headers(job["user_id"])
    if job["accepted"]:
        return http.get(f"/v1/requests/{job['router_request_id']}", headers=auth)
    return http.post("/v1/requests", headers=auth, json=job["snapshot"])


def failed(job: RowMapping, code: str) -> Failed:
    return Failed(
        request_id=job["request_id"],
        chat_id=str(job["chat_id"]),
        status="failed",
        error=ErrorBody(code=code, message="Не удалось обработать запрос"),
    )


def parse_result(job: RowMapping, response: httpx.Response) -> Result | None:
    """Если ответ повреждён или относится к другой операции, итог пока неизвестен."""
    try:
        result = adapter.validate_json(response.content)
    except ValidationError:
        return None

    if result.request_id != str(job["router_request_id"]) or result.chat_id != str(
        job["chat_id"]
    ):
        return None
    if result.status == "failed":
        # Внешний текст ошибки может содержать фрагменты запроса.
        code = result.error.code
        return failed(job, code if code in ROUTER_CODES else "INTERNAL_ERROR")
    if result.status == "blocked" and result.reason_code not in ROUTER_CODES:
        result.reason_code = "DLP_POLICY"
    if result.status == "done":
        snapshot = job["snapshot"]
        preference = snapshot["model_preference"]
        if result.model_id not in snapshot["allowed_model_ids"] or "\0" in result.answer:
            return failed(job, "INTERNAL_ERROR")
        if preference["mode"] == "required" and result.model_id != preference["model_id"]:
            return failed(job, "MODEL_FORBIDDEN")
    return result
