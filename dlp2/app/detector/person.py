"""Local spaCy person recognition. Model files must be provisioned locally."""

from __future__ import annotations

import importlib
import threading
from typing import Any

from app.core.config import settings
from app.detector.models import Finding
from app.detector.person_rules import longest_person_findings, person_rules, validated_model_name


class PersonRecognizer:
    def __init__(self) -> None:
        self._pipeline: Any = None
        self._lock = threading.Lock()

    def load(self) -> None:
        self._pipeline = None
        try:
            spacy = importlib.import_module("spacy")
            pipeline = spacy.load(settings.DLP_PERSON_MODEL)
            if "ner" not in pipeline.pipe_names:
                return
            if not {"PER", "PERSON"}.intersection(pipeline.get_pipe("ner").labels):
                return
            with pipeline.memory_zone():
                pipeline("Проверка готовности")
            self._pipeline = pipeline
        except Exception:
            # Do not log model exceptions, which may contain local data.
            self._pipeline = None

    @property
    def loaded(self) -> bool:
        return self._pipeline is not None

    def ready(self) -> bool:
        if self._pipeline is None:
            return False
        try:
            with self._lock, self._pipeline.memory_zone():
                self._pipeline("Проверка готовности")
            return True
        except Exception:
            return False

    def detect(self, text: str) -> list[Finding]:
        if self._pipeline is None:
            raise RuntimeError("Person recognition is unavailable")
        # spaCy's vocabulary otherwise retains new input strings across requests.
        # Memory zones cannot be nested or shared by concurrent calls.
        findings = person_rules(text)
        with self._lock, self._pipeline.memory_zone():
            doc = self._pipeline(text)
            candidates = [
                Finding("person", ent.start_char, len(ent.text), ent.text)
                for ent in doc.ents
                if ent.label_ in {"PER", "PERSON"} and validated_model_name(ent.text)
            ]
            del doc
        # Identical spans from the two sources describe one occurrence.
        spans = {(f.start, f.end) for f in findings}
        for candidate in candidates:
            if (candidate.start, candidate.end) not in spans:
                findings.append(candidate)
                spans.add((candidate.start, candidate.end))
        return longest_person_findings(findings)


person_recognizer = PersonRecognizer()
