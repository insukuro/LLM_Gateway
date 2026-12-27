"""Тесты детекторов документов / login / password / date."""

from app.detector.keyword_detectors import (
    detect_date,
    detect_driving_license,
    detect_internal_passport,
    detect_international_passport,
    detect_login,
    detect_password,
)


def test_internal_passport_positive():
    text = "паспорт серия 45 08 123456"
    f = detect_internal_passport(text)
    assert len(f) == 1
    assert f[0].type == "internal_passport"


def test_internal_passport_no_keyword():
    assert detect_internal_passport("заказ 4508123456") == []


def test_international_passport_positive():
    text = "загранпаспорт 123456789"
    assert len(detect_international_passport(text)) == 1


def test_international_passport_no_keyword():
    assert detect_international_passport("номер 123456789") == []


def test_driving_license_positive():
    text = "водительское удостоверение 77 14 123456"
    assert len(detect_driving_license(text)) >= 1


def test_login_explicit():
    text = "логин: ivan_petrov"
    f = detect_login(text)
    assert len(f) == 1
    assert f[0].value == "ivan_petrov"


def test_login_not_guessed():
    assert detect_login("пользователь ivan_petrov зашёл") == []


def test_password_explicit():
    text = "пароль: S3cret!"
    f = detect_password(text)
    assert len(f) == 1
    assert "S3cret" in f[0].value


def test_password_not_guessed():
    assert detect_password("плохой пароль у пользователя") == []


def test_date_birth_keyword():
    text = "дата рождения 12.05.1990"
    assert len(detect_date(text)) == 1


def test_date_contract_not_masked():
    assert detect_date("срок договора 01.01.2024") == []


def test_date_all_dates_mode():
    assert len(detect_date("срок 01.01.2024", all_dates=True)) == 1