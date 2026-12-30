from __future__ import annotations

import re

from app.domain.filters import Match


DOC_WORD = (
    r"(?:водительское\s+удостоверение"
    r"|водительского\s+удостоверения"
    r"|водительскому\s+удостоверению"
    r"|водительским\s+удостоверением"
    r"|водительском\s+удостоверении"
    r"|водительские\s+права"
    r"|водительских\s+прав"
    r"|водительским\s+правам"
    r"|водительскими\s+правами"
    r"|водительских\s+правах"
    r"|права\s+водителя"
    r"|удостоверение\s+водителя"
    r"|удостоверения\s+водителя"
    r"|удостоверению\s+водителя"
    r"|удостоверением\s+водителя"
    r"|удостоверении\s+водителя"
    r"|ВУ(?![0-9А-Яа-яA-Za-zЁё]))"
)
AFTER_DOC = r"(?:[\s|,.:;/\\\-–—=№#\"'«»()\[\]])*+"
SERIES_LABEL = (
    r"(?:(?:сери(?:я|и|ю)?|сер\.?|series|ser\.?)"
    r"\s*+[\"'«(\[]?\s*+[:\-=–—№]?\s*+[\"'«(\[]?\s*+)?"
)
SERIES = r"(?P<series>(?!0000)[0-9]{4}|(?!0000)[0-9]{2}\s?[А-ЯЁ]{2})"
SEP = (
    r"(?:(?:[\s\-–—/\\.,:;№#|=\"'\"]++|(?:и|а|да)|ном(?:ера|ер|\.)?|number)"
    r"\s*+)*+"
)
NUM6 = r"(?P<number>(?!000000)[0-9]{6})(?![0-9])"

DRIVER_LICENSE_MAIN = re.compile(
    r"(?<![0-9А-Яа-яA-Za-zЁё])(?:" + DOC_WORD + r")" + AFTER_DOC
    + SERIES_LABEL
    + SERIES
    + SEP
    + NUM6,
    re.IGNORECASE,
)


def _norm_driver(series: str, number: str) -> str:
    return re.sub(r"\s", "", series).upper() + number


class DriverLicenseFilter:
    entity_type = "DRIVER_LICENSE"

    def find(self, text: str) -> list[Match]:
        out: list[Match] = []
        for m in DRIVER_LICENSE_MAIN.finditer(text):
            out.append(
                Match(
                    start=m.start("series"),
                    end=m.end("number"),
                    entity_type="DRIVER_LICENSE",
                    value=text[m.start("series"):m.end("number")],
                    normalized=_norm_driver(m.group("series"), m.group("number")),
                )
            )
        return out


DRIVER_LICENSE_FILTER = DriverLicenseFilter()