from __future__ import annotations

import re

from app.domain.filters import Match, RegexFilter
from app.domain.suite import resolve_overlaps, run_filters


class StaticFilter:
    """Small filter double for testing the filter suite without infrastructure."""

    entity_type = "STATIC"

    def __init__(self, matches: list[Match]) -> None:
        self._matches = matches

    def find(self, text: str) -> list[Match]:
        return list(self._matches)


def test_regex_filter_returns_original_offsets_and_normalized_value() -> None:
    detector = RegexFilter("EMAIL", re.compile(r"[A-Z]+@[A-Z]+\.TEST"), normalizer=str.lower)
    text = "Письмо: USER@EXAMPLE.TEST готово"

    matches = detector.find(text)

    assert len(matches) == 1
    match = matches[0]
    assert match.value == "USER@EXAMPLE.TEST"
    assert text[match.start:match.end] == match.value
    assert match.normalized == "user@example.test"
    assert match.entity_type == "EMAIL"


def test_regex_filter_applies_validator() -> None:
    detector = RegexFilter(
        "CODE",
        re.compile(r"\d{4}"),
        validator=lambda match: int(match.group(0)) >= 5000,
    )

    matches = detector.find("Коды 1234 и 5678")

    assert [match.value for match in matches] == ["5678"]


def test_run_filters_resolves_overlaps_preferring_longest_match() -> None:
    text = "abcdef"
    short = Match(1, 4, "SHORT", "bcd", "bcd")
    long = Match(1, 5, "LONG", "bcde", "bcde")
    after = Match(5, 6, "AFTER", "f", "f")

    matches = run_filters(
        [StaticFilter([short, after]), StaticFilter([long])],
        text,
    )

    assert matches == [long, after]


def test_resolve_overlaps_returns_empty_for_empty_input() -> None:
    assert resolve_overlaps([]) == []


def test_run_filters_uses_unicode_character_offsets() -> None:
    detector = RegexFilter("EMAIL", re.compile(r"user@example\.invalid"))
    text = "🙂 é: user@example.invalid — готово"

    matches = run_filters([detector], text)

    assert len(matches) == 1
    match = matches[0]
    assert text[match.start:match.end] == "user@example.invalid"
