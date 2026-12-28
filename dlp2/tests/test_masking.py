"""Тесты маскирования полного пакета фрагментов."""
import re

from app.detector.masking import resolve_overlaps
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



# ----- Задача 685: повторная маскировка значений -----


def test_phone_repeated_in_another_fragment():
    """Повтор телефона без ключевого слова в другом фрагменте."""
    fragments = [
        {"id": "f1", "text": "тел 89000000000"},
        {"id": "f2", "text": "перезвоните на 89000000000"},
    ]

    result = decide_fragments(fragments)

    assert result["verdict"] == "mask"
    assert result["incident"]["entity_counts"]["phone"] == 2

    text1 = result["fragments"][0]["text"]
    text2 = result["fragments"][1]["text"]

    assert "89000000000" not in text1
    assert "89000000000" not in text2

    tokens = re.findall(r"\{\{DLP_PHONE_\w+\}\}", text1 + " " + text2)

    assert len(tokens) == 2
    assert tokens[0] == tokens[1]


def test_inn_repeated_without_keyword():
    """Повтор синтетического ИНН без ключевого слова."""
    fragments = [
        {"id": "f1", "text": "ИНН 0000000018"},
        {"id": "f2", "text": "Повторное значение 0000000018"},
    ]

    result = decide_fragments(fragments)

    assert result["verdict"] == "mask"
    assert result["incident"]["entity_counts"]["inn"] == 2

    text = " ".join(f["text"] for f in result["fragments"])

    assert "0000000018" not in text

    tokens = re.findall(r"\{\{DLP_INN_\w+\}\}", text)

    assert len(tokens) == 2
    assert tokens[0] == tokens[1]


def test_login_repeated_in_same_fragment():
    """Повтор логина в пределах одного фрагмента."""
    fragments = [
        {
            "id": "f1",
            "text": "логин: ivan, пароль: Qwerty12! Напиши письмо от ivan",
        }
    ]

    result = decide_fragments(fragments)

    assert result["verdict"] == "mask"
    assert result["incident"]["entity_counts"]["login"] == 2
    assert result["incident"]["entity_counts"]["password"] == 1

    text = result["fragments"][0]["text"]

    assert "ivan" not in text
    assert "Qwerty12!" not in text

    tokens = re.findall(r"\{\{DLP_LOGIN_\w+\}\}", text)

    assert len(tokens) == 2
    assert tokens[0] == tokens[1]


def test_password_repeated_as_separate_number():
    """Повтор числового пароля как отдельного числа."""
    fragments = [
        {"id": "f1", "text": "пароль: 12, осталось 12 дней"},
    ]

    result = decide_fragments(fragments)

    assert result["verdict"] == "mask"
    assert result["incident"]["entity_counts"]["password"] == 2

    text = result["fragments"][0]["text"]

    assert not re.search(r"(?<!\w)12(?!\w)", text)

    tokens = re.findall(r"\{\{DLP_PASSWORD_\w+\}\}", text)

    assert len(tokens) == 2
    assert tokens[0] == tokens[1]


def test_login_does_not_mask_part_of_word():
    """Логин ivan не должен маскировать часть слова ivanov."""
    fragments = [
        {"id": "f1", "text": "логин: ivan, фамилия ivanov"},
    ]

    result = decide_fragments(fragments)

    assert result["verdict"] == "mask"
    assert result["incident"]["entity_counts"]["login"] == 1

    text = result["fragments"][0]["text"]

    assert "ivanov" in text
    assert not re.search(r"(?<!\w)ivan(?!\w)", text)
    assert "{{DLP_LOGIN_" in text


def test_password_does_not_mask_part_of_number():
    """Пароль 12 не должен маскировать часть числа 2012."""
    fragments = [
        {"id": "f1", "text": "пароль: 12, год 2012"},
    ]

    result = decide_fragments(fragments)

    assert result["verdict"] == "mask"
    assert result["incident"]["entity_counts"]["password"] == 1

    text = result["fragments"][0]["text"]

    assert "2012" in text
    assert not re.search(r"(?<!\w)12(?!\w)", text)
    assert "{{DLP_PASSWORD_" in text