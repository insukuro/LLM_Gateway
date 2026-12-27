"""Safe, shared API errors. Messages must never include request content."""

from dataclasses import dataclass, field

from fastapi.responses import JSONResponse

from app.core.identifiers import safe_error_id

ERRORS: dict[int, tuple[str, str]] = {
    400: ("INVALID_REQUEST", "Request does not match the API contract"),
    401: ("AUTH_REQUIRED", "Service authentication required"),
    403: ("FORBIDDEN", "Access forbidden"),
    404: ("NOT_FOUND", "Resource not found"),
    409: ("CONFLICT", "Request identifier is already in use"),
    410: ("EXPIRED", "The result has expired"),
    413: ("PAYLOAD_TOO_LARGE", "Request exceeds the configured size limit"),
    500: ("INTERNAL_ERROR", "Task processing failed"),
    503: ("DLP_UNAVAILABLE", "DLP service is unavailable"),
}
CONFIGURATION_ERROR = "Service configuration is invalid"


@dataclass
class ApiError(Exception):
    status_code: int
    request_id: str | None = field(default=None, repr=False)
    safe_message: str | None = None

    def __str__(self) -> str:
        return ERRORS.get(self.status_code, ERRORS[500])[1]


def error_response(
    status_code: int, request_id: str | None = None, safe_message: str | None = None
) -> JSONResponse:
    code, message = ERRORS.get(status_code, ERRORS[500])
    return JSONResponse(
        status_code=status_code,
        content={
            "request_id": safe_error_id(request_id),
            "status": "failed",
            "error": {"code": code, "message": safe_message or message},
        },
        headers={"WWW-Authenticate": "Bearer"} if status_code == 401 else None,
    )
