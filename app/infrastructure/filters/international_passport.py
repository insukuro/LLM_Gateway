from __future__ import annotations

import re

from app.domain.filters import Match


PASS_LABEL_TAIL = (
    r"(?:\s+(?:моего\s+)?(?:загранпаспорта|заграничного\s+паспорта|паспорта))?"
)
SERIES_LABEL = (
    r"(?:сери(?:я|и|ю)?|сер\.?|с\.?|passport[_\s-]?series|series|ser\.?|s\.?)"
    + r"(?![А-Яа-яЁёA-Za-z])" + PASS_LABEL_TAIL
)
NUMBER_LABEL = (
    r"(?:ном(?:ера|ер|\.)?|н\.?|No\.?|N\.?|passport[_\s-]?number"
    r"|num(?:ber|\.)?|number)"
    + r"(?![А-Яа-яЁёA-Za-z])" + PASS_LABEL_TAIL
)

PASSPORT_SERIES_NUMBER = re.compile(
    r"(?<![0-9])"
    r"(?:[\"'«(\[]?\s*№\s*)?"
    r"(?:" + SERIES_LABEL + r"\s*[\"'«(\[]?\s*[:\-=–—№]?\s*[\"'«(\[]?\s*)?"
    r"(?P<series>(?!00)[0-9]{2})"
    r"(?:(?>\s*+[\"'»)\]]?\s*+(?:[-–—/\\.,:;№#|=]\s*+"
    r"|(?:и|а|да)?\s*+" + NUMBER_LABEL + r"\s*+[:\-=№]?\s*+)[\"'«(\[]?"
    r"|\s++))+"
    r"(?P<number>(?!0000000)[0-9]{7})"
    r"(?![0-9])",
    re.IGNORECASE,
)

PASSPORT_REVERSED = re.compile(
    r"(?<![0-9])[\"'«(\[]?\s*(?:ном(?:ера|ер|\.)?|н\.?|No\.?|N\.?|№|number|num(?:ber|\.)?)"
    + PASS_LABEL_TAIL + r"\s*[\"'«]?\s*[:\-=–—№]?\s*[\"'«]?\s*"
    r"(?P<number>(?!0000000)[0-9]{7})"
    r"(?:(?>\s*+[\"'»)\]]?\s*+[,;:.\-–—/\\№#|=]\s*+[\"'«(\[]?|\s++))+"
    r"(?:сери(?:я|и|ю)?|сер\.?|с\.?|series|ser\.?)"
    + PASS_LABEL_TAIL + r"\s*[\"'«]?\s*[:\-=–—№]?\s*[\"'«]?\s*"
    r"(?P<series>(?!00)[0-9]{2})"
    r"(?![0-9])",
    re.IGNORECASE,
)

PASSPORT_CONCAT = re.compile(
    r"(?:загранпаспорт(?:а|у|ом|е|ов)?|заграничный\s+паспорт|серия|сер\.?|№"
    r"|passport[_\s-]?series|series)"
    r"(?:(?![0-9]).){0,40}"
    r"(?P<series>(?!00)[0-9]{2})\s?(?P<number>(?!0000000)[0-9]{7})"
    r"(?![0-9])",
    re.IGNORECASE | re.DOTALL,
)

PASSPORT_MRZ_BLOCK = re.compile(
    r"(?m)^\s*P<RUS[^\n]{10,60}\r?\n\s*[0-9]{10}RUS[0-9]{7}[MFX<][0-9]{7}[^\n]*$",
    re.IGNORECASE,
)
PASSPORT_MRZ_SECOND_LINE = re.compile(
    r"(?m)^\s*[0-9]{10}RUS[0-9]{7}[MFX<][0-9]{7}[^\n]*$",
    re.IGNORECASE,
)


def _norm_intl(series: str | None, number: str | None) -> str:
    return (series or "") + (number or "")


class InternationalPassportFilter:
    entity_type = "INTERNATIONAL_PASSPORT"

    def find(self, text: str) -> list[Match]:
        out: list[Match] = []

        # 5.1 / 5.2 / 5.3
        for m in PASSPORT_SERIES_NUMBER.finditer(text):
            out.append(self._series_number(text, m, reversed_=False))
        for m in PASSPORT_REVERSED.finditer(text):
            out.append(self._series_number(text, m, reversed_=True))
        for m in PASSPORT_CONCAT.finditer(text):
            out.append(self._series_number(text, m, reversed_=False))

        # 5.4a — блок MRZ (обе строки)
        for m in PASSPORT_MRZ_BLOCK.finditer(text):
            out.append(
                Match(
                    start=m.start(),
                    end=m.end(),
                    entity_type="INTERNATIONAL_PASSPORT_MRZ",
                    value=m.group(0),
                    normalized=re.sub(r"\s+", "", m.group(0)).upper(),
                )
            )

        # 5.4b — вторая строка MRZ
        for m in PASSPORT_MRZ_SECOND_LINE.finditer(text):
            out.append(
                Match(
                    start=m.start(),
                    end=m.end(),
                    entity_type="INTERNATIONAL_PASSPORT_MRZ",
                    value=m.group(0),
                    normalized=re.sub(r"\s+", "", m.group(0)).upper(),
                )
            )

        return out

    def _series_number(self, text: str, m: re.Match[str], *, reversed_: bool) -> Match:
        if reversed_:
            start = m.start("number")
            end = m.end("series")
        else:
            start = m.start("series")
            end = m.end("number")
        return Match(
            start=start,
            end=end,
            entity_type="INTERNATIONAL_PASSPORT",
            value=text[start:end],
            normalized=_norm_intl(m.group("series"), m.group("number")),
        )


INTERNATIONAL_PASSPORT_FILTER = InternationalPassportFilter()