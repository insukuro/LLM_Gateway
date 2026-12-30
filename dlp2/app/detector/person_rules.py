"""Bounded Russian name rules. Offsets refer to Python string characters."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.config import settings
from app.detector.models import Finding

_TOKEN = re.compile(r"[А-Яа-яЁё]+|[^\s]")
_CYRILLIC = re.compile(r"[А-Яа-яЁё]+\Z")
# Inflected forms are explicit to avoid stemming ordinary words into names.
_NAMES = frozenset(
    form
    for row in (
        "иван ивана ивану иваном иване", "пётр пётра пётру пётром пётре",
        "петр петра петру петром петре", "александр александра александру александром александре",
        "александра александры александре александру александрой",
        "мария марии марию марией", "анна анны анне анну анной",
        "сергей сергея сергею сергеем сергее", "алексей алексея алексею алексеем алексее",
        "дмитрий дмитрия дмитрию дмитрием дмитрии", "елена елены елене елену еленой",
        "ольга ольги ольге ольгу ольгой", "наталья натальи наталье наталью натальей",
        "андрей андрея андрею андреем андрее", "михаил михаила михаилу михаилом михаиле",
        "екатерина екатерины екатерине екатерину екатериной",
        "ирина ирины ирине ирину ириной", "николай николая николаю николаем николае",
        "татьяна татьяны татьяне татьяну татьяной",
    )
    for form in row.split()
)
_SURNAME_ENDINGS = (
    "ов", "ев", "ёв", "ин", "ын", "ова", "ева", "ёва", "ина", "ына",
    "ова", "ева", "овой", "евой", "ину", "овой", "овым", "евым", "иным",
    "ова", "ову", "ове", "ева", "еву", "еве", "ина", "ину", "ине",
    "ский", "ская", "ского", "скому", "ским", "ской", "скую",
    "цкий", "цкая", "цкого", "цкому", "цким", "цкой", "цкую",
    "енко", "ук", "юк", "ишвили", "адзе",
)
_PATRONYMIC_ENDINGS = (
    "ович", "евич", "ич", "овича", "евича", "овичу", "евичу", "овичем", "евичем",
    "овна", "евна", "ична", "овны", "евны", "ичны", "овне", "евне", "ичне",
    "овну", "евну", "ичну", "овной", "евной", "ичной",
)
_EXCLUDED = frozenset({
    "подготовь", "ромашка", "москва", "компания", "город", "директор",
    "улица", "продукт", "новый", "новая", "глава", "общество",
})


@dataclass(frozen=True, slots=True)
class Token:
    text: str
    start: int
    end: int

    @property
    def lower(self) -> str:
        return self.text.lower()


def _surname(token: Token) -> bool:
    return (
        len(token.text) >= 4 and bool(_CYRILLIC.fullmatch(token.text))
        and token.lower not in _EXCLUDED and token.lower.endswith(_SURNAME_ENDINGS)
        and not token.lower.endswith(_PATRONYMIC_ENDINGS)
    )


def _patronymic(token: Token) -> bool:
    return len(token.text) >= 6 and token.lower.endswith(_PATRONYMIC_ENDINGS)


def validated_model_name(value: str) -> bool:
    tokens = [Token(m.group(), m.start(), m.end()) for m in _TOKEN.finditer(value)]
    if len(tokens) == 2:
        first, second = tokens
        # A model prediction also needs a plausible surname and title case.
        surname = _surname(second) or (
            len(second.text) >= 5 and second.lower.endswith(("ой", "ых", "их"))
        )
        return (
            bool(_CYRILLIC.fullmatch(first.text)) and first.text[0].isupper()
            and not first.lower.endswith("ь") and first.lower not in _EXCLUDED
            and second.lower not in _EXCLUDED and surname
        )
    return (
        len(tokens) == 3 and bool(_CYRILLIC.fullmatch(tokens[0].text))
        and tokens[0].lower not in _EXCLUDED
        and ((_patronymic(tokens[1]) and _surname(tokens[2]))
             or (_surname(tokens[0]) and _patronymic(tokens[2])))
    )


def _initial(tokens: list[Token], index: int) -> bool:
    return (
        index + 1 < len(tokens) and len(tokens[index].text) == 1
        and bool(_CYRILLIC.fullmatch(tokens[index].text)) and tokens[index + 1].text == "."
        and tokens[index].end == tokens[index + 1].start
    )


def person_rules(text: str) -> list[Finding]:
    tokens = [Token(m.group(), m.start(), m.end()) for m in _TOKEN.finditer(text)]
    contexts = {word.lower() for word in settings.DLP_PERSON_CONTEXT_WORDS}
    findings: list[Finding] = []
    for i, first in enumerate(tokens):
        # Each rule contributes its own span. Overlap handling belongs to masking.
        ends: set[int] = set()
        if _surname(first) and _initial(tokens, i + 1):
            ends.add(i + 2)
            if _initial(tokens, i + 3):
                ends.add(i + 4)
        if _initial(tokens, i) and i + 2 < len(tokens) and _surname(tokens[i + 2]):
            ends.add(i + 2)
        if (_initial(tokens, i) and _initial(tokens, i + 2)
                and i + 4 < len(tokens) and _surname(tokens[i + 4])):
            ends.add(i + 4)
        if i + 1 < len(tokens):
            second = tokens[i + 1]
            pair = (first.lower in _NAMES and _surname(second)) or (
                _surname(first) and second.lower in _NAMES
            ) or (first.lower in _NAMES and _patronymic(second))
            # Context permits a surname without a common suffix, with a known given name.
            contextual = (
                i > 0 and tokens[i - 1].text in {":", "."} and i > 1
                and tokens[i - 2].lower in contexts
            ) or (i > 0 and tokens[i - 1].lower in contexts)
            if contextual and (first.lower in _NAMES or (
                bool(_CYRILLIC.fullmatch(first.text)) and first.text[0].isupper()
                and len(first.text) >= 2 and first.lower not in _EXCLUDED
            )):
                pair |= (
                    bool(_CYRILLIC.fullmatch(second.text)) and second.text[0].isupper()
                    and second.lower not in _EXCLUDED and second.lower not in contexts
                )
            if pair:
                ends.add(i + 1)
                if i + 2 < len(tokens) and (
                    _patronymic(tokens[i + 2])
                    or (_patronymic(second) and _surname(tokens[i + 2]))
                ):
                    ends.add(i + 2)
            if _patronymic(second) and i + 2 < len(tokens) and _surname(tokens[i + 2]):
                if first.lower in _NAMES or (first.text[0].isupper() and _CYRILLIC.fullmatch(first.text)):
                    ends.add(i + 2)
            if _surname(first) and i + 2 < len(tokens) and _patronymic(tokens[i + 2]):
                if second.lower in _NAMES:
                    ends.add(i + 2)
        for end in sorted(ends):
            start_char, end_char = first.start, tokens[end].end
            value = text[start_char:end_char]
            if "\n" not in value:
                findings.append(Finding("person", start_char, end_char - start_char, value))
    return longest_person_findings(findings)


def longest_person_findings(findings: list[Finding]) -> list[Finding]:
    """Keep maximal spans; retain distinct, partially overlapping names."""
    result: list[Finding] = []
    end = -1
    for finding in sorted(findings, key=lambda f: (f.start, -f.length)):
        if finding.end > end:
            result.append(finding)
            end = finding.end
    return result
