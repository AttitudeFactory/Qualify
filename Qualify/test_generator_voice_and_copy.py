"""The generator's three asks of 2026-10-06: a flag when the Brand Kit's Tu voz y tono is
still to configure (and the way there), the copy prompt printed to the console on
«¿Todo listo?» before Generar, and "Copiar guion" taking the shots too."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from . import brand_finish, creative_provider
from .creative_state import TONE_DEFAULT, CreativeState, generator_sections
from .creative_vm import RULES_HINT, KitFormVM, build_variant_vm, script_clipboard

_TENANT_ID = UUID("a0000000-0000-4000-8000-000000000001")
_BRAND_ID = UUID("b0000000-0000-4000-8000-000000000001")


# --------------------------------------------------------------------------------------
# Copiar guion: the script and its shots
# --------------------------------------------------------------------------------------


def test_copying_the_script_takes_its_shots_under_it() -> None:
    vm = build_variant_vm(
        variant_id="v1",
        ordinal=0,
        copy={
            "hook": "Mira esto",
            "caption": "Caption",
            "script": "Hola, hoy te muestro la smash.\n",
            "shots": [
                {"visual": "Plano de la plancha", "line": "Así se aplasta", "seconds": 4},
                {"visual": "Primer plano del queso", "line": "", "seconds": 3},
            ],
        },
        edited_copy=None,
        fidelity={"passed": True},
    )
    assert vm.script_clipboard == (
        "Hola, hoy te muestro la smash.\n"
        "\n"
        "Tomas:\n"
        "1 · 4 s — Plano de la plancha: «Así se aplasta»\n"
        "2 · 3 s — Primer plano del queso"
    )


def test_a_scripts_description_is_its_caption_and_cta_without_the_hook() -> None:
    vm = build_variant_vm(
        variant_id="v1",
        ordinal=0,
        copy={
            "hook": "Mira esto",
            "caption": "La smash llegó.",
            "cta": "Pide al DM",
            "hashtags": ["smash", "#burger"],
            "script": "Mira esto. La smash llegó.",
        },
        edited_copy=None,
        fidelity={"passed": True},
    )
    assert vm.description == "La smash llegó.\n\nPide al DM"
    assert vm.hashtags_text == "#smash #burger"


def test_the_script_result_shows_the_description_and_the_hashtags() -> None:
    from .content_generator import _script_result

    rendered = str(_script_result())
    assert (
        r"Descripci\u00f3n de la publicaci\u00f3n" in rendered and "description" in rendered
    )  # JS-escaped
    assert "Etiquetas" in rendered and "hashtags_text" in rendered
    assert r"Etiquetas copiadas" in rendered
    assert "Hashtags" not in rendered


def test_a_script_without_shots_copies_alone() -> None:
    assert script_clipboard("Solo el guion.", ()) == "Solo el guion."


def test_the_copy_button_puts_the_script_and_shots_on_the_clipboard() -> None:
    from .content_generator import _script_result

    rendered = str(_script_result())
    assert "script_clipboard" in rendered
    assert "Copiar guion y tomas" in rendered


# --------------------------------------------------------------------------------------
# The voice flag
# --------------------------------------------------------------------------------------


def _fake_kit_sources(
    monkeypatch: pytest.MonkeyPatch,
    *,
    saved: bool = False,
    tone: int = TONE_DEFAULT,
    clone: object | None = None,
) -> None:
    from qualify_api.creative import voice_clone

    details = SimpleNamespace(connect={"voice_configured": True} if saved else {})
    monkeypatch.setattr(
        brand_finish,
        "BrandKitStore",
        lambda: SimpleNamespace(load_details=lambda **_: details),
    )
    form = KitFormVM(tone_formal_casual=tone)
    monkeypatch.setattr(creative_provider, "load_kit_form", lambda *_: form)
    monkeypatch.setattr(
        voice_clone, "VoiceCloneService", lambda: SimpleNamespace(current=lambda **_: clone)
    )


@pytest.mark.parametrize(
    ("sources", "configured"),
    [
        ({}, False),
        ({"saved": True}, True),
        ({"tone": TONE_DEFAULT + 20}, True),
        ({"clone": object()}, True),
    ],
)
def test_voice_counts_as_configured_like_the_brand_kit_editor(
    monkeypatch: pytest.MonkeyPatch, sources: dict[str, Any], configured: bool
) -> None:
    _fake_kit_sources(monkeypatch, **sources)
    assert brand_finish.kit_voice_configured(_TENANT_ID, _BRAND_ID) is configured


async def test_a_failed_voice_check_never_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object) -> bool:
        raise RuntimeError("db down")

    monkeypatch.setattr(brand_finish, "kit_voice_configured", broken)
    assert await CreativeState._kit_voice_missing(_TENANT_ID, _BRAND_ID) is False
    monkeypatch.setattr(brand_finish, "kit_voice_configured", lambda *_: False)
    assert await CreativeState._kit_voice_missing(_TENANT_ID, _BRAND_ID) is True


def test_the_flag_shows_on_the_form_and_sends_to_the_brand_kit() -> None:
    from .content_generator import _voice_flag, generator_page

    assert "kit_voice_missing" in str(generator_page())
    flag = str(_voice_flag())
    assert "Preparar mi voz" in flag and "no tiene su voz" in flag
    from .brand_kit_editor import VOICE_SECTION
    from .catalog_vm import return_path_from_query

    redirect = str(CreativeState.configure_voice.fn(CreativeState()))
    assert f"/brand/kit?seccion={VOICE_SECTION}&volver=/create" in redirect
    assert return_path_from_query({"volver": "/create"}) == "/create"  # survives the check


# --------------------------------------------------------------------------------------
# The prompt in the console before Generar
# --------------------------------------------------------------------------------------


def test_generar_prints_the_prompt_it_sends() -> None:
    """§ 2026-10-08: no «¿Todo listo?» step any more — Generar itself prints the prompt
    (`preview_prompt`) right before the draft is created."""
    from .test_clip_avatar_track import _generar_order

    # the plain brief and the one with avatars (`submit_clip_blocks_brief`): the same order
    for with_avatar in (False, True):
        order = _generar_order(with_avatar=with_avatar)
        assert order == ["preview_prompt", "create"]


def test_the_preview_renders_the_brief_generar_would_send(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    class _Service:
        def preview_prompt(self, *, tenant_id: UUID, brand_id: UUID, brief: Any) -> bool:
            seen["brief"] = brief
            return True

    monkeypatch.setattr(creative_provider, "production_content_service", _Service)
    state = CreativeState()
    state.brief_kind = "creator_script"
    state.brief_topic = "  Smash doble  "
    state.brief_must_mention = "jueves, 2x1"
    form = state._generator_form()
    assert creative_provider.preview_brief_prompt(_TENANT_ID, _BRAND_ID, **form) is True
    assert seen["brief"] == creative_provider.build_brief(_BRAND_ID, **form)
    assert seen["brief"].topic == "Smash doble"
    assert seen["brief"].constraints.must_mention == ("jueves", "2x1")


# --------------------------------------------------------------------------------------
# § request 2026-10-06 (second round): videos take one option, «Revisar y aprobar» waits
# for the piece, the topic is a general context, imagen publicitaria leaves the picker
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "options"),
    [
        ("creator_script", 3),
        ("avatar_video", 1),
        ("animated_avatar_video", 1),
        ("template", 1),
        ("static_flyer", 1),
    ],
)
def test_only_the_creators_script_offers_options(kind: str, options: int) -> None:
    """§ 2026-10-08: options only for a real creator's script; one copy for the rest
    until the angles engine exists."""
    state = CreativeState()
    state.brief_kind = kind
    assert state._generator_form()["variants_requested"] == options


def test_review_waits_until_the_piece_is_done() -> None:
    from .content_generator import _generator_frame
    from .creative_vm import DraftVM

    state = CreativeState()
    assert state.gen_is_done is False  # nothing yet
    state.gen_draft = DraftVM(
        draft_id="d", status="drafting", status_label="", status_tone="", is_drafting=True
    )
    assert state.gen_is_done is False
    state.gen_draft = DraftVM(draft_id="d", status="generated", status_label="", status_tone="")
    assert state.gen_is_done is True
    state.gen_draft_id = "d"
    state.generator_view = "result"
    assert not state.create_primary_disabled
    state.gen_draft = None
    assert state.create_primary_disabled
    assert "Disponible cuando termine de crearse" in state.create_reason
    rendered = str(_generator_frame())
    assert "create_primary_disabled" in rendered and "create_reason" in rendered


def test_the_picker_offers_its_categories_with_the_ad_image_back() -> None:
    """Imagen publicitaria left on 2026-10-06 and came back on 2026-10-07, generated by
    Seedream; Carrusel joined on 2026-10-09. § request 2026-10-14: the panel names them
    Guion · Clip · Carrusel · Flyer · Plantilla · Ad (the template's Reel, out of Video),
    under «Descubrir reels»; Borradores keeps the kind's own name."""
    from .content_generator import _kind_picker
    from .creative_vm import CATEGORY_OPTIONS, KIND_LABELS, VIDEO_TYPE_OPTIONS

    assert [(key, title) for key, title, *_ in CATEGORY_OPTIONS] == [
        ("script", "Guion para grabar"),
        ("video", "Avatar"),
        ("clip", "Clip"),
        ("carousel", "Carrusel"),
        ("image", "Imagen"),
        ("template", "Plantilla"),
    ]  # «Ad» left the panel on 2026-10-14
    assert [(key, title) for key, title, *_ in VIDEO_TYPE_OPTIONS] == [
        ("avatar_video", "Avatar humano"),
        ("animated_avatar_video", "Avatar animado"),
    ]
    rendered = str(_kind_picker())
    assert (
        "Descubrir ideas de videos" in rendered and "Imagen" in rendered and '"Ad"' not in rendered
    )
    assert KIND_LABELS["static_flyer"] == "Imagen publicitaria"
    state = CreativeState()
    assert (state.gen_category, state.brief_kind) == ("script", "creator_script")
    state.choose_category("image")
    assert (state.gen_category, state.brief_kind) == ("image", "static_flyer")
    assert state.gen_kind_label == "Imagen publicitaria"
    # § 2026-10-20: the scene is the ad image's context, asked in «Contexto»
    assert generator_sections(state.brief_kind) == ["topic", "channel", "details"]


def test_the_options_live_in_a_side_panel_and_the_centre_names_the_choice() -> None:
    """§ request 2026-10-14: the kinds are a side panel; the centre heads with the
    chosen one (for Clip, its type) and no longer repeats the picker."""
    from .content_generator import _kind_header, _options_panel, generator_page
    from .creative_vm import CATEGORY_OPTIONS, VIDEO_TYPE_OPTIONS

    def shown(text: str, rendered: str) -> bool:  # the render escapes non-ASCII
        return text in rendered or json.dumps(text)[1:-1] in rendered

    panel = str(_options_panel())
    assert "q-cr-options" in panel and shown("¿Qué creamos?", panel)
    assert "Tipo de contenido" in panel and "open_discover" in panel
    header = str(_kind_header())
    for _key, title, blurb, _icon in (*CATEGORY_OPTIONS, *VIDEO_TYPE_OPTIONS):
        assert shown(title, header) and shown(blurb, header)
    page = str(generator_page())
    assert "q-cr-layout" in page
    assert page.count("Tipo de contenido") == 1  # the picker is only in the panel


def test_each_option_is_a_sequence_of_views() -> None:
    """CREAR-2 (m-24848530): every option is four short steps — ① Qué mostrar ② Qué
    decir ③ Cómo la quieres ④ Revisa y crea. What a kind cannot do without is in step
    1; «Datos clave» is in step 2 and «Campaña» in step 3, each behind its step's «Más
    opciones» (UX review: the price or a promotion are what the piece says)."""
    from .creative_state import generator_steps, generator_views

    assert generator_views("video", "avatar_video") == [
        "avatar_type",
        "presenter",
        "details",
        "topic",
        "rules",
        "channel",
        "campaign",
        "summary",
    ]
    assert generator_steps("video", "avatar_video") == [
        ("show", ["avatar_type", "presenter", "details"]),
        ("say", ["topic", "rules"]),
        ("how", ["channel", "campaign"]),
        ("review", ["summary"]),
    ]
    # no «Presentador» for the animated avatar: its character is in «Tipo de avatar»
    assert "presenter" not in generator_views("video", "animated_avatar_video")
    # the ad's photos, the template's photos and the gallery's slides are in step 1
    assert generator_steps("image", "static_flyer")[0] == ("show", ["details"])
    assert generator_steps("template", "template")[0] == ("show", ["details"])
    assert generator_steps("carousel", "carousel")[0] == ("show", ["details"])
    # Clip and Ad take their references in step 1
    assert generator_steps("clip", "clip")[0] == ("show", ["reference"])
    # the creator's script shows nothing of its own: «Paso N de 3», never an empty step
    assert [step for step, _ in generator_steps("script", "creator_script")] == [
        "say",
        "how",
        "review",
    ]
    for category, kind in (
        ("video", "avatar_video"),
        ("image", "static_flyer"),
        ("clip", "clip"),
        ("carousel", "carousel"),
        ("template", "template"),
    ):
        steps = generator_steps(category, kind)
        assert [step for step, _ in steps] == ["show", "say", "how", "review"]
        # nothing optional in step 1, nothing a kind needs behind «Más opciones»
        assert not {"rules", "campaign"} & set(steps[0][1])
    state = CreativeState()
    state.choose_category("video")
    assert state.gen_view == "avatar_type" and state.gen_is_first_view
    assert state.gen_step_count == "Paso 1 de 4"
    state.next_view()
    assert state.gen_step_key == "say" and state.gen_step_count == "Paso 2 de 4"
    state.brief_topic = "Mi local"  # m-25434925: the step bar stops without it
    state.go_to_view("99")  # clamped to the last step
    assert state.gen_step_key == "review" and state.gen_is_last_view
    state.next_view()
    assert state.gen_step_key == "review"
    state.prev_view()
    assert state.gen_step_key == "how"
    assert state.gen_step_views == ["channel", "campaign"]
    steps = state.gen_view_steps
    assert [step["label"] for step in steps] == [
        "Qué mostrar",
        "Qué decir",
        "Cómo la quieres",
        "Revisa y crea",
    ]
    assert steps[0]["done"] == "true" and steps[2]["current"] == "true"
    # another option starts on its own first step
    state.choose_category("carousel")
    assert state.gen_step == 0 and state.gen_view == "details"
    # «Descubrir reels» is a mode of its own; picking an option goes back to creating
    state.open_discover()
    assert state.gen_mode == "discover"
    state.choose_category("carousel")
    assert state.gen_mode == "create"


def test_video_opens_on_its_first_type_and_each_type_is_its_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_VIDEO_ENGINE", "omnihuman")
    state = CreativeState()
    assert state.choose_category("video") is not None  # an avatar loads its voices
    assert (state.brief_kind, state.video_type) == ("avatar_video", "avatar_video")
    state.voice_options = [{"id": "vo", "name": "Elena"}]
    state.choose_video_type("animated_avatar_video")
    assert state.brief_kind == "animated_avatar_video"
    assert state.gen_kind_label == "Avatar animado"
    # choosing Clip again keeps the type already picked
    state.choose_category("video")
    assert state.video_type == "animated_avatar_video"
    # «Ad» (§ 2026-10-14) is the template's video, an option of its own
    assert state.choose_video_type("ad_video") is None
    state.choose_category("ad")
    assert (state.brief_kind, state.video_type) == ("template", "ad_video")
    assert state.gen_kind_label == "Video publicitario"
    # § 2026-10-13: in every placement — Reel first, the Story and the feed posts too
    assert [value for value, _ in state.format_options] == [
        "reels_9_16",
        "story_9_16",
        "feed_4_5",
        "feed_1_1",
    ]


def test_con_plantilla_is_one_image_for_the_feed_or_the_story() -> None:
    state = CreativeState()
    state.choose_category("template")
    assert (state.brief_kind, state.video_type) == ("template", "")
    assert state.gen_kind_label == "Con plantilla"
    # § 2026-10-13: the square post joins; never a Reel, which is a video
    assert [value for value, _ in state.format_options] == ["feed_4_5", "feed_1_1", "story_9_16"]
    assert state.effective_format == "feed_4_5"
    state.choose_category("script")
    assert (state.gen_category, state.brief_kind) == ("script", "creator_script")


def test_a_template_reel_draft_is_named_video_publicitario() -> None:
    from .creative_vm import MediaVM, build_draft_vm

    def draft(media: tuple[MediaVM, ...]) -> str:
        return build_draft_vm(
            draft_id="d",
            status="generated",
            failure_reason=None,
            variants=(),
            image_url=None,
            total_cost_usd=None,
            voice_profile_version=None,
            model_ids=(),
            requires_ai_disclosure=False,
            created_label="",
            kind="template",
            media=media,
        ).kind_label

    reel = MediaVM(key="k/reel.mp4", media_type="video", position=0, label="Reel 9:16")
    feed = MediaVM(key="k/feed.jpg", media_type="image", position=0, label="Feed 4:5")
    assert draft((reel,)) == "Video publicitario"
    assert draft((feed,)) == "Con plantilla"


def test_the_topic_is_asked_as_a_general_context() -> None:
    from .content_generator import _section_topic

    rendered = str(_section_topic())
    assert "Tema o producto" not in rendered
    assert "quieres en el video?" in rendered and "Un contexto general" in rendered


def _remotion_option(**kw: Any):
    from .creative_vm import RecipeOptionVM

    base: dict[str, Any] = {
        "key": "remotion",
        "engine_label": "Remotion",
        "engine_tone": "accent",
        "label": "Promo de producto",
        "template_id": "promo_producto",
        "template_version": 1,
        "cost_label": "USD 0.00",
        "eta_label": "",
        "outputs_label": "",
        "suggested": True,
        "available": True,
        "reason": "",
        "selectable": True,
        "rule": 2,
    }
    base.update(kw)
    return RecipeOptionVM(**base)


@pytest.mark.parametrize(
    ("option", "fmt", "problem"),
    [
        ({}, "feed_4_5", ""),
        ({}, "reels_9_16", ""),
        (
            {"available": False, "reason": "la plantilla «Promo de producto» necesita 2 fotos"},
            "feed_4_5",
            "necesita 2 fotos",
        ),
    ],
)
def test_review_says_why_a_template_cannot_be_made(
    monkeypatch: pytest.MonkeyPatch, option: dict[str, Any], fmt: str, problem: str
) -> None:
    """«¿Cómo la hacemos?» used to say it; since it left, «¿Todo listo?» does — with the
    real published template (`promo_producto`, which renders reel, feed and story)."""
    monkeypatch.setattr(
        creative_provider, "recipe_options", lambda *_a, **_k: (_remotion_option(**option),)
    )
    found = creative_provider.template_blocker(
        _TENANT_ID,
        _BRAND_ID,
        content_type="product",
        product_ref="",
        product_keys=["uploads/t/a.jpg"],
        source_media_key="",
        content_format=fmt,
    )
    assert (problem in found) if problem else found == ""


def test_generar_checks_the_template_before_creating_anything() -> None:
    """§ 2026-10-08: the template check moved from «¿Todo listo?» into Generar, before
    the draft exists — with what the piece really has."""
    from .test_clip_avatar_track import _generar_blocked_by_template

    # a template the router cannot make stops Generar before anything is created (the
    # avatars' path is a Clip's, never a template's: the check is the same call before both)
    assert _generar_blocked_by_template() == []

    state = CreativeState()
    state.choose_category("template")
    state.brief_topic = "Promo"
    state.media_product_keys = ["uploads/t/a.jpg"]
    form = state._template_form()
    assert form["product_keys"] == ["uploads/t/a.jpg"]
    assert form["content_format"] == state.effective_format


def test_a_template_still_is_published_as_what_it_is() -> None:
    from qualify_creative.enums import ContentFormat, ContentKind, PostCategory, default_category

    assert default_category(ContentKind.TEMPLATE, ContentFormat.FEED_4_5) is PostCategory.GALERIA
    assert default_category(ContentKind.TEMPLATE, ContentFormat.STORY_9_16) is PostCategory.STORY
    assert default_category(ContentKind.TEMPLATE, ContentFormat.REELS_9_16) is PostCategory.REEL


# --------------------------------------------------------------------------------------
# «Del Brand Kit»: the images already saved there, used as the piece's media
# --------------------------------------------------------------------------------------


def test_the_brand_kits_images_are_offered_but_never_its_fonts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative import brand_kit_store as store_module
    from qualify_api.creative.brand_kit_store import BrandAsset

    prefix = f"t/{_TENANT_ID}/brand/{_BRAND_ID}"
    assets = [
        BrandAsset(kind="logo", slot="", object_key=f"{prefix}/logo.png", content_type="image/png"),
        BrandAsset(kind="logo_version", slot="isologo", object_key=f"{prefix}/iso.jpg"),
        BrandAsset(
            kind="extra",
            slot="1",
            object_key=f"{prefix}/bolsa.webp",
            label="Bolsa",
            context="En  la bolsa de delivery,\n siempre visible",
        ),
        BrandAsset(kind="extra", slot="2", object_key=f"{prefix}/manual.pdf", label="Manual"),
        BrandAsset(kind="font", slot="heading", object_key=f"{prefix}/f.woff2"),
    ]
    monkeypatch.setattr(
        store_module, "BrandKitStore", lambda: SimpleNamespace(list_assets=lambda **_: assets)
    )
    monkeypatch.setattr(creative_provider, "issue_view_path", lambda *_a, **_k: "/r2media/tok")
    rows = creative_provider.brand_media(_TENANT_ID, _BRAND_ID)
    assert [(r["label"], r["key"].rsplit("/", 1)[-1]) for r in rows] == [
        ("Logo", "logo.png"),
        ("Isologo", "iso.jpg"),
        ("Bolsa", "bolsa.webp"),
    ]
    assert {r["view"] for r in rows} == {"/r2media/tok"}
    assert [r["kind"] for r in rows] == ["logo", "logo", "element"]
    assert rows[2]["usage"] == "En la bolsa de delivery, siempre visible"


@pytest.mark.parametrize(
    ("logos", "only_svg"), [(("svg",), True), (("svg", "png"), False), ((), False)]
)
def test_a_brand_whose_logos_are_all_svg_is_told_apart(
    monkeypatch: pytest.MonkeyPatch, logos: tuple[str, ...], only_svg: bool
) -> None:
    from qualify_api.creative import brand_kit_store as store_module
    from qualify_api.creative.brand_kit_store import BrandAsset

    assets = [BrandAsset(kind="logo", slot="", object_key=f"t/logo.{ext}") for ext in logos]
    assets.append(BrandAsset(kind="extra", slot="1", object_key="t/bolsa.webp"))  # not a logo
    monkeypatch.setattr(
        store_module, "BrandKitStore", lambda: SimpleNamespace(list_assets=lambda **_: assets)
    )
    assert creative_provider.only_svg_logos(_TENANT_ID, _BRAND_ID) is only_svg


def _state_with_brand_media() -> CreativeState:
    state = CreativeState()
    prefix = f"t/{_TENANT_ID}/brand"
    state.brand_media_items = [
        {"key": f"{prefix}/logo.png", "label": "Logo", "view": "/r2media/a", "kind": "logo"},
        {"key": f"{prefix}/iso.png", "label": "Isologo", "view": "/r2media/i", "kind": "logo"},
        {
            "key": f"{prefix}/bolsa.png",
            "label": "Bolsa",
            "view": "/r2media/b",
            "kind": "element",
            "usage": "En la bolsa de delivery",
        },
    ]
    return state


def test_brand_resources_are_a_section_of_their_own() -> None:
    """Brand resources remain separate from products while allowing multiple logos."""
    state = _state_with_brand_media()
    logo, iso, bag = (item["key"] for item in state.brand_media_items)
    state.toggle_brand_logo(logo)
    state.toggle_brand_logo(iso)
    state.toggle_brand_element(bag)
    assert (state.brand_logo_key, state.brand_logo_reference_keys, state.brand_element_keys) == (
        logo,
        [iso],
        [bag],
    )
    # never mixed with the background or the products
    assert state.media_product_keys == [] and state.media_background_key == ""
    # a logo is not an element, and an element is not a logo
    state.toggle_brand_element(logo)
    state.toggle_brand_logo(bag)
    assert (state.brand_logo_key, state.brand_logo_reference_keys, state.brand_element_keys) == (
        logo,
        [iso],
        [bag],
    )
    assert [c["chosen"] for c in state.brand_logo_choices] == ["1", "1"]
    assert [c["chosen"] for c in state.brand_element_choices] == ["1"]
    state.brief_kind = "avatar_video"
    media = state._media_inputs()
    assert (
        media["brand_logo_key"],
        media["brand_logo_reference_keys"],
        media["brand_element_keys"],
    ) == (logo, [iso], [bag])
    # a second click takes each one out again
    state.toggle_brand_logo(iso)
    state.toggle_brand_logo(logo)
    state.toggle_brand_element(bag)
    assert state._media_inputs()["brand_logo_key"] is None
    assert state._media_inputs()["brand_element_keys"] == []


def _state_with_three_logos() -> CreativeState:
    state = _state_with_brand_media()
    state.brief_kind = "static_flyer"
    third = {
        **state.brand_media_items[1],
        "key": state.brand_media_items[1]["key"].replace("iso.png", "logotipo.png"),
        "label": "Logotipo",
        "usage": "En el letrero del local",
    }
    state.brand_media_items = [*state.brand_media_items[:2], third, state.brand_media_items[2]]
    return state


@pytest.mark.parametrize(
    "kind", ["static_flyer", "carousel", "clip", "avatar_video", "animated_avatar_video"]
)
def test_three_logo_variants_without_extras_reach_every_generated_kind(kind: str) -> None:
    from qualify_creative.schemas import MediaInputs

    state = _state_with_three_logos()
    state.brief_kind = kind
    logos = [item["key"] for item in state.brand_media_items[:3]]
    for key in logos:
        state.toggle_brand_logo(key)
    assert state.brand_logo_key == logos[0]
    assert state.brand_logo_in_scene is True
    assert state.brand_logo_reference_keys == logos[1:]
    assert [row["chosen"] for row in state.brand_logo_choices] == ["1", "1", "1"]
    assert [row["logo_role"] for row in state.brand_logo_choices] == [
        "Logo preferido",
        "Variante disponible",
        "Variante disponible",
    ]
    media = MediaInputs.model_validate(json.loads(json.dumps(state._media_inputs())))
    assert media.brand_logo_key == logos[0]
    assert media.brand_logo_reference_keys == tuple(logos[1:])
    assert media.brand_element_keys == ()
    assert state.media_product_keys == [] and state.media_background_key == ""
    if kind == "clip":
        assert state.clip_has_references is True


def test_removing_a_primary_logo_keeps_the_remaining_logos_inside_the_scene() -> None:
    state = _state_with_three_logos()
    logos = [item["key"] for item in state.brand_media_items[:3]]
    for key in logos:
        state.toggle_brand_logo(key)
    state.toggle_brand_logo(logos[0])
    assert state.brand_logo_key == logos[1]
    assert state.brand_logo_in_scene is True
    assert state.brand_logo_reference_keys == [logos[2]]
    assert [row["logo_role"] for row in state.brand_logo_choices] == [
        "",
        "Logo preferido",
        "Variante disponible",
    ]
    state.toggle_brand_logo(logos[2])
    assert state.brand_logo_reference_keys == []
    state.toggle_brand_logo(logos[1])
    state.toggle_brand_logo(logos[0])
    assert state.brand_logo_key == logos[0] and state.brand_logo_in_scene is True


def test_secondary_logos_and_elements_share_the_six_resource_limit() -> None:
    state = _state_with_three_logos()
    logos = [item["key"] for item in state.brand_media_items[:3]]
    extras = [
        {**state.brand_media_items[3], "key": f"t/{_TENANT_ID}/brand/extra-{i}.png"}
        for i in range(7)
    ]
    state.brand_media_items = [*state.brand_media_items[:3], *extras]
    state.toggle_brand_logo(logos[0])
    state.toggle_brand_logo(logos[1])
    for extra in extras[:5]:
        state.toggle_brand_element(extra["key"])
    assert state.brand_additional_resource_count == 6
    state.toggle_brand_logo(logos[2])
    assert state.brand_logo_reference_keys == [logos[1]]
    assert "6 imágenes de tu marca, que es el máximo" in state.brand_resources_notice
    state.toggle_brand_element(extras[5]["key"])
    assert len(state.brand_element_keys) == 5
    assert "Quita una" in state.brand_resources_notice
    state.toggle_brand_element(extras[0]["key"])
    state.toggle_brand_logo(logos[2])
    assert state.brand_logo_reference_keys == logos[1:]
    assert state.brand_additional_resource_count == 6


def test_legacy_signature_state_cannot_force_placement_in_a_new_request() -> None:
    state = _state_with_three_logos()
    rows = list(state.brand_media_items)
    state.toggle_brand_logo(rows[0]["key"])
    assert state.brand_logo_usage == "scene"
    state.set_brand_logo_usage("signature")
    state.toggle_brand_logo(rows[1]["key"])
    state._set_brand_media(rows)
    assert state.brand_logo_usage == "signature"
    assert [row["logo_role"] for row in state.brand_logo_choices] == [
        "Logo preferido",
        "Variante disponible",
        "",
    ]
    assert state._media_inputs()["brand_logo_in_scene"] is True
    state.toggle_brand_logo(rows[0]["key"])
    assert state.brand_logo_key == rows[1]["key"]
    assert state.brand_logo_usage == "scene"
    state.toggle_brand_logo(rows[1]["key"])
    state.toggle_brand_logo(rows[0]["key"])
    assert state.brand_logo_usage == "scene"


def test_reset_without_a_logo_keeps_latent_integrated_mode_and_never_selects_a_reference() -> None:
    state = _state_with_brand_media()
    state.brief_kind = "clip"
    assert state.brand_logo_in_scene is True
    assert state._media_inputs()["brand_logo_in_scene"] is True
    assert state._media_inputs()["brand_logo_key"] is None
    state.toggle_brand_logo(state.brand_media_items[0]["key"])
    state.set_brand_logo_usage("signature")
    state._reset_media_inputs()
    assert state.brand_logo_in_scene is True
    assert state._media_inputs()["brand_logo_in_scene"] is True
    assert state._media_inputs()["brand_logo_key"] is None
    state.toggle_brand_logo(state.brand_media_items[0]["key"])
    assert state._media_inputs()["brand_logo_in_scene"] is True


@pytest.mark.parametrize(
    "kind",
    ["static_flyer", "carousel", "clip", "avatar_video", "animated_avatar_video", "template"],
)
def test_no_logo_and_removing_an_explicit_signature_never_request_an_implicit_firma(
    kind: str,
) -> None:
    from qualify_creative.schemas import MediaInputs

    state = _state_with_brand_media()
    state.brief_kind = kind
    logo = state.brand_media_items[0]["key"]
    media = MediaInputs.model_validate(state._media_inputs())
    assert media.brand_logo_key is None and media.brand_logo_in_scene is True
    assert media.brand_logo_reference_keys == ()
    state.set_brand_logo_usage("signature")  # no selected logo: there is no firma choice
    assert state._media_inputs()["brand_logo_in_scene"] is True
    state.toggle_brand_logo(logo)
    state.set_brand_logo_usage("signature")
    assert state._media_inputs()["brand_logo_in_scene"] is True
    state.toggle_brand_logo(logo)
    media = MediaInputs.model_validate(state._media_inputs())
    assert media.brand_logo_key is None and media.brand_logo_in_scene is True
    assert state.brand_logo_usage == "scene"


def test_refresh_prunes_deleted_logo_variants_and_promotes_a_remaining_scene_logo() -> None:
    state = _state_with_three_logos()
    rows = list(state.brand_media_items)
    for item in rows[:3]:
        state.toggle_brand_logo(item["key"])
    state.brief_topic = "Mi publicación"
    state._set_brand_media([rows[2], rows[3]])
    assert state.brand_logo_key == rows[2]["key"]
    assert state.brand_logo_reference_keys == []
    assert state.brand_logo_in_scene is True
    assert "Cambiaron algunas imágenes de tu marca" in state.brand_resources_notice
    assert state.brief_topic == "Mi publicación"


def test_additional_logos_keep_their_own_name_and_note() -> None:
    state = _state_with_three_logos()
    state.brand_media_items[1]["usage"] = "Sobre fondo oscuro"
    for item in state.brand_media_items[:3]:
        state.toggle_brand_logo(item["key"])
    state.toggle_brand_element(state.brand_media_items[3]["key"])
    assert [(row["label"], row["usage"]) for row in state.brand_scene_resource_choices] == [
        ("Isologo", "Sobre fondo oscuro"),
        ("Logotipo", "En el letrero del local"),
        ("Bolsa", "En la bolsa de delivery"),
    ]


def test_template_placement_is_automatic_and_removes_extra_resources() -> None:
    state = _state_with_three_logos()
    logos = [item["key"] for item in state.brand_media_items[:3]]
    for key in logos:
        state.toggle_brand_logo(key)
    state.toggle_brand_element(state.brand_media_items[3]["key"])
    state.set_brand_logo_usage("scene")
    state._set_kind("template")
    assert state.brand_logo_key == logos[0]
    assert state.brand_logo_in_scene is True
    assert state.brand_logo_reference_keys == [] and state.brand_element_keys == []
    assert "plantillas usan un solo logo" in state.brand_resources_notice
    assert "Como firma" not in state._details_problem()
    assert state._media_inputs()["brand_logo_in_scene"] is True
    state.set_brand_logo_usage("signature")
    assert state.brand_logo_in_scene is False
    assert "Como firma" not in state._details_problem()
    assert state._media_inputs()["brand_logo_in_scene"] is True
    state.toggle_brand_logo(logos[1])
    assert state.brand_logo_key == logos[1] and state.brand_logo_reference_keys == []
    assert state.brand_logo_in_scene is True
    state.toggle_brand_element(state.brand_media_items[3]["key"])
    assert state.brand_element_keys == []
    assert "elige una imagen o un video" in state.brand_resources_notice
    assert state._media_inputs()["brand_logo_reference_keys"] == []
    assert state._media_inputs()["brand_element_keys"] == []


def test_secondary_logos_do_not_leak_to_script_or_survive_form_reset() -> None:
    state = _state_with_three_logos()
    for item in state.brand_media_items[:3]:
        state.toggle_brand_logo(item["key"])
    state.brief_kind = "creator_script"
    assert state._media_inputs()["brand_logo_reference_keys"] == []
    state._reset_media_inputs()
    assert state.brand_logo_reference_keys == []


def test_a_brand_image_can_still_be_the_animated_character() -> None:
    state = _state_with_brand_media()
    logo = state.brand_media_items[0]["key"]
    state.use_brand_avatar_image(logo)
    assert (state.avatar_image_key, state.avatar_image_name) == (logo, "Logo")
    assert state.brand_media_choices[0]["avatar"] == "1"
    state.use_brand_avatar_image(logo)
    assert state.avatar_image_key == ""


@pytest.mark.parametrize(
    "kind", ["static_flyer", "carousel", "clip", "avatar_video", "animated_avatar_video"]
)
def test_the_selected_logo_role_and_resources_reach_every_generated_kind(kind: str) -> None:
    state = _state_with_brand_media()
    state.brief_kind = kind
    logo, _, element = (item["key"] for item in state.brand_media_items)
    state.toggle_brand_logo(logo)
    state.toggle_brand_element(element)
    assert state.brand_logo_usage == "scene"
    assert state._media_inputs()["brand_logo_in_scene"] is True

    state.set_brand_logo_usage("scene")
    media = state._media_inputs()
    assert media["brand_logo_key"] == logo
    assert media["brand_logo_in_scene"] is True
    assert media["brand_element_keys"] == [element]
    assert state.media_product_keys == [] and state.media_background_key == ""

    state.set_brand_logo_usage("signature")
    assert state._media_inputs()["brand_logo_in_scene"] is True
    assert state._media_inputs()["brand_element_keys"] == [element]


def test_logo_scene_mode_needs_a_logo_and_new_selections_default_to_scene() -> None:
    state = _state_with_brand_media()
    state.brief_kind = "static_flyer"
    state.set_brand_logo_usage("scene")
    assert state.brand_logo_in_scene is True
    logo = state.brand_media_items[0]["key"]
    state.toggle_brand_logo(logo)
    state.set_brand_logo_usage("scene")
    state.set_brand_logo_usage("other")
    assert state.brand_logo_in_scene is True
    state.toggle_brand_logo(logo)
    assert state.brand_logo_in_scene is True
    assert state._media_inputs()["brand_logo_in_scene"] is True
    assert state._media_inputs()["brand_logo_key"] is None


def test_script_omits_logo_and_template_does_not_require_a_placement_choice() -> None:
    state = _state_with_brand_media()
    state.brief_kind = "static_flyer"
    logo = state.brand_media_items[0]["key"]
    state.toggle_brand_logo(logo)
    state.set_brand_logo_usage("scene")
    state.brief_kind = "creator_script"
    assert state._media_inputs()["brand_logo_key"] is None
    assert state._media_inputs()["brand_logo_in_scene"] is True
    state.set_brand_logo_usage("scene")
    assert state.brand_logo_in_scene is True
    state.brief_kind = "template"
    state.set_brand_logo_usage("scene")
    assert state.brand_logo_in_scene is True
    assert "Como firma" not in state._details_problem()
    state.set_brand_logo_usage("signature")
    assert state._media_inputs()["brand_logo_in_scene"] is True


def test_refreshing_brand_resources_removes_deleted_and_replaced_selections() -> None:
    state = _state_with_brand_media()
    state.brief_kind = "clip"
    logo, iso, element = (item["key"] for item in state.brand_media_items)
    state.toggle_brand_logo(logo)
    state.toggle_brand_element(element)
    state.set_brand_logo_usage("scene")
    current_logo = {**state.brand_media_items[0], "key": f"{logo}.updated"}
    state._set_brand_media([current_logo, state.brand_media_items[1]])
    assert [item["key"] for item in state.brand_logo_choices] == [current_logo["key"], iso]
    assert state.brand_logo_key == ""
    assert state.brand_logo_in_scene is True
    assert state.brand_element_keys == []
    assert state._media_inputs()["brand_element_keys"] == []
    state.toggle_brand_logo(current_logo["key"])
    assert state._media_inputs()["brand_logo_key"] == current_logo["key"]


@pytest.mark.parametrize("removed_kind", ["logo", "element"])
def test_refresh_notifies_only_about_affected_selections_and_keeps_other_inputs(
    removed_kind: str,
) -> None:
    state = _state_with_brand_media()
    state.brief_kind = "clip"
    state.brief_topic = "Mi idea de video"
    state.clip_duration = "10"
    logo, _, element = (item["key"] for item in state.brand_media_items)
    state.toggle_brand_logo(logo)
    state.toggle_brand_element(element)
    removed_key = logo if removed_kind == "logo" else element
    state._set_brand_media([item for item in state.brand_media_items if item["key"] != removed_key])
    assert state.brand_resources_notice == (
        "Cambiaron algunas imágenes de tu marca. Revisa lo que elegiste antes de crear."
    )
    assert state.brief_topic == "Mi idea de video"
    assert state.clip_duration == "10"
    if removed_kind == "logo":
        assert state.brand_logo_key == "" and state.brand_element_keys == [element]
    else:
        assert state.brand_logo_key == logo and state.brand_element_keys == []


def test_resource_refresh_does_not_warn_on_first_load_or_unaffected_selections() -> None:
    state = _state_with_brand_media()
    state._set_brand_media(list(state.brand_media_items))
    assert state.brand_resources_notice == ""
    logo = state.brand_media_items[0]["key"]
    state.toggle_brand_logo(logo)
    state._set_brand_media(list(state.brand_media_items[:2]))  # unused element removed
    assert state.brand_resources_notice == ""
    assert state.brand_logo_key == logo


def test_resource_notice_is_visible_even_when_all_resources_were_removed() -> None:
    from .content_generator import _brand_resources

    state = _state_with_brand_media()
    state.toggle_brand_element(state.brand_media_items[2]["key"])
    state._set_brand_media([])
    assert state.brand_media_items == []
    assert state.brand_resources_notice != ""
    assert "brand_resources_notice" in str(_brand_resources())
    state._reset_media_inputs()
    assert state.brand_resources_notice == ""


def test_scene_logo_shows_its_name_and_usage_note_with_a_neutral_fallback() -> None:
    from .content_generator import _brand_resources

    state = _state_with_brand_media()
    state.brief_kind = "static_flyer"
    logo = state.brand_media_items[1]["key"]
    state.brand_media_items[1]["usage"] = "En un letrero sobre fondo oscuro"
    state.toggle_brand_logo(logo)
    assert state.brand_logo_scene_note == "Isologo: En un letrero sobre fondo oscuro"
    state.set_brand_logo_usage("scene")
    assert state.brand_logo_scene_note == "Isologo: En un letrero sobre fondo oscuro"
    state.brand_media_items[1]["usage"] = " "
    assert state.brand_logo_scene_note == "Isologo: Sin nota de uso: se integrará donde encaje"
    # UX review 2026-11-03: the note stays in Tu marca, never on this screen
    assert "brand_logo_scene_note" not in str(_brand_resources())
    state.set_brand_logo_usage("signature")
    assert state.brand_logo_scene_note == "Isologo: Sin nota de uso: se integrará donde encaje"


def test_a_clip_can_use_only_brand_resources_as_references() -> None:
    state = _state_with_brand_media()
    state.brief_kind = "clip"
    logo, _, element = (item["key"] for item in state.brand_media_items)
    assert state.clip_has_references is False
    state.toggle_brand_logo(logo)
    assert state.clip_has_references is True
    state.set_brand_logo_usage("signature")
    assert state.clip_has_references is True  # a stale toggle cannot hide an available logo
    state.set_brand_logo_usage("scene")
    assert state.clip_has_references is True
    state.toggle_brand_logo(logo)
    state.toggle_brand_element(element)
    assert state.clip_has_references is True
    assert state._media_inputs()["clip_image_keys"] == []


def test_clip_keeps_every_selected_element_with_logo_alternatives_and_image_roles() -> None:
    from qualify_creative.schemas import MediaInputs

    state = _state_with_three_logos()
    state.brief_kind = "clip"
    logos = [item["key"] for item in state.brand_media_items[:3]]
    mascot = {**state.brand_media_items[3], "key": "t/x/mascot.png", "label": "Mascota"}
    state.brand_media_items = [*state.brand_media_items, mascot]
    for key in logos:
        state.toggle_brand_logo(key)
    elements = [state.brand_media_items[3]["key"], mascot["key"]]
    for key in elements:
        state.toggle_brand_element(key)
    state.clip_images = [{"key": "t/x/place.png", "name": "Local", "role": "place"}]

    media = MediaInputs.model_validate(state._clip_media())

    assert media.brand_logo_key == logos[0]
    assert media.brand_logo_reference_keys == tuple(logos[1:])
    assert media.brand_element_keys == tuple(elements)
    assert media.clip_image_keys == ("t/x/place.png",)
    assert media.clip_image_roles == ("place",)
    assert media.brand_logo_in_scene is True


def test_resetting_the_form_clears_the_logo_scene_choice() -> None:
    state = _state_with_brand_media()
    state.brief_kind = "static_flyer"
    state.toggle_brand_logo(state.brand_media_items[0]["key"])
    state.set_brand_logo_usage("scene")
    state._reset_media_inputs()
    assert state.brand_logo_key == ""
    assert state.brand_logo_in_scene is True
    assert state._media_inputs()["brand_logo_in_scene"] is True


def test_only_a_key_the_brand_kit_listed_is_accepted() -> None:
    state = _state_with_brand_media()
    foreign = "t/00000000-0000-4000-8000-000000000999/brand/secret.png"
    state.toggle_brand_logo(foreign)
    state.toggle_brand_element(foreign)
    state.use_brand_avatar_image(foreign)
    assert state.brand_logo_key == "" and state.brand_element_keys == []
    assert state.avatar_image_key == ""


def test_the_resources_are_their_own_section_not_the_uploads() -> None:
    from .content_generator import (
        _avatar_section,
        _brand_resources,
        _images_section,
        _section_details,
        _template_details,
    )

    for section in (_images_section(), _template_details()):
        assert "brand_media_choices" not in str(section)  # not mixed into the uploads
    resources = str(_brand_resources())
    assert "Recursos de tu marca" in resources and "brand_logo_choices" in resources
    assert "brand_element_choices" in resources and "toggle_brand_element" in resources
    assert "Recursos de tu marca" in str(_section_details())
    assert "use_brand_avatar_image" in str(_avatar_section())


def test_clip_and_avatar_offer_the_same_brand_resources_and_logo_roles() -> None:
    from .content_generator import _brand_resources, _clip_references_view, _section_details

    for section in (_brand_resources(), _clip_references_view(), _section_details()):
        rendered = str(section)
        assert "brand_element_choices" in rendered
        assert "toggle_brand_element" in rendered
        # UX review 2026-11-03 (founder-approved): «¿Dónde lo ponemos?» is one tap, and
        # the screen speaks of the logo and «otras imágenes», never variants or notes
        assert "set_brand_logo_usage" in rendered
        assert "toggle_brand_more_open" in rendered
        assert "variantes" not in rendered
        assert "Elementos que incluiremos" not in rendered
        assert "Sin nota de uso" not in rendered


@pytest.mark.parametrize(
    "kind", ["template", "clip", "avatar_video", "animated_avatar_video", "carousel"]
)
def test_logo_placement_help_describes_the_selected_format(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    import reflex as rx

    from . import content_generator as module

    class SelectedKind:
        brief_kind = kind

        def __getattr__(self, name: str) -> Any:
            return getattr(CreativeState, name)

    original_cond = rx.cond

    def selected_cond(condition: Any, yes: Any, no: Any = None) -> Any:
        if isinstance(condition, bool):
            return yes if condition else no if no is not None else rx.fragment()
        return (
            original_cond(condition, yes, no) if no is not None else original_cond(condition, yes)
        )

    monkeypatch.setattr(module, "CreativeState", SelectedKind())
    monkeypatch.setattr(rx, "cond", selected_cond)
    rendered = str(module._brand_resources())

    # UX review 2026-11-03: a template's logo goes in its slot — said, not asked; every
    # other kind asks «¿Dónde lo ponemos?» with one tap, never «escríbelo en tu idea»
    template_help = "Tu logo va en el espacio para el logo de tu plantilla."
    assert (template_help in rendered) is (kind == "template")
    assert ("set_brand_logo_usage" in rendered) is (kind != "template")
    assert ("brand_logo_usage" in rendered) is (kind != "template")
    assert "Si lo quieres como firma" not in rendered


def _kit(**overrides: Any) -> Any:
    from qualify_creative.schemas import BrandKit, ToneAxes

    return BrandKit(
        brand_id=_BRAND_ID,
        positioning="p",
        audience="a",
        tone_axes=ToneAxes(
            formal_casual=50, sober_enthusiastic=50, technical_plain=50, brief_elaborate=50
        ),
        **overrides,
    )


def _voice() -> Any:
    from qualify_creative.enums import VoiceProfileStatus
    from qualify_creative.schemas import BrandVoiceProfile, ToneAxes

    return BrandVoiceProfile(
        brand_id=_BRAND_ID,
        version=1,
        status=VoiceProfileStatus.ACTIVE,
        tone_axes=ToneAxes(
            formal_casual=50, sober_enthusiastic=50, technical_plain=50, brief_elaborate=50
        ),
    )


def test_the_copy_is_told_the_chosen_resources_and_their_use() -> None:
    from qualify_creative.brand.render import render_prompt
    from qualify_creative.enums import BriefObjective, ContentKind, GenerationTask, ImageRoute
    from qualify_creative.schemas import BrandContext, BrandElement, ContentBrief, MediaInputs

    context = BrandContext(
        elements=(
            BrandElement(name="Isologo", context="Sobre fondo oscuro", key="t/x/iso", kind="logo"),
            BrandElement(name="Bolsa", context="En la bolsa de delivery", key="t/x/bolsa"),
            BrandElement(name="Patrón", key="t/x/patron"),
        )
    )
    brief = ContentBrief(
        brand_id=_BRAND_ID,
        objective=BriefObjective.AWARENESS,
        topic="La triple",
        image_route=ImageRoute.TEMPLATE_ONLY,
        kind=ContentKind.AVATAR_VIDEO,
        media=MediaInputs(
            avatar_look_id="lk",
            voice_id="vo",
            brand_logo_key="t/x/iso",
            brand_logo_in_scene=True,
            brand_element_keys=("t/x/bolsa", "t/x/patron", "t/x/borrado"),
        ),
    )
    rendered = render_prompt(
        kit=_kit(logo_asset_key="t/x/iso"),
        voice=_voice(),
        brief=brief,
        task=GenerationTask.COPY,
        context=context,
    )
    suffix = rendered.volatile_suffix
    assert "Every selected non-logo resource is mandatory." in suffix
    assert "Logo variants are alternatives: use at least one selected logo" in suffix
    assert "- Logo «Isologo»: integrated inside the scene as its usage note specifies" in suffix
    assert "Usage note: Sobre fondo oscuro." in suffix
    assert "- «Bolsa» — En la bolsa de delivery" in suffix
    assert "- «Patrón» — mandatory: integrate in its own role" in suffix
    assert "choose only those needed for the scene" not in suffix
    assert "borrado" not in suffix  # a key the Brand Kit no longer has is skipped
    # and the cached prefix names no storage key any more
    assert "Logo: on file" in rendered.stable_prefix
    assert "t/x/iso" not in rendered.stable_prefix


def test_the_catalog_product_is_optional_and_chosen_in_tus_productos() -> None:
    """m-24985141 (Deivid): «Crear publicación» opens straight on its first step; the
    catalog product is optional and chosen in the media drawer's «Tus productos» —
    chosen, changed or taken out there. Sending a piece to review starts over with no
    product."""
    from .content_generator import _products_tab, generator_page

    rendered = str(generator_page())
    assert "product_confirmed" not in rendered and "Continuar sin producto" not in rendered
    assert "Elige el producto, luego" not in rendered
    tab = str(_products_tab())
    assert "pick_catalog_product" in tab and "remove_catalog_product" in tab
    assert "44px" in tab
    state = CreativeState()
    state.catalog_loaded = True
    state.catalog_items = [
        {"id": "p1", "name": "Smash doble", "photo_key": "t/p1.jpg", "photo_keys": "t/p1.jpg"}
    ]
    state.pick_catalog_product("p1")
    assert state.brief_product_ref == "Smash doble"
    assert state.create_step_n == 1
    state.remove_catalog_product()
    assert state.selected_product_id == "" and state.brief_product_ref == ""
    state.pick_catalog_product("p1")
    state.gen_draft_id = "d1"
    state.review_in_drafts()
    assert state.selected_product_id == "" and not state.media_drawer_open


def test_the_catalog_photos_ride_along_for_every_kind_that_composes_photos() -> None:
    state = CreativeState()
    state.catalog_items = [
        {"id": "p1", "name": "Smash", "photo_key": "t/p1.jpg", "photo_keys": "t/p1.jpg"}
    ]
    state.choose_product("p1")
    for kind in ("template", "static_flyer", "avatar_video", "animated_avatar_video"):
        state.brief_kind = kind
        assert state._media_inputs()["product_keys"] == ["t/p1.jpg"], kind
    state.brief_kind = "creator_script"
    assert state._media_inputs()["product_keys"] == []


def test_clip_and_ad_take_a_reference_video_on_the_brief() -> None:
    """§ request 2026-10-14: a reference clip before the context — kept on the brief
    (`MediaInputs.reference_video_key`) for Clip and Ad only. § 2026-10-20: an avatar
    asks it in «Guion y fondo», «Ad» in its own view."""
    from qualify_creative.schemas import MediaInputs

    from .content_generator import _reference_view, _section_details

    assert "reference_video" in str(_reference_view())
    assert "reference_video" in str(_section_details())
    state = CreativeState()
    state.reference_video_key = "uploads/t/ref.mp4"
    state.reference_video_name = "ref.mp4"
    state.choose_category("video")
    assert state._media_inputs()["reference_video_key"] == "uploads/t/ref.mp4"
    state.choose_category("ad")
    assert state._media_inputs()["reference_video_key"] == "uploads/t/ref.mp4"
    state.choose_category("image")
    assert state._media_inputs()["reference_video_key"] is None
    media = MediaInputs.model_validate({"reference_video_key": "uploads/t/ref.mp4"})
    assert media.reference_video_key == "uploads/t/ref.mp4"
    state.clear_reference_video()
    assert state.reference_video_key == "" and state.reference_video_name == ""


def test_an_avatar_type_is_its_avatar_and_its_name() -> None:
    """§ request 2026-10-14: the skeleton box holds only the avatar (no text-like bars),
    with the type's name and blurb under it; «Descubrir reels» sits below the options
    with no section label."""
    from .content_generator import _avatar_type_view, _kind_picker
    from .creative_vm import VIDEO_TYPE_OPTIONS

    rendered = str(_avatar_type_view())
    assert "q-cr-ghost-head" in rendered and "q-cr-ghost-line" not in rendered
    for _key, title, blurb, _icon in VIDEO_TYPE_OPTIONS:
        assert all(x in rendered or json.dumps(x)[1:-1] in rendered for x in (title, blurb))
    picker = str(_kind_picker())
    assert picker.index("Plantilla") < picker.index("Descubrir ideas de videos")
    assert '"Ad"' not in picker
    assert '"Crear"' not in picker


def test_the_topic_and_siguiente_reach_crear() -> None:
    """CREAR-2: with the same kind and format as last time, writing the topic and
    «Siguiente» reach «Crear» with nothing missing; «Atrás» keeps what was written."""
    for category in ("script", "clip", "image"):
        state = CreativeState()
        state.choose_category(category)
        while state.gen_step_key != "say":
            state.next_view()
        if state.brief_kind == "static_flyer":
            state.set_ad_scene_prompt("Una mano sosteniendo el vaso, luz cálida")
        else:
            state.set_brief_topic("La smash doble, solo este fin de semana")
        while not state.gen_is_last_view:
            state.next_view()
        assert state.gen_step_key == "review"
        assert state.gen_problem == "", category
        state.prev_view()
        state.prev_view()
        assert state.gen_step_key == "say"
        assert state.brief_topic or state.ad_scene_prompt


def test_the_four_steps_render_with_mas_opciones_folded() -> None:
    """CREAR-2: «Paso N de M», each step's «Más opciones» folded with its 44 px target,
    «Crear» as the last step's action — saying it publishes nothing — and «Datos clave»
    saying they never change the brand."""
    from .content_generator import (
        _create_view,
        _script_source,
        _section_channel,
        _section_details,
        _section_rules,
        _step_how,
        _step_say,
        _summary_view,
    )

    def has(rendered: str, text: str) -> bool:
        return text in rendered or json.dumps(text)[1:-1] in rendered

    view = str(_create_view())
    assert "gen_step_key" in view
    from .content_generator import _generator_frame

    frame = str(_generator_frame())
    assert "create_step_n" in frame and "create_step_m" in frame
    assert "create_continue" in frame and "q-step-foot" in frame
    # Crear publicación is the one screen whose panel uses the visible height (100dvh).
    assert "q-create-frame" in frame
    say, how = str(_step_say()), str(_step_how())
    # step 2 folds «Datos clave»; step 3 folds «Campaña»
    assert has(say, "Más opciones") and "toggle_rules" in say and "44px" in say
    # the folded hint is a var since it names the catalog price (2026-11-04)
    assert "rules_hint" in say
    assert RULES_HINT.startswith("El precio o una promoción, y qué decir o evitar.")
    assert has(how, "Más opciones") and "toggle_campaign_open" in how
    assert "toggle_rules" not in how
    # the folded hint is the state's (it names a campaign kept by «Crear otra»)
    assert "gen_campaign_hint" in how
    assert CreativeState().gen_campaign_hint.startswith("Agrupa esta publicación en una campaña.")
    # an avatar's reference video and brand resources are behind step 1's fold
    details = str(_section_details())
    assert "toggle_show_more" in details
    # round 13: the avatar's reference video joined its references (like the Clip)
    assert has(details, "Tus fotos de marca. Puedes crear sin tocarlas.")
    assert "media-open-avatar_refs" in details
    rules = str(_section_rules())
    assert "tu marca no cambia" in rules
    # the avatar's script is asked in «Qué decir», with a named switch and a 44 px label
    assert "set_own_script_on" in say
    script = str(_script_source())
    assert '"aria-label":"Escribir mi propio guion"' in script
    assert 'jsx("label"' in script and "44px" in script
    # «De qué trata» was the type of publication, asked twice: now it says so
    channel = str(_section_channel())
    assert has(channel, "Tipo de publicación") and not has(channel, "De qué trata")
    assert has(channel, "Ya elegimos uno por ti; cámbialo si quieres.")
    assert "RadioGroup" in channel  # one format per line at 360 px
    assert has(str(_summary_view()), "Crear no publica nada")


def test_avatar_holds_the_presenters_and_clip_follows_it() -> None:
    """§ request 2026-10-14: the human and animated presenters are «Avatar»; «Clip» is
    the next option — a generated video with no presenter."""
    from .content_generator import _avatar_type_view, _kind_picker

    picker = str(_kind_picker())
    assert picker.index('"Avatar"') < picker.index('"Clip"') < picker.index("Carrusel")
    assert "Tipo de avatar" in str(_avatar_type_view())
    state = CreativeState()
    state.choose_category("video")
    assert state.gen_mode == "create" and state.gen_view == "avatar_type"


def _clip_state_with_product() -> CreativeState:
    state = CreativeState()
    state.catalog_items = [
        {
            "id": "p1",
            "name": "Smash doble",
            "photo_key": "uploads/t/p1.jpg",
            "photo_keys": "uploads/t/p1.jpg\nuploads/t/p1b.jpg",
        }
    ]
    state.choose_product("p1")
    return state


def test_with_the_clip_editor_on_a_clips_step_1_is_arma_tu_video(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """m-25026621: with `QUALIFY_CLIP_EDITOR` on, the Clip's first step is the editor;
    ED-06 (m-25026636, D-E4): its context lives there, so «Qué decir» goes — 3 steps."""
    from . import clip_editor_vm

    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    state = _clip_state_with_product()
    state.choose_category("clip")
    labels = [step["label"] for step in state.gen_view_steps]
    assert labels == ["Arma tu video", "Cómo la quieres", "Revisa y crea"]
    assert state.gen_step_count == "Paso 1 de 3"
    assert state.gen_step_views == ["reference", "topic", "rules"]


def test_a_clip_follows_the_ads_flow_and_starts_on_the_catalog_photo() -> None:
    """§ requests 2026-10-14/20: Clip is Referencias → Publicación → Datos clave →
    Contexto → Campaña → Resumen;
    the catalog product chosen first is a reference and, applied from it, the opening
    frame — sent once, as the frame."""
    state = _clip_state_with_product()
    state.choose_category("clip")
    assert (state.gen_category, state.brief_kind) == ("clip", "clip")
    assert state.gen_views == ["reference", "topic", "rules", "channel", "campaign", "summary"]
    labels = [step["label"] for step in state.gen_view_steps]
    assert labels == [
        "Qué mostrar",  # QUALIFY_CLIP_EDITOR off (default)
        "Qué decir",
        "Cómo la quieres",
        "Revisa y crea",
    ]
    assert state.clip_first_frame_key == "uploads/t/p1.jpg"
    # m-24985141 (Deivid): ALL the product's photos come in, the main one first
    assert state.clip_image_keys == ["uploads/t/p1.jpg", "uploads/t/p1b.jpg"]
    assert state.product_photo_keys == ["uploads/t/p1.jpg", "uploads/t/p1b.jpg"]
    media = state._media_inputs()
    assert media["clip_first_frame_key"] == "uploads/t/p1.jpg"
    assert media["clip_last_frame_key"] == "uploads/t/p1b.jpg"
    assert media["clip_image_keys"] == [] and "product_keys" not in media
    assert state.brief_product_ref == "Smash doble"


def test_a_clip_takes_catalog_and_uploaded_references_and_frames() -> None:
    """§ request 2026-10-14: the images are dragged into order — the first opens the
    clip, the last closes it; the ones between are references with a role."""
    from qualify_creative.schemas import MediaInputs

    p1, p1b, ref = "uploads/t/p1.jpg", "uploads/t/p1b.jpg", "uploads/t/ref.mp4"
    state = _clip_state_with_product()
    state.choose_category("clip")  # m-24985141: both product photos come in
    state.pick_media("clip_images", "catalog", "uploads/other-tenant/x.jpg")  # not listed
    assert state.clip_image_keys == [p1, p1b]
    assert (state.clip_first_frame_key, state.clip_last_frame_key) == (p1, p1b)
    assert state.clip_image_room == 7
    # dragging the second onto the first swaps the frames
    state.start_clip_image_drag(1)
    state.drop_clip_image(0)
    assert (state.clip_first_frame_key, state.clip_last_frame_key) == (p1b, p1)
    assert state.clip_drag_from == -1
    state.start_clip_image_drag(0)
    state.drop_clip_image(0)  # onto itself: nothing moves
    assert state.clip_image_keys == [p1b, p1]
    # a reference video joins the strip BETWEEN the frames: it lends its movement and
    # only opens or closes the clip when it is dragged there (§ 2026-10-19)
    state.clip_videos = [{"key": ref, "name": "ref.mp4", "source": "upload"}]
    state.clip_audios = [{"key": "uploads/t/song.mp3", "name": "song.mp3", "source": "upload"}]
    state._sync_clip_frames()
    assert [item["key"] for item in state.clip_strip] == [p1b, ref, p1]
    assert (state.clip_first_frame_key, state.clip_last_frame_key) == (p1b, p1)
    assert state.clip_has_references
    media = MediaInputs.model_validate(state._media_inputs())
    assert media.clip_image_keys == ()  # both images are frames
    assert media.clip_video_keys == (ref,)
    assert media.clip_audio_keys == ("uploads/t/song.mp3",)
    assert state._kind_problem() == ""
    # one image left: it opens the clip and nothing closes it; none: no frames
    state.remove_clip_video(ref)
    state.remove_clip_image(p1)
    assert (state.clip_first_frame_key, state.clip_last_frame_key) == (p1b, "")
    state.remove_clip_image(p1b)
    assert (state.clip_first_frame_key, state.clip_last_frame_key) == ("", "")


def test_a_video_can_open_or_close_the_clip() -> None:
    """§ request 2026-10-19: «que el drag and drop incluya los videos y estos se puedan
    poner como inicio y final» — the brief carries the video as the frame (the producer
    takes its first or last frame) and keeps it as a moving reference."""
    from qualify_creative.schemas import MediaInputs

    p1, p1b, ref = "uploads/t/p1.jpg", "uploads/t/p1b.jpg", "uploads/t/ref.mp4"
    state = _clip_state_with_product()
    state.choose_category("clip")  # m-24985141: both product photos come in
    state.clip_videos = [{"key": ref, "name": "ref.mp4", "source": "upload"}]
    state._sync_clip_frames()
    assert [item["kind"] for item in state.clip_strip] == ["image", "video", "image"]
    state.start_clip_image_drag(1)
    state.drop_clip_image(0)  # the video opens the clip
    assert (state.clip_first_frame_key, state.clip_last_frame_key) == (ref, p1b)
    media = MediaInputs.model_validate(state._media_inputs())
    assert media.clip_first_frame_key == ref and media.clip_last_frame_key == p1b
    assert media.clip_image_keys == (p1,)  # the image between: a reference
    assert media.clip_video_keys == (ref,)
    state.start_clip_image_drag(0)
    state.drop_clip_image(2)  # and now it closes it
    assert (state.clip_first_frame_key, state.clip_last_frame_key) == (p1, ref)
    assert state.clip_image_keys == [p1, p1b]


def test_the_clip_views_render() -> None:
    """§ request 2026-10-14: the images are dragged into order (the drag script, the
    drop handler); the frames are marked on them; no Seedance note."""
    from .content_generator import _SLIDE_DRAG_JS, _clip_references_view

    refs = str(_clip_references_view())
    # UI-3 round 12: one gallery of images, videos and audios; m-24985141: ONE button
    # opens their sources in the media drawer
    assert "clip_reference_tiles" in refs and "open_media_drawer" in refs
    assert "drop_clip_image" in refs and "start_clip_image_drag" in refs
    assert "data-slide-group" in refs and "q-cr-slide--drag" in refs
    assert "Inicio" in refs and "Final" in refs and "Seedance" not in refs
    assert "clip" in _SLIDE_DRAG_JS


def test_generar_guion_explains_that_a_ugc_creator_records_it() -> None:
    """§ request 2026-10-14: «Generar guion», with a tooltip saying a UGC creator gets
    it and what UGC is."""
    from .content_generator import _kind_picker

    picker = str(_kind_picker())
    assert "Guion para grabar" in picker
    assert "lo graba una persona real" in picker
    assert "UGC" not in picker  # m-24842979: no anglicisms facing the owner


def test_every_kind_takes_the_catalog_product_chosen_first() -> None:
    """§ request 2026-10-14 («verifica si todo está tomando como referencia lo
    seleccionado del catálogo»): the product's name goes on every brief; its photos
    reach every kind that shows a product — the flyer's mode counts them (before, with
    nothing uploaded, the flyer was the scene alone and dropped them), and each gallery
    slide picks among them."""
    state = _clip_state_with_product()
    photos = ["uploads/t/p1.jpg", "uploads/t/p1b.jpg"]
    assert state.brief_product_ref == "Smash doble"
    for category in ("video", "image", "template", "ad"):
        state.choose_category(category)
        media = state._media_inputs()
        assert media["product_keys"] == photos, category
    state.choose_category("image")
    assert state._ad_mode() == "product"
    state.choose_category("clip")
    assert state._media_inputs()["clip_first_frame_key"] == "uploads/t/p1.jpg"
    state.choose_category("carousel")
    # no photo by default (2026-10-14, «quita las imágenes por defecto»): each slide
    # picks its own among the catalog product's
    assert [s["photo_key"] for s in state.carousel_slides] == [""] * 3
    state.select_carousel_slide(2)
    state.set_slide_photo_from_catalog("uploads/t/p1b.jpg")
    assert state.carousel_slides[2]["photo_key"] == "uploads/t/p1b.jpg"
    state.set_slide_photo_from_catalog("uploads/other/x.jpg")  # not the product's
    assert state.carousel_slides[2]["photo_key"] == "uploads/t/p1b.jpg"
    state.select_carousel_slide(0)
    state.set_slide_photo_from_catalog("uploads/t/p1.jpg")
    photos_sent, _roles, _slides = state._carousel_brief_slides(False)
    assert photos_sent == ["uploads/t/p1.jpg", "uploads/t/p1b.jpg"]
    state.set_slide_photo_from_catalog("uploads/t/p1.jpg")  # the same again: taken off
    assert state.carousel_slides[0]["photo_key"] == ""
    state.choose_category("script")
    assert state._media_inputs()["product_keys"] == []  # a real creator records it


def test_the_gallery_slide_editor_sits_under_the_slides_and_picks_catalog_photos() -> None:
    """§ request 2026-10-14: the slide's kind, photo, «¿Qué muestra?», text and length
    under the slides across the view; the photo picked among the catalog product's,
    no upload while the product has photos; the drag animated by `slide-drag.js`."""
    from pathlib import Path

    from .content_generator import _carousel_section, _slide_editor, _slot_drawer_body

    # m-24985141 round 14: each slide chooses its photo in the drawer («Tus productos»
    # first), its style, its motion and the one background
    body = str(_slot_drawer_body("slide"))
    assert "pick_media" in body and "product_photo_keys" in body
    assert "creative_slide_photo" in body
    editor = str(_slide_editor())
    assert "open_slide_drawer" in editor and "slide-open-photo" in editor
    for label in ("Tipo de diapositiva", "Título", "Duración"):
        assert label in editor or json.dumps(label)[1:-1] in editor, label
    section = str(_carousel_section())
    assert "data-slide-key" in section and "q-cr-slide--drag" in section
    from .content_generator import _SLIDE_DRAG_JS

    assert "__qSlideDrag" in _SLIDE_DRAG_JS  # the motion, sent when the gallery mounts
    assert "draggable" not in section  # the browser's own drag is gone
    assert "40rem" not in section  # the slides take the whole view
    script = (Path(__file__).parent.parent / "assets" / "slide-drag.js").read_text("utf-8")
    assert '"dragstart"' in script and '"drop"' in script and "q-shifting" in script
    css = (Path(__file__).parent.parent / "assets" / "qualify-creative.css").read_text("utf-8")
    assert ".q-cr-slide--drag.q-shifting" in css and "animation: q-pop 0.36s" in css


def test_a_gallery_slide_keeps_its_identity_through_moves_and_kind_changes() -> None:
    """`slide-drag.js` tells the slides apart by `data-slide-key`: the key follows the
    slide when it moves and survives a change of kind or a piece put in its place."""
    state = _clip_state_with_product()
    state.choose_category("carousel")
    uids = [row["uid"] for row in state.carousel_slide_rows]
    assert len(set(uids)) == 3 and all(uids)
    state.start_slide_drag(0)
    state.drop_slide(2)
    assert [row["uid"] for row in state.carousel_slide_rows] == [uids[1], uids[2], uids[0]]
    state.select_carousel_slide(1)
    state.set_slide_source("animated")
    assert state.carousel_slides[1]["uid"] == uids[2]
    state.piece_items = [{"key": "t/x/a.jpg", "media_type": "image", "label": "A", "view": ""}]
    state.pick_piece("t/x/a.jpg")
    assert state.carousel_slides[1]["uid"] == uids[2]
    _photos, _roles, payload = state._carousel_brief_slides(False)
    assert all("uid" not in slide for slide in payload)  # never reaches the brief


def _picker_state() -> CreativeState:
    state = _clip_state_with_product()
    # a list just read: its thumbnails' tokens are fresh (live test 2026-11-03)
    state._pieces_loaded_at = time.time()
    state.piece_items = [
        {"key": "t/x/generated/d/r1/a.png", "media_type": "image", "label": "Promo", "view": "/v"},
        {"key": "t/x/generated/d/r2/v.mp4", "media_type": "video", "label": "Reel", "view": ""},
    ]
    return state


def test_every_slot_takes_the_catalog_an_upload_or_a_piece() -> None:
    """§ request 2026-10-14: «en todas partes se puedan ver y seleccionar lo que venga del
    catálogo, importarlo a mano y/o desde las piezas ya creadas». The catalog and the
    pieces go through `pick_media`, which only places what the session listed."""
    state = _picker_state()
    piece, reel = "t/x/generated/d/r1/a.png", "t/x/generated/d/r2/v.mp4"
    # the catalog's photos are in by default; each can be ticked out
    state.choose_category("image")
    assert state._media_inputs()["product_keys"] == ["uploads/t/p1.jpg", "uploads/t/p1b.jpg"]
    state.pick_media("products", "catalog", "uploads/t/p1b.jpg")
    assert state.catalog_off == ["uploads/t/p1b.jpg"]
    assert state._media_inputs()["product_keys"] == ["uploads/t/p1.jpg"]
    # a piece's image as a product photo and as the background
    state.pick_media("products", "pieces", piece)
    assert state._media_inputs()["product_keys"] == [piece, "uploads/t/p1.jpg"]
    assert state.product_items == [{"key": piece, "name": "Promo"}]
    assert state.picker_selected["products"] == [piece, "uploads/t/p1.jpg"]
    # § 2026-10-19: the background has a picker too — a piece's image goes in, and the
    # same one again takes it out
    state.pick_media("background", "pieces", piece)
    assert state.media_background_key == piece
    state.pick_media("background", "pieces", piece)
    assert state.media_background_key == ""
    # never a key nobody listed, nor a video where a photo goes
    state.pick_media("products", "pieces", "t/other/forged.png")
    state.pick_media("products", "pieces", reel)
    state.pick_media("products", "catalog", "uploads/other/x.jpg")
    state.pick_media("nowhere", "pieces", piece)
    assert len(state.media_product_keys) == 1
    # the avatar's reference video and the clip's frames, references and videos
    state.choose_category("video")
    state.pick_media("reference", "pieces", reel)
    assert (state.reference_video_key, state.reference_video_name) == (reel, "Reel")
    state.choose_category("clip")
    state.pick_media("clip_images", "pieces", piece)  # the last image: closes it
    state.pick_media("clip_videos", "pieces", reel)
    clip = state._media_inputs()
    assert clip["clip_first_frame_key"] == "uploads/t/p1.jpg"
    assert clip["clip_last_frame_key"] == piece
    # m-24985141: the product's second photo came in too — between the frames
    assert clip["clip_image_keys"] == ["uploads/t/p1b.jpg"]
    assert clip["clip_video_keys"] == [reel]
    state.pick_media("clip_images", "pieces", piece)  # out: the video is last now
    assert state.clip_last_frame_key == reel  # a video closes the clip (§ 2026-10-19)
    # a gallery slide's photo from a piece
    state.choose_category("carousel")
    state.pick_media("slide", "pieces", piece)
    assert state.carousel_slides[0]["photo_key"] == piece
    # round 12: a photo set on the slide stays; the others follow «Tus fotos»
    assert state._carousel_brief_slides(False)[0][0] == piece


def test_each_slot_opens_on_the_catalog_when_it_has_something_for_it() -> None:
    state = _picker_state()
    tabs = state.picker_tab_view
    assert tabs["products"] == "catalog" and tabs["clip_images"] == "catalog"
    # no «Tus productos» there: not a product (2026-10-19) — «Tu Galería» first
    assert tabs["background"] == "gallery"
    assert tabs["reference"] == "catalog"  # m-24985141: «Tus productos» always first
    assert state.set_picker_tab("reference", "pieces") is None  # pieces already listed
    assert state.picker_tab_view["reference"] == "pieces"
    state.set_picker_tab("reference", "nowhere")
    assert state.picker_tab_view["reference"] == "pieces"
    state.piece_items = []
    assert state.set_picker_tab("products", "pieces") is not None  # loads the pieces
    state.clear_product()
    assert state.picker_tab_view["clip_images"] == "catalog"  # to choose one


def test_the_picker_is_in_every_slot_that_takes_a_file() -> None:
    """m-24985141: every slot's sources are «Tus productos · Tu Galería · Subir ·
    Publicaciones · Inspiración», in the media drawer (a part's sheet: in line)."""
    from .content_generator import (
        _clip_drawer_body,
        _part_media_editor,
        _products_upload,
        _reference_view,
        _slot_drawer_body,
    )

    every = ("Tus productos", "Tu Galería", "Subir", "Publicaciones")
    for opener, target in (
        (_products_upload("Productos"), "products"),
        (_reference_view(), "reference"),
    ):
        assert "open_media_drawer" in str(opener), target
        rendered = str(_slot_drawer_body(target))
        assert "set_picker_tab" in rendered and target in rendered, target
        for tab in every[1:]:
            assert json.dumps(tab)[1:-1] in rendered or tab in rendered, (target, tab)
    for kind, target in (("image", "part_images"), ("video", "part_videos")):
        rendered = str(_part_media_editor(kind))
        assert "pick_media" in rendered and "set_picker_tab" in rendered, target
        assert "open_media_drawer" not in rendered  # in line: never a second drawer
        for tab in every:
            assert json.dumps(tab)[1:-1] in rendered or tab in rendered, (target, tab)
    clip = str(_clip_drawer_body())
    for tab in (*every, "Inspiración"):
        assert json.dumps(tab)[1:-1] in clip or tab in clip, tab


def test_datos_clave_carry_any_fact() -> None:
    """§ request 2026-10-14: «Reglas» is «Datos clave»: facts like a price or a
    discount, as rows, that the brief carries (the prompt gets them as JSON). § 2026-10-19:
    the catalog has no price any more, so a product brings none."""
    state = _clip_state_with_product()
    state.choose_product("p1")  # off
    state.choose_product("p1")  # on again
    assert state.brief_highlights == []
    state.add_highlight()
    state.add_highlight()
    state.set_highlight(0, "key", "precio")
    state.set_highlight(0, "value", "$18.900")
    state.set_highlight(1, "key", "descuento")
    state.set_highlight(1, "value", "20 %")
    state.set_highlight(9, "value", "nope")  # no such row
    assert state._highlight_pairs() == [["precio", "$18.900"], ["descuento", "20 %"]]
    state.set_highlight(0, "value", "")  # an empty value is not sent
    assert state._highlight_pairs() == [["descuento", "20 %"]]
    state.remove_highlight(0)
    state.choose_category("image")
    form = state._generator_form()
    assert form["highlights"] == [["descuento", "20 %"]]
    brief = creative_provider.build_brief(_BRAND_ID, **form)
    assert brief.constraints.highlights == (("descuento", "20 %"),)
    # a fact typed by hand stays with the product cleared
    state.clear_product()
    assert state.brief_highlights == [{"key": "descuento", "value": "20 %"}]


def test_datos_clave_are_bounded() -> None:
    from qualify_creative.brand import render_prompt  # noqa: F401 — the module renders it
    from qualify_creative.schemas import BriefConstraints

    with pytest.raises(ValueError):
        BriefConstraints(highlights=(("precio", ""),))
    with pytest.raises(ValueError):
        BriefConstraints(highlights=tuple((f"k{i}", "v") for i in range(13)))


def test_datos_clave_view_offers_rows_and_the_old_rules() -> None:
    from .content_generator import _section_rules

    rendered = str(_section_rules())
    for text in ("Datos clave", "Agregar dato", "Debe mencionar"):
        assert text in rendered or json.dumps(text)[1:-1] in rendered, text
    assert "JSON" not in rendered and "Reglas" not in rendered


def test_the_flyer_keeps_one_list_of_photos_with_a_category() -> None:
    """m-24985141 round 11 (Deivid): the advertising image and the avatar keep ONE list
    of photos — «Producto», «Lugar» (the background) or «Estilo» — like the Clip, one
    button that opens the media drawer; the catalog product's photos are in it."""
    from .content_generator import _ad_image_section, _carousel_section

    flyer = str(_ad_image_section())
    assert "Tus fotos" not in flyer and "aparece tal cual" not in flyer
    assert "ref_items" in flyer and "set_ref_role" in flyer and "remove_ref" in flyer
    assert "media-open-products" in flyer and "media-open-background" not in flyer
    gallery = str(_carousel_section())
    assert "Las escenas se generan con IA" not in gallery
    assert "slide-open-background" in gallery  # round 14: one background, per slide
    state = _clip_state_with_product()
    state.choose_category("image")
    keys = [item["key"] for item in state.ref_items]
    assert keys == ["uploads/t/p1.jpg", "uploads/t/p1b.jpg"]
    state.remove_ref("uploads/t/p1b.jpg")  # a catalog one: unticked
    assert state.catalog_off == ["uploads/t/p1b.jpg"]
    state.media_product_keys, state.media_product_names = ["uploads/t/mine.jpg"], ["mine.jpg"]
    state.remove_ref("uploads/t/mine.jpg")
    assert [item["key"] for item in state.ref_items] == ["uploads/t/p1.jpg"]


def test_generar_guion_asks_its_length_in_publicacion() -> None:
    from .content_generator import _section_channel

    channel = str(_section_channel())
    assert "set_media_duration" in channel and "creator_script" in channel
    # § request 2026-10-23: a clip's length is asked there too
    assert "set_clip_duration" in channel
    # § request 2026-10-23: whether it comes with sound sits behind step ③'s «Más
    # opciones», not beside the length (UX review 2026-10-24, finding 4)
    assert "set_clip_audio" not in channel
    state = CreativeState()
    state.choose_category("script")
    assert state.gen_views[0] == "topic" and state.gen_views[-1] == "summary"
    assert state.gen_step_count == "Paso 1 de 3"


def test_a_piece_is_named_by_its_title_not_its_prompt() -> None:
    """§ request 2026-10-14: «el título del video, no lo del prompt»."""
    from datetime import datetime

    label = creative_provider._piece_label
    assert label("La smash que te cambia el domingo", "video", None) == (
        "La smash que te cambia el domingo"
    )
    assert label("x" * 50, "image", None) == "x" * 40 + "…"
    assert label("", "video", datetime(2026, 10, 14)) == "Video del 14 oct"
    assert label("", "image", None) == "Imagen"


def test_each_clip_reference_image_has_a_role() -> None:
    """§ request 2026-10-14: «quiero el rol de las imágenes» — the product, the place or
    a style; a piece already made starts as a style, a catalog photo as the product. The
    first and last images are the frames: only the ones between carry a role."""
    state = _picker_state()
    state.choose_category("clip")  # m-24985141: both product photos come in
    piece = "t/x/generated/d/r1/a.png"
    state.pick_media("clip_images", "pieces", piece)
    assert [item["role"] for item in state.clip_images] == ["product", "product", "style"]
    state.set_clip_image_role("uploads/t/p1b.jpg", "place")
    state.set_clip_image_role(piece, "hero")  # not a role
    media = state._media_inputs()
    assert media["clip_first_frame_key"] == "uploads/t/p1.jpg"
    assert media["clip_last_frame_key"] == piece
    assert media["clip_image_keys"] == ["uploads/t/p1b.jpg"]
    assert media["clip_image_roles"] == ["place"]
    from .content_generator import _clip_references_view

    rendered = str(_clip_references_view())
    assert "set_clip_image_role" in rendered
    # round 13 (Deivid): «Lugar» reads «Fondo» (the role stays `place`)
    for word in ("Producto", "Fondo", "Estilo"):
        assert word in rendered
    assert '"Lugar"' not in rendered


def test_a_picture_is_removed_with_its_trash_button() -> None:
    """§ request 2026-10-14: «quiero poder eliminar las imágenes subidas de los
    productos» — every picture has a visible trash button; an uploaded product photo
    goes, a catalog one is unticked."""
    from .content_generator import _products_upload

    rendered = str(_products_upload("Productos"))
    assert "remove_product_preview" in rendered and "trash-2" in rendered.lower().replace(
        "trash2", "trash-2"
    )
    state = _clip_state_with_product()
    state.choose_category("image")
    state.media_product_keys, state.media_product_names = ["uploads/t/mine.jpg"], ["mine.jpg"]
    state.remove_product_preview("uploads/t/mine.jpg")
    assert state.media_product_keys == [] and state.media_product_names == []


# -- «Resumen» and «Potenciar con IA» (§ request 2026-10-20) -----------------------------


def test_the_summary_names_every_choice_and_edits_it_in_its_own_view() -> None:
    state = CreativeState()
    state.choose_category("clip")
    state.brief_highlights = [{"key": "precio", "value": "20 $"}]
    # review 2026-10-20: worked out only while the summary is on screen
    assert state.gen_summary == [] and state.gen_problem == ""
    state.gen_step = len(state.gen_views) - 1  # the summary, as ?paso=N
    rows = {row["label"]: row for row in state.gen_summary}
    assert rows["Qué creamos"]["value"] == "Clip"
    assert rows["Datos clave"]["value"] == "precio: 20 $"
    assert rows["Contexto"]["value"].startswith("Falta")
    assert state.gen_problem != ""  # the context is still missing
    # «Editar» goes back to the step that sets it (CREAR-2)
    assert (rows["Contexto"]["view"], rows["Contexto"]["index"]) == ("topic", "1")
    assert (rows["Referencias"]["view"], rows["Referencias"]["index"]) == ("reference", "0")
    assert rows["Datos clave"]["index"] == "1"
    state.edit_view(rows["Datos clave"]["view"])  # behind «Más opciones»: unfolded
    assert state.gen_step_key == "say" and state.rules_open and not state.campaign_open
    state.edit_view(rows["Contexto"]["view"])
    assert state.gen_step_key == "say"
    state.brief_topic = "La smash doble cayendo en cámara lenta"  # m-25434925: asked first
    state.go_to_view("99")
    rows = {row["label"]: row for row in state.gen_summary}
    assert rows["Contexto"]["value"] == "La smash doble cayendo en cámara lenta"
    assert state.gen_problem == ""


def test_a_clips_sound_has_its_own_row_and_editar_opens_its_switch() -> None:
    """UX review 2026-10-24 (N2/N6): «Publicación» no longer mentions the sound; the
    «Sonido» row's «Editar» lands on step 3 with «Más opciones» open, where it lives."""
    from .content_generator import _audio_switch

    state = CreativeState()
    state.choose_category("clip")
    state.gen_step = len(state.gen_views) - 1  # the summary, as ?paso=N
    rows = {row["label"]: row for row in state.gen_summary}
    assert "sonido" not in rows["Publicación"]["value"]
    assert rows["Sonido"]["value"] == ("Con sonido" if state.clip_audio else "Sin sonido")
    assert rows["Sonido"]["view"] == "channel:more"
    assert state.campaign_open is False
    state.edit_view(rows["Sonido"]["view"])
    assert state.gen_step_key == "how" and state.campaign_open
    assert not state.show_more_open
    state.set_clip_audio(not state.clip_audio)
    state.go_to_view("99")
    rows = {row["label"]: row for row in state.gen_summary}
    assert rows["Sonido"]["value"] == ("Con sonido" if state.clip_audio else "Sin sonido")
    # N12: a named switch, toggled by its text too, with a 44 px target
    rendered = str(_audio_switch(checked=True, on_change=CreativeState.set_clip_audio))
    assert "Con sonido" in rendered and "44px" in rendered
    assert "aria-label" in rendered or "ariaLabel" in rendered


def test_only_a_clip_shows_the_sound_row() -> None:
    state = CreativeState()
    state.choose_category("video")
    state.gen_step = len(state.gen_views) - 1  # the summary, as ?paso=N
    assert "Sonido" not in {row["label"] for row in state.gen_summary}


def test_the_animated_avatar_takes_its_character_from_the_brand_kit() -> None:
    """§ request 2026-10-20 (2): «quita lo de abajo… quiero que se obtenga desde el
    brandkit» — nothing to fill in under «Avatar animado»; the character is loaded."""
    from .content_generator import _avatar_type_view

    rendered = str(_avatar_type_view())
    assert "set_avatar_source" not in rendered and "set_avatar_prompt" not in rendered
    state = CreativeState()
    state.choose_category("video")
    events = state.choose_video_type("animated_avatar_video")
    names = [str(e) for e in (events if isinstance(events, list) else [events])]
    assert any("load_brand_character" in name for name in names)
    assert "presenter" not in state.gen_views and "reference" not in state.gen_views
    state.gen_step = len(state.gen_views) - 1  # the summary, as ?paso=N
    rows = {row["label"]: row for row in state.gen_summary}
    assert rows["Personaje"]["index"] == ""  # the Brand Kit's: not edited here
    # step 1, «Qué mostrar», behind its «Más opciones» (UX review, N6)
    assert rows["Video de referencia"]["view"] == "details:more"
    assert rows["Video de referencia"]["index"] == "0"
    state.edit_view(rows["Video de referencia"]["view"])
    assert state.gen_step_key == "show" and state.show_more_open


async def test_the_brand_kits_drawn_avatar_is_the_character(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uuid import uuid4

    from . import creative_state as module

    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return uuid4(), uuid4(), uuid4()

    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    monkeypatch.setattr(
        module,
        "brand_character",
        lambda *a: {"source": "image", "key": "t/x/brand/b/avatar/a.jpg", "name": "El avatar"},
    )
    state = CreativeState()
    state.choose_category("video")
    state.choose_video_type("animated_avatar_video")
    await CreativeState.load_brand_character.fn(_Proxy(state))
    assert (state.avatar_source, state.avatar_image_key) == ("image", "t/x/brand/b/avatar/a.jpg")
    assert state.avatar_rights_confirmed and state.brand_character_label == "El avatar"
    state.brief_topic = "La smash doble"
    assert "personaje" not in state._form_problem()
    # no drawn avatar: a mascot described from the kit
    monkeypatch.setattr(
        module,
        "brand_character",
        lambda *a: {"source": "ai", "prompt": "A friendly mascot", "name": "La mascota"},
    )
    await CreativeState.load_brand_character.fn(_Proxy(state))
    assert (state.avatar_source, state.avatar_prompt) == ("ai", "A friendly mascot")
    assert state.avatar_image_key == ""
    # no kit at all: Generar says so
    monkeypatch.setattr(module, "brand_character", lambda *a: {})
    await CreativeState.load_brand_character.fn(_Proxy(state))
    assert "Tu marca" in state._form_problem()


def test_the_flyer_asks_its_scene_in_the_context_view() -> None:
    from .content_generator import _ad_image_section, _section_topic

    assert "set_ad_scene_prompt" in str(_section_topic())
    assert "set_ad_scene_prompt" not in str(_ad_image_section())
    state = CreativeState()
    state.choose_category("image")
    state.ad_scene_prompt = "Una mano con el vaso"
    state.gen_step = len(state.gen_views) - 1  # the summary, as ?paso=N
    rows = {row["label"]: row for row in state.gen_summary}
    assert rows["Escena"]["value"] == "Una mano con el vaso"


class _Proxy:
    """Reflex's StateProxy in a test (as `test_dashboard_state.py`): `async with self`
    is a no-op lock, every attribute goes to the real state."""

    def __init__(self, state: CreativeState) -> None:
        object.__setattr__(self, "_state", state)

    async def __aenter__(self) -> _Proxy:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def __getattr__(self, name: str) -> object:
        return getattr(self._state, name)

    def __setattr__(self, name: str, value: object) -> None:
        setattr(self._state, name, value)


def _proposal(*texts: str, added: tuple[str, ...] = ()) -> object:
    """A provider answer of «Mejorar mi texto»: one version per text, in approach order."""
    from qualify_api.creative.context_ai import APPROACHES, ContextProposal, ContextVersion

    return ContextProposal(
        versions=tuple(
            ContextVersion(approach=key, text=text)
            for (key, _), text in zip(APPROACHES, texts, strict=False)
        ),
        added_facts=added,
    )


_THREE = (
    "Quiero mostrar la smash doble. Pide por WhatsApp.",
    "Quiero que se vea la smash doble jugosa y dorada.",
    "Quiero contarte que llegó la smash doble.",
)


async def test_mejorar_shows_three_cards_keeps_the_original_and_restores_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """m-25017274: one press = three cards; the field keeps the owner's words until a
    card is chosen, and «Volver a mi texto» brings them back. No creación is spent."""
    from uuid import uuid4

    from . import creative_state as module

    seen: dict[str, object] = {}

    def fake(
        tenant_id: object, brand_id: object, user_id: object, request_key: str, **form: object
    ) -> object:
        seen.update(form)
        return _proposal(*_THREE, added=("2x1",))

    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return uuid4(), uuid4(), uuid4()

    monkeypatch.setattr(module, "enhance_generator_context", fake)
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category("clip")
    state.brief_topic = "smash doble"
    state.brief_content_type = "promotion"
    state.brief_highlights = [{"key": "precio", "value": "20 $"}]
    left = state.creations_left
    await CreativeState.enhance_context.fn(_Proxy(state))

    assert state.brief_topic == "smash doble"  # nothing replaced yet
    assert [v["text"] for v in state.context_versions] == list(_THREE)
    assert [v["label"] for v in state.context_versions] == [
        "Más directa",
        "Más descriptiva",
        "Más cercana",
    ]
    assert seen["text"] == "smash doble" and seen["piece"] == "Clip"
    assert seen["content_type"] == "Promoción" and seen["format"] != ""
    assert seen["previous_versions"] == []
    assert seen["highlights"] == [["precio", "20 $"]]
    assert "2x1" in state.context_enhance_note and not state.context_enhancing
    assert state.creations_left == left  # free
    assert state.context_is_original and not state.context_text_edited

    state.choose_context_version(1)
    assert state.brief_topic == _THREE[1] and state.context_choice == 1
    assert not state.context_is_original and not state.context_text_edited
    state.undo_enhance_context()
    assert state.brief_topic == "smash doble" and state.context_choice == -1
    assert state.context_before_enhance == "smash doble"
    assert len(state.context_versions) == 3  # the cards stay to choose again
    state.choose_context_version(7)  # out of range: nothing happens
    assert state.brief_topic == "smash doble"


async def test_otra_version_asks_from_the_original_with_the_versions_already_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uuid import uuid4

    from . import creative_state as module

    calls: list[dict[str, object]] = []
    answers = [
        _proposal(*_THREE),
        _proposal("Otra directa de la smash", "Otra descriptiva", "Otra cercana"),
        _proposal("Tercera vez directa", "Tercera descriptiva", "Tercera cercana"),
        _proposal("Desde lo editado", "Editado dos", "Editado tres"),
    ]

    def fake(
        tenant_id: object, brand_id: object, user_id: object, request_key: str, **form: object
    ) -> object:
        calls.append(dict(form))
        return answers[len(calls) - 1]

    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return uuid4(), uuid4(), uuid4()

    monkeypatch.setattr(module, "enhance_generator_context", fake)
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category("clip")
    state.brief_topic = "smash doble con papas"
    await CreativeState.enhance_context.fn(_Proxy(state))
    state.choose_context_version(0)

    await CreativeState.enhance_context.fn(_Proxy(state), True)  # «Otra versión»
    assert calls[1]["text"] == "smash doble con papas"  # the original, never the card
    assert calls[1]["previous_versions"] == list(_THREE)
    assert state.context_versions[0]["text"] == "Otra directa de la smash"
    assert state.brief_topic == _THREE[0]  # the chosen card stays until another is picked
    assert state.context_choice == -1

    # «Mejorar mi texto» again on an untouched card is the same round
    await CreativeState.enhance_context.fn(_Proxy(state))
    assert calls[2]["text"] == "smash doble con papas"
    assert len(calls[2]["previous_versions"]) == 6  # type: ignore[arg-type]

    # an edited text starts a new round from the new words
    state.brief_topic = "smash doble con papas y gaseosa"
    assert state.context_text_edited
    await CreativeState.enhance_context.fn(_Proxy(state))
    assert calls[3]["text"] == "smash doble con papas y gaseosa"
    assert calls[3]["previous_versions"] == []
    assert state.context_before_enhance == "smash doble con papas y gaseosa"


async def test_a_failed_otra_version_keeps_the_field_and_the_cards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uuid import uuid4

    from . import creative_state as module

    answers: list[object] = [_proposal(*_THREE)]

    def fake(
        tenant_id: object, brand_id: object, user_id: object, request_key: str, **form: object
    ) -> object:
        if not answers:
            raise RuntimeError("network down")
        return answers.pop(0)

    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return uuid4(), uuid4(), uuid4()

    monkeypatch.setattr(module, "enhance_generator_context", fake)
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category("clip")
    state.brief_topic = "smash doble con papas"
    await CreativeState.enhance_context.fn(_Proxy(state))
    state.choose_context_version(2)
    await CreativeState.enhance_context.fn(_Proxy(state), True)
    assert state.brief_topic == _THREE[2]
    assert [v["text"] for v in state.context_versions] == list(_THREE)
    assert state.context_enhance_error == module._ENHANCE_FAILED
    assert state.context_before_enhance == "smash doble con papas"


async def test_mejorar_writes_a_flyers_scene_and_needs_some_words_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uuid import uuid4

    from . import creative_state as module

    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return uuid4(), uuid4(), uuid4()

    monkeypatch.setattr(
        module,
        "enhance_generator_context",
        lambda *a, **k: _proposal_scene("Escena rica de cerca", "El local", "Una mano"),
    )
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category("image")
    state.ad_scene_prompt = "vaso"
    await CreativeState.enhance_context.fn(_Proxy(state))
    assert state.context_enhance_error != "" and state.ad_scene_prompt == "vaso"
    assert state.context_versions == []
    state.ad_scene_prompt = "un vaso en la barra"
    await CreativeState.enhance_context.fn(_Proxy(state))
    assert state.context_versions[0]["label"] == "El producto de cerca"
    state.choose_context_version(0)
    assert state.ad_scene_prompt == "Escena rica de cerca" and state.brief_topic == ""
    state.choose_category("clip")  # another kind: nothing of the flyer's comes back
    assert state.context_before_enhance == "" and state.context_versions == []


@pytest.mark.asyncio
async def test_the_brief_says_who_wrote_the_scene(monkeypatch: pytest.MonkeyPatch) -> None:
    """m-25192166: what the owner typed is theirs, a card's words are not, whatever they do next."""
    from uuid import uuid4

    from . import creative_state as module

    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return uuid4(), uuid4(), uuid4()

    card, second = "Un vaso de cacao orgánico servido en la barra", "La barra al atardecer"
    cards = iter([(card, "El local", "Una mano"), (second, "Otra", "Otra más")])
    monkeypatch.setattr(
        module, "enhance_generator_context", lambda *a, **k: _proposal_scene(*next(cards))
    )
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category("image")

    def says() -> tuple[object, object]:
        media = state._media_inputs()
        return media["topic_typed"], media["topic_unsure"]

    typed = "Un vaso en la barra. 2x1 hoy. No apto para celíacos."
    state.set_ad_scene_prompt(f" {typed} ")
    assert says() == ([typed], [])
    await CreativeState.enhance_context.fn(_Proxy(state))
    assert says() == ([typed], [])  # the cards alone change nothing

    # a card leaves the offer and the warning out, so they are of no publication
    state.choose_context_version(0)
    assert says() == ([], [card])
    state.set_ad_scene_prompt(f"{card}. No apto para celíacos.")  # one of them back
    assert says() == (["No apto para celíacos."], [f"{card}."])
    state.set_ad_scene_prompt(f"{card}.")  # …and out again
    assert says() == ([], [f"{card}."])
    state.choose_context_version(1)  # another card: nothing of the first one, nor of its edits
    assert says() == ([], [])
    state.undo_enhance_context()
    assert says() == ([typed], [])

    # another round, from an edited card
    state.choose_context_version(0)
    state.set_ad_scene_prompt(f"{card}. Abrimos el domingo.")
    state.choose_category("clip")
    state.choose_category("image")  # the cards went, the text and its author stay
    assert says() == (["Abrimos el domingo."], [f"{card}."])
    await CreativeState.enhance_context.fn(_Proxy(state))
    state.choose_context_version(0)
    assert state.ad_scene_prompt == second and says() == ([], [second])
    state.set_ad_scene_prompt("Un vaso de cacao orgánico en mi casa")  # the first card's words
    assert says() == ([], ["Un vaso de cacao orgánico en mi casa"])
    state.undo_enhance_context()
    assert says() == (["Abrimos el domingo."], [f"{card}."])

    # the text cleared by hand, and a new one
    state.set_ad_scene_prompt("")
    assert says() == ([], [])
    state.set_ad_scene_prompt("Dos arepas en un plato")
    assert says() == (["Dos arepas en un plato"], [])


@pytest.mark.asyncio
async def test_a_text_cleared_takes_its_author_with_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """«Borrar este texto» after «Hacer otra versión de esta»: the next publication is only what is
    typed for it, even in the words of the last one's card."""
    from uuid import uuid4

    from . import creative_state as module

    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return uuid4(), uuid4(), uuid4()

    card = "Un vaso de cacao servido en la barra"
    monkeypatch.setattr(
        module, "enhance_generator_context", lambda *a, **k: _proposal_scene(card, "Otra", "Más")
    )
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    for clear in (CreativeState.clear_carried_text.fn, CreativeState._reset_media_inputs):
        state = CreativeState()
        state.choose_category("image")
        state.set_ad_scene_prompt("Un vaso. 2x1 hoy.")
        await CreativeState.enhance_context.fn(_Proxy(state))
        state.choose_context_version(0)
        state.new_generation()
        media = state._media_inputs()
        assert (media["topic_typed"], media["topic_unsure"]) == ([], [card])
        clear(state)
        media = state._media_inputs()
        assert (media["topic_typed"], media["topic_unsure"]) == ([], [])
        state.set_ad_scene_prompt("Un vaso de cacao")
        media = state._media_inputs()
        assert (media["topic_typed"], media["topic_unsure"]) == (["Un vaso de cacao"], [])


def _proposal_scene(*texts: str) -> object:
    from qualify_api.creative.context_ai import SCENE_APPROACHES, ContextProposal, ContextVersion

    return ContextProposal(
        versions=tuple(
            ContextVersion(approach=key, text=text)
            for (key, _), text in zip(SCENE_APPROACHES, texts, strict=True)
        )
    )


async def test_mejorar_passes_the_user_and_a_key_a_tap_and_shows_the_cap_texts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """m-25367365: the state sends the acting user and one fresh `request_key` per tap; a
    refusal of the cap shows its words and leaves the owner's text; a repeated tap shows
    nothing new."""
    from uuid import uuid4

    from qualify_api.creative import context_ai

    from . import creative_state as module

    user = uuid4()
    outcomes: list[object] = [
        context_ai.ContextRefused(context_ai.DAILY_CAP),
        context_ai.ContextRefused(context_ai.BUDGET_CAP),
        context_ai.ContextRefused(context_ai.REPEATED),
    ]
    sent: list[tuple[object, str]] = []

    def fake(
        tenant_id: object, brand_id: object, user_id: object, request_key: str, **form: object
    ) -> object:
        sent.append((user_id, request_key))
        raise outcomes[len(sent) - 1]  # type: ignore[misc]

    async def ids(self: CreativeState) -> tuple[UUID, UUID, UUID]:
        return _TENANT_ID, _BRAND_ID, user

    monkeypatch.setattr(module, "enhance_generator_context", fake)
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category("clip")
    state.brief_topic = "smash doble con papas"
    await CreativeState.enhance_context.fn(_Proxy(state))
    assert state.context_enhance_error == context_ai.REFUSAL_TEXT[context_ai.DAILY_CAP]
    assert "30 mejoras" in state.context_enhance_error and not state.context_enhancing
    await CreativeState.enhance_context.fn(_Proxy(state))
    assert state.context_enhance_error == context_ai.REFUSAL_TEXT[context_ai.BUDGET_CAP]
    assert not state.context_enhancing
    state.context_enhance_error = ""
    await CreativeState.enhance_context.fn(_Proxy(state))
    assert state.context_enhance_error == ""  # a repeated tap shows nothing new
    assert not state.context_enhancing  # and gives the button back
    assert state.brief_topic == "smash doble con papas" and not state.context_versions
    assert {u for u, _ in sent} == {user}
    assert len({key for _, key in sent}) == 3 and all(key for _, key in sent)


@pytest.mark.parametrize("category,manual_max", [("image", 600), ("clip", 1200)])
@pytest.mark.parametrize("provider_raises", [False, True])
async def test_mejorar_keeps_original_and_explains_the_real_limit(
    monkeypatch: pytest.MonkeyPatch, category: str, manual_max: int, provider_raises: bool
) -> None:
    from qualify_api.creative.context_ai import ContextTooLong

    from . import creative_state as module

    async def ids(self: CreativeState) -> tuple[UUID, UUID, UUID]:
        return _TENANT_ID, _BRAND_ID, _TENANT_ID

    def fake(*args: object, **kwargs: object) -> object:
        if provider_raises:
            raise ContextTooLong(301, 300)
        return _proposal("á" * 301, "é" * 302, added=("No mostrar",))

    monkeypatch.setattr(module, "enhance_generator_context", fake)
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category(category)
    prefix = "Quiero café a las 8:30, #Oferta y el símbolo ⭐."
    original = prefix + "á" * (manual_max - len(prefix))
    state._set_context_text(original)
    setter_calls: list[str] = []
    monkeypatch.setattr(
        CreativeState, "_set_context_text", lambda self, value: setter_calls.append(value)
    )

    await CreativeState.enhance_context.fn(_Proxy(state))

    assert state._user_topic_text() == original
    assert len(state._user_topic_text()) == manual_max
    assert setter_calls == []
    assert state.context_versions == [] and state.context_before_enhance == ""
    # UX review 2026-11-04 B3: what happened and what to do, no character counts
    assert "demasiado larga" in state.context_enhance_error
    assert "dejamos tu texto como estaba" in state.context_enhance_error
    assert not any(ch.isdigit() for ch in state.context_enhance_error)
    assert state.context_enhance_note == ""
    assert state.context_enhancing is False


@pytest.mark.parametrize("category,manual_max", [("image", 600), ("clip", 1200)])
@pytest.mark.parametrize("proposed_chars", [299, 300])
async def test_mejorar_accepts_299_or_300_without_changing_requested_unicode(
    monkeypatch: pytest.MonkeyPatch, category: str, manual_max: int, proposed_chars: int
) -> None:
    from . import creative_state as module

    async def ids(self: CreativeState) -> tuple[UUID, UUID, UUID]:
        return _TENANT_ID, _BRAND_ID, _TENANT_ID

    prefix = "Café 中文 ⭐ #Oferta @Image1 8:30 -20 % «sí» "
    proposed = prefix + "á" * (proposed_chars - len(prefix))
    seen: dict[str, object] = {}

    def fake(*args: object, **kwargs: object) -> object:
        seen.update(kwargs)
        return _proposal(proposed, "x" * 301)  # the overlong one is not shown

    monkeypatch.setattr(module, "enhance_generator_context", fake)
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category(category)
    original_prefix = "Quiero café con mi símbolo ⭐"
    original = original_prefix + "á" * (manual_max - len(original_prefix))
    state._set_context_text(original)

    await CreativeState.enhance_context.fn(_Proxy(state))
    assert [v["text"] for v in state.context_versions] == [proposed]
    state.choose_context_version(0)

    assert state._user_topic_text() == proposed
    assert len(state._user_topic_text()) == proposed_chars
    assert seen["text"] == original
    assert state.context_enhance_error == ""
    state.undo_enhance_context()
    assert state._user_topic_text() == original
    assert len(state._user_topic_text()) == manual_max


def test_the_version_cards_read_in_spanish_on_one_column() -> None:
    from .content_generator import (
        ENHANCE_AGAIN_LABEL,
        ENHANCE_HINT,
        ENHANCE_LABEL,
        ENHANCE_PICK_TITLE,
        ENHANCE_RESTORE_LABEL,
        ENHANCE_USE_LABEL,
        _context_ai_tools,
        _context_suggestions,
    )

    # m-25249767: the versions live in «Qualify te sugiere»; the field keeps the way back
    rendered = str(_context_suggestions())
    for text in (ENHANCE_LABEL, ENHANCE_HINT, ENHANCE_PICK_TITLE, ENHANCE_AGAIN_LABEL):
        assert text in rendered or json.dumps(text) in rendered, text
    assert ENHANCE_USE_LABEL in rendered or json.dumps(ENHANCE_USE_LABEL) in rendered
    assert ENHANCE_RESTORE_LABEL in str(_context_ai_tools())
    assert "No gasta creaciones" in ENHANCE_HINT
    # UX review: no promised count, the new button name, a polite live region
    assert "tres" not in ENHANCE_HINT and ENHANCE_AGAIN_LABEL == "Ver otras versiones"
    assert "polite" in rendered and "context_text_edited" in rendered


async def _three_cards(monkeypatch: pytest.MonkeyPatch, *answers: object) -> CreativeState:
    from uuid import uuid4

    from . import creative_state as module

    queue = list(answers) or [_proposal(*_THREE, added=("2x1",))]

    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return uuid4(), uuid4(), uuid4()

    monkeypatch.setattr(module, "enhance_generator_context", lambda *a, **k: queue.pop(0))
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category("clip")
    state.brief_topic = "smash doble con papas"
    await CreativeState.enhance_context.fn(_Proxy(state))
    assert len(state.context_versions) == 3
    return state


@pytest.mark.parametrize("how", ["review_in_drafts", "start_clean"])
async def test_the_next_piece_never_shows_the_last_pieces_cards(
    monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """Code review m-25017274: a piece sent on (Borradores or a clean start) takes its
    cards, its original and «Ver otras versiones» with it. The created case is
    `test_submit_success_forgets_the_cards_in_source`."""
    state = await _three_cards(monkeypatch)
    state.choose_context_version(0)
    if how == "review_in_drafts":
        state.review_in_drafts()
    else:
        state._start_clean()
    assert state.context_versions == [] and state.context_before_enhance == ""
    assert state._context_shown == [] and state.context_enhance_note == ""
    assert state.context_chosen == -1


def test_submit_success_forgets_the_cards_in_source() -> None:
    """The success branch of `submit_brief_form` resets the cards with the topic."""
    import inspect

    source = inspect.getsource(CreativeState.submit_brief_form.fn)
    reset = source.index('self.brief_topic = ""')
    assert "self._forget_context_versions()" in source[reset : reset + 200]


async def test_an_edit_hides_the_cards_and_drops_the_mark(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from . import creative_state as module

    state = await _three_cards(monkeypatch)
    assert "en alguna de estas versiones" in state.context_enhance_note
    assert state.context_enhance_note.startswith(module._ENHANCE_ADDED_VERSIONS)
    spec = state.choose_context_version(1)
    assert spec is not None and state.context_chosen == 1
    # live 2026-11-13: scrollIntoView left the field under the sticky header; the
    # script aligns it under `.q-page-header` in the box that scrolls, and never focuses
    script = str(spec)
    assert module.CONTEXT_FIELD_ID in script and "q-page-header" in script
    assert "scrollBy" in script and "scrollIntoView" not in script and "focus" not in script
    state.brief_topic = _THREE[1] + " y gaseosa"
    assert state.context_chosen == -1 and state.context_text_edited


async def test_the_rounds_memory_keeps_only_what_is_sent_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from qualify_api.creative.context_ai import PREVIOUS_VERSIONS_SENT

    answers = [
        _proposal(*(f"Versión {n}-{k} de la smash doble" for k in range(3))) for n in range(5)
    ]
    state = await _three_cards(monkeypatch, *answers)
    for _ in range(4):
        await CreativeState.enhance_context.fn(_Proxy(state), True)
    assert len(state._context_shown) == PREVIOUS_VERSIONS_SENT
    assert state._context_shown[-1] == "Versión 4-2 de la smash doble"


def test_the_clips_middle_images_are_named_on_the_summary() -> None:
    """Review 2026-10-20: what sits between the first and last file is a reference, and
    the summary says what that needs before Generar."""
    state = CreativeState()
    state.choose_category("clip")
    state.clip_images = [{"key": "uploads/t/a.jpg", "name": "a", "source": "upload"}]
    state.clip_videos = [{"key": "uploads/t/v.mp4", "name": "v", "source": "upload"}]
    state._sync_clip_frames()
    # a third file in the middle is a reference, and the summary says what that needs
    state.clip_images = [
        *state.clip_images,
        {"key": "uploads/t/b.jpg", "name": "b", "source": "upload"},
    ]
    state.clip_sequence = ["uploads/t/a.jpg", "uploads/t/b.jpg", "uploads/t/v.mp4"]
    state._sync_clip_frames()
    assert state._media_inputs()["clip_image_keys"] == ["uploads/t/b.jpg"]
    state.gen_step = len(state.gen_views) - 1  # the summary, as ?paso=N
    rows = {row["label"]: row for row in state.gen_summary}
    # draft 9808559f: no hedge about a setting the owner never sees
    assert rows["Fotos del medio"]["value"].startswith("Las fotos del medio no abren ni cierran")
    assert "avanzado" not in rows["Fotos del medio"]["value"]


def test_the_piece_review_says_etiquetas_not_hashtags() -> None:
    """CREAR-7 (m-24849133): the owner reads «Etiquetas»; the «#» of each tag stays."""
    from .creative_pages import _hashtags_field

    rendered = str(_hashtags_field())
    assert "Etiquetas" in rendered
    assert "Sin etiquetas todav" in rendered
    assert "Escribe una etiqueta" in rendered
    assert "Hashtags" not in rendered
    assert "hashtags todav" not in rendered and "Escribe un hashtag" not in rendered
    assert "por ejemplo: shawarma" in rendered


def test_the_tag_suggestions_agree_with_etiquetas() -> None:
    """CREAR-7 UX review: the suggestions card speaks of «etiquetas» in the feminine."""
    from .creative_pages import draft_assistant

    rendered = str(draft_assistant())
    assert "Etiquetas para tu texto" in rendered
    assert "Sugeridas para tu texto" not in rendered and "Sugerir con IA" not in rendered
    assert "Sugeridos" not in rendered
    assert "de nicho" not in rendered and "La IA" not in rendered
    # m-25032581 (UX review): the group heading speaks like the explanation above it
    assert "De nicho" not in rendered and "De tu tipo de negocio" in rendered
    assert "Locales y de marca" not in rendered and "De tu zona y tu marca" in rendered


def test_each_ai_idea_opens_its_reason_by_touch_and_keyboard() -> None:
    """m-25032581 (UX review): the reason is not only a `title` (never shown on a phone):
    a real button next to each chip, with an accessible name, opens it in a popover."""
    from .creative_pages import draft_assistant

    rendered = str(draft_assistant())
    assert 'className:"q-rv-chip-why",type:"button"' in rendered
    assert "Por qu\\u00e9 te sugerimos #" in rendered  # the compiled JS escapes «é»
    assert "RadixThemesPopover.Trigger" in rendered


async def test_the_parts_card_writing_the_story_forgets_the_cards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Re-review m-25017274: «Proponerme las partes» overwrites «Qué decir»; cards written
    for the old text go with it."""
    from .parts_start_state import apply_to_creative

    state = await _three_cards(monkeypatch)
    assert apply_to_creative(state, story="Combo para pedir hoy", entries=[], provenance=None)
    assert state.brief_topic == "Combo para pedir hoy"
    assert state.context_versions == [] and state.context_before_enhance == ""


def test_the_way_back_outlives_the_cards_and_the_notice_does_not() -> None:
    """Re-review: «Volver a mi texto» hangs on the original alone (it stays after an
    edit hides the cards); the added-data notice names «estas versiones», so it hides
    with them."""
    from .content_generator import _context_ai_tools, _context_suggestions

    panel = str(_context_suggestions())
    assert "Volver a mi texto" not in panel
    rendered = str(_context_ai_tools())
    assert "Volver a mi texto" in rendered and "context_before_enhance" in rendered
    # the note sits among the cards, which hide once the text is edited
    note = panel.index("context_enhance_note")
    assert "context_text_edited" in panel[:note]


def test_the_scene_field_says_the_price_goes_on_the_image() -> None:
    """m-25017274 UX review, m-25042541: the help says where prices go; the example no longer names
    a label (it invited printed text into the scene)."""
    from .content_generator import _section_topic

    rendered = str(_section_topic())
    help_text = (
        "Qué se ve, dónde y cómo se siente. Es lo único obligatorio. Si tu producto tiene "
        "precio, lo ponemos en la imagen."
    )
    assert help_text in rendered or json.dumps(help_text) in rendered
    assert "la etiqueta de frente" not in rendered
    assert "sosteniendo el vaso a la altura del pecho, de frente, con el local" in rendered


def test_volver_a_mi_texto_sits_under_the_field() -> None:
    """UX review: right under the field, so it is in view after a card is chosen; the
    cards themselves are in the panel since m-25249767."""
    from .content_generator import ENHANCE_RESTORE_LABEL, _section_topic

    rendered = str(_section_topic())
    assert rendered.index("q-context-field") < rendered.index(ENHANCE_RESTORE_LABEL)
    assert "choose_context_version" not in rendered


async def test_no_surviving_version_keeps_the_text_and_remembers_the_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """m-25017274 review: when every scene version showed text the owner reads «Tu texto
    quedó igual…», and the next press sends the rejected ones as texts not to repeat."""
    from uuid import uuid4

    from qualify_api.creative.context_ai import ContextNoUsableVersion

    from . import creative_state as module

    calls: list[dict[str, object]] = []
    rejected = ("Se ve el precio $22.000.", "Un cartel al fondo.")

    def fake(
        tenant_id: object, brand_id: object, user_id: object, request_key: str, **form: object
    ) -> object:
        calls.append(dict(form))
        if len(calls) == 1:
            raise ContextNoUsableVersion("no usable version proposed", rejected)
        return _proposal_scene("Plano cerrado", "La barra", "Una mano")

    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return uuid4(), uuid4(), uuid4()

    monkeypatch.setattr(module, "enhance_generator_context", fake)
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category("image")
    state.ad_scene_prompt = "un shawarma sobre la barra del local"
    await CreativeState.enhance_context.fn(_Proxy(state))
    assert state.context_enhance_error == module._ENHANCE_TIMED_OUT
    assert state.ad_scene_prompt == "un shawarma sobre la barra del local"
    assert state.context_versions == []

    await CreativeState.enhance_context.fn(_Proxy(state))
    assert calls[1]["previous_versions"] == list(rejected)
    assert len(state.context_versions) == 3
    assert state._context_rejected == [] and set(rejected) <= set(state._context_shown)


async def test_dropped_versions_of_a_shown_press_are_never_asked_for_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uuid import uuid4

    from qualify_api.creative.context_ai import SCENE_APPROACHES, ContextProposal, ContextVersion

    from . import creative_state as module

    calls: list[dict[str, object]] = []

    def fake(
        tenant_id: object, brand_id: object, user_id: object, request_key: str, **form: object
    ) -> object:
        calls.append(dict(form))
        return ContextProposal(
            versions=(
                ContextVersion(approach=SCENE_APPROACHES[0][0], text=f"Plano cerrado {len(calls)}"),
            ),
            rejected=(f"Cartel {len(calls)}",),
        )

    async def ids(self: CreativeState) -> tuple[object, object, object]:
        return uuid4(), uuid4(), uuid4()

    monkeypatch.setattr(module, "enhance_generator_context", fake)
    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    state = CreativeState()
    state.choose_category("image")
    state.ad_scene_prompt = "un shawarma sobre la barra del local"
    await CreativeState.enhance_context.fn(_Proxy(state))
    await CreativeState.enhance_context.fn(_Proxy(state), True)
    assert calls[1]["previous_versions"] == ["Plano cerrado 1", "Cartel 1"]
