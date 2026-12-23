from __future__ import annotations

import re
from dataclasses import dataclass

_WORD_LEFT = r"(?<!\w)"
_WORD_RIGHT = r"(?!\w)"


def _normalize(text: str) -> str:
    """Unify ё/е so 'Запрещённый' and 'Запрещенный' match the same term."""
    return text.replace("ё", "е").replace("Ё", "Е")


@dataclass(frozen=True)
class Blacklist:
    """Compiled matcher for forbidden counterparties.

    Matching is case-insensitive, whole-word, with ё→е normalization.
    Stateless and thread-safe (compiled regexes are immutable).
    """
    patterns: tuple[re.Pattern[str], ...]

    @classmethod
    def empty(cls) -> "Blacklist":
        return cls(patterns=())

    @classmethod
    def from_terms(cls, terms: list[str]) -> "Blacklist":
        patterns: list[re.Pattern[str]] = []
        for raw in terms:
            term = _normalize((raw or "").strip())
            if not term:
                continue
            pattern = re.compile(
                _WORD_LEFT + re.escape(term) + _WORD_RIGHT,
                re.IGNORECASE,  # str patterns are Unicode by default in Py3
            )
            patterns.append(pattern)
        return cls(patterns=tuple(patterns))

    def count_matches(self, text: str) -> int:
        """Total occurrences across all terms in the given text."""
        if not text:
            return 0
        normalized = _normalize(text)
        total = 0
        for pattern in self.patterns:
            total += len(pattern.findall(normalized))
        return total