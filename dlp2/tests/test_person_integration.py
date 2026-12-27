"""Exercise the locally installed Russian NER model when provisioned."""

import importlib.util

import pytest

from app.detector.person import PersonRecognizer, person_recognizer
from app.detector.stub import decide_fragments


@pytest.mark.skipif(
    importlib.util.find_spec("ru_core_news_sm") is None,
    reason="Install requirements-person.txt to run the real model test",
)
def test_real_person_model_masks_name(monkeypatch):
    recognizer = PersonRecognizer()
    recognizer.load()
    assert recognizer.ready()
    monkeypatch.setattr(person_recognizer, "_pipeline", recognizer._pipeline)
    result = decide_fragments([{"id": "a", "text": "Иван Петров работает в Москве."}])
    assert result["incident"]["entity_counts"]["person"] >= 1
    assert "Иван Петров" not in result["fragments"][0]["text"]
