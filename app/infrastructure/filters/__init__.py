from __future__ import annotations

from app.domain.filters import Filter
from app.infrastructure.filters.birth_certificate import BIRTH_CERTIFICATE_FILTER
from app.infrastructure.filters.driver_license import DRIVER_LICENSE_FILTER
from app.infrastructure.filters.email import EMAIL_FILTER
from app.infrastructure.filters.inn import INN_FILTER
from app.infrastructure.filters.international_passport import INTERNATIONAL_PASSPORT_FILTER
from app.infrastructure.filters.military_id import MILITARY_ID_FILTER
from app.infrastructure.filters.passport import PASSPORT_FILTER
from app.infrastructure.filters.phone import PHONE_FILTER
from app.infrastructure.filters.snils import SNILS_FILTER

ALL_FILTERS: list[Filter] = [
    EMAIL_FILTER,
    PHONE_FILTER,
    PASSPORT_FILTER,
    INN_FILTER,
    BIRTH_CERTIFICATE_FILTER,
    SNILS_FILTER,
    DRIVER_LICENSE_FILTER,
    MILITARY_ID_FILTER,
    INTERNATIONAL_PASSPORT_FILTER,
]