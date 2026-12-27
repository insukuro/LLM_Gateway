"""SQLite task storage with atomic idempotency and terminal transitions."""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.api_models import CheckRequest
from app.core.config import settings
from app.errors import ERRORS, ApiError

JsonObject = dict[str, Any]


def utc_now() -> datetime:
    return datetime.now(UTC)


def format_utc(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def expiry() -> str:
    return format_utc(utc_now() + timedelta(seconds=settings.DLP_RESULT_TTL_SECONDS))


class TaskStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as connection, connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS tasks (
                    principal TEXT NOT NULL, request_id TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('pending','done','failed')),
                    input_json TEXT, result_json TEXT, error_json TEXT,
                    created_at TEXT NOT NULL, expires_at TEXT,
                    PRIMARY KEY (principal, request_id)
                )"""
            )
            # Earlier versions stored a non-contract error code for worker failures.
            rows = connection.execute(
                "SELECT principal, request_id, error_json FROM tasks WHERE status='failed'"
            ).fetchall()
            for row in rows:
                try:
                    error = json.loads(row["error_json"] or "{}")
                except (ValueError, TypeError):
                    error = {}
                if isinstance(error, dict) and error.get("code") == "PROCESSING_FAILED":
                    connection.execute(
                        "UPDATE tasks SET error_json=? WHERE principal=? AND request_id=?",
                        (
                            json.dumps({"code": ERRORS[500][0], "message": ERRORS[500][1]}),
                            row["principal"],
                            row["request_id"],
                        ),
                    )
        self.fail_pending()
        self.purge_expired()

    def ready(self) -> bool:
        try:
            with closing(self.connect()) as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("SELECT status, result_json, error_json FROM tasks LIMIT 1")
                connection.rollback()
            return True
        except sqlite3.Error:
            return False

    @staticmethod
    def _result(row: sqlite3.Row, request_id: str) -> JsonObject:
        expires_at = row["expires_at"]
        if row["status"] in {"done", "failed"} and not (row["result_json"] or row["error_json"]):
            raise ApiError(410, request_id)
        if expires_at and utc_now() >= datetime.fromisoformat(expires_at.replace("Z", "+00:00")):
            raise ApiError(410, request_id)
        if row["status"] == "pending":
            return {"request_id": request_id, "status": "pending"}
        if row["status"] == "done":
            return dict(json.loads(row["result_json"]))
        return {
            "request_id": request_id,
            "status": "failed",
            "error": json.loads(row["error_json"]),
            "expires_at": expires_at,
        }

    def get(self, principal: str, request_id: str) -> JsonObject:
        with closing(self.connect()) as connection:
            row = connection.execute(
                "SELECT * FROM tasks WHERE principal=? AND request_id=?",
                (principal, request_id),
            ).fetchone()
        if row is None:
            raise ApiError(404, request_id)
        return self._result(row, request_id)

    def create_or_get(
        self, principal: str, request: CheckRequest, capacity_available: bool
    ) -> tuple[JsonObject, bool]:
        payload = json.dumps(request.model_dump(), ensure_ascii=False, separators=(",", ":"))
        digest = hashlib.sha256(payload.encode()).hexdigest()
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM tasks WHERE principal=? AND request_id=?",
                (principal, request.request_id),
            ).fetchone()
            if row is not None:
                result = self._result(row, request.request_id)
                if not hmac.compare_digest(row["payload_sha256"], digest):
                    raise ApiError(409, request.request_id)
                return result, False
            if not capacity_available:
                raise ApiError(503, request.request_id)
            # Pending work is held in memory. Recovery fails it without retaining raw input.
            connection.execute(
                """INSERT INTO tasks
                (principal,request_id,payload_sha256,status,created_at)
                VALUES (?,?,?,'pending',?)""",
                (principal, request.request_id, digest, format_utc(utc_now())),
            )
        return {"request_id": request.request_id, "status": "pending"}, True

    def complete(
        self, principal: str, request_id: str, result: JsonObject | None, message: str | None = None
    ) -> None:
        expires_at = expiry()
        if result is not None:
            result = {**result, "expires_at": expires_at}
        error = {"code": ERRORS[500][0], "message": message or ERRORS[500][1]}
        with closing(self.connect()) as connection, connection:
            connection.execute(
                """UPDATE tasks SET status=?, input_json=NULL, result_json=?,
                error_json=?, expires_at=? WHERE principal=? AND request_id=? AND status='pending'""",
                (
                    "done" if result is not None else "failed",
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    None if result is not None else json.dumps(error),
                    expires_at,
                    principal,
                    request_id,
                ),
            )

    def fail_pending(self) -> None:
        error = json.dumps(
            {"code": ERRORS[500][0], "message": "Task interrupted by service restart"}
        )
        with closing(self.connect()) as connection, connection:
            connection.execute(
                """UPDATE tasks SET status='failed', input_json=NULL, result_json=NULL,
                error_json=?, expires_at=? WHERE status='pending'""",
                (error, expiry()),
            )

    def purge_expired(self) -> None:
        """Remove expired results while retaining identifiers for 410 and idempotency."""
        with closing(self.connect()) as connection, connection:
            connection.execute(
                """UPDATE tasks SET input_json=NULL, result_json=NULL, error_json=NULL
                WHERE expires_at IS NOT NULL AND julianday(expires_at) <= julianday(?)
                AND (input_json IS NOT NULL OR result_json IS NOT NULL OR error_json IS NOT NULL)""",
                (format_utc(utc_now()),),
            )
