
"""
Пайплайн проверки пакета фрагментов:
детекторы → чёрный список → маскирование.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from app.detector.engine import detect_all
from app.detector.masking import mask_package
from app.detector.models import Finding


def _normalize_name(value: str) -> str:
    """Нормализация названия контрагента."""
    return " ".join(value.casefold().split())


def _load_blacklist() -> set[str]:
    """Загружает список запрещённых контрагентов."""
    config_path = (
        Path(__file__).resolve().parents[2]
        / "config"
        / "blacklist.yaml"
    )

    if not config_path.exists():
        return set()

    with config_path.open("r", encoding="utf-8") as file:
        config = yaml.safe_load(file) or {}

    entries = config.get("blacklisted_counterparties", [])

    return {
        _normalize_name(item["normalized_name"])
        for item in entries
        if isinstance(item, dict)
        and isinstance(item.get("normalized_name"), str)
    }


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

    blacklist = _load_blacklist()

    blocked_count = sum(
        1
        for fragment in fragments
        if _normalize_name(fragment.get("text", "")) in blacklist
    )

    if blocked_count:
        return {
            "verdict": "block",
            "fragments": [],
            "incident": {
                "detected": True,
                "entity_counts": {"counterparty": blocked_count},
            },
        }

    findings = _findings_for_fragments(fragments)

    return mask_package(fragments, findings)


def decide_verdict(text: str) -> dict[str, Any]:
    """Совместимость со старыми unit-тестами на один текст."""

    result = decide_fragments([{"id": "f1", "text": text}])

    masked = (
        result["fragments"][0]["text"]
        if result["fragments"]
        else ""
    )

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
