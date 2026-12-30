from __future__ import annotations

import re

from app.domain.filters import Match


INN_SEP = r"[\s\-–—/\\.,:;№#|=]*+"

INN_12_CANDIDATE = re.compile(
    r"(?<![0-9])"
    r"(?P<digits>[0-9]{4}" + INN_SEP + r"[0-9]{6}" + INN_SEP + r"[0-9]{2})"
    r"(?![0-9])"
)
INN_10_CANDIDATE = re.compile(
    r"(?<![0-9])"
    r"(?P<digits>[0-9]{4}" + INN_SEP + r"[0-9]{6})"
    r"(?![0-9])"
)

INN_CONTEXT = re.compile(
    r"(?<![0-9А-Яа-яA-Za-zЁё])"
    r"(?:ИНН|идентификационный\s+номер\s+налогоплательщика|INN)"
    r"(?![0-9А-Яа-яA-Za-zЁё])",
    re.IGNORECASE,
)

W10 = [2, 4, 10, 3, 5, 9, 4, 6, 8]
W12A = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
W12B = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]


def _check_digit(digits: str, weights: list[int]) -> int:
    return (sum(int(d) * w for d, w in zip(digits, weights)) % 11) % 10


def _inn_checksum_ok(d: str) -> bool:
    if len(d) == 10:
        return _check_digit(d[:9], W10) == int(d[9])
    if len(d) == 12:
        return (
            _check_digit(d[:10], W12A) == int(d[10])
            and _check_digit(d[:11], W12B) == int(d[11])
        )
    return False


def _digits_only(s: str) -> str:
    return re.sub(r"\D", "", s)


def _has_inn_context(text: str, m: re.Match[str], window: int = 60) -> bool:
    line_start = text.rfind("\n", 0, m.start()) + 1
    start = max(line_start, m.start() - window)
    # endpos = m.start() + 1: правая граница контекста видит первый символ номера
    return INN_CONTEXT.search(text, start, m.start() + 1) is not None


class InnFilter:
    """12-цифровой ИНН (физлицо/ИП) — без контекста при верных контрольных;
    с контекстом — даже при неверных. 10-цифровой (юрлицо) — только с контекстом.
    """

    entity_type = "INN"

    def find(self, text: str) -> list[Match]:
        out: list[Match] = []

        for m in INN_12_CANDIDATE.finditer(text):
            digits = _digits_only(m.group("digits"))
            if _has_inn_context(text, m) or _inn_checksum_ok(digits):
                out.append(
                    Match(
                        start=m.start("digits"),
                        end=m.end("digits"),
                        entity_type="INN",
                        value=m.group("digits"),
                        normalized=digits,
                    )
                )

        for m in INN_10_CANDIDATE.finditer(text):
            if _has_inn_context(text, m):
                digits = _digits_only(m.group("digits"))
                out.append(
                    Match(
                        start=m.start("digits"),
                        end=m.end("digits"),
                        entity_type="INN",
                        value=m.group("digits"),
                        normalized=digits,
                    )
                )

        return out


INN_FILTER = InnFilter()