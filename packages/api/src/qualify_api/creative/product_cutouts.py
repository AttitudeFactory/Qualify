"""The cutout of a product photo and the owner's word on it (ADR 52 §2.8, m-25042551,
table `product_media_cutouts`, migration 0205).

**What starts one.** Today only the owner, with `request_cutout`: automatic cutting is OFF
(`CUT_NEW_PHOTOS_AUTOMATICALLY`). With it on, every NEW photo that enters the catalog
(`CatalogService.add_media` → `cut_new_photo`), while `QUALIFY_BRAND_STYLE` is on for the
business. Not for a business
whose saved sector is `SECTORS_NOT_CUT` (a house or a beach is not a product to cut out),
nor over `DAILY_PHOTO_CAP`: those photos, and the ones already in the catalog when the
switch is turned on, are NOT cut by themselves — the owner asks for one with
`request_cutout`, and meanwhile the photo is used whole, inside the brand's frame.

**The attempts of one photo**, each a row with its own quote, its own job and its own cost:

1. key colour (green, or magenta for a saturated green product);
2. the other key, once: by itself when the rule refused the first cut and says the other key is
   worth it (`qualify_creative.product_cutout.judge_cut`), or when the owner rejects a first
   cutout the rule accepted and asks for the other way.

The outline traced by Claude (`claude_outline`) was the third way until m-25388106: it is no
longer opened. Its rows stay: they are listed, and can be approved, rejected and used.

A removed product (`is_active` false) is ignored: nothing of it is listed, queued, cut or
paid, also for a job queued before the removal.

No step is opened twice by itself. A step whose paid call was started is taken, unless its
result was lost (a dead worker, a failure of ours): then nothing else paid opens by itself, and
the owner may ask again. When the keys give nothing, the better of the refused key cuts is
shown, when there is a usable one; else, or when the owner rejects what there is, the whole
photo stays.

**The owner decides** (`approve`, `reject`, `stop_using`): `ready` → `approved` ·
`rejected`; `approved` → `retired`; `rejected` · `retired` → `approved` without a new paid
call. Approving retires the photo's previous approved cutout in the same transaction, with
the photo's row locked. A piece only ever gets `approved_cutout`.

It is our cost: no creation is taken (`creation_charge_id` is NULL by a CHECK) and the owner
sees no price. Every read and write is the business's own (`tenant_session`, RLS)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Final, Protocol
from uuid import UUID, uuid4

from qualify_creative import product_cutout as pc

from qualify_api.creative.brand_style_switch import brand_style_enabled

logger = logging.getLogger("qualify_api.creative.product_cutouts")

METHOD_KEY: Final = "seedream_key"
METHOD_OUTLINE: Final = "claude_outline"

PENDING: Final = "pending"
READY: Final = "ready"
FAILED: Final = "failed"
APPROVED: Final = "approved"
REJECTED: Final = "rejected"
RETIRED: Final = "retired"

TRIGGER_UPLOAD: Final = "upload"
TRIGGER_OWNER: Final = "owner"
TRIGGER_RETRY: Final = "retry"
TRIGGER_SECOND_WAY: Final = "second_way"

#: Cut every new catalog photo by itself. Off until the founder decides (RECORTE-005 did not
#: confirm the rule, ADR 52 §2.8); set to True to turn it on. `request_cutout` is not affected.
CUT_NEW_PHOTOS_AUTOMATICALLY: Final[bool] = False
#: Photos a business can have cut in one of its days, uploaded or asked for. A photo costs
#: US$0.045; with the second key US$0.09. A bulk import cannot pass ~US$2.25 a day per
#: business.
DAILY_PHOTO_CAP: Final = 25
#: Saved sectors whose photos are not cut by themselves (`brand_kit_details.connect.sector`,
#: the niches of `referentes.discovery_seed`).
SECTORS_NOT_CUT: Final = frozenset({"real_estate", "travel_lifestyle"})

#: R2 (outside `t/`): `seasonal/{tenant}/{brand}/recortes/{id}-{n}.webp`.
CUTOUT_FOLDER: Final = "recortes"
VIEW_FILE: Final = 1
RAW_FILE: Final = 2

#: A job of the outline queued before it was retired (m-25388106): nothing is paid.
WAY_RETIRED: Final = "way_retired"
#: Failures that did not reach the vendor, or that no other way would solve.
NO_SOURCE: Final = "no_source"
SWITCHED_OFF: Final = "switched_off"
BUDGET_CAP: Final = "budget_cap"
VENDOR_FAILED: Final = "vendor_failed"
UNCERTAIN: Final = "uncertain"
LOST_RESULT: Final = "lost_result"
NOT_STARTED: Final = "not_started"
#: Paid, and something of ours failed: no other paid way opens by itself.
NOT_RECORDED: Final = "not_recorded"
#: The call was paid, or may have been, and its result is gone: the owner may ask again.
_RESULT_GONE: Final = frozenset({UNCERTAIN, LOST_RESULT, NOT_RECORDED})
_NO_OTHER_WAY: Final = _RESULT_GONE | {NO_SOURCE, SWITCHED_OFF, BUDGET_CAP, NOT_STARTED}

#: `PhotoCutout.state`, what the screen says.
STATE_NONE: Final = "none"
STATE_WORKING: Final = "working"
STATE_READY: Final = "ready"
STATE_SECOND_READY: Final = "second_ready"
STATE_APPROVED: Final = "approved"
STATE_REJECTED: Final = "rejected"
STATE_NOTHING_WORKED: Final = "nothing_worked"
STATES_TO_REVIEW: Final = frozenset({STATE_READY, STATE_SECOND_READY})


# --- errors: every one carries the owner's words -------------------------------------------


class ProductCutoutError(ValueError):
    """Base: `message` is what the screen shows."""

    message = "No pudimos guardar tu respuesta. Inténtalo de nuevo."

    def __init__(self, message: str | None = None) -> None:
        if message:
            self.message = message
        super().__init__(self.message)


class CutoutsOff(ProductCutoutError):
    message = (
        "Quitar el fondo todavía no está disponible para tu negocio. "
        "Seguimos usando tu foto completa."
    )


class PhotoGone(ProductCutoutError):
    message = "Esta foto ya no está en tu catálogo. No hay nada que revisar."


class CutoutNotFound(ProductCutoutError):
    message = "No encontramos esa foto sin fondo. Actualiza la página."


class CutoutChanged(ProductCutoutError):
    """The row is not in a status the action accepts (another tap, the worker)."""

    message = "Esta foto sin fondo cambió mientras tanto. Actualiza la página."


class DailyCapReached(ProductCutoutError):
    message = (
        f"Por hoy ya quitamos el fondo de {DAILY_PHOTO_CAP} fotos de tu negocio. "
        "Mañana puedes seguir. Mientras tanto usamos tu foto completa."
    )


# --- records ------------------------------------------------------------------------------


@dataclass(frozen=True)
class CutoutPhoto:
    """A catalog photo (`product_media`): the original, never touched."""

    media_id: UUID
    tenant_id: UUID
    brand_id: UUID
    product_id: UUID
    product_name: str
    object_key: str
    is_primary: bool = False


@dataclass(frozen=True)
class Cutout:
    """One attempt (a row of `product_media_cutouts`)."""

    id: UUID
    tenant_id: UUID
    brand_id: UUID
    product_id: UUID | None
    #: None once the photo was removed: never approved again, never cut.
    source_media_id: UUID | None
    source_object_key: str
    version: int
    method: str
    trigger: str
    model_id: str
    prompt_version: str
    pipeline_version: str
    pricing_table_version: str
    quoted_usd: Decimal
    request_key: str
    attempt: int = 1
    key_color: str | None = None
    status: str = PENDING
    fail_reason: str | None = None
    #: The image the owner looks at, for both methods (WebP with alpha, already trimmed).
    object_key: str | None = None
    #: Seedream's image as it came: a better cut can be made later without paying again.
    raw_object_key: str | None = None
    width: int | None = None
    height: int | None = None
    #: `claude_outline`: polygons in the photo's normalised coordinates, and the photo's
    #: upright size — `product.outline` and `product.photo_size` of `brand_still`.
    outline: pc.Outline | None = None
    photo_width: int | None = None
    photo_height: int | None = None
    #: Where the product was in the image it was cut from (left, top, right, bottom; 0–1).
    bbox: tuple[float, ...] | None = None
    key_left: Decimal | None = None
    cost_usd: Decimal = Decimal(0)
    vendor_request_id: str | None = None
    vendor_request_started_at: datetime | None = None
    creation_charge_id: UUID | None = None
    created_by: UUID | None = None
    created_at: datetime | None = None
    finished_at: datetime | None = None
    approved_by: UUID | None = None
    approved_at: datetime | None = None

    @property
    def is_outline(self) -> bool:
        return self.method == METHOD_OUTLINE

    @property
    def spent(self) -> bool:
        """Its step is taken: running, no key colour fits, or its paid call was started and
        its result was not lost."""
        return (
            self.status == PENDING
            or self.fail_reason == pc.NO_KEY
            or (self.vendor_request_started_at is not None and self.fail_reason not in _RESULT_GONE)
        )


@dataclass(frozen=True)
class PhotoCutout:
    """What the screen shows of one photo: the original beside its cutout."""

    photo: CutoutPhoto
    state: str = STATE_NONE
    #: The one to compare or show again; None while working and when there is no image.
    cutout: Cutout | None = None
    #: «Probar de otra forma» would open the other key.
    can_try_other_way: bool = False
    #: The other way the owner asked for gave nothing: `cutout` is the earlier one, again.
    other_way_failed: bool = False
    #: «Recortar esta foto» would open the first attempt.
    can_request: bool = False
    #: Since when it is working («Está tardando más de lo normal» over 2 minutes).
    working_since: datetime | None = None

    @property
    def to_review(self) -> bool:
        return self.state in STATES_TO_REVIEW


def _step_spent(rows: Sequence[Cutout], attempt: int) -> bool:
    return any(r.method == METHOD_KEY and r.attempt == attempt and r.spent for r in rows)


def _can_request(rows: Sequence[Cutout]) -> bool:
    """Whether «Recortar esta foto» would open the first attempt: only when nothing waits for
    the owner, nothing was ever shown and it was not paid yet."""
    return all(r.status == FAILED for r in rows) and not _step_spent(rows, 1)


def _other_way_failed(shown: Cutout, rows: Sequence[Cutout]) -> bool:
    # Only a cut the rule accepted can be followed by a way the owner asked for. A refused one
    # on screen comes from the automatic attempts (old outlines included): nothing to explain.
    return shown.fail_reason is None and any(
        r.status == FAILED and r.version > shown.version for r in rows
    )


def _can_try_other_key(shown: Cutout, rows: Sequence[Cutout]) -> bool:
    """Whether «Probar de otra forma» would open the second key: the rule accepted the cut on
    screen (on a refused one it already decided about the other key) and it was not tried."""
    first = shown.method == METHOD_KEY and shown.attempt == 1
    if not first or shown.fail_reason is not None or _other_way_failed(shown, rows):
        return False
    return not _step_spent(rows, 2)


def view_of(photo: CutoutPhoto, rows: Sequence[Cutout]) -> PhotoCutout:
    """The photo's state, from its attempts: what is running, else what waits for the owner,
    else the approved one, else what there was."""
    newest = sorted(rows, key=lambda r: r.version, reverse=True)

    def last(status: str) -> Cutout | None:
        return next((r for r in newest if r.status == status), None)

    if (row := last(PENDING)) is not None:
        return PhotoCutout(photo, STATE_WORKING, working_since=row.created_at)
    if (row := last(READY)) is not None:
        state = STATE_SECOND_READY if row.is_outline else STATE_READY
        other_way = _can_try_other_key(row, newest)
        return PhotoCutout(
            photo,
            state,
            row,
            can_try_other_way=other_way,
            other_way_failed=_other_way_failed(row, newest),
        )
    if (row := last(APPROVED)) is not None:
        return PhotoCutout(photo, STATE_APPROVED, row)
    shown = next((r for r in newest if r.status in (REJECTED, RETIRED)), None)
    if shown is not None:
        other_way = _can_try_other_key(shown, newest)
        return PhotoCutout(photo, STATE_REJECTED, shown, can_try_other_way=other_way)
    state = STATE_NOTHING_WORKED if newest else STATE_NONE
    return PhotoCutout(photo, state, can_request=_can_request(newest))


# --- seams --------------------------------------------------------------------------------


class CutoutTx(Protocol):
    """One transaction with the photo's row and its attempts LOCKED."""

    #: None when the photo is gone, is not a photo, or is another business's.
    photo: CutoutPhoto | None
    rows: list[Cutout]

    def photos_opened_today(self) -> int:
        """Photos of the brand opened today (its own day), one counter at a time."""
        ...

    def insert_with_job(self, cutout: Cutout) -> None: ...

    def save(self, cutout: Cutout) -> None: ...


class CutoutRepository(Protocol):
    def on_photo(self, tenant_id: UUID, brand_id: UUID, media_id: UUID) -> Any:
        """Context manager → `CutoutTx` of that photo."""
        ...

    def on_cutout(self, tenant_id: UUID, cutout_id: UUID) -> Any:
        """Context manager → `CutoutTx` of that attempt's photo (its row included)."""
        ...

    def get(self, tenant_id: UUID, cutout_id: UUID) -> Cutout | None: ...

    def list_brand(
        self, tenant_id: UUID, brand_id: UUID, *, media_id: UUID | None = None
    ) -> list[tuple[CutoutPhoto, list[Cutout]]]:
        """The brand's photos with their attempts, main photos first; without `media_id`,
        only the photos that have some."""
        ...

    def start_request(
        self, tenant_id: UUID, cutout_id: UUID, *, at: datetime, key_color: str | None
    ) -> bool:
        """Stamp the paid call BEFORE it is made — once; False when it was already."""
        ...

    def clear_request(self, tenant_id: UUID, cutout_id: UUID) -> None:
        """Undo the stamp: the vendor answered that it created nothing, so nothing was paid."""
        ...

    def sector(self, tenant_id: UUID, brand_id: UUID) -> str: ...


# --- the service --------------------------------------------------------------------------


class ProductCutoutService:
    def __init__(
        self,
        repo: CutoutRepository | None = None,
        *,
        enabled: Callable[[UUID], bool] = brand_style_enabled,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        id_factory: Callable[[], UUID] = uuid4,
        daily_cap: int = DAILY_PHOTO_CAP,
    ) -> None:
        self._repo: CutoutRepository = repo or PostgresCutoutRepository()
        self._enabled = enabled
        self._clock = clock
        self._new_id = id_factory
        self._daily_cap = daily_cap

    # --- what starts one ----------------------------------------------------------------

    def cut_new_photo(self, tenant_id: UUID, brand_id: UUID, media_id: UUID) -> Cutout | None:
        """A new photo entered the catalog: cut it, or do nothing (automatic cutting off, the
        switch off, a sector that is not cut, the day's cap). Never raises: the photo is
        already saved."""
        try:
            if not CUT_NEW_PHOTOS_AUTOMATICALLY or not self._enabled(tenant_id):
                return None
            if self._repo.sector(tenant_id, brand_id) in SECTORS_NOT_CUT:
                logger.info("product_cutouts.sector_not_cut tenant=%s", tenant_id)
                return None
            rows = self._open_first(tenant_id, brand_id, media_id, None, TRIGGER_UPLOAD)
            return rows[-1]
        except DailyCapReached:
            logger.warning(
                "product_cutouts.daily_cap tenant=%s brand=%s cap=%d media=%s",
                tenant_id,
                brand_id,
                self._daily_cap,
                media_id,
            )
        except Exception:  # noqa: BLE001 — the upload does not fail for its cutout
            logger.exception("product_cutouts.not_started tenant=%s media=%s", tenant_id, media_id)
        return None

    def request_cutout(
        self, tenant_id: UUID, brand_id: UUID, media_id: UUID, user_id: UUID | None
    ) -> PhotoCutout:
        """«Recortar esta foto»: the owner asks for a photo that has none (an older one, one
        over the cap, a realtor's). Asking again returns what there is, never a new call."""
        if not self._enabled(tenant_id):
            raise CutoutsOff()
        self._open_first(tenant_id, brand_id, media_id, user_id, TRIGGER_OWNER)
        return self.photo(tenant_id, brand_id, media_id)

    def _open_first(
        self,
        tenant_id: UUID,
        brand_id: UUID,
        media_id: UUID,
        user_id: UUID | None,
        trigger: str,
    ) -> list[Cutout]:
        with self._repo.on_photo(tenant_id, brand_id, media_id) as tx:
            if tx.photo is None:
                raise PhotoGone()
            if not _can_request(tx.rows):
                return list(tx.rows)
            if tx.photos_opened_today() >= self._daily_cap:
                raise DailyCapReached()
            self._open(tx, tx.photo, trigger, user_id=user_id)
            return list(tx.rows)

    def _open(
        self,
        tx: CutoutTx,
        photo: CutoutPhoto,
        trigger: str,
        *,
        attempt: int = 1,
        key_color: str | None = None,
        user_id: UUID | None = None,
    ) -> Cutout:
        version = max((r.version for r in tx.rows), default=0) + 1
        cutout = Cutout(
            id=self._new_id(),
            tenant_id=photo.tenant_id,
            brand_id=photo.brand_id,
            product_id=photo.product_id,
            source_media_id=photo.media_id,
            source_object_key=photo.object_key,
            version=version,
            method=METHOD_KEY,
            attempt=attempt,
            key_color=key_color,
            trigger=trigger,
            model_id=pc.CUTOUT_MODEL,
            prompt_version=pc.CUTOUT_PROMPT_VERSION,
            pipeline_version=pc.CUTOUT_PIPELINE_VERSION,
            pricing_table_version=pc.CUTOUT_PRICING_VERSION,
            quoted_usd=pc.cutout_quote_usd(),
            request_key=f"{photo.media_id}:{version}",
            created_by=user_id,
            created_at=self._clock(),
        )
        tx.insert_with_job(cutout)
        logger.info(
            "product_cutouts.opened tenant=%s cutout=%s method=%s attempt=%d trigger=%s quote=%s",
            photo.tenant_id,
            cutout.id,
            cutout.method,
            attempt,
            trigger,
            cutout.quoted_usd,
        )
        return cutout

    # --- what the screen reads -----------------------------------------------------------

    def photo(self, tenant_id: UUID, brand_id: UUID, media_id: UUID) -> PhotoCutout:
        found = self._repo.list_brand(tenant_id, brand_id, media_id=media_id)
        if not found:
            raise PhotoGone()
        return view_of(*found[0])

    def queue(self, tenant_id: UUID, brand_id: UUID) -> tuple[PhotoCutout, ...]:
        """Every photo of the business that has an attempt, main photos first. The review
        queue is the ones with `to_review`."""
        return tuple(view_of(p, rows) for p, rows in self._repo.list_brand(tenant_id, brand_id))

    def approved_cutout(self, tenant_id: UUID, brand_id: UUID, media_id: UUID) -> Cutout | None:
        """THE door of the pieces (m-25192166): the photo's approved cutout, or None — draw
        the whole photo. A `seedream_key` one is drawn from `object_key`; a `claude_outline`
        one from the real photo with `outline` and the photo's size."""
        for _, rows in self._repo.list_brand(tenant_id, brand_id, media_id=media_id):
            return next((r for r in rows if r.status == APPROVED), None)
        return None

    # --- the owner's word ----------------------------------------------------------------

    @contextmanager
    def _deciding(
        self, tenant_id: UUID, brand_id: UUID, cutout_id: UUID
    ) -> Iterator[tuple[CutoutTx, CutoutPhoto, Cutout]]:
        """The attempt, read again under the lock, with its photo still there."""
        with self._repo.on_cutout(tenant_id, cutout_id) as tx:
            row = next((r for r in tx.rows if r.id == cutout_id), None)
            if row is None or row.brand_id != brand_id:
                raise CutoutNotFound()
            if tx.photo is None:
                raise PhotoGone()
            yield tx, tx.photo, row

    def approve(
        self, tenant_id: UUID, brand_id: UUID, cutout_id: UUID, user_id: UUID | None
    ) -> PhotoCutout:
        """«Usar este recorte», also for one rejected or retired before. The photo's previous
        approved cutout is retired with it. Approving twice changes nothing."""
        with self._deciding(tenant_id, brand_id, cutout_id) as (tx, photo, row):
            if row.status != APPROVED:
                if row.status not in (READY, REJECTED, RETIRED) or not row.object_key:
                    raise CutoutChanged()
                for other in tx.rows:
                    if other.status == APPROVED:
                        tx.save(replace(other, status=RETIRED))
                now = self._clock()
                tx.save(replace(row, status=APPROVED, approved_by=user_id, approved_at=now))
            return view_of(photo, tx.rows)

    def reject(
        self,
        tenant_id: UUID,
        brand_id: UUID,
        cutout_id: UUID,
        user_id: UUID | None,
        *,
        try_other_way: bool = False,
    ) -> PhotoCutout:
        """«Usar mi foto completa», or «Probar de otra forma» (`try_other_way`): the first
        one and, in the same transaction, the other key — once per photo."""
        with self._deciding(tenant_id, brand_id, cutout_id) as (tx, photo, row):
            if row.status not in (READY, REJECTED):
                raise CutoutChanged()
            opens = try_other_way and _can_try_other_key(row, tx.rows)
            if opens and not self._enabled(tenant_id):
                raise CutoutsOff()
            if row.status == READY:
                tx.save(replace(row, status=REJECTED))
            elif not try_other_way and any(r.status == PENDING for r in tx.rows):
                # «Usar mi foto completa» while the other way runs: retired, never brought back
                tx.save(replace(row, status=RETIRED))
            if opens:
                self._open(
                    tx,
                    photo,
                    TRIGGER_SECOND_WAY,
                    attempt=2,
                    key_color=pc.other_key(str(row.key_color)),
                    user_id=user_id,
                )
            return view_of(photo, tx.rows)

    def stop_using(
        self, tenant_id: UUID, brand_id: UUID, cutout_id: UUID, user_id: UUID | None
    ) -> PhotoCutout:
        """«Dejar de usarlo»: new pieces take the whole photo. The pieces that already pinned
        this cutout keep it."""
        with self._deciding(tenant_id, brand_id, cutout_id) as (tx, photo, row):
            if row.status == APPROVED:
                tx.save(replace(row, status=RETIRED))
            elif row.status != RETIRED:
                raise CutoutChanged()
            return view_of(photo, tx.rows)

    # --- the worker ----------------------------------------------------------------------

    def mark_ready(
        self,
        tenant_id: UUID,
        cutout_id: UUID,
        *,
        object_key: str,
        raw_object_key: str | None,
        cut: pc.ProductCut,
    ) -> bool:
        """A `pending` attempt has its image. False when it was settled meanwhile."""
        with self._repo.on_cutout(tenant_id, cutout_id) as tx:
            row = _pending(tx, cutout_id)
            if row is None:
                return False
            tx.save(
                replace(
                    row,
                    status=READY,
                    object_key=object_key,
                    raw_object_key=raw_object_key,
                    width=cut.width,
                    height=cut.height,
                    bbox=cut.bbox,
                    key_left=_metric(cut.key_left),
                    finished_at=self._clock(),
                )
            )
            return True

    def note_paid(
        self,
        tenant_id: UUID,
        cutout_id: UUID,
        *,
        cost_usd: Decimal,
        vendor_request_id: str,
    ) -> None:
        """Right after the paid call: its real cost."""
        with self._repo.on_cutout(tenant_id, cutout_id) as tx:
            row = _pending(tx, cutout_id)
            if row is None:
                return
            tx.save(replace(row, cost_usd=cost_usd, vendor_request_id=vendor_request_id))

    def mark_failed(
        self,
        tenant_id: UUID,
        cutout_id: UUID,
        reason: str,
        *,
        retry_key: str | None = None,
        cut: pc.ProductCut | None = None,
        object_key: str | None = None,
        raw_object_key: str | None = None,
    ) -> Cutout | None:
        """A `pending` attempt gave nothing to show. In the same transaction opens the other
        key (`retry_key`, once); without it, the better refused key cut waits for the
        owner."""
        with self._repo.on_cutout(tenant_id, cutout_id) as tx:
            row = _pending(tx, cutout_id)
            if row is None:
                return None
            row = replace(
                row,
                status=FAILED,
                fail_reason=reason[:200],
                object_key=object_key,
                raw_object_key=raw_object_key,
                finished_at=self._clock(),
            )
            if cut is not None:
                row = replace(
                    row,
                    width=cut.width,
                    height=cut.height,
                    bbox=cut.bbox,
                    key_left=_metric(cut.key_left),
                )
            tx.save(row)
            logger.info(
                "product_cutouts.failed tenant=%s cutout=%s method=%s attempt=%d reason=%s "
                "key_left=%s rule=%s",
                tenant_id,
                cutout_id,
                row.method,
                row.attempt,
                reason,
                row.key_left,
                row.pipeline_version,
            )
            photo = tx.photo
            if photo is None:
                return None
            if (
                retry_key is not None
                and reason not in _NO_OTHER_WAY
                and self._enabled(tenant_id)
                and not _step_spent(tx.rows, 2)
            ):
                return self._open(
                    tx,
                    photo,
                    TRIGGER_RETRY,
                    attempt=2,
                    key_color=retry_key,
                    user_id=row.created_by,
                )
            self._show_best(tx)
            return None

    @staticmethod
    def _show_best(tx: CutoutTx) -> None:
        """Nothing else to try and nothing waits for the owner nor is in use: the better refused
        key cut goes to the owner, who has the last word (its `fail_reason` stays, as the reason
        it waited). Also the second key the owner asked for after rejecting the first. When the
        other way the owner asked for gave nothing to show, the earlier cut waits again: they
        asked for another version, they did not choose the whole photo."""
        if any(r.status in (PENDING, READY, APPROVED) for r in tx.rows):
            return
        kept = [r for r in tx.rows if r.status == FAILED and r.object_key and not r.is_outline]
        best = pc.best_attempt(
            [float(r.key_left) if r.key_left is not None else None for r in kept]
        )
        if best is not None:
            tx.save(replace(kept[best], status=READY))
            return
        asked = max(tx.rows, key=lambda r: r.version)
        if asked.status != FAILED or asked.trigger != TRIGGER_SECOND_WAY:
            return
        earlier = [r for r in tx.rows if r.status == REJECTED and r.version < asked.version]
        if earlier:
            tx.save(replace(max(earlier, key=lambda r: r.version), status=READY))


def _pending(tx: CutoutTx, cutout_id: UUID) -> Cutout | None:
    return next((r for r in tx.rows if r.id == cutout_id and r.status == PENDING), None)


def _metric(share: float | None) -> Decimal | None:
    return None if share is None else Decimal(str(round(share, 4)))


# ======================================================================================
# In memory (tests)
# ======================================================================================


class MemoryCutoutRepository:
    def __init__(self) -> None:
        self.photos: dict[UUID, CutoutPhoto] = {}
        self.cutouts: dict[UUID, Cutout] = {}
        self.jobs: list[UUID] = []
        self.sectors: dict[UUID, str] = {}
        #: Product ids with `is_active` false.
        self.removed_products: set[UUID] = set()

    def _active(self, media_id: UUID) -> CutoutPhoto | None:
        photo = self.photos.get(media_id)
        if photo is None or photo.product_id in self.removed_products:
            return None
        return photo

    def _of(self, media_id: UUID | None) -> list[Cutout]:
        rows = [c for c in self.cutouts.values() if c.source_media_id == media_id]
        return sorted(rows, key=lambda c: c.version) if media_id is not None else []

    def remove_photo(self, media_id: UUID) -> None:
        for row in self._of(media_id):
            self.cutouts[row.id] = replace(row, source_media_id=None)
        self.photos.pop(media_id, None)

    @contextmanager
    def _tx(self, photo: CutoutPhoto | None, rows: list[Cutout]) -> Iterator[CutoutTx]:
        tx = _MemoryTx(self, photo, rows)
        before = dict(self.cutouts), list(self.jobs)
        try:
            yield tx
        except BaseException:
            self.cutouts, self.jobs = before
            raise

    def on_photo(self, tenant_id: UUID, brand_id: UUID, media_id: UUID) -> Any:
        photo = self._active(media_id)
        if photo is not None and (photo.tenant_id, photo.brand_id) != (tenant_id, brand_id):
            photo = None
        return self._tx(photo, self._of(media_id) if photo else [])

    def on_cutout(self, tenant_id: UUID, cutout_id: UUID) -> Any:
        row = self.get(tenant_id, cutout_id)
        if row is None:
            return self._tx(None, [])
        photo = self._active(row.source_media_id) if row.source_media_id else None
        return self._tx(photo, self._of(row.source_media_id) if photo else [row])

    def get(self, tenant_id: UUID, cutout_id: UUID) -> Cutout | None:
        row = self.cutouts.get(cutout_id)
        return row if row is not None and row.tenant_id == tenant_id else None

    def list_brand(
        self, tenant_id: UUID, brand_id: UUID, *, media_id: UUID | None = None
    ) -> list[tuple[CutoutPhoto, list[Cutout]]]:
        found = [
            (p, self._of(p.media_id))
            for p in self.photos.values()
            if (p.tenant_id, p.brand_id) == (tenant_id, brand_id)
            and media_id in (None, p.media_id)
            and self._active(p.media_id) is not None
        ]
        found = [(p, rows) for p, rows in found if rows or media_id is not None]
        return sorted(found, key=lambda item: not item[0].is_primary)

    def start_request(
        self, tenant_id: UUID, cutout_id: UUID, *, at: datetime, key_color: str | None
    ) -> bool:
        row = self.get(tenant_id, cutout_id)
        if row is None or row.status != PENDING or row.vendor_request_started_at is not None:
            return False
        self.cutouts[cutout_id] = replace(row, vendor_request_started_at=at, key_color=key_color)
        return True

    def clear_request(self, tenant_id: UUID, cutout_id: UUID) -> None:
        row = self.get(tenant_id, cutout_id)
        if row is not None and row.status == PENDING:
            self.cutouts[cutout_id] = replace(row, vendor_request_started_at=None)

    def sector(self, tenant_id: UUID, brand_id: UUID) -> str:
        return self.sectors.get(brand_id, "")


class _MemoryTx:
    def __init__(
        self, repo: MemoryCutoutRepository, photo: CutoutPhoto | None, rows: list[Cutout]
    ) -> None:
        self._repo = repo
        self.photo = photo
        self.rows = rows

    def photos_opened_today(self) -> int:
        assert self.photo is not None
        return sum(
            1
            for c in self._repo.cutouts.values()
            if c.brand_id == self.photo.brand_id and c.trigger in (TRIGGER_UPLOAD, TRIGGER_OWNER)
        )

    def insert_with_job(self, cutout: Cutout) -> None:
        assert cutout.request_key not in {c.request_key for c in self._repo.cutouts.values()}
        self._repo.cutouts[cutout.id] = cutout
        self._repo.jobs.append(cutout.id)
        self.rows.append(cutout)

    def save(self, cutout: Cutout) -> None:
        self._repo.cutouts[cutout.id] = cutout
        self.rows[:] = [cutout if r.id == cutout.id else r for r in self.rows]


# ======================================================================================
# Postgres
# ======================================================================================

_TABLE: Final = "product_media_cutouts"
_INSERTED: Final = (
    "id",
    "tenant_id",
    "brand_id",
    "product_id",
    "source_media_id",
    "source_object_key",
    "version",
    "method",
    "key_color",
    "attempt",
    "trigger",
    "model_id",
    "prompt_version",
    "pipeline_version",
    "pricing_table_version",
    "quoted_usd",
    "request_key",
    "created_by",
    "created_at",
)
_CHANGED: Final = (
    "status",
    "fail_reason",
    "object_key",
    "raw_object_key",
    "width",
    "height",
    "outline",
    "photo_width",
    "photo_height",
    "bbox",
    "key_left",
    "cost_usd",
    "vendor_request_id",
    "finished_at",
    "approved_by",
    "approved_at",
)
_JSON: Final = frozenset({"outline", "bbox"})
_COLUMNS: Final = ", ".join(
    f"c.{name}"
    for name in (*_INSERTED, *_CHANGED, "vendor_request_started_at", "creation_charge_id")
)
_PHOTO: Final = (
    "m.id AS media_id, m.tenant_id, m.brand_id, m.product_id, p.name AS product_name, "
    "m.object_key, m.is_primary"
)


def _cutout(row: Any) -> Cutout:
    values = dict(row._mapping)
    if values["outline"] is not None:
        values["outline"] = tuple(tuple((x, y) for x, y in poly) for poly in values["outline"])
    if values["bbox"] is not None:
        values["bbox"] = tuple(values["bbox"])
    return Cutout(**values)


class PostgresCutoutRepository:
    """One `tenant_session` (`qualify_app`, RLS) per call or per transaction."""

    @contextmanager
    def _tx(
        self, tenant_id: UUID, media_id: UUID | None, brand_id: UUID | None, cutout_id: UUID | None
    ) -> Iterator[CutoutTx]:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            if cutout_id is not None:
                media_id = session.execute(
                    text(f"SELECT source_media_id FROM {_TABLE} WHERE id = :id"), {"id": cutout_id}
                ).scalar_one_or_none()
            photo = None
            if media_id is not None:
                # the photo first, always: «quitar» and every other decision wait here
                row = session.execute(
                    text(
                        f"SELECT {_PHOTO} FROM product_media m "
                        "JOIN brand_products p ON p.id = m.product_id "
                        "WHERE m.id = :id AND m.media_type = 'image' AND p.is_active "
                        "AND (CAST(:brand AS uuid) IS NULL OR m.brand_id = :brand) "
                        "FOR UPDATE OF m"
                    ),
                    {"id": media_id, "brand": brand_id},
                ).one_or_none()
                photo = CutoutPhoto(**row._mapping) if row is not None else None
            rows = session.execute(
                text(
                    f"SELECT {_COLUMNS} FROM {_TABLE} c "
                    "WHERE c.source_media_id = :media OR c.id = :id ORDER BY c.version FOR UPDATE"
                ),
                {"media": photo.media_id if photo is not None else None, "id": cutout_id},
            ).all()
            yield _PostgresTx(session, photo, [_cutout(r) for r in rows])

    def on_photo(self, tenant_id: UUID, brand_id: UUID, media_id: UUID) -> Any:
        return self._tx(tenant_id, media_id, brand_id, None)

    def on_cutout(self, tenant_id: UUID, cutout_id: UUID) -> Any:
        return self._tx(tenant_id, None, None, cutout_id)

    def get(self, tenant_id: UUID, cutout_id: UUID) -> Cutout | None:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            row = session.execute(
                text(f"SELECT {_COLUMNS} FROM {_TABLE} c WHERE c.id = :id"), {"id": cutout_id}
            ).one_or_none()
            return _cutout(row) if row is not None else None

    def list_brand(
        self, tenant_id: UUID, brand_id: UUID, *, media_id: UUID | None = None
    ) -> list[tuple[CutoutPhoto, list[Cutout]]]:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        where = (
            "m.id = :media"
            if media_id is not None
            else f"EXISTS (SELECT 1 FROM {_TABLE} c WHERE c.source_media_id = m.id)"
        )
        with tenant_session(tenant_id) as session:
            photos = session.execute(
                text(
                    f"SELECT {_PHOTO} FROM product_media m "
                    "JOIN brand_products p ON p.id = m.product_id "
                    "WHERE m.brand_id = :brand AND m.media_type = 'image' AND p.is_active "
                    f"AND {where} "
                    "ORDER BY m.is_primary DESC, p.position, p.created_at, m.position, m.id"
                ),
                {"brand": brand_id, "media": media_id},
            ).all()
            rows = session.execute(
                text(
                    f"SELECT {_COLUMNS} FROM {_TABLE} c "
                    "WHERE c.source_media_id = ANY(:media) ORDER BY c.version"
                ),
                {"media": [p.media_id for p in photos]},
            ).all()
        found: dict[UUID, list[Cutout]] = {p.media_id: [] for p in photos}
        for row in rows:
            found[row.source_media_id].append(_cutout(row))
        return [(CutoutPhoto(**p._mapping), found[p.media_id]) for p in photos]

    def start_request(
        self, tenant_id: UUID, cutout_id: UUID, *, at: datetime, key_color: str | None
    ) -> bool:
        return self._stamp(
            tenant_id,
            "vendor_request_started_at = :at, key_color = :key",
            "AND vendor_request_started_at IS NULL",
            {"id": cutout_id, "at": at, "key": key_color},
        )

    def clear_request(self, tenant_id: UUID, cutout_id: UUID) -> None:
        self._stamp(tenant_id, "vendor_request_started_at = NULL", "", {"id": cutout_id})

    def _stamp(self, tenant_id: UUID, sets: str, where: str, params: dict[str, Any]) -> bool:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            changed = session.execute(
                text(
                    f"UPDATE {_TABLE} SET {sets} "
                    f"WHERE id = :id AND status = 'pending' {where} RETURNING id"
                ),
                params,
            ).scalar_one_or_none()
            return changed is not None

    def sector(self, tenant_id: UUID, brand_id: UUID) -> str:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            saved = session.execute(
                text("SELECT connect->>'sector' FROM brand_kit_details WHERE brand_id = :brand"),
                {"brand": brand_id},
            ).scalar_one_or_none()
        return str(saved or "").strip().lower()


class _PostgresTx:
    def __init__(self, session: Any, photo: CutoutPhoto | None, rows: list[Cutout]) -> None:
        self._session = session
        self.photo = photo
        self.rows = rows

    def photos_opened_today(self) -> int:
        from sqlalchemy import text  # noqa: PLC0415

        assert self.photo is not None
        brand = {"brand": self.photo.brand_id, "tenant": self.photo.tenant_id}
        self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('product_cutouts'), hashtext(:key))"),
            {"key": str(self.photo.brand_id)},
        )
        return int(
            self._session.execute(
                text(f"""
                WITH z AS (
                  SELECT COALESCE(NULLIF(
                    (SELECT timezone FROM tenants WHERE id = :tenant), ''), 'UTC') AS zone
                )
                SELECT count(*) FROM {_TABLE} c, z
                WHERE c.tenant_id = :tenant AND c.brand_id = :brand
                  AND c.trigger IN ('upload', 'owner')
                  AND c.created_at
                      >= (date_trunc('day', now() AT TIME ZONE z.zone) AT TIME ZONE z.zone)
                """),
                brand,
            ).scalar_one()
        )

    def insert_with_job(self, cutout: Cutout) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        from qualify_api.creative import job_queue as q  # noqa: PLC0415

        self._session.execute(
            text(
                f"INSERT INTO {_TABLE} ({', '.join(_INSERTED)}) "
                f"VALUES ({', '.join(f':{name}' for name in _INSERTED)})"
            ),
            {name: getattr(cutout, name) for name in _INSERTED},
        )
        q.enqueue_product_cutout_job(
            self._session,
            tenant_id=cutout.tenant_id,
            cutout_id=cutout.id,
            pricing_version=cutout.pricing_table_version,
            pipeline_version=cutout.pipeline_version,
        )
        self.rows.append(cutout)

    def save(self, cutout: Cutout) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        sets = ", ".join(
            f"{name} = CAST(:{name} AS jsonb)" if name in _JSON else f"{name} = :{name}"
            for name in _CHANGED
        )
        values: dict[str, Any] = {name: getattr(cutout, name) for name in _CHANGED}
        for name in _JSON:
            values[name] = json.dumps(values[name]) if values[name] is not None else None
        self._session.execute(
            text(f"UPDATE {_TABLE} SET {sets} WHERE id = :id"), {"id": cutout.id, **values}
        )
        self.rows[:] = [cutout if r.id == cutout.id else r for r in self.rows]
