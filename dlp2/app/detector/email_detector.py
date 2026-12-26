"""Детектор email: ASCII + кириллический домен, устойчив к длинным строкам."""

from __future__ import annotations

import re

from app.detector.models import Finding

_LOCAL_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._%+-")

# Домен ищем от '@', TLD 2–24, дальше — не буква/цифра домена
_DOMAIN_RE = re.compile(
    r"@(?:"
    r"[A-Za-z0-9А-Яа-яЁё](?:[A-Za-z0-9А-Яа-яЁё\-]{0,61}[A-Za-z0-9А-Яа-яЁё])?\."
    r")+"
    r"[A-Za-zА-Яа-яЁё]{2,24}"
)


def detect_email(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for match in _DOMAIN_RE.finditer(text):
        at = match.start()
        end = match.end()

        # local-part влево, максимум 64 символа
        start = at - 1
        n = 0
        while start >= 0 and text[start] in _LOCAL_CHARS and n < 64:
            start -= 1
            n += 1
        start += 1
        if start >= at:
            continue

        findings.append(
            Finding(
                type="email",
                start=start,
                length=end - start,
                value=text[start:end],
            )
        )
    return findings