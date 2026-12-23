from __future__ import annotations

from app.domain.filters import Match


def apply_masks(text: str, matches: list[Match]) -> tuple[str, dict[str, int]]:
    """Заменяет матчи на токены [TYPE_N]. Дедуп по normalized value.

    Возвращает (masked_text, entity_counts). Замены — справа налево,
    чтобы не сбить индексы.
    """
    if not matches:
        return text, {}

    token_by_key: dict[str, str] = {}
    counters: dict[str, int] = {}
    replacements: list[tuple[int, int, str]] = []
    counts: dict[str, int] = {}

    for m in matches:
        key = m.normalized or m.value
        if key not in token_by_key:
            counters[m.entity_type] = counters.get(m.entity_type, 0) + 1
            token_by_key[key] = f"[{m.entity_type}_{counters[m.entity_type]}]"
        replacements.append((m.start, m.end, token_by_key[key]))
        counts[m.entity_type] = counts.get(m.entity_type, 0) + 1

    result = text
    for start, end, token in sorted(replacements, key=lambda r: r[0], reverse=True):
        result = result[:start] + token + result[end:]

    return result, counts