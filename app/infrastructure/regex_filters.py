from __future__ import annotations

import re

from app.domain.filters import RegexFilter


def _norm_digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _norm_phone(s: str) -> str:
    digits = re.sub(r"\D", "", s)
    if digits.startswith("8") and len(digits) == 11:
        digits = "7" + digits[1:]
    return digits


REGEX_FILTERS: list[RegexFilter] = [
    RegexFilter(
        "EMAIL",
        re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"),
    ),
    RegexFilter(
        "PHONE",
        re.compile(
            r"(?<!\d)"
            r"(?:\+7|8)[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}"
            r"(?!\d)"
        ),
        normalizer=_norm_phone,
    ),
    RegexFilter(
        "SNILS",
        re.compile(r"(?<!\d)\d{3}[\s\-]?\d{3}[\s\-]?\d{3}[\s\-]?\d{2}(?!\d)"),
        normalizer=_norm_digits,
    ),
    RegexFilter(
        "INN",
        re.compile(r"(?<!\d)\d{10}(?:\d{2})?(?!\d)"),
    ),
    RegexFilter(
        "CARD",
        re.compile(r"(?<!\d)(?:\d[ \-]?){15,18}\d(?!\d)"),
        normalizer=_norm_digits,
    )]