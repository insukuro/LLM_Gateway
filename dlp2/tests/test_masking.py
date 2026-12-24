"""Тесты маскирования полного пакета фрагментов."""

from app.detector.masking import mask_package, resolve_overlaps
from app.detector.models import Finding
from app.detector.stub import decide_fragments


def test_same_email_three_times_one_placeholder():
    """Один email трижды в двух фрагментах — один плейсхолдер, email = 3."""
    fragments = [
        {"id": "f1", "text": "Пиши на user@example.com и ещё раз user@example.com"},
        {"id": "f2", "text": "Копия: user@example.com"},
    ]
    result = decide_fragments(fragments)

    assert result["verdict"] == "mask"
    assert result["incident"]["entity_counts"]["email"] == 3

    texts = [f["text"] for f in result["fragments"]]
    placeholders = set()
    for t in texts:
        start = 0
        while True:
            start = t.find("{{DLP_EMAIL_", start)
            if start == -1:
                break
            end = t.find("}}", start) + 2
            placeholders.add(t[start:end])
            start = end

    assert len(placeholders) == 1

    for f in result["fragments"]:
        assert "user@example.com" not in f["text"]

    assert [f["id"] for f in result["fragments"]] == ["f1", "f2"]


def test_no_original_values_left():
    fragments = [
        {"id": "a", "text": "Контакт: anna@example.invalid"},
        {"id": "b", "text": "Телефон +7 (999) 123-45-67"},
    ]
    result = decide_fragments(fragments)
    joined = " ".join(f["text"] for f in result["fragments"])
    assert "anna@example.invalid" not in joined
    assert "+7 (999) 123-45-67" not in joined


def test_empty_fragment_preserved():
    fragments = [
        {"id": "f1", "text": ""},
        {"id": "f2", "text": "hello user@example.com"},
        {"id": "f3", "text": ""},
    ]
    result = decide_fragments(fragments)
    assert [f["id"] for f in result["fragments"]] == ["f1", "f2", "f3"]
    assert result["fragments"][0]["text"] == ""
    assert result["fragments"][2]["text"] == ""
    assert result["verdict"] == "mask"


def test_overlap_longer_wins():
    long = Finding(type="phone", start=0, length=20, value="X" * 20)
    short = Finding(type="email", start=5, length=5, value="short")
    resolved = resolve_overlaps([long, short])
    assert len(resolved) == 1
    assert resolved[0].type == "phone"


def test_overlap_equal_length_priority():
    a = Finding(type="email", start=0, length=10, value="aaaaaaaaaa")
    b = Finding(type="phone", start=0, length=10, value="bbbbbbbbbb")
    resolved = resolve_overlaps([a, b])
    assert len(resolved) == 1
    assert resolved[0].type == "phone"


def test_allow_when_nothing_found():
    fragments = [
        {"id": "f1", "text": "Обычный текст без секретов"},
        {"id": "f2", "text": ""},
    ]
    result = decide_fragments(fragments)
    assert result["verdict"] == "allow"
    assert result["incident"]["detected"] is False
    assert result["fragments"][0]["text"] == "Обычный текст без секретов"
    assert result["fragments"][1]["text"] == ""
