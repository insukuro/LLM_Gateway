"""Тесты детекторов email и phone."""

import pytest

from app.detector.email_detector import detect_email
from app.detector.engine import count_entities, detect_all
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


def test_phone_continuous_plus7():
    text = "Звони +79000000000 сейчас"
    findings = detect_all(text)
    phones = [f for f in findings if f.type == "phone"]
    assert len(phones) == 1
    assert phones[0].value == "+79000000000"
    # пробел после номера не захвачен
    assert text[phones[0].start + phones[0].length] == " "


def test_phone_near_other_number():
    text = "+7 900 000-00-00 2 экз"
    findings = detect_all(text)
    phones = [f for f in findings if f.type == "phone"]
    assert len(phones) == 1
    assert "2" not in phones[0].value


def test_phone_8_continuous_with_keyword():
    text = "телефон 89000000000"
    findings = detect_all(text)
    phones = [f for f in findings if f.type == "phone"]
    assert len(phones) == 1


def test_phone_paren_with_keyword():
    text = "моб. (900) 000-00-00"
    findings = detect_all(text)
    phones = [f for f in findings if f.type == "phone"]
    assert len(phones) == 1


def test_phone_order_still_rejected():
    text = "Номер заказа 89991234567"
    findings = detect_all(text)
    assert all(f.type != "phone" for f in findings)


def test_phone_invisible_char_inside():
    text = "тел +7\u200b900\u200b000\u200b00\u200b00"
    findings = detect_all(text)
    phones = [f for f in findings if f.type == "phone"]
    assert len(phones) == 1


def test_email_cyrillic_domain():
    text = "Пиши на user@пример.рф"
    findings = detect_all(text)
    emails = [f for f in findings if f.type == "email"]
    assert len(emails) == 1
    assert "пример.рф" in emails[0].value


def test_email_long_string_no_spaces_fast():
    # длинная строка без пробелов вокруг, но с разделителями у email
    text = "a" * 5000 + "<user@example.com>" + "b" * 5000
    findings = detect_all(text)
    emails = [f for f in findings if f.type == "email"]
    assert len(emails) == 1


# ----- Задача 684: дополнительные форматы телефонов -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("8(900)000-00-00", "8(900)000-00-00"),
        ("8(900) 000 00 00", "8(900) 000 00 00"),
        ("8900 000 00 00", "8900 000 00 00"),
        ("+7 (900) 000–00–00", "+7 (900) 000–00–00"),
        ("+7.900.000.00.00", "+7.900.000.00.00"),
        ("+7 (3452) 00-00-00", "+7 (3452) 00-00-00"),
        ("телефон 79000000000", "79000000000"),
        ("телефон 7 900 000 00 00", "7 900 000 00 00"),
        ("телефона 89000000000", "89000000000"),
        ("номер телефона для связи 89000000000", "89000000000"),
        ("моб. 9000000000", "9000000000"),
    ],
    ids=[
        "8-parentheses-dashes",
        "8-parentheses-spaces",
        "8-continuous-prefix",
        "long-dashes",
        "dots",
        "city-code-four-digits",
        "keyword-7-continuous",
        "keyword-7-spaces",
        "keyword-genitive",
        "keyword-extended-context",
        "mobile-short-keyword",
    ],
)
def test_phone_additional_formats(text, expected):
    """Проверка дополнительных форматов российских телефонов."""
    findings = detect_phone(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "phone"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected


@pytest.mark.parametrize(
    "text",
    [
        "Заказ 89000000000",
        "Дата 12.05.2024",
        "Артикул 79000000000",
        "ИНН 0000000018",
        "Артикул 9000000000",
        "Номер заказа 79000000000",
        "Код товара 89000000000",
        "Дата рождения 01.02.1990",
        "Счёт 40817810099910004312",
        "Код подтверждения 123456",
    ],
    ids=[
        "order-number",
        "date",
        "article-11-digits",
        "inn",
        "article-10-digits",
        "order-7-prefix",
        "product-code",
        "birth-date",
        "bank-account",
        "confirmation-code",
    ],
)
def test_phone_additional_negative_examples(text):
    """Телефонный детектор не должен находить посторонние номера."""
    assert detect_phone(text) == []