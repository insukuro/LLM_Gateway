class AppError(Exception):
    """Base application error — carries safe public code/message."""

    http_status: int = 500
    code: str = "internal_error"

    def __init__(self, message: str, *, request_id: str | None = None, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.request_id = request_id
        if code:
            self.code = code


class ValidationError(AppError):
    http_status = 400
    code = "invalid_request"


class UnauthorizedError(AppError):
    http_status = 401
    code = "unauthorized"


class ForbiddenError(AppError):
    http_status = 403
    code = "forbidden"


class NotFoundError(AppError):
    http_status = 404
    code = "not_found"


class ConflictError(AppError):
    http_status = 409
    code = "conflict"


class GoneError(AppError):
    http_status = 410
    code = "gone"


class PayloadTooLargeError(AppError):
    http_status = 413
    code = "payload_too_large"


class EngineError(AppError):
    http_status = 500
    code = "engine_error"


class NotReadyError(AppError):
    http_status = 503
    code = "not_ready"