"""Положительные и отрицательные тесты форматных детекторов."""
import re

import pytest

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

    assert len(findings) == 1
    assert findings[0].type == "snils"
    assert findings[0].value == "112-233-445 95"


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
def test_inn_12_requires_keyword():
    assert detect_inn("000000000184") == []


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
    findings = detect_inn("ИНН 000000000184")

    assert len(findings) == 1
    assert findings[0].type == "inn"
    assert findings[0].value == "000000000184"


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
def test_api_key_rejects_common_words():
    assert detect_api_key("task-management-system") == []
    assert detect_api_key("risk-assessment-report") == []


def test_api_key_github_pat():
    text = "token github_pat_11AAAA0_abcdefghijklmnopqrstuv"
    assert len(detect_api_key(text)) == 1


def test_vin_rejects_digits_only():
    assert detect_vin("dogovor 12345678901234567") == []


def test_vin_with_keyword():
    text = "VIN WVWZZZ3CZWE123456"
    assert len(detect_vin(text)) == 1


def test_bank_account_spaces():
    text = "счёт 40817 810 0999 1000 4312"
    findings = detect_bank_account(text)

    assert len(findings) == 1
    assert findings[0].type == "bank_account"
    assert findings[0].value == "40817 810 0999 1000 4312"


def test_bank_rs_not_in_kurs():
    assert detect_bank_account("kurs 40817810099910004312") == []


def test_ogrnip_ip_not_in_tip():
    assert detect_ogrnip("tip 304500116000002") == []


def test_snils_all_zeros():
    assert detect_snils("000-000-000 00") == []


def test_inn_all_zeros():
    assert detect_inn("0000000000") == []


def test_ip_version_without_keyword():
    assert detect_ip_address("version 1.2.3.4") == []


def test_ip_with_keyword():
    assert len(detect_ip_address("IP server 8.8.8.8")) == 1

# ----- Задача 1022: IP-адреса -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2001:db8::1", "2001:db8::1"),
        ("fe80::1", "fe80::1"),
        ("серверу 192.168.0.1", "192.168.0.1"),
        ("http://192.168.0.1:8080/", "192.168.0.1"),
        ("https://[2001:db8::1]:443/", "2001:db8::1"),
        ("::1", "::1"),
        ("IP 192.0.2.1.", "192.0.2.1"),
        (
            "2001:0db8:0000:0000:0000:0000:0000:0001",
            "2001:0db8:0000:0000:0000:0000:0000:0001",
        ),
        ("::ffff:192.0.2.1", "::ffff:192.0.2.1"),
    ],
    ids=[
        "ipv6-compressed",
        "ipv6-link-local",
        "ipv4-server-dative",
        "ipv4-url-port",
        "ipv6-url-port",
        "ipv6-loopback",
        "ipv4-sentence-end",
        "ipv6-full",
        "ipv6-mapped-ipv4",
    ],
)
def test_ip_additional_formats(text, expected):
    """Корректное обнаружение IPv4 и IPv6."""
    findings = detect_ip_address(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "ip_address"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected




@pytest.mark.parametrize(
    "text",
    [
        "12:30:45",
        "10:15:00",
        "1:2:3",
        "IP 1.2.3.4.5",
        "IP 256.0.0.1",
        "версия 1.2.3.4",
        "IP 2001:db8:::1",
        "00:11:22:33:44:55",
    ],
    ids=[
        "time-first",
        "time-second",
        "short-time",
        "five-ipv4-segments",
        "invalid-ipv4-octet",
        "software-version",
        "invalid-ipv6",
        "mac-address",
    ],
)
def test_ip_additional_negative_examples(text):
    """Исключение времени, версий ПО и некорректных адресов."""
    assert detect_ip_address(text) == []

# ----- Задача 1022: VIN -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("VIN ABC12345678901234", "ABC12345678901234"),
        ("вин: ABC12345678901234", "ABC12345678901234"),
        ("vin-код abc12345678901234", "abc12345678901234"),
        ("ABC12345678901234 (ВИН)", "ABC12345678901234"),
    ],
    ids=[
        "vin-english",
        "vin-russian",
        "vin-lowercase",
        "vin-keyword-after",
    ],
)
def test_vin_additional_formats(text, expected):
    """Корректное обнаружение VIN при наличии ключевого слова."""
    findings = detect_vin(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "vin"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == 17
    assert text[finding.start:finding.end] == expected



@pytest.mark.parametrize(
    "text",
    [
        "Коммит 3f2a9c1b7d4e5f60a",
        "Артикул ABC12345678901234",
        "Виноград ABC12345678901234",
        "VIN ABC123456789012345",
        "VIN ABC1234567890123",
        "VIN 12345678901234567",
        "VIN ABC1234567890123I",
        "VIN " + " " * 45 + "ABC12345678901234",
    ],
    ids=[
        "commit-hash",
        "article-number",
        "keyword-inside-word",
        "too-long",
        "too-short",
        "digits-only",
        "forbidden-letter",
        "keyword-too-far",
    ],
)
def test_vin_additional_negative_examples(text):
    """Исключение коммитов, артикулов и некорректных VIN."""
    assert detect_vin(text) == []



# ----- Задача 1022: API-ключи -----


@pytest.mark.parametrize(
    "token",
    [
        "sk-proj-test_user_Zx81kLmQ92",
        "pk_Demo8vQ2sL94",
        "ghp_Ab3xL9zQ7t2K",
        "github_pat_Test_Xy82Pk91",
        "xoxb-12345678-Zx81kLmQ",
        "AKIA" + "A" * 16,
    ],
    ids=[
        "openai-project",
        "public-key-prefix",
        "github-token",
        "github-pat",
        "slack-token",
        "aws-id",
    ],
)
def test_api_key_additional_formats(token):
    """Обнаружение синтетических API-ключей с разными префиксами."""
    text = f"token {token}."

    findings = detect_api_key(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "api_key"
    assert finding.value == token
    assert finding.start == text.index(token)
    assert finding.length == len(token)
    assert text[finding.start:finding.end] == token




@pytest.mark.parametrize(
    "text",
    [
        "sk-learn-pipeline-example",
        "pk_users_table_index",
        "sk-running-shoes-catalog",
        "sk-abc",
        "sk-aaaaaaaaaaaa",
        "pk_123456789012",
        "sk-a1a1a1a1a1a1",
        "mask-proj-test_user_Zx81kLmQ92",
    ],
    ids=[
        "machine-learning-pipeline",
        "database-table-index",
        "running-shoes-catalog",
        "too-short",
        "repeated-character",
        "digits-only",
        "low-entropy",
        "prefix-inside-word",
    ],
)
def test_api_key_additional_negative_examples(text):
    """Исключение обычных слов и низкоэнтропийных строк."""
    assert detect_api_key(text) == []



# ----- Задача 1022: ключевые слова в падежах -----


@pytest.mark.parametrize(
    ("detect", "kind", "text", "expected"),
    [
        (
            detect_card,
            "card",
            "картой 3530111333300000",
            "3530111333300000",
        ),
        (
            detect_bank_account,
            "bank_account",
            "номер счёта 40817810099910004312",
            "40817810099910004312",
        ),
        (
            detect_bank_account,
            "bank_account",
            "номер счета 40817810099910004312",
            "40817810099910004312",
        ),
        (
            detect_bank_account,
            "bank_account",
            "расчётный 40817810099910004312",
            "40817810099910004312",
        ),
        (
            detect_ogrnip,
            "ogrnip",
            "предпринимателя 304500116000157",
            "304500116000157",
        ),
        (
            detect_inn,
            "inn",
            "налогоплательщика 0000000018",
            "0000000018",
        ),
        (
            detect_inn,
            "inn",
            "организации 0000000018",
            "0000000018",
        ),
        (
            detect_mhi_number,
            "mhi_number",
            "медстрахования 3530111333300000",
            "3530111333300000",
        ),
        (
            detect_ip_address,
            "ip_address",
            "серверу 192.168.0.1",
            "192.168.0.1",
        ),
    ],
    ids=[
        "card-instrumental",
        "account-genitive-yo",
        "account-genitive-e",
        "settlement-account",
        "entrepreneur-genitive",
        "taxpayer-genitive",
        "organization-genitive",
        "medical-insurance-genitive",
        "server-dative",
    ],
)
def test_keyword_cases_positive(detect, kind, text, expected):
    """Обнаружение значений при склонении ключевых слов."""
    findings = detect(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == kind
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected



@pytest.mark.parametrize(
    ("detect", "text"),
    [
        (
            detect_card,
            "мировой 3530111333300000",
        ),
        (
            detect_bank_account,
            "курс 40817810099910004312",
        ),
        (
            detect_ogrnip,
            "тип 304500116000157",
        ),
        (
            detect_inn,
            "организационный 0000000018",
        ),
        (
            detect_card,
            "медстрахование 3530111333300000",
        ),
        (
            detect_mhi_number,
            "картой 3530111333300000",
        ),
    ],
    ids=[
        "mir-inside-word",
        "rs-inside-word",
        "ip-inside-word",
        "organization-adjective",
        "insurance-instead-of-card",
        "card-instead-of-insurance",
    ],
)
def test_keyword_cases_negative(detect, text):
    """Исключение совпадений внутри слов и неверных типов."""
    assert detect(text) == []


# ----- Задача 1022: производительность банковских счетов -----


def test_bank_account_long_input():
    """Обработка строки размером 64 КиБ без ложных срабатываний."""
    text = "1-" * 32768

    assert len(text.encode("utf-8")) == 65536

    findings = detect_bank_account(text)

    assert findings == []



def test_bank_account_bik_search_once(monkeypatch):
    """Поиск девятизначного номера выполняется один раз на весь текст."""
    text = "1-" * 32768
    original_search = re.search
    calls = 0

    def counted_search(pattern, string, flags=0):
        nonlocal calls

        if pattern == r"(?<!\d)\d{9}(?!\d)" and string is text:
            calls += 1

        return original_search(pattern, string, flags)

    monkeypatch.setattr(re, "search", counted_search)

    findings = detect_bank_account(text)

    assert findings == []
    assert calls == 1


# ----- Задача 1022: дополнительные отрицательные примеры ОМС -----


@pytest.mark.parametrize(
    "text",
    [
        "ОМС 0000000000000000",
        "полис 3530111333300001",
        "ОМС 353011133330000",
        "ОМС 35301113333000000",
        "заказ 3530111333300000",
    ],
    ids=[
        "mhi-all-zeros",
        "mhi-invalid-checksum",
        "mhi-too-short",
        "mhi-too-long",
        "mhi-order-without-keyword",
    ],
)
def test_mhi_additional_negative_examples(text):
    """Исключение некорректных номеров полисов ОМС."""
    assert detect_mhi_number(text) == []



# ----- Задача 1022: дополнительные отрицательные примеры счетов -----


@pytest.mark.parametrize(
    "text",
    [
        "счёт 00000000000000000000",
        "р/с 1111111111111111111",
        "счёт 111111111111111111111",
    ],
    ids=[
        "bank-all-zeros",
        "bank-19-digits",
        "bank-21-digits",
    ],
)
def test_bank_account_additional_negative_examples(text):
    """Исключение некорректных банковских счетов."""
    assert detect_bank_account(text) == []


# ----- Задача 1022: MAC-адреса -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("MAC 02:00:00:00:00:01", "02:00:00:00:00:01"),
        ("MAC 02-00-00-00-00-01", "02-00-00-00-00-01"),
    ],
    ids=[
        "mac-colon",
        "mac-hyphen",
    ],
)
def test_mac_address_additional_formats(text, expected):
    """Корректное обнаружение MAC-адресов."""
    findings = detect_mac_address(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "mac_address"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected



@pytest.mark.parametrize(
    "text",
    [
        "02:00:00:00:00:GG",
        "02:00-00:00:00:01",
        "02:00:00:00:00:1",
        "X02:00:00:00:00:01",
        "02:00:00:00:00:01Z",
    ],
    ids=[
        "mac-invalid-characters",
        "mac-mixed-separators",
        "mac-incomplete-group",
        "mac-prefix-inside-word",
        "mac-suffix-inside-word",
    ],
)
def test_mac_address_additional_negative_examples(text):
    """Исключение некорректных MAC-адресов."""
    assert detect_mac_address(text) == []


# ----- Задача 1022: MAC-адреса с точками -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("001A.2B3C.4D5E", "001A.2B3C.4D5E"),
        ("MAC 001A.2B3C.4D5E", "001A.2B3C.4D5E"),
        ("MAC: 001a.2b3c.4d5e", "001a.2b3c.4d5e"),
        ("Адрес устройства 001a.2B3c.4D5e", "001a.2B3c.4D5e"),
        ("MAC-адрес: 0200.0000.0001", "0200.0000.0001"),
        ("Устройство (001A.2B3C.4D5E)", "001A.2B3C.4D5E"),
        ("Адрес 001A.2B3C.4D5E.", "001A.2B3C.4D5E"),
        ("00:1A:2B:3C:4D:5E", "00:1A:2B:3C:4D:5E"),
        ("00-1A-2B-3C-4D-5E", "00-1A-2B-3C-4D-5E"),
    ],
    ids=[
        "dotted-standard",
        "dotted-with-keyword",
        "dotted-lowercase",
        "dotted-mixed-case",
        "dotted-numeric",
        "dotted-parentheses",
        "dotted-sentence-end",
        "colon-regression",
        "hyphen-regression",
    ],
)
def test_mac_address_dotted_formats(text, expected):
    findings = detect_mac_address(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "mac_address"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected


@pytest.mark.parametrize(
    "text",
    [
        "192.168.1.1",
        "IP 10.0.0.1",
        "127.0.0.1",
        "001A.2B3C.4D5E.1234",
        "1234.001A.2B3C.4D5E",
        "001A.2B3C",
        "001A.2B3C.4D5",
        "001A.2B3C.4D5EE",
        "001.2B3C.4D5E",
        "001A.2B3.4D5E",
        "001A.2B3CC.4D5E",
        "001A.2B3C.4D5G",
        "001A.2B3C-4D5E",
        "001A:2B3C.4D5E",
        "X001A.2B3C.4D5E",
        "001A.2B3C.4D5EZ",
        "00.1A.2B.3C.4D.5E",
        "001A2B3C4D5E",
    ],
    ids=[
        "ipv4-address",
        "ipv4-with-keyword",
        "ipv4-localhost",
        "extra-group-end",
        "extra-group-start",
        "missing-group",
        "short-last-group",
        "long-last-group",
        "short-first-group",
        "short-middle-group",
        "long-middle-group",
        "invalid-hex-character",
        "mixed-dot-hyphen",
        "mixed-colon-dot",
        "prefix-inside-word",
        "suffix-inside-word",
        "six-dotted-groups",
        "missing-separators",
    ],
)
def test_mac_address_dotted_negative_examples(text):
    assert detect_mac_address(text) == []


def test_mac_address_multiple_formats():
    text = (
        "Первый 00:1A:2B:3C:4D:5E, "
        "второй 00-1A-2B-3C-4D-5E, "
        "третий 001A.2B3C.4D5E"
    )

    findings = detect_mac_address(text)

    assert len(findings) == 3
    assert [finding.value for finding in findings] == [
        "00:1A:2B:3C:4D:5E",
        "00-1A-2B-3C-4D-5E",
        "001A.2B3C.4D5E",
    ]