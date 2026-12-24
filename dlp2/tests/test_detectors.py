"""Тесты детекторов email и phone."""

from app.detector.engine import detect_all, count_entities
from app.detector.email_detector import detect_email
from app.detector.phone_detector import detect_phone


# ---------- email ----------

def test_email_positive():
    text = "Напиши на user@example.com пожалуйста"
    findings = detect_email(text)
    assert len(findings) == 1
    f = findings[0]
    assert f.type == "email"
    assert f.value == "user@example.com"
    assert text[f.start:f.end] == "user@example.com"


def test_email_multiple():
    text = "a@b.com и test@mail.ru"
    findings = detect_email(text)
    assert len(findings) == 2
    assert {f.value for f in findings} == {"a@b.com", "test@mail.ru"}


# ---------- phone positive ----------

def test_phone_plus7_formatted():
    text = "Звони +7 (999) 123-45-67"
    findings = detect_phone(text)
    assert len(findings) == 1
    assert findings[0].type == "phone"
    assert "+7" in findings[0].value


def test_phone_8_with_spaces():
    text = "Телефон 8 900 111 22 33"
    findings = detect_phone(text)
    assert len(findings) == 1
    assert findings[0].value.startswith("8")


def test_phone_plus7_dashes():
    text = "Номер +7-900-123-45-67"
    findings = detect_phone(text)
    assert len(findings) == 1


# ---------- phone negative (важно!) ----------

def test_phone_rejects_order_number():
    """Номер заказа из 11 цифр не должен определяться как телефон."""
    text = "Номер заказа 89991234567 не телефон"
    findings = detect_phone(text)
    assert findings == []


def test_phone_rejects_date():
    text = "Дата 12.05.2024"
    findings = detect_phone(text)
    assert findings == []


def test_phone_rejects_long_account():
    text = "счёт 40817810099910004312"
    findings = detect_phone(text)
    assert findings == []


def test_phone_rejects_short_number():
    text = "код 12345"
    findings = detect_phone(text)
    assert findings == []


# ---------- engine ----------

def test_engine_mixed():
    text = "Пиши на user@test.org или звони +7 999 123-45-67"
    findings = detect_all(text)
    counts = count_entities(findings)
    assert counts.get("email") == 1
    assert counts.get("phone") == 1


def test_engine_no_false_positives():
    # без ключевого слова «счёт» 20 цифр не должны определяться
    text = "Заказ 89991234567 от 12.05.2024, номер 40817810099910004312"
    findings = detect_all(text)
    assert findings == []