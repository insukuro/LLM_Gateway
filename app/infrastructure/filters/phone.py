from __future__ import annotations

import re

from app.domain.filters import Match


SEP = r"[\s.\-–—‑()]"
SEP_STAR = SEP + "*"


def _norm_phone(s: str) -> str:
    digits = re.sub(r"\D", "", s)
    if digits.startswith("8") and len(digits) == 11:
        digits = "7" + digits[1:]
    return digits


_PHONE_PREFIXED_RE = re.compile(
    r"(?<!\d)"
    r"(?:\+7|8)"
    + SEP_STAR
    + r"(?:"
    + r"\d{3}" + SEP_STAR + r"\d{3}" + SEP_STAR + r"\d{2}" + SEP_STAR + r"\d{2}"
    + r"|"
    + r"\d{4}" + SEP_STAR + r"\d{2}" + SEP_STAR + r"\d{2}" + SEP_STAR + r"\d{2}"
    + r")"
    + r"(?!\d)"
)

_PHONE_BARE_RE = re.compile(
    r"(?<!\d)"
    r"(?:\(\d{3}\)|\d{3})"
    + SEP_STAR
    + r"\d{3}" + SEP_STAR + r"\d{2}" + SEP_STAR + r"\d{2}"
    + r"(?!\d)"
)

_PHONE_CONTEXT_WORDS = (
    "тел", "телефон", "моб", "номер", "звон", "позвон",
    "contact", "phone", "mobile",
)
_PHONE_CONTEXT_WINDOW = 40


class PhoneFilter:
    entity_type = "PHONE"

    def find(self, text: str) -> list[Match]:
        prefix_matches = list(_PHONE_PREFIXED_RE.finditer(text))
        out: list[Match] = [self._make(m, m.group(0)) for m in prefix_matches]

        prefix_idx = 0
        for m in _PHONE_BARE_RE.finditer(text):
            # подвинуть указатель: последний prefix, чей start <= m.start()
            while (
                prefix_idx < len(prefix_matches)
                and prefix_matches[prefix_idx].start() <= m.start()
            ):
                prefix_idx += 1
            # если bare начинается внутри этого prefix — он вложенный, пропускаем
            if prefix_idx > 0 and prefix_matches[prefix_idx - 1].end() > m.start():
                continue
            if self._has_context(text, m.start(), m.end()):
                out.append(self._make(m, m.group(0)))

        return out

    def _has_context(self, text: str, start: int, end: int) -> bool:
        before = text[max(0, start - _PHONE_CONTEXT_WINDOW):start].lower()
        after = text[end:min(len(text), end + _PHONE_CONTEXT_WINDOW)].lower()
        ctx = before + " " + after
        return any(w in ctx for w in _PHONE_CONTEXT_WORDS)

    def _make(self, m: re.Match[str], value: str) -> Match:
        return Match(
            start=m.start(),
            end=m.end(),
            entity_type="PHONE",
            value=value,
            normalized=_norm_phone(value),
        )


PHONE_FILTER = PhoneFilter()