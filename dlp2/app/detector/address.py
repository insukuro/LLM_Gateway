"""Local, bounded token parser for Russian postal addresses."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.config import settings
from app.detector.models import Finding

_TOKEN = re.compile(r"(?i:пр-т)|[А-Яа-яЁё]+|[0-9]+|[^\s]")
_WORD = re.compile(r"[А-Яа-яЁё]+\Z")
_NUMBER = re.compile(r"[0-9]+\Z")


@dataclass(frozen=True, slots=True)
class Token:
    text: str
    start: int
    end: int

    @property
    def lower(self) -> str:
        return self.text.lower()


def _skip(tokens: list[Token], i: int, punctuation: set[str]) -> int:
    while i < len(tokens) and tokens[i].text in punctuation:
        i += 1
    return i


def _number_end(tokens: list[Token], i: int) -> int | None:
    if i >= len(tokens) or not _NUMBER.fullmatch(tokens[i].text):
        return None
    end = i + 1
    if (end < len(tokens) and len(tokens[end].text) == 1
            and _WORD.fullmatch(tokens[end].text) and tokens[end - 1].end == tokens[end].start):
        end += 1
    if (end + 1 < len(tokens) and tokens[end].text == "/"
            and _NUMBER.fullmatch(tokens[end + 1].text)):
        end += 2
    return end


def detect_address(text: str) -> list[Finding]:
    tokens = [Token(m.group(), m.start(), m.end()) for m in _TOKEN.finditer(text)]
    street = {s.lower().rstrip(".") for s in settings.DLP_ADDRESS_STREET_MARKERS}
    house = {s.lower().rstrip(".") for s in settings.DLP_ADDRESS_HOUSE_MARKERS}
    apartment = {s.lower().rstrip(".") for s in settings.DLP_ADDRESS_APARTMENT_MARKERS}
    city_markers = {s.lower().rstrip(".") for s in settings.DLP_ADDRESS_CITY_MARKERS}
    cities = {
        tuple(m.group().lower() for m in _TOKEN.finditer(city))
        for city in settings.DLP_ADDRESS_CITIES
    }
    max_city = max((len(city) for city in cities), default=0)
    findings: list[Finding] = []
    for i, token in enumerate(tokens):
        if token.lower not in street:
            continue
        j = _skip(tokens, i + 1, {"."})
        words = 0
        while j < len(tokens) and words < settings.DLP_ADDRESS_MAX_STREET_WORDS:
            if words == 0 and _NUMBER.fullmatch(tokens[j].text) and (
                j + 1 < len(tokens) and _WORD.fullmatch(tokens[j + 1].text)
            ):
                words += 1
                j += 1
                continue
            if not _WORD.fullmatch(tokens[j].text) or tokens[j].lower in house:
                break
            words += 1
            j += 1
            if j < len(tokens) and tokens[j].text == "-":
                j += 1
            elif j < len(tokens) and (
                tokens[j].text in {",", "."} or tokens[j].lower in house
            ):
                break
        if not words:
            continue
        j = _skip(tokens, j, {","})
        if j < len(tokens) and tokens[j].lower in house:
            j = _skip(tokens, j + 1, {"."})
        end = _number_end(tokens, j)
        if end is None:
            continue
        k = _skip(tokens, end, {","})
        if k < len(tokens) and tokens[k].lower in apartment:
            apt = _number_end(tokens, _skip(tokens, k + 1, {"."}))
            if apt is not None:
                end = apt
        start = i
        before = i - 1
        if before >= 0 and tokens[before].text == ",":
            before -= 1
        # Match only configured cities or an explicitly marked city.
        for size in range(1, max_city + 1):
            left = before - size + 1
            if left < 0:
                break
            if tuple(t.lower for t in tokens[left : before + 1]) in cities:
                start = left
        if start == i and before >= 0 and _WORD.fullmatch(tokens[before].text):
            if before >= 1 and tokens[before - 1].lower in city_markers:
                start = before
            elif (before >= 2 and tokens[before - 1].text == "."
                  and tokens[before - 2].lower in city_markers):
                start = before
        if start > 0 and tokens[start - 1].lower in city_markers:
            start -= 1
        elif start >= 2 and tokens[start - 1].text == "." and tokens[start - 2].lower in city_markers:
            start -= 2
        begin, finish = tokens[start].start, tokens[end - 1].end
        if "\n" not in text[begin:finish]:
            findings.append(Finding("address", begin, finish - begin, text[begin:finish]))
    return findings
