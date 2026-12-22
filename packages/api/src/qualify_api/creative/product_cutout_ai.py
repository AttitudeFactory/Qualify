"""The paid side of the product cutouts (m-25042551): the `product_cutout` jobs of
`creative-worker`. The rules are `product_cutouts`; the pixels are
`qualify_creative.product_cutout`. Mirrors `product_sticker_ai` — same guarantees:

- **one paid call per attempt, never repeated**: `vendor_request_started_at` is written
  BEFORE the call. A later claim that finds it uses Seedream's image if it is in R2;
  otherwise it books the quote as our cost and fails the attempt. Only an answer that says
  nothing was created clears the stamp;
- **a paid call always reaches the ledger**: if anything of ours fails after it (the booking
  itself included), `finish` books it and opens no other paid way by itself;
- **price guard**: the quote against the brand's monthly dollar budget, before anything;
- **the switch again**: with `QUALIFY_BRAND_STYLE` off a queued job ends without paying;
- **every dollar booked** in `creative_usage_events`, `paid_by=platform`, and in the brand's
  monthly spend. No creation is taken: it is our cost.

`seedream_key` posts the photo and the key colour to Seedream 5.0 pro (bare model id: it does
not cede data) and `finish` runs the whole rule on the answer (`judge_cut`).

A `claude_outline` job queued before that way was retired (m-25388106) ends without any call,
and without saving an answer it already had: a call it had started is only booked."""

from __future__ import annotations

import io
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Final, Protocol
from uuid import UUID, uuid5

from qualify_creative import product_cutout as pc
from qualify_creative.providers import PricingTable

from qualify_api.creative import product_cutouts as cutouts
from qualify_api.creative.brand_style_switch import brand_style_enabled
from qualify_api.creative.job_queue import KIND_PRODUCT_CUTOUT
from qualify_api.creative.product_cutouts import Cutout, ProductCutoutService
from qualify_api.creative.product_sticker_ai import (
    CREDENTIAL_PROVIDER,
    MAX_PHOTO_BYTES,
    MAX_RAW_BYTES,
    PUT_ATTEMPTS,
    PUT_BACKOFF_SECONDS,
    REQUEST_TIMEOUT_SECONDS,
    Budget,
    PriceGuardRefused,
    SeedreamAdapter,
    SubmissionAborted,
    _is_busy,
    _request,
)
from qualify_api.creative.worker.executor import SUCCEEDED, JobContext, RetryLater, TaskPoll

logger = logging.getLogger("qualify_api.creative.product_cutout_ai")

BYTEPLUS: Final = "byteplus"
ANTHROPIC: Final = "anthropic"
#: `creative_usage_events.unit` of each kind of attempt (draft-less).
KEY_USAGE_UNIT: Final = "product_cutout_image"
OUTLINE_USAGE_UNIT: Final = "product_cutout_outline"  # only old jobs
TASK_PREFIX: Final = "product-cutout:"
_USAGE_NAMESPACE: Final = UUID("c41b6a0e-2f57-4d8b-9a3c-25042551a0c1")

# --- seams --------------------------------------------------------------------------------


class SwitchedOff(Exception):
    """`QUALIFY_BRAND_STYLE` went off with the job queued: nothing was paid."""


class CutoutObjects(Protocol):
    def open_object(self, tenant_id: UUID, object_key: str) -> Any: ...

    def put_seasonal_media(self, *args: Any, **kwargs: Any) -> str: ...


class UsageLedger(Protocol):
    def record(
        self,
        cutout: Cutout,
        *,
        provider: str,
        unit: str,
        cost_usd: Decimal,
        occurred_at: datetime,
        pieces: int = 0,
    ) -> bool: ...


def usage_event_id(cutout_id: UUID) -> UUID:
    """The `creative_usage_events.id` of an attempt's call: one attempt, one booking."""
    return uuid5(_USAGE_NAMESPACE, f"product-cutout:{cutout_id}")


def _nothing_created(exc: Exception) -> bool:
    """The vendor ANSWERED that it made nothing (a client error, or overloaded). Any
    other error may have been billed: an overcount beats paying twice."""
    status = getattr(exc, "status_code", None)
    return isinstance(status, int) and (400 <= status < 500 or status == 529)


# --- the executor -------------------------------------------------------------------------


class ProductCutoutExecutor:
    """`JobExecutor` for `product_cutout` jobs (module docstring)."""

    def __init__(
        self,
        *,
        service: ProductCutoutService,
        repo: cutouts.CutoutRepository,
        adapter: SeedreamAdapter,
        objects: CutoutObjects,
        ledger: UsageLedger,
        budget: Callable[[UUID, UUID], Budget | None],
        seedream_key: Callable[[UUID, UUID], str],
        enabled: Callable[[UUID], bool] = brand_style_enabled,
        pricing: PricingTable | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        import time  # noqa: PLC0415

        self._service = service
        self._repo = repo
        self._adapter = adapter
        self._objects = objects
        self._ledger = ledger
        self._budget = budget
        self._seedream_key = seedream_key
        self._enabled = enabled
        self._pricing = pricing or pc.pricing_table()
        self._clock = clock
        self._sleep = sleep or time.sleep

    # -- the contract --------------------------------------------------------------------

    def submit(self, job: JobContext) -> str:
        cutout = self._runnable(job)
        if cutout is None:
            raise ValueError("not a pending product cutout")
        if cutout.is_outline:
            self._drop_outline(cutout)
            raise SubmissionAborted(str(cutout.id))
        if cutout.vendor_request_started_at is not None:
            return self._resume(cutout)
        if not self._enabled(cutout.tenant_id):
            self._fail(cutout, cutouts.SWITCHED_OFF)
            raise SwitchedOff(str(cutout.id))
        budget = self._budget(cutout.tenant_id, cutout.brand_id)
        if budget is not None and budget.hard_stop and cutout.quoted_usd > budget.remaining_usd:
            self._fail(cutout, cutouts.BUDGET_CAP)
            logger.info(
                "product_cutout_ai.price_guard tenant=%s cutout=%s quote=%s remaining=%s",
                cutout.tenant_id,
                cutout.id,
                cutout.quoted_usd,
                budget.remaining_usd,
            )
            raise PriceGuardRefused(f"{cutout.quoted_usd} over {budget.remaining_usd}")
        photo = self._photo(cutout)
        if photo is None:
            self._fail(cutout, cutouts.NO_SOURCE)
            raise ValueError("no product photo to cut")
        return self._isolate(cutout, photo)

    def poll(self, job: JobContext, vendor_task_id: str) -> TaskPoll:
        return TaskPoll(status=SUCCEEDED, next_poll_seconds=0.0)

    def finish(self, job: JobContext, vendor_task_id: str | None, status: str) -> None:
        cutout = self._runnable(job)
        if cutout is None:
            return  # settled meanwhile: nothing to do
        if cutout.is_outline:
            self._drop_outline(cutout)
            return
        if status != SUCCEEDED or vendor_task_id is None:
            if cutout.vendor_request_started_at is None:
                self._fail(cutout, cutouts.NOT_STARTED)
                return
            # A vendor error settles its own row: a stamped row still pending means that
            # something of ours failed after the call.
            self._book_stamped(cutout)
            self._fail(cutout, cutouts.NOT_RECORDED)
            return
        photo = self._photo(cutout)
        if photo is None:
            self._fail(cutout, cutouts.NO_SOURCE)
        else:
            self._finish_key(cutout, photo)

    def give_up(self, job: JobContext) -> None:
        """The runner ran out of finish attempts: the attempt never stays `pending`."""
        cutout = self._runnable(job)
        if cutout is None:
            return
        reason = cutouts.LOST_RESULT
        if cutout.vendor_request_started_at is not None:
            try:
                self._book_stamped(cutout)
            except Exception:  # noqa: BLE001 — logged with what to book by hand
                logger.exception(
                    "product_cutout_ai.unbooked tenant=%s cutout=%s quote=%s",
                    cutout.tenant_id,
                    cutout.id,
                    cutout.quoted_usd,
                )
                reason = cutouts.NOT_RECORDED
        self._fail(cutout, reason)

    # -- by key colour -------------------------------------------------------------------

    def _isolate(self, cutout: Cutout, photo: Any) -> str:
        key = cutout.key_color or pc.choose_key(photo)
        # The owner's other way comes with its key: never magenta over purple (the automatic
        # retry was already judged so); back to green is always tried.
        eats_it = (
            cutout.trigger == cutouts.TRIGGER_SECOND_WAY
            and key == pc.KEY_MAGENTA
            and not pc.key_allowed(photo, key)
        )
        if key is None or eats_it:  # no key to pay for: nothing is sent
            self._fail(cutout, pc.NO_KEY)
            raise ValueError("no key colour for this product")
        api_key = self._seedream_key(cutout.tenant_id, cutout.brand_id)
        if not self._start(cutout, key):
            return self._resume(cutout)
        try:
            result = self._adapter.generate(_request(pc.cutout_params(photo, key)), api_key=api_key)
        except Exception as exc:
            if _is_busy(exc):  # nothing created, nothing billed: the runner defers it
                self._repo.clear_request(cutout.tenant_id, cutout.id)
                raise
            self._vendor_failed(cutout, exc)
            raise
        images = (result.payload or {}).get("images") or []
        pieces = int(getattr(result.usage, "pieces", 0) or 0) or (1 if images else 0)
        cost = pc.cutout_real_cost_usd(pieces, self._pricing)
        self._book(cutout, cost, pieces=pieces)
        self._paid(cutout, cost)
        if not images:
            self._fail(cutout, cutouts.VENDOR_FAILED)
            raise ValueError("Seedream returned no image")
        self._put(cutout, cutouts.RAW_FILE, _lossless(images[0]))
        return self._task_id(cutout)

    def _finish_key(self, cutout: Cutout, photo: Any) -> None:
        raw = self._read(cutout.tenant_id, self._key(cutout, cutouts.RAW_FILE), MAX_RAW_BYTES)
        if raw is None:
            self._fail(cutout, cutouts.LOST_RESULT)
            return
        assert cutout.key_color is not None, "stamped with its key"
        verdict = pc.judge_cut(photo, raw, cutout.key_color)
        raw_key = self._key(cutout, cutouts.RAW_FILE)
        cut = verdict.cut
        object_key = self._put(cutout, cutouts.VIEW_FILE, cut.data) if cut is not None else None
        if verdict.problem is None and cut is not None and object_key is not None:
            self._service.mark_ready(
                cutout.tenant_id,
                cutout.id,
                object_key=object_key,
                raw_object_key=raw_key,
                cut=cut,
            )
            self._log_ready(cutout, cut)
            return
        self._service.mark_failed(
            cutout.tenant_id,
            cutout.id,
            verdict.problem or pc.NO_PRODUCT,
            retry_key=verdict.retry_key,
            cut=cut,
            object_key=object_key,
            raw_object_key=raw_key,
        )

    def _drop_outline(self, cutout: Cutout) -> None:
        """A job of the retired way: no call, and the photo is left as when the keys give
        nothing. A call it had already started is booked."""
        if cutout.vendor_request_started_at is not None:
            self._book_stamped(cutout)
        self._fail(cutout, cutouts.WAY_RETIRED)

    # -- helpers -------------------------------------------------------------------------

    def _runnable(self, job: JobContext) -> Cutout | None:
        if job.kind != KIND_PRODUCT_CUTOUT or job.product_cutout_id is None:
            return None
        found = self._repo.get(job.tenant_id, job.product_cutout_id)
        return found if found is not None and found.status == cutouts.PENDING else None

    def _start(self, cutout: Cutout, key_color: str | None) -> bool:
        return self._repo.start_request(
            cutout.tenant_id, cutout.id, at=self._clock(), key_color=key_color
        )

    def _book_stamped(self, cutout: Cutout) -> None:
        """Book a call whose stamp is set, at what the row says it cost, else at its quote.
        A no-op when the attempt is already booked."""
        cost = cutout.cost_usd or cutout.quoted_usd
        self._book(cutout, cost)
        if not cutout.cost_usd:  # the row never heard of the call
            self._paid(cutout, cost)

    def _resume(self, cutout: Cutout) -> str:
        """An earlier claim started the paid call and died. Its result is used if it was
        kept; otherwise it may have been billed. Either way it is booked, and never repeats."""
        found = self._repo.get(cutout.tenant_id, cutout.id) or cutout
        self._book_stamped(found)  # once per attempt: else a no-op
        if self._has_raw(found):
            return self._task_id(found)
        self._fail(found, cutouts.UNCERTAIN)
        raise SubmissionAborted(str(found.id))

    def _vendor_failed(self, cutout: Cutout, exc: Exception) -> None:
        billed = not _nothing_created(exc)
        if billed:
            self._book(cutout, cutout.quoted_usd)
            self._paid(cutout, cutout.quoted_usd)
        else:
            self._repo.clear_request(cutout.tenant_id, cutout.id)
        # billed, or maybe: its result is gone, so nothing paid opens alone and the owner may ask
        self._fail(cutout, cutouts.UNCERTAIN if billed else cutouts.VENDOR_FAILED)
        logger.warning(
            "product_cutout_ai.vendor_failed cutout=%s method=%s error=%s billed=%s",
            cutout.id,
            cutout.method,
            type(exc).__name__,
            billed,
        )

    def _photo(self, cutout: Cutout) -> Any | None:
        """The owner's photo, upright; None when it or its product was removed, or it cannot
        be read."""
        if cutout.source_media_id is None or not self._repo.list_brand(
            cutout.tenant_id, cutout.brand_id, media_id=cutout.source_media_id
        ):
            return None
        data = self._read(cutout.tenant_id, cutout.source_object_key, MAX_PHOTO_BYTES)
        if data is None:
            return None
        try:
            return pc.decode_photo(data)
        except pc.CutoutError:
            return None

    def _read(self, tenant_id: UUID, object_key: str, limit: int) -> bytes | None:
        """The object; None when it is not there or is over the limit. Any other error is an
        R2 hiccup: `RetryLater`, and the runner tries again."""
        from qualify_shared.objects.gate import ObjectNotFound  # noqa: PLC0415

        try:
            stream = self._objects.open_object(tenant_id, object_key)
        except (ObjectNotFound, KeyError, FileNotFoundError):
            return None
        except Exception as exc:
            raise RetryLater(type(exc).__name__) from exc
        try:
            data = stream.read(limit + 1)
        except Exception as exc:
            raise RetryLater(type(exc).__name__) from exc
        finally:
            getattr(stream, "close", lambda: None)()
        return data if len(data) <= limit else None

    def _has_raw(self, cutout: Cutout) -> bool:
        key = self._key(cutout, cutouts.RAW_FILE)
        return self._read(cutout.tenant_id, key, MAX_RAW_BYTES) is not None

    @staticmethod
    def _task_id(cutout: Cutout) -> str:
        return f"{TASK_PREFIX}{cutout.id}"

    @staticmethod
    def _key(cutout: Cutout, number: int) -> str:
        from qualify_shared.objects.keys import seasonal_media_key  # noqa: PLC0415

        return seasonal_media_key(
            cutout.tenant_id, cutout.brand_id, cutouts.CUTOUT_FOLDER, cutout.id, "webp", number
        )

    def _put(self, cutout: Cutout, number: int, data: bytes) -> str:
        for attempt in range(1, PUT_ATTEMPTS + 1):
            try:
                return self._objects.put_seasonal_media(
                    cutout.tenant_id,
                    cutout.brand_id,
                    cutouts.CUTOUT_FOLDER,
                    cutout.id,
                    "webp",
                    io.BytesIO(data),
                    "image/webp",
                    attempt=number,
                )
            except Exception:  # noqa: BLE001 — retried (creative rule 3)
                if attempt == PUT_ATTEMPTS:
                    raise
                self._sleep(PUT_BACKOFF_SECONDS * attempt)
        raise AssertionError("unreachable")

    def _paid(self, cutout: Cutout, cost: Decimal) -> None:
        self._service.note_paid(
            cutout.tenant_id,
            cutout.id,
            cost_usd=cost,
            vendor_request_id=self._task_id(cutout),
        )

    def _book(self, cutout: Cutout, cost: Decimal, *, pieces: int = 0) -> None:
        self._ledger.record(
            cutout,
            provider=ANTHROPIC if cutout.is_outline else BYTEPLUS,
            unit=OUTLINE_USAGE_UNIT if cutout.is_outline else KEY_USAGE_UNIT,
            cost_usd=cost,
            occurred_at=self._clock(),
            pieces=pieces,
        )

    def _fail(self, cutout: Cutout, reason: str) -> None:
        self._service.mark_failed(cutout.tenant_id, cutout.id, reason)

    def _log_ready(self, cutout: Cutout, cut: pc.ProductCut) -> None:
        logger.info(
            "product_cutout_ai.ready tenant=%s cutout=%s method=%s attempt=%d key=%s "
            "key_left=%s coverage=%s rule=%s",
            cutout.tenant_id,
            cutout.id,
            cutout.method,
            cutout.attempt,
            cutout.key_color,
            cut.key_left,
            cut.coverage,
            cutout.pipeline_version,
        )


def _lossless(image: bytes) -> bytes:
    from qualify_creative.seasonal.kawaii import raw_webp  # noqa: PLC0415

    return raw_webp(image)


# --- production wiring --------------------------------------------------------------------


class PostgresCutoutUsageLedger:
    """`creative_usage_events` (draft-less) + the brand's `budget_spent_usd`, in ONE
    `tenant_session`: the monthly dollar cap counts the cutouts. Once per attempt."""

    def record(
        self,
        cutout: Cutout,
        *,
        provider: str,
        unit: str,
        cost_usd: Decimal,
        occurred_at: datetime,
        pieces: int = 0,
    ) -> bool:
        from qualify_creative.enums import PaidBy  # noqa: PLC0415
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import select  # noqa: PLC0415
        from sqlalchemy.dialects.postgresql import insert  # noqa: PLC0415

        from qualify_api.creative import models as orm  # noqa: PLC0415

        with tenant_session(cutout.tenant_id) as session:
            booked = session.scalar(
                insert(orm.CreativeUsageEvent)
                .values(
                    id=usage_event_id(cutout.id),
                    tenant_id=cutout.tenant_id,
                    brand_id=cutout.brand_id,
                    draft_id=None,
                    provider=provider,
                    model_id=cutout.model_id,
                    unit=unit,
                    input_tokens=0,
                    output_tokens=0,
                    cache_read_tokens=0,
                    cache_creation_tokens=0,
                    pieces=pieces,
                    cost_usd=cost_usd,
                    paid_by=PaidBy.PLATFORM.value,
                    pricing_table_version=cutout.pricing_table_version,
                    occurred_at=occurred_at,
                )
                .on_conflict_do_nothing(index_elements=["id"])
                .returning(orm.CreativeUsageEvent.id)
            )
            if booked is None:
                return False
            config = session.scalar(
                select(orm.CreativeEngineConfig)
                .where(orm.CreativeEngineConfig.brand_id == cutout.brand_id)
                .with_for_update()
            )
            if config is not None:
                config.budget_spent_usd = Decimal(config.budget_spent_usd) + cost_usd
        return True


def production_cutout_executor() -> ProductCutoutExecutor:
    import os  # noqa: PLC0415

    from qualify_creative.adapters.byteplus_ark import SeedreamImageAdapter  # noqa: PLC0415
    from qualify_shared.objects.config import R2Settings  # noqa: PLC0415
    from qualify_shared.objects.gate import ObjectGate  # noqa: PLC0415
    from qualify_shared.objects.s3 import R2ObjectStore  # noqa: PLC0415

    from qualify_api.creative.composition import (  # noqa: PLC0415
        ARK_BASE_URL,
        ARK_BASE_URL_ENV,
        PlatformKeyResolver,
    )
    from qualify_api.creative.product_sticker_ai import PostgresCharacterReads  # noqa: PLC0415

    keys = PlatformKeyResolver()
    repo = cutouts.PostgresCutoutRepository()
    return ProductCutoutExecutor(
        service=ProductCutoutService(repo),
        repo=repo,
        adapter=SeedreamImageAdapter(
            model=pc.CUTOUT_MODEL,
            base_url=os.environ.get(ARK_BASE_URL_ENV) or ARK_BASE_URL,
            request_timeout_seconds=REQUEST_TIMEOUT_SECONDS,
        ),
        objects=ObjectGate(R2ObjectStore(R2Settings.from_env())),
        ledger=PostgresCutoutUsageLedger(),
        budget=PostgresCharacterReads().budget,
        seedream_key=lambda tenant, brand: (
            keys.resolve(tenant_id=tenant, brand_id=brand, provider=CREDENTIAL_PROVIDER).api_key
        ),
    )
