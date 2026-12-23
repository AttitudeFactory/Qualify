"""Where a brand is, when it opens (m-25017300) and its website (m-25396352): one place per
brand for all.

`hours` and `website` are pure (validation and texts), `service` reads and writes through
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
    WebsiteEmpty,
    WebsiteInvalid,
    WebsiteIsFacebook,
    WebsiteIsInstagram,
    WebsiteIsWhatsApp,
    WebsiteTooLong,
)
from qualify_api.business_info.hours import (
    HoursGroup,
    Shift,
    clean_shifts,
    clock_text,
    day_name,
    day_short_name,
    days_text,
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
from qualify_api.business_info.website import clean_website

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
    "WebsiteEmpty",
    "WebsiteInvalid",
    "WebsiteIsFacebook",
    "WebsiteIsInstagram",
    "WebsiteIsWhatsApp",
    "WebsiteTooLong",
    "clean_shifts",
    "clean_website",
    "clock_text",
    "day_name",
    "day_short_name",
    "days_text",
    "hours_groups",
    "hours_sentence",
    "piece_hours_text",
]
