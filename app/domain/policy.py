from __future__ import annotations

import hashlib
import json

from app.core.errors import PayloadTooLargeError, ValidationError
from app.domain.types import CheckRequest


def compute_content_hash(request: CheckRequest) -> str:
    """Canonical hash of the request content for idempotency.

    Per contract, order and IDs of fragments participate in comparison.
    """
    canonical = json.dumps(
        {
            "request_id": request.request_id,
            "fragments": [{"id": f.id, "text": f.text} for f in request.fragments],
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_request(
    request: CheckRequest,
    *,
    max_fragments: int,
    max_total_bytes: int,
    max_fragment_bytes: int,
) -> None:
    if not request.request_id:
        raise ValidationError("request_id must be non-empty")

    if not request.fragments:
        raise ValidationError("fragments must be non-empty")

    if len(request.fragments) > max_fragments:
        raise PayloadTooLargeError(
            f"too many fragments: {len(request.fragments)} > {max_fragments}"
        )

    seen: set[str] = set()
    total_bytes = 0
    for frag in request.fragments:
        if not frag.id:
            raise ValidationError("fragment id must be non-empty")
        if frag.id in seen:
            raise ValidationError(f"duplicate fragment id: {frag.id!r}")
        seen.add(frag.id)

        fb = len(frag.text.encode("utf-8"))
        if fb > max_fragment_bytes:
            raise PayloadTooLargeError(
                f"fragment too large: {fb} > {max_fragment_bytes}"
            )
        total_bytes += fb

    if total_bytes > max_total_bytes:
        raise PayloadTooLargeError(
            f"total payload too large: {total_bytes} > {max_total_bytes}"
        )