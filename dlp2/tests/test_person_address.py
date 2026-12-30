"""Russian rules, independent configuration and package safety."""

import json
import logging
import re

import pytest
from fastapi.testclient import TestClient

import app.detector.stub as pipeline
import app.main as main
from app.core.config import settings
from app.detector.address import detect_address
from app.detector.engine import detect_all
from app.detector.masking import mask_package
from app.detector.models import Finding
from app.detector.person import person_recognizer
from app.detector.person_rules import person_rules
from app.detector.stub import decide_fragments
from tests.helpers import wait_done


@pytest.mark.parametrize(
    "value",
    [
        "Иван Петрович Сидоров", "Петров Иван Иванович", "И. И. Петров",
        "Петров И. И.", "Петров И.", "И. Петров", "иван петров",
        "ивана петрова", "Ивану Петрову", "Марией Ивановной Соколовой",
    ], ids=[f"case-{i}" for i in range(10)],
)
def test_person_rules(value):
    text = "Контакт: " + value
    assert any(f.value == value and text[f.start:f.end] == value for f in person_rules(text))


@pytest.mark.parametrize(
    "text",
    ["Подготовь отчёт", "Ромашка цветёт", "Компания Ромашка", "Город Москва",
     "Отправь документ", "Продукт Ладога"], ids=[f"case-{i}" for i in range(6)],
)
def test_person_negatives(text):
    assert not person_rules(text)


@pytest.mark.parametrize(
    "value",
    ["г. Москва, ул. Ленина, д. 10, кв. 5", "Москва, улица Ленина, дом 10",
     "ул. Ленина, 10, кв. 5", "улица Большая Дмитровка, дом 12",
     "г. Тула, проспект Мира, дом 7/2"], ids=[f"case-{i}" for i in range(5)],
)
def test_address_rules(value):
    text = "Адрес: " + value
    findings = detect_address(text)
    assert len(findings) == 1
    assert findings[0].value == value
    assert text[findings[0].start:findings[0].end] == value


@pytest.mark.parametrize(
    "text", ["Москва", "Город Казань", "Компания Ромашка", "Продукт Ладога",
             "Заказ 12345", "Договор 98765", "улица без номера"], ids=[f"case-{i}" for i in range(7)],
)
def test_address_negatives(text):
    assert not detect_address(text)


@pytest.mark.parametrize("person,address", [(False, False), (True, False), (False, True), (True, True)])
def test_independent_flags_and_readiness(monkeypatch, person, address):
    monkeypatch.setattr(settings, "DLP_DETECT_PERSON", person)
    monkeypatch.setattr(settings, "DLP_DETECT_ADDRESS", address)
    monkeypatch.setattr(settings, "DLP_SERVICE_TOKEN", "test-only-secret")
    text = "Иван Петров; ул. Ленина, дом 10"
    assert {f.type for f in detect_all(text)} & {"person", "address"} == (
        ({"person"} if person else set()) | ({"address"} if address else set())
    )
    with TestClient(main.app) as client:
        assert client.get("/health/ready").status_code == 200
        monkeypatch.setattr(person_recognizer, "_pipeline", None)
        assert client.get("/health/ready").status_code == (503 if person else 200)


def test_enabled_model_load_failure(monkeypatch):
    monkeypatch.setattr(settings, "DLP_DETECT_PERSON", True)
    monkeypatch.setattr(settings, "DLP_SERVICE_TOKEN", "test-only-secret")
    monkeypatch.setattr(person_recognizer, "load", lambda: setattr(person_recognizer, "_pipeline", None))
    with TestClient(main.app) as client:
        assert client.get("/health/ready").status_code == 503
        response = client.post("/interop/v1/check", headers={"Authorization": "Bearer test-only-secret"},
                               json={"request_id": "unavailable", "fragments": [{"id": "a", "text": ""}]})
        assert response.status_code == 503


def test_package_and_safe_errors(monkeypatch, caplog):
    monkeypatch.setattr(settings, "DLP_DETECT_PERSON", True)
    monkeypatch.setattr(settings, "DLP_DETECT_ADDRESS", True)
    monkeypatch.setattr(settings, "DLP_SERVICE_TOKEN", "test-only-secret")
    name = "Иван Петров"
    address = "ул. Ленина, дом 10"
    fragments = [{"id": "z", "text": name + "; " + address},
                 {"id": "a", "text": name + "; " + address},
                 {"id": "b", "text": "Анна Соколова"}, {"id": "empty", "text": ""}]
    headers = {"Authorization": "Bearer test-only-secret"}
    with caplog.at_level(logging.DEBUG), TestClient(main.app) as client:
        response = client.post("/interop/v1/check", headers=headers,
                               json={"request_id": "package", "fragments": fragments})
        assert response.status_code == 202
        done = wait_done(client, "package", headers)
        invalid = client.post("/interop/v1/check", headers=headers,
                              json={"request_id": "invalid", "fragments": [{"text": name}]})
    assert done["status"] == "done"
    assert [f["id"] for f in done["fragments"]] == ["z", "a", "b", "empty"]
    assert done["fragments"][3]["text"] == ""
    tokens = re.compile(r"\{\{DLP_(?:PERSON|ADDRESS)_\d{3}_[A-F0-9]{4}\}\}")
    a, b, c = [tokens.findall(f["text"]) for f in done["fragments"][:3]]
    assert a == b and len(a) == 2 and len(c) == 1 and c[0] != a[0]
    assert done["incident"]["entity_counts"] == {"person": 3, "address": 2}
    for value in (name, address, "Анна Соколова"):
        assert value not in json.dumps(done, ensure_ascii=False)
        assert value not in invalid.text
        assert value not in caplog.text
    assert "test-only-secret" not in caplog.text


def test_overlap_union_and_longer_type():
    text = "abcdefghijk"
    findings = [Finding("person", 0, 7, text[:7]), Finding("address", 4, 7, text[4:])]
    findings.append(Finding("address", 3, 8, text[3:]))
    result = mask_package([{"id": "a", "text": text}], {"a": findings})
    assert result["incident"]["entity_counts"] == {"address": 1}
    assert re.fullmatch(r"\{\{DLP_ADDRESS_001_[A-F0-9]{4}\}\}", result["fragments"][0]["text"])


def test_detector_failure_never_exposes_values(monkeypatch, caplog):
    value = "Иван Петров"
    monkeypatch.setattr(settings, "DLP_DETECT_PERSON", True)
    monkeypatch.setattr(settings, "DLP_SERVICE_TOKEN", "test-only-secret")

    def fail(_):
        raise RuntimeError(value)

    monkeypatch.setattr(pipeline, "detect_all", fail)
    headers = {"Authorization": "Bearer test-only-secret"}
    with caplog.at_level(logging.DEBUG), TestClient(main.app) as client:
        response = client.post(
            "/interop/v1/check", headers=headers,
            json={"request_id": "failure", "fragments": [{"id": "a", "text": value}]},
        )
        assert response.status_code == 202
        failed = wait_done(client, "failure", headers)
    assert failed["status"] == "failed"
    assert value not in json.dumps(failed, ensure_ascii=False)
    assert value not in caplog.text
    assert "test-only-secret" not in caplog.text


def test_environment_controls_are_independent(monkeypatch):
    from app.core.config import Settings

    monkeypatch.setenv("DLP_DETECT_PERSON", "true")
    monkeypatch.setenv("DLP_DETECT_ADDRESS", "false")
    monkeypatch.setenv("DLP_ADDRESS_STREET_MARKERS", '["улица"]')
    configured = Settings(_env_file=None)
    assert configured.DLP_DETECT_PERSON and not configured.DLP_DETECT_ADDRESS
    assert configured.DLP_ADDRESS_STREET_MARKERS == ["улица"]


def test_detection_is_repeatable_and_keeps_distinct_overlaps(monkeypatch):
    monkeypatch.setattr(settings, "DLP_DETECT_PERSON", True)
    monkeypatch.setattr(settings, "DLP_DETECT_ADDRESS", True)
    text = "Петров Иван Иванович Петров; ул. Ленина, 10"
    first = detect_all(text)
    assert first == detect_all(text)
    people = [f for f in first if f.type == "person"]
    assert any(a.start < b.end and b.start < a.end for a in people for b in people if a != b)
    result = decide_fragments([{"id": "a", "text": text}])
    assert result["incident"]["entity_counts"]["person"] == 1


def test_only_longest_nested_person_is_returned():
    findings = person_rules("Иван Петров Иванович")
    assert {f.length for f in findings if f.start == 0} == {20}


def test_winner_identity_is_stable_when_coverage_differs():
    text = "abcdef"
    result = mask_package(
        [{"id": "a", "text": text}, {"id": "b", "text": text[:4]}],
        {
            "a": [Finding("person", 0, 4, text[:4]), Finding("address", 3, 3, text[3:])],
            "b": [Finding("person", 0, 4, text[:4])],
        },
    )
    assert result["fragments"][0]["text"] == result["fragments"][1]["text"]
    assert result["incident"]["entity_counts"] == {"person": 2}


def test_transitive_overlap_covers_the_entire_union():
    text = "abcdefghijk"
    findings = [
        Finding("person", 0, 4, text[0:4]),
        Finding("address", 3, 5, text[3:8]),
        Finding("person", 7, 4, text[7:11]),
    ]
    result = mask_package([{"id": "a", "text": text}], {"a": findings})
    assert result["incident"]["entity_counts"] == {"address": 1}
    assert re.fullmatch(r"\{\{DLP_ADDRESS_001_[A-F0-9]{4}\}\}", result["fragments"][0]["text"])


@pytest.mark.parametrize("field", ["request_id", "fragment_id", "embedded_id"])
def test_sensitive_identifiers_are_rejected(monkeypatch, caplog, field):
    monkeypatch.setattr(settings, "DLP_DETECT_PERSON", True)
    monkeypatch.setattr(settings, "DLP_DETECT_ADDRESS", True)
    monkeypatch.setattr(settings, "DLP_SERVICE_TOKEN", "test-only-secret")
    value = "Иван Петров"
    request_id = value if field == "request_id" else "safe-id"
    fragment_id = value if field == "fragment_id" else "prefix " + value if field == "embedded_id" else "a"
    with TestClient(main.app) as client:
        response = client.post(
            "/interop/v1/check", headers={"Authorization": "Bearer test-only-secret"},
            json={"request_id": request_id, "fragments": [{"id": fragment_id, "text": value}]},
        )
        invalid = client.post(
            "/interop/v1/check", headers={"Authorization": "Bearer test-only-secret"},
            json={"request_id": value, "fragments": []},
        )
    assert response.status_code == 400
    assert invalid.status_code == 400
    assert value not in response.text and value not in invalid.text
    assert value not in caplog.text


def test_findings_hide_values_in_repr():
    value = "synthetic-sensitive-value"
    assert value not in repr(Finding("person", 0, len(value), value))


def test_request_and_error_representations_hide_input():
    from app.api_models import CheckRequest
    from app.errors import ApiError

    value = "synthetic-sensitive-value"
    request = CheckRequest.model_validate(
        {"request_id": value, "fragments": [{"id": value, "text": value}]}
    )
    error = ApiError(400, value)
    assert value not in repr(request)
    assert value not in repr(error) and value not in str(error)


def test_contextual_phone_cannot_be_used_as_request_id(monkeypatch, caplog):
    monkeypatch.setattr(settings, "DLP_SERVICE_TOKEN", "test-only-secret")
    number = "89991234567"
    with TestClient(main.app) as client:
        response = client.post(
            "/interop/v1/check", headers={"Authorization": "Bearer test-only-secret"},
            json={"request_id": number, "fragments": [{"id": "a", "text": "телефон " + number}]},
        )
    assert response.status_code == 400
    assert number not in response.text and number not in caplog.text


def test_caller_placeholder_cannot_hide_a_detected_secret():
    key = "AKIA" + "A" * 16
    result = decide_fragments([{"id": "a", "text": "{{DLP_" + key + "}}"}])
    assert key not in json.dumps(result)
    assert result["incident"]["entity_counts"]["api_key"] == 1


@pytest.mark.parametrize(
    "prefix", ["AKIA", "sk-", "pk_", "ghp_", "github_pat_", "xoxb-"],
    ids=["aws", "sk", "pk", "github", "github-pat", "slack"],
)
@pytest.mark.parametrize(
    "wrapper",
    [
        ("{{DLP_", "}}"),
        ("{{dlp_", "}}"),
        ("{{ DLP: ", " }}"),
        ("{{DLP", "}}"),
        ("{{DLP_OUTER_{{DLP_", "}}}}"),
        ("{{DLP_API_KEY_001_", "_AB12}}"),
    ],
    ids=["upper", "lower", "spaces", "joined", "nested", "suffix"],
)
def test_secret_in_untrusted_placeholder(prefix, wrapper):
    key = prefix + "A9" * 10
    result = decide_fragments([{"id": "a", "text": wrapper[0] + key + wrapper[1]}])
    assert key not in result["fragments"][0]["text"]
    assert result["incident"]["entity_counts"]["api_key"] == 1


def test_generated_placeholder_remains_unchanged():
    first = decide_fragments([{"id": "a", "text": "AKIA" + "A" * 16}])
    placeholder = first["fragments"][0]["text"]
    second = decide_fragments([{"id": "a", "text": placeholder}])
    assert second["fragments"][0]["text"] == placeholder
    assert second["incident"]["detected"] is False


def test_placeholder_secret_is_safe_in_api_and_logs(monkeypatch, caplog):
    monkeypatch.setattr(settings, "DLP_SERVICE_TOKEN", "test-only-secret")
    key = "AKIA" + "A" * 16
    headers = {"Authorization": "Bearer test-only-secret"}
    with caplog.at_level(logging.DEBUG), TestClient(main.app) as client:
        response = client.post(
            "/interop/v1/check", headers=headers,
            json={"request_id": "wrapped-key", "fragments": [
                {"id": "a", "text": "{{DLP_OUTER_{{DLP_" + key + "}}}}"}
            ]},
        )
        assert response.status_code == 202
        result = wait_done(client, "wrapped-key", headers)
    assert result["status"] == "done"
    assert result["incident"]["entity_counts"]["api_key"] == 1
    assert key not in json.dumps(result)
    assert key not in caplog.text


def test_wrapped_secret_in_identifier_is_rejected(monkeypatch, caplog):
    monkeypatch.setattr(settings, "DLP_SERVICE_TOKEN", "test-only-secret")
    key = "AKIA" + "A" * 16
    with TestClient(main.app) as client:
        response = client.post(
            "/interop/v1/check", headers={"Authorization": "Bearer test-only-secret"},
            json={"request_id": "{{DLP_" + key + "}}", "fragments": [{"id": "a", "text": ""}]},
        )
    assert response.status_code == 400
    assert key not in response.text and key not in caplog.text
