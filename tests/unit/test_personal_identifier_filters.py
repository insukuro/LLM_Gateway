from __future__ import annotations

from app.infrastructure.filters.inn import INN_FILTER
from app.infrastructure.filters.snils import SNILS_FILTER


def _check_digit(digits: str, weights: list[int]) -> int:
    return (sum(int(digit) * weight for digit, weight in zip(digits, weights)) % 11) % 10


def _valid_inn_10(first_nine: str) -> str:
    weights = [2, 4, 10, 3, 5, 9, 4, 6, 8]
    return first_nine + str(_check_digit(first_nine, weights))


def _valid_inn_12(first_ten: str) -> str:
    weights_11 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
    weights_12 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
    eleventh = str(_check_digit(first_ten, weights_11))
    first_eleven = first_ten + eleventh
    twelfth = str(_check_digit(first_eleven, weights_12))
    return first_eleven + twelfth


def test_inn_filter_detects_valid_twelve_digit_inn_without_context() -> None:
    inn = _valid_inn_12("5001007322")
    text = f"Значение: {inn}"

    matches = INN_FILTER.find(text)

    assert len(matches) == 1
    match = matches[0]
    assert match.value == inn
    assert text[match.start:match.end] == inn
    assert match.normalized == inn
    assert match.entity_type == "INN"


def test_inn_filter_requires_context_for_ten_digit_legal_entity_inn() -> None:
    inn = _valid_inn_10("770708389")

    assert INN_FILTER.find(f"Номер документа: {inn}") == []

    matches = INN_FILTER.find(f"ИНН организации: {inn}")

    assert len(matches) == 1
    assert matches[0].value == inn


def test_inn_filter_masks_invalid_candidate_when_context_is_present() -> None:
    invalid_inn = "500100732258"

    matches = INN_FILTER.find(f"ИНН физлица: {invalid_inn}")

    assert len(matches) == 1
    assert matches[0].normalized == invalid_inn


def test_inn_filter_does_not_mask_invalid_twelve_digit_number_without_context() -> None:
    invalid_inn = "500100732258"

    assert INN_FILTER.find(f"Номер заявки: {invalid_inn}") == []


def test_snils_filter_detects_valid_checksum_without_context() -> None:
    # 12345678964: checksum for the first nine digits is 64.
    text = "Номер: 123-456-789 64"

    matches = SNILS_FILTER.find(text)

    assert len(matches) == 1
    match = matches[0]
    assert match.value == "123-456-789 64"
    assert match.normalized == "12345678964"
    assert text[match.start:match.end] == match.value


def test_snils_filter_uses_context_even_when_checksum_is_invalid() -> None:
    text = "СНИЛС: 123-456-789 00"

    matches = SNILS_FILTER.find(text)

    assert len(matches) == 1
    assert matches[0].normalized == "12345678900"


def test_snils_filter_ignores_invalid_checksum_without_context() -> None:
    assert SNILS_FILTER.find("Номер заявки: 123-456-789 00") == []


def test_inn_and_snils_filters_keep_matches_on_the_same_line_only_for_context() -> None:
    invalid_inn = "500100732258"
    invalid_snils = "123-456-789 00"
    text = f"ИНН\n{invalid_inn}\nСНИЛС\n{invalid_snils}"

    assert INN_FILTER.find(text) == []
    assert SNILS_FILTER.find(text) == []
