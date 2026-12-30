from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Protocol


@dataclass(frozen=True)
class Match:
    start: int
    end: int
    entity_type: str
    value: str
    normalized: str | None = None


class Filter(Protocol):
    entity_type: str

    def find(self, text: str) -> list[Match]: ...


class RegexFilter:
    def __init__(
        self,
        entity_type: str,
        pattern: re.Pattern[str],
        *,
        normalizer: Callable[[str], str] | None = None,
        validator: Callable[[re.Match[str]], bool] | None = None,
    ) -> None:
        self.entity_type = entity_type
        self._pattern = pattern
        self._normalizer = normalizer or (lambda s: s.lower())
        self._validator = validator

    def find(self, text: str) -> list[Match]:
        out: list[Match] = []
        for m in self._pattern.finditer(text):
            if self._validator is not None and not self._validator(m):
                continue
            value = m.group(0)
            out.append(
                Match(
                    start=m.start(),
                    end=m.end(),
                    entity_type=self.entity_type,
                    value=value,
                    normalized=self._normalizer(value),
                )
            )
        return out