"""m-25379642: no piece pays a step while the platform key of a later one is missing. The
service and the real media producer, offline, over scripted vendors."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.enums import (
    AdImageMode,
    ContentKind,
    FailureReason,
    SlideSource,
    VideoEngine,
)
from qualify_creative.pricing import JsonPricingTable
from qualify_creative.providers import ResolvedKey
from qualify_creative.router import CreativeRouter
from qualify_creative.schemas import CarouselSlide, ContentBrief, MediaInputs

from qualify_api.creative.fsm import DRAFTING, FAILED, GENERATED
from qualify_api.creative.media import UNAVAILABLE_TEXT, MediaOutcome, MediaProducer
from qualify_api.creative.pipeline import PipelineStore, Preparation, preparing
from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX
from qualify_api.creative.vendor_tasks import PENDING, VendorTaskRecord
from qualify_api.creative.voice_access import BrandVoiceResolver

from . import test_content_service as service_fakes
from . import test_creative_media_byteplus as media_fakes
from . import test_gallery_finish as gallery_fakes


class Keys:
    """Every platform key but the `missing` ones."""

    def __init__(self, *missing: str) -> None:
        self.missing = set(missing)

    def resolve(self, *, tenant_id: UUID, brand_id: UUID, provider: str) -> ResolvedKey:
        if provider in self.missing:
            raise RuntimeError(f"no key for {provider}")
        return media_fakes.KeysByProvider().resolve(
            tenant_id=tenant_id, brand_id=brand_id, provider=provider
        )


def _producer(keys: Keys, *vendors: Any, generated_ad_images: bool = True) -> MediaProducer:
    pricing = JsonPricingTable("v5")
    return MediaProducer(
        store=media_fakes._store(),
        router=CreativeRouter({v.name: v for v in vendors}, pricing, keys),
        credentials=keys,
        pricing=pricing,
        download=lambda url: b"omni-mp4",
        voices=BrandVoiceResolver(clone_lookup=lambda tenant_id, brand_id: None),
        reference_links=media_fakes.FakeLinks(),
        generated_ad_images=generated_ad_images,
    )


class Run:
    """An avatar piece in `drafting`, its service and every vendor it may call."""

    def __init__(self, *missing: str, vendor_tasks: Any = None) -> None:
        self.calls: list[str] = []
        self.router = service_fakes.FakeRouter(
            [service_fakes.ok_outcome(service_fakes.copy_dict())]
        )
        vendors = [
            media_fakes.FakeSeedream(),
            media_fakes.FakeSpeech(),
            media_fakes.FakeOmniHuman(),
        ]
        for vendor in (self.router, *vendors):
            self._record(vendor)
        self.producer = _producer(Keys(*missing), *vendors)
        self.service, self.repo, _ = service_fakes.make_service(
            router=self.router,
            kit=service_fakes.make_kit(),
            voice=service_fakes.make_voice(),
            media=self.producer,
        )
        self.service._vendor_tasks = vendor_tasks
        brief = media_fakes._presenter_brief(voice_id=media_fakes.PUBLIC_VOICE)
        self.draft_id = self.repo.seed_draft(brief.model_copy(update={"variants_requested": 1}))

    def _record(self, vendor: Any) -> None:
        name = getattr(vendor, "name", "copy")
        method = "run" if name == "copy" else "generate"
        inner = getattr(vendor, method)

        def recorded(*args: Any, **kwargs: Any) -> Any:
            self.calls.append(name)
            return inner(*args, **kwargs)

        setattr(vendor, method, recorded)

    def generate(self) -> service_fakes.DraftRecord:
        self.service.run_generation(tenant_id=service_fakes.TENANT_ID, draft_id=self.draft_id)
        return self.repo.drafts[self.draft_id]


@pytest.mark.parametrize("missing", ["seedream", "seed_speech", "omnihuman"])
def test_a_missing_key_fails_the_presenter_before_anything_is_paid(missing: str) -> None:
    run = Run(missing)
    draft = run.generate()
    assert run.calls == []
    assert draft.status == FAILED
    assert draft.failure_reason == FailureReason.PROVIDER_ERROR.value
    assert draft.failure_detail == UNAVAILABLE_TEXT
    assert run.repo.usage == [] and run.repo.spend_added == Decimal(0)
    assert run.repo.variants == {}


def test_with_every_key_the_presenter_is_paid_in_the_same_order() -> None:
    run = Run()
    assert run.generate().status == GENERATED
    assert run.calls == ["copy", "seedream", "seed_speech", "omnihuman"]


class PendingTask:
    """A vendor-task store holding one task an earlier run already paid for."""

    def tasks(self, **_: Any) -> tuple[VendorTaskRecord, ...]:
        context = {"variants": [{"ordinal": 0, "copy": {}, "fidelity": {}, "model_id": "m"}]}
        return (VendorTaskRecord("omnihuman-1", "oh-1", "omnihuman", "o", PENDING, context),)


def test_a_resumed_task_is_not_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    run = Run("seedream", "seed_speech", vendor_tasks=PendingTask())
    awaited: list[Any] = []

    def still_waiting(**kwargs: Any) -> tuple[str, dict[str, str]]:
        awaited.append(kwargs["tasks"])
        return PENDING, {}

    monkeypatch.setattr(run.producer, "await_vendor_tasks", still_waiting)
    assert run.generate().status == DRAFTING
    assert awaited == [[("omnihuman-1", "oh-1", "o")]]


def _step(**values: Any) -> dict[str, Any]:
    return {"request": {}, "result": None, "error": None, "job_id": None, **values}


@pytest.mark.parametrize(
    ("row", "paid"),
    [
        (_step(result={}), True),
        (_step(error="in_flight"), True),
        (_step(job_id=uuid4()), True),
        (_step(), False),  # saved, never sent: nothing was paid
        (None, False),
    ],
    ids=["result", "error", "job", "saved-only", "no-row"],
)
def test_a_queue_repeat_with_a_paid_step_is_not_blocked(
    row: dict[str, Any] | None, paid: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows: dict[int, Any] = {0: row} if row is not None else {}

    def save(self: Any, run: Any, step: int, request: Any, job_id: Any) -> Any:
        return rows.setdefault(step, {"request": request})

    monkeypatch.setattr(PipelineStore, "load_step", lambda self, run, step: rows.get(step))
    monkeypatch.setattr(PipelineStore, "save_step", save)
    # the selector's look-up of an older request: every read of the store is in memory
    monkeypatch.setattr(PipelineStore, "load_resource_selection_request", lambda self, run: None)
    run = Run("seedream")
    preparation = Preparation(service_fakes.TENANT_ID, run.draft_id, 1, "generation", uuid4(), 1)
    with preparing(preparation):
        run.generate()
    # not blocked: it goes on as before (here up to the call whose key is missing)
    assert run.calls == (["copy"] if paid else [])


def _flyer(mode: AdImageMode) -> ContentBrief:
    photos = (f"uploads/{media_fakes.TENANT_ID}/p1.jpg",)
    return media_fakes._brief(ContentKind.STATIC_FLYER, ad_mode=mode, product_keys=photos)


def _clip(mode: str) -> ContentBrief:
    brief = media_fakes._brief(ContentKind.CLIP)
    # `model_copy`: a valid `local` Clip needs stretches this question never reads
    return brief.model_copy(
        update={"media": brief.media.model_copy(update={"clip_reference_mode": mode})}
    )


def _carousel() -> ContentBrief:
    slides = (
        CarouselSlide(source=SlideSource.GENERATED, description="la hamburguesa"),
        CarouselSlide(source=SlideSource.GENERATED, description="las papas"),
    )
    return media_fakes._brief(ContentKind.CAROUSEL, slides=slides)


def _seedance_avatar() -> ContentBrief:
    brief = media_fakes._presenter_brief()
    return brief.model_copy(
        update={"media": brief.media.model_copy(update={"video_engine": VideoEngine.SEEDANCE})}
    )


@pytest.mark.parametrize(
    ("brief", "needed"),
    [
        (_flyer(AdImageMode.PRODUCT), "seedream"),
        (_carousel(), "seedream"),
        (_clip("motion"), "seedance"),
        (_seedance_avatar(), "seedance"),
        (_flyer(AdImageMode.OWN_PHOTO), None),
        (_clip("local"), None),
        (media_fakes._brief(ContentKind.CREATOR_SCRIPT), None),
    ],
    ids=["flyer", "carousel", "clip", "seedance-avatar", "own-photo", "local-clip", "script"],
)
def test_each_piece_asks_only_for_the_keys_it_pays(brief: ContentBrief, needed: str | None) -> None:
    none = Keys("seedream", "seedance", "seed_speech", "omnihuman")
    assert _producer(none).missing_key(media_fakes.TENANT_ID, brief) == needed
    assert _producer(Keys()).missing_key(media_fakes.TENANT_ID, brief) is None


def test_a_flyer_composed_locally_needs_no_key() -> None:
    producer = _producer(Keys("seedream"), generated_ad_images=False)
    assert producer.missing_key(media_fakes.TENANT_ID, _flyer(AdImageMode.PRODUCT)) is None


def test_a_regeneration_without_a_key_keeps_the_previous_version() -> None:
    run = Run()
    assert run.generate().status == GENERATED
    before = (dict(run.repo.variants), list(run.repo.media[run.draft_id]), list(run.repo.usage))
    run.producer._credentials.missing.add("seed_speech")
    # «Pedir otra versión»: a new revision of the same draft, drafting again
    run.repo.bump_revision(tenant_id=service_fakes.TENANT_ID, draft_id=run.draft_id)
    run.repo.update_status(
        tenant_id=service_fakes.TENANT_ID,
        draft_id=run.draft_id,
        new_status=DRAFTING,
        failure_reason=None,
    )
    calls = list(run.calls)
    draft = run.generate()
    assert run.calls == calls
    assert draft.status == GENERATED
    assert draft.failure_detail is not None
    assert draft.failure_detail.startswith(KEPT_PREVIOUS_PREFIX)
    assert UNAVAILABLE_TEXT.rstrip(".") in draft.failure_detail
    assert (run.repo.variants, run.repo.media[run.draft_id], run.repo.usage) == before


# -- «Crear las que faltan» -------------------------------------------------------------

KEPT = (gallery_fakes.SLIDE_1, gallery_fakes.SLIDE_2, gallery_fakes.SLIDE_3)


def _resume(
    missing: str, *, kept: int, price: str = ""
) -> tuple[Any, media_fakes.FakeSeedream, Any]:
    """A three-slide gallery that failed with `kept` slides made, finished while the key
    of `missing` is not there."""
    brief = gallery_fakes._gallery_brief()
    brief = brief.model_copy(
        update={"media": MediaInputs(slides=brief.media.slides, price_line=price)}
    )
    failed = MediaOutcome(
        media=KEPT[:kept], failure=FailureReason.PROVIDER_ERROR.value, detail="Se cortó."
    )
    repo = gallery_fakes.VersionedRepository()
    service, _, _ = service_fakes.make_service(
        router=service_fakes.FakeRouter([service_fakes.ok_outcome(service_fakes.copy_dict())]),
        kit=service_fakes.make_kit(),
        voice=service_fakes.make_voice(),
        repo=repo,
        media=gallery_fakes.ScriptedMedia(failed),
    )
    draft_id = repo.seed_draft(brief)
    ids = {"tenant_id": service_fakes.TENANT_ID, "draft_id": draft_id}
    service.run_generation(**ids)
    seedream = media_fakes.FakeSeedream()
    service._media = _producer(Keys(missing), seedream)
    service.finish_gallery(**ids, user_id=service_fakes.USER_ID)
    service.run_generation(**ids)
    return repo.drafts[draft_id], seedream, repo.versions[draft_id][-1]


def test_finishing_a_gallery_without_the_image_key_keeps_its_slides() -> None:
    draft, seedream, (revision, status, variants, made) = _resume("seedream", kept=2)
    assert draft.status == FAILED and seedream.requests == []
    assert draft.failure_detail is not None
    assert draft.failure_detail.startswith(UNAVAILABLE_TEXT)
    assert (revision, status, len(variants)) == (2, "failed", 1)
    assert [m.object_key for m in made] == [m.object_key for m in KEPT[:2]]


def test_finishing_a_gallery_with_every_slide_made_needs_no_image_key() -> None:
    draft, seedream, _ = _resume("seedream", kept=3)
    assert draft.status == GENERATED and seedream.requests == []


def test_finishing_a_gallery_asks_no_claude_key_without_a_price() -> None:
    draft, seedream, _ = _resume("anthropic", kept=2)
    assert draft.status == GENERATED and len(seedream.requests) == 1


def test_finishing_a_priced_gallery_needs_the_claude_key_before_any_scene(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "on")
    draft, seedream, _ = _resume("anthropic", kept=2, price="$18.000")
    assert draft.status == FAILED and seedream.requests == []


@pytest.mark.parametrize(
    ("layer", "price", "base_key", "needed"),
    [
        ("on", "$18.000", None, "seedream"),  # a priced still without its base: made again
        ("on", "$18.000", "base.png", None),
        ("off", "$18.000", None, None),
        ("on", "", None, None),
    ],
    ids=["no-base", "base-kept", "layer-off", "no-price"],
)
def test_a_kept_still_is_paid_again_only_when_its_price_needs_a_lost_base(
    layer: str,
    price: str,
    base_key: str | None,
    needed: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", layer)
    brief = _carousel()
    brief = brief.model_copy(update={"media": brief.media.model_copy(update={"price_line": price})})
    extra = {"base_key": base_key} if base_key else {}
    kept = [replace(s, params={**s.params, **extra}) for s in KEPT[:2]]
    producer = _producer(Keys("seedream"))
    assert producer.missing_key(media_fakes.TENANT_ID, brief, kept) == needed
