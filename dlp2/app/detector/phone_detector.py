"""
Детектор российских телефонов.

Поддерживает:
- +7 и 8
- пробелы, обычные и неразрывные
- дефисы, длинные тире, минусы
- скобки

Правило против ложных срабатываний:
- «голые» последовательности из 11 цифр вида 89991234567
  (типичные номера заказов) не считаем телефоном.
- Телефон должен содержать хотя бы один разделитель
  или начинаться с +7.
"""

from __future__ import annotations

import re

from app.detector.models import Finding

# Разделители: пробелы (в т.ч. неразрывные), дефисы/тире, скобки
_SEP = r"[\s\u00A0\u202F\u2007\-\u2010\u2011\u2012\u2013\u2014\u2212()]+"

PHONE_RE = re.compile(
    rf"""
    (?<!\d)                             # не продолжение числа
    (
        (?:
            \+7                         # +7
            (?:{_SEP}|\d)               # дальше разделитель или цифра
            |
            8{_SEP}                     # 8 + обязательный разделитель
        )
        \d                              # дальше цифры и разделители
        (?:{_SEP}|\d){{9,18}}           # ещё примерно 9–10 цифр с разделителями
    )
    (?!\d)                              # не начало более длинного числа
    """,
    re.VERBOSE,
)


def _digits_only(s: str) -> str:
    return re.sub(r"\D", "", s)


def detect_phone(text: str) -> list[Finding]:
    findings: list[Finding] = []

    for match in PHONE_RE.finditer(text):
        raw = match.group(0)
        digits = _digits_only(raw)

        # Должно получиться ровно 11 цифр
        if len(digits) != 11:
            continue

        # Нормализуем к виду 7XXXXXXXXXX
        if digits.startswith("8"):
            normalized = "7" + digits[1:]
        elif digits.startswith("7"):
            normalized = digits
        else:
            continue

        # Дополнительная защита: после 7 должна идти цифра 3–9
        # (типичные коды)
        if normalized[1] not in "3456789":
            continue

        findings.append(
            Finding(
                type="phone",
                start=match.start(),
                length=match.end() - match.start(),
                value=raw,
            )
        )

    return findings