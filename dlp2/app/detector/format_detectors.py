"""
Детекторы типов с проверяемым форматом:
card, snils, inn, ogrnip.
"""

from __future__ import annotations

import re

from app.detector.checksums import inn_ok, luhn_ok, ogrnip_ok, snils_ok
from app.detector.models import Finding

# Префиксы платёжных систем (упрощённо для MVP)
CARD_PREFIXES = (
    "4",      # Visa
    "5",      # Mastercard (50-55)
    "2",      # МИР (2200-2204)
    "2200", "2201", "2202", "2203", "2204",
)

CARD_KEYWORDS = ("карта", "card", "visa", "mastercard", "мир", "оплата")
OMS_KEYWORDS = ("полис", "омс", "енп", "медстрах")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _has_keyword_near(text: str, start: int, end: int, keywords: tuple[str, ...], window: int = 30) -> bool:
    left = max(0, start - window)
    right = min(len(text), end + window)
    chunk = text[left:right].lower()
    return any(k in chunk for k in keywords)


def detect_card(text: str) -> list[Finding]:
    """
    Карта: 13–19 цифр, Луна + (префикс платёжной системы или ключевое слово рядом).
    Не путаем с полисом ОМС (16 цифр): если рядом слова ОМС/полис/ЕНП — это не карта.
    """
    findings: list[Finding] = []
    # последовательности цифр/пробелов/дефисов длины, похожей на карту
    for m in re.finditer(r"(?<!\d)(?:\d[ \-]*?){13,19}(?!\d)", text):
        raw = m.group(0)
        num = _digits(raw)
        if not (13 <= len(num) <= 19):
            continue
        if not luhn_ok(num):
            continue
        # Отсекаем ОМС по контексту
        if len(num) == 16 and _has_keyword_near(text, m.start(), m.end(), OMS_KEYWORDS):
            continue
        prefix_ok = any(num.startswith(p) for p in CARD_PREFIXES)
        keyword_ok = _has_keyword_near(text, m.start(), m.end(), CARD_KEYWORDS)
        if not (prefix_ok or keyword_ok):
            continue
        findings.append(
            Finding(type="card", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_snils(text: str) -> list[Finding]:
    """СНИЛС: XXX-XXX-XXX XX или 11 цифр, с контрольным числом."""
    findings: list[Finding] = []
    patterns = [
        r"(?<!\d)\d{3}[-\s]?\d{3}[-\s]?\d{3}[-\s]?\d{2}(?!\d)",
    ]
    for pattern in patterns:
        for m in re.finditer(pattern, text):
            raw = m.group(0)
            num = _digits(raw)
            if len(num) != 11:
                continue
            if not snils_ok(num):
                continue
            findings.append(
                Finding(type="snils", start=m.start(), length=m.end() - m.start(), value=raw)
            )
    return findings


def detect_inn(text: str) -> list[Finding]:
    """ИНН 10 или 12 цифр с контрольными разрядами."""
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{10}(?!\d)|(?<!\d)\d{12}(?!\d)", text):
        raw = m.group(0)
        if not inn_ok(raw):
            continue
        # Для ИНН-10 одной контрольной суммы мало — требуем слово рядом
        if len(raw) == 10:
            if not _has_keyword_near(
                text, m.start(), m.end(),
                ("инн", "inn", "налогоплат", "организац"),
            ):
                continue
        findings.append(
            Finding(type="inn", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_ogrnip(text: str) -> list[Finding]:
    """ОГРНИП: 15 цифр + контрольный разряд + контекст/префикс."""
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{15}(?!\d)", text):
        raw = m.group(0)
        if not ogrnip_ok(raw):
            continue
        # одной контрольной суммы мало — нужно ключевое слово
        if not _has_keyword_near(
            text, m.start(), m.end(),
            ("огрнип", "огrnip", "ип ", "предпринимат"),
        ):
            continue
        findings.append(
            Finding(type="ogrnip", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings



def detect_mhi_number(text: str) -> list[Finding]:
    """Полис ОМС / ЕНП: 16 цифр, Луна, рядом слова полис/ОМС/ЕНП."""
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)(?:\d[ \-]*?){16}(?!\d)", text):
        raw = m.group(0)
        num = _digits(raw)
        if len(num) != 16 or not luhn_ok(num):
            continue
        if not _has_keyword_near(text, m.start(), m.end(), OMS_KEYWORDS):
            continue
        findings.append(
            Finding(type="mhi_number", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_bank_account(text: str) -> list[Finding]:
    """Расчётный счёт: 20 цифр + ключевое слово рядом."""
    keywords = ("счёт", "счет", "рс ", "р/с", "расчетн", "расчётн", "account")
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{20}(?!\d)", text):
        raw = m.group(0)
        if not _has_keyword_near(text, m.start(), m.end(), keywords):
            continue
        findings.append(
            Finding(type="bank_account", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_ip_address(text: str) -> list[Finding]:
    """IPv4."""
    findings: list[Finding] = []
    pattern = re.compile(
        r"(?<!\d)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d)"
    )
    for m in pattern.finditer(text):
        findings.append(
            Finding(
                type="ip_address",
                start=m.start(),
                length=m.end() - m.start(),
                value=m.group(0),
            )
        )
    return findings


def detect_mac_address(text: str) -> list[Finding]:
    """MAC: 6 групп hex через : или -."""
    findings: list[Finding] = []
    pattern = re.compile(
        r"(?<![\w])(?:[0-9A-Fa-f]{2}([-:]))(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}(?![\w])"
    )
    for m in pattern.finditer(text):
        findings.append(
            Finding(
                type="mac_address",
                start=m.start(),
                length=m.end() - m.start(),
                value=m.group(0),
            )
        )
    return findings


def detect_vin(text: str) -> list[Finding]:
    """VIN: 17 символов, без I,O,Q."""
    findings: list[Finding] = []
    pattern = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])", re.I)
    for m in pattern.finditer(text):
        findings.append(
            Finding(
                type="vin",
                start=m.start(),
                length=m.end() - m.start(),
                value=m.group(0),
            )
        )
    return findings


def detect_api_key(text: str) -> list[Finding]:
    """API-ключи по префиксам из настроек."""
    from app.core.config import settings

    prefixes = getattr(settings, "DLP_API_KEY_PREFIXES", ["sk-", "pk_", "AKIA", "ghp_"])
    findings: list[Finding] = []
    for prefix in prefixes:
        pattern = re.compile(re.escape(prefix) + r"[A-Za-z0-9_\-]{8,}")
        for m in pattern.finditer(text):
            findings.append(
                Finding(
                    type="api_key",
                    start=m.start(),
                    length=m.end() - m.start(),
                    value=m.group(0),
                )
            )
    return findings