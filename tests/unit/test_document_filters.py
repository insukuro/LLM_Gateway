from __future__ import annotations

import pytest

from app.domain.filters import Filter
from app.domain.suite import run_filters
from app.infrastructure.filters.birth_certificate import BIRTH_CERTIFICATE_FILTER
from app.infrastructure.filters.driver_license import DRIVER_LICENSE_FILTER
from app.infrastructure.filters.international_passport import INTERNATIONAL_PASSPORT_FILTER
from app.infrastructure.filters.military_id import MILITARY_ID_FILTER
from app.infrastructure.filters.passport import PASSPORT_FILTER


@pytest.mark.parametrize(
    ("detector", "text", "entity_type", "normalized"),
    [
        (
            PASSPORT_FILTER,
            "Паспорт: серия 45 09 номер 123456",
            "INTERNAL_PASSPORT",
            "4509123456",
        ),
        (
            DRIVER_LICENSE_FILTER,
            "ВУ 1234 123456",
            "DRIVER_LICENSE",
            "1234123456",
        ),
        (
            BIRTH_CERTIFICATE_FILTER,
            "Свидетельство о рождении: I-АБ 123456",
            "BIRTH_CERTIFICATE",
            "IАБ123456",
        ),
        (
            MILITARY_ID_FILTER,
            "Военный билет серия АБ номер 1234567",
            "MILITARY_ID",
            "АБ1234567",
        ),
        (
            INTERNATIONAL_PASSPORT_FILTER,
            "Загранпаспорт серия 12 номер 1234567",
            "INTERNATIONAL_PASSPORT",
            "121234567",
        ),
    ],
)
def test_document_filter_detects_expected_document(
    detector: Filter,
    text: str,
    entity_type: str,
    normalized: str,
) -> None:
    matches = run_filters([detector], text)  # remove duplicate/overlapping patterns

    assert len(matches) == 1
    match = matches[0]
    assert match.entity_type == entity_type
    assert match.normalized == normalized
    assert text[match.start:match.end] == match.value


def test_passport_filter_detects_department_code_in_context() -> None:
    text = "Паспорт 4509 123456, код подразделения 770-001"

    matches = run_filters([PASSPORT_FILTER], text)

    assert [match.entity_type for match in matches] == [
        "INTERNAL_PASSPORT",
        "INTERNAL_PASSPORT_DEPT",
    ]
    assert matches[1].normalized == "770001"


def test_passport_filter_does_not_treat_unlabelled_product_code_as_department_code() -> None:
    assert PASSPORT_FILTER.find("Код товара 770-045") == []


def test_international_passport_filter_detects_mrz_second_line() -> None:
    mrz_line = "1234567890RUS1234567M1234567"

    matches = INTERNATIONAL_PASSPORT_FILTER.find(mrz_line)

    assert len(matches) == 1
    assert matches[0].entity_type == "INTERNATIONAL_PASSPORT_MRZ"
    assert matches[0].value == mrz_line
    assert matches[0].normalized == mrz_line


def test_document_filters_ignore_empty_text() -> None:
    detectors = [
        PASSPORT_FILTER,
        DRIVER_LICENSE_FILTER,
        BIRTH_CERTIFICATE_FILTER,
        MILITARY_ID_FILTER,
        INTERNATIONAL_PASSPORT_FILTER,
    ]

    for detector in detectors:
        assert detector.find("") == []
