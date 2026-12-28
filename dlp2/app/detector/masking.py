"""
Маскирование пакета фрагментов (K2).

- единое пространство плейсхолдеров на request_id;
- одинаковое значение одного типа -> один плейсхолдер;
- замена только по позициям;
- пересечения: закрываем весь общий участок одним плейсхолдером;
- существующие {{DLP_...}} сохраняем, если в них нет найденных данных;
- после замены исходных значений не должно остаться.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from app.detector.models import Finding

TYPE_PRIORITY: dict[str, int] = {
    "card": 100,
    "bank_account": 90,
    "snils": 80,
    "inn": 70,
    "ogrnip": 60,
    "mhi_number": 50,
    "phone": 40,
    "email": 30,
    "api_key": 20,
    "vin": 15,
    "mac_address": 10,
    "ip_address": 5,
}

PLACEHOLDER_RE = re.compile(r"\{\{DLP_[A-Z0-9_]+\}\}")


@dataclass(frozen=True, slots=True)
class ResolvedSpan:
    """Replacement extent and the original winning finding have separate identities."""

    start: int
    end: int
    winner: Finding


@dataclass(frozen=True, slots=True)
class FragmentFinding:
    fragment_id: str
    finding: ResolvedSpan


def _overlaps(a: Finding, b: Finding) -> bool:
    return a.start < b.end and b.start < a.end


def _overlap_groups(findings: list[Finding]) -> Iterator[list[Finding]]:
    group: list[Finding] = []
    start = end = 0
    for finding in sorted(findings, key=lambda f: (f.start, -f.length)):
        if group and not (finding.start < end and start < finding.end):
            yield group
            group = []
        if not group:
            start, end = finding.start, finding.end
        else:
            end = max(end, finding.end)
        group.append(finding)
    if group:
        yield group


def resolve_overlaps(findings: list[Finding]) -> list[Finding]:
    """Объединяет пересечения; тип у более длинной находки."""
    if not findings:
        return []
    result: list[Finding] = []
    for group in _overlap_groups(findings):
        start = min(x.start for x in group)
        end = max(x.end for x in group)
        winner = max(group, key=lambda x: (x.length, TYPE_PRIORITY.get(x.type, 0)))
        result.append(
            Finding(type=winner.type, start=start, length=end - start, value=winner.value)
        )
    return result


def resolve_overlaps_with_text(text: str, findings: list[Finding]) -> list[ResolvedSpan]:
    """Объединяет позиции, сохраняя значение победителя для плейсхолдера."""
    if not findings:
        return []
    result: list[ResolvedSpan] = []
    for group in _overlap_groups(findings):
        start = min(x.start for x in group)
        end = max(x.end for x in group)
        winner = max(group, key=lambda x: (x.length, TYPE_PRIORITY.get(x.type, 0)))
        result.append(ResolvedSpan(start, end, winner))
    return result


def _existing_placeholders(texts: list[str]) -> set[str]:
    found: set[str] = set()
    for text in texts:
        found.update(PLACEHOLDER_RE.findall(text))
    return found


def _make_placeholder(entity_type: str, index: int, used: set[str]) -> str:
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
) -> dict[str, Any]:
    # Собираем найденные значения из всех фрагментов пакета.
    types: dict[str, str] = {}

    for fragment in fragments:
        for hit in findings_by_fragment.get(fragment["id"], []):
            if hit.value:
                types.setdefault(hit.value, hit.type)

    # Ищем только отдельные значения, исключая части слов и чисел.
    repeats = {
        value: re.compile(rf"(?<!\w){re.escape(value)}(?!\w)")
        for value in types
    }

    cleaned: dict[str, list[ResolvedSpan]] = {}

    for frag in fragments:
        fid = frag["id"]
        text = frag.get("text", "")
        raw = list(findings_by_fragment.get(fid, []))

        # Запоминаем позиции, уже найденные детекторами.
        known = {(hit.start, hit.end) for hit in raw}

        # Ищем повторы обнаруженных значений в текущем фрагменте.
        for value, pattern in repeats.items():
            for match in pattern.finditer(text):
                if match.span() not in known:
                    raw.append(
                        Finding(
                            type=types[value],
                            start=match.start(),
                            length=len(value),
                            value=value,
                        )
                    )

        # Обрабатываем пересечения исходных находок и повторов.
        cleaned[fid] = resolve_overlaps_with_text(text, raw)

    all_findings: list[FragmentFinding] = []
    for frag in fragments:
        fid = frag["id"]
        for finding in cleaned[fid]:
            all_findings.append(FragmentFinding(fragment_id=fid, finding=finding))

    if not all_findings:
        return {
            "verdict": "allow",
            "fragments": [{"id": f["id"], "text": f.get("text", "")} for f in fragments],
            "incident": {"detected": False, "entity_counts": {}},
        }

    value_to_placeholder: dict[tuple[str, str], str] = {}
    type_counters: dict[str, int] = {}
    used_tokens = _existing_placeholders([f.get("text", "") for f in fragments])
    entity_counts: dict[str, int] = {}

    for item in all_findings:
        f = item.finding
        key = (f.winner.type, f.winner.value)
        if key not in value_to_placeholder:
            type_counters[f.winner.type] = type_counters.get(f.winner.type, 0) + 1
            value_to_placeholder[key] = _make_placeholder(
                f.winner.type, type_counters[f.winner.type], used_tokens
            )
        entity_counts[f.winner.type] = entity_counts.get(f.winner.type, 0) + 1

    text_by_id = {f["id"]: f.get("text", "") for f in fragments}
    findings_for_replace: dict[str, list[tuple[ResolvedSpan, str]]] = {}

    for item in all_findings:
        fid = item.fragment_id
        placeholder = value_to_placeholder[
            (item.finding.winner.type, item.finding.winner.value)
        ]
        findings_for_replace.setdefault(fid, []).append((item.finding, placeholder))

    masked_fragments: list[dict[str, str]] = []
    for frag in fragments:
        fid = frag["id"]
        text = text_by_id[fid]
        replacements = findings_for_replace.get(fid, [])
        replacements.sort(key=lambda x: x[0].start, reverse=True)
        for finding, placeholder in replacements:
            text = text[: finding.start] + placeholder + text[finding.end :]
        masked_fragments.append({"id": fid, "text": text})

    # Итоговая проверка использует те же границы,
    # что и поиск повторных значений.
    for frag in masked_fragments:
        for pattern in repeats.values():
            if pattern.search(frag["text"]):
                raise RuntimeError(
                    "masking integrity error: original value remains after replacement"
                )

    return {
        "verdict": "mask",
        "fragments": masked_fragments,
        "incident": {"detected": True, "entity_counts": entity_counts},
    }
