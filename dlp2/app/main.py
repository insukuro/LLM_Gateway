"""K2 interoperability API."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api_models import CheckRequest, Done, Failed, Pending
from app.core.auth import ClientAuthenticator, hmac_key
from app.core.config import settings
from app.core.identifiers import identifiers_are_safe
from app.core.limits import validate_request_limits
from app.detector.engine import detect_all
from app.detector.person import person_recognizer
from app.errors import CONFIGURATION_ERROR, ApiError, error_response
from app.tasks.service import TaskService
from app.tasks.store import JsonObject, TaskStore

CHECK_PATH = "/interop/v1/check"


class RequestGuard:
    """Authenticate before consuming the body and enforce a streaming size limit."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        method = scope["method"]
        protected = (path == CHECK_PATH and method == "POST") or (
            re.fullmatch(r"/interop/v1/check/[^/]+", path) is not None and method == "GET"
        )
        if protected:
            authorization = [value for name, value in scope["headers"] if name == b"authorization"]
            if len(authorization) != 1:
                await error_response(401)(scope, receive, send)
                return
            authenticator: ClientAuthenticator = scope["app"].state.auth
            try:
                principal = authenticator.authenticate(authorization[0])
            except ApiError as exc:
                config_message = CONFIGURATION_ERROR if exc.status_code == 503 else None
                await error_response(exc.status_code, safe_message=config_message)(
                    scope, receive, send
                )
                return
            scope.setdefault("state", {})["principal"] = principal
            if method == "POST":
                lengths = [value for name, value in scope["headers"] if name == b"content-length"]
                if lengths:
                    if len(lengths) != 1 or not lengths[0].isdigit():
                        await error_response(400)(scope, receive, send)
                        return
                    # Compare as decimal strings to avoid parsing an unbounded integer.
                    declared = lengths[0].lstrip(b"0") or b"0"
                    maximum = str(settings.DLP_MAX_REQUEST_BYTES).encode()
                    if (len(declared), declared) > (len(maximum), maximum):
                        await error_response(413)(scope, receive, send)
                        return
                buffer = bytearray()
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    chunk = message.get("body", b"")
                    if len(chunk) > settings.DLP_MAX_REQUEST_BYTES - len(buffer):
                        await error_response(413)(scope, receive, send)
                        return
                    buffer.extend(chunk)
                    if not message.get("more_body", False):
                        break
                body = bytes(buffer)
                buffer.clear()
                delivered = False
                original_receive = receive

                async def replay() -> Message:
                    nonlocal delivered
                    if not delivered:
                        delivered = True
                        return {"type": "http.request", "body": body, "more_body": False}
                    return await original_receive()

                receive = replay
        started = False

        async def safe_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, safe_send)
        except Exception:
            if started:
                raise
            await error_response(500, scope.get("state", {}).get("request_id"))(
                scope, receive, send
            )


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    application.state.auth = ClientAuthenticator.from_settings(settings)
    store = TaskStore(
        hmac_key(settings), settings.DLP_RESULT_TTL_SECONDS, settings.DLP_TOMBSTONE_TTL_SECONDS
    )
    if settings.DLP_DETECT_PERSON:
        person_recognizer.load()
    service = TaskService(store)
    application.state.tasks = service
    try:
        yield
    finally:
        await service.close()


class K2Application(FastAPI):
    def openapi(self) -> JsonObject:
        return api_openapi()


app = K2Application(title="DLP Interoperability API", version="1.0.0", lifespan=lifespan)
app.add_middleware(RequestGuard)


@app.exception_handler(ApiError)
async def api_error(_: Request, exc: ApiError) -> Response:
    return error_response(exc.status_code, exc.request_id, exc.safe_message)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> Response:
    body = exc.body
    request_id = body.get("request_id") if isinstance(body, dict) else None
    if isinstance(request_id, str):
        try:
            request_id.encode("utf-8")
        except UnicodeEncodeError:
            request_id = None
    return error_response(400, request_id if isinstance(request_id, str) and request_id else None)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException) -> Response:
    return error_response(404 if exc.status_code == 405 else exc.status_code)


def detectors_ready() -> bool:
    findings = detect_all("Проверка email: readiness@example.org")
    return not settings.DLP_DETECT_EMAIL or any(f.type == "email" for f in findings)


def config_ready() -> bool:
    return bool(
        ClientAuthenticator.from_settings(settings).ready
        and hmac_key(settings)
        and settings.DLP_PROCESSING_TIMEOUT_SECONDS > 0
        and settings.DLP_PROCESSING_TIMEOUT_SECONDS <= 18
        and settings.DLP_QUEUE_SIZE > 0
        and settings.DLP_WORKERS > 0
        and settings.DLP_MAX_REQUEST_BYTES > 0
        and settings.DLP_RESULT_TTL_SECONDS > 0
        and settings.DLP_TOMBSTONE_TTL_SECONDS > 0
    )


@app.get("/health/ready", tags=["system"])
def ready(request: Request) -> dict[str, str]:
    try:
        service: TaskService = request.app.state.tasks
        configured = config_ready()
        person_ready = not settings.DLP_DETECT_PERSON or person_recognizer.ready()
        healthy = configured and person_ready and detectors_ready() and service.ready()
    except Exception:
        healthy = False
        configured = True
    if not configured:
        raise ApiError(503, safe_message=CONFIGURATION_ERROR)
    if not healthy:
        raise ApiError(503)
    return {"status": "ready"}


@app.post(
    CHECK_PATH,
    response_model=Done | Pending | Failed,
    response_model_exclude_none=True,
    responses={202: {"model": Pending}},
    tags=["interop"],
)
async def check(request: Request, payload: CheckRequest, response: Response) -> JsonObject:
    validate_request_limits(payload, settings)
    safe_ids = await run_in_threadpool(
        identifiers_are_safe,
        [payload.request_id, *(fragment.id for fragment in payload.fragments)],
        [fragment.text for fragment in payload.fragments],
    )
    if not safe_ids:
        raise ApiError(400)
    request.state.request_id = payload.request_id
    service: TaskService = request.app.state.tasks
    result = service.submit(request.state.principal, payload)
    response.status_code = {"pending": 202, "done": 200, "failed": 500}[result["status"]]
    return result


@app.get(
    CHECK_PATH + "/{request_id}",
    response_model=Done | Pending | Failed,
    response_model_exclude_none=True,
    tags=["interop"],
)
async def get_check(request_id: str, request: Request) -> JsonObject:
    request.state.request_id = request_id
    service: TaskService = request.app.state.tasks
    return service.get(request.state.principal, request_id)


def api_openapi() -> JsonObject:
    if app.openapi_schema is not None:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
    paths = schema["paths"]
    for path in paths.values():
        for operation in path.values():
            operation.get("responses", {}).pop("422", None)
    post = paths[CHECK_PATH]["post"]["responses"]
    post["200"]["content"]["application/json"]["schema"] = {"$ref": "#/components/schemas/Done"}
    for responses in (post, paths[CHECK_PATH + "/{request_id}"]["get"]["responses"]):
        for status_code in (400, 401, 403, 404, 409, 410, 413, 500, 503):
            responses[str(status_code)] = {
                "description": "Safe API error",
                "content": {
                    "application/json": {"schema": {"$ref": "#/components/schemas/Failed"}}
                },
            }
    app.openapi_schema = schema
    return schema
