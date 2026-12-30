from __future__ import annotations

import re

from app.domain.filters import Match


SERIES_LABEL = (
    r"(?:сери(?:я|и|ю)?|сер\.?|с\.?|passport[_\s-]?series|series|ser\.?|s\.?)"
    r"(?![А-Яа-яЁёA-Za-z])"
    r"(?:\s+(?:моего\s+)?паспорта)?"
)
NUMBER_LABEL = (
    r"(?:ном(?:ера|ер|\.)?|н\.?|No\.?|N\.?|passport[_\s-]?number"
    r"|num(?:ber|\.)?|number)"
    r"(?![А-Яа-яЁёA-Za-z])"
    r"(?:\s+(?:моего\s+)?паспорта)?"
)
SERIES = r"(?P<series>(?!00\s?00)[0-9]{2}\s?[0-9]{2})"


PASSPORT_SERIES_NUMBER = re.compile(
    r"(?<![0-9])"
    r"(?:[\"'«(\[]?\s*№\s*)?"
    r"(?:" + SERIES_LABEL + r"\s*[\"'«(\[]?\s*[:\-=–—№]?\s*[\"'«(\[]?\s*)?"
    + SERIES
    + r"(?:(?>\s*+[\"'»)\]]?\s*+(?:[-–—/\\.,:;№#|=]\s*+"
    r"|(?:и|а|да)?\s*+" + NUMBER_LABEL + r"\s*+[:\-=№]?\s*+)[\"'«(\[]?"
    r"|\s++))+"
    + r"(?P<number>(?!000000)[0-9]{6})(?![0-9])",
    re.IGNORECASE,
)

PASSPORT_REVERSED = re.compile(
    r"(?<![0-9])[\"'«(\[]?\s*(?:ном(?:ера|ер|\.)?|н\.?|No\.?|N\.?|№|number|num(?:ber|\.)?)"
    r"(?:\s+(?:моего\s+)?паспорта)?\s*[\"'«]?\s*[:\-=–—№]?\s*[\"'«]?\s*"
    r"(?P<number>(?!000000)[0-9]{6})"
    r"(?:(?>\s*+[\"'»)\]]?\s*+[,;:.\-–—/\\№#|=]\s*+[\"'«(\[]?|\s++))+"
    r"(?:сери(?:я|и|ю)?|сер\.?|с\.?|series|ser\.?)"
    r"(?:\s+(?:моего\s+)?паспорта)?\s*[\"'«]?\s*[:\-=–—№]?\s*[\"'«]?\s*"
    + SERIES + r"(?![0-9])",
    re.IGNORECASE,
)

PASSPORT_CONCAT = re.compile(
    r"(?:паспорт(?:а|у|ом|е|ов)?|серия|сер\.?|№|passport[_\s-]?series|series)"
    r"(?:(?![0-9]).){0,40}"
    + SERIES + r"\s?(?P<number>(?!000000)[0-9]{6})(?![0-9])",
    re.IGNORECASE | re.DOTALL,
)

DEPT_NUM = (
    r"(?<![0-9])"
    r"(?P<dept>(?!000)[0-9]{3})"
    r"\s*[-–—‐‑‒―−﹣－/\\. :]{0,4}\s*"
    r"(?P<unit>(?!000)[0-9]{3})(?![0-9])"
)

DEPT_LABEL = (
    r"(?:код\s+(?:выдавшего\s+)?"
    r"(?:подразделения|подразд(?:еление)?\.?|подр(?:-\s*ния|\.)?|отделения|оуфмс|уфмс|умвд|фмс|мвд|ровд|овд)"
    r"|шифр\s+подразделения|подразделение|к/?п\.?|к\.п\."
    r"|division[_\s]*code|department[_\s]*code|dept[_\s]*code"
    r"|код\s*[\"'«]?\s*[:=]|оуфмс|уфмс|умвд|фмс|мвд|ровд|овд)"
)

PASSPORT_DEPT_CODE = re.compile(
    r"(?:"
    + DEPT_LABEL
    + r"\s*[\"'«(\[]?\s*(?:[:\-=–—№]\s*+)*+[\"'«(\[]?\s*"
    + r"|(?<=выдан)[^\n]{0,80}"
    + r")"
    + DEPT_NUM,
    re.IGNORECASE | re.DOTALL,
)

PASSPORT_DEPT_TRAILING_LABEL = re.compile(
    DEPT_NUM
    + r"(?=\s*[\(\[\)\]»\"']?\s*[,;:–—\-]?\s*"
    + r"(?:код\s+(?:подразделения|подразд(?:еление)?\.?|подр(?:-\s*ния|\.)?)"
    r"|к/?п\.?|к\.п\.|подразделение))",
    re.IGNORECASE,
)

PASSPORT_DEPT_BARE = re.compile(DEPT_NUM, re.IGNORECASE)


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


class PassportFilter:
    """Серия+номер (5.1, 5.2, 5.3) и код подразделения (5.4a, 5.4b, 5.4c).

    5.4c (голый DEPT_NUM) применяется не ко всему тексту, а к хвосту
    длиной до 40 символов в той же строке после каждого найденного
    серии+номер — это исключает ложные на «код товара 770-045».
    """

    entity_type = "INTERNAL_PASSPORT"

    def find(self, text: str) -> list[Match]:
        out: list[Match] = []
        tail_anchors: list[int] = []

        # 5.1 — серия+номер в прямом порядке с подписями и без
        for m in PASSPORT_SERIES_NUMBER.finditer(text):
            out.append(self._match_series_number(text, m))
            tail_anchors.append(m.end("number"))

        # 5.2 — обратный порядок (обе подписи обязательны)
        for m in PASSPORT_REVERSED.finditer(text):
            out.append(self._match_reversed(text, m))
            tail_anchors.append(m.end("series"))

        # 5.3 — слитная запись при контекстной подписи
        for m in PASSPORT_CONCAT.finditer(text):
            out.append(self._match_series_number(text, m))
            tail_anchors.append(m.end("number"))

        # 5.4a — dept с подписью перед значением / после «выдан»
        for m in PASSPORT_DEPT_CODE.finditer(text):
            out.append(self._match_dept(m))

        # 5.4b — dept с подписью после значения
        for m in PASSPORT_DEPT_TRAILING_LABEL.finditer(text):
            out.append(self._match_dept(m))

        # 5.4c — dept в хвосте после series+number (до 40 символов, та же строка)
        for end in tail_anchors:
            line_end = text.find("\n", end)
            if line_end == -1:
                line_end = len(text)
            tail_end = min(end + 40, line_end)
            tail = text[end:tail_end]
            for dm in PASSPORT_DEPT_BARE.finditer(tail):
                out.append(
                    Match(
                        start=end + dm.start("dept"),
                        end=end + dm.end("unit"),
                        entity_type="INTERNAL_PASSPORT_DEPT",
                        value=dm.group(0),
                        normalized=_digits(dm.group("dept"))
                        + _digits(dm.group("unit")),
                    )
                )

        return out

    def _match_series_number(self, text: str, m: re.Match[str]) -> Match:
        start = m.start("series")
        end = m.end("number")
        return Match(
            start=start,
            end=end,
            entity_type="INTERNAL_PASSPORT",
            value=text[start:end],
            normalized=_digits(m.group("series")) + _digits(m.group("number")),
        )

    def _match_reversed(self, text: str, m: re.Match[str]) -> Match:
        start = m.start("number")
        end = m.end("series")
        return Match(
            start=start,
            end=end,
            entity_type="INTERNAL_PASSPORT",
            value=text[start:end],
            normalized=_digits(m.group("series")) + _digits(m.group("number")),
        )

    def _match_dept(self, m: re.Match[str]) -> Match:
        return Match(
            start=m.start("dept"),
            end=m.end("unit"),
            entity_type="INTERNAL_PASSPORT_DEPT",
            value=m.group(0),
            normalized=_digits(m.group("dept")) + _digits(m.group("unit")),
        )


PASSPORT_FILTER = PassportFilter()