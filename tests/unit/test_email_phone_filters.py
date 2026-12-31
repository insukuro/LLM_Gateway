from __future__ import annotations

import pytest

from app.infrastructure.filters.email import EMAIL_FILTER
from app.infrastructure.filters.phone import PHONE_FILTER


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Напишите на ivan@example.invalid", "ivan@example.invalid"),
        ("Контакт: Ivan.Smith+dlp@example.co.uk", "Ivan.Smith+dlp@example.co.uk"),
        ("🙂user@example.invalid!", "user@example.invalid"),
    ],
)
def test_email_filter_detects_email_and_keeps_exact_span(text: str, expected: str) -> None:
    matches = EMAIL_FILTER.find(text)

    assert len(matches) == 1
    match = matches[0]
    assert match.value == expected
    assert text[match.start:match.end] == expected
    assert match.entity_type == "EMAIL"
    assert match.normalized == expected.lower()


@pytest.mark.parametrize(
    "text",
    [
        "Текст без email",
        "ivan@",
        "@example.invalid",
        "ivan@example",
    ],
)
def test_email_filter_ignores_invalid_or_absent_email(text: str) -> None:
    assert EMAIL_FILTER.find(text) == []


@pytest.mark.parametrize(
    ("text", "expected", "normalized"),
    [
        ("Телефон +7 900 000-00-00", "+7 900 000-00-00", "79000000000"),
        ("Позвоните 8 (900) 000-00-01", "8 (900) 000-00-01", "79000000001"),
        ("Контакт: 8-800-000-00-02", "8-800-000-00-02", "78000000002"),
    ],
)
def test_phone_filter_detects_prefixed_phone(
    text: str,
    expected: str,
    normalized: str,
) -> None:
    matches = PHONE_FILTER.find(text)

    assert len(matches) == 1
    match = matches[0]
    assert match.value == expected
    assert text[match.start:match.end] == expected
    assert match.entity_type == "PHONE"
    assert match.normalized == normalized


def test_phone_filter_requires_context_for_bare_ten_digit_number() -> None:
    text = "Телефон для связи: 9000000003"

    matches = PHONE_FILTER.find(text)

    assert len(matches) == 1
    assert matches[0].value == "9000000003"
    assert matches[0].normalized == "9000000003"


def test_phone_filter_detects_multiple_numbers_and_preserves_order() -> None:
    text = "Первый +7 900 000-00-04, второй 8 900 000-00-05"

    matches = PHONE_FILTER.find(text)

    assert [match.value for match in matches] == [
        "+7 900 000-00-04",
        "8 900 000-00-05",
    ]


def test_phone_filter_does_not_match_short_order_number_or_date() -> None:
    text = "Заказ 123-45-67, дата 28.12.2026"

    assert PHONE_FILTER.find(text) == []
