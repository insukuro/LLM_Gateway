"""
Детекторы типов с проверяемым форматом.
Правки к 29.12: границы слов, nbsp/тире, IPv6, api_key, vin, card vs OMS.
"""

from __future__ import annotations

import ipaddress
import math
import re
from collections import Counter

from app.core.config import settings
from app.detector.checksums import inn_ok, luhn_ok, ogrnip_ok, snils_ok
from app.detector.models import Finding

CARD_PREFIXES = (
    "4", "5", "2",
    "2200", "2201", "2202", "2203", "2204",
)

# Банковские карты и платёжные системы.
CARD_KEYWORDS = (
    "карта",
    "карты",
    "карте",
    "карту",
    "картой",
    "картою",
    "card",
    "visa",
    "mastercard",
    "мир",
    "оплата",
    "оплаты",
    "оплате",
    "оплату",
)


# Полисы обязательного медицинского страхования.
OMS_KEYWORDS = (
    "полис",
    "полиса",
    "полису",
    "полисом",
    "полисе",
    "омс",
    "енп",
    "медстрах",
    "медстрахование",
    "медстрахования",
    "медстрахованию",
)

# Полное название длиннее обычного окна поиска, поэтому окно для него увеличено.
OMS_PHRASES = (
    "обязательное медицинское страхование",
    "обязательного медицинского страхования",
    "обязательному медицинскому страхованию",
)
OMS_PHRASE_WINDOW = 60

# Слова, которые однозначно указывают на номер ОМС, а не на карту.
OMS_EXACT_KEYWORDS = ("омс", "енп", *OMS_PHRASES)


# Идентификационный номер налогоплательщика.
INN_KEYWORDS = (
    "инн",
    "inn",
    "налогоплательщик",
    "налогоплательщика",
    "налогоплательщику",
    "налогоплательщиком",
    "налогоплательщике",
    "организация",
    "организации",
    "организацию",
    "организацией",
)


# Регистрационный номер индивидуального предпринимателя.
OGRNIP_KEYWORDS = (
    "огрнип",
    "огрнипа",
    "огрнипу",
    "огрнипом",
    "огрнипе",
    "ogrnip",
    "предприниматель",
    "предпринимателя",
    "предпринимателю",
    "предпринимателем",
    "предпринимателе",
)


SNILS_KEYWORDS = ("снилс", "снилса", "снилсу", "снилсом", "снилсе", "snils")


# Банковские и расчётные счета.
BANK_KEYWORDS = (
    "счёт",
    "счет",
    "счёта",
    "счета",
    "счёту",
    "счету",
    "счётом",
    "счетом",
    "счёте",
    "счете",
    "р/с",
    "расчетный",
    "расчётный",
    "расчетного",
    "расчётного",
    "расчетному",
    "расчётному",
    "расчетным",
    "расчётным",
    "расчетном",
    "расчётном",
    "account",
    "бик",
)
IP_KEYWORDS = (
    "ip",
    "ipv4",
    "ipv6",
    "сервер",
    "сервера",
    "серверу",
    "сервером",
    "сервере",
    "хост",
    "хоста",
    "хосту",
    "хосте",
    "host",
    "address",
    "адрес",
    "адреса",
    "адресу",
    "адресом",
    "адресе",
)
MAC_KEYWORDS = ("mac", "мак-адрес")
VIN_KEYWORDS = ("vin", "вин")

# пробелы и тире, включая неразрывные и длинные
_SEP = r"[\s\u00A0\u202F\u2007\-\u2010\u2011\u2012\u2013\u2014\u2212]"


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _whole_word_near(
    text: str,
    start: int,
    end: int,
    keywords: tuple[str, ...],
    window: int = 40,
) -> bool:
    """Ключевое слово как целое слово (не «мир» в «мировой», не «рс» в «курс»)."""
    left = max(0, start - window)
    right = min(len(text), end + window)
    chunk = text[left:right].lower()
    for kw in keywords:
        if re.search(rf"(?<![a-zа-яё0-9]){re.escape(kw)}(?![a-zа-яё0-9])", chunk, re.I):
            return True
    return False


def _nearest_keyword_kind(
    text: str,
    start: int,
    end: int,
    window: int = 40,
    oms_keywords: tuple[str, ...] = OMS_KEYWORDS,
) -> str | None:
    """
    Ближайшее целое слово из CARD/OMS.
    Возвращает 'card', 'oms' или None.
    """
    left = max(0, start - window)
    right = min(len(text), end + window)
    best: tuple[int, str] | None = None  # (distance, kind)

    for kind, kws in (("card", CARD_KEYWORDS), ("oms", oms_keywords)):
        for kw in kws:
            for m in re.finditer(
                rf"(?<![a-zа-яё0-9]){re.escape(kw)}(?![a-zа-яё0-9])",
                text[left:right],
                re.I,
            ):
                abs_start = left + m.start()
                # расстояние до числа
                if abs_start + len(m.group(0)) <= start:
                    dist = start - (abs_start + len(m.group(0)))
                elif abs_start >= end:
                    dist = abs_start - end
                else:
                    dist = 0
                if best is None or dist < best[0]:
                    best = (dist, kind)
    return best[1] if best else None


def _all_zeros(num: str) -> bool:
    return bool(num) and set(num) <= {"0"}


def _has_separators(raw: str) -> bool:
    return bool(re.search(_SEP, raw))


def detect_card(text: str) -> list[Finding]:
    findings: list[Finding] = []
    pattern = re.compile(rf"(?<!\d)(?:\d{_SEP}*){{12,18}}\d(?!\d)")
    for m in pattern.finditer(text):
        raw = m.group(0)
        num = _digits(raw)
        if not (13 <= len(num) <= 19):
            continue
        if not luhn_ok(num):
            continue
        if _all_zeros(num):
            continue

        prefix_ok = any(num.startswith(p) for p in CARD_PREFIXES)
        kind = _nearest_keyword_kind(text, m.start(), m.end())

        # 16 цифр + ближайшее слово «полис/ОМС» без карточного префикса → не карта
        if len(num) == 16 and kind == "oms" and not prefix_ok:
            continue
        # Явное «ОМС» или «ЕНП» ближе слова «карта»: номер относится к mhi_number.
        # Если тип mhi_number выключен, номер по-прежнему закрывается как карта.
        if (
            len(num) == 16
            and settings.DLP_DETECT_MHI_NUMBER
            and _nearest_keyword_kind(
                text,
                m.start(),
                m.end(),
                OMS_PHRASE_WINDOW,
                OMS_EXACT_KEYWORDS,
            )
            == "oms"
            and _has_oms_context(text, m.start(), m.end())
        ):
            continue
        # ближайшее «карта/visa/мир» или префикс платёжной системы
        if not (prefix_ok or kind == "card"):
            continue

        findings.append(
            Finding(type="card", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_snils(text: str) -> list[Finding]:
    findings: list[Finding] = []
    pattern = re.compile(
        rf"(?<!\d)\d{{3}}{_SEP}?\d{{3}}{_SEP}?\d{{3}}{_SEP}?\d{{2}}(?!\d)"
    )
    for m in pattern.finditer(text):
        raw = m.group(0)
        num = _digits(raw)
        if len(num) != 11 or _all_zeros(num):
            continue
        if not snils_ok(num):
            continue
        # без разделителей — только со словом «снилс»
        if not _has_separators(raw):
            if not _whole_word_near(text, m.start(), m.end(), SNILS_KEYWORDS):
                continue
        findings.append(
            Finding(type="snils", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_inn(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{10}(?!\d)|(?<!\d)\d{12}(?!\d)", text):
        raw = m.group(0)
        if _all_zeros(raw) or not inn_ok(raw):
            continue
        # 10 цифр всегда со словом; 12 без разделителей — тоже со словом
        need_kw = len(raw) == 10 or not _has_separators(raw)
        if need_kw and not _whole_word_near(text, m.start(), m.end(), INN_KEYWORDS):
            continue
        findings.append(
            Finding(type="inn", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_ogrnip(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for m in re.finditer(r"(?<!\d)\d{15}(?!\d)", text):
        raw = m.group(0)
        if _all_zeros(raw) or not ogrnip_ok(raw):
            continue
        # «ип» только целым словом + остальные ключи
        if not (
            _whole_word_near(text, m.start(), m.end(), OGRNIP_KEYWORDS)
            or _whole_word_near(text, m.start(), m.end(), ("ип",))
        ):
            continue
        findings.append(
            Finding(type="ogrnip", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def _has_oms_context(text: str, start: int, end: int) -> bool:
    return _whole_word_near(text, start, end, OMS_KEYWORDS) or _whole_word_near(
        text, start, end, OMS_PHRASES, OMS_PHRASE_WINDOW
    )


def detect_mhi_number(text: str) -> list[Finding]:
    findings: list[Finding] = []
    pattern = re.compile(rf"(?<!\d)(?:\d{_SEP}*){{15}}\d(?!\d)")
    for m in pattern.finditer(text):
        raw = m.group(0)
        num = _digits(raw)
        if len(num) != 16 or _all_zeros(num) or not luhn_ok(num):
            continue
        if not _has_oms_context(text, m.start(), m.end()):
            continue
        # если ближайшее слово карточной природы и есть префикс карты — не mhi
        kind = _nearest_keyword_kind(text, m.start(), m.end())
        prefix_ok = any(num.startswith(p) for p in CARD_PREFIXES)
        if kind == "card" and prefix_ok:
            continue
        findings.append(
            Finding(type="mhi_number", start=m.start(), length=m.end() - m.start(), value=raw)
        )
    return findings


def detect_bank_account(text: str) -> list[Finding]:
    """Поиск банковских счетов с однократной проверкой наличия БИК."""
    findings: list[Finding] = []

    # Проверяем наличие девятизначного номера один раз на весь текст.
    has_bik_number = bool(re.search(r"(?<!\d)\d{9}(?!\d)", text))

    # 20 цифр подряд или с разделителями.
    pattern = re.compile(rf"(?<!\d)(?:\d{_SEP}*){{19}}\d(?!\d)")

    for m in pattern.finditer(text):
        raw = m.group(0)
        num = _digits(raw)

        if len(num) != 20 or _all_zeros(num):
            continue

        has_kw = _whole_word_near(
            text,
            m.start(),
            m.end(),
            BANK_KEYWORDS,
        )

        # Для каждого кандидата проверяем только локальный контекст.
        has_bik = has_bik_number and _whole_word_near(
            text,
            m.start(),
            m.end(),
            ("бик", "bik"),
        )

        # «рс» только целым словом.
        has_rs = _whole_word_near(
            text,
            m.start(),
            m.end(),
            ("рс",),
        )

        if not (has_kw or has_rs or has_bik):
            continue

        findings.append(
            Finding(
                type="bank_account",
                start=m.start(),
                length=len(raw),
                value=raw,
            )
        )

    return findings


# Кандидаты IPv4 и IPv6, включая сокращённую запись IPv6.
_IP_CANDIDATE = re.compile(
    r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\w|\.\w)"
    r"|(?<![\w:])(?:[A-Fa-f0-9]{0,4}:){2,8}"
    r"(?:(?:\d{1,3}\.){3}\d{1,3}|[A-Fa-f0-9]{0,4})(?![\w:]|\.\w)"
)


def detect_ip_address(text: str) -> list[Finding]:
    """Поиск IPv4 и IPv6 с проверкой корректности через ipaddress."""
    findings: list[Finding] = []

    for m in _IP_CANDIDATE.finditer(text):
        raw = m.group(0)

        # Исключаем некорректные адреса, время и другие последовательности.
        try:
            address = ipaddress.ip_address(raw)
        except ValueError:
            continue

        # Для IPv4 требуется ключевое слово или контекст URL.
        if address.version == 4:
            prefix = text[max(0, m.start() - 8):m.start()].lower()
            is_url = prefix.endswith(("http://", "https://"))

            has_keyword = _whole_word_near(
                text,
                m.start(),
                m.end(),
                IP_KEYWORDS,
            )

            if not (has_keyword or is_url):
                continue

        findings.append(
            Finding(
                type="ip_address",
                start=m.start(),
                length=len(raw),
                value=raw,
            )
        )

    return findings


def detect_mac_address(text: str) -> list[Finding]:
    findings: list[Finding] = []
    pattern = re.compile(
        r"(?<!\w)(?:"
        # Шесть групп по два символа через двоеточие или дефис.
        # Соседняя группа означает более длинный идентификатор, а не MAC.
        r"(?<!(?<!\w)[0-9A-Fa-f]{2}[-:])"
        r"[0-9A-Fa-f]{2}([-:])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}"
        r"(?!\1[0-9A-Fa-f]{2}(?!\w))"
        # Три группы по четыре символа через точку.
        r"|(?<!\w\.)(?:[0-9A-Fa-f]{4}\.){2}[0-9A-Fa-f]{4}(?!\.\w)"
        r")(?!\w)"
    )
    for m in pattern.finditer(text):
        # Только цифры через точку похожи на суммы, версии и даты.
        if (
            "." in m.group(0)
            and not re.search(r"[A-Fa-f]", m.group(0))
            and not _whole_word_near(text, m.start(), m.end(), MAC_KEYWORDS)
        ):
            continue
        findings.append(
            Finding(
                type="mac_address",
                start=m.start(),
                length=m.end() - m.start(),
                value=m.group(0),
            )
        )
    return findings


def detect_vin(text: str) -> list[Finding]:
    """Поиск VIN по формату и обязательному ключевому слову."""
    findings: list[Finding] = []

    # 17 символов, латинские буквы и цифры, исключая I, O и Q.
    pattern = re.compile(r"(?<!\w)(?ai:[A-HJ-NPR-Z0-9]{17})(?!\w)")

    for m in pattern.finditer(text):
        raw = m.group(0)

        # Исключаем последовательности только из цифр или букв.
        if raw.isdigit() or raw.isalpha():
            continue

        # Обязательно наличие ключевого слова VIN или ВИН.
        if not _whole_word_near(
            text,
            m.start(),
            m.end(),
            VIN_KEYWORDS,
        ):
            continue

        findings.append(
            Finding(
                type="vin",
                start=m.start(),
                length=len(raw),
                value=raw,
            )
        )

    return findings


def _looks_random(body: str) -> bool:
    """Оценка случайности API-ключа по энтропии и составу символов."""
    chars = body.replace("-", "").replace("_", "")
    size = len(chars)

    # Исключаем слишком короткие и полностью цифровые значения.
    if size < 8 or chars.isdigit():
        return False

    # Энтропия Шеннона.
    entropy = -sum(
        (n / size) * math.log2(n / size)
        for n in Counter(chars).values()
    )

    # Проверяем разнообразие символов.
    has_digit = any(c.isdigit() for c in chars)
    mixed_case = not chars.islower() and not chars.isupper()

    # Отдельно допускаем длинные непрерывные буквенные токены.
    long_alpha = size >= 20 and body.isalpha()

    return entropy >= 2.8 and (
        has_digit or mixed_case or long_alpha
    )


def detect_api_key(text: str) -> list[Finding]:
    prefixes = list(
        getattr(
            settings,
            "DLP_API_KEY_PREFIXES",
            ["sk-", "pk_", "AKIA", "ghp_", "github_pat_", "xoxb-"],
        )
    )
    for extra in ("github_pat_", "xoxb-"):
        if extra not in prefixes:
            prefixes.append(extra)

    findings: list[Finding] = []
    for prefix in prefixes:
        # Inside caller-supplied braces, a prefix may touch the wrapper's
        # identifier. Never treat that wrapper as a trusted placeholder.
        pattern = re.compile(rf"{re.escape(prefix)}[A-Za-z0-9_\-]{{8,}}")
        delimiters = iter(re.finditer(r"\{\{|\}\}", text))
        delimiter = next(delimiters, None)
        depth = 0
        for m in pattern.finditer(text):
            while delimiter is not None and delimiter.start() < m.start():
                depth = depth + 1 if delimiter.group() == "{{" else max(0, depth - 1)
                delimiter = next(delimiters, None)
            if m.start() and not depth:
                previous = text[m.start() - 1]
                if previous.isascii() and (previous.isalnum() or previous == "_"):
                    continue
            raw = m.group(0)

            # Проверяем значение без настроенного префикса.
            body = raw[len(prefix):]

            # Сохраняем распознавание стандартного формата AWS ID.
            aws_id = (
                prefix == "AKIA"
                and re.fullmatch(r"[A-Z0-9]{16}", body) is not None
            )

            # Не ослабляем защиту от секретов внутри
            # переданных пользователем псевдоплейсхолдеров.
            if not depth and not aws_id and not _looks_random(body):
                continue
            findings.append(
                Finding(
                    type="api_key",
                    start=m.start(),
                    length=m.end() - m.start(),
                    value=raw,
                )
            )
    return findings