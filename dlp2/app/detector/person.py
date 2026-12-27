"""Local spaCy person recognition. Model files must be provisioned locally."""

from __future__ import annotations

import importlib
import threading
from typing import Any

from app.core.config import settings
from app.detector.models import Finding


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
        with self._lock, self._pipeline.memory_zone():
            doc = self._pipeline(text)
            findings = [
                Finding(type="person", start=ent.start_char, length=len(ent.text), value=ent.text)
                for ent in doc.ents
                if ent.label_ in {"PER", "PERSON"}
            ]
            del doc
        return findings


person_recognizer = PersonRecognizer()
