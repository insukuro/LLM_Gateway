"""Движок детекторов: запускает только включённые типы."""

from __future__ import annotations

from app.core.config import settings
from app.detector.address import detect_address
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
from app.detector.keyword_detectors import (
    detect_birth_certificate,
    detect_date,
    detect_driving_license,
    detect_employment_book,
    detect_internal_passport,
    detect_international_passport,
    detect_login,
    detect_military_id,
    detect_mtpl,
    detect_password,
    detect_vehicle_pts,
    detect_vehicle_sts,
)
from app.detector.models import Finding
from app.detector.person import person_recognizer
from app.detector.phone_detector import detect_phone


def detect_all(text: str) -> list[Finding]:
    findings: list[Finding] = []
    if settings.DLP_DETECT_PERSON:
        findings.extend(person_recognizer.detect(text))
    if settings.DLP_DETECT_ADDRESS:
        findings.extend(detect_address(text))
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

    if getattr(settings, "DLP_DETECT_INTERNAL_PASSPORT", True):
        findings.extend(detect_internal_passport(text))
    if getattr(settings, "DLP_DETECT_INTERNATIONAL_PASSPORT", True):
        findings.extend(detect_international_passport(text))
    if getattr(settings, "DLP_DETECT_DRIVING_LICENSE", True):
        findings.extend(detect_driving_license(text))
    if getattr(settings, "DLP_DETECT_LOGIN", True):
        findings.extend(detect_login(text))
    if getattr(settings, "DLP_DETECT_PASSWORD", True):
        findings.extend(detect_password(text))
    if getattr(settings, "DLP_DETECT_DATE", True):
        findings.extend(
            detect_date(text, all_dates=getattr(settings, "DLP_DATE_ALL_DATES", False))
        )

    if getattr(settings, "DLP_DETECT_BIRTH_CERTIFICATE", False):
        findings.extend(detect_birth_certificate(text))
    if getattr(settings, "DLP_DETECT_MILITARY_ID", False):
        findings.extend(detect_military_id(text))
    if getattr(settings, "DLP_DETECT_VEHICLE_STS", False):
        findings.extend(detect_vehicle_sts(text))
    if getattr(settings, "DLP_DETECT_VEHICLE_PTS", False):
        findings.extend(detect_vehicle_pts(text))
    if getattr(settings, "DLP_DETECT_MTPL", False):
        findings.extend(detect_mtpl(text))
    if getattr(settings, "DLP_DETECT_EMPLOYMENT_BOOK", False):
        findings.extend(detect_employment_book(text))

    findings.sort(key=lambda f: (f.start, -f.length))
    return findings


def count_entities(findings: list[Finding]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.type] = counts.get(f.type, 0) + 1
    return counts