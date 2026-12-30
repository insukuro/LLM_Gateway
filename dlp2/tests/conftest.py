from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.core.config import settings
from app.detector.person import person_recognizer


class FakePipeline:
    def __call__(self, text):
        return SimpleNamespace(ents=[])

    def memory_zone(self):
        return nullcontext()


@pytest.fixture(autouse=True)
def person_model(monkeypatch):
    # Deterministic local pipeline for tests that do not exercise spaCy itself.
    monkeypatch.setattr(person_recognizer, "load", lambda: None)
    monkeypatch.setattr(person_recognizer, "_pipeline", FakePipeline())
    monkeypatch.setattr(settings, "DLP_HMAC_KEY", SecretStr("test-hmac-key-" + "x" * 32))
    monkeypatch.setattr(settings, "DLP_CLIENT_TOKENS", None)
    monkeypatch.setattr(settings, "DLP_SERVICE_TOKEN", None)
