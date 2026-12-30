from __future__ import annotations

from app.domain.filters import Match


def apply_masks(text: str, matches: list[Match]) -> tuple[str, dict[str, int]]:
    if not matches:
        return text, {}

    token_by_key: dict[str, str] = {}
    counters: dict[str, int] = {}
    counts: dict[str, int] = {}
    ordered = sorted(matches, key=lambda m: m.start)

    parts: list[str] = []
    last = 0
    for m in ordered:
        key = m.normalized or m.value
        if key not in token_by_key:
            counters[m.entity_type] = counters.get(m.entity_type, 0) + 1
            token_by_key[key] = f"[{m.entity_type}_{counters[m.entity_type]}]"
        token = token_by_key[key]
        parts.append(text[last:m.start])
        parts.append(token)
        last = m.end
        counts[m.entity_type] = counts.get(m.entity_type, 0) + 1
    parts.append(text[last:])

    return "".join(parts), counts