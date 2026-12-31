from __future__ import annotations

from app.domain.masking import apply_masks
from app.domain.suite import run_filters
from app.infrastructure.filters.email import EMAIL_FILTER
from app.infrastructure.filters.phone import PHONE_FILTER


def test_apply_masks_returns_original_text_when_no_matches() -> None:
    text = "Обычный текст без чувствительных данных"

    masked_text, counts = apply_masks(text, [])

    assert masked_text == text
    assert counts == {}


def test_apply_masks_reuses_placeholder_for_repeated_normalized_value() -> None:
    text = "Email Foo@example.invalid; повтор foo@EXAMPLE.invalid"
    matches = run_filters([EMAIL_FILTER], text)

    masked_text, counts = apply_masks(text, matches)

    assert masked_text == "Email [EMAIL_1]; повтор [EMAIL_1]"
    assert counts == {"EMAIL": 2}
    assert "Foo@example.invalid" not in masked_text
    assert "foo@EXAMPLE.invalid" not in masked_text


def test_apply_masks_numbers_different_values_in_encounter_order() -> None:
    text = "a@example.invalid и b@example.invalid"
    matches = run_filters([EMAIL_FILTER], text)

    masked_text, counts = apply_masks(text, matches)

    assert masked_text == "[EMAIL_1] и [EMAIL_2]"
    assert counts == {"EMAIL": 2}


def test_apply_masks_tracks_counts_independently_by_entity_type() -> None:
    text = "Почта a@example.invalid, телефон +7 900 000-00-00"
    matches = run_filters([EMAIL_FILTER, PHONE_FILTER], text)

    masked_text, counts = apply_masks(text, matches)

    assert masked_text == "Почта [EMAIL_1], телефон [PHONE_1]"
    assert counts == {"EMAIL": 1, "PHONE": 1}


def test_apply_masks_preserves_surrounding_unicode_text() -> None:
    text = "🙂До: user@example.invalid\nПосле: é — конец"
    matches = run_filters([EMAIL_FILTER], text)

    masked_text, counts = apply_masks(text, matches)

    assert masked_text == "🙂До: [EMAIL_1]\nПосле: é — конец"
    assert counts == {"EMAIL": 1}
