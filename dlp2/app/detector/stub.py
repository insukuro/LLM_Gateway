
"""Synthetic MVP detector. It never logs or persists source values."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

import yaml

BLACKLIST_PATH = Path(__file__).resolve().parents[2] / "config" / "blacklist.yaml"
EMAIL_PATTERN = re.compile(
    r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
)


def _load_blacklist() -> list[dict[str, str]]:
    if not BLACKLIST_PATH.exists():
        return []
    with BLACKLIST_PATH.open(encoding="utf-8") as file:
        data = yaml.safe_load(file) or {}
    return data.get("blacklisted_counterparties", [])


def _normalize(text: str) -> str:
    return " ".join(text.lower().split())


def _make_placeholder(entity_type: str, index: int) -> str:
    random_part = uuid.uuid4().hex[:4].upper()
    return f"{{{{DLP_{entity_type.upper()}_{index:03d}_{random_part}}}}}"


def decide_verdict(text: str) -> dict[str, Any]:
    """Compatibility helper for existing detector unit tests."""
    normalized = _normalize(text)

    for item in _load_blacklist():
        name = item.get("normalized_name", "")
        if name and name in normalized:
            return {
                "verdict": "block",
                "masked_text": None,
                "placeholder_map": {},
                "incident": {
                    "detected": True,
                    "entity_counts": {"organization": 1},
                    "policy_ids": [
                        item.get("policy_id", "COUNTERPARTY_BLACKLIST")
                    ],
                    "blocked_entity_types": ["organization"],
                },
                "block_reason_code": "BLACKLISTED_COUNTERPARTY",
            }

    emails = EMAIL_PATTERN.findall(text)
    masked_text = text
    placeholder_map: dict[str, dict[str, str]] = {}

    for index, email in enumerate(emails, start=1):
        placeholder = _make_placeholder("email", index)
        masked_text = masked_text.replace(email, placeholder, 1)
        placeholder_map[placeholder] = {
            "type": "email",
            "original_value": email,
        }

    counts = {"email": len(emails)} if emails else {}
    return {
        "verdict": "mask" if emails else "allow",
        "masked_text": masked_text,
        "placeholder_map": placeholder_map,
        "incident": {
            "detected": bool(emails),
            "entity_counts": counts,
            "policy_ids": ["PII_MASK"] if emails else [],
            "blocked_entity_types": [],
        },
        "block_reason_code": None,
    }


def decide_fragments(fragments: list[dict[str, str]]) -> dict[str, Any]:
    """Apply the synthetic policy to each ordered K2 fragment."""
    results = [
        (fragment, decide_verdict(fragment["text"]))
        for fragment in fragments
    ]

    counts: dict[str, int] = {}
    for _, result in results:
        for entity_type, count in result["incident"]["entity_counts"].items():
            counts[entity_type] = counts.get(entity_type, 0) + count

    if any(result["verdict"] == "block" for _, result in results):
        return {
            "verdict": "block",
            "fragments": [],
            "incident": {"detected": True, "entity_counts": counts},
        }

    output = [
        {"id": fragment["id"], "text": result["masked_text"]}
        for fragment, result in results
    ]
    detected = any(result["incident"]["detected"] for _, result in results)

    return {
        "verdict": "mask" if detected else "allow",
        "fragments": output,
        "incident": {"detected": detected, "entity_counts": counts},
    }
