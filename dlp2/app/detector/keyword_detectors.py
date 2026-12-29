"""
Детекторы документов, дат и учётных данных по формату + ключевому слову.
Очередь 1: internal_passport, international_passport, driving_license, login, password, date.
Очередь 2: birth_certificate, military_id, vehicle_sts, vehicle_pts, mtpl, employment_book.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date

from app.core.config import settings
from app.detector.models import Finding


def _keyword_pattern(kind: str) -> str:
    """Формирует регулярное выражение из настроенных ключевых слов."""
    keywords = settings.DLP_KEYWORDS[kind]

    parts = [
        r"[ \t]+".join(re.escape(word) for word in keyword.split())
        for keyword in keywords
        if keyword.strip()
    ]

    return "|".join(parts) if parts else r"(?!)"


def _whole_near(
    text: str,
    start: int,
    end: int,
    keywords: Iterable[str],
) -> bool:
    window = settings.DLP_KEYWORD_WINDOW
    left = max(0, start - window)
    right = min(len(text), end + window)
    chunk = text[left:right].lower()
    for kw in keywords:
        kw = kw.lower().strip()
        if not kw:
            continue
        if len(kw) > 3 or " " in kw:
            if kw in chunk:
                return True
        else:
            if re.search(rf"(?<![a-zа-яё0-9]){re.escape(kw)}(?![a-zа-яё0-9])", chunk, re.I):
                return True
    return False

def _add(findings: list[Finding], etype: str, m: re.Match[str], text: str, kws: tuple[str, ...]) -> None:
    if not _whole_near(text, m.start(), m.end(), kws):
        return
    findings.append(
        Finding(type=etype, start=m.start(), length=m.end() - m.start(), value=m.group(0))
    )


# --- Очередь 1 ---
def _passport_context(
    text: str,
    start: int,
    end: int,
    kind: str,
) -> bool:
    """Проверка паспортного контекста с учётом границ слов."""
    left = max(0, start - settings.DLP_KEYWORD_WINDOW)
    right = min(len(text), end + settings.DLP_KEYWORD_WINDOW)

    before = text[left:start]
    after = text[end:right]

    if kind == "internal_passport":
        # Исключаем технические документы и загранпаспорта.
        excluded = re.compile(
            r"\b(?:"
            r"(?:паспорт(?:а|у|ом|е)?|паспортн\w+\s+данны\w+)\s+"
            r"(?:изделия|оборудования|товара|тс|транспортного"
            r"|проекта|объекта|безопасности)"
            r"|техническ(?:ий|ого|ому|им|ом)\s+паспорт(?:а|у|ом|е)?"
            r"|заграничн(?:ый|ого|ому|ым|ом|ые|ых|ыми)\s+паспорт(?:а|у|ом|е|ов|ам|ами|ах)?"
            r"|загран\s+паспорт(?:а|у|ом|е)?"
            r")\b",
            re.IGNORECASE,
        )

        before = excluded.sub(" ", before)
        after = excluded.sub(" ", after)

    for keyword in settings.DLP_KEYWORDS[kind]:
        pattern = rf"(?<!\w){re.escape(keyword)}(?!\w)"

        if re.search(pattern, before, re.IGNORECASE):
            return True

        if re.search(pattern, after, re.IGNORECASE):
            return True

    return False

def detect_internal_passport(text: str) -> list[Finding]:
    """Внутренний паспорт РФ: 4 цифры серии и 6 цифр номера."""
    findings: list[Finding] = []

    pattern = re.compile(
        r"(?<!\w)"
        r"\d{2}[ \t]?\d{2}"
        r"[ \t]*(?:(?:номер|№|[-–—])[ \t]*)?"
        r"\d{6}"
        r"(?!\w)",
        re.IGNORECASE,
    )

    for m in pattern.finditer(text):
        if not _passport_context(
            text,
            m.start(),
            m.end(),
            "internal_passport",
        ):
            continue

        findings.append(
            Finding(
                type="internal_passport",
                start=m.start(),
                length=m.end() - m.start(),
                value=m.group(0),
            )
        )

    return findings


def detect_international_passport(text: str) -> list[Finding]:
    """Загранпаспорт: 2 цифры серии и 7 цифр номера."""
    findings: list[Finding] = []

    pattern = re.compile(
        r"(?<!\w)"
        r"\d{2}"
        r"[ \t]*(?:(?:номер|№|[-–—])[ \t]*)?"
        r"\d{7}"
        r"(?!\w)",
        re.IGNORECASE,
    )

    for m in pattern.finditer(text):
        if not _passport_context(
            text,
            m.start(),
            m.end(),
            "international_passport",
        ):
            continue

        findings.append(
            Finding(
                type="international_passport",
                start=m.start(),
                length=m.end() - m.start(),
                value=m.group(0),
            )
        )

    return findings


def detect_driving_license(text: str) -> list[Finding]:
    """Водительское удостоверение по формату и ключевому слову."""
    findings: list[Finding] = []

    pattern = re.compile(
        r"(?<!\w)"
        r"(?:"
        r"\d{2}[ \t]?\d{2}"
        r"[ \t]*(?:(?:номер|№|[-–—])[ \t]*)?\d{6}"
        r"|"
        r"(?!ВУ\b)[А-ЯA-Z]{2}[ \t]*№?[ \t]*\d{6,10}"
        r")"
        r"(?!\w)",
        re.IGNORECASE,
    )

    for m in pattern.finditer(text):
        if not _whole_near(
            text,
            m.start(),
            m.end(),
            settings.DLP_KEYWORDS["driving_license"],
        ):
            continue

        findings.append(
            Finding(
                type="driving_license",
                start=m.start(),
                length=m.end() - m.start(),
                value=m.group(0),
            )
        )

    return findings


# Уточнение между словом и двоеточием: «пароль от почты: ...».
# Значение должно быть в кавычках либо содержать цифру или латинскую букву,
# иначе это обычный текст.
_PURPOSE = (
    r"(?:[ \t]+(?:для|от|к|в|на)(?:[ \t]+[\w-]+){1,4}"
    r"(?=[ \t]*[:=][ \t]*(?:[\"'«]|\S*[0-9A-Za-z])))?"
)


def detect_login(text: str) -> list[Finding]:
    """Поиск логинов только при наличии явного обозначения."""
    findings: list[Finding] = []

    keywords = _keyword_pattern("login")

    pattern = re.compile(
        rf"(?<!\w)(?:{keywords}){_PURPOSE}"
        r"[ \t]*[:=][ \t]*"
        r"([\w@.+-]{2,64})(?=[\s,;]|$)",
        re.IGNORECASE,
    )

    for m in pattern.finditer(text):
        val = m.group(1)
        start = m.start(1)

        # Логин должен содержать хотя бы одну букву или цифру.
        if not any(ch.isalnum() for ch in val):
            continue

        findings.append(
            Finding(
                type="login",
                start=start,
                length=len(val),
                value=val,
            )
        )

    return findings


def detect_password(text: str) -> list[Finding]:
    """Поиск явно указанных паролей, включая значения в кавычках."""
    findings: list[Finding] = []

    keywords = _keyword_pattern("password")

    pattern = re.compile(
        rf"(?<!\w)(?:{keywords}){_PURPOSE}[ \t]*[:=][ \t]*"
        r"(?!не[ \t]+помню\b)"
        # Требования к длине пароля, а не сам пароль.
        r"(?!(?:минимум|максимум|не[ \t]+(?:менее|более|короче|длиннее))"
        r"[ \t]+\d+[ \t]+(?:символ|знак))"
        r'(?:"([^"\r\n]+)"|'
        r"'([^'\r\n]+)'|"
        r"«([^»\r\n]+)»|"
        r"(\S+?)(?=,\s|\s|$))",
        re.IGNORECASE,
    )

    for m in pattern.finditer(text):
        # Определяем группу, содержащую значение пароля.
        group = m.lastindex

        if group is None:
            continue

        val = m.group(group)
        start = m.start(group)

        findings.append(
            Finding(
                type="password",
                start=start,
                length=len(val),
                value=val,
            )
        )

    return findings


# Названия месяцев для дат, записанных словами.
_MONTHS = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)


_DATE_RE = re.compile(
    r"(?<!\w)(?:"
    r"(?:19|20)\d{2}-\d{2}-\d{2}"
    r"|\d{1,2}([./-])\d{1,2}\1(?:19|20)\d{2}"
    rf"|\d{{1,2}}\s+(?:{'|'.join(_MONTHS)})\s+"
    r"(?:19|20)\d{2}(?:[ \t]+года)?"
    r")(?!\w)",
    re.IGNORECASE,
)


def _valid_date(value: str) -> bool:
    """Проверка существования календарной даты."""
    try:
        if value[:4].isdigit() and value[4] == "-":
            date.fromisoformat(value)

        elif any(ch.isspace() for ch in value):
            day, month, year = value.lower().split()[:3]
            month_number = _MONTHS.index(month) + 1
            date(int(year), month_number, int(day))

        else:
            day, month, year = re.split(r"[./-]", value)
            date(int(year), int(month), int(day))

    except ValueError:
        return False

    return True


def _birth_context(text: str, start: int, end: int) -> bool:
    """Проверка контекста даты рождения."""
    left = max(0, start - settings.DLP_KEYWORD_WINDOW)
    right = min(len(text), end + settings.DLP_KEYWORD_WINDOW)

    before = text[left:start]
    after = text[end:right]

    # Ограничиваем контекст соседними датами.
    before = _DATE_RE.sub("|", before).rsplit("|", 1)[-1]
    after = _DATE_RE.sub("|", after).split("|", 1)[0]

    # Исключаем неодушевлённые объекты.
    excluded = re.compile(
        r"\b(?:проект|продукт|сервис|сайт|бренд|бизнес|стартап|"
        r"идея|компания|организация|система)\s+"
        r"(?:родился|родилась|рождён|рожден|рождена)\b"
        r"|\b(?:дат[аыуе]|датой|день|дня|дню|днём|днем)\s+рождения\s+"
        r"(?:проекта|продукта|сервиса|сайта|бренда|бизнеса|стартапа|"
        r"идеи|компании|организации|системы)\b",
        re.IGNORECASE,
    )

    before = excluded.sub(" ", before)
    after = excluded.sub(" ", after)

    for keyword in settings.DLP_KEYWORDS["date_birth"]:
        pattern = rf"(?<!\w){re.escape(keyword)}(?!\w)"

        if re.search(pattern, before, re.IGNORECASE):
            return True

        if re.search(pattern, after, re.IGNORECASE):
            return True

    return False


def detect_date(text: str, all_dates: bool = False) -> list[Finding]:
    """По умолчанию определяет даты рождения, опционально все даты."""
    findings: list[Finding] = []

    for m in _DATE_RE.finditer(text):
        value = m.group(0)

        if not _valid_date(value):
            continue

        if not all_dates and not _birth_context(text, m.start(), m.end()):
            continue

        findings.append(
            Finding(
                type="date",
                start=m.start(),
                length=m.end() - m.start(),
                value=value,
            )
        )

    return findings


# --- Очередь 2 ---


def _detect_document(
    text: str,
    entity_type: str,
    pattern: str,
) -> list[Finding]:
    """Поиск документа по формату и ключевому слову."""
    findings: list[Finding] = []

    for m in re.finditer(
        rf"(?<!\w)(?:{pattern})(?!\w)",
        text,
        re.IGNORECASE,
    ):
        _add(
            findings,
            entity_type,
            m,
            text,
            settings.DLP_KEYWORDS[entity_type],
        )

    return findings


def detect_birth_certificate(text: str) -> list[Finding]:
    """Свидетельство о рождении: серия и шестизначный номер."""
    pattern = (
        r"(?:[IVXLC]{1,6}-[А-ЯA-Z]{2}[ \t]*№?[ \t]*)?"
        r"\d{6}"
    )

    return _detect_document(text, "birth_certificate", pattern)


def detect_military_id(text: str) -> list[Finding]:
    """Военный билет: буквенная серия и номер."""
    pattern = (
        r"(?:\d{1,2}[ \t]*)?"
        r"[А-ЯA-Z]{2}[ \t]*№?[ \t]*\d{6,7}"
    )

    return _detect_document(text, "military_id", pattern)


def detect_vehicle_sts(text: str) -> list[Finding]:
    """СТС: цифровая или буквенно-цифровая серия и номер."""
    pattern = (
        r"\d{2}[ \t]*(?:\d{2}|[А-ЯA-Z]{2})"
        r"[ \t]*№?[ \t]*\d{6}"
    )

    return _detect_document(text, "vehicle_sts", pattern)


def detect_vehicle_pts(text: str) -> list[Finding]:
    """ПТС: две цифры, две буквы и шестизначный номер."""
    pattern = (
        r"\d{2}[ \t]*[А-ЯA-Z]{2}"
        r"[ \t]*№?[ \t]*\d{6}"
    )

    return _detect_document(text, "vehicle_pts", pattern)


def detect_mtpl(text: str) -> list[Finding]:
    """ОСАГО: трёхбуквенная серия и десятизначный номер."""
    pattern = r"[А-ЯA-Z]{3}[ \t]*№?[ \t]*\d{10}"

    return _detect_document(text, "mtpl", pattern)


def detect_employment_book(text: str) -> list[Finding]:
    """Трудовая книжка: серия с римскими цифрами и номер."""
    pattern = (
        r"(?:"
        r"(?:ТК|АТ|AT|АК|ВТ)(?:-[IVX]+)?"
        r"[ \t]*(?!№)[ \t]*\d{6,7}"
        r"|"
        r"(?:ТК|АТ|AT|АК|ВТ)-[IVX]+[ \t]*№[ \t]*\d{6,7}"
        r"|"
        r"\d{7}"
        r")"
    )

    hits = _detect_document(text, "employment_book", pattern)

    # Для номера без серии дополнительно требуем знак №.
    return [
        hit
        for hit in hits
        if not hit.value.isdigit()
        or re.search(
            r"№[ \t]*$",
            text[max(0, hit.start - settings.DLP_KEYWORD_WINDOW):hit.start],
        )
    ]