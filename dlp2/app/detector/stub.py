"""
Пайплайн проверки пакета фрагментов:
детекторы → разрешение пересечений → маскирование.
Block и чёрный список удалены.
"""

from __future__ import annotations

from typing import Any

from app.detector.engine import detect_all
from app.detector.masking import mask_package
from app.detector.models import Finding


def _findings_for_fragments(
    fragments: list[dict[str, str]],
) -> dict[str, list[Finding]]:
    result: dict[str, list[Finding]] = {}
    for frag in fragments:
        fid = frag["id"]
        text = frag.get("text", "")
        result[fid] = detect_all(text)
    return result


def decide_fragments(fragments: list[dict[str, str]]) -> dict[str, Any]:
    """Главная точка входа для API / тестов."""
    findings = _findings_for_fragments(fragments)
    return mask_package(fragments, findings)


def decide_verdict(text: str) -> dict[str, Any]:
    """Совместимость со старыми unit-тестами на один текст."""
    result = decide_fragments([{"id": "f1", "text": text}])
    # Приводим к упрощённому виду для старых тестов
    masked = result["fragments"][0]["text"] if result["fragments"] else ""
    return {
        "verdict": result["verdict"],
        "masked_text": masked if result["verdict"] != "block" else None,
        "placeholder_map": {},
        "incident": {
            "detected": result["incident"]["detected"],
            "entity_counts": result["incident"]["entity_counts"],
            "policy_ids": [],
            "blocked_entity_types": [],
        },
        "block_reason_code": None,
    }