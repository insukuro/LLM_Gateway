from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Match:
    start: int
    end: int
    entity_type: str
    value: str
    normalized: str | None = None   # для дедупликации разных форматов одного значения


class Filter(Protocol):
    """Любой детектор (regex, NER, что угодно) возвращает список Match."""
    entity_type: str

    def find(self, text: str) -> list[Match]: ...


class RegexFilter:
    """Precompiled regex → Match[]."""

    def __init__(
        self,
        entity_type: str,
        pattern: re.Pattern[str],
        *,
        normalizer: callable | None = None,
    ):
        self.entity_type = entity_type
        self._pattern = pattern
        self._normalize = normalizer or (lambda s: s.lower())

    def find(self, text: str) -> list[Match]:
        return [
            Match(
                start=m.start(),
                end=m.end(),
                entity_type=self.entity_type,
                value=m.group(0),
                normalized=self._normalize(m.group(0)),
            )
            for m in self._pattern.finditer(text)
        ]