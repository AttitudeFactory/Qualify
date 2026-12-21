"""«Usar mi foto» (m-25017286, ADR 49 §2.5-§2.6): the advertising image made from the owner's
own photo, with NO image model — `AdImageMode.OWN_PHOTO`.

The photo (`media.product_keys[0]`: a catalog product photo, a Galería photo or an upload)
goes straight to the text layer (Claude, told it is the owner's photo, so it is never
«invented» and never regenerated) and to the composition (Remotion `layer_still`). Nothing
here calls the router: no Seedream, no Seedance, no paid image.

- **The photo must still be there.** When the brief carries `own_photo_ref` (the catalog or
  Galería row `ContentService.create_draft` locked in `piece_media_refs`) the medium is asked
  again (live, this brand's, the same file); gone → the piece fails with
  `OWN_PHOTO_GONE_TEXT`, nothing composed.
- **Only with the layer on** (`QUALIFY_IMAGE_LAYER`): without it there is no Remotion text,
  and Pillow never composes (founder, 2026-11-12). Off → `OWN_PHOTO_OFF_TEXT`.
- **No layer, no piece:** if the layer call fails the piece fails (never the bare photo
  passed off as a publication with text).
- **Provenance:** the asset records the photo's key and reference, `ai_generated=False`, and
  carries `base_media_ref`, which `finish_generation` writes on the root `piece_layers` row.
- **Creations:** the rule in force (`qualify_creative.creations.weight_for`: an image is one
  creation) is not changed here; the layer calls are booked in the piece's usage with their
  dollars, like any piece's.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING
from uuid import UUID

from qualify_creative.enums import ContentFormat, FailureReason
from qualify_creative.schemas import BrandKit, ContentBrief, CopyPayload

from qualify_api.creative.gallery_media import GalleryRef
from qualify_api.creative.image_pipeline.base import BaseScene
from qualify_api.creative.image_pipeline.compose_run import compose_slides, require_price_drawn
from qualify_api.creative.image_pipeline.layer import layer_enabled
from qualify_api.creative.image_pipeline.layer_run import run_layer_stage
from qualify_api.creative.media import (
    COMPOSE_MODEL,
    JPEG,
    MediaUsage,
    MediaWrite,
    _MediaFailed,
    _Saver,
)
from qualify_api.creative.media_refs import OWN_PHOTO_GONE_TEXT, OWN_PHOTO_OFF_TEXT, parse_ref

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
    """The key of the photo to use, after checking its locked medium is still the one."""
    media = brief.media
    key = media.product_keys[0]
    if not media.own_photo_ref:
        return key  # the piece's own copy (an upload): nothing to check
    parsed = parse_ref(media.own_photo_ref)
    reader = getattr(producer, "_gallery", None)
    if parsed is None or reader is None:
        raise _MediaFailed(FailureReason.ROUTE_BLOCKED_BY_POLICY.value, OWN_PHOTO_GONE_TEXT)
    ref = GalleryRef(parsed[0], parsed[1])
    medium = reader.resolve(tenant_id=tenant_id, brand_id=brief.brand_id, refs=(ref,)).get(ref)
    if medium is None or medium.object_key != key or medium.is_video:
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
) -> list[MediaWrite]:
    """The piece's one image: the owner's photo with its text layer, composed by Remotion."""
    if not layer_enabled(tenant_id=tenant_id):
        raise _MediaFailed(FailureReason.INVALID_PARAMETERS.value, OWN_PHOTO_OFF_TEXT)
    media = brief.media
    key = _live_photo(producer, tenant_id, brief)
    photo = producer._read(key)
    if not photo:
        raise _MediaFailed(FailureReason.ROUTE_BLOCKED_BY_POLICY.value, OWN_PHOTO_GONE_TEXT)
    brand = producer._brand_name(tenant_id, brief.brand_id)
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
    params = {
        "ad_mode": OWN_PHOTO_SOURCE,
        "source": OWN_PHOTO_SOURCE,
        "own_photo_key": key,
        **({"own_photo_ref": media.own_photo_ref} if media.own_photo_ref else {}),
        **drawn.params,
    }
    if reel:
        # a Reel is a video: the composed still gets the same slow push-in as any flyer
        write = producer._ad_reel(
            drawn.image, brief=brief, model_id=COMPOSE_MODEL, params=params, save=save
        )
        return [
            replace(
                write,
                ai_generated=False,
                layer=drawn.layer,
                base_media_ref=media.own_photo_ref,
            )
        ]
    width, height = brief.format.dimensions
    return [
        MediaWrite(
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
            params=params,
            layer=drawn.layer,
            base_media_ref=media.own_photo_ref,
        )
    ]


__all__ = ["NO_TEXT_ON_PHOTO_TEXT", "OWN_PHOTO_OFF_TEXT", "own_photo_image"]
