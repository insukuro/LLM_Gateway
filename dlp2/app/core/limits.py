"""Limits apply to decoded text and to the wire body independently."""

from app.api_models import CheckRequest
from app.core.config import Settings
from app.errors import ApiError


def validate_request_limits(request: CheckRequest, settings: Settings) -> None:
    try:
        request.request_id.encode("utf-8")
    except UnicodeEncodeError:
        raise ApiError(400) from None
    if len(request.fragments) > settings.DLP_MAX_FRAGMENTS:
        raise ApiError(413, request.request_id)
    total = 0
    try:
        for fragment in request.fragments:
            fragment.id.encode("utf-8")
            total += len(fragment.text.encode("utf-8"))
            if total > settings.DLP_MAX_TEXT_BYTES:
                raise ApiError(413, request.request_id)
    except UnicodeEncodeError:
        # JSON may contain an unpaired surrogate, which is not valid UTF-8.
        raise ApiError(400, request.request_id) from None
