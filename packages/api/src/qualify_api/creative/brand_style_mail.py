"""Tells the owner by email that a round of brand styles is ready (m-25389269).

**Once per round.** The only caller is the executor that moved the round to `ready`
(`brand_style_round_ai._settle`, a conditional update only one worker wins), and Resend's
`Idempotency-Key` is derived from the round. Nothing is stored about the email itself, so it is
never retried: one that fails is logged and lost, and the round stays ready.

A round closed by `BrandStyleRounds._release_dead` sends nothing: that happens while somebody
reads or asks for the options.

**Not sent** with the switch off or when the brand already chose one of the options. The options
are only shown once the round is `ready`, so nobody has opened them before this moment.

**Who.** The business's owner with a confirmed address (`auth.confirmed_email`, fail closed);
the first one when there are several.

Logs carry ids and an error's type only, never an address, a name or an exception's text.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from qualify_api.auth.confirmed_email import confirmed_email
from qualify_api.creative.brand_style_switch import brand_style_enabled
from qualify_api.mail import Mailer, default_mailer
from qualify_api.mail.brand_style import options_ready_mail
from qualify_api.mail.config import public_app_url

if TYPE_CHECKING:
    from qualify_api.creative.brand_style_rounds import StyleRound

logger = logging.getLogger(__name__)

Verifier = Callable[[UUID, str], str | None]


class StyleMailReads(Protocol):
    def chosen(self, tenant_id: UUID, brand_id: UUID, version_ids: Sequence[UUID]) -> bool: ...

    def business(self, tenant_id: UUID, brand_id: UUID) -> str: ...

    def owners(self, tenant_id: UUID) -> list[tuple[UUID, str]]:
        """(auth user id, email) of the owners with a login, oldest first."""

    def has_style(self, tenant_id: UUID, brand_id: UUID) -> bool:
        """Whether the brand uses a style now."""


def send_ready_mail(
    one: StyleRound,
    *,
    reads: StyleMailReads | None = None,
    mailer: Callable[[], Mailer] = default_mailer,
    verify: Verifier = confirmed_email,
    base_url: Callable[[], str] = public_app_url,
    enabled: Callable[[UUID], bool] = brand_style_enabled,
) -> bool:
    """Send the email of this round, just made `ready`; True when it went out. Never raises."""
    try:
        if not one.accepted or not enabled(one.tenant_id):
            return False
        reads = reads or PostgresStyleMailReads()
        if reads.chosen(one.tenant_id, one.brand_id, [s.version_id for s in one.accepted]):
            return False
        to = _first_confirmed(reads.owners(one.tenant_id), verify, one)
        if to is None:
            logger.info("brand_style_mail.no_recipient tenant=%s round=%s", one.tenant_id, one.id)
            return False
        mailer().send(
            options_ready_mail(
                to=to,
                business=reads.business(one.tenant_id, one.brand_id),
                count=len(one.accepted),
                has_style=_has_style(reads, one),
                base_url=base_url(),
                idempotency_key=f"brand-style-ready/{one.id}",
            )
        )
    except Exception as exc:  # noqa: BLE001 — an email never fails the round
        # no traceback nor text: a database or provider error may carry the address
        logger.warning(
            "brand_style_mail.not_sent tenant=%s round=%s error_type=%s",
            one.tenant_id,
            one.id,
            type(exc).__name__,
        )
        return False
    logger.info("brand_style_mail.sent tenant=%s round=%s", one.tenant_id, one.id)
    return True


def _first_confirmed(
    owners: Sequence[tuple[UUID, str]], verify: Verifier, one: StyleRound
) -> str | None:
    """The first confirmed address; an owner who cannot be checked is passed over."""
    for auth_user_id, email in owners:
        try:
            if confirmed := verify(auth_user_id, email):
                return confirmed
        except Exception as exc:  # noqa: BLE001 — the next owner may still receive it
            logger.warning(
                "brand_style_mail.owner_unverified tenant=%s round=%s user=%s error_type=%s",
                one.tenant_id,
                one.id,
                auth_user_id,
                type(exc).__name__,
            )
    return None


def _has_style(reads: StyleMailReads, one: StyleRound) -> bool:
    """False when it cannot be read: the email goes without that sentence."""
    try:
        return reads.has_style(one.tenant_id, one.brand_id)
    except Exception as exc:  # noqa: BLE001 — one sentence never costs the email
        logger.warning(
            "brand_style_mail.style_not_read round=%s error_type=%s", one.id, type(exc).__name__
        )
        return False


class PostgresStyleMailReads:
    """One `tenant_session` (RLS) per read."""

    def chosen(self, tenant_id: UUID, brand_id: UUID, version_ids: Sequence[UUID]) -> bool:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import select  # noqa: PLC0415

        from qualify_api.creative.brand_style_models import BrandStyleActivation  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            found = session.scalar(
                select(BrandStyleActivation.id)
                .where(
                    BrandStyleActivation.brand_id == brand_id,
                    BrandStyleActivation.version_id.in_(version_ids),
                )
                .limit(1)
            )
        return found is not None

    def business(self, tenant_id: UUID, brand_id: UUID) -> str:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import func, select  # noqa: PLC0415

        from qualify_api.tenancy.models import Brand, Tenant  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            return session.scalars(
                select(func.coalesce(func.nullif(Brand.name, ""), Tenant.name))
                .select_from(Brand)
                .join(Tenant, Tenant.id == Brand.tenant_id)
                .where(Brand.id == brand_id)
            ).one()

    def owners(self, tenant_id: UUID) -> list[tuple[UUID, str]]:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import select  # noqa: PLC0415

        from qualify_api.tenancy.models import TenantMember, User  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            rows = session.execute(
                select(User.auth_user_id, User.email)
                .join(TenantMember, TenantMember.user_id == User.id)
                .where(
                    User.tenant_id == tenant_id,
                    TenantMember.tenant_id == tenant_id,
                    TenantMember.role == "owner",
                    User.auth_user_id.is_not(None),
                )
                .order_by(TenantMember.created_at, TenantMember.id)
            ).all()
        return [(row.auth_user_id, row.email) for row in rows]

    def has_style(self, tenant_id: UUID, brand_id: UUID) -> bool:
        from qualify_api.creative.brand_style_rounds import has_active_style  # noqa: PLC0415

        return has_active_style(tenant_id, brand_id)
