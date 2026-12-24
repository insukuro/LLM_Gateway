"""Детектор email."""

from __future__ import annotations

import re

from app.detector.models import Finding

# Простой, но практичный паттерн
EMAIL_RE = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"
)


def detect_email(text: str) -> list[Finding]:
    """Возвращает все email в тексте с позициями в исходной строке."""
    findings: list[Finding] = []
    for match in EMAIL_RE.finditer(text):
        findings.append(
            Finding(
                type="email",
                start=match.start(),
                length=match.end() - match.start(),
                value=match.group(0),
            )
        )
    return findings