"""Детектор российских телефонов (стабильная версия к показу)."""

from __future__ import annotations

import re
import unicodedata

from app.detector.models import Finding

PHONE_KEYWORDS = (
    "тел",
    "телефон",
    "телефона",
    "телефону",
    "телефоном",
    "телефоне",
    "звоните",
    "звон",
    "моб",
    "мобильный",
    "мобильного",
    "мобильному",
    "phone",
    "call",
)
_INVISIBLE = set("\u00a0\u202f\u2007\u200b\u200c\u200d\ufeff")


def _strip_invisible(s: str) -> str:
    return "".join(
        ch for ch in s
        if ch not in _INVISIBLE and unicodedata.category(ch) != "Cf"
    )


def _digits(s: str) -> str:
    return re.sub(r"\D", "", _strip_invisible(s))


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _keyword_before(text: str, start: int, window: int = 30) -> bool:
    left = max(0, start - window)
    chunk = text[left:start].lower()
    for kw in PHONE_KEYWORDS:
        if re.search(rf"(?<![а-яa-z]){re.escape(kw)}(?![а-яa-z])", chunk):
            return True
    return False


def _normalize(digits: str) -> str | None:
    if len(digits) == 11 and digits[0] in "78" and digits[1] in "3456789":
        return "7" + digits[1:]
    if len(digits) == 10 and digits[0] == "9":
        return "7" + digits
    return None


# Допустимые разделители: пробелы, точки, дефисы и разные виды тире.
_SEP = r"[ \t\u00a0\u202f\u2007.‐‑–—-]*"

_PATTERNS = [
    # +7 с цифрами и невидимыми символами.
    re.compile(
        r"(?<!\d)(\+7[\d\u200b\u200c\u200d\ufeff]{10,16})(?!\d)"
    ),

    # Мобильные и городские номера с префиксом +7, 7 или 8.
    re.compile(
        rf"(?<![\w+])((?:\+7|[78]){_SEP}"
        rf"(?:\(\d{{4}}\){_SEP}\d{{2}}|(?:\(\d{{3}}\)|\d{{3}}){_SEP}\d{{3}})"
        rf"{_SEP}\d{{2}}{_SEP}\d{{2}})(?!\w)"
    ),

    # Десятизначный мобильный номер без префикса.
    re.compile(
        rf"(?<!\w)((?:\(9\d{{2}}\)|9\d{{2}}){_SEP}"
        rf"\d{{3}}{_SEP}\d{{2}}{_SEP}\d{{2}})(?!\w)"
    ),
]


def detect_phone(text: str) -> list[Finding]:
    candidates: list[Finding] = []

    for pattern in _PATTERNS:
        for match in pattern.finditer(text):
            start, end = _trim(text, match.start(1), match.end(1))
            raw = text[start:end]
            digits = _digits(raw)
            if _normalize(digits) is None:
                continue

            # Неоднозначные форматы требуют телефонного контекста.
            needs_keyword = (
                len(digits) == 10
                or raw.startswith("7")
                or (raw.startswith("8") and raw.isdigit())
            )

            if needs_keyword and not _keyword_before(text, start):
                continue

            candidates.append(
                Finding(type="phone", start=start, length=end - start, value=raw)
            )

    # Оставляем более длинные, без пересечений
    candidates.sort(key=lambda f: (-f.length, f.start))
    accepted: list[Finding] = []
    for f in candidates:
        if any(f.start < a.start + a.length and a.start < f.start + f.length for a in accepted):
            continue
        accepted.append(f)

    accepted.sort(key=lambda f: f.start)
    return accepted