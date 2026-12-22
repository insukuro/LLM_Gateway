from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings
from app.detector.stub import decide_fragments

bearer_scheme = HTTPBearer(auto_error=False)


class Fragment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    text: str


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(min_length=1)
    fragments: list[Fragment] = Field(min_length=1)

class Pending(BaseModel):
    request_id: str = Field(min_length=1)
    status: Literal["pending"] = "pending"


class Incident(BaseModel):
    detected: bool
    entity_counts: dict[str, int]


class FailedError(BaseModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


class Failed(BaseModel):
    request_id: str = Field(min_length=1)
    status: Literal["failed"] = "failed"
    error: FailedError
    expires_at: str | None = None


class Done(BaseModel):
    request_id: str = Field(min_length=1)
    status: Literal["done"] = "done"
    verdict: Literal["allow", "mask", "block"]
    fragments: list[Fragment]
    incident: Incident
    expires_at: str | None = None



DATABASE_PATH = Path(settings.DLP_DATABASE_PATH)


def _connection() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def _init_database() -> None:
    with _connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS checks (
                principal TEXT NOT NULL,
                request_id TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                result_json TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                PRIMARY KEY (principal, request_id)
            )
            """
        )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                principal TEXT NOT NULL,
                request_id TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                status TEXT NOT NULL
                    CHECK (status IN ('pending', 'done', 'failed')),
                input_json TEXT,
                result_json TEXT,
                error_json TEXT,
                created_at TEXT NOT NULL,
                expires_at TEXT,
                PRIMARY KEY (principal, request_id)
            )
            """
        )



def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_utc(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def _authenticate(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    configured_token = settings.DLP_SERVICE_TOKEN
    if not configured_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "DLP_NOT_CONFIGURED", "message": "Service authentication is not configured"},
        )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Service authentication required"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not hmac.compare_digest(credentials.credentials, configured_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Invalid service credentials"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    # MVP has one configured trusted caller: Router.
    return "router"


def _payload_digest(request: CheckRequest) -> str:
    canonical = json.dumps(
        request.model_dump(mode="json"),
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _create_task(principal: str, request: CheckRequest) -> dict:
    digest = _payload_digest(request)
    now = _utc_now()
    now_text = _format_utc(now)

    input_json = json.dumps(
        request.model_dump(mode="json"),
        ensure_ascii=False,
        separators=(",", ":"),
    )

    with _connection() as connection:
        connection.execute("BEGIN IMMEDIATE")

        existing = connection.execute(
            """
            SELECT payload_sha256, status, result_json, error_json, expires_at
            FROM tasks
            WHERE principal = ? AND request_id = ?
            """,
            (principal, request.request_id),
        ).fetchone()

        if existing is not None:
            if not hmac.compare_digest(existing["payload_sha256"], digest):
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "REQUEST_ID_CONFLICT",
                        "message": "Request identifier is already in use",
                    },
                )

            expires_at = existing["expires_at"]

            if expires_at is not None:
                expires = datetime.fromisoformat(
                    expires_at.replace("Z", "+00:00")
                )
                if now >= expires:
                    raise HTTPException(
                        status_code=410,
                        detail={
                            "code": "RESULT_EXPIRED",
                            "message": "The result has expired",
                        },
                    )

            if existing["status"] == "done":
                return json.loads(existing["result_json"])

            if existing["status"] == "failed":
                return {
                    "request_id": request.request_id,
                    "status": "failed",
                    "error": json.loads(existing["error_json"]),
                    "expires_at": expires_at,
                }

            return {
                "request_id": request.request_id,
                "status": "pending",
                "_created": False,
            }

        connection.execute(
            """
            INSERT INTO tasks (
                principal,
                request_id,
                payload_sha256,
                status,
                input_json,
                result_json,
                error_json,
                created_at,
                expires_at
            )
            VALUES (?, ?, ?, 'pending', ?, NULL, NULL, ?, NULL)
            """,
            (
                principal,
                request.request_id,
                digest,
                input_json,
                now_text,
            ),
        )

    return {
        "request_id": request.request_id,
        "status": "pending",
        "_created": True,
    }


def _process_task(principal: str, request_id: str) -> None:
    with _connection() as connection:
        row = connection.execute(
            """
            SELECT input_json
            FROM tasks
            WHERE principal = ? AND request_id = ? AND status = 'pending'
            """,
            (principal, request_id),
        ).fetchone()

    if row is None or row["input_json"] is None:
        return

    try:
        request = CheckRequest.model_validate_json(row["input_json"])

        decision = decide_fragments(
            [fragment.model_dump() for fragment in request.fragments]
        )

        expires_at = _format_utc(
            _utc_now() + timedelta(seconds=settings.DLP_RESULT_TTL_SECONDS)
        )

        result = {
            "request_id": request_id,
            "status": "done",
            "verdict": decision["verdict"],
            "fragments": decision["fragments"],
            "incident": decision["incident"],
            "expires_at": expires_at,
        }

        # Проверяем структуру результата перед сохранением.
        Done.model_validate(result)

        with _connection() as connection:
            connection.execute(
                """
                UPDATE tasks
                SET status = 'done',
                    input_json = NULL,
                    result_json = ?,
                    error_json = NULL,
                    expires_at = ?
                WHERE principal = ?
                  AND request_id = ?
                  AND status = 'pending'
                  AND input_json IS NOT NULL
                """,
                (
                    json.dumps(result, ensure_ascii=False),
                    expires_at,
                    principal,
                    request_id,
                ),
            )

    except Exception:
        # Не сохраняем текст исключения: в нём могут быть чувствительные данные.
        expires_at = _format_utc(
            _utc_now() + timedelta(seconds=settings.DLP_RESULT_TTL_SECONDS)
        )

        error = {
            "code": "PROCESSING_FAILED",
            "message": "Task processing failed",
        }

        with _connection() as connection:
            connection.execute(
                """
                UPDATE tasks
                SET status = 'failed',
                    input_json = NULL,
                    result_json = NULL,
                    error_json = ?,
                    expires_at = ?
                WHERE principal = ?
                  AND request_id = ?
                  AND status = 'pending'
                  AND input_json IS NOT NULL
                """,
                (
                    json.dumps(error, ensure_ascii=False),
                    expires_at,
                    principal,
                    request_id,
                ),
            )

def _load_result(principal: str, request_id: str) -> dict | None:
    with _connection() as connection:
        row = connection.execute(
            """
            SELECT status, result_json, error_json, expires_at
            FROM tasks
            WHERE principal = ? AND request_id = ?
            """,
            (principal, request_id),
        ).fetchone()

    if row is None:
        return None

    expires_at = row["expires_at"]

    if expires_at is not None:
        expires = datetime.fromisoformat(
            expires_at.replace("Z", "+00:00")
        )
        if _utc_now() >= expires:
            return {"expired": True}

    if row["status"] == "pending":
        return {
            "request_id": request_id,
            "status": "pending",
        }

    if row["status"] == "done":
        return json.loads(row["result_json"])

    if row["status"] == "failed":
        return {
            "request_id": request_id,
            "status": "failed",
            "error": json.loads(row["error_json"]),
            "expires_at": expires_at,
        }

    return None

@asynccontextmanager
async def lifespan(_: FastAPI):
    _init_database()
    yield


app = FastAPI(
    title="DLP Interoperability API",
    version="1.0.0",
    description="K2 DLP interoperability API",
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def safe_validation_error(_: Request, __: RequestValidationError):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=400,
        content={
            "error": {
                "code": "INVALID_REQUEST",
                "message": "Request body does not match the API contract",
            }
        },
    )


@app.exception_handler(HTTPException)
async def safe_http_error(_: Request, exc: HTTPException):
    from fastapi.responses import JSONResponse

    detail = exc.detail
    if isinstance(detail, dict) and "code" in detail:
        error = detail
    else:
        error = {"code": "REQUEST_ERROR", "message": "Request could not be processed"}
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": error},
        headers=exc.headers,
    )


@app.get("/health/ready", tags=["system"])
def ready() -> dict:
    if not settings.DLP_SERVICE_TOKEN:
        raise HTTPException(
            status_code=503,
            detail={"code": "DLP_NOT_CONFIGURED", "message": "Service authentication is not configured"},
        )
    try:
        _init_database()
    except Exception:
        raise HTTPException(
            status_code=503,
            detail={"code": "DLP_NOT_READY", "message": "Service storage is unavailable"},
        ) from None
    return {"status": "ready"}


@app.post(
    "/interop/v1/check",
    response_model=Done | Pending | Failed,
    responses={202: {"model": Pending}},
    tags=["interop"],
)
def check(
    request: CheckRequest,
    background_tasks: BackgroundTasks,
    response: Response,
    principal: str = Depends(_authenticate),
) -> dict:
    fragment_ids = [fragment.id for fragment in request.fragments]

    if len(fragment_ids) != len(set(fragment_ids)):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_REQUEST",
                "message": "Fragment identifiers must be unique",
            },
        )

    task = _create_task(principal, request)
    created = task.pop("_created", False)

    if created:
        background_tasks.add_task(
            _process_task,
            principal,
            request.request_id,
        )
        response.status_code = status.HTTP_202_ACCEPTED
    elif task["status"] == "pending":
        response.status_code = status.HTTP_202_ACCEPTED
    else:
        response.status_code = status.HTTP_200_OK

    return task



@app.get(
    "/interop/v1/check/{request_id}",
    response_model=Done | Pending | Failed,
    tags=["interop"],
)

def get_check(request_id: str, principal: str = Depends(_authenticate)) -> dict:
    result = _load_result(principal, request_id)
    if result is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "REQUEST_NOT_FOUND", "message": "Request was not found"},
        )
    if result.get("expired"):
        raise HTTPException(
            status_code=410,
            detail={"code": "RESULT_EXPIRED", "message": "The result has expired"},
        )
    return result
