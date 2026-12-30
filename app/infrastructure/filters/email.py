from __future__ import annotations

import re

from app.domain.filters import RegexFilter


EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@"
    r"[^\W_][\w\-]*"
    r"(?:\.[^\W_][\w\-]*)*"
    r"\.[^\W_]{2,}"
    r"\b",
    re.UNICODE,
)


def _norm_email(s: str) -> str:
    return s.strip().lower()


EMAIL_FILTER = RegexFilter("EMAIL", EMAIL_RE, normalizer=_norm_email)