"""Evaluate exact character spans in a local, annotated JSONL validation set."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.detector.address import detect_address
from app.detector.person import person_recognizer

TYPES = ("person", "address")


def evaluate(path: Path, types: list[str]) -> dict[str, dict[str, float | int]]:
    if "person" in types:
        person_recognizer.load()
        if not person_recognizer.loaded:
            raise ValueError("model unavailable")
    totals = {kind: {"tp": 0, "fp": 0, "fn": 0} for kind in types}
    examples = 0
    with path.open(encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            text = row["text"]
            if not isinstance(text, str) or not isinstance(row["entities"], list):
                raise ValueError("invalid input")
            gold: set[tuple[str, int, int]] = set()
            for entity in row["entities"]:
                kind, start, end = entity["type"], entity["start"], entity["end"]
                if (kind not in TYPES or type(start) is not int or type(end) is not int
                        or not 0 <= start < end <= len(text)):
                    raise ValueError("invalid annotation")
                if kind in types:
                    gold.add((kind, start, end))
            found = []
            if "person" in types:
                found.extend(person_recognizer.detect(text))
            if "address" in types:
                found.extend(detect_address(text))
            predicted = {(f.type, f.start, f.end) for f in found}
            examples += 1
            for kind in types:
                expected = {item for item in gold if item[0] == kind}
                actual = {item for item in predicted if item[0] == kind}
                totals[kind]["tp"] += len(expected & actual)
                totals[kind]["fp"] += len(actual - expected)
                totals[kind]["fn"] += len(expected - actual)
    if not examples:
        raise ValueError("empty input")
    result: dict[str, dict[str, float | int]] = {}
    for kind, counts in totals.items():
        tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        result[kind] = {
            "examples": examples, **counts, "precision": precision, "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("validation_jsonl", type=Path)
    parser.add_argument("--types", nargs="+", choices=TYPES, default=list(TYPES))
    args = parser.parse_args()
    try:
        result = evaluate(args.validation_jsonl, list(dict.fromkeys(args.types)))
    except Exception:
        # Exceptions can include source text or paths. Never print them.
        print("Evaluation failed. Check local model and JSONL annotations.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
