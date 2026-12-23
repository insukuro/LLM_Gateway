from __future__ import annotations

from app.domain.filters import Filter, Match


def run_filters(filters: list[Filter], text: str) -> list[Match]:
    """Все матчи со всех фильтров + разрешение пересечений."""
    all_matches: list[Match] = []
    for f in filters:
        all_matches.extend(f.find(text))
    return resolve_overlaps(all_matches)


def resolve_overlaps(matches: list[Match]) -> list[Match]:
    """Leftmost-longest: побеждает раньше начавшийся; при равном старте — длинный.

    Детерминированный tie-breaker: при равенстве (start, end) — по entity_type.
    Такой же принцип был в dlp_ver1, чтобы поведение было предсказуемым.
    """
    if not matches:
        return []
    ordered = sorted(matches, key=lambda m: (m.start, -m.end, m.entity_type))
    result: list[Match] = []
    last_end = 0
    for m in ordered:
        if m.start >= last_end:
            result.append(m)
            last_end = m.end
    return result