"""m-25017286 «Usar mi foto»: the owner's photo with its text layer, composed by Remotion —
never an image model. Offline: the Seedream fake counts its calls (0), the layer writer and
the compositor are fakes, and nothing reaches the network."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from qualify_creative.creations import weight_for
from qualify_creative.enums import AdImageMode, ContentKind
from qualify_creative.schemas import MediaInputs

from qualify_api.creative.brand_references import BrandReferencesSet
from qualify_api.creative.gallery_media import GalleryMedium, GalleryRef
from qualify_api.creative.image_pipeline.own_photo import NO_TEXT_ON_PHOTO_TEXT, OWN_PHOTO_OFF_TEXT
from qualify_api.creative.media_refs import OWN_PHOTO_GONE_TEXT

from .test_creative_media_byteplus import BUDGET, COPY, TENANT_ID, MemoryStore, _brief, _kit
from .test_image_layer_run import Writer, _wire
from .test_v9_flyer_consumer import (  # noqa: F401 - `no_generation` is autouse
    PHOTO,
    Capture,
    _producer,
    no_generation,
)

KEY = f"t/{TENANT_ID}/catalog/p/photo.jpg"
MEDIUM = uuid4()


class Gallery:
    def __init__(self, live: bool = True, key: str = KEY) -> None:
        self.live, self.key, self.asked = live, key, 0

    def resolve(self, *, tenant_id: UUID, brand_id: UUID, refs: Any) -> dict:
        self.asked += 1
        if not self.live:
            return {}
        ref = refs[0]
        return {
            ref: GalleryMedium(
                origin=ref.origin,
                media_id=ref.media_id,
                media_type="image",
                object_key=self.key,
                poster_key=None,
                duration_ms=None,
                has_audio=False,
            )
        }


def _own_brief(ref: str | None = f"p:{MEDIUM}") -> Any:
    return _brief(
        ContentKind.STATIC_FLYER,
        product_keys=(KEY,),
        ad_mode=AdImageMode.OWN_PHOTO,
        own_photo_ref=ref,
        brand_application_version=2,
        resource_plan_version=2,
    )


def _run(monkeypatch: pytest.MonkeyPatch, brief: Any, gallery: Gallery | None = None):  # noqa: ANN202
    vendor = Capture()
    producer = _producer(MemoryStore({KEY: PHOTO}), seedream=vendor)
    producer._gallery = gallery if gallery is not None else Gallery()
    writer = Writer()
    composer = _wire(producer, writer, [])
    refs = BrandReferencesSet(block_version=9)
    producer._preflight_brand_references(brief, _kit(), refs)
    outcome = producer.produce(
        tenant_id=TENANT_ID,
        draft_id=uuid4(),
        brief=brief,
        kit=_kit(),
        copy=COPY,
        budget=BUDGET,
        brand_references=refs,
    )
    return outcome, vendor, writer, composer


def test_own_photo_never_calls_an_image_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "on")
    outcome, vendor, writer, composer = _run(monkeypatch, _own_brief())
    assert outcome.failure is None
    assert vendor.requests == []  # 0 Seedream calls
    assert len(writer.requests) == 1 and len(composer.requests) == 1
    slide = writer.requests[0].slides[0]
    assert slide.owner_photo and slide.photo == PHOTO  # the photo as it is, never redrawn
    assert composer.requests[0].base_sha256  # composed over the owner's photo
    [write] = outcome.media
    assert write.ai_generated is False and write.provider == "qualify"
    assert write.base_media_ref == f"p:{MEDIUM}"  # provenance: the source photo
    assert write.params["own_photo_key"] == KEY and write.params["source"] == "own_photo"
    assert write.layer is not None and write.params["composer"] == "layer_still"


def test_an_upload_has_no_reference_and_still_no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "on")
    gallery = Gallery()
    outcome, vendor, _, _ = _run(monkeypatch, _own_brief(None), gallery)
    assert outcome.failure is None and vendor.requests == [] and gallery.asked == 0
    assert outcome.media[0].base_media_ref is None


@pytest.mark.parametrize("gallery", [Gallery(live=False), Gallery(key="t/x/other.jpg")])
def test_a_photo_gone_since_fails_before_anything_is_written(
    monkeypatch: pytest.MonkeyPatch, gallery: Gallery
) -> None:
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "on")
    outcome, vendor, writer, composer = _run(monkeypatch, _own_brief(), gallery)
    assert outcome.failure is not None and outcome.detail == OWN_PHOTO_GONE_TEXT
    assert vendor.requests == writer.requests == composer.requests == []


def test_without_the_layer_it_fails_never_a_pillow_still(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUALIFY_IMAGE_LAYER", raising=False)
    monkeypatch.delenv("QUALIFY_IMAGE_LAYER_TENANTS", raising=False)
    outcome, vendor, writer, composer = _run(monkeypatch, _own_brief())
    assert outcome.failure is not None and outcome.detail == OWN_PHOTO_OFF_TEXT
    assert vendor.requests == writer.requests == composer.requests == []


def test_a_failed_layer_fails_the_piece(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "on")
    vendor = Capture()
    producer = _producer(MemoryStore({KEY: PHOTO}), seedream=vendor)
    producer._gallery = Gallery()
    _wire(producer, Writer(fail=True), [])
    outcome = producer.produce(
        tenant_id=TENANT_ID,
        draft_id=uuid4(),
        brief=_own_brief(),
        kit=_kit(),
        copy=COPY,
        budget=BUDGET,
        brand_references=BrandReferencesSet(block_version=9),
    )
    assert outcome.failure is not None and not outcome.media
    assert outcome.detail == NO_TEXT_ON_PHOTO_TEXT
    assert vendor.requests == []


def test_the_creation_rule_is_unchanged() -> None:
    """Quota (criterion d): the rule in force — an image is one creation — is not changed."""
    own = _own_brief()
    product = _brief(ContentKind.STATIC_FLYER, product_keys=(KEY,), ad_mode=AdImageMode.PRODUCT)
    assert weight_for(own) == weight_for(product)


def test_own_photo_is_not_marked_as_made_by_ai() -> None:
    assert _own_brief().media.ad_mode.generates is False
    assert AdImageMode.PRODUCT.generates is True
    assert _own_brief().requires_ai_disclosure is False
    product = _brief(ContentKind.STATIC_FLYER, product_keys=(KEY,), ad_mode=AdImageMode.PRODUCT)
    assert product.requires_ai_disclosure is True


@pytest.mark.parametrize(
    "media",
    [
        {"product_keys": (KEY, KEY + "2"), "ad_mode": AdImageMode.OWN_PHOTO},  # one photo only
        {"product_keys": (), "ad_mode": AdImageMode.OWN_PHOTO},
        {"product_keys": (KEY,), "ad_mode": AdImageMode.OWN_PHOTO, "background_key": KEY},
        {"product_keys": (KEY,), "ad_mode": AdImageMode.PRODUCT, "own_photo_ref": f"p:{MEDIUM}"},
        {"product_keys": (KEY,), "ad_mode": AdImageMode.OWN_PHOTO, "own_photo_ref": "x:1"},
    ],
)
def test_the_brief_is_refused_when_it_is_not_one_own_photo(media: dict) -> None:
    with pytest.raises(ValidationError):
        _brief(ContentKind.STATIC_FLYER, **media)


def test_gallery_ref_kinds_match_the_lock_kinds() -> None:
    from qualify_api.creative.media_refs import BUSINESS, PRODUCT, parse_ref

    assert parse_ref(f"p:{MEDIUM}") == (PRODUCT, MEDIUM)
    assert GalleryRef(*parse_ref(f"n:{MEDIUM}")) == GalleryRef(BUSINESS, MEDIUM)  # type: ignore[misc]
    assert MediaInputs(own_photo_ref=None).own_photo_ref is None


class Refs:
    """Stands for `media_refs.DbOwnPhotoRefs`."""

    def __init__(self, ref: str | None = f"p:{MEDIUM}", gone: bool = False) -> None:
        self.ref, self.gone = ref, gone
        self.resolved: list[str] = []
        self.locked: list[tuple[UUID, str]] = []

    def resolve(self, *, tenant_id: UUID, brand_id: UUID, object_key: str) -> str | None:
        self.resolved.append(object_key)
        return self.ref

    def reference(self, *, tenant_id: UUID, brand_id: UUID, draft_id: UUID, ref: str) -> None:
        from qualify_api.creative.media_refs import OwnPhotoGone

        if self.gone:
            raise OwnPhotoGone()
        self.locked.append((draft_id, ref))


def _service_brief(ref: str | None = None) -> Any:
    from .test_content_service import make_brief

    return make_brief(
        variants=1,
        kind=ContentKind.STATIC_FLYER,
        media=MediaInputs(product_keys=(KEY,), ad_mode=AdImageMode.OWN_PHOTO, own_photo_ref=ref),
    )


def _service(refs: Refs) -> Any:
    from .test_content_service import make_kit, make_service, make_voice

    service, repo, dispatcher = make_service(kit=make_kit(), voice=make_voice())
    service._own_photo_refs = refs
    return service, repo, dispatcher


@pytest.fixture
def layer_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_IMAGE_LAYER", "on")


@pytest.mark.usefixtures("layer_on")
def test_the_draft_locks_the_photo_the_server_resolved_never_the_caller_s() -> None:
    from .test_content_service import BRAND_ID, TENANT_ID, USER_ID

    refs = Refs()
    service, repo, dispatcher = _service(refs)
    forged = f"n:{uuid4()}"  # what a client might send: replaced by the resolved one
    draft_id = service.create_draft(
        tenant_id=TENANT_ID, brand_id=BRAND_ID, brief=_service_brief(forged), user_id=USER_ID
    )
    assert refs.resolved == [KEY]
    assert refs.locked == [(draft_id, f"p:{MEDIUM}")]
    assert repo.briefs[repo.drafts[draft_id].brief_id].media.own_photo_ref == f"p:{MEDIUM}"
    assert repo.drafts[draft_id].requires_ai_disclosure is False
    assert dispatcher.calls == [(TENANT_ID, draft_id)]


@pytest.mark.usefixtures("layer_on")
def test_an_upload_is_not_locked() -> None:
    from .test_content_service import BRAND_ID, TENANT_ID, USER_ID

    refs = Refs(ref=None)
    service, repo, _ = _service(refs)
    draft_id = service.create_draft(
        tenant_id=TENANT_ID, brand_id=BRAND_ID, brief=_service_brief(), user_id=USER_ID
    )
    assert (
        refs.locked == []
        and repo.briefs[repo.drafts[draft_id].brief_id].media.own_photo_ref is None
    )


@pytest.mark.usefixtures("layer_on")
def test_a_photo_removed_meanwhile_fails_the_draft_and_dispatches_nothing() -> None:
    from qualify_api.creative.fsm import FAILED
    from qualify_api.creative.media_refs import OwnPhotoGone

    from .test_content_service import BRAND_ID, TENANT_ID, USER_ID

    service, repo, dispatcher = _service(Refs(gone=True))
    with pytest.raises(OwnPhotoGone):
        service.create_draft(
            tenant_id=TENANT_ID, brand_id=BRAND_ID, brief=_service_brief(), user_id=USER_ID
        )
    [draft] = repo.drafts.values()
    assert draft.status == FAILED and dispatcher.calls == []


def test_with_the_layer_off_nothing_is_created_nor_charged(monkeypatch: pytest.MonkeyPatch) -> None:
    from qualify_api.creative.brand_references import BrandReferenceError

    from .test_content_service import BRAND_ID, TENANT_ID, USER_ID

    monkeypatch.delenv("QUALIFY_IMAGE_LAYER", raising=False)
    monkeypatch.delenv("QUALIFY_IMAGE_LAYER_TENANTS", raising=False)
    refs = Refs()
    service, repo, dispatcher = _service(refs)
    with pytest.raises(BrandReferenceError) as refused:
        service.create_draft(
            tenant_id=TENANT_ID, brand_id=BRAND_ID, brief=_service_brief(), user_id=USER_ID
        )
    assert refused.value.detail == OWN_PHOTO_OFF_TEXT
    assert repo.drafts == {} and dispatcher.calls == [] and refs.resolved == []
