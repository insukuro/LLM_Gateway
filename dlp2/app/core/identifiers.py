"""Keep sensitive values out of identifiers echoed by the API."""

import re

from app.detector.address import detect_address
from app.detector.format_detectors import detect_api_key, detect_card, detect_snils
from app.detector.person_rules import person_rules
from app.detector.phone_detector import detect_phone

_OPAQUE = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_POSSIBLE_VALUE = re.compile(r"[0-9]{7,}|[A-Za-z0-9]{17}")
_UUID = re.compile(r"(?:[0-9a-fA-F]{32}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\Z")
# Служебный префикс и UUID версии 4, например «measure-<32 hex>».
_PREFIXED_UUID = re.compile(
    r"[A-Za-z]{1,32}[-_](?:[0-9a-fA-F]{12}4[0-9a-fA-F]{3}[89abAB][0-9a-fA-F]{15}"
    r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-4[0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12})\Z"
)


def _generated_identifier(value: str) -> bool:
    """UUID целиком или с буквенным префиксом, не похожим на префикс API-ключа."""
    if _UUID.fullmatch(value):
        return True
    return bool(_PREFIXED_UUID.fullmatch(value)) and not detect_api_key(value)


def opaque_identifier(value: str) -> bool:
    if _generated_identifier(value):
        return True
    return bool(_OPAQUE.fullmatch(value)) and not any(
        detector(value) for detector in (detect_api_key, detect_card, detect_snils, detect_phone)
    )


def safe_error_id(value: str | None) -> str | None:
    if value and _generated_identifier(value):
        return value
    # Errors can occur before the request body has been validated.
    return value if value and opaque_identifier(value) and not _POSSIBLE_VALUE.search(value) else None


def identifiers_are_safe(ids: list[str], texts: list[str]) -> bool:
    ids = [value for value in ids if not _UUID.fullmatch(value)]
    if any(_OPAQUE.fullmatch(value) and not opaque_identifier(value) for value in ids):
        return False
    if any(not opaque_identifier(value) and (
        person_rules(value) or detect_address(value) or detect_api_key(value)
    )
           for value in ids):
        return False
    unusual = [
        value for value in ids if not opaque_identifier(value) or _POSSIBLE_VALUE.search(value)
    ]
    if not unusual:
        return all(opaque_identifier(value) for value in ids)
    # Check the actual findings in context, including model-only names.
    from app.detector.engine import detect_all

    return not any(
        finding.value in identifier
        for text in texts
        for finding in detect_all(text)
        if finding.value
        for identifier in ids
    )
