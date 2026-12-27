"""Stage `compose` of the image and carousel pipeline (ADR 49 §2.3): the finished stills.

In: the base photographs of stage `base` (`BaseScene`), the copy and the brand's text
style. Out: the `MediaWrite`s of the piece — `slide-N.jpg`, JPEG, the format's exact size,
positions 0..N-1 — that `MediaProducer` returns for `image_assets`.

- `ad_image` — `ContentKind.STATIC_FLYER` with Seedream wired: the scenes, with the hook
  and the real logo set on top (`qualify_creative.compose.render_ad_slides`); a 9:16 Reel
  gets the composed still pushed in (`MediaProducer._ad_reel`, a video path that stays in
  `media.py`).
- `carousel` — `ContentKind.CAROUSEL`: the operator's slides in order, then the closing
  slide. Slides that are not a generated still — an existing piece, a Galería medium, a
  stock video, an animated slide — are made by the producer's own methods, which stay in
  `media.py` with the video code they share. The resume of a half-finished gallery
  («Crear las que faltan»: `kept_slides`, `_resumed_gallery_slides`, `_keep_made`) is the
  same as before m-25017278.

With `QUALIFY_IMAGE_LAYER` off the composition is Pillow's, exactly as before. On
(m-25040499), every generated still slide with a text layer is drawn by the compositor
(`compose_run.compose_slides`, Remotion `layer_still`) and stored as the slide's file; a slide
without a layer keeps the Pillow still until m-25017293 removes it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_creative.compose import (
    FlyerText,
    TextStyle,
    render_ad_slides,
    render_carousel_slide,
    render_closing_slide,
    text_layer,
)
from qualify_creative.enums import (
    AdImageMode,
    ContentFormat,
    FailureReason,
    SlideSource,
    SlideText,
)
from qualify_creative.photo.normalize import to_meta_jpeg
from qualify_creative.router import BudgetContext
from qualify_creative.scene_plan import carousel_scene_plans, flyer_scene_plans
from qualify_creative.schemas import BrandKit, ContentBrief, CopyPayload

from qualify_api.creative.brand_references import BrandReferencesSet
from qualify_api.creative.image_pipeline.base import (
    BaseScene,
    carousel_slide_scene,
    flyer_scenes,
)
from qualify_api.creative.image_pipeline.compose_run import (
    ComposedSlide,
    compose_slides,
    printed_texts,
    require_price_drawn,
)
from qualify_api.creative.image_pipeline.free_run import draw_freely
from qualify_api.creative.image_pipeline.layer import layer_enabled
from qualify_api.creative.image_pipeline.layer_run import LayerOutcome, run_layer_stage
from qualify_api.creative.image_pipeline.style_fallen import without_the_scene
from qualify_api.creative.image_pipeline.style_missed import missed_params
from qualify_api.creative.image_pipeline.style_run import (
    StyleSpend,
    draw_with_style,
    plan_style,
)
from qualify_api.creative.media import (
    _TASK_RUN,
    COMPOSE_MODEL,
    GALLERY_CONTEXT,
    JPEG,
    SEEDANCE,
    SEEDANCE_RATIOS,
    SEEDREAM,
    BasePhoto,
    MediaUsage,
    MediaWrite,
    _keep_made,
    _media_write_json,
    _MediaFailed,
    _MediaPending,
    _physical_scene_plan,
    _printed_words,
    _resumed_gallery_slides,
    _resumed_scene_key,
    _Saver,
)
from qualify_api.creative.pipeline import current_preparation
from qualify_api.creative.queue_dispatch import CheckpointError, GenerationDeferred

if TYPE_CHECKING:
    from qualify_api.creative.media import MediaProducer


def ad_image(
    producer: MediaProducer,
    tenant_id: UUID,
    draft_id: UUID,
    brief: ContentBrief,
    kit: BrandKit,
    copy: CopyPayload,
    budget: BudgetContext,
    usage: list[MediaUsage],
    save: _Saver,
    style: TextStyle,
    brand_refs: BrandReferencesSet,
    brand_logo_key: str | None = None,
    style_spend: StyleSpend | None = None,
) -> list[MediaWrite]:
    """The advertising image: Seedream generates the photograph with the operator's
    own product and/or background as references (one per carousel slide) — or from
    the described scene alone when they uploaded none (§ 2026-10-12) — and the
    words and the real logo are set on top locally — with the brand's style when the
    business has one (`style_run`; `brand_logo_key` is its logo, also when the brief asked for
    it inside the scene)."""
    media = brief.media
    mode = media.ad_mode or (
        AdImageMode.BOTH
        if media.product_keys and media.background_key
        else AdImageMode.BACKGROUND
        if media.background_key
        else AdImageMode.PRODUCT
        if media.product_keys
        else AdImageMode.SCENE
    )
    current = media.brand_application_version >= 2 or brand_refs.block_version >= 9
    plans = flyer_scene_plans(media, mode) if current else None
    if plans is not None and brief.format is ContentFormat.REELS_9_16 and len(plans) != 1:
        raise _MediaFailed(
            FailureReason.INVALID_PARAMETERS.value,
            "Este video admite una sola escena. Usa un carrusel para tus fotos.",
        )
    products = producer._products(brief) if mode.needs_product or current else []
    background = producer._read(media.background_key) if mode.needs_background else None
    ratio = brief.format.aspect_ratio
    brand = producer._brand_name(tenant_id, brief.brand_id)
    brand_images = producer._brand_reference_images(brand_refs)
    # one scene with every product, or — a carousel — one scene per product
    groups = (
        [[products[photo.global_index] for photo in plan.photos] for plan in plans]
        if plans is not None
        else [[p] for p in products[:9]]
        if media.carousel and products
        else [products]
    )
    scene_args: dict[str, Any] = {
        "tenant_id": tenant_id,
        "draft_id": draft_id,
        "brief": brief,
        "kit": kit,
        "brand": brand,
        "mode": mode,
        "groups": groups,
        "plans": plans,
        "background": background,
        "brand_images": brand_images,
        "brand_refs": brand_refs,
        "ratio": ratio,
        "budget": budget,
        "usage": usage,
        "save": save,
    }
    # «Diseño libre»: Claude designs the whole piece, before any photo is paid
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
        return [_free_image(brief, mode, free.slide, products)]
    notice = free.params if free else {}
    # m-25192166: the brand's style, decided before the photo is paid. NOT FOR REAL CLIENTS
    # until two paid tests pass: its texts on real pieces (`just eval-capa-estilo`) and the blind
    # test of their checker (`style_check`). QUALIFY_BRAND_STYLE is off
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
    )
    based = flyer_scenes(producer, **scene_args)
    styled = plan and draw_with_style(
        producer,
        plan,
        tenant_id=tenant_id,
        draft_id=draft_id,
        scene=based[0],
        regenerate=lambda: flyer_scenes(producer, **scene_args, only=0)[0],
        save=save,
        usage=usage,
        spend=spend,
    )
    if styled:
        based = [styled.scene, *based[1:]]
    if styled and styled.slide:
        image = _styled_image(brief, mode, plans, based[0], styled.slide, products, background)
        return [replace(image, params={**image.params, **notice})]
    # m-25017283: the text layer, between the base and the composition — only with
    # QUALIFY_IMAGE_LAYER=on (off: returns at once, nothing changes); a base with invented
    # text is made again once (the scene of the same index). NO router call may follow
    # this stage: a regeneration moves `run.step` (layer_run «Step numbers»)
    outcome = run_layer_stage(
        producer,
        tenant_id=tenant_id,
        draft_id=draft_id,
        revision=save.revision,
        brief=brief,
        copy=copy,
        brand=brand,
        scenes=dict(enumerate(based)),
        regenerate=lambda index: flyer_scenes(producer, **scene_args, only=index)[0],
        gallery=media.carousel,
        slide_count=len(based) + 1 if media.carousel else None,
        title_font=kit.typeface,  # the face the render draws titles with (heading, else body)
        # m-25040499: the price Pillow prints on the cover — required there, else none at all
        price_line=media.price_line,
        usage=usage,  # m-25042157: the layer calls are part of the piece's cost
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
    )
    based = [outcome.scenes[index] for index in range(len(based))]
    layers = outcome.layers
    scenes = [scene.image for scene in based]
    scene_prompts = [scene.prompt for scene in based]
    # m-25017279: slide N is drawn from scene N, so it carries scene N's stored base
    bases = [scene.stored for scene in based]
    # m-25040499: on, the slides with a layer are drawn by the compositor and stored (off:
    # {} — nothing called). No router call here: a rewrite is a Claude call, a render is not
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
        # only a Reel needs a still's bytes (it pushes in on the first); the rest are keys
        keep_images={0} if brief.format is ContentFormat.REELS_9_16 else (),
    )
    # a priced piece whose price no composed slide carries (the slide meant to carry it got no
    # layer) fails: the Pillow composer draws no price, and a priced piece is never priceless
    require_price_drawn(outcome, composed)
    slides = render_ad_slides(
        scenes=scenes,
        text=FlyerText(hook=copy.hook, cta=copy.cta, price=media.price_line),
        palette=kit.palette_rgb,
        logo=producer._logo(kit, media.brand_logo_key),
        carousel=media.carousel,
        size=brief.format.dimensions,
        style=style,
    )
    layers = {**layers, **{p: c.layer for p, c in composed.items()}}
    width, height = brief.format.dimensions
    model_id = usage[-1].model_id if usage else SEEDREAM
    if brief.format is ContentFormat.REELS_9_16:
        # § 2026-10-13: Instagram publishes only a video as a Reel — the composed
        # image (words and logo on it) gets a slow push-in; nothing is generated twice
        # m-25017278: the still pushed in was drawn from the first scene
        return [
            replace(
                producer._ad_reel(
                    composed[0].image or slides[0] if 0 in composed else slides[0],
                    brief=brief,
                    model_id=model_id,
                    params={
                        "ad_mode": mode.value,
                        "scene_prompt": media.scene_prompt,
                        "generation_prompts": scene_prompts,
                        "scene_reference_plans": [p.provenance() for p in plans] if plans else [],
                        "planned_output_count": len(plans) if plans else len(groups),
                        "generated_scenes": len(scenes),
                        "products": len(products),
                        "background": background is not None,
                        "printed": _printed_words(hook=copy.hook),
                        **(composed[0].params if 0 in composed else {}),
                    },
                    save=save,
                ),
                rendered_prompt=scene_prompts[0],
                base=bases[0],
                layer=layers.get(0),
            )
        ]
    first = composed.get(0)
    # what is on the image, the only one of a piece that was to have the brand's style
    printed = printed_texts(first.layer.spec, first.params) if first else [copy.hook]
    missed = missed_params(
        producer,
        tenant_id=tenant_id,
        brief=brief,
        plan=plan,
        styled=styled or None,
        spend=spend,
        printed=printed,
    )
    out: list[MediaWrite] = []
    for position, png in enumerate(slides):
        drawn = composed.get(position)
        key = drawn.key if drawn else save(f"slide-{position + 1}.jpg", to_meta_jpeg(png), JPEG)
        out.append(
            MediaWrite(
                position=position,
                media_type="image",
                media_url=key,
                object_key=key,
                width=width,
                height=height,
                aspect_ratio=brief.format.aspect_ratio,
                model_id=model_id,
                provider=SEEDREAM,
                content_type=JPEG,
                ai_generated=True,
                # slide N is drawn from scene N; a gallery's closing slide has no scene
                rendered_prompt=scene_prompts[position] if position < len(scene_prompts) else None,
                base=bases[position] if position < len(bases) else None,
                layer=layers.get(position),
                params={
                    "ad_mode": mode.value,
                    "scene_prompt": media.scene_prompt,
                    "generation_prompts": scene_prompts,
                    "scene_reference_plans": [p.provenance() for p in plans] if plans else [],
                    "planned_output_count": len(plans) if plans else len(groups),
                    "carousel": media.carousel,
                    "slides": len(slides),
                    "generated_scenes": len(scenes),
                    "products": len(products),
                    "background": background is not None,
                    "printed": _printed_words(
                        hook=copy.hook if position == 0 else "",
                        # a gallery's closing slide prints `cta or hook` centred
                        cta=(copy.cta or copy.hook)
                        if media.carousel and position == len(slides) - 1
                        else "",
                    ),
                    **_base_params(bases[position] if position < len(bases) else None),
                    **(drawn.params if drawn else {}),
                    **({**missed, **notice} if position == 0 else {}),
                },
            )
        )
    return out


def _free_image(
    brief: ContentBrief, mode: AdImageMode, slide: ComposedSlide, products: list[bytes]
) -> MediaWrite:
    """The advertising image designed freely (`free_run`): no image model made any of it."""
    width, height = brief.format.dimensions
    return MediaWrite(
        position=0,
        media_type="image",
        media_url=slide.key,
        object_key=slide.key,
        width=width,
        height=height,
        aspect_ratio=brief.format.aspect_ratio,
        model_id=COMPOSE_MODEL,
        provider="qualify",
        content_type=JPEG,
        ai_generated=False,
        layer=slide.layer,
        params={
            "ad_mode": mode.value,
            "scene_prompt": brief.media.scene_prompt,
            "carousel": False,
            "slides": 1,
            "products": len(products),
            **slide.params,
        },
    )


def _styled_image(
    brief: ContentBrief,
    mode: AdImageMode,
    plans: Any,
    scene: BaseScene,
    slide: ComposedSlide,
    products: list[bytes],
    background: bytes | None,
) -> MediaWrite:
    """The advertising image drawn with the brand's style (m-25192166)."""
    width, height = brief.format.dimensions
    return MediaWrite(
        position=0,
        media_type="image",
        media_url=slide.key,
        object_key=slide.key,
        width=width,
        height=height,
        aspect_ratio=brief.format.aspect_ratio,
        model_id=scene.stored.model_id if scene.stored else SEEDREAM,
        provider=SEEDREAM,
        content_type=JPEG,
        ai_generated=True,
        rendered_prompt=scene.prompt,
        base=scene.stored,
        layer=slide.layer,
        params={
            "ad_mode": mode.value,
            "scene_prompt": brief.media.scene_prompt,
            "generation_prompts": [scene.prompt],
            "scene_reference_plans": [p.provenance() for p in plans] if plans else [],
            "carousel": False,
            "slides": 1,
            "products": len(products),
            "background": background is not None,
            **_base_params(scene.stored),
            **slide.params,
        },
    )


def carousel(
    producer: MediaProducer,
    tenant_id: UUID,
    draft_id: UUID,
    brief: ContentBrief,
    kit: BrandKit,
    copy: CopyPayload,
    budget: BudgetContext,
    usage: list[MediaUsage],
    save: _Saver,
    style: TextStyle,
    brand_refs: BrandReferencesSet,
    kept_slides: Mapping[int, MediaWrite] | None = None,
) -> list[MediaWrite]:
    """The operator's slides in order, then the closing slide when asked for. Every
    slide is fitted to the format's exact size: Instagram crops a carousel to its
    first item, and a reused Reel or a Seedance 3:4 would otherwise be cut there.

    m-24820842 (live test 2026-11-03, draft 320257e3): `kept_slides` are generated
    or animated slides an earlier, failed attempt of this gallery already made and
    paid for (by position) — reused as they are, never asked of a vendor again. When
    a slide fails, the slides made so far ride on the exception (`_keep_made`) so
    the failed outcome still carries them."""
    kept = dict(kept_slides or {})
    # m-24820842 (draft 9968b10c, 2026-11-03): a run resuming this revision's vendor
    # task reuses the slides the earlier run finished before it (kept with the task)
    # and the Seedance slots they took — never asked of a vendor, nor saved, again
    run = _TASK_RUN.get() if current_preparation() is None else None
    resumed, resumed_slots = _resumed_gallery_slides(run)
    kept.update(resumed)
    slots_taken: dict[int, int] = {}
    media = brief.media
    current = media.brand_application_version >= 2 or brand_refs.block_version >= 9
    scene_plans = {p.output_index: p for p in carousel_scene_plans(media)} if current else {}
    size = brief.format.dimensions
    total = len(media.slides) + int(media.closing_slide)
    products = producer._products(brief)
    background = producer._read(media.background_key)
    logo = producer._logo(kit, media.brand_logo_key)
    brand = producer._brand_name(tenant_id, brief.brand_id)
    # every reused piece is resolved BEFORE the first paid call (PR #100 review): a
    # piece gone from slide 4 must not cost slides 1-3 first
    pieces = producer._existing_pieces(tenant_id, brief)
    # the same for every stock video: read up front, before anything is paid
    stock_videos = producer._stock_videos(brief)
    # CM-6: and every Galería medium — still live and this brand's — before any slide
    gallery = producer._gallery_media(tenant_id, brief)
    brand_images = producer._brand_reference_images(brand_refs)
    out: list[MediaWrite] = []
    #: m-25017283: each generated still slide — its base, how it was made, its place in `out`
    generated: dict[int, tuple[BaseScene, dict[str, Any], int]] = {}
    #: m-25042541: a priced gallery's kept stills (position → place in `out`), layered again
    #: with the new ones — else the price's slide could be one the layer never sees
    relayer: dict[int, int] = {}
    priced = bool(media.price_line) and layer_enabled(tenant_id=tenant_id)
    deferred = False
    scene_failure = None
    for position, slide in enumerate(media.slides):
        number = position + 1
        reused = kept.get(position)
        still_of_priced = (
            priced
            and reused is not None
            and reused.media_type == "image"
            and reused.params.get("source") == SlideSource.GENERATED.value
        )
        # a priced still whose base was not kept cannot be layered: it is made again
        if reused is not None and (not still_of_priced or reused.params.get("base_key")):
            if still_of_priced:
                relayer[position] = len(out)
            # made and paid by an earlier attempt of this gallery: never again
            out.append(reused)
            if run is not None:
                for _ in range(resumed_slots.get(position, 0)):
                    run.next_slot(SEEDANCE)
            slots_taken[position] = resumed_slots.get(position, 0)
            continue
        try:
            if slide.source is SlideSource.EXISTING:
                out.append(producer._existing_slide(brief, pieces[position], position, save))
                continue
            if slide.source is SlideSource.GALLERY:
                out.append(producer._gallery_slide(brief, slide, gallery[position], position, save))
                continue
            if slide.source is SlideSource.STOCK:
                out.append(
                    producer._stock_slide(
                        brief,
                        kit,
                        copy,
                        slide,
                        stock_videos[position],
                        position,
                        logo,
                        save,
                        style,
                    )
                )
                continue
            hook = copy.hook if slide.text is SlideText.HOOK else ""
            cta = copy.cta if slide.text is SlideText.CTA else ""
            product = products[slide.product_index] if slide.product_index is not None else None
            place = background if slide.use_background else None
            animated = slide.source is SlideSource.ANIMATED
            # a video's first frame is drawn at the ratio Seedance renders (it has no 4:5)
            ratio = SEEDANCE_RATIOS[brief.format] if animated else brief.format.aspect_ratio
            plan = scene_plans.get(position)
            base = (
                [
                    *(products[p.global_index] for p in plan.photos),
                    *([place] if place is not None else []),
                ]
                if plan is not None
                else [image for image in (product, place) if image is not None]
            )
            # m-24820842: brand references appended AFTER the existing references
            references = [*base, *(img.image for img in brand_images)]
            if plan is not None:
                background_index = plan.background_number
            elif place is not None and product is not None:
                background_index = 2
            elif place is not None:
                background_index = 1
            else:
                background_index = None
            resumed_scene = (
                _resumed_scene_key(run, position) if animated and run is not None else None
            )
            slide_args: dict[str, Any] = {
                "tenant_id": tenant_id,
                "draft_id": draft_id,
                "brief": brief,
                "kit": kit,
                "brand": brand,
                "slide": slide,
                "number": number,
                "total": total,
                "ratio": ratio,
                "has_product": product is not None,
                "has_background": place is not None,
                "plan": plan,
                "references": references,
                "background_index": background_index,
                "brand_refs": brand_refs,
                "hook": hook,
                "cta": cta,
                "animated": animated,
                "budget": budget,
                "usage": usage,
                "save": save,
            }
            based = None if resumed_scene else carousel_slide_scene(producer, **slide_args)
            scene = based.image if based is not None else producer._store.read(resumed_scene)
            still = render_carousel_slide(
                scene=scene,
                hook=hook,
                cta=cta,
                palette=kit.palette_rgb,
                logo=logo,
                size=size,
                style=style,
            )
            params: dict[str, Any] = {
                "slide": number,
                "slides": total,
                "source": slide.source.value,
                "text": slide.text.value,
                "printed": _printed_words(hook=hook, cta=cta),
                **_base_params(based.stored if based is not None else None),
                "scene_prompt": slide.scene_prompt,
                # m-24820842: provenance, and what «Crear las que faltan» compiles
                # the missing slides with (the gallery's own compiler, not today's)
                "prompt_compiler_version": brief.media.prompt_compiler_version,
                **(
                    {"reference_plan": _physical_scene_plan(plan, brand_refs.refs)}
                    if plan is not None
                    else {}
                ),
            }
            if not animated:
                key = save(f"slide-{number}.jpg", to_meta_jpeg(still), JPEG)
                out.append(
                    MediaWrite(
                        position=position,
                        media_type="image",
                        media_url=key,
                        object_key=key,
                        width=size[0],
                        height=size[1],
                        aspect_ratio=brief.format.aspect_ratio,
                        model_id=usage[-1].model_id,
                        provider=SEEDREAM,
                        content_type=JPEG,
                        ai_generated=True,
                        params=params,
                        # m-25017278: the Seedream prompt of this slide, as sent
                        rendered_prompt=based.prompt if based is not None else None,
                        base=based.stored if based is not None else None,
                    )
                )
                if based is not None:
                    generated[position] = (based, slide_args, len(out) - 1)
                continue
            overlay = (
                text_layer(
                    size=size,
                    hook=hook,
                    cta=cta,
                    palette=kit.palette_rgb,
                    logo=logo,
                    style=style,
                )
                if hook or cta or (current and logo is not None)
                else None
            )
            if run is not None and not resumed_scene:
                # what a resumed run needs to land this slide's video without paying
                # its scene, nor the slides before it, again (draft 9968b10c)
                scene_key = save(f"slide-{number}-scene.jpg", to_meta_jpeg(scene), JPEG)
                run.shared[GALLERY_CONTEXT] = {
                    "position": position,
                    "scene_key": scene_key,
                    "slides": [
                        _media_write_json(made, slots_taken.get(made.position, 0)) for made in out
                    ],
                }
            calls_before = run.calls.get(SEEDANCE, 0) if run is not None else 0
            try:
                out.append(
                    producer._animated_slide(
                        tenant_id=tenant_id,
                        draft_id=draft_id,
                        brief=brief,
                        scene=scene,
                        still=still,
                        kit=kit,
                        overlay=overlay,
                        seconds=slide.seconds,
                        reference_video_key=slide.reference_video_key,
                        audio=slide.audio,
                        position=position,
                        total=total,
                        params=params,
                        budget=budget,
                        usage=usage,
                        save=save,
                        brand_refs=brand_refs,
                    )
                )
            except GenerationDeferred:
                deferred = True
            except _MediaFailed as exc:
                exc.detail = f"Diapositiva {number}: {exc.detail}"
                scene_failure = scene_failure or exc
            finally:
                if run is not None:
                    slots_taken[position] = run.calls.get(SEEDANCE, 0) - calls_before
                    run.shared.pop(GALLERY_CONTEXT, None)
        except (GenerationDeferred, _MediaPending, CheckpointError):
            raise
        except Exception as exc:
            _keep_made(exc, number, out)
            raise
    if (generated or relayer) and not deferred and scene_failure is None:
        # m-25017283: only once every slide is made — a pending or failed slide means
        # another pass (or «Crear las que faltan»), and the layer is paid once, then.
        # NO router call may follow (the closing slide is drawn locally): a regeneration
        # moves `run.step` (layer_run «Step numbers», pinned by a test)
        try:
            for position, index in relayer.items():
                write = out[index]
                image = producer._store.read(str(write.params["base_key"]))
                scene = BaseScene(image, write.rendered_prompt or "", write.base)
                generated[position] = (scene, {}, index)  # no args: never made again
            _gallery_layers(
                producer,
                out=out,
                generated=generated,
                tenant_id=tenant_id,
                draft_id=draft_id,
                brief=brief,
                kit=kit,
                copy=copy,
                brand=brand,
                logo=logo,
                size=size,
                style=style,
                save=save,
                total=total,
                usage=usage,
            )
        except (GenerationDeferred, _MediaPending, CheckpointError):
            raise
        except Exception as exc:
            # m-25042541: a price or compose failure keeps the slides already paid
            _keep_made(exc, None, out)
            raise
    if media.closing_slide:
        closing = render_closing_slide(
            line=copy.cta or copy.hook,
            palette=kit.palette_rgb,
            logo=logo,
            size=size,
            style=style,
        )
        key = save(f"slide-{total}.jpg", to_meta_jpeg(closing), JPEG)
        out.append(
            MediaWrite(
                position=total - 1,
                media_type="image",
                media_url=key,
                object_key=key,
                width=size[0],
                height=size[1],
                aspect_ratio=brief.format.aspect_ratio,
                model_id=COMPOSE_MODEL,
                provider="qualify",
                content_type=JPEG,
                params={
                    "slide": total,
                    "slides": total,
                    "source": "closing",
                    "printed": _printed_words(cta=copy.cta or copy.hook),
                },
            )
        )
    if deferred:
        raise GenerationDeferred()
    if scene_failure is not None:
        _keep_made(scene_failure, None, out)
        raise scene_failure
    return out


def _base_params(base: BasePhoto | None) -> dict[str, Any]:
    """m-25017279: where a composed still's base photo is (its `piece_base_photos` row
    holds the rest), or that it could not be kept. It also travels with a slide kept for
    «Crear las que faltan»: `failed_attempt` restores its base, so the new version records
    it too."""
    if base is None:
        return {}
    if base.key is None:
        return {"base_missing": True}
    return {"base_key": base.key, "base_sha256": base.sha256}


def _gallery_layers(
    producer: MediaProducer,
    *,
    out: list[MediaWrite],
    generated: dict[int, tuple[BaseScene, dict[str, Any], int]],
    tenant_id: UUID,
    draft_id: UUID,
    brief: ContentBrief,
    kit: BrandKit,
    copy: CopyPayload,
    brand: str,
    logo: bytes | None,
    size: tuple[int, int],
    style: TextStyle,
    save: _Saver,
    total: int,
    usage: list[MediaUsage] | None = None,
) -> None:
    """m-25017283: ONE layer call for the gallery's generated still slides (ADR 49 §2.5),
    only with QUALIFY_IMAGE_LAYER=on. A slide whose base was made again once (invented text)
    is composed again over the new base; every slide with a layer carries it."""
    outcome = run_layer_stage(
        producer,
        tenant_id=tenant_id,
        draft_id=draft_id,
        revision=save.revision,
        brief=brief,
        copy=copy,
        brand=brand,
        scenes={position: made[0] for position, made in generated.items()},
        regenerate=lambda position: (
            carousel_slide_scene(producer, **args) if (args := generated[position][1]) else None
        ),
        gallery=True,
        slide_count=total,
        usage=usage,  # m-25042157: the layer calls are part of the piece's cost
        title_font=kit.typeface,  # the face the render draws titles with (heading, else body)
        price_line=brief.media.price_line,  # m-25042541: on one generated still (catalog §4)
    )
    composed = compose_slides(
        producer,
        outcome=outcome,
        tenant_id=tenant_id,
        draft_id=draft_id,
        revision=save.revision,
        kit=kit,
        brand_name=brand,
        logo_key=brief.media.brand_logo_key,
        save=save,
    )
    require_price_drawn(outcome, composed)  # B5: never a priced gallery without its price
    for position, (_based, args, index) in generated.items():
        write = out[index]
        drawn = composed.get(position)
        if drawn is not None:
            out[index] = _composed_write(write, drawn, outcome, position)
            continue
        if position in outcome.regenerated:
            fresh = outcome.scenes[position]
            still = render_carousel_slide(
                scene=fresh.image,
                hook=args["hook"],
                cta=args["cta"],
                palette=kit.palette_rgb,
                logo=logo,
                size=size,
                style=style,
            )
            key = save(f"slide-{args['number']}.jpg", to_meta_jpeg(still), JPEG)
            params = {k: v for k, v in write.params.items() if not k.startswith("base_")}
            write = replace(
                write,
                media_url=key,
                object_key=key,
                rendered_prompt=fresh.prompt,
                base=fresh.stored,
                params={**params, **_base_params(fresh.stored), "base_regenerated": True},
            )
        out[index] = replace(write, layer=outcome.layers.get(position))


def _composed_write(
    write: MediaWrite, drawn: ComposedSlide, outcome: LayerOutcome, position: int
) -> MediaWrite:
    """m-25040499: a gallery slide drawn by the compositor — over the regenerated base when
    there was one — replaces the Pillow still it was first stored as."""
    params = dict(write.params)
    fresh = None
    if position in outcome.regenerated:
        fresh = outcome.scenes[position]
        params = {k: v for k, v in params.items() if not k.startswith("base_")}
        params.update({**_base_params(fresh.stored), "base_regenerated": True})
    return replace(
        write,
        media_url=drawn.key,
        object_key=drawn.key,
        rendered_prompt=fresh.prompt if fresh is not None else write.rendered_prompt,
        base=fresh.stored if fresh is not None else write.base,
        params={**params, **drawn.params},
        layer=drawn.layer,
    )
