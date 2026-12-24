"""
Маскирование пакета фрагментов (K2).

Единое пространство плейсхолдеров на один request_id:
- одинаковое значение одного типа → один плейсхолдер;
- разные значения → разные плейсхолдеры;
- замена только по позициям находок;
- entity_counts считает все вхождения.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from app.detector.models import Finding

# Чем выше число, тем «строже» тип (при равной длине побеждает больший приоритет)
TYPE_PRIORITY: dict[str, int] = {
    "phone": 20,
    "email": 10,
}

PLACEHOLDER_RE = re.compile(r"\{\{DLP_[A-Z0-9_]+\}\}")


@dataclass(frozen=True, slots=True)
class FragmentFinding:
    """Находка с привязкой к фрагменту."""
    fragment_id: str
    finding: Finding


def _overlaps(a: Finding, b: Finding) -> bool:
    return a.start < b.end and b.start < a.end


def resolve_overlaps(findings: list[Finding]) -> list[Finding]:
    """
    Правило пересечений:
    1) побеждает более длинная находка;
    2) при равной длине — тип с большим TYPE_PRIORITY.
    """
    if not findings:
        return []

    ordered = sorted(
        findings,
        key=lambda f: (-f.length, -TYPE_PRIORITY.get(f.type, 0), f.start),
    )
    accepted: list[Finding] = []
    for candidate in ordered:
        if any(_overlaps(candidate, kept) for kept in accepted):
            continue
        accepted.append(candidate)

    return sorted(accepted, key=lambda f: f.start)


def _existing_placeholders(texts: list[str]) -> set[str]:
    found: set[str] = set()
    for text in texts:
        found.update(PLACEHOLDER_RE.findall(text))
    return found


def _make_placeholder(entity_type: str, index: int, used: set[str]) -> str:
    """Генерирует уникальный плейсхолдер, не пересекающийся с уже существующими."""
    type_upper = entity_type.upper()
    while True:
        random_part = uuid.uuid4().hex[:4].upper()
        token = f"{{{{DLP_{type_upper}_{index:03d}_{random_part}}}}}"
        if token not in used:
            used.add(token)
            return token


def mask_package(
    fragments: list[dict[str, str]],
    findings_by_fragment: dict[str, list[Finding]],
) -> dict:
    """
    Маскирует весь пакет.

    fragments: [{"id": "...", "text": "..."}, ...]
    findings_by_fragment: {fragment_id: [Finding, ...]}

    Возвращает:
    {
      "verdict": "allow" | "mask",
      "fragments": [...],
      "incident": {"detected": bool, "entity_counts": {...}}
    }
    """
    # 1. Снимаем пересечения внутри каждого фрагмента
    cleaned: dict[str, list[Finding]] = {}
    for frag in fragments:
        fid = frag["id"]
        cleaned[fid] = resolve_overlaps(findings_by_fragment.get(fid, []))

    # 2. Собираем все находки пакета
    all_findings: list[FragmentFinding] = []
    for frag in fragments:
        fid = frag["id"]
        for finding in cleaned[fid]:
            all_findings.append(FragmentFinding(fragment_id=fid, finding=finding))

    if not all_findings:
        return {
            "verdict": "allow",
            "fragments": [
                {"id": f["id"], "text": f.get("text", "")} for f in fragments
            ],
            "incident": {"detected": False, "entity_counts": {}},
        }

    # 3. Единое пространство плейсхолдеров на пакет
    # ключ: (type, exact value) → placeholder
    value_to_placeholder: dict[tuple[str, str], str] = {}
    type_counters: dict[str, int] = {}
    used_tokens = _existing_placeholders([f.get("text", "") for f in fragments])

    entity_counts: dict[str, int] = {}

    for item in all_findings:
        f = item.finding
        key = (f.type, f.value)
        if key not in value_to_placeholder:
            type_counters[f.type] = type_counters.get(f.type, 0) + 1
            value_to_placeholder[key] = _make_placeholder(
                f.type, type_counters[f.type], used_tokens
            )
        entity_counts[f.type] = entity_counts.get(f.type, 0) + 1

    # 4. Замена по позициям (с конца, чтобы индексы не съезжали)
    text_by_id = {f["id"]: f.get("text", "") for f in fragments}
    findings_for_replace: dict[str, list[tuple[Finding, str]]] = {}

    for item in all_findings:
        fid = item.fragment_id
        placeholder = value_to_placeholder[(item.finding.type, item.finding.value)]
        findings_for_replace.setdefault(fid, []).append((item.finding, placeholder))

    masked_fragments: list[dict[str, str]] = []
    for frag in fragments:
        fid = frag["id"]
        text = text_by_id[fid]
        replacements = findings_for_replace.get(fid, [])
        # с конца к началу
        replacements.sort(key=lambda x: x[0].start, reverse=True)
        for finding, placeholder in replacements:
            text = text[: finding.start] + placeholder + text[finding.end :]
        masked_fragments.append({"id": fid, "text": text})

    return {
        "verdict": "mask",
        "fragments": masked_fragments,
        "incident": {
            "detected": True,
            "entity_counts": entity_counts,
        },
    }