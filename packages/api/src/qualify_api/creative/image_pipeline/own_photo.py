"""«Usar mi foto» (m-25017286, ADR 49 §2.5-§2.6): the advertising image made from the owner's
own photo, with NO image model — `AdImageMode.OWN_PHOTO`.

The photo (`media.product_keys[0]`: a catalog product photo, a Galería photo or an upload)
goes straight to the text layer (Claude, told it is the owner's photo, so it is never
«invented» and never regenerated) and to the composition (Remotion `layer_still`). Nothing
here calls the router: no Seedream, no Seedance, no paid image.

- **The photo must still be there.** When the brief carries `own_photo_ref` (the catalog or
  Galería row `ContentService.create_draft` locked in `piece_media_refs`) the file key is
  resolved again by the same rule; another answer → the piece fails with
  `OWN_PHOTO_GONE_TEXT`, nothing composed.
- **Only with the layer on** (`QUALIFY_IMAGE_LAYER`): without it there is no Remotion text,
  and Pillow never composes (founder, 2026-11-12). Off → `OWN_PHOTO_OFF_TEXT`.
- **No layer, no piece:** if the layer call fails the piece fails (never the bare photo
  passed off as a publication with text).
- **Provenance:** the asset records the photo's key and reference, `ai_generated=False`, and
  carries `base_media_ref`, which `finish_generation` writes on the root `piece_layers` row.
- **Creations:** none (ADR 49 #12, `weight_for` → `REQUEST_OWN_PHOTO`, weight 0); the layer
  calls are booked in the piece's usage with their dollars, like any piece's.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_creative.enums import ContentFormat, FailureReason
from qualify_creative.router import BudgetContext
from qualify_creative.schemas import BrandKit, ContentBrief, CopyPayload

from qualify_api.creative.image_pipeline.base import BaseScene
from qualify_api.creative.image_pipeline.compose_run import (
    ComposedSlide,
    compose_slides,
    printed_texts,
    require_price_drawn,
)
from qualify_api.creative.image_pipeline.free_run import draw_freely
from qualify_api.creative.image_pipeline.layer import layer_enabled
from qualify_api.creative.image_pipeline.layer_run import run_layer_stage
from qualify_api.creative.image_pipeline.style_fallen import without_the_scene
from qualify_api.creative.image_pipeline.style_missed import missed_params
from qualify_api.creative.image_pipeline.style_run import (
    StyleSpend,
    draw_with_style,
    plan_style,
)
from qualify_api.creative.media import (
    COMPOSE_MODEL,
    JPEG,
    MediaUsage,
    MediaWrite,
    _MediaFailed,
    _Saver,
)
from qualify_api.creative.media_refs import OWN_PHOTO_GONE_TEXT, OWN_PHOTO_OFF_TEXT, DbOwnPhotoRefs

if TYPE_CHECKING:
    from qualify_api.creative.media import MediaProducer

#: What the owner reads (qualify-copy-es).
NO_TEXT_ON_PHOTO_TEXT = (
    "No pudimos poner el texto sobre tu foto. Inténtalo de nuevo en unos minutos."
)
#: `params["source"]` of the asset, and the provider it is recorded under.
OWN_PHOTO_SOURCE = "own_photo"
OWN_PHOTO_PROVIDER = "qualify"


def _live_photo(producer: MediaProducer, tenant_id: UUID, brief: ContentBrief) -> str:
    """The key of the photo to use, after checking it still resolves to the medium the
    piece locked — by the SAME rule `create_draft` resolved it with
    (`media_refs.resolve_own_photo`), so an archived product's photo still serves."""
    media = brief.media
    key = media.product_keys[0]
    if not media.own_photo_ref:
        return key  # the piece's own copy (an upload): nothing to check
    refs = getattr(producer, "_own_photo_refs", None) or DbOwnPhotoRefs()
    if refs.resolve(tenant_id=tenant_id, brand_id=brief.brand_id, object_key=key) != (
        media.own_photo_ref
    ):
        raise _MediaFailed(FailureReason.ROUTE_BLOCKED_BY_POLICY.value, OWN_PHOTO_GONE_TEXT)
    return key


def own_photo_image(
    producer: MediaProducer,
    tenant_id: UUID,
    draft_id: UUID,
    brief: ContentBrief,
    kit: BrandKit,
    copy: CopyPayload,
    usage: list[MediaUsage],
    save: _Saver,
    brand_logo_key: str | None = None,
    style_spend: StyleSpend | None = None,
    budget: BudgetContext | None = None,
) -> list[MediaWrite]:
    """The piece's one image: the owner's photo with its text layer, composed by Remotion —
    designed freely when the business has that on (`free_run`), or with the brand's style when it
    has one (`style_run`)."""
    if not layer_enabled(tenant_id=tenant_id):
        raise _MediaFailed(FailureReason.INVALID_PARAMETERS.value, OWN_PHOTO_OFF_TEXT)
    media = brief.media
    key = _live_photo(producer, tenant_id, brief)
    photo = producer._read(key)
    if not photo:
        raise _MediaFailed(FailureReason.ROUTE_BLOCKED_BY_POLICY.value, OWN_PHOTO_GONE_TEXT)
    brand = producer._brand_name(tenant_id, brief.brand_id)
    free = draw_freely(
        producer,
        tenant_id=tenant_id,
        draft_id=draft_id,
        brief=brief,
        copy=copy,
        kit=kit,
        brand_name=brand,
        logo_key=brand_logo_key,
        save=save,
        usage=usage,
        budget=budget,
    )
    if free and free.slide:
        return [_image(brief, key, free.slide)]
    notice = free.params if free else {}
    # m-25192166: NOT FOR REAL CLIENTS until two paid tests pass: the style's texts on real pieces
    # (`just eval-capa-estilo`) and the blind test of their checker (`style_check`).
    # QUALIFY_BRAND_STYLE is off
    spend = style_spend or StyleSpend()
    plan = plan_style(
        producer,
        tenant_id=tenant_id,
        draft_id=draft_id,
        brief=brief,
        copy=copy,
        brand_name=brand,
        logo_key=brand_logo_key,
        revision=save.revision,
        spend=spend,
        owner_photo=True,
    )
    styled = plan and draw_with_style(
        producer,
        plan,
        tenant_id=tenant_id,
        draft_id=draft_id,
        scene=BaseScene(image=photo, prompt=""),
        regenerate=None,  # the owner's photo is never made again
        photo_key=key,
        save=save,
        usage=usage,
        spend=spend,
    )
    if styled and styled.slide:
        return [_image(brief, key, styled.slide, notice)]
    outcome = run_layer_stage(
        producer,
        tenant_id=tenant_id,
        draft_id=draft_id,
        revision=save.revision,
        brief=brief,
        copy=copy,
        brand=brand,
        scenes={0: BaseScene(image=photo, prompt="")},
        regenerate=lambda _position: None,  # the owner's photo is never made again
        gallery=False,
        title_font=kit.typeface,
        price_line=media.price_line,
        usage=usage,
        owner_photo=True,
        spent_usd=spend.usd,
    )
    outcome = without_the_scene(
        producer,
        outcome,
        tenant_id=tenant_id,
        brief=brief,
        plan=plan,
        styled=styled or None,
        spend=spend,
        owner_photo=True,
    )
    if 0 not in outcome.layers:
        raise _MediaFailed(FailureReason.PROVIDER_ERROR.value, NO_TEXT_ON_PHOTO_TEXT)
    reel = brief.format is ContentFormat.REELS_9_16
    composed = compose_slides(
        producer,
        outcome=outcome,
        tenant_id=tenant_id,
        draft_id=draft_id,
        revision=save.revision,
        kit=kit,
        brand_name=brand,
        logo_key=media.brand_logo_key,
        save=save,
        keep_images={0} if reel else (),
    )
    require_price_drawn(outcome, composed)
    drawn = composed.get(0)
    if drawn is None:
        raise _MediaFailed(FailureReason.RENDER_ERROR.value, NO_TEXT_ON_PHOTO_TEXT)
    if reel:
        # a Reel is a video: the composed still gets the same slow push-in as any flyer
        write = producer._ad_reel(
            drawn.image,
            brief=brief,
            model_id=COMPOSE_MODEL,
            params=_params(brief, key, drawn),
            save=save,
        )
        return [
            replace(
                write,
                ai_generated=False,
                layer=drawn.layer,
                base_media_ref=media.own_photo_ref,
            )
        ]
    missed = missed_params(
        producer,
        tenant_id=tenant_id,
        brief=brief,
        plan=plan,
        styled=styled or None,
        spend=spend,
        printed=printed_texts(drawn.layer.spec, drawn.params),
        owner_photo=True,
    )
    return [_image(brief, key, drawn, {**missed, **notice})]


def _params(brief: ContentBrief, key: str, drawn: ComposedSlide) -> dict[str, Any]:
    ref = brief.media.own_photo_ref
    return {
        "ad_mode": OWN_PHOTO_SOURCE,
        "source": OWN_PHOTO_SOURCE,
        "own_photo_key": key,
        **({"own_photo_ref": ref} if ref else {}),
        **drawn.params,
    }


def _image(
    brief: ContentBrief, key: str, drawn: ComposedSlide, extra: Mapping[str, Any] | None = None
) -> MediaWrite:
    width, height = brief.format.dimensions
    return MediaWrite(
        position=0,
        media_type="image",
        media_url=drawn.key,
        object_key=drawn.key,
        width=width,
        height=height,
        aspect_ratio=brief.format.aspect_ratio,
        model_id=COMPOSE_MODEL,
        provider=OWN_PHOTO_PROVIDER,
        content_type=JPEG,
        ai_generated=False,
        params={**_params(brief, key, drawn), **(extra or {})},
        layer=drawn.layer,
        base_media_ref=brief.media.own_photo_ref,
    )


__all__ = ["NO_TEXT_ON_PHOTO_TEXT", "OWN_PHOTO_OFF_TEXT", "own_photo_image"]
