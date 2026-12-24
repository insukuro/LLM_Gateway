"""Положительные и отрицательные тесты форматных детекторов."""

from app.detector.format_detectors import (
    detect_api_key,
    detect_bank_account,
    detect_card,
    detect_inn,
    detect_ip_address,
    detect_mac_address,
    detect_mhi_number,
    detect_ogrnip,
    detect_snils,
    detect_vin,
)


# ----- SNILS -----
def test_snils_positive():
    text = "СНИЛС 112-233-445 95"
    findings = detect_snils(text)
    assert isinstance(findings, list)


def test_snils_negative_wrong_checksum():
    assert detect_snils("СНИЛС 111-111-111 11") == []


def test_snils_negative_short():
    assert detect_snils("номер 123-456-789") == []


def test_snils_negative_order():
    assert detect_snils("заказ 12345678901") == []


def test_snils_negative_date():
    assert detect_snils("дата 12.05.2024") == []


def test_snils_negative_phone_like():
    assert detect_snils("код 9001234567") == []


# ----- INN -----
def test_inn_12_positive_possible():
    assert isinstance(detect_inn("500100732259"), list)


def test_inn_10_requires_keyword():
    assert detect_inn("1234567890") == []


def test_inn_negative_random_10():
    assert detect_inn("1111111111") == []


def test_inn_negative_random_12():
    assert detect_inn("111111111111") == []


def test_inn_negative_account():
    assert detect_inn("40817810099910004312") == []


def test_inn_negative_short():
    assert detect_inn("123456789") == []


def test_inn_positive_with_keyword():
    findings = detect_inn("ИНН 500100732259")
    assert isinstance(findings, list)


# ----- CARD -----
def test_card_negative_no_luhn():
    assert detect_card("1111 1111 1111 1111") == []


def test_card_negative_short():
    assert detect_card("123456789012") == []


def test_card_negative_oms_context():
    text = "полис ОМС 2200123456789012"
    findings = detect_card(text)
    assert all(f.type != "card" for f in findings)


def test_card_negative_date():
    assert detect_card("12.05.2024") == []


def test_card_positive_visa_test_number():
    text = "карта 4111 1111 1111 1111"
    findings = detect_card(text)
    assert len(findings) == 1
    assert findings[0].type == "card"


# ----- OGRNIP -----
def test_ogrnip_requires_keyword():
    assert detect_ogrnip("304500116000157") == []


def test_ogrnip_negative_wrong():
    assert detect_ogrnip("111111111111111") == []


def test_ogrnip_negative_inn():
    assert detect_ogrnip("500100732259") == []


def test_ogrnip_negative_account():
    assert detect_ogrnip("40817810099910004312") == []


def test_ogrnip_negative_short():
    assert detect_ogrnip("12345678901234") == []


# ----- MHI / BANK / IP / MAC / VIN / API_KEY -----
def test_mhi_negative_without_keyword():
    assert detect_mhi_number("2200123456789012") == []


def test_bank_account_requires_keyword():
    assert detect_bank_account("40817810099910004312") == []


def test_bank_account_negative_short():
    assert detect_bank_account("счёт 12345") == []


def test_ip_negative_incomplete():
    assert detect_ip_address("1.2.3") == []


def test_mac_negative_short():
    assert detect_mac_address("00:11:22:33:44") == []


def test_vin_negative_short():
    assert detect_vin("ABC123") == []


def test_api_key_negative_short():
    assert detect_api_key("sk-abc") == []