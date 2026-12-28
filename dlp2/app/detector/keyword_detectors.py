"""
Детекторы документов, дат и учётных данных по формату + ключевому слову.
Очередь 1: internal_passport, international_passport, driving_license, login, password, date.
Очередь 2: birth_certificate, military_id, vehicle_sts, vehicle_pts, mtpl, employment_book.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.detector.models import Finding

# --- словари по умолчанию (перекрываются настройками при необходимости) ---
KW = {
    "internal_passport": ("паспорт", "пасп", "серия", "выдан", "подраздел"),
    "international_passport": (
        "загран", "загранпаспорт", "заграничн", "foreign passport",
    ),
    "driving_license": (
        "водительск", "удостоверен", "права", "license", "licence",
    ),
    "birth_certificate": ("свидетельство о рождении", "свид. о рожд", "актовая запись"),
    "military_id": ("военный билет", "военник", "воен. билет"),
    "vehicle_sts": ("стс", "свидетельство о регистрации", "сор тс"),
    "vehicle_pts": ("птс", "паспорт тс", "паспорт транспортного"),
    "mtpl": ("осаго", "полис осаго", "страховой полис"),
    "employment_book": ("трудовая книжка", "трудовая", "тк №"),
    "date_birth": (
        "дата рождения", "д.р.", "д. р.", "родился", "родилась", "рожден", "dob",
    ),
}

WINDOW = 40


def _whole_near(text: str, start: int, end: int, keywords: Iterable[str], window: int = WINDOW) -> bool:
    left = max(0, start - window)
    right = min(len(text), end + window)
    chunk = text[left:right].lower()
    for kw in keywords:
        kw = kw.lower().strip()
        if not kw:
            continue
        if len(kw) > 3 or " " in kw:
            if kw in chunk:
                return True
        else:
            if re.search(rf"(?<![a-zа-яё0-9]){re.escape(kw)}(?![a-zа-яё0-9])", chunk, re.I):
                return True
    return False

def _add(findings: list[Finding], etype: str, m: re.Match[str], text: str, kws: tuple[str, ...]) -> None:
    if not _whole_near(text, m.start(), m.end(), kws):
        return
    findings.append(
        Finding(type=etype, start=m.start(), length=m.end() - m.start(), value=m.group(0))
    )


# --- Очередь 1 ---

def detect_internal_passport(text: str) -> list[Finding]:
    """Внутренний паспорт РФ: 4 цифры серии + 6 цифр номера."""
    findings: list[Finding] = []
    # 12 34 567890 | 1234 567890 | 1234567890
    patterns = [
        r"(?<!\d)\d{2}\s?\d{2}\s?\d{6}(?!\d)",
        r"(?<!\d)\d{4}\s?\d{6}(?!\d)",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text):
            digits = re.sub(r"\D", "", m.group(0))
            if len(digits) != 10:
                continue
            _add(findings, "internal_passport", m, text, KW["internal_passport"])
    return findings


def detect_international_passport(text: str) -> list[Finding]:
    """Загранпаспорт: обычно 9 цифр."""
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{9}(?!\d)", text):
        _add(findings, "international_passport", m, text, KW["international_passport"])
    return findings


def detect_driving_license(text: str) -> list[Finding]:
    """ВУ: 10 цифр или 2 буквы + 6–10 цифр (упрощённо)."""
    findings: list[Finding] = []
    patterns = [
        r"(?<!\d)\d{2}\s?\d{2}\s?\d{6}(?!\d)",
        r"(?<![A-Za-zА-Яа-я])[A-ZА-Я]{2}\s?\d{6,10}(?!\d)",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text):
            _add(findings, "driving_license", m, text, KW["driving_license"])
    return findings


def detect_login(text: str) -> list[Finding]:
    """Только явная запись: логин/login/user: значение."""
    findings: list[Finding] = []
    pattern = re.compile(
        r"(?i)(?:логин|login|user(?:name)?)\s*[:=]\s*([^\s,;]{2,64})"
    )
    for m in pattern.finditer(text):
        val = m.group(1)
        start = m.start(1)
        findings.append(
            Finding(type="login", start=start, length=len(val), value=val)
        )
    return findings


def detect_password(text: str) -> list[Finding]:
    """Только явная запись: пароль/password: значение."""
    findings: list[Finding] = []
    pattern = re.compile(
        r"(?i)(?:пароль|password|passwd|pwd)\s*[:=]\s*([^\s,;]{2,128})"
    )
    for m in pattern.finditer(text):
        val = m.group(1)
        start = m.start(1)
        findings.append(
            Finding(type="password", start=start, length=len(val), value=val)
        )
    return findings


def detect_date(text: str, all_dates: bool = False) -> list[Finding]:
    """
    Дата: ДД.ММ.ГГГГ / ДД-ММ-ГГГГ / ДД/ММ/ГГГГ.
    По умолчанию — только рядом с маркерами даты рождения.
    """
    findings: list[Finding] = []
    pattern = re.compile(
        r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])[./\-](?:0?[1-9]|1[0-2])[./\-](?:19|20)\d{2}(?!\d)"
    )
    for m in pattern.finditer(text):
        if all_dates or _whole_near(text, m.start(), m.end(), KW["date_birth"]):
            findings.append(
                Finding(type="date", start=m.start(), length=m.end() - m.start(), value=m.group(0))
            )
    return findings


# --- Очередь 2 ---

def detect_birth_certificate(text: str) -> list[Finding]:
    """Свидетельство о рождении: серия (рим/буквы) + номер (упрощённо 6 цифр)."""
    findings: list[Finding] = []
    patterns = [
        r"(?i)(?<![A-Za-zА-Яа-я0-9])[IVXLC]{1,6}-[А-ЯA-Z]{2}\s?\d{6}(?!\d)",
        r"(?<!\d)\d{6}(?!\d)",  # только с сильным ключевым словом
    ]
    for i, pat in enumerate(patterns):
        for m in re.finditer(pat, text):
            if i == 1 and not _whole_near(text, m.start(), m.end(), KW["birth_certificate"]):
                continue
            _add(findings, "birth_certificate", m, text, KW["birth_certificate"])
    return findings


def detect_military_id(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{1,2}\s?[А-ЯA-Z]{2}\s?\d{6,7}(?!\d)", text):
        _add(findings, "military_id", m, text, KW["military_id"])
    return findings


def detect_vehicle_sts(text: str) -> list[Finding]:
    """СТС: 2 цифры + 2 буквы + 6 цифр (часто)."""
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{2}\s?[А-ЯA-Z]{2}\s?\d{6}(?!\d)", text, re.I):
        _add(findings, "vehicle_sts", m, text, KW["vehicle_sts"])
    return findings


def detect_vehicle_pts(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{2}\s?[А-ЯA-Z]{2}\s?\d{6}(?!\d)", text, re.I):
        _add(findings, "vehicle_pts", m, text, KW["vehicle_pts"])
    return findings


def detect_mtpl(text: str) -> list[Finding]:
    """ОСАГО: серия 3 буквы + 10 цифр (упрощённо)."""
    findings: list[Finding] = []
    for m in re.finditer(r"(?i)(?<![A-ZА-Я])[А-ЯA-Z]{3}\s?\d{10}(?!\d)", text):
        _add(findings, "mtpl", m, text, KW["mtpl"])
    return findings


def detect_employment_book(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for m in re.finditer(r"(?i)(?:ТК|AT|АК)\s?-?\s?\d{6,7}", text):
        _add(findings, "employment_book", m, text, KW["employment_book"])
    return findings