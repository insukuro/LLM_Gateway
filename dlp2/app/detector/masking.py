"""
Маскирование пакета фрагментов (K2).

- единое пространство плейсхолдеров на request_id;
- одинаковое значение одного типа -> один плейсхолдер;
- замена только по позициям;
- пересечения: закрываем весь общий участок одним плейсхолдером;
- уже существующие {{DLP_...}} не изменяем;
- после замены исходных значений не должно остаться.
"""

from __future__ import annotations

import re
import uuid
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
class FragmentFinding:
    fragment_id: str
    finding: Finding


def _overlaps(a: Finding, b: Finding) -> bool:
    return a.start < b.end and b.start < a.end


def resolve_overlaps(findings: list[Finding]) -> list[Finding]:
    """Объединяет пересечения; тип у более длинной находки."""
    if not findings:
        return []
    ordered = sorted(findings, key=lambda f: (f.start, -f.length))
    clusters: list[list[Finding]] = []
    for f in ordered:
        if not clusters:
            clusters.append([f])
            continue
        cur_start = min(x.start for x in clusters[-1])
        cur_end = max(x.end for x in clusters[-1])
        if f.start < cur_end and cur_start < f.end:
            clusters[-1].append(f)
        else:
            clusters.append([f])
    result: list[Finding] = []
    for group in clusters:
        start = min(x.start for x in group)
        end = max(x.end for x in group)
        winner = max(group, key=lambda x: (x.length, TYPE_PRIORITY.get(x.type, 0)))
        result.append(
            Finding(type=winner.type, start=start, length=end - start, value=winner.value)
        )
    return result


def resolve_overlaps_with_text(text: str, findings: list[Finding]) -> list[Finding]:
    """Как resolve_overlaps, value = весь закрытый участок текста."""
    if not findings:
        return []
    ordered = sorted(findings, key=lambda f: (f.start, -f.length))
    clusters: list[list[Finding]] = []
    for f in ordered:
        if not clusters:
            clusters.append([f])
            continue
        cur_start = min(x.start for x in clusters[-1])
        cur_end = max(x.end for x in clusters[-1])
        if f.start < cur_end and cur_start < f.end:
            clusters[-1].append(f)
        else:
            clusters.append([f])
    result: list[Finding] = []
    for group in clusters:
        start = min(x.start for x in group)
        end = max(x.end for x in group)
        winner = max(group, key=lambda x: (x.length, TYPE_PRIORITY.get(x.type, 0)))
        result.append(
            Finding(type=winner.type, start=start, length=end - start, value=text[start:end])
        )
    return result


def _placeholder_spans(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in PLACEHOLDER_RE.finditer(text)]


def _inside_placeholder(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    for ps, pe in spans:
        if start >= ps and end <= pe:
            return True
    return False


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
    cleaned: dict[str, list[Finding]] = {}
    for frag in fragments:
        fid = frag["id"]
        text = frag.get("text", "")
        raw = findings_by_fragment.get(fid, [])
        ph_spans = _placeholder_spans(text)
        filtered = [
            f for f in raw
            if not _inside_placeholder(f.start, f.end, ph_spans)
        ]
        cleaned[fid] = resolve_overlaps_with_text(text, filtered)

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
        key = (f.type, f.value)
        if key not in value_to_placeholder:
            type_counters[f.type] = type_counters.get(f.type, 0) + 1
            value_to_placeholder[key] = _make_placeholder(
                f.type, type_counters[f.type], used_tokens
            )
        entity_counts[f.type] = entity_counts.get(f.type, 0) + 1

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
        replacements.sort(key=lambda x: x[0].start, reverse=True)
        for finding, placeholder in replacements:
            text = text[: finding.start] + placeholder + text[finding.end :]
        masked_fragments.append({"id": fid, "text": text})

    original_values = [
        finding.value
        for frag in fragments
        for finding in findings_by_fragment.get(frag["id"], [])
        if finding.value and not _inside_placeholder(
            finding.start, finding.end, _placeholder_spans(frag["text"])
        )
    ]
    for frag in masked_fragments:
        for value in original_values:
            if value and value in frag["text"]:
                raise RuntimeError(
                    "masking integrity error: original value remains after replacement"
                )

    return {
        "verdict": "mask",
        "fragments": masked_fragments,
        "incident": {"detected": True, "entity_counts": entity_counts},
    }
