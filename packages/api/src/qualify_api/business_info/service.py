"""The brand's address, opening hours (m-25017300) and website (m-25396352).

Owner input only (manual provenance: `updated_by`, `updated_at`). Saving is idempotent: the
address and the website are one row per brand, and the week is replaced whole in one transaction
under the brand's advisory lock, so two saves at once leave one of the two weeks, never a mix.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Protocol
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from qualify_api.business_info.errors import (
    AddressTooLong,
    BrandNotFound,
    ReferenceTooLong,
    ReferenceWithoutAddress,
)
from qualify_api.business_info.hours import Shift, clean_shifts
from qualify_api.business_info.models import BrandBusinessInfo, BrandOpeningHours
from qualify_api.business_info.website import clean_website
from qualify_api.tenancy.models import Brand

MAX_ADDRESS_CHARS = 256
MAX_REFERENCE_CHARS = 120


@dataclass(frozen=True)
class BusinessInfo:
    """Empty strings and no shifts mean «not set»."""

    address: str = ""
    address_reference: str = ""
    shifts: tuple[Shift, ...] = ()
    website: str = ""


class BusinessInfoRepository(Protocol):
    """Every call is scoped to one tenant and brand; the writes raise `BrandNotFound`."""

    def get(self, *, tenant_id: UUID, brand_id: UUID) -> BusinessInfo: ...

    def save_address(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        user_id: UUID | None,
        address: str | None,
        reference: str | None,
    ) -> None: ...

    def save_website(
        self, *, tenant_id: UUID, brand_id: UUID, user_id: UUID | None, website: str | None
    ) -> None: ...

    def replace_hours(
        self, *, tenant_id: UUID, brand_id: UUID, user_id: UUID | None, shifts: Sequence[Shift]
    ) -> None:
        """Replace the whole week atomically."""
        ...


class MemoryBusinessInfoRepository:
    """In-memory twin for offline tests; `brands` holds the (tenant_id, brand_id) pairs."""

    def __init__(self, brands: Sequence[tuple[UUID, UUID]] = ()) -> None:
        self.brands: set[tuple[UUID, UUID]] = set(brands)
        self._info: dict[tuple[UUID, UUID], BusinessInfo] = {}

    def _current(self, tenant_id: UUID, brand_id: UUID) -> BusinessInfo:
        if (tenant_id, brand_id) not in self.brands:
            raise BrandNotFound()
        return self._info.get((tenant_id, brand_id), BusinessInfo())

    def get(self, *, tenant_id: UUID, brand_id: UUID) -> BusinessInfo:
        return self._info.get((tenant_id, brand_id), BusinessInfo())

    def save_address(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        user_id: UUID | None,
        address: str | None,
        reference: str | None,
    ) -> None:
        self._info[(tenant_id, brand_id)] = replace(
            self._current(tenant_id, brand_id),
            address=address or "",
            address_reference=reference or "",
        )

    def save_website(
        self, *, tenant_id: UUID, brand_id: UUID, user_id: UUID | None, website: str | None
    ) -> None:
        self._info[(tenant_id, brand_id)] = replace(
            self._current(tenant_id, brand_id), website=website or ""
        )

    def replace_hours(
        self, *, tenant_id: UUID, brand_id: UUID, user_id: UUID | None, shifts: Sequence[Shift]
    ) -> None:
        self._info[(tenant_id, brand_id)] = replace(
            self._current(tenant_id, brand_id), shifts=tuple(shifts)
        )


def _require_brand(session: Session, tenant_id: UUID, brand_id: UUID) -> None:
    found = session.scalar(
        select(Brand.id).where(Brand.id == brand_id, Brand.tenant_id == tenant_id)
    )
    if found is None:
        raise BrandNotFound()


class PostgresBusinessInfoRepository:
    def get(self, *, tenant_id: UUID, brand_id: UUID) -> BusinessInfo:
        with tenant_session(tenant_id) as session:
            info = session.execute(
                select(
                    BrandBusinessInfo.address,
                    BrandBusinessInfo.address_reference,
                    BrandBusinessInfo.website,
                ).where(
                    BrandBusinessInfo.tenant_id == tenant_id,
                    BrandBusinessInfo.brand_id == brand_id,
                )
            ).one_or_none()
            rows = session.execute(
                select(
                    BrandOpeningHours.weekday,
                    BrandOpeningHours.opens_at,
                    BrandOpeningHours.closes_at,
                )
                .where(
                    BrandOpeningHours.tenant_id == tenant_id,
                    BrandOpeningHours.brand_id == brand_id,
                )
                .order_by(BrandOpeningHours.weekday, BrandOpeningHours.opens_at)
            ).all()
        return BusinessInfo(
            address=(info.address or "") if info else "",
            address_reference=(info.address_reference or "") if info else "",
            shifts=tuple(Shift(r.weekday, r.opens_at, r.closes_at) for r in rows),
            website=(info.website or "") if info else "",
        )

    def save_address(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        user_id: UUID | None,
        address: str | None,
        reference: str | None,
    ) -> None:
        self._upsert_info(
            tenant_id, brand_id, user_id, address=address, address_reference=reference
        )

    def save_website(
        self, *, tenant_id: UUID, brand_id: UUID, user_id: UUID | None, website: str | None
    ) -> None:
        self._upsert_info(tenant_id, brand_id, user_id, website=website)

    def _upsert_info(
        self, tenant_id: UUID, brand_id: UUID, user_id: UUID | None, **fields: str | None
    ) -> None:
        """Write only `fields` of the brand's row, keeping the others."""
        values = {**fields, "updated_by": user_id}
        statement = insert(BrandBusinessInfo).values(
            tenant_id=tenant_id, brand_id=brand_id, **values
        )
        with tenant_session(tenant_id) as session:
            _require_brand(session, tenant_id, brand_id)
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[BrandBusinessInfo.brand_id],
                    set_={**values, "updated_at": func.now()},
                )
            )

    def replace_hours(
        self, *, tenant_id: UUID, brand_id: UUID, user_id: UUID | None, shifts: Sequence[Shift]
    ) -> None:
        with tenant_session(tenant_id) as session:
            _require_brand(session, tenant_id, brand_id)
            session.execute(
                select(
                    func.pg_advisory_xact_lock(
                        func.hashtextextended(f"opening-hours:{brand_id}", 0)
                    )
                )
            )
            session.execute(
                delete(BrandOpeningHours).where(
                    BrandOpeningHours.tenant_id == tenant_id,
                    BrandOpeningHours.brand_id == brand_id,
                )
            )
            session.add_all(
                BrandOpeningHours(
                    tenant_id=tenant_id,
                    brand_id=brand_id,
                    weekday=s.weekday,
                    opens_at=s.opens_at,
                    closes_at=s.closes_at,
                    updated_by=user_id,
                )
                for s in shifts
            )


class BusinessInfoService:
    def __init__(self, repo: BusinessInfoRepository) -> None:
        self._repo = repo

    def get(self, *, tenant_id: UUID, brand_id: UUID) -> BusinessInfo:
        return self._repo.get(tenant_id=tenant_id, brand_id=brand_id)

    def save_address(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        user_id: UUID | None,
        address: str,
        reference: str = "",
    ) -> BusinessInfo:
        """Both texts are kept on one line; an empty string clears the field."""
        cleaned = " ".join((address or "").split())
        note = " ".join((reference or "").split())
        if len(cleaned) > MAX_ADDRESS_CHARS:
            raise AddressTooLong()
        if len(note) > MAX_REFERENCE_CHARS:
            raise ReferenceTooLong()
        if note and not cleaned:
            raise ReferenceWithoutAddress()
        self._repo.save_address(
            tenant_id=tenant_id,
            brand_id=brand_id,
            user_id=user_id,
            address=cleaned or None,
            reference=note or None,
        )
        return self.get(tenant_id=tenant_id, brand_id=brand_id)

    def save_website(
        self, *, tenant_id: UUID, brand_id: UUID, user_id: UUID | None, website: str
    ) -> BusinessInfo:
        """Kept as `clean_website` leaves it; an empty string is refused (`remove_website`)."""
        self._repo.save_website(
            tenant_id=tenant_id,
            brand_id=brand_id,
            user_id=user_id,
            website=clean_website(website),
        )
        return self.get(tenant_id=tenant_id, brand_id=brand_id)

    def remove_website(
        self, *, tenant_id: UUID, brand_id: UUID, user_id: UUID | None
    ) -> BusinessInfo:
        self._repo.save_website(
            tenant_id=tenant_id, brand_id=brand_id, user_id=user_id, website=None
        )
        return self.get(tenant_id=tenant_id, brand_id=brand_id)

    def save_hours(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        user_id: UUID | None,
        shifts: Sequence[Shift],
    ) -> BusinessInfo:
        """Replace the week; no shifts clears it."""
        self._repo.replace_hours(
            tenant_id=tenant_id, brand_id=brand_id, user_id=user_id, shifts=clean_shifts(shifts)
        )
        return self.get(tenant_id=tenant_id, brand_id=brand_id)
