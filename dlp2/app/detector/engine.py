"""Движок детекторов: запускает только включённые типы."""

from __future__ import annotations

from app.core.config import settings
from app.detector.email_detector import detect_email
from app.detector.format_detectors import (
    detect_api_key,
    detect_bank_account,
    detect_card,
    detect_inn,
    detect_ip_address,
    detect_mac_address,
    detect_mhi_number,
    detect_ogrnip,
    detect_snils,
    detect_vin,
)
from app.detector.models import Finding
from app.detector.person import person_recognizer
from app.detector.phone_detector import detect_phone


def detect_all(text: str) -> list[Finding]:
    findings: list[Finding] = person_recognizer.detect(text)

    if getattr(settings, "DLP_DETECT_EMAIL", True):
        findings.extend(detect_email(text))
    if getattr(settings, "DLP_DETECT_PHONE", True):
        findings.extend(detect_phone(text))
    if getattr(settings, "DLP_DETECT_CARD", True):
        findings.extend(detect_card(text))
    if getattr(settings, "DLP_DETECT_SNILS", True):
        findings.extend(detect_snils(text))
    if getattr(settings, "DLP_DETECT_INN", True):
        findings.extend(detect_inn(text))
    if getattr(settings, "DLP_DETECT_OGRNIP", True):
        findings.extend(detect_ogrnip(text))
    if getattr(settings, "DLP_DETECT_MHI_NUMBER", True):
        findings.extend(detect_mhi_number(text))
    if getattr(settings, "DLP_DETECT_BANK_ACCOUNT", True):
        findings.extend(detect_bank_account(text))
    if getattr(settings, "DLP_DETECT_IP_ADDRESS", True):
        findings.extend(detect_ip_address(text))
    if getattr(settings, "DLP_DETECT_MAC_ADDRESS", True):
        findings.extend(detect_mac_address(text))
    if getattr(settings, "DLP_DETECT_VIN", True):
        findings.extend(detect_vin(text))
    if getattr(settings, "DLP_DETECT_API_KEY", True):
        findings.extend(detect_api_key(text))

    findings.sort(key=lambda f: (f.start, -f.length))
    return findings


def count_entities(findings: list[Finding]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.type] = counts.get(f.type, 0) + 1
    return counts
