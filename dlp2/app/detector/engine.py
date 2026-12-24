"""
Движок детекторов.

Запускает только те типы, которые включены в настройках.
"""

from __future__ import annotations

from app.core.config import settings
from app.detector.email_detector import detect_email
from app.detector.models import Finding
from app.detector.phone_detector import detect_phone


def detect_all(text: str) -> list[Finding]:
    """
    Возвращает все находки по включённым детекторам.
    Значения находок наружу (в логи) не отдаются.
    """
    findings: list[Finding] = []

    if settings.DLP_DETECT_EMAIL:
        findings.extend(detect_email(text))

    if settings.DLP_DETECT_PHONE:
        findings.extend(detect_phone(text))

    # Сортируем по позиции, чтобы дальше было удобно маскировать
    findings.sort(key=lambda f: (f.start, -f.length))
    return findings


def count_entities(findings: list[Finding]) -> dict[str, int]:
    """Считает entity_counts без раскрытия значений."""
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.type] = counts.get(f.type, 0) + 1
    return counts