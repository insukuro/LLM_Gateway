"""
Тесты заглушки вердиктов DLP 2.
Адаптированы под K2 Interop 1.0.0 (работа с fragments).
"""

from app.detector.stub import decide_fragments


def test_allow():
    fragments = [
        {"id": "f1", "text": "Подготовь структуру отчёта за месяц"}
    ]
    result = decide_fragments(fragments)

    assert result["verdict"] == "allow"
    assert result["fragments"] == fragments
    assert result["incident"]["detected"] is False
    assert result["incident"]["entity_counts"] == {}


def test_mask_email():
    fragments = [
        {"id": "f1", "text": "Отправь письмо на user@example.com"},
        {"id": "f2", "text": "И копию на admin@test.org"},
    ]
    result = decide_fragments(fragments)

    assert result["verdict"] == "mask"
    assert len(result["fragments"]) == 2

    # Проверяем, что id сохранились и порядок не изменился
    assert result["fragments"][0]["id"] == "f1"
    assert result["fragments"][1]["id"] == "f2"

    # Проверяем, что email замаскированы
    assert "user@example.com" not in result["fragments"][0]["text"]
    assert "admin@test.org" not in result["fragments"][1]["text"]
    assert "{{DLP_EMAIL_" in result["fragments"][0]["text"]
    assert "{{DLP_EMAIL_" in result["fragments"][1]["text"]

    assert result["incident"]["detected"] is True
    assert result["incident"]["entity_counts"]["email"] == 2


def test_block_blacklist():
    fragments = [
        {"id": "f1", "text": "Заключи договор с ООО Рогатые Копыта"}
    ]
    result = decide_fragments(fragments)

    assert result["verdict"] == "block"
    assert result["fragments"] == []          # по новому контракту
    assert result["incident"]["detected"] is True
    assert "organization" in result["incident"]["entity_counts"]


def test_block_case_insensitive():
    fragments = [
        {"id": "f1", "text": "Работаем с ооо рогатые копыта"}
    ]
    result = decide_fragments(fragments)

    assert result["verdict"] == "block"
    assert result["fragments"] == []


def test_preserve_fragment_ids_and_order():
    """id и порядок фрагментов должны сохраняться при mask."""
    fragments = [
        {"id": "msg-1", "text": "Привет"},
        {"id": "msg-2", "text": "Мой email: test@example.com"},
        {"id": "msg-3", "text": "Пока"},
    ]
    result = decide_fragments(fragments)

    assert result["verdict"] == "mask"
    assert [f["id"] for f in result["fragments"]] == ["msg-1", "msg-2", "msg-3"]
