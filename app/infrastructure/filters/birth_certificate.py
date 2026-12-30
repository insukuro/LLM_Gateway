from __future__ import annotations

import re

from app.domain.filters import Match


DOC_WORD = (
    r"(?:свидетельств[а-яё]{0,8}\s+о\s+рождении"
    r"|св-во\s+о\s+рождении|birth\s+certificate|метрик[а-яё]{0,5})"
)
BIRTH_LABEL_TAIL = (
    r"(?:\s+(?:моего\s+)?(?:свидетельства(?:\s+о\s+рождении)?|метрики))?"
)
SERIES_LABEL = (
    r"(?:сери(?:я|и|ю)?|сер\.?|с\.?|birth[_\s-]?certificate[_\s-]?series"
    r"|series|ser\.?|s\.?)" + r"(?![А-Яа-яЁёA-Za-z])" + BIRTH_LABEL_TAIL
)
NUMBER_LABEL = (
    r"(?:ном(?:ера|ер|\.)?|н\.?|No\.?|N\.?|birth[_\s-]?certificate[_\s-]?number"
    r"|number|num(?:ber|\.)?)" + r"(?![А-Яа-яЁёA-Za-z])" + BIRTH_LABEL_TAIL
)

SEP_NUM = (
    r"(?:(?>\s*+[\"'»)\]]?\s*+(?:[-–—/\\.,:;№#|=]\s*+"
    r"|(?:и|а|да)?\s*+" + NUMBER_LABEL + r"\s*+[:\-=№]?\s*+)[\"'«(\[]?"
    r"|\s{1,3}+))+"
)

SERIES = r"(?P<series>[IVX]{1,3}-[А-ЯЁ]{2})"

BIRTH_CERTIFICATE_MAIN = re.compile(
    r"(?<![0-9А-ЯA-Z])"
    r"(?:" + DOC_WORD + r"\s*[\"'«(\[]?\s*[:\-=–—№]?\s*[\"'«(\[]?\s*)?"
    r"(?:" + SERIES_LABEL + r"\s*[\"'«(\[]?\s*[:\-=–—№]?\s*[\"'«(\[]?\s*)?"
    + SERIES
    + SEP_NUM
    + r"(?P<number>(?!000000)[0-9]{6})(?![0-9])",
    re.IGNORECASE,
)

BIRTH_CERTIFICATE_REVERSED = re.compile(
    r"(?<![0-9])[\"'«(\[]?\s*"
    r"(?:" + DOC_WORD + r"\s*[\"'«(\[]?\s*[:\-=–—№]?\s*[\"'«(\[]?\s*)?"
    r"(?:ном(?:ера|ер|\.)?|н\.?|No\.?|N\.?|№|number|num(?:ber|\.)?)"
    + BIRTH_LABEL_TAIL + r"\s*[\"'«]?\s*[:\-=–—№]?\s*[\"'«]?\s*"
    + r"(?:" + DOC_WORD + r"\s*[\"'«(\[]?\s*[:\-=–—№]?\s*[\"'«(\[]?\s*)?"
    + r"(?P<number>(?!000000)[0-9]{6})"
    + r"(?:(?>\s*+[\"'»)\]]?\s*+[,;:.\-–—/\\№#|=]\s*+[\"'«(\[]?|\s{1,3}+))+"
    r"(?:сери(?:я|и|ю)?|сер\.?|с\.?|series|ser\.?)"
    + BIRTH_LABEL_TAIL + r"\s*[\"'«]?\s*[:\-=–—№]?\s*[\"'«]?\s*"
    + SERIES
    + r"(?![0-9А-ЯA-Z])",
    re.IGNORECASE,
)

BIRTH_CERTIFICATE_NUMBER_ONLY = re.compile(
    r"(?:"
    + DOC_WORD + r"\s*[\"'«(\[]?\s*[:\-=–—№,;]?\s*(?:ном(?:ера|ер|\.)?|н\.?|number)?\s*[:\-=№]?\s*"
    + r"|(?:ном(?:ера|ер|\.)?|н\.?|number)\s*" + DOC_WORD + r"\s*[\"'«(\[]?\s*[:\-=–—№,;]?\s*"
    + r")"
    + r"(?P<number>(?!000000)[0-9]{6})(?![0-9])",
    re.IGNORECASE,
)

BIRTH_CERTIFICATE_OLD_CONCAT = re.compile(
    r"(?:" + DOC_WORD + r"|серия|сер\.?|№|series)"
    r"(?:(?![0-9А-Яа-яЁёA-Za-z\-]).){0,40}"
    + SERIES
    + r"\s?(?P<number>(?!000000)[0-9]{6})(?![0-9])",
    re.IGNORECASE | re.DOTALL,
)


def _norm_birth(series: str | None, number: str) -> str:
    if series is None:
        return number
    return re.sub(r"[\s\-]", "", series).upper() + number


class BirthCertificateFilter:
    """Серия+номер и номер-без-серии → BIRTH_CERTIFICATE.

    Порядок применения шаблонов: 5.1 → 5.2 → 5.3 → 5.4 (как в спецификации).
    При равных диапазонах приоритет определяется порядком добавления в
    результат (resolve_overlaps стабилен), поэтому 5.1 идёт до 5.4.
    """

    entity_type = "BIRTH_CERTIFICATE"

    def find(self, text: str) -> list[Match]:
        out: list[Match] = []

        for m in BIRTH_CERTIFICATE_MAIN.finditer(text):
            out.append(self._match_series_number(text, m))

        for m in BIRTH_CERTIFICATE_REVERSED.finditer(text):
            out.append(self._match_reversed(text, m))

        for m in BIRTH_CERTIFICATE_NUMBER_ONLY.finditer(text):
            out.append(self._match_number_only(text, m))

        for m in BIRTH_CERTIFICATE_OLD_CONCAT.finditer(text):
            out.append(self._match_series_number(text, m))

        return out

    def _match_series_number(self, text: str, m: re.Match[str]) -> Match:
        start = m.start("series")
        end = m.end("number")
        series = m.group("series")
        number = m.group("number")
        return Match(
            start=start,
            end=end,
            entity_type="BIRTH_CERTIFICATE",
            value=text[start:end],
            normalized=_norm_birth(series, number),
        )

    def _match_reversed(self, text: str, m: re.Match[str]) -> Match:
        start = m.start("number")
        end = m.end("series")
        series = m.group("series")
        number = m.group("number")
        return Match(
            start=start,
            end=end,
            entity_type="BIRTH_CERTIFICATE",
            value=text[start:end],
            normalized=_norm_birth(series, number),
        )

    def _match_number_only(self, text: str, m: re.Match[str]) -> Match:
        number = m.group("number")
        return Match(
            start=m.start("number"),
            end=m.end("number"),
            entity_type="BIRTH_CERTIFICATE",
            value=number,
            normalized=_norm_birth(None, number),
        )


BIRTH_CERTIFICATE_FILTER = BirthCertificateFilter()