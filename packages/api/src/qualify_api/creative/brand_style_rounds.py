"""The rounds of brand styles the AI proposes (ADR 52 §2.10, m-25042555): who may ask for one,
when it is refused, and what the screen reads. The paid side is `brand_style_round_ai`.

A round is one Claude call that proposes `REQUESTED_N` styles. The ones that pass the checks are
stored as `ai_proposal` versions; none is ever activated here: the owner chooses.

- `request_automatic` — the brand's first round, once in its life (m-25042552). Asking again
  returns the round there is. One that failed before paying may be opened again, up to
  `AUTOMATIC_TRIES` in all. One that was paid and answered never is; one whose answer was lost (a
  deploy in the middle of the call) is, once: `LOST_TRIES`.
- `request_more` — «Ver otras opciones» (m-25042557), one `request_key` per tap.
- A brand that already uses a style never gets an automatic round; the worker asks again.
- Both refuse BEFORE spending when the switch is off, when the business has no logo or no photo
  that counts (`MissingMinimum.missing` says which) and when there are no rounds left.
- **One open round per brand**: two requests at once give the same round. The brand's lock
  decides, and `uq_brand_style_rounds_open` is there if the lock is ever bypassed. A round whose
  job is over (cancelled, or ended without settling it) is closed by the next request or reading,
  so it never blocks the brand.
- **What counts** (F6): the rounds that showed something. `FREE_ROUNDS` in all, and no round
  takes a creation: the fourth is refused. `MAX_PAID_ROUNDS` stops a brand whose rounds are paid
  and give nothing. **It is also the money cap of every brand**, with or without a row in
  `creative_engine_config`: five paid rounds of US$0.50 at most, US$2.50 in its whole life. The
  brand's monthly cap, where there is one, is asked too before paying.

Another round never touches the versions already stored nor the owner's favourites.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Final, Protocol
from uuid import UUID, uuid4

from qualify_creative.brand_system.proposals import PROPOSALS_PROMPT_VERSION
from qualify_creative.pricing import JsonPricingTable

from qualify_api.creative import brand_style_samples as samples
from qualify_api.creative.brand_style_samples import Material, StyleInputs
from qualify_api.creative.brand_style_switch import brand_style_enabled

logger = logging.getLogger("qualify_api.creative.brand_style_rounds")

REQUESTED_N: Final = 4
FREE_ROUNDS: Final = 3
MAX_PAID_ROUNDS: Final = 5
AUTOMATIC_TRIES: Final = 3
#: How many automatic rounds that were paid and lost are asked for again.
LOST_TRIES: Final = 1

ROUND_MODEL_ID: Final = "claude-opus-5-5"
ROUND_PRICING_VERSION: Final = "v12"
#: Provenance of the checks and the drawing; the validator and the library have their own.
ROUND_PIPELINE_VERSION: Final = "estilo-propuestas-1"

TRIGGER_AUTOMATIC: Final = "auto_minimum_data"
TRIGGER_OWNER: Final = "owner_more_options"

PENDING: Final = "pending"
RUNNING: Final = "running"
READY: Final = "ready"
FAILED: Final = "failed"
OPEN: Final = (PENDING, RUNNING)

# --- why a round failed (`brand_style_rounds.fail_reason`) ---------------------------------
SWITCHED_OFF: Final = "switched_off"
#: an automatic round of a brand that got its style meanwhile
ALREADY_STYLED: Final = "already_styled"
BUDGET_CAP: Final = "budget_cap"
OVER_ROUND_CAP: Final = "over_round_cap"
LOGO_UNREADABLE: Final = "logo_unreadable"
PHOTO_UNREADABLE: Final = "photo_unreadable"
PHOTO_TOO_SMALL: Final = "photo_too_small"
NOT_STARTED: Final = "not_started"
VENDOR_BUSY: Final = "vendor_busy"
RENDER_DOWN: Final = "render_down"
VENDOR_FAILED: Final = "vendor_failed"
#: the call may have been billed and its answer was not kept: never asked for again
UNCERTAIN: Final = "uncertain"
#: paid and read, but no candidate passed the checks
NONE_VALID: Final = "none_valid"

# --- what the owner can do about it (`StyleRound.problem`) ---------------------------------
PROBLEM_LOGO: Final = "logo"
PROBLEM_PHOTO: Final = "photo"
#: money: trying again does not help
PROBLEM_CAP: Final = "spending_cap"
PROBLEM_OTHER: Final = "other"
_PROBLEMS: Final = {
    LOGO_UNREADABLE: PROBLEM_LOGO,
    PHOTO_UNREADABLE: PROBLEM_PHOTO,
    PHOTO_TOO_SMALL: PROBLEM_PHOTO,
    BUDGET_CAP: PROBLEM_CAP,
    OVER_ROUND_CAP: PROBLEM_CAP,
}

_TRY_AGAIN = "No pudimos preparar las opciones. Intenta de nuevo en unos minutos."
_WRITE_TO_US = "No pudimos preparar más opciones por ahora. Escríbenos y lo revisamos contigo."
_MESSAGES: Final = {
    UNCERTAIN: "La preparación de tus opciones se interrumpió. Pídelas otra vez: esta no cuenta.",
    BUDGET_CAP: _WRITE_TO_US,
    OVER_ROUND_CAP: _WRITE_TO_US,
    LOGO_UNREADABLE: "No pudimos abrir tu logo. Súbelo de nuevo en PNG o JPG.",
    PHOTO_UNREADABLE: (
        "No pudimos abrir una de las fotos de tus productos. Elige otra o sube una nueva."
    ),
    PHOTO_TOO_SMALL: (
        "Una de las fotos de tus productos es muy pequeña. Elige otra o sube una más grande."
    ),
}


def round_cap_usd() -> Decimal:
    """The hard guard of one round (F7), from the price table."""
    table = JsonPricingTable(ROUND_PRICING_VERSION)
    return table.unit_price(model_id=ROUND_MODEL_ID, unit="per_brand_style_round_max")


class StyleRoundError(Exception):
    """A round that does not start. `message` is what the owner reads."""

    message = _TRY_AGAIN

    def __init__(self) -> None:
        super().__init__(self.message)


class StylesOff(StyleRoundError):
    message = "Las opciones de estilo todavía no están disponibles para tu negocio."


class AlreadyStyled(StyleRoundError):
    """The brand uses a style already, its own or a chosen one: no automatic round."""

    message = "Tu marca ya tiene su estilo."


class MissingMinimum(StyleRoundError):
    """Something the business has not loaded yet; nothing was spent. `choose_photo`: it has
    photos, but nobody confirmed any of them for this."""

    _NAMES = {samples.MISSING_LOGO: "tu logo", samples.MISSING_PHOTO: "una foto de un producto"}

    def __init__(self, missing: Sequence[str], *, choose_photo: bool = False) -> None:
        self.missing = tuple(missing)
        self.choose_photo = choose_photo and samples.MISSING_PHOTO in self.missing
        names = dict(self._NAMES)
        if self.choose_photo:
            names[samples.MISSING_PHOTO] = "que elijas la foto de un producto"
        what = " y ".join(names[m] for m in self.missing)
        self.message = f"Para mostrarte cómo se vería tu marca, falta: {what}."
        super().__init__()


class PhotoRefused(StyleRoundError):
    """A photo the owner confirmed cannot be used; nothing was spent."""

    def __init__(self, *, gone: bool) -> None:
        self.gone = gone
        self.message = (
            "Esa foto ya no está entre tus productos. Elige otra."
            if gone
            else _MESSAGES[PHOTO_TOO_SMALL]
        )
        super().__init__()


class PhotoChanged(StyleRoundError):
    """The owner confirmed a photo as it was shown, and its approved cutout is another one now
    (or there is none any more); nothing was spent. `photo_id`: which photo."""

    message = "Esta foto cambió. Mírala de nuevo antes de seguir."

    def __init__(self, photo_id: str = "") -> None:
        self.photo_id = photo_id
        super().__init__()


class NoRoundsLeft(StyleRoundError):
    message = "Ya viste todas las opciones disponibles. Elige la que más te guste."


class RoundsMoved(StyleRoundError):
    """There is a round the owner's screen did not know when it was tapped; nothing was opened."""

    message = "Ya hay propuestas más nuevas. Míralas antes de pedir otras."


class RoundsPaused(StyleRoundError):
    """`MAX_PAID_ROUNDS`: something is wrong with this brand's rounds, somebody has to look."""

    message = _WRITE_TO_US


# --- the round ----------------------------------------------------------------------------


@dataclass(frozen=True)
class AcceptedStyle:
    """A candidate that passed: its number in the answer, its version and its drawings
    (piece -> object key)."""

    n: int
    version_id: UUID
    samples: dict[str, str] = field(default_factory=dict)
    #: what the check of its words cost
    check_usd: Decimal = Decimal(0)


@dataclass(frozen=True)
class DiscardedStyle:
    n: int
    reasons: tuple[str, ...]
    check_usd: Decimal = Decimal(0)


@dataclass(frozen=True)
class StyleRound:
    id: UUID
    tenant_id: UUID
    brand_id: UUID
    request_key: str
    trigger: str
    requested_n: int
    status: str
    input_fingerprint: str
    inputs: StyleInputs
    model_id: str
    prompt_version: str
    pricing_table_version: str
    #: the cap until the call is quoted, then the worst that call can bill
    quoted_usd: Decimal
    created_at: datetime
    created_by: UUID | None = None
    #: the call and the checks of the candidates already settled
    cost_usd: Decimal = Decimal(0)
    vendor_request_started_at: datetime | None = None
    raw_response_key: str | None = None
    accepted: tuple[AcceptedStyle, ...] = ()
    discarded: tuple[DiscardedStyle, ...] = ()
    fail_reason: str | None = None
    finished_at: datetime | None = None

    @property
    def is_open(self) -> bool:
        return self.status in OPEN

    @property
    def paid(self) -> bool:
        return self.vendor_request_started_at is not None

    @property
    def done(self) -> frozenset[int]:
        """The candidates already settled."""
        return frozenset(c.n for c in (*self.accepted, *self.discarded))

    @property
    def problem(self) -> str | None:
        """Why the round failed, as the screen tells it apart; None when it did not fail or
        was not needed any more."""
        if self.status != FAILED or self.fail_reason == ALREADY_STYLED:
            return None
        return _PROBLEMS.get(self.fail_reason or "", PROBLEM_OTHER)

    @property
    def problem_text(self) -> str:
        """What the owner reads about `problem`; empty without one."""
        return _MESSAGES.get(self.fail_reason or "", _TRY_AGAIN) if self.problem else ""


@dataclass(frozen=True)
class StyleProposal:
    """A stored proposal as the screen shows it."""

    version_id: UUID
    round_id: UUID
    n: int
    name: str
    style_family: str
    favorite: bool
    #: piece -> object key of its drawing (`ObjectGate.open_object`)
    samples: dict[str, str]


@dataclass(frozen=True)
class StyleOptions:
    """Everything «¿Cómo se vería tu marca?» needs."""

    #: newest round first
    proposals: tuple[StyleProposal, ...]
    #: the round being prepared now
    preparing: StyleRound | None
    #: the newest round, when it failed
    failed: StyleRound | None
    rounds_left: int
    #: rounds are left but the brand is stopped (`RoundsPaused`): somebody has to look at it
    paused: bool
    #: the brand's newest round, whatever came of it: what `request_more(seen=…)` compares
    newest: UUID | None = None
    #: the logo of the round of the newest proposals, or of the one being prepared without any
    logo_key: str = ""


# --- storage ------------------------------------------------------------------------------


class RoundTx(Protocol):
    """The brand's rounds under its lock, oldest first."""

    rounds: list[StyleRound]

    def insert_with_job(self, new: StyleRound) -> None: ...

    def expedite(self, round_id: UUID) -> bool:
        """An automatic round still queued goes with what owners ask for; True if it moved."""


class RoundRepository(Protocol):
    def on_brand(self, tenant_id: UUID, brand_id: UUID) -> Any: ...

    def get(self, tenant_id: UUID, round_id: UUID) -> StyleRound | None: ...

    def start_request(
        self, tenant_id: UUID, round_id: UUID, *, at: datetime, quoted_usd: Decimal
    ) -> bool: ...

    def clear_request(self, tenant_id: UUID, round_id: UUID) -> None: ...

    def note_paid(
        self, tenant_id: UUID, round_id: UUID, *, cost_usd: Decimal, raw_response_key: str | None
    ) -> None:
        """The cost of the call, written once: a round that has a cost keeps it."""

    def note_accepted(self, tenant_id: UUID, round_id: UUID, style: AcceptedStyle) -> None: ...

    def note_discarded(self, tenant_id: UUID, round_id: UUID, style: DiscardedStyle) -> None: ...

    def settle(
        self, tenant_id: UUID, round_id: UUID, *, status: str, reason: str | None, at: datetime
    ) -> bool: ...

    def dead(self, tenant_id: UUID, brand_id: UUID) -> list[StyleRound]:
        """The open rounds whose job is over: nobody will settle them."""

    def version_round(self, tenant_id: UUID, version_id: UUID) -> UUID | None: ...

    def proposals(self, tenant_id: UUID, brand_id: UUID) -> list[StyleProposal]: ...


# --- the service --------------------------------------------------------------------------


def has_active_style(tenant_id: UUID, brand_id: UUID) -> bool:
    from qualify_api.creative.brand_style import active_style  # noqa: PLC0415

    return active_style(tenant_id=tenant_id, brand_id=brand_id) is not None


def _book_dead(one: StyleRound) -> None:
    from qualify_api.creative.brand_style_round_ai import (  # noqa: PLC0415
        production_round_executor,
    )

    production_round_executor().charge_if_paid(one)


class BrandStyleRounds:
    def __init__(
        self,
        repo: RoundRepository | None = None,
        *,
        read_material: samples.MaterialReader = samples.read_material,
        enabled: Callable[[UUID], bool] = brand_style_enabled,
        has_style: Callable[[UUID, UUID], bool] = has_active_style,
        book_dead: Callable[[StyleRound], None] = _book_dead,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        id_factory: Callable[[], UUID] = uuid4,
    ) -> None:
        self._repo: RoundRepository = repo or PostgresRoundRepository()
        self._read = read_material
        self._enabled = enabled
        self._has_style = has_style
        self._book_dead = book_dead
        self._clock = clock
        self._new_id = id_factory

    def request_automatic(
        self, tenant_id: UUID, brand_id: UUID, *, reviewed_photos: Collection[UUID] = ()
    ) -> StyleRound:
        """The brand's first round, or the round it already has. `reviewed_photos`: product
        photos somebody looked at and found clean; a photo with an approved cutout already
        counts; the photos of no failed round go first, and after them one of a failed round,
        alone, never one known to fail. Raises `StylesOff`, `AlreadyStyled`,
        `MissingMinimum`."""
        self._require_on(tenant_id)
        if self._has_style(tenant_id, brand_id):
            raise AlreadyStyled()
        self._release_dead(tenant_id, brand_id)
        with self._repo.on_brand(tenant_id, brand_id) as tx:
            current = _automatic_done(tx.rounds)
            failures = _photo_failures(tx.rounds)
        if current is not None:
            return current
        material = self._read(tenant_id, brand_id)
        material = replace(material, photos=_for_automatic(material, failures, reviewed_photos))
        inputs = _inputs(material, automatic=True, reviewed=reviewed_photos)
        with self._repo.on_brand(tenant_id, brand_id) as tx:
            current = _automatic_done(tx.rounds)
            if current is not None:
                return current
            tries = sum(1 for r in tx.rounds if r.trigger == TRIGGER_AUTOMATIC)
            key = automatic_request_key(brand_id, tries + 1)
            return self._open(tx, tenant_id, brand_id, inputs, TRIGGER_AUTOMATIC, key, None)

    def request_more(
        self,
        tenant_id: UUID,
        brand_id: UUID,
        *,
        request_key: str,
        user_id: UUID | None,
        photo_ids: Sequence[UUID] = (),
        shown_cuts: Sequence[str] | None = None,
        seen: str | None = None,
    ) -> StyleRound:
        """A round the owner asked for. `photo_ids`: the photos the owner confirmed, the main
        one first; no other photo is used. Without them, exactly the ones looked at for an
        earlier round, each with the cutout it had then: one that is gone or changed is refused,
        never replaced; with no earlier one, or if a round failed for one of them, the owner has
        to choose (`MissingMinimum.choose_photo`). The same `request_key`, or a tap while
        a round is being prepared, returns the round there is, with the photos it was asked with;
        if that one is automatic and still queued, it stops waiting behind the other automatic ones.
        `shown_cuts`: for each of `photo_ids`, the approved cutout the owner saw (its id, "" for
        none); if the round would use another one, `PhotoChanged`. None: not compared.
        `seen`: the `StyleOptions.newest` of the screen that was tapped ("" when it had none); with
        a newer one finished since, `RoundsMoved`, decided under the same lock that opens the round.
        None: not compared. Raises `StylesOff`, `MissingMinimum`, `PhotoRefused`, `PhotoChanged`,
        `NoRoundsLeft`, `RoundsPaused`, `RoundsMoved`."""
        self._require_on(tenant_id)
        self._release_dead(tenant_id, brand_id)
        with self._repo.on_brand(tenant_id, brand_id) as tx:
            current = _already_for_owner(tx, request_key)
            if current is None:
                _require_seen(tx.rounds, seen)
                _require_rounds_left(tx.rounds)
            earlier = _confirmed_before(tx.rounds)
            ids = {p.media_id for p in earlier}
            together = any(ids == set(one) for one in _photo_failures(tx.rounds))
            if together or ids & _failed_photos(tx.rounds):
                earlier = []
        if current is not None:
            return current
        material = self._read(tenant_id, brand_id)
        if not photo_ids:
            photo_ids = [UUID(p.media_id) for p in earlier]
            shown_cuts = [p.cut.cutout_id if p.cut else "" for p in earlier]
        if not photo_ids:
            missing = samples.missing_in(material, automatic=False) or (samples.MISSING_PHOTO,)
            raise MissingMinimum(missing, choose_photo=bool(material.photos))
        inputs = _inputs(material, automatic=False, confirmed=tuple(photo_ids))
        if shown_cuts is not None:
            _require_shown(material, photo_ids, shown_cuts)
        with self._repo.on_brand(tenant_id, brand_id) as tx:
            current = _already_for_owner(tx, request_key)
            if current is not None:
                return current
            _require_seen(tx.rounds, seen)
            _require_rounds_left(tx.rounds)
            return self._open(tx, tenant_id, brand_id, inputs, TRIGGER_OWNER, request_key, user_id)

    def missing(
        self, tenant_id: UUID, brand_id: UUID, *, reviewed_photos: Collection[UUID] = ()
    ) -> tuple[str, ...]:
        """What the automatic round still needs (`MISSING_LOGO`, `MISSING_PHOTO`)."""
        material = self._read(tenant_id, brand_id)
        return samples.missing_in(material, automatic=True, reviewed=reviewed_photos)

    def options(self, tenant_id: UUID, brand_id: UUID) -> StyleOptions:
        """What the screen shows. Raises `StylesOff`."""
        self._require_on(tenant_id)
        self._release_dead(tenant_id, brand_id)
        with self._repo.on_brand(tenant_id, brand_id) as tx:
            rounds = list(tx.rounds)
        last = rounds[-1] if rounds else None
        preparing = next((r for r in rounds if r.is_open), None)
        proposals = tuple(self._repo.proposals(tenant_id, brand_id))
        shown = proposals[0].round_id if proposals else preparing.id if preparing else None
        return StyleOptions(
            proposals=proposals,
            preparing=preparing,
            failed=last if last is not None and last.problem else None,
            rounds_left=rounds_left(rounds),
            paused=preparing is None and is_paused(rounds),
            newest=last.id if last is not None else None,
            logo_key=next((r.inputs.logo_key for r in rounds if r.id == shown), ""),
        )

    def failed_photos(self, tenant_id: UUID, brand_id: UUID) -> frozenset[str]:
        """The photos (`media_id`) known to fail (the only one of a round that failed for its
        photo): never proposed to the owner again."""
        with self._repo.on_brand(tenant_id, brand_id) as tx:
            return _failed_photos(tx.rounds)

    def _require_on(self, tenant_id: UUID) -> None:
        if not self._enabled(tenant_id):
            raise StylesOff()

    def _release_dead(self, tenant_id: UUID, brand_id: UUID) -> None:
        """Closes the open rounds nobody will work on any more: with what they have, or as
        failed. One that was paid and nobody booked is booked first, from its stored answer if
        there is one. An error here never reaches the screen: that round stays open, and the next
        reading or request tries again. Every step may be repeated."""
        for one in self._repo.dead(tenant_id, brand_id):
            try:
                if one.paid and not one.cost_usd:
                    self._book_dead(one)
                reason = None if one.accepted else UNCERTAIN if one.paid else NOT_STARTED
                status = READY if one.accepted else FAILED
                self._repo.settle(tenant_id, one.id, status=status, reason=reason, at=self._clock())
            except Exception:  # noqa: BLE001 — R2, the database: tried again (docstring)
                logger.exception("brand_style_rounds.not_released round=%s", one.id)
                continue
            logger.warning("brand_style_rounds.released round=%s status=%s", one.id, status)

    def _open(
        self,
        tx: RoundTx,
        tenant_id: UUID,
        brand_id: UUID,
        inputs: StyleInputs,
        trigger: str,
        request_key: str,
        user_id: UUID | None,
    ) -> StyleRound:
        new = StyleRound(
            id=self._new_id(),
            tenant_id=tenant_id,
            brand_id=brand_id,
            request_key=request_key,
            trigger=trigger,
            requested_n=REQUESTED_N,
            status=PENDING,
            input_fingerprint=inputs.fingerprint(),
            inputs=inputs,
            model_id=ROUND_MODEL_ID,
            prompt_version=PROPOSALS_PROMPT_VERSION,
            pricing_table_version=ROUND_PRICING_VERSION,
            quoted_usd=round_cap_usd(),
            created_at=self._clock(),
            created_by=user_id,
        )
        tx.insert_with_job(new)
        logger.info(
            "brand_style_rounds.opened tenant=%s brand=%s round=%s trigger=%s",
            tenant_id,
            brand_id,
            new.id,
            trigger,
        )
        return new


def _inputs(
    material: Material,
    *,
    automatic: bool,
    reviewed: Collection[UUID] = (),
    confirmed: Sequence[UUID] = (),
) -> StyleInputs:
    try:
        return samples.choose_inputs(
            material, automatic=automatic, reviewed=reviewed, confirmed=confirmed
        )
    except samples.MissingMaterial as exc:
        raise MissingMinimum(exc.missing, choose_photo=bool(material.photos)) from exc
    except samples.PhotoNotUsable as exc:
        raise PhotoRefused(gone=exc.gone) from exc


def _require_shown(material: Material, photo_ids: Sequence[UUID], cuts: Sequence[str]) -> None:
    now = {p.media_id: p.cut.cutout_id if p.cut else "" for p in material.photos}
    for photo_id, cut in zip(photo_ids, cuts, strict=True):
        if now.get(str(photo_id)) != cut:
            raise PhotoChanged(str(photo_id))


def _confirmed_before(rounds: Sequence[StyleRound]) -> list[samples.SamplePhoto]:
    """The photos of the newest round whose photos somebody looked at, as it used them: the
    owner confirmed them, or it was the automatic round, which only uses reviewed photos."""
    for one in reversed(rounds):
        if one.inputs.confirmed or one.trigger == TRIGGER_AUTOMATIC:
            return samples.request_photos(one.inputs)
    return []


def _photo_failures(rounds: Sequence[StyleRound]) -> list[list[str]]:
    """The photos of each round that failed for its photo, the main one first. The record
    does not say which of them it was."""
    failed = [r for r in rounds if r.problem == PROBLEM_PHOTO]
    return [[p.media_id for p in samples.request_photos(r.inputs)] for r in failed]


def _failed_photos(rounds: Sequence[StyleRound]) -> frozenset[str]:
    """The photos known to fail: the only one of a round that failed for its photo."""
    return frozenset(ids[0] for ids in _photo_failures(rounds) if len(ids) == 1)


def _for_automatic(
    material: Material, failures: Sequence[Sequence[str]], reviewed: Collection[UUID]
) -> list[samples.SamplePhoto]:
    """The photos the automatic round chooses from: those of no failed round, for every
    piece. With none of them left, ONE photo of the failed rounds, alone, never one known to
    fail: the one in the fewest of them."""
    if not failures:
        return list(material.photos)
    times = Counter(media_id for ids in failures for media_id in ids)
    untried = [p for p in material.photos if p.media_id not in times]

    def eligible(photos: list[samples.SamplePhoto]) -> list[samples.SamplePhoto]:
        of_these = replace(material, photos=photos)
        return samples.eligible_photos(of_these, automatic=True, reviewed=reviewed)

    if eligible(untried):
        return untried
    known = {ids[0] for ids in failures if len(ids) == 1}
    suspects = [p for p in eligible(list(material.photos)) if p.media_id not in known]
    suspects.sort(key=lambda p: (times[p.media_id], p.cut is None, not p.price))
    return suspects[:1] or untried


def automatic_request_key(brand_id: UUID, attempt: int = 1) -> str:
    suffix = "" if attempt == 1 else f":{attempt}"
    return hashlib.sha256(f"{brand_id}:auto_first{suffix}".encode()).hexdigest()


def _automatic_done(rounds: Sequence[StyleRound]) -> StyleRound | None:
    """The round that makes an automatic one unnecessary: one open or ready, one that was paid
    and failed, or the last automatic one when there were `AUTOMATIC_TRIES`, or more than
    `LOST_TRIES` lost their answer."""
    automatic = [r for r in rounds if r.trigger == TRIGGER_AUTOMATIC]
    lost = [r for r in automatic if r.paid and r.fail_reason == UNCERTAIN]
    for one in reversed(rounds):
        if one.is_open or one.status == READY or (one.paid and one not in lost):
            return one
    if len(automatic) >= AUTOMATIC_TRIES or len(lost) > LOST_TRIES:
        return automatic[-1]
    return None


def _already_for_owner(tx: RoundTx, request_key: str) -> StyleRound | None:
    """The round that answers this tap: the one it asked for before, or the open one, which the
    owner now waits for."""
    same = next((r for r in tx.rounds if r.request_key == request_key), None)
    found = same or next((r for r in tx.rounds if r.is_open), None)
    if found is not None and found.is_open and tx.expedite(found.id):
        logger.info("brand_style_rounds.expedited round=%s", found.id)
    return found


def _not_used(rounds: Sequence[StyleRound]) -> int:
    return max(0, FREE_ROUNDS - sum(1 for r in rounds if r.status == READY))


def is_paused(rounds: Sequence[StyleRound]) -> bool:
    return _not_used(rounds) > 0 and sum(1 for r in rounds if r.paid) >= MAX_PAID_ROUNDS


def rounds_left(rounds: Sequence[StyleRound]) -> int:
    """How many the owner may ask for now: none while the brand is paused."""
    return 0 if is_paused(rounds) else _not_used(rounds)


def _require_seen(rounds: Sequence[StyleRound], seen: str | None) -> None:
    if seen is not None and seen != (str(rounds[-1].id) if rounds else ""):
        raise RoundsMoved()


def _require_rounds_left(rounds: Sequence[StyleRound]) -> None:
    if is_paused(rounds):
        raise RoundsPaused()
    if not _not_used(rounds):
        raise NoRoundsLeft()


# --- in memory (tests) --------------------------------------------------------------------


class MemoryRoundRepository:
    def __init__(self) -> None:
        self.rounds: dict[UUID, StyleRound] = {}
        #: the rounds queued, in order
        self.jobs: list[UUID] = []
        #: the ones waiting behind everything an owner asks for
        self.nightly: set[UUID] = set()
        #: version -> (its round, name, family)
        self.versions: dict[UUID, tuple[UUID, str, str]] = {}
        self.favorites: set[UUID] = set()
        #: the rounds whose job is over
        self.over: set[UUID] = set()

    @contextmanager
    def on_brand(self, tenant_id: UUID, brand_id: UUID) -> Iterator[RoundTx]:
        repo = self

        class Tx:
            rounds = [
                r
                for r in repo.rounds.values()
                if r.tenant_id == tenant_id and r.brand_id == brand_id
            ]

            def insert_with_job(self, new: StyleRound) -> None:
                assert not any(r.is_open or r.request_key == new.request_key for r in self.rounds)
                repo.rounds[new.id] = new
                repo.jobs.append(new.id)
                if new.trigger == TRIGGER_AUTOMATIC:
                    repo.nightly.add(new.id)

            def expedite(self, round_id: UUID) -> bool:
                if round_id not in repo.nightly or repo.rounds[round_id].status != PENDING:
                    return False
                repo.nightly.remove(round_id)
                return True

        yield Tx()

    def get(self, tenant_id: UUID, round_id: UUID) -> StyleRound | None:
        found = self.rounds.get(round_id)
        return found if found is not None and found.tenant_id == tenant_id else None

    def _change(self, tenant_id: UUID, round_id: UUID, **changes: Any) -> bool:
        found = self.get(tenant_id, round_id)
        if found is None or not found.is_open:
            return False
        self.rounds[round_id] = replace(found, **changes)
        return True

    def start_request(
        self, tenant_id: UUID, round_id: UUID, *, at: datetime, quoted_usd: Decimal
    ) -> bool:
        found = self.get(tenant_id, round_id)
        if found is None or found.paid:
            return False
        return self._change(
            tenant_id,
            round_id,
            status=RUNNING,
            vendor_request_started_at=at,
            quoted_usd=quoted_usd,
        )

    def clear_request(self, tenant_id: UUID, round_id: UUID) -> None:
        self._change(tenant_id, round_id, status=PENDING, vendor_request_started_at=None)

    def note_paid(
        self, tenant_id: UUID, round_id: UUID, *, cost_usd: Decimal, raw_response_key: str | None
    ) -> None:
        found = self.get(tenant_id, round_id)
        if found is not None and not found.cost_usd:
            self._change(tenant_id, round_id, cost_usd=cost_usd, raw_response_key=raw_response_key)

    def note_accepted(self, tenant_id: UUID, round_id: UUID, style: AcceptedStyle) -> None:
        found = self.get(tenant_id, round_id)
        if found is not None and style.n not in found.done:
            cost = found.cost_usd + style.check_usd
            self._change(tenant_id, round_id, accepted=(*found.accepted, style), cost_usd=cost)

    def note_discarded(self, tenant_id: UUID, round_id: UUID, style: DiscardedStyle) -> None:
        found = self.get(tenant_id, round_id)
        if found is not None and style.n not in found.done:
            cost = found.cost_usd + style.check_usd
            self._change(tenant_id, round_id, discarded=(*found.discarded, style), cost_usd=cost)

    def settle(
        self, tenant_id: UUID, round_id: UUID, *, status: str, reason: str | None, at: datetime
    ) -> bool:
        return self._change(tenant_id, round_id, status=status, fail_reason=reason, finished_at=at)

    def dead(self, tenant_id: UUID, brand_id: UUID) -> list[StyleRound]:
        with self.on_brand(tenant_id, brand_id) as tx:
            return [r for r in tx.rounds if r.is_open and r.id in self.over]

    def version_round(self, tenant_id: UUID, version_id: UUID) -> UUID | None:
        found = self.versions.get(version_id)
        return found[0] if found else None

    def proposals(self, tenant_id: UUID, brand_id: UUID) -> list[StyleProposal]:
        mine = [
            r for r in self.rounds.values() if (r.tenant_id, r.brand_id) == (tenant_id, brand_id)
        ]
        return [
            StyleProposal(
                version_id=style.version_id,
                round_id=one.id,
                n=style.n,
                name=self.versions[style.version_id][1],
                style_family=self.versions[style.version_id][2],
                favorite=style.version_id in self.favorites,
                samples=style.samples,
            )
            for one in reversed(mine)
            for style in sorted(one.accepted, key=lambda s: s.n)
        ]


# --- Postgres -----------------------------------------------------------------------------

_TABLE = "brand_style_rounds"
_OPEN_SQL = "status IN ('pending', 'running')"


def _check_usd(item: dict[str, Any]) -> Decimal:
    return Decimal(item.get("check_usd") or 0)


def _round(row: Any) -> StyleRound:
    return StyleRound(
        id=row.id,
        tenant_id=row.tenant_id,
        brand_id=row.brand_id,
        request_key=row.request_key,
        trigger=row.trigger,
        requested_n=row.requested_n,
        status=row.status,
        input_fingerprint=row.input_fingerprint,
        inputs=StyleInputs.model_validate(row.inputs),
        model_id=row.model_id,
        prompt_version=row.prompt_version,
        pricing_table_version=row.pricing_table_version,
        quoted_usd=row.quoted_usd,
        created_at=row.created_at,
        created_by=row.created_by,
        cost_usd=row.cost_usd,
        vendor_request_started_at=row.vendor_request_started_at,
        raw_response_key=row.raw_response_key,
        accepted=tuple(
            AcceptedStyle(
                a["n"], UUID(a["version_id"]), dict(a.get("samples") or {}), _check_usd(a)
            )
            for a in row.accepted
        ),
        discarded=tuple(
            DiscardedStyle(d["n"], tuple(d["reasons"]), _check_usd(d)) for d in row.discarded
        ),
        fail_reason=row.fail_reason,
        finished_at=row.finished_at,
    )


class PostgresRoundRepository:
    """One `tenant_session` (`qualify_app`, RLS) per call or per transaction. Rows without
    `inputs` (written by hand before 0209) are not rounds of this service."""

    @contextmanager
    def on_brand(self, tenant_id: UUID, brand_id: UUID) -> Iterator[RoundTx]:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": f"brand-style-rounds:{brand_id}"},
            )
            rows = session.execute(
                text(
                    f"SELECT * FROM {_TABLE} WHERE brand_id = :brand AND inputs <> '{{}}'::jsonb "
                    "ORDER BY created_at, id"
                ),
                {"brand": brand_id},
            ).all()
            yield _PostgresTx(session, [_round(r) for r in rows])

    def get(self, tenant_id: UUID, round_id: UUID) -> StyleRound | None:
        row = self._run(
            tenant_id,
            f"SELECT * FROM {_TABLE} WHERE id = :id AND inputs <> '{{}}'::jsonb",
            id=round_id,
        )
        return _round(row) if row is not None else None

    def start_request(
        self, tenant_id: UUID, round_id: UUID, *, at: datetime, quoted_usd: Decimal
    ) -> bool:
        return self._change(
            tenant_id,
            round_id,
            "status = 'running', vendor_request_started_at = :at, quoted_usd = :quoted",
            "vendor_request_started_at IS NULL",
            at=at,
            quoted=quoted_usd,
        )

    def clear_request(self, tenant_id: UUID, round_id: UUID) -> None:
        self._change(
            tenant_id, round_id, "status = 'pending', vendor_request_started_at = NULL", "true"
        )

    def note_paid(
        self, tenant_id: UUID, round_id: UUID, *, cost_usd: Decimal, raw_response_key: str | None
    ) -> None:
        self._change(
            tenant_id,
            round_id,
            "cost_usd = :cost, raw_response_key = :raw",
            "cost_usd = 0",
            cost=cost_usd,
            raw=raw_response_key,
        )

    def note_accepted(self, tenant_id: UUID, round_id: UUID, style: AcceptedStyle) -> None:
        item = {"n": style.n, "version_id": str(style.version_id), "samples": style.samples}
        self._append(tenant_id, round_id, "accepted", item, style.check_usd)

    def note_discarded(self, tenant_id: UUID, round_id: UUID, style: DiscardedStyle) -> None:
        item = {"n": style.n, "reasons": list(style.reasons)}
        self._append(tenant_id, round_id, "discarded", item, style.check_usd)

    def _append(
        self, tenant_id: UUID, round_id: UUID, column: str, item: dict[str, Any], check: Decimal
    ) -> None:
        self._change(
            tenant_id,
            round_id,
            f"{column} = {column} || CAST(:item AS jsonb), cost_usd = cost_usd + :check",
            "NOT (accepted || discarded) @> CAST(:number AS jsonb)",
            item=json.dumps([{**item, "check_usd": str(check)}], ensure_ascii=False),
            number=json.dumps([{"n": item["n"]}]),
            check=check,
        )

    def settle(
        self, tenant_id: UUID, round_id: UUID, *, status: str, reason: str | None, at: datetime
    ) -> bool:
        return self._change(
            tenant_id,
            round_id,
            "status = :status, fail_reason = :reason, finished_at = :at, "
            "valid_count = jsonb_array_length(accepted)",
            "true",
            status=status,
            reason=reason,
            at=at,
        )

    def dead(self, tenant_id: UUID, brand_id: UUID) -> list[StyleRound]:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text(
                    f"SELECT r.* FROM {_TABLE} r WHERE r.brand_id = :brand AND r.{_OPEN_SQL} "
                    "AND r.inputs <> '{}'::jsonb AND NOT EXISTS (SELECT 1 FROM creative_jobs j "
                    "WHERE j.brand_style_round_id = r.id "
                    "AND j.status IN ('queued', 'claimed', 'submitted'))"
                ),
                {"brand": brand_id},
            ).all()
        return [_round(row) for row in rows]

    def version_round(self, tenant_id: UUID, version_id: UUID) -> UUID | None:
        row = self._run(
            tenant_id, "SELECT round_id FROM brand_style_versions WHERE id = :id", id=version_id
        )
        return row.round_id if row is not None else None

    def proposals(self, tenant_id: UUID, brand_id: UUID) -> list[StyleProposal]:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text(f"""
                SELECT v.id, r.id AS round_id, (a.item ->> 'n')::int AS n, v.name, v.style_family,
                       a.item -> 'samples' AS samples, f.version_id IS NOT NULL AS favorite
                FROM {_TABLE} r
                CROSS JOIN LATERAL jsonb_array_elements(r.accepted) AS a (item)
                JOIN brand_style_versions v
                  ON v.id = (a.item ->> 'version_id')::uuid AND v.brand_id = r.brand_id
                LEFT JOIN brand_style_favorites f
                  ON f.brand_id = r.brand_id AND f.version_id = v.id
                WHERE r.brand_id = :brand AND r.status = 'ready'
                ORDER BY r.created_at DESC, n
                """),
                {"brand": brand_id},
            ).all()
        return [
            StyleProposal(
                version_id=row.id,
                round_id=row.round_id,
                n=row.n,
                name=row.name,
                style_family=row.style_family,
                favorite=row.favorite,
                samples=dict(row.samples or {}),
            )
            for row in rows
        ]

    @staticmethod
    def _run(tenant_id: UUID, sql: str, **params: Any) -> Any | None:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            return session.execute(text(sql), params).one_or_none()

    def _change(
        self, tenant_id: UUID, round_id: UUID, sets: str, where: str, **params: Any
    ) -> bool:
        """Only an open round changes: a settled one is history."""
        row = self._run(
            tenant_id,
            f"UPDATE {_TABLE} SET {sets} WHERE id = :id AND {_OPEN_SQL} AND {where} RETURNING id",
            id=round_id,
            **params,
        )
        return row is not None


class _PostgresTx:
    def __init__(self, session: Any, rounds: list[StyleRound]) -> None:
        self._session = session
        self.rounds = rounds

    def insert_with_job(self, new: StyleRound) -> None:
        from qualify_api.creative import job_queue as q  # noqa: PLC0415
        from qualify_api.creative.brand_style_models import BrandStyleRound  # noqa: PLC0415

        self._session.add(
            BrandStyleRound(
                id=new.id,
                tenant_id=new.tenant_id,
                brand_id=new.brand_id,
                request_key=new.request_key,
                trigger=new.trigger,
                requested_n=new.requested_n,
                status=new.status,
                input_fingerprint=new.input_fingerprint,
                inputs=new.inputs.model_dump(mode="json"),
                model_id=new.model_id,
                prompt_version=new.prompt_version,
                pricing_table_version=new.pricing_table_version,
                quoted_usd=new.quoted_usd,
                created_by=new.created_by,
                created_at=new.created_at,
            )
        )
        self._session.flush()
        q.enqueue_brand_style_round_job(
            self._session,
            tenant_id=new.tenant_id,
            round_id=new.id,
            pricing_version=new.pricing_table_version,
            pipeline_version=ROUND_PIPELINE_VERSION,
            automatic=new.trigger == TRIGGER_AUTOMATIC,
        )
        self.rounds.append(new)

    def expedite(self, round_id: UUID) -> bool:
        from qualify_api.creative import job_queue as q  # noqa: PLC0415

        return q.expedite_brand_style_round_job(self._session, round_id)
