"""Keyed, unambiguous fingerprints of the ordered K2 fragments."""

import hashlib
import hmac
import json

from app.api_models import CheckRequest


def fingerprint(request: CheckRequest, key: bytes) -> str:
    # JSON arrays preserve order and escape delimiters inside ids and text.
    fragments = [[fragment.id, fragment.text] for fragment in request.fragments]
    encoded = json.dumps(fragments, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hmac.new(key, encoded, hashlib.sha256).hexdigest()
