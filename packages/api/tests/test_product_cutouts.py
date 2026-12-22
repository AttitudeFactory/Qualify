"""The product cutouts end to end, offline (m-25042551): what starts one, the steps, the
owner's decisions and the money. Seedream and Claude are stubs; the pixels are synthetic and
go through the real rule (`judge_cut`)."""

from __future__ import annotations

import io
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import numpy as np
import pytest
from PIL import Image
from qualify_creative import product_cutout as pc
from qualify_creative.adapters.byteplus_ark import ArkAPIError, SeedreamDisconnected, VendorBusy
from sqlalchemy.exc import OperationalError

from qualify_api import claude_tools
from qualify_api.creative import product_cutout_ai as ai
from qualify_api.creative import product_cutouts as cutouts
from qualify_api.creative.job_queue import KIND_PRODUCT_CUTOUT, SEEDREAM_PRO_POOL
from qualify_api.creative.product_sticker_ai import Budget, PriceGuardRefused, SubmissionAborted
from qualify_api.creative.worker.executor import SUCCEEDED, JobContext, RetryLater

TENANT, BRAND, USER = uuid4(), uuid4(), uuid4()
NOW = datetime(2026, 12, 22, 15, 0, tzinfo=UTC)
RED, GREEN_KEY, MAGENTA_KEY = (200, 40, 30), (0, 235, 40), (250, 20, 240)


def _png(pixels: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(pixels.astype(np.uint8)).save(buf, format="PNG")
    return buf.getvalue()


def _image(background: tuple[int, int, int], product: tuple[int, int, int] = RED) -> np.ndarray:
    pixels = np.zeros((200, 200, 3)) + np.array(background)
    pixels[50:150, 50:150] = product
    return pixels


PHOTO = _png(_image((240, 240, 240)))
CLEAN = {"green": _png(_image(GREEN_KEY)), "magenta": _png(_image(MAGENTA_KEY))}


def _dirty(key: str, side: int = 20) -> bytes:
    pixels = _image(GREEN_KEY if key == "green" else MAGENTA_KEY)
    half = side // 2
    inside = (20, 120, 45) if key == "green" else (130, 20, 120)
    pixels[100 - half : 100 + half, 100 - half : 100 + half] = inside
    return _png(pixels)


class Seedream:
    """Answers, in order, bytes or an exception; a clean cut by default."""

    def __init__(self) -> None:
        self.answers: list[bytes | Exception] = []
        self.keys: list[str] = []

    def generate(self, request: Any, *, api_key: str) -> Any:
        assert request.params["model"] == "dola-seedream-5-0-pro-260628"
        key = "green" if "pure green" in request.params["prompt"] else "magenta"
        self.keys.append(key)
        answer = self.answers.pop(0) if self.answers else CLEAN[key]
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(
            payload={"images": [answer]}, usage=SimpleNamespace(pieces=1), latency_ms=1
        )


SQUARE = [{"x": 0.25, "y": 0.25}, {"x": 0.75, "y": 0.25}, {"x": 0.75, "y": 0.75}]
OUTLINE = {"polygons": [{"label": "copa", "points": SQUARE}]}


class Claude:
    def __init__(self) -> None:
        self.answer: Any = OUTLINE
        self.calls: list[dict[str, Any]] = []

    @property
    def messages(self) -> Claude:
        return self

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.answer, Exception):
            raise self.answer
        block = SimpleNamespace(type="tool_use", name=ai.TOOL_NAME, input=self.answer, id="t")
        return SimpleNamespace(
            id="msg",
            model="claude-sonnet-5-5",
            stop_reason="tool_use",
            content=[block],
            usage=SimpleNamespace(
                input_tokens=3000,
                output_tokens=800,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
            ),
        )


class Objects:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.broken_puts = 0

    def open_object(self, tenant_id: UUID, object_key: str) -> io.BytesIO:
        return io.BytesIO(self.files[object_key])

    def put_seasonal_media(
        self, tenant: UUID, brand: UUID, season: str, media: UUID, ext: str, f: Any, ct: str, **kw
    ) -> str:
        if self.broken_puts:
            self.broken_puts -= 1
            raise OSError("R2 is slow")
        key = f"seasonal/{tenant}/{brand}/{season}/{media}-{kw['attempt']}.{ext}"
        self.files[key] = f.read()
        return key


@dataclass
class Ledger:
    booked: dict[UUID, tuple[str, str, Decimal]] = field(default_factory=dict)
    failures: int = 0  # the next N writes find the database down

    def record(self, cutout: cutouts.Cutout, *, provider: str, unit: str, cost_usd: Decimal, **_):
        if self.failures:
            self.failures -= 1
            raise OperationalError("INSERT", {}, Exception("the database is down"))
        if cutout.id in self.booked:
            return False
        self.booked[cutout.id] = (provider, unit, cost_usd)
        return True

    @property
    def total(self) -> Decimal:
        return sum((cost for _, _, cost in self.booked.values()), Decimal(0))


class World:
    def __init__(self) -> None:
        self.on = True
        self.budget: Budget | None = None
        self.repo = cutouts.MemoryCutoutRepository()
        self.service = cutouts.ProductCutoutService(
            self.repo, enabled=lambda _t: self.on, clock=lambda: NOW
        )
        self.seedream, self.claude = Seedream(), Claude()
        self.objects, self.ledger = Objects(), Ledger()
        self.executor = ai.ProductCutoutExecutor(
            service=self.service,
            repo=self.repo,
            adapter=self.seedream,
            objects=self.objects,
            ledger=self.ledger,
            budget=lambda _t, _b: self.budget,
            seedream_key=lambda _t, _b: "test",
            claude_client=lambda _key: self.claude,
            claude_key=lambda: "test",
            enabled=lambda _t: self.on,
            clock=lambda: NOW,
            sleep=lambda _s: None,
        )

    def photo(self, *, primary: bool = True) -> UUID:
        media = uuid4()
        key = f"t/{TENANT}/uploads/catalog/{media}.jpg"
        self.repo.photos[media] = cutouts.CutoutPhoto(
            media, TENANT, BRAND, uuid4(), "Copa de fresa", key, primary
        )
        self.objects.files[key] = PHOTO
        return media

    def job(self, cutout_id: UUID) -> JobContext:
        return JobContext(
            job_id=uuid4(),
            tenant_id=TENANT,
            draft_id=None,
            kind=KIND_PRODUCT_CUTOUT,
            revision=1,
            position=0,
            vendor_model=SEEDREAM_PRO_POOL,
            lane="immediate",
            vendor_priority=0,
            deadline=None,
            claim_token=1,
            product_cutout_id=cutout_id,
        )

    def step(self) -> None:
        """What the runner does with the next job: submit, then finish."""
        job = self.job(self.repo.jobs.pop(0))
        try:
            task = self.executor.submit(job)
        except (VendorBusy, RetryLater):
            self.repo.jobs.insert(0, job.product_cutout_id)  # type: ignore[arg-type]
            raise
        except Exception:
            self.executor.finish(job, None, "failed")
            return
        self.executor.finish(job, task, SUCCEEDED)

    def run(self) -> None:
        while self.repo.jobs:
            self.step()

    def rows(self) -> list[cutouts.Cutout]:
        return sorted(self.repo.cutouts.values(), key=lambda c: c.version)

    def state(self, media: UUID) -> cutouts.PhotoCutout:
        return self.service.photo(TENANT, BRAND, media)


@pytest.fixture
def w(monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.setattr(cutouts, "CUT_NEW_PHOTOS_AUTOMATICALLY", True)
    monkeypatch.setattr(claude_tools, "_book_consumption", lambda *a, **k: None)
    return World()


def _ready(w: World) -> tuple[UUID, UUID]:
    media = w.photo()
    w.service.cut_new_photo(TENANT, BRAND, media)
    w.run()
    shown = w.state(media).cutout
    assert shown is not None
    return media, shown.id


# --- what starts one ---


def test_with_the_switch_off_a_new_photo_creates_nothing_and_costs_nothing(w: World) -> None:
    w.on = False
    media = w.photo()
    assert w.service.cut_new_photo(TENANT, BRAND, media) is None
    with pytest.raises(cutouts.CutoutsOff):
        w.service.request_cutout(TENANT, BRAND, media, USER)
    assert not w.repo.cutouts and not w.repo.jobs and w.ledger.total == 0


def test_automatic_cutting_is_off_and_the_owner_still_asks(
    w: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()  # the module as it ships
    monkeypatch.setattr(claude_tools, "_book_consumption", lambda *a, **k: None)
    assert cutouts.CUT_NEW_PHOTOS_AUTOMATICALLY is False
    media = w.photo()
    assert w.service.cut_new_photo(TENANT, BRAND, media) is None
    assert not w.repo.cutouts and not w.repo.jobs
    assert w.service.request_cutout(TENANT, BRAND, media, USER).state == cutouts.STATE_WORKING


def test_the_real_switch_is_the_default_and_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUALIFY_BRAND_STYLE", raising=False)
    repo = cutouts.MemoryCutoutRepository()
    service = cutouts.ProductCutoutService(repo)
    assert service.cut_new_photo(TENANT, BRAND, uuid4()) is None and not repo.jobs


def test_a_new_photo_is_cut_once(w: World) -> None:
    media = w.photo()
    first = w.service.cut_new_photo(TENANT, BRAND, media)
    again = w.service.cut_new_photo(TENANT, BRAND, media)
    assert first is not None and again is not None and first.id == again.id
    assert w.repo.jobs == [first.id]
    assert first.quoted_usd == Decimal("0.045") and first.pricing_table_version == "v11"
    assert (first.model_id, first.prompt_version) == (pc.CUTOUT_MODEL, "recorte-foto-v2")
    assert first.pipeline_version == pc.CUTOUT_PIPELINE_VERSION
    assert w.state(media).state == cutouts.STATE_WORKING
    assert w.state(media).working_since == NOW


@pytest.mark.parametrize("sector", sorted(cutouts.SECTORS_NOT_CUT))
def test_a_realtors_or_travel_photo_is_only_cut_on_request(w: World, sector: str) -> None:
    w.repo.sectors[BRAND] = sector
    media = w.photo()
    assert w.service.cut_new_photo(TENANT, BRAND, media) is None
    asked = w.service.request_cutout(TENANT, BRAND, media, USER)
    assert asked.state == cutouts.STATE_WORKING
    assert w.rows()[0].trigger == cutouts.TRIGGER_OWNER and w.rows()[0].created_by == USER


def test_the_daily_cap_counts_photos_not_attempts(w: World) -> None:
    for _ in range(cutouts.DAILY_PHOTO_CAP):
        assert w.service.cut_new_photo(TENANT, BRAND, w.photo()) is not None
    w.seedream.answers = [_dirty("green")]  # its second key is not one more photo
    w.run()
    over = w.photo()
    assert w.service.cut_new_photo(TENANT, BRAND, over) is None  # silent: the photo is saved
    with pytest.raises(cutouts.DailyCapReached) as refused:
        w.service.request_cutout(TENANT, BRAND, over, USER)
    assert "Mañana" in refused.value.message and "25" in refused.value.message
    assert len(w.ledger.booked) == cutouts.DAILY_PHOTO_CAP + 1


def test_an_upload_never_fails_for_its_cutout(w: World) -> None:
    w.repo.sector = lambda *_a: 1 / 0  # type: ignore[assignment,method-assign]
    assert w.service.cut_new_photo(TENANT, BRAND, w.photo()) is None


def test_a_photo_that_is_gone_cannot_be_asked_for(w: World) -> None:
    with pytest.raises(cutouts.PhotoGone):
        w.service.request_cutout(TENANT, BRAND, uuid4(), USER)


# --- the steps ---


def test_a_good_cut_waits_for_the_owner(w: World) -> None:
    media, cutout_id = _ready(w)
    shown = w.state(media)
    assert shown.state == cutouts.STATE_READY and shown.to_review and shown.can_try_other_way
    cutout = shown.cutout
    assert cutout is not None and cutout.key_color == "green" and cutout.key_left == 0
    assert cutout.cost_usd == Decimal("0.045") and cutout.creation_charge_id is None
    assert cutout.object_key in w.objects.files and cutout.raw_object_key in w.objects.files
    assert w.ledger.booked[cutout_id] == ("byteplus", "product_cutout_image", Decimal("0.045"))
    # nothing is used before the owner says so
    assert w.service.approved_cutout(TENANT, BRAND, media) is None


def test_a_refused_cut_is_tried_once_with_the_other_key(w: World) -> None:
    w.seedream.answers = [_dirty("green")]
    media, _ = _ready(w)
    first, second = w.rows()
    assert w.seedream.keys == ["green", "magenta"] and not w.claude.calls
    assert (first.status, first.fail_reason) == (cutouts.FAILED, pc.KEY_LEFT)
    assert (second.attempt, second.trigger, second.key_color) == (2, "retry", "magenta")
    assert second.quoted_usd == Decimal("0.045")  # quoted apart
    assert w.state(media).cutout == second and w.ledger.total == Decimal("0.090")


def test_two_refused_cuts_open_the_outline_by_themselves(w: World) -> None:
    w.seedream.answers = [_dirty("green"), _dirty("magenta")]
    media, _ = _ready(w)
    outline = w.rows()[-1]
    assert len(w.rows()) == 3 and len(w.seedream.keys) == 2
    assert outline.method == cutouts.METHOD_OUTLINE and outline.trigger == "second_way"
    assert w.state(media).state == cutouts.STATE_SECOND_READY
    assert not w.state(media).can_try_other_way
    assert outline.outline is not None and len(outline.outline[0]) == 3
    assert (outline.photo_width, outline.photo_height) == (200, 200)
    assert outline.object_key in w.objects.files  # an image to look at, for this way too
    assert outline.prompt_version == ai.OUTLINE_PROMPT_VERSION
    provider, unit, cost = w.ledger.booked[outline.id]
    assert (provider, unit) == ("anthropic", "product_cutout_outline")
    assert cost == outline.cost_usd == Decimal("0.014") and cost < outline.quoted_usd


def test_glass_and_two_toned_products_skip_the_second_key(w: World) -> None:
    w.seedream.answers = [_dirty("green", 60)]
    media, _ = _ready(w)
    assert w.seedream.keys == ["green"] and w.state(media).state == cutouts.STATE_SECOND_READY

    both = _image((240, 240, 240), (120, 50, 200))
    both[60:100, 60:100] = (10, 140, 50)
    media = w.photo()
    w.objects.files[w.repo.photos[media].object_key] = _png(both)
    w.service.cut_new_photo(TENANT, BRAND, media)
    w.run()
    assert w.seedream.keys == ["green"]  # no paid key call at all
    assert w.state(media).state == cutouts.STATE_SECOND_READY


def test_when_the_outline_fails_too_the_better_refused_cut_is_shown(w: World) -> None:
    w.seedream.answers = [_dirty("green", 20), _dirty("magenta", 26)]
    w.claude.answer = {"polygons": []}
    media, shown = _ready(w)
    assert shown == w.rows()[0].id  # the first: not simply the last
    assert w.state(media).state == cutouts.STATE_READY
    assert w.rows()[-1].fail_reason == pc.BAD_OUTLINE
    assert w.rows()[-1].cost_usd == Decimal("0.014")  # a useless answer is billed


def test_when_nothing_works_the_whole_photo_stays(w: World) -> None:
    w.seedream.answers = [_dirty("green", 60)]
    w.claude.answer = {"polygons": []}
    media = w.photo()
    w.service.cut_new_photo(TENANT, BRAND, media)
    w.run()
    shown = w.state(media)
    assert shown.state == cutouts.STATE_NOTHING_WORKED and shown.cutout is None
    assert not shown.can_request and not shown.can_try_other_way
    w.service.request_cutout(TENANT, BRAND, media, USER)
    assert not w.repo.jobs  # every way was paid: never again


# --- the owner decides ---


def test_only_an_approved_cutout_reaches_a_piece(w: World) -> None:
    media, cutout_id = _ready(w)
    view = w.service.approve(TENANT, BRAND, cutout_id, USER)
    assert view.state == cutouts.STATE_APPROVED and not view.to_review
    used = w.service.approved_cutout(TENANT, BRAND, media)
    assert used is not None and used.id == cutout_id
    assert (used.approved_by, used.approved_at) == (USER, NOW)
    assert w.service.approve(TENANT, BRAND, cutout_id, USER) == view  # a double tap


def test_stop_using_it_and_change_of_mind_cost_nothing(w: World) -> None:
    media, cutout_id = _ready(w)
    w.service.approve(TENANT, BRAND, cutout_id, USER)
    assert w.service.stop_using(TENANT, BRAND, cutout_id, USER).state == cutouts.STATE_REJECTED
    assert w.service.approved_cutout(TENANT, BRAND, media) is None
    assert w.service.approve(TENANT, BRAND, cutout_id, USER).state == cutouts.STATE_APPROVED
    w.service.stop_using(TENANT, BRAND, cutout_id, USER)
    assert w.state(media).cutout is not None  # «Ver recorte otra vez»
    assert not w.repo.jobs and w.ledger.total == Decimal("0.045")


def test_a_rejected_cut_can_be_approved_later(w: World) -> None:
    media, cutout_id = _ready(w)
    view = w.service.reject(TENANT, BRAND, cutout_id, USER)
    assert view.state == cutouts.STATE_REJECTED and view.can_try_other_way and not w.repo.jobs
    w.service.approve(TENANT, BRAND, cutout_id, USER)
    assert w.service.approved_cutout(TENANT, BRAND, media) is not None


def test_try_another_way_opens_the_outline_once(w: World) -> None:
    media, cutout_id = _ready(w)
    view = w.service.reject(TENANT, BRAND, cutout_id, USER, try_other_way=True)
    assert view.state == cutouts.STATE_SECOND_WORKING
    w.service.reject(TENANT, BRAND, cutout_id, USER, try_other_way=True)  # a double tap
    assert len(w.repo.jobs) == 1
    w.run()
    second = w.state(media).cutout
    assert second is not None and second.is_outline
    w.service.approve(TENANT, BRAND, second.id, USER)
    # approving the first one again retires the second: one approved per photo
    w.service.approve(TENANT, BRAND, cutout_id, USER)
    assert [r.status for r in w.rows()] == [cutouts.APPROVED, cutouts.RETIRED]


def test_a_decision_on_a_photo_that_is_gone_is_refused(w: World) -> None:
    media, cutout_id = _ready(w)
    w.repo.remove_photo(media)
    for decide in (w.service.approve, w.service.reject, w.service.stop_using):
        with pytest.raises(cutouts.PhotoGone) as gone:
            decide(TENANT, BRAND, cutout_id, USER)
        assert "ya no está en tu catálogo" in gone.value.message
    assert w.service.queue(TENANT, BRAND) == ()


def test_a_decision_checks_the_status_and_the_business(w: World) -> None:
    media = w.photo()
    pending = w.service.cut_new_photo(TENANT, BRAND, media)
    assert pending is not None
    for decide in (w.service.approve, w.service.reject, w.service.stop_using):
        with pytest.raises(cutouts.CutoutChanged):
            decide(TENANT, BRAND, pending.id, USER)
        with pytest.raises(cutouts.CutoutNotFound):
            decide(TENANT, uuid4(), pending.id, USER)
        with pytest.raises(cutouts.CutoutNotFound):
            decide(uuid4(), BRAND, pending.id, USER)


def test_the_queue_has_the_main_photos_first_and_no_untouched_photo(w: World) -> None:
    extra, main = w.photo(primary=False), w.photo()
    w.photo()  # already in the catalog, never cut
    for media in (extra, main):
        w.service.cut_new_photo(TENANT, BRAND, media)
    w.run()
    queue = w.service.queue(TENANT, BRAND)
    assert [v.photo.media_id for v in queue] == [main, extra]
    assert all(v.to_review and v.photo.product_name for v in queue)


# --- the money ---


def test_a_call_that_may_have_been_paid_is_never_repeated(w: World) -> None:
    media = w.photo()
    cutout = w.service.cut_new_photo(TENANT, BRAND, media)
    assert cutout is not None
    w.repo.start_request(TENANT, cutout.id, at=NOW, key_color="green")  # a worker died here
    with pytest.raises(SubmissionAborted):
        w.executor.submit(w.job(cutout.id))
    assert not w.seedream.keys
    assert w.ledger.booked[cutout.id][2] == Decimal("0.045")
    assert w.repo.cutouts[cutout.id].fail_reason == cutouts.UNCERTAIN


def test_a_paid_image_that_was_kept_is_used(w: World) -> None:
    media = w.photo()
    cutout = w.service.cut_new_photo(TENANT, BRAND, media)
    assert cutout is not None
    w.executor.submit(w.job(cutout.id))  # paid and stored; the worker dies before finishing
    w.run()
    assert w.seedream.keys == ["green"] and w.state(media).state == cutouts.STATE_READY
    assert w.ledger.total == Decimal("0.045")


def test_a_paid_outline_that_was_kept_is_used_and_booked(w: World) -> None:
    media, first = _ready(w)
    w.service.reject(TENANT, BRAND, first, USER, try_other_way=True)
    outline = w.rows()[-1]
    w.executor.submit(w.job(outline.id))
    del w.ledger.booked[outline.id]  # it died between keeping the answer and booking it
    w.run()
    assert len(w.claude.calls) == 1 and w.state(media).state == cutouts.STATE_SECOND_READY
    assert w.ledger.booked[outline.id][2] == Decimal("0.014")


def test_a_busy_vendor_costs_nothing_and_is_tried_again(w: World) -> None:
    media = w.photo()
    w.service.cut_new_photo(TENANT, BRAND, media)
    w.seedream.answers = [VendorBusy(429, None, "busy", 5.0)]
    with pytest.raises(VendorBusy):
        w.step()
    assert w.rows()[0].vendor_request_started_at is None and not w.ledger.booked
    w.run()
    assert w.state(media).state == cutouts.STATE_READY


def test_a_refused_request_goes_to_the_outline(w: World) -> None:
    w.seedream.answers = [ArkAPIError(400, "InvalidParameter", "bad request")]
    media, _ = _ready(w)
    first, second = w.rows()
    assert first.fail_reason == cutouts.VENDOR_FAILED and first.cost_usd == Decimal(0)
    assert second.method == cutouts.METHOD_OUTLINE
    assert w.ledger.total == Decimal("0.014")


@pytest.mark.parametrize(
    "error", [SeedreamDisconnected("dropped"), ValueError("an answer nobody expected")]
)
def test_a_key_call_that_may_be_billed_opens_nothing_and_can_be_asked_again(
    w: World, error: Exception
) -> None:
    w.seedream.answers = [error]
    media = w.photo()
    w.service.cut_new_photo(TENANT, BRAND, media)
    w.run()
    (row,) = w.rows()
    assert row.fail_reason == cutouts.UNCERTAIN and row.cost_usd == Decimal("0.045")
    assert w.ledger.total == Decimal("0.045") and not w.claude.calls
    assert w.state(media).can_request
    w.service.request_cutout(TENANT, BRAND, media, USER)
    w.run()
    assert w.state(media).state == cutouts.STATE_READY


def test_over_the_budget_nothing_is_sent_and_it_can_be_asked_again(w: World) -> None:
    w.budget = Budget(remaining_usd=Decimal("0.01"))
    media = w.photo()
    cutout = w.service.cut_new_photo(TENANT, BRAND, media)
    assert cutout is not None
    with pytest.raises(PriceGuardRefused):
        w.executor.submit(w.job(cutout.id))
    assert not w.seedream.keys and not w.ledger.booked
    shown = w.state(media)
    assert shown.state == cutouts.STATE_NOTHING_WORKED and shown.can_request
    w.budget, w.repo.jobs = None, []
    w.service.request_cutout(TENANT, BRAND, media, USER)
    w.run()
    assert w.state(media).state == cutouts.STATE_READY


def test_the_switch_going_off_stops_what_was_queued(w: World) -> None:
    media = w.photo()
    w.service.cut_new_photo(TENANT, BRAND, media)
    w.on = False
    w.run()
    assert not w.seedream.keys and not w.claude.calls and not w.ledger.booked
    assert w.rows()[0].fail_reason == cutouts.SWITCHED_OFF


def test_a_photo_removed_meanwhile_is_not_paid(w: World) -> None:
    media = w.photo()
    w.service.cut_new_photo(TENANT, BRAND, media)
    w.repo.remove_photo(media)
    w.run()
    assert not w.seedream.keys and w.rows()[0].fail_reason == cutouts.NO_SOURCE


def test_a_slow_r2_is_retried_and_never_repays(w: World) -> None:
    w.objects.broken_puts = 2
    media, _ = _ready(w)
    assert w.seedream.keys == ["green"] and w.state(media).state == cutouts.STATE_READY


def test_a_photo_that_cannot_be_read_now_does_not_burn_a_way(w: World) -> None:
    media = w.photo()
    w.service.cut_new_photo(TENANT, BRAND, media)
    real, w.objects.open_object = w.objects.open_object, _r2_down  # type: ignore[method-assign]
    with pytest.raises(RetryLater):
        w.executor.submit(w.job(w.repo.jobs[0]))
    (row,) = w.rows()
    assert row.status == cutouts.PENDING and row.vendor_request_started_at is None
    assert not w.seedream.keys and not w.claude.calls
    w.objects.open_object = real  # type: ignore[method-assign]
    w.run()
    assert w.seedream.keys == ["green"] and w.state(media).state == cutouts.STATE_READY


def test_out_of_retries_before_paying_it_can_be_asked_again(w: World) -> None:
    media = w.photo()
    cutout = w.service.cut_new_photo(TENANT, BRAND, media)
    assert cutout is not None
    w.executor.finish(w.job(cutout.id), None, "failed")
    assert w.rows()[0].fail_reason == cutouts.NOT_STARTED and w.state(media).can_request
    assert not w.ledger.booked


def _r2_down(*_a: Any) -> io.BytesIO:
    raise OSError("R2 is down")


def test_an_overloaded_claude_is_not_booked(w: World) -> None:
    media, first = _ready(w)
    error = Exception("overloaded")
    error.status_code = 529  # type: ignore[attr-defined]
    w.claude.answer = error
    w.service.reject(TENANT, BRAND, first, USER, try_other_way=True)
    w.run()
    outline = w.rows()[-1]
    assert outline.fail_reason == cutouts.VENDOR_FAILED and outline.id not in w.ledger.booked
    assert w.state(media).can_try_other_way  # nothing was paid: it may be asked again


def test_an_outline_call_that_may_be_billed_can_be_asked_again(w: World) -> None:
    media, first = _ready(w)
    good = w.claude.answer
    w.claude.answer = TimeoutError("no answer")
    w.service.reject(TENANT, BRAND, first, USER, try_other_way=True)
    w.run()
    lost = w.rows()[-1]
    assert lost.fail_reason == cutouts.UNCERTAIN and lost.id in w.ledger.booked
    assert w.state(media).can_try_other_way
    calls, w.claude.answer = len(w.claude.calls), good
    w.run()
    assert len(w.claude.calls) == calls  # nothing paid opens by itself
    w.service.reject(TENANT, BRAND, first, USER, try_other_way=True)
    w.run()
    assert w.state(media).state == cutouts.STATE_SECOND_READY


def test_a_job_out_of_attempts_never_stays_working(w: World) -> None:
    media = w.photo()
    cutout = w.service.cut_new_photo(TENANT, BRAND, media)
    assert cutout is not None
    w.executor.give_up(w.job(cutout.id))
    assert w.repo.cutouts[cutout.id].status == cutouts.FAILED


def test_another_kind_of_job_is_refused(w: World) -> None:
    media = w.photo()
    cutout = w.service.cut_new_photo(TENANT, BRAND, media)
    assert cutout is not None
    with pytest.raises(ValueError, match="not a pending"):
        w.executor.submit(replace(w.job(cutout.id), kind="sticker_character"))


# --- a paid call reaches the ledger ---


def test_a_key_cut_whose_booking_failed_is_booked_and_opens_no_outline(w: World) -> None:
    media = w.photo()
    cutout = w.service.cut_new_photo(TENANT, BRAND, media)
    assert cutout is not None
    w.ledger.failures = 1
    w.run()
    (row,) = w.rows()
    assert (row.status, row.fail_reason) == (cutouts.FAILED, cutouts.NOT_RECORDED)
    assert w.ledger.booked[cutout.id][2] == row.cost_usd == Decimal("0.045")
    assert w.seedream.keys == ["green"] and not w.claude.calls


def test_an_outline_whose_booking_failed_is_booked_at_what_it_cost(w: World) -> None:
    _media, first = _ready(w)
    w.service.reject(TENANT, BRAND, first, USER, try_other_way=True)
    w.ledger.failures = 1
    w.run()
    outline = w.rows()[-1]
    assert len(w.rows()) == 2 and len(w.claude.calls) == 1
    assert outline.fail_reason == cutouts.NOT_RECORDED and outline.outline is not None
    assert w.ledger.booked[outline.id][2] == outline.cost_usd == Decimal("0.014")


def test_out_of_attempts_a_paid_call_is_booked_and_never_stays_working(w: World) -> None:
    media = w.photo()
    cutout = w.service.cut_new_photo(TENANT, BRAND, media)
    assert cutout is not None
    w.repo.start_request(TENANT, cutout.id, at=NOW, key_color="green")
    w.executor.give_up(w.job(cutout.id))
    assert w.ledger.booked[cutout.id][2] == Decimal("0.045")
    assert w.repo.cutouts[cutout.id].status == cutouts.FAILED


def test_out_of_attempts_with_the_database_still_down_opens_nothing(w: World) -> None:
    media = w.photo()
    cutout = w.service.cut_new_photo(TENANT, BRAND, media)
    assert cutout is not None
    w.repo.jobs.clear()
    w.repo.start_request(TENANT, cutout.id, at=NOW, key_color="green")
    w.ledger.failures = 1
    w.executor.give_up(w.job(cutout.id))
    assert w.rows()[0].fail_reason == cutouts.NOT_RECORDED and not w.repo.jobs


@pytest.mark.parametrize("reason", [cutouts.UNCERTAIN, cutouts.LOST_RESULT])
def test_a_lost_call_opens_nothing_paid_and_can_be_asked_again(w: World, reason: str) -> None:
    media = w.photo()
    cutout = w.service.cut_new_photo(TENANT, BRAND, media)
    assert cutout is not None
    w.repo.jobs.clear()
    w.repo.start_request(TENANT, cutout.id, at=NOW, key_color="green")  # a worker died here
    if reason == cutouts.UNCERTAIN:
        with pytest.raises(SubmissionAborted):
            w.executor.submit(w.job(cutout.id))
    else:
        w.executor.give_up(w.job(cutout.id))
    (row,) = w.rows()
    assert row.fail_reason == reason and row.cost_usd == Decimal("0.045")
    assert w.ledger.booked[row.id][2] == Decimal("0.045")
    assert not w.repo.jobs and w.state(media).can_request
    w.service.request_cutout(TENANT, BRAND, media, USER)
    w.run()
    assert w.seedream.keys == ["green"] and w.state(media).state == cutouts.STATE_READY


def _two_toned(w: World) -> UUID:
    """A photo no key colour fits: its only way is the outline."""
    both = _image((240, 240, 240), (120, 50, 200))
    both[60:100, 60:100] = (10, 140, 50)
    media = w.photo()
    w.objects.files[w.repo.photos[media].object_key] = _png(both)
    return media


@pytest.mark.parametrize("reason", [cutouts.UNCERTAIN, cutouts.NOT_RECORDED])
def test_a_lost_outline_can_be_asked_again(w: World, reason: str) -> None:
    media = _two_toned(w)
    w.service.cut_new_photo(TENANT, BRAND, media)
    w.step()  # no key fits: the outline is queued
    if reason == cutouts.UNCERTAIN:
        w.repo.start_request(TENANT, w.rows()[-1].id, at=NOW, key_color=None)  # a worker died
    else:
        w.ledger.failures = 1
    w.run()
    assert w.rows()[-1].fail_reason == reason and w.state(media).can_request
    w.service.request_cutout(TENANT, BRAND, media, USER)
    w.run()
    assert w.state(media).state == cutouts.STATE_SECOND_READY and not w.seedream.keys


def test_no_key_colour_and_a_failed_outline_leaves_nothing_to_ask(w: World) -> None:
    media = _two_toned(w)
    w.claude.answer = {"polygons": []}
    w.service.cut_new_photo(TENANT, BRAND, media)
    w.run()
    shown = w.state(media)
    assert shown.state == cutouts.STATE_NOTHING_WORKED and not shown.can_request
    w.service.request_cutout(TENANT, BRAND, media, USER)
    assert not w.repo.jobs and len(w.rows()) == 2


# --- a removed product ---


def _remove_product(w: World, media: UUID) -> None:
    w.repo.removed_products.add(w.repo.photos[media].product_id)


def test_a_job_queued_before_the_product_was_removed_pays_nothing(w: World) -> None:
    media = w.photo()
    w.service.cut_new_photo(TENANT, BRAND, media)
    _remove_product(w, media)
    w.run()
    assert not w.seedream.keys and not w.claude.calls and not w.ledger.booked
    assert w.rows()[0].fail_reason == cutouts.NO_SOURCE and len(w.rows()) == 1


def test_a_removed_product_is_not_listed_queued_or_cut(w: World) -> None:
    media = w.photo()
    _remove_product(w, media)
    assert w.service.cut_new_photo(TENANT, BRAND, media) is None
    with pytest.raises(cutouts.PhotoGone):
        w.service.request_cutout(TENANT, BRAND, media, USER)
    with pytest.raises(cutouts.PhotoGone):
        w.service.photo(TENANT, BRAND, media)
    assert not w.repo.cutouts and not w.repo.jobs and w.service.queue(TENANT, BRAND) == ()


# --- the outline request ---


def test_the_outline_quote_covers_the_worst_answer() -> None:
    quote = ai.outline_quote_usd()
    biggest = pc.OUTLINE_MAX_SIDE**2 / 750
    assert ai.outline_input_ceiling() > biggest + len(ai.OUTLINE_SYSTEM.encode())
    assert Decimal("0.06") < quote < Decimal("0.08")
    # the most a photo can cost, every step at its worst
    assert 2 * pc.cutout_quote_usd() + quote < Decimal("0.17")


def test_the_outline_goes_to_sonnet_at_low_effort_through_a_strict_tool(w: World) -> None:
    w.seedream.answers = [_dirty("green", 60)]
    _ready(w)
    (call,) = w.claude.calls
    assert call["model"] == "claude-sonnet-5-5" and call["max_tokens"] == ai.OUTLINE_MAX_TOKENS
    assert call["tools"][0]["strict"] is True
    assert call["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"


# --- the door of the catalog ---


def test_the_catalog_tells_the_cutouts_of_every_new_product_photo() -> None:
    from Qualify import catalog_provider

    told = catalog_provider._service()._on_new_photo  # noqa: SLF001
    assert told is not None and told.__func__ is cutouts.ProductCutoutService.cut_new_photo
