"""Where a brand is and when it opens (m-25017300): one place per brand for both.

`hours` is pure (validation and the texts of a week), `service` reads and writes through
`tenant_session`.
"""

from qualify_api.business_info.errors import (
    AddressTooLong,
    BrandNotFound,
    BusinessInfoError,
    HoursDayInvalid,
    HoursOverlap,
    HoursSameOpenClose,
    HoursTimeInvalid,
    HoursTooManyShifts,
    ReferenceTooLong,
    ReferenceWithoutAddress,
)
from qualify_api.business_info.hours import (
    HoursGroup,
    Shift,
    hours_groups,
    hours_sentence,
    piece_hours_text,
)
from qualify_api.business_info.service import (
    BusinessInfo,
    BusinessInfoRepository,
    BusinessInfoService,
    MemoryBusinessInfoRepository,
    PostgresBusinessInfoRepository,
)

__all__ = [
    "AddressTooLong",
    "BrandNotFound",
    "BusinessInfo",
    "BusinessInfoError",
    "BusinessInfoRepository",
    "BusinessInfoService",
    "HoursDayInvalid",
    "HoursGroup",
    "HoursOverlap",
    "HoursSameOpenClose",
    "HoursTimeInvalid",
    "HoursTooManyShifts",
    "MemoryBusinessInfoRepository",
    "PostgresBusinessInfoRepository",
    "ReferenceTooLong",
    "ReferenceWithoutAddress",
    "Shift",
    "hours_groups",
    "hours_sentence",
    "piece_hours_text",
]
