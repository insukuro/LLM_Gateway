from __future__ import annotations

import re

from app.domain.filters import Match


DOC_WORD = r"(?:воен(?:ный|ного|ному|ным|ном)\s+билет(?:а|у|ом|е)?|военбилет|military\s+id)"
LABEL_TAIL = r"(?:\s+(?:моего\s+)?(?:военного\s+билета|военбилета))?"
SERIES_LABEL = (
    r"(?:сери(?:я|и|ю)?|сер\.?|с\.?|military[_\s-]?id[_\s-]?series|series|ser\.?|s\.?)"
    + r"(?![А-Яа-яЁёA-Za-z])" + LABEL_TAIL
)
NUMBER_LABEL = (
    r"(?:ном(?:ера|ер|\.)?|н\.?|No\.?|N\.?|military[_\s-]?id[_\s-]?number"
    r"|number|num(?:ber|\.)?)" + r"(?![А-Яа-яЁёA-Za-z])" + LABEL_TAIL
)
SEP_NUM = (
    r"(?:(?>\s*+[\"'»)\]]?\s*+(?:[-–—/\\.,:;№#|=]\s*+"
    r"|(?:и|а|да)?\s*+" + NUMBER_LABEL + r"\s*+[:\-=№]?\s*+)[\"'«(\[]?"
    r"|\s{1,3}+))+"
)

MILITARY_ID_MAIN = re.compile(
    r"(?<![0-9А-ЯЁA-Za-zа-яё])"
    r"(?:" + DOC_WORD + r"\s*[\"'«(\[]?\s*[:\-=–—№]?\s*[\"'«(\[]?\s*)?"
    r"(?:" + SERIES_LABEL + r"\s*[\"'«(\[]?\s*[:\-=–—№]?\s*[\"'«(\[]?\s*)?"
    r"(?P<series>[А-ЯЁ]{2})"
    + SEP_NUM
    + r"(?P<number>(?!0000000)[0-9]{7})(?![0-9])",
    re.IGNORECASE,
)

MILITARY_ID_REVERSED = re.compile(
    r"(?<![0-9А-ЯЁA-Za-zа-яё])[\"'«(\[]?\s*"
    r"(?:" + DOC_WORD + r"\s*[\"'«(\[]?\s*[:\-=–—№]?\s*[\"'«(\[]?\s*)?"
    r"(?:ном(?:ера|ер|\.)?|н\.?|No\.?|N\.?|№|number|num(?:ber|\.)?)"
    + r"(?![А-Яа-яЁёA-Za-z])"
    + LABEL_TAIL + r"\s*[\"'«]?\s*[:\-=–—№]?\s*[\"'«]?\s*"
    + r"(?:" + DOC_WORD + r"\s*[\"'«(\[]?\s*[:\-=–—№]?\s*[\"'«(\[]?\s*)?"
    + r"(?P<number>(?!0000000)[0-9]{7})(?![0-9])"
    + r"(?:(?>\s*+[\"'»)\]]?\s*+[,;:.\-–—/\\№#|=]\s*+[\"'«(\[]?|\s{1,3}+))+"
    r"(?:сери(?:я|и|ю)?|сер\.?|с\.?|series|ser\.?)"
    + r"(?![А-Яа-яЁёA-Za-z])"
    + LABEL_TAIL + r"\s*[\"'«]?\s*[:\-=–—№]?\s*[\"'«]?\s*"
    + r"(?P<series>[А-ЯЁ]{2})"
    + r"(?![0-9А-ЯЁA-Za-zа-яё])",
    re.IGNORECASE,
)

MILITARY_ID_NUMBER_ONLY = re.compile(
    r"(?:"
    + DOC_WORD + r"\s*[\"'«(\[]?\s*[:\-=–—№,;]?\s*(?:ном(?:ера|ер|\.)?|н\.?|number)?\s*[:\-=№]?\s*"
    + r"|(?:ном(?:ера|ер|\.)?|н\.?|number)\s*" + DOC_WORD + r"\s*[\"'«(\[]?\s*[:\-=–—№,;]?\s*"
    + r")"
    + r"(?P<number>(?!0000000)[0-9]{7})(?![0-9])",
    re.IGNORECASE,
)

MILITARY_ID_CONCAT = re.compile(
    r"(?:" + DOC_WORD + r"|серия|сер\.?|№|series)"
    r"(?:(?![0-9А-Яа-яЁёA-Za-z\-]).){0,40}"
    r"(?P<series>[А-ЯЁ]{2})"
    r"\s?(?P<number>(?!0000000)[0-9]{7})(?![0-9])",
    re.IGNORECASE | re.DOTALL,
)


def _norm_military(series: str | None, number: str) -> str:
    return (series.upper() if series else "") + number


class MilitaryIdFilter:
    entity_type = "MILITARY_ID"

    def find(self, text: str) -> list[Match]:
        out: list[Match] = []

        for m in MILITARY_ID_MAIN.finditer(text):
            out.append(self._series_number(text, m, reversed_=False))
        for m in MILITARY_ID_REVERSED.finditer(text):
            out.append(self._series_number(text, m, reversed_=True))
        for m in MILITARY_ID_NUMBER_ONLY.finditer(text):
            number = m.group("number")
            out.append(
                Match(
                    start=m.start("number"),
                    end=m.end("number"),
                    entity_type="MILITARY_ID",
                    value=number,
                    normalized=_norm_military(None, number),
                )
            )
        for m in MILITARY_ID_CONCAT.finditer(text):
            out.append(self._series_number(text, m, reversed_=False))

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
            entity_type="MILITARY_ID",
            value=text[start:end],
            normalized=_norm_military(m.group("series"), m.group("number")),
        )


MILITARY_ID_FILTER = MilitaryIdFilter()