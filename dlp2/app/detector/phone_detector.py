"""Детектор российских телефонов (стабильная версия к показу)."""

from __future__ import annotations

import re
import unicodedata

from app.detector.models import Finding

PHONE_KEYWORDS = ("тел", "телефон", "звоните", "звон", "моб", "мобильн", "phone", "call")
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


_PATTERNS = [
    # +7 с цифрами и невидимыми символами без пробелов
    re.compile(r"(?<!\d)(\+7[\d\u200b\u200c\u200d\ufeff]{10,16})(?!\d)"),
    # +7 900 123-45-67 / +7 (900) 123-45-67
    re.compile(
        r"(?<!\d)(\+7[\s\-]*\(?\d{3}\)?[\s\-]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2})(?!\d)"
    ),
    # 8 900 123 45 67
    re.compile(
        r"(?<!\d)(8[\s\-]+\(?\d{3}\)?[\s\-]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2})(?!\d)"
    ),
    # голый 89001234567
    re.compile(r"(?<!\d)(8\d{10})(?!\d)"),
    # (900) 000-00-00
    re.compile(
        r"(?<!\d)(\(?9\d{2}\)?[\s\-]+\d{3}[\s\-]*\d{2}[\s\-]*\d{2})(?!\d)"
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

            has_plus = raw.lstrip().startswith("+")
            has_sep = bool(re.search(r"[\s\-\(\)]", raw))
            continuous_8 = (
                digits.startswith("8")
                and len(digits) == 11
                and not has_sep
                and not has_plus
            )
            local_10 = len(digits) == 10 and digits.startswith("9")

            if continuous_8 or local_10:
                if not _keyword_before(text, start):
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