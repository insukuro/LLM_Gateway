"""Тесты детекторов документов / login / password / date."""
import pytest

from app.core.config import Settings, settings
from app.detector.engine import detect_all
from app.detector.keyword_detectors import (
    detect_birth_certificate,
    detect_date,
    detect_driving_license,
    detect_employment_book,
    detect_internal_passport,
    detect_international_passport,
    detect_login,
    detect_military_id,
    detect_mtpl,
    detect_password,
    detect_vehicle_pts,
    detect_vehicle_sts,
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



# ----- Задача 1023: пароли -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("пароль: Qwe,rty;12", "Qwe,rty;12"),
        ('Пароль: "Qwerty 123"', "Qwerty 123"),
        ("пароль: 'Test 123'", "Test 123"),
        ("пароль: «Test 123»", "Test 123"),
        ("пароль: Test+12.3!", "Test+12.3!"),
        ("логин: ivan, пароль: Qwerty12!", "Qwerty12!"),
        ("login=ivan;password=abc", "abc"),
        ("пароль: 12, осталось 12 дней", "12"),
        ("password=Demo_123!", "Demo_123!"),
        ("pwd: Test@123", "Test@123"),
    ],
    ids=[
        "comma-semicolon",
        "double-quotes",
        "single-quotes",
        "russian-quotes",
        "special-characters",
        "login-password-russian",
        "login-password-english",
        "numeric-password",
        "password-equals",
        "pwd-short",
    ],
)
def test_password_additional_formats(text, expected):
    """Пароль должен обнаруживаться полностью."""
    findings = detect_password(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "password"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected




@pytest.mark.parametrize(
    "text",
    [
        "Пароль: не помню",
        "Пользователь забыл пароль",
        "Необходимо сменить пароль",
        "Пароль:",
        "password=",
        "mypassword=abc123",
        "Введите пароль для входа",
    ],
    ids=[
        "forgot-password",
        "password-in-sentence",
        "change-password",
        "empty-password",
        "empty-english-password",
        "part-of-another-word",
        "password-instruction",
    ],
)
def test_password_negative_examples(text):
    """Отсутствие ложных срабатываний детектора паролей."""
    assert detect_password(text) == []




# ----- Задача 1023: логины -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("логин: ivan", "ivan"),
        ("login=ivan", "ivan"),
        ("username: test_user", "test_user"),
        ("user name: demo123", "demo123"),
        ("логин: ivan.petrov", "ivan.petrov"),
        ("LOGIN: test-user", "test-user"),
        ("логин: пользователь123", "пользователь123"),
        ("логин: ivan, пароль: Qwerty12!", "ivan"),
        ("login=ivan;password=abc", "ivan"),
        ("login: demo+123", "demo+123"),
    ],
    ids=[
        "russian-login",
        "english-login",
        "username",
        "user-name",
        "login-with-dot",
        "login-with-dash",
        "cyrillic-login",
        "login-and-password-russian",
        "login-and-password-english",
        "login-with-plus",
    ],
)
def test_login_additional_formats(text, expected):
    """Корректное обнаружение явно указанных логинов."""
    findings = detect_login(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "login"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected




@pytest.mark.parametrize(
    "text",
    [
        "User: привет",
        "Login: https://example.invalid",
        "логин: какой?",
        "Логин: пароль:",
        "Введите логин",
        "Пользователь забыл логин",
        "login:",
        "username=",
        "mylogin=ivan",
        "логин: ---",
        "User: Hello",
        "Login: http://example.invalid",
    ],
    ids=[
        "chat-user-russian",
        "https-url",
        "question",
        "password-instead-of-login",
        "login-instruction",
        "forgot-login",
        "empty-login",
        "empty-username",
        "part-of-another-word",
        "only-punctuation",
        "chat-user-english",
        "http-url",
    ],
)
def test_login_negative_examples(text):
    """Отсутствие ложных срабатываний детектора логинов."""
    assert detect_login(text) == []



@pytest.mark.parametrize(
    ("text", "expected_login", "expected_password"),
    [
        (
            "логин: ivan, пароль: Qwe,rty;12",
            "ivan",
            "Qwe,rty;12",
        ),
        (
            "login=ivan;password=abc",
            "ivan",
            "abc",
        ),
    ],
    ids=[
        "russian-credentials",
        "english-credentials",
    ],
)
def test_login_and_password_separation(
    text,
    expected_login,
    expected_password,
):
    """Логин и пароль должны определяться как отдельные значения."""
    logins = detect_login(text)
    passwords = detect_password(text)

    assert len(logins) == 1
    assert len(passwords) == 1

    assert logins[0].value == expected_login
    assert passwords[0].value == expected_password

    assert logins[0].type == "login"
    assert passwords[0].type == "password"

    assert logins[0].end <= passwords[0].start



# ----- Задача 1023: внутренний паспорт -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("паспорт серия 4510 номер 123456", "4510 номер 123456"),
        ("паспорт 45 10 № 123456", "45 10 № 123456"),
        ("паспорт 4510-123456", "4510-123456"),
        ("паспорт РФ 4510 123456", "4510 123456"),
        ("паспорт 4510123456", "4510123456"),
        ("паспорт 45 10 123456", "45 10 123456"),
        ("ПАСПОРТ 4510 № 123456", "4510 № 123456"),
    ],
    ids=[
        "series-and-number",
        "split-series-number-sign",
        "hyphen",
        "passport-rf",
        "continuous",
        "split-series",
        "uppercase",
    ],
)
def test_internal_passport_additional_formats(text, expected):
    findings = detect_internal_passport(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "internal_passport"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected


@pytest.mark.parametrize(
    "text",
    [
        "Заказ 1234567890 выдан",
        "Серия товара 1234567890",
        "Подразделение 1234567890",
        "паспорт изделия 1234567890",
        "ОСАГО серия ХХХ № 0123456789",
        "Артикул 4510123456",
        "Технический паспорт 4510123456",
        "паспорт оборудования 4510123456",
        "паспорт 123456789",
        "паспорт 12345678901",
        "загранпаспорт 4510123456",
        "паспорт ТС 4510123456",
    ],
    ids=[
        "order-issued",
        "product-series",
        "department",
        "product-passport",
        "mtpl",
        "article",
        "technical-passport",
        "equipment-passport",
        "too-short",
        "too-long",
        "international-passport",
        "vehicle-passport",
    ],
)
def test_internal_passport_negative_examples(text):
    assert detect_internal_passport(text) == []




# ----- Задача 1023: заграничный паспорт -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("загранпаспорт 71 1234567", "71 1234567"),
        ("загранпаспорт 71 № 1234567", "71 № 1234567"),
        ("загранпаспорт 711234567", "711234567"),
        ("заграничный паспорт 71 1234567", "71 1234567"),
        ("загранпаспорт 71-1234567", "71-1234567"),
        ("ЗАГРАНПАСПОРТ 71 номер 1234567", "71 номер 1234567"),
    ],
    ids=[
        "split-series",
        "number-sign",
        "continuous",
        "full-keyword",
        "hyphen",
        "uppercase",
    ],
)
def test_international_passport_additional_formats(text, expected):
    findings = detect_international_passport(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "international_passport"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected


@pytest.mark.parametrize(
    "text",
    [
        "заграничная поставка 123456789",
        "Заказ 711234567",
        "Артикул 711234567",
        "паспорт 711234567",
        "номер договора 71 1234567",
        "загранпаспорт 12345678",
        "загранпаспорт 1234567890",
        "Серия товара 71 1234567",
        "заграничная поездка 711234567",
        "код подразделения 711234567",
    ],
    ids=[
        "foreign-delivery",
        "order",
        "article",
        "internal-passport",
        "contract",
        "too-short",
        "too-long",
        "product-series",
        "foreign-trip",
        "department-code",
    ],
)
def test_international_passport_negative_examples(text):
    assert detect_international_passport(text) == []




# ----- Задача 1023: водительские удостоверения -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("в/у 9900 123456", "9900 123456"),
        ("ВУ 99 00 123456", "99 00 123456"),
        ("ВУ 9900123456", "9900123456"),
        ("водительское удостоверение 9900 123456", "9900 123456"),
        ("водительские права 99 00 123456", "99 00 123456"),
        ("номер водительского удостоверения 9900123456", "9900123456"),
        ("ВУ 9900-123456", "9900-123456"),
        ("в/у 9900 № 123456", "9900 № 123456"),
        ("ВУ 9900 номер 123456", "9900 номер 123456"),
        ("водительских прав 9900 123456", "9900 123456"),
    ],
    ids=[
        "short-slash",
        "short-uppercase",
        "continuous",
        "full-keyword",
        "driving-rights",
        "genitive",
        "hyphen",
        "number-sign",
        "number-word",
        "rights-genitive",
    ],
)
def test_driving_license_additional_formats(text, expected):
    """Корректное обнаружение водительских удостоверений."""
    findings = detect_driving_license(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "driving_license"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected




@pytest.mark.parametrize(
    "text",
    [
        "авторские права, договор 9900123456",
        "удостоверение сотрудника 9900123456",
        "Заказ 9900123456",
        "Артикул 9900123456",
        "Права доступа 9900123456",
        "Пенсионное удостоверение 9900123456",
        "Служебное удостоверение 9900123456",
        "Номер договора 9900 123456",
        "ВУ 123456789",
        "ВУ 12345678901",
        "ВУЗ 9900123456",
        "паспорт 9900 123456",
    ],
    ids=[
        "copyright",
        "employee-id",
        "order",
        "article",
        "access-rights",
        "pension-certificate",
        "service-certificate",
        "contract",
        "too-short",
        "too-long",
        "part-of-word",
        "internal-passport",
    ],
)
def test_driving_license_negative_examples(text):
    """Отсутствие ложных срабатываний на другие документы."""
    assert detect_driving_license(text) == []




# ----- Задача 1023: даты рождения -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("дата рождения 1990-02-01", "1990-02-01"),
        ("родилась 1 февраля 1990 года", "1 февраля 1990 года"),
        ("родился 1 февраля 1990", "1 февраля 1990"),
        ("дата рождения 01.02.1990", "01.02.1990"),
        ("дата рождения 1.2.1990", "1.2.1990"),
        ("дата рождения 01-02-1990", "01-02-1990"),
        ("дата рождения 01/02/1990", "01/02/1990"),
        ("д.р. 15.03.1995", "15.03.1995"),
        ("д. р. 15.03.1995", "15.03.1995"),
        ("рождён 12 мая 2000 года", "12 мая 2000 года"),
        ("рождена 25 декабря 1998", "25 декабря 1998"),
        ("DOB: 1990-02-01", "1990-02-01"),
        ("Дата рождения: 29.02.2000", "29.02.2000"),
        ("Укажите дату рождения 12.06.1995", "12.06.1995"),
        ("ДАТА РОЖДЕНИЯ 1 ЯНВАРЯ 1990", "1 ЯНВАРЯ 1990"),
    ],
    ids=[
        "iso-format",
        "text-month-with-year-word",
        "text-month",
        "dots",
        "short-date",
        "hyphens",
        "slashes",
        "short-keyword",
        "short-keyword-spaces",
        "born-male",
        "born-female",
        "english-dob",
        "leap-year",
        "accusative",
        "uppercase",
    ],
)
def test_date_birth_additional_formats(text, expected):
    """Корректное обнаружение дат рождения."""
    findings = detect_date(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "date"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected




@pytest.mark.parametrize(
    "text",
    [
        "Проект родился 01.02.2024",
        "Компания родилась 01.02.2024",
        "Идея родилась 15 марта 2020 года",
        "Срок договора 01.02.2024",
        "Дата поставки 1990-02-01",
        "Дата заказа 12.05.2024",
        "Встреча 1 февраля 1990 года",
        "01.02.1990",
        "дата рождения 31.02.1990",
        "дата рождения 29.02.2023",
        "дата рождения 31.04.2000",
        "дата рождения 1990-13-01",
        "дата рождения 00.12.1990",
        "родился 32 января 1990 года",
        "дата рождения 1990-02-30",
    ],
    ids=[
        "project",
        "company",
        "idea",
        "contract",
        "delivery",
        "order",
        "meeting",
        "without-keyword",
        "invalid-february",
        "invalid-leap-year",
        "invalid-april",
        "invalid-month",
        "zero-day",
        "invalid-text-day",
        "invalid-iso-date",
    ],
)
def test_date_birth_negative_examples(text):
    """Исключение обычных и несуществующих дат."""
    assert detect_date(text) == []



@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Срок договора 01.02.2024", "01.02.2024"),
        ("Дата поставки 2024-02-01", "2024-02-01"),
        ("Встреча 1 февраля 2024 года", "1 февраля 2024 года"),
        ("Проект родился 01.02.2024", "01.02.2024"),
    ],
    ids=[
        "contract",
        "iso-date",
        "text-date",
        "project-date",
    ],
)
def test_date_all_dates_additional_formats(text, expected):
    """В режиме всех дат ключевые слова не обязательны."""
    findings = detect_date(text, all_dates=True)

    assert len(findings) == 1
    assert findings[0].type == "date"
    assert findings[0].value == expected


def test_date_all_dates_rejects_invalid_date():
    """Некорректная дата отклоняется даже в режиме всех дат."""
    assert detect_date("31.02.2024", all_dates=True) == []




# ----- Задача 1023: документы второй очереди -----


@pytest.mark.parametrize(
    ("detect", "kind", "prefix", "value"),
    [
        # Свидетельство о рождении
        (
            detect_birth_certificate,
            "birth_certificate",
            "свидетельство о рождении ",
            "IV-АБ № 123456",
        ),
        (
            detect_birth_certificate,
            "birth_certificate",
            "номер свидетельства о рождении ",
            "II-ВГ 654321",
        ),

        # Военный билет
        (
            detect_military_id,
            "military_id",
            "военный билет ",
            "АБ 1234567",
        ),
        (
            detect_military_id,
            "military_id",
            "номер военного билета ",
            "ВГ № 7654321",
        ),

        # СТС
        (
            detect_vehicle_sts,
            "vehicle_sts",
            "СТС ",
            "99 12 123456",
        ),
        (
            detect_vehicle_sts,
            "vehicle_sts",
            "стс ",
            "99 АБ № 654321",
        ),

        # ПТС
        (
            detect_vehicle_pts,
            "vehicle_pts",
            "ПТС ",
            "78 УТ № 123456",
        ),
        (
            detect_vehicle_pts,
            "vehicle_pts",
            "паспорт ТС ",
            "78 УТ 654321",
        ),

        # ОСАГО
        (
            detect_mtpl,
            "mtpl",
            "ОСАГО серия ",
            "ХХХ № 0123456789",
        ),
        (
            detect_mtpl,
            "mtpl",
            "полис ОСАГО ",
            "ХХХ 9876543210",
        ),

        # Трудовая книжка
        (
            detect_employment_book,
            "employment_book",
            "трудовая книжка ",
            "ТК-IV 1234567",
        ),
        (
            detect_employment_book,
            "employment_book",
            "ТК № ",
            "1234567",
        ),
        (
            detect_employment_book,
            "employment_book",
            "трудовой книжки ",
            "ТК-IV № 7654321",
        ),
    ],
    ids=[
        "birth-certificate-number-sign",
        "birth-certificate-genitive",
        "military-id",
        "military-id-number-sign",
        "sts-numeric-series",
        "sts-letter-series",
        "pts-number-sign",
        "pts-full-keyword",
        "mtpl-number-sign",
        "mtpl-without-number-sign",
        "employment-book-roman",
        "employment-book-short",
        "employment-book-number-sign",
    ],
)
def test_queue2_positive(detect, kind, prefix, value):
    """Положительные примеры документов второй очереди."""
    text = prefix + value

    findings = detect(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == kind
    assert finding.value == value
    assert finding.start == len(prefix)
    assert finding.end == len(text)
    assert text[finding.start:finding.end] == value

    # Документы второй очереди не должны определяться как паспорт РФ.
    assert detect_internal_passport(text) == []




@pytest.mark.parametrize(
    ("detect", "text"),
    [
        # Свидетельство о рождении
        (detect_birth_certificate, "Заказ IV-АБ № 123456"),
        (detect_birth_certificate, "Актовая запись 123456"),
        (detect_birth_certificate, "Свидетельство о браке IV-АБ 123456"),
        (detect_birth_certificate, "Свидетельство о рождении 12345"),
        (detect_birth_certificate, "Свидетельство о рождении IV-АБ 1234567"),

        # Военный билет
        (detect_military_id, "Билет АБ 1234567"),
        (detect_military_id, "Артикул АБ 1234567"),
        (detect_military_id, "Военный билет 1234567"),
        (detect_military_id, "Военник АБ 12345"),
        (detect_military_id, "Военный билет АБ 12345678"),

        # СТС
        (detect_vehicle_sts, "Заказ 99 12 123456"),
        (detect_vehicle_sts, "ПТС 78 УТ № 123456"),
        (detect_vehicle_sts, "Свидетельство о регистрации фирмы 99 12 123456"),
        (detect_vehicle_sts, "СТС 99 12 12345"),
        (detect_vehicle_sts, "СТС 99 12 1234567"),

        # ПТС
        (detect_vehicle_pts, "Артикул 78 УТ № 123456"),
        (detect_vehicle_pts, "СТС 78 УТ 123456"),
        (detect_vehicle_pts, "ПТС 78 12 123456"),
        (detect_vehicle_pts, "ПТС 78 УТ 12345"),
        (detect_vehicle_pts, "ПТС 78 УТ 1234567"),

        # ОСАГО
        (detect_mtpl, "Серия ХХХ № 0123456789"),
        (detect_mtpl, "Страховой полис ХХХ 0123456789"),
        (detect_mtpl, "ОСАГО ХХ 0123456789"),
        (detect_mtpl, "ОСАГО ХХХ 012345678"),
        (detect_mtpl, "ОСАГО ХХХ 01234567890"),

        # Трудовая книжка
        (detect_employment_book, "Заказ ТК-IV 1234567"),
        (detect_employment_book, "Трудовая деятельность 1234567"),
        (detect_employment_book, "Книжка ТК-IV 1234567"),
        (detect_employment_book, "ТК № 12345"),
        (detect_employment_book, "ТК № 12345678"),
    ],
    ids=[
        "birth-order",
        "birth-registration-record",
        "birth-marriage",
        "birth-too-short",
        "birth-too-long",
        "military-ticket",
        "military-article",
        "military-without-series",
        "military-too-short",
        "military-too-long",
        "sts-order",
        "sts-instead-of-pts",
        "sts-company-registration",
        "sts-too-short",
        "sts-too-long",
        "pts-article",
        "pts-instead-of-sts",
        "pts-invalid-series",
        "pts-too-short",
        "pts-too-long",
        "mtpl-without-keyword",
        "mtpl-other-insurance",
        "mtpl-invalid-series",
        "mtpl-too-short",
        "mtpl-too-long",
        "employment-order",
        "employment-activity",
        "employment-other-book",
        "employment-too-short",
        "employment-too-long",
    ],
)
def test_queue2_negative(detect, text):
    """Отрицательные примеры документов второй очереди."""
    assert detect(text) == []




# ----- Задача 1023: проверка настроек конфигурации -----


@pytest.mark.parametrize(
    ("kind", "detect", "old_keyword", "value"),
    [
        (
            "internal_passport",
            detect_internal_passport,
            "паспорт",
            "4510 123456",
        ),
        (
            "international_passport",
            detect_international_passport,
            "загранпаспорт",
            "71 1234567",
        ),
        (
            "driving_license",
            detect_driving_license,
            "ВУ",
            "9900 123456",
        ),
        (
            "login",
            detect_login,
            "логин",
            "demo_user",
        ),
        (
            "password",
            detect_password,
            "пароль",
            "Qwe,rty;12",
        ),
        (
            "date_birth",
            detect_date,
            "дата рождения",
            "1990-02-01",
        ),
        (
            "birth_certificate",
            detect_birth_certificate,
            "свидетельство о рождении",
            "IV-АБ № 123456",
        ),
        (
            "military_id",
            detect_military_id,
            "военный билет",
            "АБ 1234567",
        ),
        (
            "vehicle_sts",
            detect_vehicle_sts,
            "СТС",
            "99 12 123456",
        ),
        (
            "vehicle_pts",
            detect_vehicle_pts,
            "ПТС",
            "78 УТ № 123456",
        ),
        (
            "mtpl",
            detect_mtpl,
            "ОСАГО",
            "ХХХ № 0123456789",
        ),
        (
            "employment_book",
            detect_employment_book,
            "трудовая книжка",
            "ТК-IV 1234567",
        ),
    ],
    ids=[
        "internal-passport",
        "international-passport",
        "driving-license",
        "login",
        "password",
        "date-birth",
        "birth-certificate",
        "military-id",
        "vehicle-sts",
        "vehicle-pts",
        "mtpl",
        "employment-book",
    ],
)
def test_config_custom_keywords(
    monkeypatch,
    kind,
    detect,
    old_keyword,
    value,
):
    """Детектор должен использовать ключевые слова из конфигурации."""
    monkeypatch.setitem(
        settings.DLP_KEYWORDS,
        kind,
        ("метка",),
    )

    # Новое ключевое слово должно работать.
    findings = detect(f"метка: {value}")

    assert len(findings) == 1
    assert findings[0].value == value

    # Старое ключевое слово больше не должно работать.
    assert detect(f"{old_keyword}: {value}") == []




@pytest.mark.parametrize(
    ("detect", "prefix", "value"),
    [
        (
            detect_internal_passport,
            "паспорт: ",
            "4510 123456",
        ),
        (
            detect_date,
            "дата рождения: ",
            "1990-02-01",
        ),
        (
            detect_military_id,
            "военный билет: ",
            "АБ 1234567",
        ),
    ],
    ids=[
        "passport-window",
        "date-window",
        "military-window",
    ],
)
def test_config_keyword_window(monkeypatch, detect, prefix, value):
    """Размер окна поиска должен определяться конфигурацией."""
    text = prefix + value

    # Окно слишком маленькое для полного ключевого слова.
    monkeypatch.setattr(
        settings,
        "DLP_KEYWORD_WINDOW",
        len(prefix) - 1,
    )

    assert detect(text) == []

    # Увеличиваем окно до необходимого размера.
    monkeypatch.setattr(
        settings,
        "DLP_KEYWORD_WINDOW",
        len(prefix),
    )

    findings = detect(text)

    assert len(findings) == 1
    assert findings[0].value == value




def test_config_military_id_toggle(monkeypatch):
    """Включение и выключение детектора военного билета."""
    text = "военный билет АБ 1234567"

    # Детектор выключен.
    monkeypatch.setattr(
        settings,
        "DLP_DETECT_MILITARY_ID",
        False,
    )

    findings = detect_all(text)

    assert not any(f.type == "military_id" for f in findings)

    # Включаем детектор через настройки.
    monkeypatch.setattr(
        settings,
        "DLP_DETECT_MILITARY_ID",
        True,
    )

    findings = detect_all(text)

    military = [f for f in findings if f.type == "military_id"]

    assert len(military) == 1
    assert military[0].value == "АБ 1234567"




def test_config_all_dates_toggle(monkeypatch):
    """Переключение между датами рождения и всеми датами."""
    text = "срок договора 01.02.2024"

    monkeypatch.setattr(settings, "DLP_DETECT_DATE", True)

    # Только даты рождения.
    monkeypatch.setattr(settings, "DLP_DATE_ALL_DATES", False)

    findings = detect_all(text)

    assert not any(f.type == "date" for f in findings)

    # Все корректные даты.
    monkeypatch.setattr(settings, "DLP_DATE_ALL_DATES", True)

    findings = detect_all(text)

    dates = [f for f in findings if f.type == "date"]

    assert len(dates) == 1
    assert dates[0].value == "01.02.2024"




# ----- Проверка частичного переопределения конфигурации -----


def test_config_partial_keywords_override(monkeypatch):
    """Изменение одного словаря не должно удалять остальные."""
    monkeypatch.setenv(
        "DLP_KEYWORDS",
        '{"login": ["alias"]}',
    )

    config = Settings()

    assert config.DLP_KEYWORDS["login"] == ("alias",)
    assert "password" in config.DLP_KEYWORDS
    assert "internal_passport" in config.DLP_KEYWORDS
    assert "military_id" in config.DLP_KEYWORDS
    assert len(config.DLP_KEYWORDS) == 12


def test_config_multiple_keywords_override(monkeypatch):
    """Одновременное изменение нескольких словарей."""
    monkeypatch.setenv(
        "DLP_KEYWORDS",
        '{"login": ["alias"], "password": ["secret"]}',
    )

    config = Settings()

    assert config.DLP_KEYWORDS["login"] == ("alias",)
    assert config.DLP_KEYWORDS["password"] == ("secret",)
    assert "date_birth" in config.DLP_KEYWORDS
    assert "vehicle_sts" in config.DLP_KEYWORDS
    assert len(config.DLP_KEYWORDS) == 12


def test_config_window_from_environment(monkeypatch):
    """Размер окна должен загружаться из переменной окружения."""
    monkeypatch.setenv("DLP_KEYWORD_WINDOW", "25")

    config = Settings()

    assert config.DLP_KEYWORD_WINDOW == 25




def test_birth_date_does_not_capture_contract_date():
    """Дата договора рядом с датой рождения не маскируется."""
    text = "дата рождения 01.01.1990, договор 02.03.2024"

    findings = detect_date(text)

    assert len(findings) == 1
    assert findings[0].value == "01.01.1990"


def test_employment_book_rejects_order_number():
    """Номер заказа не должен определяться как трудовая книжка."""
    text = "трудовая книжка, заказ 1234567"

    assert detect_employment_book(text) == []


# ----- Задача 1023: падежи внутреннего паспорта -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("паспорт 4510 123456", "4510 123456"),
        ("копия паспорта 4510 123456", "4510 123456"),
        ("номер паспорта 4510 123456", "4510 123456"),
        ("данные паспорта: 45 10 123456", "45 10 123456"),
        ("по паспорту 4510 123456", "4510 123456"),
        ("с паспортом 4510 123456", "4510 123456"),
        ("в паспорте 4510 123456", "4510 123456"),
        ("КОПИЯ ПАСПОРТА 4510 123456", "4510 123456"),
    ],
    ids=[
        "nominative",
        "genitive-copy",
        "genitive-number",
        "genitive-data",
        "dative",
        "instrumental",
        "prepositional",
        "uppercase-genitive",
    ],
)
def test_internal_passport_cases(text, expected):
    findings = detect_internal_passport(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "internal_passport"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected


# ----- Задача 1023: падежи загранпаспорта -----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("загранпаспорт 71 1234567", "71 1234567"),
        ("загранпаспорта 71 1234567", "71 1234567"),
        ("по загранпаспорту 71 1234567", "71 1234567"),
        ("с загранпаспортом 71 1234567", "71 1234567"),
        ("в загранпаспорте 71 1234567", "71 1234567"),
        ("копия заграничного паспорта 71 1234567", "71 1234567"),
        ("по заграничному паспорту 71 1234567", "71 1234567"),
        ("с заграничным паспортом 71 1234567", "71 1234567"),
        ("в заграничном паспорте 71 1234567", "71 1234567"),
        ("ЗАГРАНПАСПОРТА 71 1234567", "71 1234567"),
    ],
    ids=[
        "nominative",
        "genitive",
        "dative",
        "instrumental",
        "prepositional",
        "full-genitive",
        "full-dative",
        "full-instrumental",
        "full-prepositional",
        "uppercase-genitive",
    ],
)
def test_international_passport_cases(text, expected):
    findings = detect_international_passport(text)

    assert len(findings) == 1

    finding = findings[0]

    assert finding.type == "international_passport"
    assert finding.value == expected
    assert finding.start == text.index(expected)
    assert finding.length == len(expected)
    assert text[finding.start:finding.end] == expected


# ----- Задача 1023: исключение ложных срабатываний -----


@pytest.mark.parametrize(
    "text",
    [
        "паспортный стол 4510 123456",
        "паспорт изделия 4510 123456",
        "паспорт оборудования 4510 123456",
        "копия паспорта изделия 4510 123456",
        "номер паспорта оборудования 4510 123456",
        "по паспорту изделия 4510 123456",
        "с паспортом оборудования 4510 123456",
        "в паспорте изделия 4510 123456",
        "копия технического паспорта 4510 123456",
        "по техническому паспорту 4510 123456",
        "номер паспорта товара 4510 123456",
        "копия заграничного паспорта 4510 123456",
        "паспортные данные товара 4510 123456",
        "паспортизация оборудования 4510 123456",
    ],
    ids=[
        "passport-office",
        "product-passport",
        "equipment-passport",
        "product-genitive",
        "equipment-genitive",
        "product-dative",
        "equipment-instrumental",
        "product-prepositional",
        "technical-genitive",
        "technical-dative",
        "goods-genitive",
        "foreign-wrong-format",
        "passport-adjective",
        "passportization",
    ],
)
def test_passport_cases_negative(text):
    assert detect_internal_passport(text) == []
    assert detect_international_passport(text) == []