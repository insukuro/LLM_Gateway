from __future__ import annotations

from dataclasses import dataclass

from app.domain.blacklist import Blacklist
from app.domain.filters import Filter
from app.domain.masking import apply_masks
from app.domain.suite import run_filters
from app.domain.types import Verdict


@dataclass(frozen=True)
class ProcessOutcome:
    verdict: Verdict
    fragments: tuple[dict[str, str], ...]
    detected: bool
    entity_counts: dict[str, int]


class CheckProcessor:
    def __init__(self, *, blacklist: Blacklist, filters: list[Filter]) -> None:
        self._blacklist = blacklist
        self._filters = filters

    def process(self, fragments: list[dict[str, str]]) -> ProcessOutcome:
        # 1. Blacklist → block (short-circuit, fragments=[])
        bl_count = sum(self._blacklist.count_matches(f["text"]) for f in fragments)
        if bl_count > 0:
            return ProcessOutcome(
                verdict=Verdict.BLOCK,
                fragments=(),
                detected=True,
                entity_counts={"BLACKLIST": bl_count},
            )

        # 2. Regex suite (потом добавится NER — в тот же _detect)
        masked, counts = self._detect_and_mask(fragments)
        if not counts:
            return ProcessOutcome(
                verdict=Verdict.ALLOW,
                fragments=tuple(fragments),
                detected=False,
                entity_counts={},
            )
        return ProcessOutcome(
            verdict=Verdict.MASK,
            fragments=tuple(masked),
            detected=True,
            entity_counts=counts,
        )

    def _detect_and_mask(
        self, fragments: list[dict[str, str]]
    ) -> tuple[list[dict[str, str]], dict[str, int]]:
        results: list[dict[str, str]] = []
        total_counts: dict[str, int] = {}

        for frag in fragments:
            text = frag["text"]
            matches = run_filters(self._filters, text)
            if not matches:
                results.append({"id": frag["id"], "text": text})
                continue
            masked_text, frag_counts = apply_masks(text, matches)
            results.append({"id": frag["id"], "text": masked_text})
            for k, v in frag_counts.items():
                total_counts[k] = total_counts.get(k, 0) + v

        return results, total_counts