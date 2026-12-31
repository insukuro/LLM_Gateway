from __future__ import annotations

from app.domain.blacklist import Blacklist
from app.domain.types import Verdict
from app.application.processor import CheckProcessor
from app.infrastructure.filters.email import EMAIL_FILTER


def test_processor_returns_allow_and_preserves_safe_fragments() -> None:
    processor = CheckProcessor(blacklist=Blacklist.empty(), filters=[EMAIL_FILTER])
    fragments = [{"id": "f1", "text": "Обычное письмо без адреса"}]

    result = processor.process(fragments)

    assert result.verdict is Verdict.ALLOW
    assert result.fragments == tuple(fragments)
    assert result.detected is False
    assert result.entity_counts == {}


def test_processor_masks_email_and_counts_occurrences() -> None:
    processor = CheckProcessor(blacklist=Blacklist.empty(), filters=[EMAIL_FILTER])
    fragments = [
        {"id": "f1", "text": "Письмо ivan@example.invalid"},
        {"id": "f2", "text": "Повтор ivan@example.invalid"},
    ]

    result = processor.process(fragments)

    assert result.verdict is Verdict.MASK
    assert result.detected is True
    assert result.entity_counts == {"EMAIL": 2}
    assert [fragment["id"] for fragment in result.fragments] == ["f1", "f2"]
    assert all("ivan@example.invalid" not in fragment["text"] for fragment in result.fragments)
    assert all("[EMAIL_1]" in fragment["text"] for fragment in result.fragments)


def test_processor_blocks_blacklisted_counterparty_before_masking() -> None:
    processor = CheckProcessor(
        blacklist=Blacklist.from_terms(["ООО Ромашка"]),
        filters=[EMAIL_FILTER],
    )
    fragments = [
        {"id": "f1", "text": "Напишите в ООО Ромашка: ivan@example.invalid"}
    ]

    result = processor.process(fragments)

    assert result.verdict is Verdict.BLOCK
    assert result.fragments == ()
    assert result.detected is True
    assert result.entity_counts == {"BLACKLIST": 1}
