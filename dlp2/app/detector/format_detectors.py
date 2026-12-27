"""
Детекторы типов с проверяемым форматом.
Правки к 29.12: границы слов, nbsp/тире, IPv6, api_key, vin, card vs OMS.
"""

from __future__ import annotations

import re

from app.detector.checksums import inn_ok, luhn_ok, ogrnip_ok, snils_ok
from app.detector.models import Finding

CARD_PREFIXES = (
    "4", "5", "2",
    "2200", "2201", "2202", "2203", "2204",
)

CARD_KEYWORDS = ("карта", "card", "visa", "mastercard", "мир", "оплата")
OMS_KEYWORDS = ("полис", "омс", "енп", "медстрах")
INN_KEYWORDS = ("инн", "inn", "налогоплат", "организац")
OGRNIP_KEYWORDS = ("огрнип", "ogrnip", "предпринимат")
SNILS_KEYWORDS = ("снилс", "snils")
BANK_KEYWORDS = ("счёт", "счет", "р/с", "расчетн", "расчётн", "account", "бик")
IP_KEYWORDS = ("ip", "ipv4", "ipv6", "сервер", "хост", "host", "address", "адрес")
VIN_KEYWORDS = ("vin", "вин")

# пробелы и тире, включая неразрывные и длинные
_SEP = r"[\s\u00A0\u202F\u2007\-\u2010\u2011\u2012\u2013\u2014\u2212]"


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _whole_word_near(
    text: str,
    start: int,
    end: int,
    keywords: tuple[str, ...],
    window: int = 40,
) -> bool:
    """Ключевое слово как целое слово (не «мир» в «мировой», не «рс» в «курс»)."""
    left = max(0, start - window)
    right = min(len(text), end + window)
    chunk = text[left:right].lower()
    for kw in keywords:
        if re.search(rf"(?<![a-zа-яё0-9]){re.escape(kw)}(?![a-zа-яё0-9])", chunk, re.I):
            return True
    return False


def _nearest_keyword_kind(
    text: str,
    start: int,
    end: int,
    window: int = 40,
) -> str | None:
    """
    Ближайшее целое слово из CARD/OMS.
    Возвращает 'card', 'oms' или None.
    """
    left = max(0, start - window)
    right = min(len(text), end + window)
    best: tuple[int, str] | None = None  # (distance, kind)

    for kind, kws in (("card", CARD_KEYWORDS), ("oms", OMS_KEYWORDS)):
        for kw in kws:
            for m in re.finditer(
                rf"(?<![a-zа-яё0-9]){re.escape(kw)}(?![a-zа-яё0-9])",
                text[left:right],
                re.I,
            ):
                abs_start = left + m.start()
                # расстояние до числа
                if abs_start + len(m.group(0)) <= start:
                    dist = start - (abs_start + len(m.group(0)))
                elif abs_start >= end:
                    dist = abs_start - end
                else:
                    dist = 0
                if best is None or dist < best[0]:
                    best = (dist, kind)
    return best[1] if best else None


def _all_zeros(num: str) -> bool:
    return bool(num) and set(num) <= {"0"}


def _has_separators(raw: str) -> bool:
    return bool(re.search(_SEP, raw))


def detect_card(text: str) -> list[Finding]:
    findings: list[Finding] = []
    pattern = re.compile(rf"(?<!\d)(?:\d{_SEP}*){{12,18}}\d(?!\d)")
    for m in pattern.finditer(text):
        raw = m.group(0)
        num = _digits(raw)
        if not (13 <= len(num) <= 19):
            continue
        if not luhn_ok(num):
            continue
        if _all_zeros(num):
            continue

        prefix_ok = any(num.startswith(p) for p in CARD_PREFIXES)
        kind = _nearest_keyword_kind(text, m.start(), m.end())

        # 16 цифр + ближайшее слово «полис/ОМС» без карточного префикса → не карта
        if len(num) == 16 and kind == "oms" and not prefix_ok:
            continue
        # ближайшее «карта/visa/мир» или префикс платёжной системы
        if not (prefix_ok or kind == "card"):
            continue

        findings.append(
            Finding(type="card", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_snils(text: str) -> list[Finding]:
    findings: list[Finding] = []
    pattern = re.compile(
        rf"(?<!\d)\d{{3}}{_SEP}?\d{{3}}{_SEP}?\d{{3}}{_SEP}?\d{{2}}(?!\d)"
    )
    for m in pattern.finditer(text):
        raw = m.group(0)
        num = _digits(raw)
        if len(num) != 11 or _all_zeros(num):
            continue
        if not snils_ok(num):
            continue
        # без разделителей — только со словом «снилс»
        if not _has_separators(raw):
            if not _whole_word_near(text, m.start(), m.end(), SNILS_KEYWORDS):
                continue
        findings.append(
            Finding(type="snils", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_inn(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{10}(?!\d)|(?<!\d)\d{12}(?!\d)", text):
        raw = m.group(0)
        if _all_zeros(raw) or not inn_ok(raw):
            continue
        # 10 цифр всегда со словом; 12 без разделителей — тоже со словом
        need_kw = len(raw) == 10 or not _has_separators(raw)
        if need_kw and not _whole_word_near(text, m.start(), m.end(), INN_KEYWORDS):
            continue
        findings.append(
            Finding(type="inn", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_ogrnip(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{15}(?!\d)", text):
        raw = m.group(0)
        if _all_zeros(raw) or not ogrnip_ok(raw):
            continue
        # «ип» только целым словом + остальные ключи
        if not (
            _whole_word_near(text, m.start(), m.end(), OGRNIP_KEYWORDS)
            or _whole_word_near(text, m.start(), m.end(), ("ип",))
        ):
            continue
        findings.append(
            Finding(type="ogrnip", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_mhi_number(text: str) -> list[Finding]:
    findings: list[Finding] = []
    pattern = re.compile(rf"(?<!\d)(?:\d{_SEP}*){{15}}\d(?!\d)")
    for m in pattern.finditer(text):
        raw = m.group(0)
        num = _digits(raw)
        if len(num) != 16 or _all_zeros(num) or not luhn_ok(num):
            continue
        if not _whole_word_near(text, m.start(), m.end(), OMS_KEYWORDS):
            continue
        # если ближайшее слово карточной природы и есть префикс карты — не mhi
        kind = _nearest_keyword_kind(text, m.start(), m.end())
        prefix_ok = any(num.startswith(p) for p in CARD_PREFIXES)
        if kind == "card" and prefix_ok:
            continue
        findings.append(
            Finding(type="mhi_number", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_bank_account(text: str) -> list[Finding]:
    findings: list[Finding] = []
    # 20 цифр подряд или с разделителями
    pattern = re.compile(rf"(?<!\d)(?:\d{_SEP}*){{19}}\d(?!\d)")
    for m in pattern.finditer(text):
        raw = m.group(0)
        num = _digits(raw)
        if len(num) != 20 or _all_zeros(num):
            continue
        has_kw = _whole_word_near(text, m.start(), m.end(), BANK_KEYWORDS)
        has_bik = bool(re.search(r"(?<!\d)\d{9}(?!\d)", text)) and _whole_word_near(
            text, m.start(), m.end(), ("бик", "bik")
        )
        # «рс» только целым словом
        has_rs = _whole_word_near(text, m.start(), m.end(), ("рс",))
        if not (has_kw or has_rs or has_bik):
            continue
        findings.append(
            Finding(type="bank_account", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_ip_address(text: str) -> list[Finding]:
    findings: list[Finding] = []
    ipv4 = re.compile(
        r"(?<!\d)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d)"
    )
    # упрощённый IPv6
    ipv6 = re.compile(
        r"(?<![A-Fa-f0-9:])(?:[A-Fa-f0-9]{1,4}:){2,7}[A-Fa-f0-9]{1,4}(?![A-Fa-f0-9:])"
    )

    for m in ipv4.finditer(text):
        raw = m.group(0)
        # версия 1.2.3.4 без контекста IP — не маскируем
        if not _whole_word_near(text, m.start(), m.end(), IP_KEYWORDS):
            continue
        findings.append(
            Finding(type="ip_address", start=m.start(), length=m.end() - m.start(), value=raw)
        )

    for m in ipv6.finditer(text):
        raw = m.group(0)
        if raw.count(":") < 2:
            continue
        findings.append(
            Finding(type="ip_address", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_mac_address(text: str) -> list[Finding]:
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
    findings: list[Finding] = []
    pattern = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])", re.I)
    for m in pattern.finditer(text):
        raw = m.group(0)
        letters = sum(ch.isalpha() for ch in raw)
        digits = sum(ch.isdigit() for ch in raw)
        has_mix = letters > 0 and digits > 0
        has_kw = _whole_word_near(text, m.start(), m.end(), VIN_KEYWORDS)
        # чисто цифры (номер договора) — нет; нужны буквы+цифры или слово VIN
        if not (has_mix or has_kw):
            continue
        if letters == 17 and not has_kw:
            # только буквы без VIN — слабо, пропускаем
            continue
        findings.append(
            Finding(type="vin", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def _looks_random(token: str) -> bool:
    """Отсекаем task-management-system: мало «случайности»."""
    body = re.sub(r"^[^A-Za-z0-9]+", "", token)
    # убрать известный префикс грубо
    for p in ("sk-", "pk_", "AKIA", "ghp_", "github_pat_", "xoxb-"):
        if body.startswith(p):
            body = body[len(p) :]
            break
    if len(body) < 8:
        return False
    # слова через дефис из словаря «обычных» кусков
    parts = re.split(r"[\-_]", body.lower())
    common = {
        "task", "management", "system", "risk", "assessment", "report",
        "user", "admin", "test", "demo", "example", "service", "client",
    }
    if len(parts) >= 2 and sum(1 for p in parts if p in common) >= 2:
        return False
    # доля букв/цифр — не одно сплошное «слово»
    alnum = sum(c.isalnum() for c in body)
    if alnum < 8:
        return False
    return True


def detect_api_key(text: str) -> list[Finding]:
    from app.core.config import settings

    prefixes = list(
        getattr(
            settings,
            "DLP_API_KEY_PREFIXES",
            ["sk-", "pk_", "AKIA", "ghp_", "github_pat_", "xoxb-"],
        )
    )
    for extra in ("github_pat_", "xoxb-"):
        if extra not in prefixes:
            prefixes.append(extra)

    findings: list[Finding] = []
    for prefix in prefixes:
        # Inside caller-supplied braces, a prefix may touch the wrapper's
        # identifier. Never treat that wrapper as a trusted placeholder.
        pattern = re.compile(rf"{re.escape(prefix)}[A-Za-z0-9_\-]{{8,}}")
        delimiters = iter(re.finditer(r"\{\{|\}\}", text))
        delimiter = next(delimiters, None)
        depth = 0
        for m in pattern.finditer(text):
            while delimiter is not None and delimiter.start() < m.start():
                depth = depth + 1 if delimiter.group() == "{{" else max(0, depth - 1)
                delimiter = next(delimiters, None)
            if m.start() and not depth:
                previous = text[m.start() - 1]
                if previous.isascii() and (previous.isalnum() or previous == "_"):
                    continue
            raw = m.group(0)
            if not _looks_random(raw):
                continue
            findings.append(
                Finding(
                    type="api_key",
                    start=m.start(),
                    length=m.end() - m.start(),
                    value=raw,
                )
            )
    return findings
