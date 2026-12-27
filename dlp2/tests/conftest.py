from types import SimpleNamespace

import pytest

from app.detector.person import person_recognizer


@pytest.fixture(autouse=True)
def person_model(monkeypatch):
    # Deterministic local pipeline for tests that do not exercise spaCy itself.
    monkeypatch.setattr(person_recognizer, "load", lambda: None)
    monkeypatch.setattr(person_recognizer, "_pipeline", lambda text: SimpleNamespace(ents=[]))
