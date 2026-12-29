import uuid

import pytest

from app.core.identifiers import identifiers_are_safe, safe_error_id
from app.detector.address import detect_address
from app.detector.person_rules import person_rules


def test_uuid_identifiers():
    example = uuid.UUID("8578d457-8118-4076-802c-d658f852b1c6")
    for value in [example, *(uuid.uuid4() for _ in range(1000))]:
        for identifier in (str(value), value.hex):
            assert safe_error_id(identifier) == identifier
            assert identifiers_are_safe([identifier], [])
    for identifier in ("89991234567", "user@example.invalid"):
        assert safe_error_id(identifier) is None


@pytest.mark.parametrize("value", [
    "ул. 8 Марта, д. 3", "ул. 50 лет Октября, д. 14",
    "мкр. Южный, д. 4", "пр-т Ленина, 10, кв. 5",
    "наб. Реки Фонтанки, д. 1",
])
def test_address_formats(value):
    assert any(f.value == value for f in detect_address(value))


def test_person_maximal_and_context():
    for value in ("Ольгой Николаевной Волковой", "А. В. Новиков"):
        findings = person_rules(value)
        assert len(findings) == 1
        assert findings[0].value == value
    assert any(f.value == "Ли Мин" for f in person_rules("ФИО: Ли Мин"))


@pytest.mark.parametrize("value", [
    "Живу в Тюмени", "проспект Мира открыт", "Компания Ромашка", "Подготовь отчёт",
])
def test_negative_examples(value):
    assert not detect_address(value)
    assert not person_rules(value)


def test_prefixed_uuid_identifiers():
    value = "measure-5774087815804d949b0d04dbeeaa36f9"
    assert safe_error_id(value) == value
    for item in (uuid.uuid4() for _ in range(3000)):
        for identifier in (f"measure-{item.hex}", f"req_{item}"):
            assert identifiers_are_safe([identifier], [])
    assert not identifiers_are_safe(["id-4111111111111111"], [])
    assert not identifiers_are_safe(["sk-5774087815804d949b0d04dbeeaa36f9"], [])
