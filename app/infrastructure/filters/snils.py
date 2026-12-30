from __future__ import annotations

import re

from app.domain.filters import Match


SNILS_SEP = r"[\s\-–—/\\.,:;№#|=]*+"
SNILS_CANDIDATE = re.compile(
    r"(?<![0-9])"
    r"(?P<digits>[0-9]{3}" + SNILS_SEP + r"[0-9]{3}" + SNILS_SEP
    + r"[0-9]{3}" + SNILS_SEP + r"[0-9]{2})"
    r"(?![0-9])"
)

SNILS_CONTEXT = re.compile(
    r"(?<![А-Яа-яA-Za-zЁё])"
    r"(?:снилс|страховой\s+номер(?:\s+индивидуального\s+лицевого\s+сч[её]та)?|snils)"
    r"(?![А-Яа-яA-Za-zЁё])",
    re.IGNORECASE,
)

_SNILS_CONTEXT_WINDOW = 60


def _digits_only(s: str) -> str:
    return re.sub(r"\D", "", s)


def _snils_checksum_ok(digits: str) -> bool:
    """Контрольная сумма СНИЛС.

    Первые 9 цифр с весами 9..1 → сумма S; контрольное число:
      S < 100  → S
      S == 100 → 0
      S > 100  → S % 101, если 100 → 0
    Номера до 001-001-998 включительно (int(first9) <= 1001998) —
    принимаются по формату, без проверки (решение политики полноты).
    """
    if len(digits) != 11:
        return False
    if int(digits[:9]) <= 1001998:
        return True
    total = sum(int(digits[i]) * (9 - i) for i in range(9))
    if total < 100:
        check = total
    elif total == 100:
        check = 0
    else:
        check = total % 101
        if check == 100:
            check = 0
    return check == int(digits[9:11])


def _has_snils_context(text: str, m: re.Match[str], window: int = _SNILS_CONTEXT_WINDOW) -> bool:
    line_start = text.rfind("\n", 0, m.start()) + 1
    start = max(line_start, m.start() - window)
    # endpos = m.start() + 1: правая граница контекста видит первый символ номера
    return SNILS_CONTEXT.search(text, start, m.start() + 1) is not None


class SnilsFilter:
    """Кандидат маскируется, если:
      - есть контекст «СНИЛС» / «страховой номер» / «snils» в 60 символах слева
        в той же строке (даже при неверной контрольной сумме — перебдеть);
      - ИЛИ контрольная сумма верна (или номер <= 001-001-998).
    """

    entity_type = "SNILS"

    def find(self, text: str) -> list[Match]:
        out: list[Match] = []
        for m in SNILS_CANDIDATE.finditer(text):
            digits = _digits_only(m.group("digits"))
            if _has_snils_context(text, m) or _snils_checksum_ok(digits):
                out.append(
                    Match(
                        start=m.start("digits"),
                        end=m.end("digits"),
                        entity_type="SNILS",
                        value=m.group("digits"),
                        normalized=digits,
                    )
                )
        return out


SNILS_FILTER = SnilsFilter()