"""Точность и полнота по 26 типам на размеченном корпусе.

Проверяется итоговый ответ сервиса после маскирования, а не отдельные детекторы.
Исходные значения в отчёт не попадают: указываются только идентификаторы примеров.

Запуск из каталога dlp2:
    python -m scripts.evaluate_corpus [--output report.md]

Код возврата 1, если включённый тип ниже порога.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import patch

from app.core.config import settings
from app.detector import masking
from app.detector.models import Finding
from app.detector.person import person_recognizer
from app.detector.stub import decide_fragments

CORPUS = Path(__file__).resolve().parents[1] / "tests" / "corpus"
PARTS = ("tuning", "validation")

GROUPS = {
    1: ("email", "phone"),
    2: (
        "card", "snils", "inn", "ogrnip", "mhi_number", "bank_account",
        "ip_address", "mac_address", "vin", "api_key",
    ),
    3: (
        "internal_passport", "international_passport", "driving_license", "login",
        "password", "date", "birth_certificate", "military_id", "vehicle_sts",
        "vehicle_pts", "mtpl", "employment_book",
    ),
    4: ("person", "address"),
}
GROUP_OF = {kind: group for group, kinds in GROUPS.items() for kind in kinds}

# Пороги — внутреннее предложение команды, они не утверждены.
# В документе типов нет порога полноты для групп 2 и 3. Он добавлен здесь,
# иначе детектор, который ничего не находит, прошёл бы проверку.
MIN_RECALL = 0.80
MIN_PRECISION_GROUP_4 = 0.90

Span = tuple[str, str, int, int]


@dataclass
class Score:
    tp: int = 0
    fp: int = 0
    fn: int = 0
    leaked: int = 0
    false_positives: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)

    @property
    def precision(self) -> float | None:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float | None:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None


def load(part: str) -> list[dict[str, Any]]:
    """Читает часть корпуса и сверяет позиции с размеченными значениями."""
    rows = []
    with (CORPUS / f"{part}.jsonl").open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            row = json.loads(line)
            texts = {item["id"]: item["text"] for item in row["fragments"]}
            for item in row["entities"]:
                if item["type"] not in GROUP_OF:
                    raise ValueError(f"{part}, строка {number}: неизвестный тип")
                text = texts[item["fragment"]]
                if text[item["start"] : item["end"]] != item["value"]:
                    raise ValueError(
                        f"{part}, строка {number}: позиции не совпадают, "
                        f"значение начинается с {text.find(item['value'])}"
                    )
            rows.append(row)
    return rows


def replaced_spans(fragments: list[dict[str, str]]) -> set[Span]:
    """Прогоняет пакет через сервис и возвращает точные границы замен."""
    resolved: list[list[masking.ResolvedSpan]] = []
    original = masking.resolve_overlaps_with_text

    def record(text: str, findings: list[Finding]) -> list[masking.ResolvedSpan]:
        spans = original(text, findings)
        resolved.append(spans)
        return spans

    # mask_package вызывает функцию один раз на фрагмент и в том же порядке.
    with patch.object(masking, "resolve_overlaps_with_text", record):
        decide_fragments(fragments)
    return {
        (fragment["id"], span.winner.type, span.start, span.end)
        for fragment, spans in zip(fragments, resolved, strict=True)
        for span in spans
    }


def evaluate(rows: list[dict[str, Any]]) -> dict[str, Score]:
    """Сравнивает типы и точные границы замен с разметкой."""
    scores: dict[str, Score] = defaultdict(Score)
    for row in rows:
        if row["kind"] == "known_gap":
            continue
        found = replaced_spans(row["fragments"])
        gold: set[Span] = {
            (item["fragment"], item["type"], item["start"], item["end"])
            for item in row["entities"]
        }
        for _, kind, _, _ in found & gold:
            scores[kind].tp += 1
        for _, kind, _, _ in found - gold:
            scores[kind].fp += 1
            scores[kind].false_positives.append(row["id"])
        for fragment, kind, start, end in gold - found:
            scores[kind].fn += 1
            scores[kind].missed.append(row["id"])
            covered = any(
                item[0] == fragment and item[2] <= start and end <= item[3] for item in found
            )
            scores[kind].leaked += not covered
    return scores


def add(first: Score, second: Score) -> Score:
    return Score(
        first.tp + second.tp,
        first.fp + second.fp,
        first.fn + second.fn,
        first.leaked + second.leaked,
        first.false_positives + second.false_positives,
        first.missed + second.missed,
    )


def problems(kind: str, total: Score, validation: Score, negatives: int) -> list[str]:
    """Причины, по которым тип не достигает порога."""
    group = GROUP_OF[kind]
    checked = validation if group == 4 else total
    recall = checked.recall or 0.0
    found = []
    if group == 1 and total.fn:
        found.append(f"пропущено {total.fn}")
    if group in {2, 3, 4} and recall < MIN_RECALL:
        found.append(f"полнота {recall:.2f} ниже {MIN_RECALL:.2f}")
    if group in {1, 2} and total.fp:
        found.append(f"ложных срабатываний {total.fp}, допустимо 0")
    if group == 3 and total.fp * 100 > negatives:
        found.append(f"ложных срабатываний {total.fp} на {negatives} отрицательных строк")
    if group == 4 and (checked.precision or 0.0) < MIN_PRECISION_GROUP_4:
        found.append(f"точность {checked.precision or 0.0:.2f} ниже {MIN_PRECISION_GROUP_4:.2f}")
    return found


def enabled(kind: str) -> bool:
    return bool(getattr(settings, f"DLP_DETECT_{kind.upper()}"))


def ratio(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def build_report() -> tuple[str, list[str]]:
    """Включённые типы оцениваются при текущих настройках, остальные — при всех включённых."""
    corpus = {part: load(part) for part in PARTS}
    rows = [row for part in PARTS for row in corpus[part]]
    negatives = sum(not row["entities"] and row["kind"] != "known_gap" for row in rows)
    switched_on = {kind: enabled(kind) for kind in GROUP_OF}

    if switched_on["person"]:
        person_recognizer.load()
    active = {part: evaluate(corpus[part]) for part in PARTS}
    try:
        for kind in GROUP_OF:
            setattr(settings, f"DLP_DETECT_{kind.upper()}", True)
        person_recognizer.load()
        if not person_recognizer.ready():
            raise ValueError("модель person недоступна")
        everything = {part: evaluate(corpus[part]) for part in PARTS}
    finally:
        for kind, value in switched_on.items():
            setattr(settings, f"DLP_DETECT_{kind.upper()}", value)

    failures = []
    table = [
        "| Тип | Включён | Точность | Полнота | Полнота, проверочная часть | Ложные "
        "| Пропущено | Из них не скрыто | Порог |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    details = []
    for kind in GROUP_OF:
        source = active if switched_on[kind] else everything
        tuning, validation = (source[part].get(kind, Score()) for part in PARTS)
        total = add(tuning, validation)
        reasons = problems(kind, total, validation, negatives)
        if reasons and switched_on[kind]:
            failures.append(f"{kind}: {'; '.join(reasons)}")
        table.append(
            f"| {kind} | {'да' if switched_on[kind] else 'нет'} | {ratio(total.precision)} "
            f"| {ratio(total.recall)} | {ratio(validation.recall)} | {total.fp} | {total.fn} "
            f"| {total.leaked} | {'; '.join(reasons) or 'достигнут'} |"
        )
        for title, ids in (("ложное", total.false_positives), ("пропуск", total.missed)):
            details.extend(
                f"- {kind}, {title}: {name}" + (f" × {count}" if count > 1 else "")
                for name, count in Counter(ids).items()
            )

    gaps = sum(row["kind"] == "known_gap" for row in rows)
    text = "\n".join(
        [
            "# Качество DLP 2 на размеченном корпусе",
            "",
            f"Примеров: {len(rows)}, из них без чувствительных данных {negatives}. "
            f"Известные ограничения, не входящие в расчёт: {gaps}.",
            "Включённые типы оценены при текущих настройках, выключенные — при всех включённых.",
            "Пороги — внутреннее предложение команды, не утверждены.",
            "",
            *table,
            "",
            "## Ошибки по примерам",
            "",
            *(details or ["Ошибок нет."]),
            "",
        ]
    )
    return text, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Качество DLP 2 на размеченном корпусе")
    parser.add_argument("--output", type=Path, help="файл для отчёта")
    args = parser.parse_args()
    text, failures = build_report()
    print(text)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    for failure in failures:
        print(f"Ниже порога: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
