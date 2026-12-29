"""Случаи, найденные размеченным корпусом (1025). Все данные вымышлены."""

import time

import pytest

from app.core.config import settings
from app.detector.engine import detect_all
from app.detector.masking import resolve_overlaps_with_text


def found(text):
    return [
        (span.winner.type, text[span.start:span.end])
        for span in resolve_overlaps_with_text(text, detect_all(text))
    ]


@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("001A.2B3C.4D5E", "mac_address", "001A.2B3C.4D5E"),
        ("MAC 1234.5678.9012", "mac_address", "1234.5678.9012"),
        ("MAC:00:1A:2B:3C:4D:5E", "mac_address", "00:1A:2B:3C:4D:5E"),
        ("ЕНП пациента: 5400000000044441", "mhi_number", "5400000000044441"),
        (
            "Полис обязательного медицинского страхования № 6600000000003336",
            "mhi_number",
            "6600000000003336",
        ),
        ("Полис оплачен картой 4111111111111111", "card", "4111111111111111"),
        ("ОМС оформлен, карта 4111111111111111", "card", "4111111111111111"),
        ("Мой день рождения 7 мая 1992", "date", "7 мая 1992"),
        ("дате рождения 09.09.1999", "date", "09.09.1999"),
        ("СНИЛСа 11223344595", "snils", "11223344595"),
        ("ОГРНИПа 315000000000228", "ogrnip", "315000000000228"),
        ("паспортные данные: 71 05 000012", "internal_passport", "71 05 000012"),
        ("Заграничные паспорта: 75 0000013", "international_passport", "75 0000013"),
        ("Логин для входа: sidor99", "login", "sidor99"),
        ("Пароль от почты: Tr0ub4dor", "password", "Tr0ub4dor"),
        ('Пароль от почты: "мой секрет 1"', "password", "мой секрет 1"),
    ],
)
def test_corpus_positive(text, kind, value):
    assert found(text) == [(kind, value)]


@pytest.mark.parametrize(
    "text",
    [
        "Сумма 1234.5678.9012",
        "Каталог 2026.1228.1015",
        "Ключ 00:1A:2B:3C:4D:5E:6F",
        "Паспорт проекта 1234 567890",
        "Пароль: минимум 12 символов",
        "Пароль: не менее 8 знаков",
        "Пароль для входа: придумайте новый",
        "День рождения компании 01.03.2001",
    ],
)
def test_corpus_negative(text):
    assert found(text) == []


def test_card_prefix_is_hidden_when_mhi_is_disabled(monkeypatch):
    monkeypatch.setattr(settings, "DLP_DETECT_MHI_NUMBER", False)
    assert found("ЕНП 5400000000044441") == [("card", "5400000000044441")]


def test_long_text_after_password_word_is_fast():
    text = "пароль от " + "а " * 30000 + "пароль для " * 5000
    started = time.perf_counter()
    detect_all(text)
    assert time.perf_counter() - started < 5
