import json
from collections import Counter
from pathlib import Path

import pytest

from app.detector import engine
from app.detector.stub import decide_fragments
from scripts import evaluate_corpus as quality

SHARED = Path(__file__).parent / "fixtures" / "shared_phone_email.json"
EXAMPLES = json.loads(SHARED.read_text(encoding="utf-8"))["examples"]


def check(kind):
    corpus = {part: quality.load(part) for part in quality.PARTS}
    tuning, validation = (
        quality.evaluate(corpus[part]).get(kind, quality.Score()) for part in quality.PARTS
    )
    return quality.problems(kind, quality.add(tuning, validation), validation, 240)


def test_every_type_has_enough_examples():
    rows = quality.load("tuning")
    counts = Counter((row["target"], row["kind"]) for row in rows)
    for kind in quality.GROUP_OF:
        assert counts[kind, "positive"] >= 5, kind
        assert counts[kind, "negative"] >= 5, kind
    assert counts["phone", "positive"] >= 15
    assert counts["email", "positive"] >= 10
    assert counts[None, "clean"] >= 10


def test_parts_do_not_share_texts():
    texts = [
        {tuple(f["text"] for f in row["fragments"]) for row in quality.load(part)}
        for part in quality.PARTS
    ]
    assert not texts[0] & texts[1]


@pytest.mark.parametrize("kind", ["email", "phone", "inn"])
def test_broken_detector_fails_threshold(monkeypatch, kind):
    assert check(kind) == []
    monkeypatch.setattr(engine, f"detect_{kind}", lambda text: [])
    assert check(kind)


def test_adjacent_values_have_exact_spans():
    text = "+7 900 000-00-06 +7 900 000-00-07"
    assert quality.replaced_spans([{"id": "f1", "text": text}]) == {
        ("f1", "phone", 0, 16),
        ("f1", "phone", 17, 33),
    }


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda item: item["name"])
def test_shared_examples(example):
    fragments = example["request"]["fragments"]
    expected = example["expected"]
    result = decide_fragments(fragments)
    assert result["verdict"] == expected["verdict"]
    assert result["incident"]["entity_counts"] == expected["entity_counts"]
    assert [item["id"] for item in result["fragments"]] == expected["fragment_ids"]
    if expected.get("fragments_unchanged"):
        assert result["fragments"] == fragments
    for value in expected.get("absent_values", []):
        assert all(value not in item["text"] for item in result["fragments"])
