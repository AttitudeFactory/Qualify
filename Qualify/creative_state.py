"""Reflex state for the Brand Content Engine screens (design §6).

Custody rules inherited from `connections_state.py` / `publishing_state.py`:

- Holds only whitelisted `creative_vm` dataclasses, never ORM rows or service records.
- The active tenant comes from `AuthState.session_tenant_id` (set only by login) and is
  parsed through `tenant.tenant_uuid` immediately before it reaches the provider.
- Every provider call is blocking (SQLAlchemy is synchronous here), so state events run
  them off the event loop with `asyncio.to_thread` inside `background=True` handlers.
- The upload handler (`handle_photo_upload`) is FOREGROUND on purpose: Reflex forbids
  `background=True` on a handler that receives `list[rx.UploadFile]` (same constraint
  `publishing_state.py` documents). It only writes the bytes locally — quick local I/O.

Polling (§6.6): `poll_draft` backs off 1s → 2s → 4s, caps at 5s, and gives up at 5
minutes with an explicit timeout state — an infinite spinner is a lie about the system.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import os
import re
import time
import urllib.parse
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import reflex as rx
from pydantic import ValidationError
from qualify_api.catalog.read import price_label
from qualify_api.catalog.service import CatalogError, UnknownProduct
from qualify_api.creative.brand_references import BrandReferenceError
from qualify_api.creative.campaigns import InvalidCampaignName, clean_name
from qualify_api.creative.clip_avatar import ClipAvatarRefused
from qualify_api.creative.context_ai import (
    PREVIOUS_VERSIONS_SENT,
    PROPOSAL_MAX_CHARS,
    ContextNoUsableVersion,
    ContextTooLong,
)
from qualify_api.creative.creations import NotEnoughCreations
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.left_out import check_after_swap
from qualify_api.creative.owner_uploads import served_upload_tenant
from qualify_api.creative.part_extend import extend_available as part_extend_available
from qualify_api.creative.parts import (
    ParentTextCapReached,
    ParentTextMissing,
    PartNeedsDescription,
    PartsOverBudget,
    PartsUnavailable,
)
from qualify_api.creative.placement_ai import placement_enabled
from qualify_api.creative.plan_blocks import ClipBlocks
from qualify_api.creative.queue_visibility import CANCEL_NOT_AVAILABLE, QueueCancellationUnavailable
from qualify_api.creative.service import (
    ApprovalBlocked,
    BrandNotReady,
    DraftEditConflict,
    DraftExpired,
    NothingToFinish,
    RouteBlockedByPolicy,
    UnknownDraft,
    UnknownVariant,
)
from qualify_api.creative.voice_service import NotProposed, UnknownBrandKit, UnknownVersion
from qualify_api.stock.keys import is_stock_key
from qualify_creative.ad_destination import AD_CTA_LABELS, AdCTA
from qualify_creative.creations import (
    CreationNotOffered,
    CreationPrice,
    is_presenter_request,
    load_weights,
    weight_for_request,
)
from qualify_creative.enums import (
    BriefIntent,
    BriefObjective,
    ContentFormat,
    ContentKind,
    ContentType,
    DraftStatus,
    objective_for_level,
)
from qualify_creative.scene_plan import ScenePlanError
from qualify_creative.schemas import (
    BUSINESS_PERK_MAX_CHARS,
    BUSINESS_PERKS_MAX,
    CLIP_IMAGE_ROLES,
    HIGHLIGHT_KEY_MAX,
    HIGHLIGHT_VALUE_MAX,
    HIGHLIGHTS_MAX,
    MAX_BRAND_ELEMENTS,
    MAX_PRODUCT_IMAGES,
    PART_DESCRIPTION_MAX,
    PRESENTER_DESCRIPTIONS,
    VideoPartPlan,
)
from sqlalchemy.exc import SQLAlchemyError

from . import (
    ai_block_vm,
    clip_avatar_vm,
    clip_editor_vm,
    clip_gallery_vm,
    clip_joins_vm,
    clip_photos_vm,
    clip_refs_vm,
    clip_texts_vm,
    edit_sequence,
    editor_idea_vm,
    left_out_provider,
    left_out_vm,
    part_editor_provider,
    part_editor_vm,
    parts_start_vm,
    photo_upload_vm,
    reel_parts_vm,
    reel_wait_provider,
    reel_wait_vm,
    upload_preview_provider,
    upload_preview_state,
)
from . import editor_preview_contract as editor_contract
from .ask_more_vm import PREVIEWS as EXHAUSTED_PREVIEWS
from .ask_more_vm import VIDEOS as EXHAUSTED_VIDEOS
from .ask_more_vm import exhausted_kind, exhausted_text
from .auth_state import AuthState, brand_tenant_id
from .campaign_provider import (
    COLOR_LABELS,
    NEW_CAMPAIGN,
    NO_CAMPAIGN,
    CampaignOptionVM,
    apply_post_choice,
    brand_campaign_options,
    suggested_color,
)
from .campaign_provider import error_message as campaign_error_message
from .catalog_provider import product_price_label, update_product_price
from .catalog_vm import (
    IDEAS_MODE,
    IDEAS_RETURN_PATH,
    VARIATIONS_MODE,
    create_mode_from_query,
    product_id_from_query,
)
from .creative_provider import (
    FINAL_POLL_WINDOW_SECONDS,
    ClipPlacementRead,
    PartsPreviewsShort,
    acting_user_id,
    approval_videos,
    approve_draft,
    approve_draft_version,
    approve_voice,
    brand_character,
    brand_cta_patterns,
    brand_media,
    brand_pieces,
    brand_readiness,
    business_kind,
    cancel_draft_queue,
    catalog_products,
    clip_avatar_kinds,
    clip_avatar_reads,
    clip_placement_advice,
    clip_text_look,
    configured_video_engine,
    creations_balance,
    default_brand_id,
    draft_detail,
    draft_queue,
    edit_variant,
    enhance_generator_context,
    final_video_state,
    finish_gallery,
    list_drafts,
    load_kit_form,
    load_piece_sounds,
    load_voice_screen,
    make_piece_sound_reference,
    parts_queue_on,
    piece_sound_limits,
    piece_sound_seconds_left,
    preview_brief_prompt,
    preview_draft_version,
    propose_voice,
    recreate_draft,
    recreate_note,
    regeneration_creations,
    reject_draft,
    retry_final,
    route_options_for,
    save_kit,
    submit_brief,
    submit_clip_blocks_brief,
    submit_parts_brief,
    template_blocker,
    voice_options,
)
from .creative_vm import (
    APPROVE_VERSION_LABEL,
    AUDIENCE_NONE,
    AUDIENCE_SUMMARY_LABEL,
    AUDIENCE_SUMMARY_NO_PRICE,
    CAPTION_LIMIT,
    CATEGORY_OPTIONS,
    CREATING_LABEL,
    CTA_SUGGESTIONS,
    FINAL_POLL_CONTINUE,
    FINAL_POLL_DONE,
    FINAL_POLL_FAILED,
    FINAL_READY_NOT_READY,
    FINAL_READY_TEXT,
    HASHTAG_LIMIT,
    HOOK_LIMIT,
    KIND_LABELS,
    PRESENTER_TOO_LONG,
    PRICE_CHANGED_ELSEWHERE,
    SHORT_ADVICE_SIMPLER,
    VIDEO_DRAFT,
    VIDEO_TOO_LONG,
    VIDEO_TYPE_LABELS,
    CopyVariantVM,
    DraftSummaryVM,
    DraftVM,
    HashtagIdeaVM,
    KitFormVM,
    ReadinessVM,
    RouteOptionVM,
    VoiceProposalVM,
    add_phrase,
    approval_notice,
    approval_videos_notice,
    audience_hides_price,
    audience_options,
    audience_value,
    best_ideas_button_label,
    best_ideas_to_add,
    caption_hashtag_suggestions,
    caption_keywords,
    catalog_price_edit,
    content_type_options,
    creations_left_label,
    creations_use_notice,
    cta_list,
    final_pending_note,
    final_poll_step,
    finish_gallery_cost_note,
    format_ctas,
    format_hashtags,
    hashtag_count_label,
    hashtag_list,
    hashtags_over_notice,
    highlight_notes,
    is_catalog_price_fact,
    is_price_fact,
    mark_best_ideas,
    needs_brand_fix,
    not_enough_creations_text,
    parse_owner_price,
    perks_count_label,
    phrase_list,
    prefill_price_fact,
    presenter_fallback_text,
    previews_left_label,
    previews_short_text,
    price_kept_text,
    price_synced_text,
    price_unreadable_text,
    price_write_failed_text,
    refresh_price_fact,
    remove_phrase,
    renewal_day_label,
    rules_hint,
    seen_label,
    video_seconds_use_notice,
    videos_short_text,
)
from .gallery_state import schedule_readiness
from .gen_gallery_pick_vm import (
    product_removed_note,
    product_seed_note,
    ref_uploads_left_text,
    slot_held_text,
)
from .generation_state import GenerationState
from .generator_summary_vm import (
    CLIP_MIDDLE_NOTE,
    CLIP_SUBTITLES_SUMMARY,
    REPLICA_OWN_TOPIC_EMPTY,
    brand_resources_text,
    campaign_hint,
    clip_references_text,
    flyer_photos_text,
    logo_in_scene_text,
    logo_placement_text,
    source_reel_href,
    source_reel_text,
)
from .pending_state import PendingState
from .pinterest_vm import selected_sources
from .planner_provider import load_gallery, times_published
from .planner_vm import history_help, history_word
from .process_token import PROCESS
from .r2_media import VIEW_TTL_SECONDS, is_r2_key, issue_view_path
from .reel_replication import (
    REPLICA_TEXT_OFF,
    REPLICA_TEXT_ON,
    cta_lines,
    has_reel_video,
    replication_context,
    source_reel_provenance,
)
from .reels_ideas_vm import IDEAS_BACK_LABEL
from .stock_provider import (
    StockUnavailable,
    kit_search_queries,
    stock_available,
)
from .stock_provider import import_image as import_stock_image
from .stock_provider import import_video as import_stock_video
from .stock_provider import search_from_kit as search_stock_from_kit
from .stock_provider import search_images as search_stock_images
from .tenant import tenant_uuid
from .ui import timeline_vm
from .ui.steps import go_to_step, settle_step, step_entry_script, step_settle_script
from .ui.steps_vm import DIR_BACK, DIR_NEXT, STEP_PARAM, parse_step_param, step_url
from .ui.tokens import pinned_header_js
from .upload_images import (
    PHOTO_MAX_BYTES,
    PhotoBusy,
    PhotoTooBig,
    PhotoUnreadable,
    is_photo_name,
    normalize_photo_when_free,
)
from .upload_names import safe_upload_name
from .upload_store import UploadNotKept, refusal_text, save_upload, save_upload_bytes

logger = logging.getLogger(__name__)

#: What a handler that may chain others returns: one event, several, or none.
_Events = list[rx.event.EventHandler | rx.event.EventSpec] | rx.event.EventSpec | None


#: CREAR-6: aligns `#q-cr-view` just under the sticky page header as it is drawn at that
#: moment (R7, UX review 6: with `scroll-margin-top` alone the option's title stayed under
#: the header on a phone) — in whichever box scrolls; `smooth` false only corrects a top
#: that ended under the header (the header may change height as the option opens).
_ALIGN_VIEW_JS = (
    "const align = (smooth) => {"
    " const view = document.getElementById('q-cr-view'); if (!view) return;"
    " let box = view.parentElement;"
    " while (box && box !== document.body && !(/(auto|scroll)/.test("
    "getComputedStyle(box).overflowY) && box.scrollHeight > box.clientHeight)) {"
    " box = box.parentElement; }"
    " const scroller = box && box !== document.body ? box : document.scrollingElement;"
    " const head = " + pinned_header_js("view.closest('main')") + ";"
    " const floor = head ? head.getBoundingClientRect().bottom : 0;"
    " const delta = view.getBoundingClientRect().top - floor - 8;"
    " if (smooth || delta < 0) {"
    " scroller.scrollBy({top: delta, behavior: smooth ? 'smooth' : 'auto'}); }"
    " };"
)


def _scroll_to_view() -> rx.event.EventSpec:
    """CREAR-6 (UX review): on a phone the options are one column taller than the
    screen, so what opens when one is chosen is below it — bring the centre
    (`#q-cr-view`) into sight, its title clear of the sticky header (`_ALIGN_VIEW_JS`).
    On a wide screen the centre is beside the panel: no-op."""
    return rx.call_script(
        "if (window.matchMedia('(max-width: 899px)').matches) {"
        f" {_ALIGN_VIEW_JS}"
        " setTimeout(() => align(true), 120); setTimeout(() => align(false), 700); }"
    )


def _scroll_field_into_view(element_id: str) -> rx.event.EventSpec:
    """m-25017274 (live 2026-11-13): after a «Mejorar mi texto» card is tapped the view
    stayed on the cards. `rx.scroll_to` is `scrollIntoView(true)`: it puts the field's
    top at the top of the box that scrolls (`main.q-panel` on a phone), i.e. UNDER the
    sticky page header. Same alignment as `_ALIGN_VIEW_JS` for `#q-cr-view`, which works
    in production: find the box that really scrolls, put the field just under the
    header, smoothly, then correct once after the new text re-rendered. No focus: on a
    phone that would open the keyboard over the field."""
    return rx.call_script(
        "(() => { const align = (smooth) => {"
        f" const field = document.getElementById({json.dumps(element_id)});"
        " if (!field) return;"
        " let box = field.parentElement;"
        " while (box && box !== document.body && !(/(auto|scroll)/.test("
        "getComputedStyle(box).overflowY) && box.scrollHeight > box.clientHeight)) {"
        " box = box.parentElement; }"
        " const scroller = box && box !== document.body ? box : document.scrollingElement;"
        " const head = " + pinned_header_js("field.closest('main')") + ";"
        " const floor = head ? head.getBoundingClientRect().bottom : 0;"
        " const delta = field.getBoundingClientRect().top - floor - 12;"
        " const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;"
        " if (smooth || Math.abs(delta) > 4) {"
        " scroller.scrollBy({top: delta, behavior: smooth && !calm ? 'smooth' : 'auto'}); }"
        " };"
        " setTimeout(() => align(true), 60); setTimeout(() => align(false), 600); })()"
    )


#: UI-3: «Deshacer» after «Quitar» — the keyboard lands on it (UX review).
REEL_PART_UNDO_ID = "reel-part-undo"
#: UI-3: a part's «Antes» / «Después» (`…-<key>`): the keyboard stays on it after a move.
#: UI-3 round 15: a part's card (`…-<key>`): after ←/→ the focus stays on it.
REEL_PART_CARD_ID = "reel-part-card"


def _focus_by_id(element_id: str) -> rx.event.EventSpec:
    """Put the keyboard on `element_id` once it is drawn."""
    return rx.call_script(f"setTimeout(() => document.getElementById('{element_id}')?.focus(), 60)")


def _clear_part_query_script(raw: object) -> str:
    """Normalize a cold/guarded part address without a mounted editor script or
    changing its step. A newer part address must remain untouched."""
    if isinstance(raw, list | tuple):
        raw = raw[0] if raw else ""
    return (
        "(() => { const u = new URL(window.location.href);"
        f" if (u.searchParams.get('parte') !== {json.dumps(str(raw))}) return;"
        " u.searchParams.delete('parte');"
        " window.history.replaceState({...window.history.state, qPartEntry:false}, '',"
        " u.pathname + u.search + u.hash); })();"
    )


def _with_scroll(events: _Events) -> _Events:
    """`events` followed by `_scroll_to_view`."""
    if events is None:
        return [_scroll_to_view()]
    if isinstance(events, list):
        return [*events, _scroll_to_view()]
    return [events, _scroll_to_view()]


_NO_SESSION = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."
_NO_BRAND = "Este negocio no tiene ninguna marca provisionada todavía."
_NO_USER = "Este negocio no tiene ningún usuario al que atribuir la acción."
_DB_ERROR = "Algo falló de nuestro lado. Inténtalo de nuevo en un momento."
_KIT_SAVED = "Tu marca quedó guardada."
_KIT_INVALID = "Revisa los campos del kit: "
_NO_KIT_TO_PROPOSE = (
    "Todavía no sabemos lo suficiente de tu marca para proponer cómo habla. "
    "Complétala primero en Tu marca."
)
_STALE_PROPOSAL = "Esa propuesta ya no está vigente. Recargamos el estado real."
_BRIEF_NOT_READY = (
    "Completa tu marca (colores, logo y forma de hablar) para que todo salga con tu estilo."
)
_ROUTE_BLOCKED = (
    "Tu marca no permite crear la imagen de esa forma. Elige otra opción para la imagen."
)
# ImagePolicy.reason_for's fallback says the same thing again: never append it.
_ROUTE_BLOCKED_DEFAULT_DETAIL = "No habilitada para esta marca."


def route_blocked_text(detail: str) -> str:
    """What the owner reads when the brand's image policy refuses a route."""
    detail = (detail or "").strip()
    if not detail or detail == _ROUTE_BLOCKED_DEFAULT_DETAIL:
        return _ROUTE_BLOCKED
    return f"{_ROUTE_BLOCKED} {detail}"


#: NAV-11 (m-24849129): the brief's own refusal is an English invariant ("a template needs
#: at least one product photo"), so the owner reads this and the log keeps the detail.
_BRIEF_INVALID = (
    "Falta algo para crear esta publicación. Revisa lo que elegiste y vuelve a intentarlo."
)
#: «Potenciar con IA» (§ request 2026-10-20): what the operator reads around it.
_ENHANCE_MIN_CHARS = 8
#: The animated avatar with nothing in the Brand Kit to make its character from.
_NO_BRAND_CHARACTER = (
    "Tu marca todavía no tiene con qué crear el personaje animado. Complétala y vuelve."
)
_ENHANCE_TOO_SHORT = "Escribe primero unas palabras sobre lo que quieres: la IA parte de ellas."
_ENHANCE_FAILED = "No pudimos mejorar tu texto ahora mismo. Inténtalo de nuevo en un momento."
_ENHANCE_STALE = "Cambiaste el texto mientras tanto. Vuelve a pulsar «Mejorar mi texto»."
_ENHANCE_ADDED = "Revisa estos datos, que la IA añadió y no venían de ti: "
#: m-25017274 (UX review): the same notice, saying they are in one of the cards.
_ENHANCE_ADDED_VERSIONS = (
    "Revisa estos datos, que la IA añadió y no venían de ti, en alguna de estas versiones: "
)
#: The context field's id: a chosen card scrolls it into view.
CONTEXT_FIELD_ID = "q-context-field"
#: m-25017274: what each card is called, by the approach `context_ai` wrote it with.
_CONTEXT_APPROACH_LABELS = {
    "directa": "Más directa",
    "descriptiva": "Más descriptiva",
    "cercana": "Más cercana",
    "producto": "El producto de cerca",
    "lugar": "El lugar",
    "momento": "Un momento",
}
#: UI-6: the refusals of `qualify_api.creative.parts` whose `.text` is the owner's
#: Spanish — the only exception texts the parts' actions show.
_PARTS_REFUSALS = (
    PartsUnavailable,
    ParentTextMissing,
    PartNeedsDescription,
    PartsOverBudget,
    ParentTextCapReached,
)
#: Where a replica's guidance starts in the topic (`_effective_topic`).
_REPLICA_MARKER = "\n\n— Contexto de replicación (segundo plano) —\n"
_ENHANCE_TIMED_OUT = (
    "No pudimos mejorar tu texto esta vez. Tu texto quedó igual: puedes crear así o "
    "intentarlo de nuevo."
)
#: «Mejorar mi texto» gives the button back after this long (UX review 2026-11-03).
ENHANCE_TIMEOUT_SECONDS = 60
#: Tokens of the enhancements alive in THIS process: a token missing here after a
#: reload or a reconnect is a run that died with the server.
_ENHANCE_RUNNING: set[str] = set()
#: The flyer's scene field takes this much (its text area's `max_length`).
_SCENE_MAX_CHARS = 600
_UPLOAD_FAILED = "No se pudo leer la foto subida. Intenta con otro archivo."


def _photo_size_problem(upload: Any, name: str) -> str:
    """m-25017273: a photo over `PHOTO_MAX_BYTES` that reached the server anyway (the
    picker refuses it first, but a browser can be bypassed) — the owner's sentence, or
    "" when it fits. Measured on the spooled file, never read into memory."""
    size = getattr(upload, "size", None)
    if not isinstance(size, int):
        fileobj = upload.file
        here = fileobj.tell()
        size = fileobj.seek(0, 2)
        fileobj.seek(here)
    if size > PHOTO_MAX_BYTES:
        return photo_upload_vm.SERVER_TOO_HEAVY_TEXT.format(name=name)
    return ""


#: The clip's middle images are references, not frames. Every clip with references is
#: made on the reference model (`QUALIFY_SEEDANCE_REFERENCE_MODEL`, which always has a
#: default), so the old «si no está activado, se omiten» described a setting the owner
#: never sees and that is never off — draft 9808559f, 2026-11-03. One wording with the
#: form's «Orden del clip» (review 2026-11-04).
_CLIP_MIDDLE_NOTE = CLIP_MIDDLE_NOTE
#: An animated slide takes one photo and one video: what its drop zone left out.
_SLIDE_MEDIA_EXTRA = (
    "Una diapositiva animada usa una foto y un video: subimos el primero de cada uno."
)
_UPLOAD_REQUIRED = "Esta ruta trabaja sobre tu foto: súbela antes de enviar el encargo."
_TOPIC_REQUIRED = "Cuéntanos qué quieres en la publicación: es lo único obligatorio."
_SCENE_REQUIRED = "Describe la escena de la imagen: es lo único obligatorio."
_VOICES_DOWN = "No pudimos cargar las voces. Inténtalo de nuevo."

#: `ContentKind` values that can be chosen today — all five since the template engine
#: landed (plan-mvp-plantillas-remotion.md, 2026-10-05).
_ENABLED_KINDS = (
    "creator_script",
    "avatar_video",
    "animated_avatar_video",
    "static_flyer",
    "template",
    "carousel",
    "clip",
)
#: The generator's options since 2026-10-14 (Guion · Clip · Galería · Flyer · Plantilla ·
#: Ad). Clip ("video") has its types — the two avatar kinds. «Ad» is the template kind
#: rendering its Reel (it was a type within Video until 2026-10-14); «Plantilla» is the
#: same kind rendering one still (feed or story).
GEN_CATEGORIES = ("script", "video", "clip", "image", "template", "carousel", "ad")
#: The options that take a reference clip before their context (§ request 2026-10-14).
REFERENCE_CATEGORIES = ("video", "ad", "clip")
#: The two that take ONE reference clip on the brief (`reference_video_key`); the clip
#: takes its own set — frames, images, videos, audio (`clip_*`).
_SINGLE_REFERENCE_CATEGORIES = ("video", "ad")
#: A clip's references, as Seedance 2.x takes them (frames count among the images).
CLIP_MAX_IMAGES = 9
CLIP_MAX_VIDEOS = 3
#: The audios a clip takes as references.
CLIP_MAX_AUDIOS = 3
#: The lengths a clip can be asked for (§ request 2026-10-23: «que empiece desde 5 seg»).
#: Founder, 2026-10-24: a generated video is 5 or 10 s; v3 (VE-21) charges its own seconds
#: from the month's video seconds; 15 s is not offered
#: (`pesos-creaciones-v2` → `videos.offered_seconds`).
CLIP_DURATIONS = ("5", "10")
#: What a photo taken from the catalog product is called in the editor.
_CATALOG_PHOTO = "Foto de la Galería"
#: What a file of a stock inspiration is called in the editor (§ 2026-10-19: «stock» is
#: «inspiración» for the operator).
_INSPIRATION = "Inspiración"
#: The generator's slots that take a file (§ request 2026-10-14), each with its type
#: and whether it holds several; each shows the tabs «Galería» · «Subir» · «Piezas».
_PICKER_TARGETS: dict[str, tuple[str, bool]] = {
    "products": ("image", True),
    "reference": ("video", False),
    "clip_images": ("image", True),
    "clip_videos": ("video", True),
    "part_images": ("image", True),
    "part_videos": ("video", True),
    "slide": ("image", False),
    #: § request 2026-10-19: the common background (flyer, avatar, gallery) and an
    #: animated slide's motion reference take files from a picker too
    "background": ("image", False),
    "slide_reference": ("video", False),
    #: § request 2026-10-20: an animated slide's ONE picker, images and videos together
    #: in every tab — an image is the slide's photo, a video its motion reference
    "slide_media": ("mixed", False),
    #: m-24985141 round 14 (Deivid, «Uno para todo»): each slide's style — a guide
    "slide_style": ("image", False),
    #: round 13: the avatar's references — photos and its one reference video
    "avatar_refs": ("mixed", True),
    #: m-25143472: «Mostrar a la IA»'s choice (`clip_ref_pending`), photos and videos —
    #: the reused selectors pick into it, «Agregar N fotos» puts it on the tracks
    "ref_photo": ("image", True),
    "ref_video": ("video", True),
}
#: m-25143472: the picker targets of the reference tracks (`clip_refs_vm.PICK_TARGETS`).
REF_PICK_TARGETS = tuple(clip_refs_vm.PICK_TARGETS.values())
#: A mixed slot's file goes to the single-type slot of its type.
_MIXED_SLOTS: dict[str, dict[str, str]] = {
    "slide_media": {"image": "slide", "video": "slide_reference"},
    "avatar_refs": {"image": "products", "video": "reference"},
}


def inspiration_hit_ref(media: str, choice_id: str) -> str:
    """An inspiration hit's reference across searches: `image|pixabay:10` (an image and
    a video bank may share an id)."""
    return f"{media}|{choice_id}"


#: A picker's tabs, in order (m-24985141, Deivid): «Tus productos» (`catalog`) · «Tu
#: Galería» (`gallery`) · «Subir» · «Publicaciones» (`pieces`) · «Inspiración» — and
#: Pinterest where it applies.
_PICKER_TABS = ("catalog", "gallery", "upload", "pieces", "inspiration", "pinterest")
#: m-24985141: the media drawer's targets — the Clip's references, the product alone (the
#: side panel's «Producto» row on a kind with no slot) and every slot of `_PICKER_TARGETS`.
MEDIA_DRAWER_CLIP = "clip"
MEDIA_DRAWER_PRODUCT = "product"
#: The Clip drawer's tabs (the same sources, every kind of file at once).
CLIP_SOURCE_TABS = ("catalog", "gallery", "upload", "pieces", "inspiration")
PINTEREST_IMAGE_TARGETS = ("products", "background", "slide", "slide_media", "clip_images")
#: m-25143472: where a Pin's image can go — the slots, and «Mostrar a la IA»'s photos (a
#: Pin's image only guides the AI; it never goes into a slot's own list).
PINTEREST_TARGETS = (*PINTEREST_IMAGE_TARGETS, "ref_photo")
#: The slots whose picker can search inspiration — every one (§ requests 2026-10-19:
#: Flyer, Avatar's product photos and reference video too); the licence guard
#: (`qualify_api.stock.guard`) allows stock in all of them.
_INSPIRATION_TARGETS = (
    "products",
    "reference",
    "clip_images",
    "clip_videos",
    "slide",
    "background",
    "slide_reference",
    "slide_media",
    "slide_style",
    "avatar_refs",
    "ref_photo",
    "ref_video",
)
#: The slots with no «Tus productos» tab (the catalog holds products, not places or
#: motion): they open on «Tu Galería».
_NO_CATALOG_TARGETS = ("background", "slide_reference")
#: Live bug 2026-11-04: in a gallery the common background and the open slide each keep
#: the hits of their own «Inspiración» search (a tap goes where it was made); elsewhere
#: (flyer, avatar, clip) the slots still share the hits on screen, as before.
_OWN_HITS_TARGETS = ("background", "slide", "slide_media")
_OWN_HITS_KIND = "carousel"


def _own_key(target: str, media: str) -> str:
    """The key a picker's grid reads in `inspiration_own_shown`: its images or videos."""
    return f"{target}|{media}"


#: UX review 2026-11-04 (D5): each gallery grid says what it is for, and its box what to
#: search. A slide's results are the OPEN slide's own: slide 2 never shows slide 1's.
INSPIRATION_FOR_BACKGROUND = "Para el fondo de todo el carrusel"
INSPIRATION_FOR_SLIDE = "Para la diapositiva {n}"
INSPIRATION_KIT_WORDS = "palabras de tu marca"
INSPIRATION_PLACEHOLDERS: dict[str, str] = {
    "background": "Busca un lugar: cocina, playa, ciudad de noche…",
    "slide": "Busca tu producto o una escena: hamburguesa, mesa servida…",
    "slide_media": "Busca tu producto o una escena: hamburguesa, mesa servida…",
}
#: D1/D2: a gallery picker's own search that found nothing says so in its own grid —
#: typed words, or the Brand Kit's (then «escribe qué buscas», never «deja la caja vacía»).
INSPIRATION_NONE_TYPED = {
    "image": "No encontramos imágenes sin personas con esas palabras. "
    "Prueba con otras, por ejemplo «cocina» o «mesa».",
    "video": "No encontramos videos sin personas con esas palabras. Prueba con otras.",
}
INSPIRATION_NONE_KIT = {
    "image": "Con las palabras de tu marca no encontramos imágenes sin personas. "
    "Escribe qué buscas, por ejemplo «cocina».",
    "video": "Con las palabras de tu marca no encontramos videos sin personas. "
    "Escribe qué buscas, por ejemplo «cocina».",
}


def inspiration_label(base: str, typed: str | None) -> str:
    """A gallery grid's line: what it is for, and — after its own search — the words
    that brought it (`typed` "" = the Brand Kit's; None = no search of its own yet)."""
    if typed is None:
        return base
    return f"{base}: «{typed}»" if typed else f"{base}: {INSPIRATION_KIT_WORDS}"


def inspiration_none(media: str, typed: str) -> str:
    """The empty grid of a gallery picker whose own search found nothing."""
    return (INSPIRATION_NONE_TYPED if typed else INSPIRATION_NONE_KIT)[media]


def _own_scopes(brief_kind: str, slides: list[dict[str, str]], selected: int) -> dict[str, str]:
    """Each gallery picker → where its own hits live: the background is one for the
    whole gallery; a slide's picker is the OPEN slide's, by its uid (stable through a
    reorder). Outside a gallery, none — those slots share the hits."""
    if brief_kind != _OWN_HITS_KIND:
        return {}
    scopes = {"background": "background"}
    if slides:
        index = max(0, min(selected, len(slides) - 1))
        uid = slides[index].get("uid") or str(index)
        scopes["slide"] = f"slide@{uid}"
        scopes["slide_media"] = f"slide_media@{uid}"
    return scopes


def _gallery_grids(
    brief_kind: str,
    slides: list[dict[str, str]],
    selected: int,
    hits: dict[str, list[dict[str, str]]],
    typed: dict[str, str],
    searching: str,
) -> dict:
    """What the gallery pickers on screen show (pure, so the computed vars and the tests
    share it): `shown` «target|media» → own hits, `empty` → the «no encontramos» of an
    own search with none, `labels` target → its line, `searching` the target whose own
    search runs."""
    scopes = _own_scopes(brief_kind, slides, selected)
    shown: dict[str, list[dict[str, str]]] = {}
    empty: dict[str, str] = {}
    labels = dict.fromkeys(_OWN_HITS_TARGETS, "")
    running = ""
    if scopes:
        index = max(0, min(selected, len(slides) - 1)) if slides else 0
        slide_line = INSPIRATION_FOR_SLIDE.format(n=index + 1)
    for target, scope in scopes.items():
        words: str | None = None
        for media in ("image", "video"):
            key = f"{scope}|{media}"
            if key not in hits:
                continue
            words = typed.get(key, "")
            shown[_own_key(target, media)] = hits[key]
            if not hits[key]:
                empty[_own_key(target, media)] = inspiration_none(media, words)
        base = INSPIRATION_FOR_BACKGROUND if target == "background" else slide_line
        labels[target] = inspiration_label(base, words)
        if searching and searching == scope:
            running = target
    return {"shown": shown, "empty": empty, "labels": labels, "searching": running}


def _default_clip_role(source: str) -> str:
    """A clip reference image's first role: a piece already made is a look to borrow;
    a catalog photo or an upload, the product (§ 2026-10-14)."""
    return "style" if source in ("pieces", "inspiration") else "product"


#: The kinds that compose product photos, so the catalog product's own ride along.
_CATALOG_PHOTO_KINDS = ("template", "static_flyer", "avatar_video", "animated_avatar_video")
VIDEO_TYPES = ("avatar_video", "animated_avatar_video")
_CATEGORY_KIND = {
    "script": "creator_script",
    "video": "avatar_video",
    "image": "static_flyer",
    "template": "template",
    "carousel": "carousel",
    "ad": "template",
    "clip": "clip",
}
#: The carousel's slides (§ request 2026-10-09): where each comes from, what it prints,
#: how long a video lasts — the editor's values, `CarouselSlide`'s fields.
_SLIDE_SOURCES = ("generated", "animated")
#: What a slide may carry printed (§ 2026-10-14): nothing or the title — the hook. The
#: «Botón de acción» left: the scene already holds the button, and the post its CTA.
_SLIDE_TEXTS = ("none", "hook")
#: An animated slide's length — the editor's choices and what `set_slide_field` keeps.
SLIDE_SECONDS = ("5", "10")
_CAROUSEL_MIN = 2
_CAROUSEL_MAX = 10
#: The gallery (§ request 2026-10-14): exactly three slides, one video at most, no
#: closing slide.
_GALLERY_SLIDES = 3
_GALLERY_MAX_VIDEOS = 1
_GALLERY_ONE_VIDEO = "Un carrusel lleva como máximo 1 video: cambia la otra diapositiva primero."
#: The presenter has no library (Seedance 2026-10-07, OmniHuman 2026-10-16): «Mujer» /
#: «Hombre» are a described synthetic person like «Personalizado», with this description.
_PRESENTERS = PRESENTER_DESCRIPTIONS
#: The formats each template use renders — ONE output, the one of this format.
_TEMPLATE_FORMATS = {
    # «Video publicitario» (§ 2026-10-13): the template's video in every placement — a
    # Story video is the Reel's 9:16, a feed video is shown at its 4:5 / 1:1 shape
    "video": (
        ContentFormat.REELS_9_16,
        ContentFormat.STORY_9_16,
        ContentFormat.FEED_4_5,
        ContentFormat.FEED_1_1,
    ),
    # «Con plantilla»: the still, in the feed and story — a Reel is a video, not this
    "template": (ContentFormat.FEED_4_5, ContentFormat.FEED_1_1, ContentFormat.STORY_9_16),
}
#: The Flyer is an image (§ request 2026-10-21, «me genera un video cuando selecciono
#: reel»): the feed and the story, never a Reel — which would animate the still into a
#: video (`MediaProducer._ad_reel`, added 2026-10-13). The kind still accepts a Reel, so
#: a flyer stored that way opens and regenerates as it was asked.
_FLYER_FORMATS = (ContentFormat.FEED_4_5, ContentFormat.FEED_1_1, ContentFormat.STORY_9_16)
#: Copy options per piece (§ request 2026-10-08): only a real creator's script offers
#: several — it has no media made from one of them; every other kind asks for ONE until
#: the angles engine exists.
_SCRIPT_OPTIONS = 3
#: The template's photos (`promo_producto`, photos.min): asked for in its own section,
#: not discovered on Generar. The ad image takes one (§ request 2026-10-08).
_TEMPLATE_MIN_PHOTOS = 2
#: The voices' genders, as the voice options carry them.
_GENDERS = ("female", "male")
_OBJECTIVES = frozenset(o.value for o in BriefObjective)
_INTENTS = frozenset(i.value for i in BriefIntent)
#: When a piece lands (§ request 2026-10-09): what the toast says, and what the
#: browser's own notification says when the tab is in the background.
_GEN_READY_TOAST = "Tu publicación está lista. Revísala en Crear publicación o en Por aprobar."
_GEN_FAILED_TOAST = "No se pudo crear la publicación. El detalle está en Crear publicación."
_DRAFT_READY_TOAST = "Tu nueva versión está lista. Revísala en Por aprobar."
_DRAFT_FAILED_TOAST = "No se pudo crear la nueva versión. El detalle está en Por aprobar."
_ASK_NOTIFICATIONS_JS = (
    "if (window.Notification && Notification.permission === 'default') "
    "{ Notification.requestPermission(); }"
)


def _notify_js(title: str, body: str) -> str:
    """The browser's notification — only when the tab is NOT in front (the toast covers
    the rest), and only if the operator allowed it."""
    return (
        "if (document.hidden && window.Notification && Notification.permission === 'granted') "
        f"{{ new Notification({title!r}, {{body: {body!r}}}); }}"
    )


def _generation_done_events(outcome: str, source: str = "generator") -> list[rx.event.EventSpec]:
    """What the app says when a piece lands: `outcome` is "ready" or "failed"; `source`
    is "generator" (a piece from /create) or "draft" (a draft regenerated in Borradores,
    § pendientes-generador-contenido.md §5)."""
    texts = {
        ("generator", "ready"): _GEN_READY_TOAST,
        ("generator", "failed"): _GEN_FAILED_TOAST,
        ("draft", "ready"): _DRAFT_READY_TOAST,
        ("draft", "failed"): _DRAFT_FAILED_TOAST,
    }
    text = texts[(source, outcome)]
    toast = rx.toast.success if outcome == "ready" else rx.toast.error
    return [
        toast(text, duration=8000),
        rx.call_script(_notify_js("Qualify", text)),
        # m-24973458: the menu's «Crear publicación» ring drops now, not on its next read
        GenerationState.refresh,
    ]


#: The generator's numbered sections, in order, under «¿Qué creamos?» (§ request
#: 2026-10-08: one view with sections replaced the step-by-step wizard). `presenter`
#: only applies to the two avatar kinds; «Reglas» is a folded, unnumbered extra.
GENERATOR_SECTIONS = ("topic", "channel", "presenter", "details")


#: The publication's page shows «Ya probada» / «Por probar» only once it is approved —
#: that is when the owner decides whether to repeat it (UX review, m-24842981).
_HISTORY_STATUSES: frozenset[str] = frozenset(
    {DraftStatus.APPROVED.value, DraftStatus.STAGED.value, DraftStatus.PUBLISHED.value}
)


async def _read_reel_wait(
    tenant_id: UUID, analysis_id: UUID, products: tuple[str, ...], *, blocks: bool = False
) -> tuple[reel_wait_vm.ReelWait, list[dict[str, Any]], list[dict[str, Any]]] | None:
    """One tick of the analysis wait (UI-2): its status and, once `ok`, the plan's parts
    (UI-3: the entries `reel_parts_vm` lists; their count is «Encontramos {n} partes»)
    and — `blocks`, ED-06 with `QUALIFY_CLIP_AI_PARTS` on — the same plan as the editor's
    blocks (`reel_wait_provider.reel_blocks`; [] when it does not fit: the list follows).
    None when the read itself failed (a pool timeout, a database blip): the poll keeps
    what it showed and tries again (`_REEL_POLL_MAX_FAILURES`). A row that is gone
    (status None) or an `ok` without its analysis fails closed at once; the log keeps the
    exception type only."""
    try:
        status = await asyncio.to_thread(reel_wait_provider.analysis_status, tenant_id, analysis_id)
        wait = reel_wait_vm.from_status(status)
        if wait.phase != reel_wait_vm.PHASE_PLANNING:
            return wait, [], []
        entries = await asyncio.to_thread(
            reel_wait_provider.reel_plan, tenant_id, analysis_id, products
        )
    except Exception as exc:  # noqa: BLE001 — retried; the owner never sees a crash
        logger.warning("reel analysis wait failed: %s", type(exc).__name__)
        return None
    if entries is None:
        return reel_wait_vm.failed_error(), [], []
    laid = None
    if blocks:
        try:
            laid = await asyncio.to_thread(
                reel_wait_provider.reel_blocks, tenant_id, analysis_id, products
            )
        except Exception as exc:  # noqa: BLE001 — the list of always, never a wait failure
            logger.warning("reel plan as blocks unreadable: %s", type(exc).__name__)
            laid = None
    # as it came: `reel_blocks`' ops carry how much of the reel they follow (m-25143223)
    return reel_wait_vm.ready(len(entries)), entries, laid or []


async def _fetch_left_out(
    state: Any,
    tenant_id: UUID,
    token: int,
    analysis_id: UUID,
    products: tuple[str, ...],
    used: Any,
) -> None:
    """m-25143223: «Lo que quedó fuera del reel» read off the event loop (one database
    read, then the server's pure contract — nothing paid) and stored under the state's
    lock, unless another request came meanwhile (`_clip_left_out_token`). A failed read
    is the tab's «Intentar de nuevo»; the log keeps the exception type only."""
    try:
        spans = await asyncio.to_thread(
            left_out_provider.left_out_rows, tenant_id, analysis_id, used, products
        )
    except Exception as exc:  # noqa: BLE001 — the tab says it; the owner never sees a crash
        logger.warning("left-out stretches unreadable: %s", type(exc).__name__)
        spans = None
    async with state:
        state._clip_left_out_store(token, spans)


async def _history_texts(tenant_id: UUID, draft_id: UUID) -> tuple[str, str]:
    """(«Ya probada» / «Por probar», its help) for the publication's page (m-24842981).
    A failed read hides the line — it never blocks the review."""
    try:
        count = await asyncio.to_thread(times_published, tenant_id, draft_id)
    except Exception as exc:  # noqa: BLE001 — an extra line, not the page
        logger.warning("draft history read failed: %s", type(exc).__name__)
        return "", ""
    if count is None:
        return "", ""
    return history_word(count), history_help(count)


def _is_carousel(draft: DraftVM | None) -> bool:
    """A piece whose media is more than one image (an ad image's slides), or a carousel
    kind's slides — images and videos alike (§ 2026-10-09)."""
    if draft is None:
        return False
    images = sum(1 for item in draft.media if item.media_type == "image")
    return images > 1 or sum(1 for item in draft.media if item.is_slide) > 1


def _next_slide(draft: DraftVM | None, index: int) -> int:
    """The slide after `index`, wrapping to the first. A video slide holds the carousel
    still (§ 2026-10-09): the tick would cut it every 4 s — the arrows move on."""
    total = len(draft.media) if draft is not None else 0
    if not total:
        return 0
    if 0 <= index < total and draft.media[index].media_type == "video":  # type: ignore[union-attr]
        return index
    return (index + 1) % total


def _role_of(role: str, key: str) -> str:
    """A photo's `product_image_roles` value: «Estilo» → "composition", «Producto» →
    "product"; with no category of its own, as `scene_plan.product_photos` reads it — a
    stock photo is a guide."""
    if role == "style":
        return "composition"
    if role == "product":
        return "product"
    return "composition" if "/stock/" in key else "product"


def _ordered(items: list[dict[str, str]], order: list[str]) -> list[dict[str, str]]:
    """`items` in `order` (by key); the ones it does not know keep their place after."""
    at = {key: n for n, key in enumerate(order)}
    known = sorted((i for i in items if i["key"] in at), key=lambda i: at[i["key"]])
    return [*known, *(i for i in items if i["key"] not in at)]


def where_text(slides: list[int]) -> str:
    """Where a photo shows: «En la 1», «En la 1 y la 3», «En la 1, la 2 y la 4» — or
    «Sin diapositiva»."""
    if not slides:
        return "Sin diapositiva"
    parts = [f"la {n}" for n in slides]
    said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " y " + parts[-1]
    return f"En {said}"


def _new_slide(source: str, *, text: str = "none") -> dict[str, str]:
    """One editor row of a generated or animated slide. Its product photo is its own
    (§ 2026-10-09: uploaded in the slide, not in a list for the whole carousel)."""
    return {
        # stable through a reorder: what `assets/slide-drag.js` tells the slides apart by
        "uid": uuid4().hex[:8],
        "source": source,
        "scene": "",
        "photo_key": "",
        "photo_name": "",
        "background": "1",
        "text": text,
        "seconds": "5",
        "key": "",
        "label": "",
        "view": "",
        "media_type": "image" if source == "generated" else "video",
        # an animated slide's motion reference (§ 2026-10-19): followed, never shown
        "ref_key": "",
        "ref_name": "",
        # an animated slide with the sound the video model makes (§ 2026-10-23): off
        "audio": "",
    }


def _finish_note(quote: tuple[int, int, int, str, int, int, int] | None) -> str:
    """«Crear las que faltan»'s cost note from `regeneration_creations`' quote — the same
    price the backend charges: its creations (`quote[0]`) and its vistas previas, one
    per animated slide (`quote[4]`). None (no quota wired — an unlimited plan, the quota
    off — or no price) says nothing."""
    return finish_gallery_cost_note(quote[0], quote[4]) if quote is not None else ""


def _is_video_slide(slide: dict[str, str]) -> bool:
    """An animated slide, or a reused piece that is a video."""
    return slide.get("source") == "animated" or slide.get("media_type") == "video"


def _default_slides() -> list[dict[str, str]]:
    """What a new carousel opens on: no slides (§ request 2026-10-12 — it used to open
    on a generated cover and an animated slide). The operator adds each one from «+»;
    only the closing CTA slide is on by default."""
    return []


def _slide(draft: DraftVM | None, index: int) -> int:
    """`index` kept within the piece's slides."""
    last = len(draft.media) - 1 if draft is not None else 0
    return max(0, min(int(index), max(last, 0)))


#: Each category's title, as the kind picker shows it.
_CATEGORY_TITLES = {key: title for key, title, _, _ in CATEGORY_OPTIONS}


def generator_views(category: str, kind: str) -> list[str]:
    """The views (sections) of `category`/`kind`, in the order of the four steps
    (`generator_steps`, CREAR-2 m-24848530): what the piece shows (Avatar's types, the
    references, the presenter, the kind's own section), then what it says («topic», with
    «Datos clave» behind its «Más opciones»), then how it is published («channel», with
    «Campaña» behind its own «Más opciones»), and the «Resumen» where Crear is."""
    head = ["avatar_type"] if category == "video" else []
    # § request 2026-10-20: an avatar's reference video is asked in «Guion y fondo»,
    # not in a view of its own; «Ad» and Clip keep theirs
    if category in REFERENCE_CATEGORIES and category != "video":
        head.append("reference")
    own = [s for s in generator_sections(kind) if s not in ("topic", "channel")]
    return [*head, *own, "topic", "rules", "channel", "campaign", "summary"]


#: CREAR-2 (m-24848530): the wizard is four short steps — ① Qué mostrar ② Qué decir
#: ③ Cómo la quieres ④ Revisa y crea. Each view (section) belongs to one step; what a
#: kind cannot do without is always in step 1, never behind «Más opciones».
GENERATOR_STEPS = ("show", "say", "how", "review")
#: ED-01: where the effects' preview loops live (`assets/effects/<id>/v<n>/`).
_ASSETS_ROOT = Path(__file__).resolve().parent.parent / "assets"
GENERATOR_STEP_LABELS = {
    "show": "Qué mostrar",
    "say": "Qué decir",
    "how": "Cómo la quieres",
    "review": "Revisa y crea",
}
_STEP_OF_VIEW = {
    "avatar_type": "show",
    "reference": "show",
    "presenter": "show",
    "details": "show",
    "topic": "say",
    # UX review: the price, a discount, what to say or avoid are what the piece says
    "rules": "say",
    "channel": "how",
    "campaign": "how",
    "summary": "review",
}
#: The optional views, each folded under its step's «Más opciones»: «Datos clave» in
#: step 2, «Campaña» in step 3.
OPTIONAL_VIEWS = ("rules", "campaign")
#: A summary row's view with this suffix lives behind step 1's «Más opciones» (an
#: avatar's reference video and brand resources).
SHOW_MORE_SUFFIX = ":more"


#: ED-06 (m-25026636, D-E4 signed): on a video whose step 1 is «Arma tu video», the
#: context and «Datos clave» live in the editor's general panel — so «Qué decir» has no
#: view and the video walks 3 steps («Arma tu video · Cómo la quieres · Revisa y crea»).
_EDITOR_STEP_OF_VIEW = {**_STEP_OF_VIEW, "topic": "show", "rules": "show"}


def generator_steps(
    category: str, kind: str, *, editor: bool = False
) -> list[tuple[str, list[str]]]:
    """The steps of `category`/`kind`: `(step, its views)` in order. A step with no
    view for this kind (the creator's script shows nothing of its own) is skipped, so
    «Paso N de M» counts only real steps (N6). `editor` (ED-06): the Clip's step 1 is
    «Arma tu video», which holds the context — only the video types (a Clip) skip «Qué
    decir»; Imagen, Carrusel and Avatar keep their 4 steps whatever it says."""
    views = generator_views(category, kind)
    step_of = _EDITOR_STEP_OF_VIEW if editor and _is_video_type(category, kind) else _STEP_OF_VIEW
    steps = [(step, [v for v in views if step_of.get(v) == step]) for step in GENERATOR_STEPS]
    return [(step, step_views) for step, step_views in steps if step_views]


def _is_video_type(category: str, kind: str) -> bool:
    """ED-06: the types whose context moves into the editor — the Clip («Arma tu video»)."""
    return category == "clip" and kind == "clip"


def generator_step_of(category: str, kind: str, view: str, *, editor: bool = False) -> int:
    """The index of the step that holds `view` (-1 when this kind has no such view)."""
    for index, (_step, views) in enumerate(generator_steps(category, kind, editor=editor)):
        if view in views:
            return index
    return -1


#: The step bar's label of each view; «details» is named after the kind.
_VIEW_LABELS = {
    "avatar_type": "Tipo de avatar",
    "reference": "Referencia",
    "topic": "Contexto",
    "channel": "Publicación",
    "presenter": "Presentador",
    "rules": "Datos clave",
    "campaign": "Campaña",
    "summary": "Resumen",
}
_DETAILS_LABELS = {
    "creator_script": "Guion",
    "static_flyer": "Anuncio",
    "template": "Fotos",
    "carousel": "Diapositivas",
}


def generator_view_label(view: str, kind: str) -> str:
    if kind == "clip" and view in ("reference", "details"):
        return "Referencias" if view == "reference" else "Fotogramas"
    if view == "details":
        return _DETAILS_LABELS.get(kind, "Guion y fondo")
    return _VIEW_LABELS.get(view, view)


def generator_sections(kind: str) -> list[str]:
    """The sections `kind` shows, in order. The ad image's context is its scene (§
    requests 2026-10-08/20: asked in «Contexto» like every other kind's). The gallery
    builds its slides before saying where it is published (§ request 2026-10-15)."""
    # § request 2026-10-20: the animated avatar has no «Presentador» view — its character
    # (and voice) are chosen right under «Avatar animado», in «Tipo de avatar»
    has_presenter = kind == "avatar_video"
    # the carousel says what it is about in «topic»; its slides are its details. A clip's
    # frames are applied from its references and a script's length is asked in
    # «Publicación» (§ 2026-10-14), so neither has a «details» view any more
    sections = [
        section
        for section in GENERATOR_SECTIONS
        if (section != "presenter" or has_presenter)
        and (section != "details" or kind not in ("clip", "creator_script"))
    ]
    if kind == "carousel":
        sections.remove("details")
        sections.insert(sections.index("channel"), "details")
    return sections


#: The Brand Kit's list fields edited as pills: pill-input key → the `kit_*` attr that
#: stores the list (one value per line, the format the kit form and the brief/brandboard
#: proposals already use).
_KIT_PILL_FIELDS = {
    "do": "kit_do_examples",
    "dont": "kit_dont_examples",
    "cta": "kit_cta_patterns",
    "banned": "kit_banned_words",
    "claims": "kit_forbidden_claims",
    "perks": "kit_business_perks",
}
#: The lists the kit itself caps (`qualify_creative.schemas`): pill key → (how many
#: values, how many characters each). The editor holds the owner to them as they type,
#: so what is saved is what they see — the kit would otherwise trim it silently.
KIT_PILL_LIMITS: dict[str, tuple[int, int]] = {
    "perks": (BUSINESS_PERKS_MAX, BUSINESS_PERK_MAX_CHARS),
}


def _is_caption_rule(message: str) -> bool:
    """A brand rule about the publication's text: the raw fidelity message names the
    caption, the Spanish one («El texto de la publicación tiene…») names the text."""
    low = message.lower()
    return "caption" in low or "texto de la publicación" in low


def _pill_items(text: str) -> list[str]:
    """A newline-joined kit list as its non-empty, trimmed values."""
    return [line.strip() for line in text.splitlines() if line.strip()]


#: The lengths a script / avatar video can be asked for (§ request 2026-10-23: from 5 s);
#: the brief validates the same set (`qualify_creative.schemas.DURATIONS_SECONDS`).
DURATIONS = ("5", "10", "15", "30", "45", "60")
#: CREAR-5 (`pesos-creaciones-v2`, founder 2026-10-24): a presenter is offered and priced
#: at 5, 10, 15 and 30 s only; 45 and 60 s carry no weight and are never offered.
_PRESENTER_LENGTHS = (
    "Un video con presentador dura 5, 10, 15 o 30 segundos: elige una de esas duraciones."
)
_FORMAT_LABELS = {
    "feed_4_5": "Publicación 4:5",
    "feed_1_1": "Publicación cuadrada 1:1",
    "reels_9_16": "Reel (video corto) 9:16",
    "story_9_16": "Historia 9:16",
}
#: What the result view says while the piece is being made, per kind — generic, with
#: no vendor or model (§ request 2026-10-08).
_GEN_WAITING = {
    "creator_script": "Escribiendo tu guion…",
    "avatar_video": "Creando tu video. Puede tardar unos minutos…",
    "animated_avatar_video": "Creando tu video. Puede tardar unos minutos…",
    "static_flyer": "Creando tu imagen, ya casi está…",
    "template": "Creando tu publicación, ya casi está…",
    "carousel": "Armando tu carrusel. Si lleva un video, puede tardar unos minutos…",
}
_TEMPLATE_PHOTO_REQUIRED = (
    "Una plantilla trabaja sobre fotos reales: necesita al menos 2 (las del producto del "
    "catálogo cuentan)."
)
_CATALOG_ERROR = "No pudimos leer el catálogo. Puedes seguir subiendo tus fotos."
_STOCK_OFF = "La inspiración no está disponible ahora mismo."
_STOCK_NO_KIT = "Tu marca aún no dice qué vendes. Escribe qué buscas, por ejemplo «hamburguesa»."
#: A shared search that found nothing (a gallery picker's own search says it in its own
#: grid instead: `INSPIRATION_NONE_*`, UX review 2026-11-04 D1/D2).
_STOCK_NO_IMAGES = "No encontramos imágenes sin personas. Prueba otras palabras."
_STOCK_NO_VIDEOS = "No encontramos videos sin personas. Prueba otras palabras."
_TEMPLATE_BLOCKED = "No podemos hacer esta publicación con plantilla: "
_GEN_POLL_SECONDS = 3.0
#: An AI avatar plus its render can take many minutes; the draft's reaper is 20.
_GEN_POLL_BUDGET_SECONDS = 20 * 60
#: UI-2 (m-24921076): the analysis wait reads its status every 3 s (backend handoff §3)
#: and gives up after 20 min with the owner away (the wait mounting again restarts it).
_REEL_POLL_SECONDS = 3.0
_REEL_POLL_BUDGET_SECONDS = 20 * 60
#: A live loop ticks every 3 s (a read may take a few more): past this, its mark is stale.
_REEL_POLL_STALE_SECONDS = 30.0
#: Reads that fail in a row (not a missing row) before the wait gives up on the reel.
_REEL_POLL_MAX_FAILURES = 3
#: The mounted wait says it is still on screen this often (a browser-side `rx.moment`);
#: closing the tab or a lost connection does not reliably unmount it, so the poll stops
#: once no heartbeat came for `_REEL_CLIENT_GONE_SECONDS`.
REEL_WAIT_HEARTBEAT_MS = 15 * 1000
_REEL_CLIENT_GONE_SECONDS = 45.0
#: This server process: a poll mark left in the (persisted) state by another process —
#: one that restarted — never counts as a live loop.
_PROCESS_ID = uuid4().hex
_MAX_PRODUCTS = 10
#: m-24985141 round 11 (Deivid): the kinds whose photos are ONE list with a category
#: («Producto» / «Fondo» / «Estilo»), like the Clip. The template keeps its photos.
REF_LIST_KINDS = ("static_flyer", "avatar_video", "animated_avatar_video")
#: Only one photo can be the place (the background).
REF_ONE_PLACE_NOTE = "Ahora esta es la foto de fondo. La anterior quedó como Estilo."
#: Round 14: the open slide's elements → their drawer slot.
_SLIDE_DRAWER_TARGETS = {
    "photo": "slide",
    "style": "slide_style",
    "motion": "slide_reference",
    "background": "background",
}
#: The slots of one file whose drawer closes once it holds the file chosen.
_CLOSE_ON_PICK = ("slide", "slide_style", "slide_reference", "background")
#: A carousel's slides use more entries than the brief takes (re-review, round 16).
CAROUSEL_TOO_MANY = (
    "Tu carrusel usa más de 10 fotos contando Foto y Estilo de cada diapositiva. Quita "
    "alguna para crearlo."
)
#: `product_confirm`'s value for «take the product out».
_REMOVE_PRODUCT = "-"
#: The step a video's parts live on («Qué mostrar»; m-24985141: no product step before it).
_PARTS_STEP = 1
#: m-24985141: the side panel's «Producto» row button (the drawer gives it the focus back).
PRODUCT_ROW_ID = "create-product-row"
#: The media drawer's title by slot (the Clip's is `clip_gallery_vm.PICK_LABEL`).
_MEDIA_DRAWER_TITLES = {
    "products": "Tus fotos",
    "reference": "Video de referencia",
    "background": "Fondo",
    "slide_media": "Foto y video de la diapositiva",
    "slide": "Foto de la diapositiva",
    "slide_style": "Estilo de la diapositiva",
    "slide_reference": "Movimiento de la diapositiva",
    "avatar_refs": "Referencias",
}
#: How long a read of the brand's pieces is shown before it is read again: before
#: `issue_view_path` would stop reusing its tokens (15 min left of `VIEW_TTL_SECONDS`).
PIECE_VIEWS_FRESH_SECONDS = VIEW_TTL_SECONDS - 15 * 60


def upload_served(key: str) -> bool:
    """The upload route (`/_upload/<key>`, `upload_route.py`) serves this key: a local key
    (an old upload, the catalog's `uploads/{tenant}/catalog/…`) or an owner upload in R2
    (`t/{tenant}/uploads/…` — every upload since CM-9 and every file the Galería copied —
    or a copied old piece `t/{tenant}/generated-local/…`;
    `owner_uploads.served_upload_tenant`). Any other R2 key needs a `/r2media` path."""
    return bool(key) and (not is_r2_key(key) or served_upload_tenant(key) is not None)


#: The slots of several files and how many each holds: their «Inspiración» search stays
#: open until they are full (live test 2026-11-03: «Hasta 3» closed after the first).
INSPIRATION_SLOT_LIMITS = {
    "products": _MAX_PRODUCTS,
    "clip_images": CLIP_MAX_IMAGES,
    "clip_videos": CLIP_MAX_VIDEOS,
}
_NOT_REJECTABLE = (
    "Esta publicación ya no se puede descartar: ya fue descartada o aprobada. "
    "Actualiza la página para ver su estado."
)
# m-24820842: «Crear las que faltan» on a gallery that is no longer failed
_GALLERY_NOT_FAILED = (
    "Este carrusel ya se está creando o ya está listo. Actualiza la página para ver su estado."
)
# m-24854881: what happened and what to do next; the way back sits right above it.
_DRAFT_GONE = (
    "No encontramos esta publicación: puede que se haya borrado o que el enlace esté "
    "incompleto. Vuelve atrás para ver las demás."
)
_NOT_EDITABLE = (
    "Esta publicación ya no se puede editar: se está preparando, ya salió o falló. "
    "No se guardó ningún cambio."
)
_VARIANT_REQUIRED = "Elige una variante antes de aprobar."
_POLL_TIMEOUT = (
    "Lleva más de 5 minutos sin terminar. Vuelve en un rato: en Por aprobar verás cómo quedó."
)

#: §6.6 polling schedule: backoff 1s → 2s → 4s, cap 5s, give up at 5 minutes.
_POLL_DELAYS = (1.0, 2.0, 4.0)
_POLL_CAP_SECONDS = 5.0
_POLL_BUDGET_SECONDS = 300.0
#: m-24820142: a 1080p final is polled every few seconds, until it is settled or turns
#: retryable (`creative_provider.FINAL_POLL_WINDOW_SECONDS`: past the stale threshold).
_FINAL_POLL_SECONDS = 5.0
_FINAL_POLL_BUDGET_SECONDS = float(FINAL_POLL_WINDOW_SECONDS)

#: The generation stages the progress indicator names (§6.4: a real per-stage
#: indicator, not a blind spinner). The MVP pipeline generates copy, then verifies.
GENERATION_STAGES = ("Texto", "Imagen", "Revisión")


#: Where each of ¿Cómo suena?'s four axes starts — the middle.
TONE_DEFAULT = 50


def _tiktok_check_final() -> rx.event.EventSpec:
    """`TikTokDraftState.check_final`, imported late: the TikTok state imports the
    connections screens, which must not load with this module."""
    from .tiktok_state import TikTokDraftState  # noqa: PLC0415

    return TikTokDraftState.check_final


def _parts_start_reset() -> rx.event.EventHandler:
    """«Armar mi video por partes» starts over with the piece (m-24921079). Imported
    here, not at module top: `parts_start_state` imports this module."""
    from .parts_start_state import PartsStartState

    return PartsStartState.reset_start


def _upload_audio_seconds(file: Any) -> float | None:
    """m-25143472 (PR B): an uploaded audio's seconds, from its header (PyAV reads only
    the header), and the file back at its start for the upload; None when it cannot
    tell. Blocking: run it in a worker thread."""
    if file is None:
        return None
    try:
        import av  # noqa: PLC0415 — the media extra, where the app runs

        file.seek(0)
        with av.open(file) as container:
            seconds = container.duration / 1_000_000 if container.duration else None
    except Exception:  # noqa: BLE001 — a length is a nicety; the upload goes on
        seconds = None
    try:
        file.seek(0)
    except Exception:  # noqa: BLE001
        return None
    return round(float(seconds), 2) if seconds and seconds > 0 else None


#: m-25143472 (code review): the most a header read may take before it is given up.
_AUDIO_SECONDS_TIMEOUT_S = 5.0


async def _measure_upload_audio(file: Any) -> float | None:
    """`_upload_audio_seconds` in a worker thread, given up after 5 s (None)."""
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_upload_audio_seconds, file), timeout=_AUDIO_SECONDS_TIMEOUT_S
        )
    except TimeoutError:
        return None


async def _clip_sound_pause(seconds: float) -> None:
    """m-25143472 (PR B): the wait between two readings of the sounds (tests skip it)."""
    await asyncio.sleep(seconds)


async def _mint_sound_srcs(
    tenant_id: UUID, rows: Sequence[Mapping[str, Any]], known: Mapping[str, str]
) -> dict[str, str]:
    """m-25143472 (PR B): the `/r2media` path ▶ plays for each piece video not minted yet
    (`issue_view_path`, server-side with the session's business, off the event loop);
    a video without sound gets none, one that cannot be minted "" (no ▶)."""
    out: dict[str, str] = {}
    for row in rows:
        key = str(row.get("key") or "")
        if not key or key in known or str(row.get("has_audio") or "") == "0":
            continue
        try:
            out[key] = await asyncio.to_thread(issue_view_path, tenant_id, key, "video")
        except Exception as exc:  # noqa: BLE001 — the row stays, without ▶
            logger.warning("piece sound path not issued: %s", type(exc).__name__)
            out[key] = ""
    return out


class CreativeState(rx.State):
    """State for /brand, /brand/voice, /create, /drafts and /drafts/[draft_id]."""

    # -- shared -------------------------------------------------------------
    readiness: ReadinessVM | None = None
    _brand_id: str = ""

    # -- /brand -------------------------------------------------------------
    kit_loading: bool = False
    kit_error: str = ""
    # m-25249767: the last `load_brand` could not read the kit — the brand pages show
    # «Reintentar» instead of empty steps (a save over them would erase the saved kit)
    kit_load_failed: bool = False
    kit_notice: str = ""
    #: Draft vs. finalized (request 2026-09-08): the `brand_kits` row `load_brand`
    #: reads and `save_kit_form` writes is the ONE finalized copy — there is
    #: deliberately no separate "draft" table/column. The draft is just these `kit_*`
    #: fields living in THIS session's state, same as any other Reflex state; the only
    #: thing that made it feel otherwise was `load_brand` re-fetching and overwriting
    #: them on every `/brand/manual` `on_load`, which fires on more than a fresh visit
    #: — a refresh, "Atrás" back out and in, or navigating to another screen and back
    #: all re-run it too, silently discarding whatever the operator had just typed.
    #: `_kit_draft_loaded` (backend-only — leading underscore, never serializes to the
    #: client, same convention as `_brand_id`) makes the fetch-and-apply run exactly
    #: ONCE per session: `load_brand` only calls `_apply_kit_form` while this is
    #: False, then flips it. Every later `on_load` this session is a no-op on the kit
    #: fields — the in-session draft is now the source of truth until either a save
    #: (which does not need to re-read what it just wrote) or `AuthState.logout`
    #: (`.reset()`s this whole state, this flag included, so the NEXT session reads
    #: fresh from the database instead of a stale in-memory draft).
    _kit_draft_loaded: bool = False
    kit_positioning: str = ""
    kit_ads_destination_url: str = ""
    kit_audience: str = ""
    kit_regional_variant: str = "es-CO"
    tone_formal_casual: int = TONE_DEFAULT
    tone_sober_enthusiastic: int = TONE_DEFAULT
    tone_technical_plain: int = TONE_DEFAULT
    tone_brief_elaborate: int = TONE_DEFAULT
    #: The kit as loaded already has a tone of its own — an axis moved off the default
    #: (§ request 2026-10-05: "si se cambian los sliders, que ya se marque como
    #: configurado", a cloned voice is not required). Read when the kit loads, not live,
    #: so moving a slider does not whisk away the screen being edited.
    tone_saved_custom: bool = False
    kit_do_examples: str = ""
    kit_dont_examples: str = ""
    kit_banned_words: str = ""
    kit_forbidden_claims: str = ""
    kit_cta_patterns: str = ""
    kit_palette: str = ""
    #: The brand's type faces by family name (§ request 2026-10-05, Tu brandboard's
    #: typography tiles): headlines and body copy. The optional font FILES are
    #: `BrandWizardState.font_files` — brandboard assets, not kit fields.
    kit_font_heading: str = ""
    kit_font_body: str = ""
    #: «Lo que ofrece tu negocio» (`BrandKit.business_perks`), one per line like the
    #: other lists. Only that section's «Guardar» writes it (`save_brand_kit(perks=…)`).
    kit_business_perks: str = ""
    #: What each list's pill input holds before Enter (`_KIT_PILL_FIELDS` keys). The
    #: lists themselves stay the newline-joined `kit_*` strings above.
    #: The whole Brand Kit is being saved (`brand_finish.save_brand_kit`).
    kit_saving: bool = False
    #: The process that set `kit_saving` (`process_token.PROCESS`): a flag from another
    #: process is a save that died with it, and `load_brand` clears it.
    _kit_saving_process: str = ""
    #: The process that last ran `load_brand` for this session: a different one means every
    #: job this session had running (`_forget_dead_jobs`) died with its process.
    _process: str = ""
    kit_pill_drafts: dict[str, str] = {key: "" for key in _KIT_PILL_FIELDS}
    #: The one pill being edited in place on ¿Todo correcto? (§ request 2026-09-30):
    #: its list (`_KIT_PILL_FIELDS` key, "" = none), its index and the text so far.
    kit_pill_edit_field: str = ""
    kit_pill_edit_index: int = -1
    kit_pill_edit_value: str = ""
    #: The list whose "+" was pressed, so its input is open (`_KIT_PILL_FIELDS` key, ""
    #: = none) — no input until then, like Tu rubro's hashtags (§ request 2026-10-06).
    kit_pill_adding: str = ""

    # -- /brand/voice -------------------------------------------------------
    voice_loading: bool = False
    voice_error: str = ""
    voice_proposal: VoiceProposalVM | None = None
    voice_active: VoiceProposalVM | None = None

    # -- /create ------------------------------------------------------------
    create_loading: bool = False
    create_error: str = ""
    #: The Brand Kit's Tu voz y tono is still to configure (`brand_finish.
    #: kit_voice_configured`): the generator flags it and sends there (§ request
    #: 2026-10-06). Read on load; a failed read never flags.
    kit_voice_missing: bool = False
    brief_objective: str = "consideration"
    #: m-25026509: «¿A quién le habla este video?» — an `AwarenessLevel` value, or ""
    #: for «Sin preferencia». Asked only for a clip (and its video by parts, whose card
    #: shows the same value); any other kind neither shows nor sends it.
    brief_audience: str = ""
    #: «Cambiar» on «Qué decir»'s closed line opened the dropdown again.
    audience_editing: bool = False
    #: Backend only: the «Precio» row the unaware answer took out, given back as it was.
    _audience_hidden_price: list[dict[str, str]] = []
    brief_content_type: str = "product"
    brief_topic: str = ""
    #: Backend only (live test 2026-11-03): the product name ``choose_product`` put in
    #: the topic — while the topic still says just that, it follows the product.
    _topic_default: str = ""
    #: The «Precio» edited in «Datos clave» for the piece being made, written back to
    #: the catalog only once that piece is made (founder 2026-11-04): `{draft_id,
    #: product_id, value, currency}`, or empty. Taken (emptied) by the one completion
    #: that acts on it, so the same completion never writes twice. `before` is the
    #: catalog's price when the piece was asked for.
    _price_pending: dict[str, str] = {}
    #: What happened to the catalog's price with the piece on screen («Actualizamos…»
    #: or why not), shown on its result (UX review 2026-11-04); `gen_price_ok` = tone.
    gen_price_note: str = ""
    gen_price_ok: bool = False
    #: The «copiar» background layer (m-24820836): the reel's structure as a sequence
    #: guide, applied under the operator's own context. Set by ``_apply_reel_reference``
    #: and merged into ``_effective_topic`` at submit; the foreground ``brief_topic`` is
    #: never overwritten by it.
    replication_context: str = ""
    #: m-24820842: «Usar tus frases para invitar a comprar» on a reel replica
    #: (`MediaInputs.replication_brand_text`), per piece and OFF by default (founder,
    #: 2026-11-02): set by ``set_replication_brand_text``, back to False wherever the
    #: replica's reference resets.
    replication_brand_text: bool = False
    #: m-24820842: the Brand Kit's «Cómo invitas a comprar» phrases, read on /create —
    #: the only wording the option above can use; without them it is disabled.
    brand_cta_phrases: list[str] = []
    #: m-24820842: the last read of those phrases failed — not the same as having none.
    brand_cta_unreadable: bool = False
    #: m-24820837: the reel being copied, as structured origin — `{platform, post_id, url,
    #: handle, analysis_version}` from the discovery card. It rides on the clip's media
    #: payload to the brief (only while the reel video is still in it), so the finished
    #: piece can name its source even after the reel leaves discovery. Set by
    #: ``_apply_reel_reference``; cleared wherever the reference and its context reset.
    source_reel: dict[str, str] = {}
    #: ADR 44 UI-1 (m-24921075): the piece was opened by «Hacer uno parecido» in «Ideas
    #: para tus reels» — the head's «‹» says so and goes back there — and the id of the
    #: reel's shared analysis that it asked for ("" when none could be asked; not in the
    #: address until UI-2 reads it, against the session's business). The analysis is
    #: global (no tenant): the id names a public reel's reading, nothing of the
    #: business. Cleared with ``source_reel``.
    from_reel_ideas: bool = False
    reel_analysis_id: str = ""
    #: UI-2 (m-24921076): what asking for the analysis answered (`AnalysisRef.status`,
    #: or `reel_wait_vm.OUTCOME_UNASKED`) — kept even without an id (`no_video`,
    #: `daily_limit`), so the screen can say why. "" = no analysis rides with the piece.
    reel_analysis_status: str = ""
    #: UI-2: the wait on «Qué mostrar» (step 1), stored field by field from `reel_wait_vm.ReelWait`
    #: (`_show_reel_wait`): explicit vars, so every computed var that reads them
    #: recomputes (no `getattr` in an `@rx.var`).
    reel_wait_phase: str = reel_wait_vm.PHASE_IDLE
    reel_wait_stage: str = ""
    reel_wait_value: int = -1
    reel_wait_steps: list[dict[str, str]] = []
    reel_wait_queue_note: str = ""
    reel_wait_slow: bool = False
    reel_wait_notice: str = ""
    reel_wait_error_title: str = ""
    reel_wait_error_body: str = ""
    reel_wait_pick_other: bool = False
    reel_wait_without: bool = False
    reel_wait_blocks_next: bool = False
    reel_wait_reason: str = ""
    #: UI-2: the parts the reel's plan proposes (`plan_from_analysis`); UI-3 lists them.
    reel_parts_count: int = 0
    #: UI-4: the editable copy is isolated from the plan until Guardar.
    reel_edit_open: bool = False
    reel_edit_key: str = ""
    reel_edit_new: bool = False
    reel_edit_mode: str = "reference"
    reel_edit_text: str = ""
    reel_edit_images: list[dict[str, str]] = []
    reel_edit_videos: list[dict[str, str]] = []
    reel_edit_audios: list[dict[str, str]] = []
    reel_edit_inherit_images: bool = True
    reel_edit_more: bool = False
    reel_edit_error: str = ""
    #: UI-4: a confirmation in the sheet (tone `info`), e.g. two parts joined on Guardar.
    reel_edit_notice: str = ""
    reel_parts_notice: str = ""
    reel_merge_reason: str = ""
    _reel_edit_draft: dict[str, Any] = {}
    _reel_video_seconds: dict[str, float | None] = {}
    _reel_edit_merge_key: str = ""
    _reel_edit_epoch: int = 0
    _reel_edit_context_epoch: int = 0
    _reel_edit_return_id: str = ""
    _create_loaded_identity: tuple[str, ...] = ()
    _reel_editor_load_context: tuple[str, ...] = ()
    reel_single_part: bool = False
    #: UI-3 (m-24921077): the plan's parts as `reel_parts_vm` entries — each part's
    #: `VideoPartPlan` as JSON (what UI-6 sends) plus what its row needs. Backend-only;
    #: the view reads `reel_part_rows`, recomputed on every change (`_set_reel_plan`).
    _reel_plan: list[dict[str, Any]] = []
    #: UI-3: the plan before the last «Quitar», for «Deshacer» (one step back).
    _reel_plan_before: list[dict[str, Any]] = []
    _reel_removed: list[dict[str, Any]] = []
    _reel_removed_before: list[dict[str, Any]] = []
    #: m-24921079: the plan on screen was made WITHOUT a reel («Armar mi video por
    #: partes»: Claude's proposal or, with UI-4, two empty parts), on a Clip.
    parts_without_reel: bool = False
    #: m-24921079: who proposed it (`PartsProvenance` as JSON), sent as the parent's
    #: `MediaInputs.parts_provenance`; None when the owner built the plan himself.
    _parts_provenance: dict[str, Any] | None = None
    #: m-24921079: no part says what it shows yet — «Tu video todavía no tiene partes.»
    reel_plan_empty: bool = False
    #: m-24921079: which piece is on screen — bumped whenever the piece changes (a new
    #: one, another kind, its reel or plan forgotten, another product). A proposal asked
    #: for an earlier piece is dropped, and its card shows as new (`PartsStartState`).
    parts_piece: int = 0
    #: Deivid, 2026-11-10: the parts whose description is open («Ver más»), by the
    #: part's `key` — never its position, so moving a part keeps it as it was.
    reel_expanded: list[str] = []
    reel_part_rows: list[dict[str, str]] = []
    #: UI-3 round 7: the rows by unit — one drag card each (`reel_parts_vm.part_units`).
    reel_part_units: list[list[dict[str, str]]] = []
    reel_parts_summary: str = ""
    reel_parts_seconds: int = 0
    #: UI-3: «Quitaste la parte n.» while «Deshacer» can bring it back ("" otherwise).
    reel_undo_text: str = ""
    #: UI-3 round 6: «Moviste la parte n: ahora es la parte m.» after a move ("" otherwise) — the
    #: same live line as «Quitaste…».
    reel_move_text: str = ""
    #: UI-3: the unit lifted by `slide-drag.js` in «Orden del clip» (-1: none).
    reel_drag_from: int = -1
    #: UI-2: the poll's guard — one loop at a time. `_reel_poll_live` while a loop runs;
    #: `_reel_poll_token` changes when a newer loop starts or the wait unmounts, and an
    #: older loop stops at its next tick.
    _reel_poll_live: bool = False
    _reel_poll_token: int = 0
    #: UI-2: when the live loop last ticked (`time.time()`): a mark left by a loop that
    #: died with the server (the state outlives it) goes stale and a new loop may start.
    _reel_poll_beat: float = 0.0
    #: UI-2: which server process runs the live loop (`_PROCESS_ID`).
    _reel_poll_owner: str = ""
    #: UI-2: when the mounted wait last said it is on screen (`reel_wait_heartbeat`).
    _reel_seen_at: float = 0.0
    #: UI-2: a loop is polling — the view offers «Armar sin el reel» whenever not, so a
    #: wait that froze (a restart, a lost connection) always has a way forward.
    reel_poll_live: bool = False
    brief_product_ref: str = ""
    brief_intent: str = "organic"
    brief_must_mention: str = ""
    brief_must_avoid: str = ""
    #: CREAR-6: what is being typed into «Debe mencionar» / «Debe evitar» before
    #: «Agregar» turns it into a chip (the brief keeps the joined text above).
    brief_must_mention_draft: str = ""
    brief_must_avoid_draft: str = ""
    route_options: list[RouteOptionVM] = []
    selected_route: str = "from_upload"
    staged_media_key: str = ""
    staged_media_name: str = ""
    upload_error: str = ""
    #: m-25017273: the drop zone whose photo is going up now ("" = none) and how far the
    #: browser got (0-100; 100 = the bytes arrived and the server is preparing it).
    photo_upload_id: str = ""
    photo_upload_percent: int = 0
    photo_upload_many: bool = False
    #: UI-3 round 15: per category («image», «video», «audio») what its drop zone could
    #: not take — its two halves (the upload's and the browser's: react-dropzone fires
    #: both for one drop, in no fixed order) and what the screen shows of both.
    _clip_upload_notes: dict[str, str] = {}
    _clip_reject_notes: dict[str, str] = {}
    clip_notes: dict[str, str] = {"image": "", "video": "", "audio": ""}
    is_submitting: bool = False
    # The content kind and its inputs (§ request 2026-09-25, `ContentKind`/`MediaInputs`).
    #: Imagen publicitaria left the picker on 2026-10-06: the guion opens the wizard.
    brief_kind: str = "creator_script"
    media_background_key: str = ""
    media_background_name: str = ""
    #: m-24985141 round 11 (Deivid): Avatar and the advertising image keep ONE list of
    #: references with a category, like the Clip — the photo marked «Fondo» is the
    #: background (`media_background_key`), «Producto» and «Estilo» are product keys
    #: (sent as `product_image_roles` "product" / "composition"). Its category by key;
    #: a key without one is «Producto».
    ref_roles: dict[str, str] = {}
    #: «Ahora esta es la foto de fondo. La anterior quedó como Estilo.» ("" = none).
    ref_role_note: str = ""
    #: The list's own order (keys as they came in): a change of category never moves a
    #: photo (QA round 11 — «Fondo» used to jump first).
    ref_order: list[str] = []
    media_product_keys: list[str] = []
    media_product_names: list[str] = []
    #: The Brand Kit's images (`creative_provider.brand_media`): `{key, label, view,
    #: kind, usage}` — «Recursos de tu marca», a section of its own apart from the
    #: background and the products (§ request 2026-10-06). Read on load; only a key in
    #: this list is ever accepted from the picker.
    brand_media_items: list[dict[str, str]] = []
    #: Integration is the default; backend derives exceptions from the brief and scene.
    #: Keep the legacy placement flag only for compatibility with existing session state.
    #: Additional variants and elements are candidates with their own usage notes.
    brand_logo_key: str = ""
    brand_logo_in_scene: bool = True
    brand_logo_reference_keys: list[str] = []
    brand_element_keys: list[str] = []
    brand_resources_notice: str = ""
    media_carousel: bool = False
    #: The carousel kind (§ request 2026-10-09): its slides in order, as editor rows —
    #: `{source, scene, photo_key, photo_name, background, text, seconds, key, label,
    #: view, media_type}` (`_new_slide`) — and whether a closing CTA slide ends it.
    carousel_slides: list[dict[str, str]] = _default_slides()
    carousel_closing: bool = False
    #: The strip of thumbnails (§ 2026-10-09, option A): the slide being edited below
    #: it, and whether «+» is showing the three kinds of slide to add.
    carousel_selected: int = 0
    #: The gallery (§ 2026-10-14): the thumbnail being dragged, and why a change was
    #: refused (one video at most).
    carousel_drag_from: int = -1
    clip_drag_from: int = -1
    #: The clip's images AND videos in the operator's order (§ request 2026-10-19: «el
    #: drag and drop que incluya los videos y que se puedan poner como inicio y final»):
    #: their keys. The first opens the clip, the last closes it (`_sync_clip_frames`).
    clip_sequence: list[str] = []
    carousel_notice: str = ""
    carousel_adding: bool = False
    #: The brand's pieces' files (`creative_provider.brand_pieces`), read when «De una
    #: pieza» is first opened: `{key, media_type, label, view}`. Only a key in this list
    #: is accepted, and the producer checks it again against the brand's drafts.
    piece_items: list[dict[str, str]] = []
    #: When `piece_items` was read (epoch seconds): its thumbnails' tokens expire.
    _pieces_loaded_at: float = 0.0
    piece_picker_open: bool = False
    pieces_loading: bool = False
    media_duration: str = "30"
    #: The presenter's length the owner last chose (m-24851829): preselected the next
    #: time a presenter is asked, when the month still pays for it ("" = none yet).
    presenter_duration: str = ""
    #: A clip's length, one of `CLIP_DURATIONS` (§ request 2026-10-23).
    clip_duration: str = "5"
    #: «Con audio» (§ request 2026-10-23): the clip comes with the sound the video
    #: model makes — on, as every clip was before the switch.
    clip_audio: bool = True
    #: «Agregar subtítulos con tu texto» (founder, 2026-11-03): the copy's hook and CTA laid
    #: over the finished clip (`MediaInputs.clip_subtitles`) — off by default.
    clip_subtitles: bool = False
    #: The advertising image: the scene the image model will be asked for. Its photos
    #: (product, background) are optional since 2026-10-12 — the mode (`AdImageMode`)
    #: is derived from what was uploaded (`_ad_mode`), not picked.
    ad_scene_prompt: str = ""
    voice_id: str = ""
    avatar_source: str = "ai"
    avatar_prompt: str = ""
    avatar_image_key: str = ""
    avatar_image_name: str = ""
    avatar_rights_confirmed: bool = False
    #: The human presenter: a described woman or man (`_PRESENTERS`), or "custom" — a
    #: synthetic photoreal person described in `human_avatar_prompt`.
    human_avatar_mode: str = "female"
    human_avatar_prompt: str = ""
    #: Which voices the voice picker lists. Follows the presenter's gender on its own; for
    #: a custom or animated presenter the operator picks it.
    voice_gender: str = "female"
    #: The voices the presenter may read with (§ 2026-10-16, Seed Speech): the brand's own
    #: clone (`id` "brand", resolved server-side) and the public Spanish ones
    #: `{id, name, gender}`, read once when an avatar kind is first chosen.
    voice_options: list[dict[str, str]] = []
    voices_loading: bool = False
    voices_error: str = ""
    #: The operator's own script for a video (instead of Claude's), and the engine.
    own_script_on: bool = False
    own_script: str = ""
    #: Avatar video (m-24828920): subtitles of what the presenter says, burnt in with
    #: the brand's font and colours — the operator's choice.
    media_subtitles: bool = False
    #: Which vendor renders the avatar kinds ("omnihuman" | "seedance",
    #: `configured_video_engine`), read when an avatar kind is chosen. OmniHuman reads the
    #: script in a voice (picked); Seedance speaks it with its own (2.x) or not at all.
    video_engine: str = "seedance"
    #: The format picked for the kind ("" = the kind's default, `ContentKind.formats`).
    brief_format: str = ""
    # -- the template kind (plan-mvp-plantillas-remotion.md): the catalog product the
    # piece is about
    catalog_items: list[dict[str, str]] = []
    catalog_loading: bool = False
    catalog_loaded: bool = False
    catalog_error: str = ""
    selected_product_id: str = ""
    selected_product_photo_key: str = ""
    _selected_product_photo_keys: list[str] = []
    _selected_product_video_keys: list[str] = []
    #: The catalog product's photos the operator took out of THIS piece (§ 2026-10-14:
    #: they are all in by default, and each one can be seen and unticked).
    catalog_off: list[str] = []
    #: What the piece's product photo is (the brief carries it). m-24985141: always
    #: "catalog" — the bank's images are references («Inspiración»), never the product.
    product_source: str = "catalog"
    #: Whether a stock bank is configured (a key in the env): read when the tab opens.
    stock_on: bool = True
    stock_query: str = ""
    #: The results on screen came from the Brand Kit's words, not from a typed search;
    #: the words that brought images, shown above them.
    stock_from_kit: bool = False
    stock_kit_words: list[str] = []
    #: Backend only: every word the kit suggested — what «Ver más» asks again.
    _stock_kit_queries: list[str] = []
    #: The public fields of each hit (thumbnail, author, provider) — never a download URL.
    stock_results: list[dict[str, str]] = []
    stock_page: int = 1
    stock_has_more: bool = False
    stock_loading: bool = False
    stock_error: str = ""
    #: An imported stock file → its `/r2media` thumbnail (stock lives in R2 only).
    stock_views: dict[str, str] = {}
    #: Backend only: the full hits THIS session's searches returned, by choice id — what
    #: an import may take; the browser only ever names one.
    _stock_items: dict[str, dict] = {}
    #: The video playing inside its own tile, one at a time like «Descubrir reels» (§
    #: requests 2026-10-19: «sin ver un modal», «que no desplace el contenido»): a bank
    #: hit's id (`hit_playing`) or a slot file's key (`file_playing`) — two fields, so
    #: neither is told from the other by the shape of its id; at most one is set.
    hit_playing: str = ""
    file_playing: str = ""
    #: An imported stock video's key → its `/r2media` view (the mp4, to play it; the
    #: slots show its poster through `stock_views`).
    stock_video_views: dict[str, str] = {}
    #: Whether a previewed stock video plays with its sound (§ request 2026-10-19: the
    #: preview may be heard; the piece never takes a stock file's audio).
    preview_sound: bool = False
    #: The inspiration hit being imported into a slot (its id), "" when none.
    inspiration_importing: str = ""
    #: The inspiration hits imported this session: `media|hit id` → the stored file's
    #: key (ED-10, Deivid 2026-11-17: «la inspiración que elija no se ve seleccionada»
    #: — a slot holds the R2 key, the grid lists the bank's id; this links them).
    inspiration_hit_keys: dict[str, str] = {}
    #: The slots whose folded «Inspiración» search the operator opened again («Buscar
    #: otra»): a slot holding inspiration folds its search away (§ request 2026-10-19).
    inspiration_reopened: list[str] = []
    #: Backend only: the inspiration files imported into slots this session — key →
    #: {name, media}: what `pick_media` accepts from «Inspiración».
    _inspiration_files: dict[str, dict[str, str]] = {}
    #: m-24985141: what «Elegir de tu Galería» added, by key — {name, media} (the
    #: server resolved each one under RLS and copied a business medium first).
    _gallery_files: dict[str, dict[str, str]] = {}
    #: ED-11 (m-25026650): a Galería video's poster, by the key it was added as — the
    #: `/r2media` picture its tile already showed, so its timeline block shows it too.
    #: That `/r2media` token lives 1 h and is NOT renewed: past it, the block stays grey
    #: with its icon and name. The real fix is ED-11b (posters of their own).
    _clip_posters: dict[str, str] = {}
    #: ED-11b (m-25029110): each uploaded video's frame strip, by its key — its `/r2media`
    #: path and layout (`upload_preview_state.read_strips`), read for the session's own
    #: business (`_clip_strip_tenant`). Only to DRAW the timeline: never in the recipe.
    _clip_frame_strips: dict[str, dict[str, Any]] = {}
    _clip_strip_tenant: str = ""
    #: The strips' reader now running, a `uuid4` hex (a newer one makes an older one stop;
    #: never repeats, not even after the state is reset).
    _clip_strip_watch: str = ""
    #: When the running reader last checked in (`time.time()`; 0 = none running) and
    #: which videos it reads — so a remount or a timeline change arms a reader only when
    #: none is alive …
    _clip_strip_beat: float = 0.0
    _clip_strip_keys: str = ""
    #: … and not when the last reader of THESE videos (of this business) ended with
    #: nothing on its way a short while ago (`_clip_strip_done_at`): a video that will
    #: never have a strip (failed for good, not an upload) costs no query per touch.
    _clip_strip_done_keys: str = ""
    _clip_strip_done_at: float = 0.0
    #: What «Elegir de tu Galería» could not add, under the reference grid.
    gallery_pick_note: str = ""
    #: Live-test 2026-11-03: each slot's «Inspiración» box has its own words (the
    #: background's search never leaks into the product's or the clip's) — target →
    #: what was typed there; the product screen keeps ``stock_query``.
    inspiration_queries: dict[str, str] = {}
    #: The slot whose typed search the hits on screen answer ("" = the product screen's
    #: search or the Brand Kit's words, which every slot may show).
    stock_results_for: str = ""
    #: Backend only (review 2026-11-03): the words that really brought the hits on
    #: screen — typed, or the Brand Kit's — what an import records as its provenance.
    _stock_results_query: str = ""
    _vstock_results_query: str = ""
    #: Live bug 2026-11-04: the gallery's pickers (`_OWN_HITS_TARGETS`) keep their OWN
    #: hits — «target|media» → the tiles their last search returned — so a slide's
    #: search never fills the «Fondo común» grid, nor the other way round. The flyer's
    #: and the clip's pickers still share the hits on screen (`stock_results`).
    #: Keyed by SCOPE (`_own_scope`: the background, or a slide's picker of ONE slide,
    #: by its uid — UX review 2026-11-04 D5) and media: «scope|media»; the grids read
    #: the background's and the open slide's through `inspiration_own_shown`.
    inspiration_own_hits: dict[str, list[dict[str, str]]] = {}
    #: «scope|media» → the words typed for that search ("" = the Brand Kit's).
    inspiration_own_typed: dict[str, str] = {}
    #: The scope whose own search is running ("" when none).
    inspiration_searching: str = ""
    #: Backend only: «target|media» → {choice id → item}, what a tap there may import,
    #: and the words that brought them (an import's provenance).
    _inspiration_own_items: dict[str, dict[str, dict]] = {}
    _inspiration_own_queries: dict[str, str] = {}
    # -- the videos on «Stock» (§ request 2026-10-16/17): searched with the images
    vstock_query: str = ""
    vstock_results: list[dict[str, str]] = []
    vstock_page: int = 1
    vstock_has_more: bool = False
    vstock_loading: bool = False
    vstock_error: str = ""
    vstock_from_kit: bool = False
    vstock_kit_words: list[str] = []
    _vstock_items: dict[str, dict] = {}
    _vstock_kit_queries: list[str] = []
    #: Each media slot's source tab (`_PICKER_TABS`) — «Galería»/«Inspiración», «Subir»…
    picker_tabs: dict[str, str] = {}
    #: «Datos clave» (§ request 2026-10-14): what the piece must feature exactly — rows
    #: of {key, value}; the prompt gets them as one JSON object.
    brief_highlights: list[dict[str, str]] = []
    #: The panel's option (§ request 2026-10-06, renamed 2026-10-14): one of
    #: `GEN_CATEGORIES` — "video" is Clip, whose type is an avatar kind; "ad" is the
    #: template's video. `brief_kind` stays the real `ContentKind`.
    gen_category: str = "script"
    #: The full kind list opens on demand on narrow screens; desktop always shows it.
    create_options_open: bool = False
    #: "create" = the chosen option's views; "discover" = the reels discovery (§ request
    #: 2026-10-14, QUA-223 §2), the panel's own button.
    gen_mode: str = "create"
    #: The step in front, an index into `generator_steps` (CREAR-2 m-24848530).
    gen_step: int = 0
    #: PASOS-5 (m-24852244): the step frame's slide direction ("next"/"back"), set by every
    #: step-changing handler so the body enters from the side the owner moves to.
    gen_direction: str = "next"
    #: PASOS-5: `enter_create_step` has decided the step from `?paso=` (gates `step_sync`).
    create_entered: bool = False
    create_entry_epoch: int = 0
    #: Set only when leaving a draft intentionally; logout resets the whole state.
    create_resume_pending: bool = False
    #: m-24985141 (Deivid): the media drawer — the one way in to a slot's files
    #: («Tus productos · Tu Galería · Subir · Publicaciones · Inspiración»). Its target is
    #: `MEDIA_DRAWER_CLIP`, `MEDIA_DRAWER_PRODUCT` or a `_PICKER_TARGETS` slot.
    media_drawer_open: bool = False
    media_drawer_target: str = ""
    #: The id of the button that opened it: the focus goes back there on close.
    media_drawer_opener: str = ""
    #: The Clip drawer's open source tab (`CLIP_SOURCE_TABS`).
    clip_source_tab: str = "catalog"
    #: «Quitamos de tus referencias las fotos de “…”.» after the product changed.
    product_change_note: str = ""
    #: «Entraron 9 fotos de “…”; 3 no cupieron (máximo 9 por clip).» — what did not fit.
    product_seed_note: str = ""
    #: A product change waiting for «Cambiar producto» (a video's parts are planned):
    #: the product id, `_REMOVE_PRODUCT` to take it out, "" = no question open.
    product_confirm: str = ""
    #: Clip and Ad: a video the piece takes as its reference (§ request 2026-10-14).
    reference_video_key: str = ""
    reference_video_name: str = ""
    #: Clip (§ request 2026-10-14): its opening and closing frames, and its references —
    #: each item {key, name, source}, `source` "catalog" or "upload".
    clip_first_frame_key: str = ""
    clip_first_frame_name: str = ""
    clip_last_frame_key: str = ""
    clip_last_frame_name: str = ""
    clip_images: list[dict[str, str]] = []
    source_pins: list[dict[str, str]] = []
    _pinterest_context_epoch: int = 0
    clip_videos: list[dict[str, str]] = []
    clip_audios: list[dict[str, str]] = []
    #: ED-02 m-25026621 · ED-03 m-25026623 · ED-05 m-25026630 · ED-10 m-25026648 «Arma tu
    #: video» (`clip_editor_vm`): the normal Clip's editor. The block chosen on the
    #: timeline (its id — a file's key, `texto-t1`, `efecto-<id>` — or a flow «Agregar»
    #: opened, `+media`; "" = none), the stretch of the owner's video (seconds of the
    #: source; `clip_cut_end` 0 = not proposed yet), its turn, the text over the video,
    #: where and when, the effects chosen and when, «Cámara rápida»'s speed, the length
    #: the browser measured (and for which key) — kept at once, the live line saying
    #: what changed (D-E6).
    #: In the session only, and in the brief as the `local` Clip's recipe — `segments` /
    #: `text_layers` / `effects` of `MediaInputs`, what EF-06 makes (B6 m-25048789,
    #: `_clip_edit_media`).
    clip_edit_block: str = ""
    #: Where the preview's clock last rested (a pause or a seek: never per frame), in
    #: seconds of the final video — a text or effect added starts there (§1.1).
    clip_edit_playhead: float = 0.0
    #: ED-10's ONE text — what was typed, where and when (`clip_text_end` -1 = to the
    #: end). ED-13 keeps every text in `clip_text_uses`: these are only read once, to move
    #: a session saved before it there (`_clip_migrate_texts`), then left empty.
    clip_text_start: float = 0.0
    clip_text_end: float = -1.0
    #: ED-10's seconds of a layer effect kept by its id. ED-04 keeps every layer in
    #: `clip_effect_uses`: this is only read once, to move a session saved before it
    #: there (`_clip_migrate_layers`), then left empty.
    clip_effect_times: dict[str, list[float]] = {}
    #: Each video's length as the browser measured it (the timeline places the videos
    #: that are not the editor's own one from these).
    clip_media_seconds: dict[str, float] = {}
    clip_cut_start: float = 0.0
    clip_cut_end: float = 0.0
    #: «Cortar» (Deivid 2026-11-17): the own video's pieces after a cut — `[start, end]`
    #: of the source each, in the video's order ([] = one piece, the stretch above).
    clip_cut_pieces: list[list[float]] = []
    #: The id the side panel gives the focus back to when it closes ("" = the «+»): the
    #: «Producto» row's «Cambiar» opens it too.
    clip_flow_opener: str = ""
    #: ED-12 (m-25029107): the block of the timeline where the next photos or videos go
    #: in (-1 = at the end, as before): after the block under the marker for «+ Foto o
    #: video», where they were dropped for a computer's files. Each file that goes in
    #: moves it one place on, so several keep their order.
    _clip_insert_at: int = -1
    #: ED-12 review: the gap where the computer's files were just dropped on the timeline
    #: (`drop_clip_block` «place»; -1 = none). Only their upload reads it
    #: (`handle_clip_timeline_uploads`), and lets it go whatever happens; a drop the
    #: browser refused whole (no upload follows) is let go by the editor's next action.
    _clip_drop_at: int = -1
    #: The second the preview jumps to once what went in shows (-1 = none).
    _clip_jump_s: float = -1.0
    #: What the timeline's last drop refused in the browser (said with what went in).
    _clip_drop_refused: str = ""
    #: The live line that says what a drop refused («Ese archivo no es una foto ni un
    #: video. Prueba con otro.»): the editor's next action takes it away (Deivid review).
    _clip_notice_once: str = ""
    #: ED-12: one owner action's photos and videos against the timeline's 8 blocks
    #: (`_clip_cap_trim`): how many went in, and the kind («photo»/«video») of each one
    #: that did not — the live line says it (`clip_editor_vm.cap_line`).
    _clip_cap_added: int = 0
    _clip_cap_out: list[str] = []
    clip_rotate: int = 0
    #: ED-14 m-25029109: each photo block's seconds on the timeline, by block id
    #: (`clip_photos_vm`; missing = 2 s) — changed only by dragging its end handle (or ←/→
    #: on it, focused; Deivid 2026-11-24: no «− ½ s / + ½ s»). Always a new dict.
    clip_photo_seconds: dict[str, float] = {}
    #: ED-14: each photo block's quarter turns («Girar»), by block id (missing = upright).
    clip_photo_turns: dict[str, int] = {}
    #: m-25114465 «Tocar la unión»: how each block comes in over the one before it, by the
    #: id of the block AFTER the join («fundido» / «barrido»; missing = «Corte»). Never the
    #: first block's (`clip_joins_vm.clean_joins`). Always a new dict.
    clip_block_joins: dict[str, str] = {}
    #: Deivid 2026-11-26: each blending join's duration (s, 0,1 s a step) and a wipe's
    #: direction, by the same block id (missing = the library's default). Always new dicts.
    clip_join_seconds: dict[str, float] = {}
    clip_join_dirs: dict[str, str] = {}
    #: The join whose choices show under the timeline (its block id; "" = none).
    clip_join_open: str = ""
    #: The owner already chose a join once: the line on how to find them goes (ux review).
    clip_join_used: bool = False
    #: ED-07 (m-25026638, ADR 50 §13): the Clip's «partes con IA», each `{uid, plan}` —
    #: `plan` a `VideoPartPlan` as JSON — in `media.ai_parts` order (the block of entry
    #: `n` is `ai_part:<n>`); each one's place in `clip_sequence` is its token `ai:<uid>`
    #: (`ai_block_vm`). Only with `QUALIFY_CLIP_AI_PARTS` on and «Arma tu video» shown;
    #: kept at once, no «Deshacer». Always a new list.
    clip_ai_parts: list[dict[str, Any]] = []
    #: m-25112921 (PR A): the Clip's avatars, each `{uid, kind, script, prompt, voice, brand,
    #: image_key, rights, seconds}` as strings (`clip_avatar_vm.new_entry`); each one's place
    #: in `clip_sequence` is its token `avatar-plan/<uid>`. Only «Arma tu video» shown and a
    #: kind of avatar on; `seconds` is the SCREEN's (the bars; never sent). Always a new list.
    clip_avatars: list[dict[str, str]] = []
    #: What «Crear» may read of avatars before it asks the server — today's count and cap and
    #: the brand's own avatar — read once when the timeline mounts, and only with a kind on.
    _clip_avatar_used: int = 0
    _clip_avatar_cap: int = 0
    _clip_avatar_brand_ready: bool = False
    _clip_avatar_read: bool = False
    #: the seconds an avatar's bar had when a key began to move it (Escape gives them back)
    _clip_avatar_secs_before: dict[str, int] = {}
    #: m-25142725: the reference tracks under «Fotos y videos» — each item a block of
    #: «Fotos / Videos / Audios de referencia» (`clip_refs_vm`). Only with the AI parts on;
    #: kept at once, as every change. Always a new list.
    clip_refs: list[dict[str, Any]] = []
    #: m-25142725: «Mostrar a la IA»'s tab — which kind, and from where.
    clip_ref_kind: str = "photo"
    #: the AI part whose «Agregar una referencia» opened the tab ("" = the playhead's).
    _clip_ref_target: str = ""
    #: what the references under a moved AI part did, said after the change's own line.
    _clip_ref_followed: str = ""
    #: this change already wrote its own live line (a follow then goes after it, else
    #: the follow's words replace the line of before).
    _clip_ref_own: bool = False
    #: m-25142725: where each AI part was the last time the references were laid against
    #: the timeline (its id → [start, end]); every change compares with it, so a reference
    #: follows its part whatever moved it, and never twice.
    _clip_ref_spans: dict[str, list[float]] = {}
    #: m-25142725 (plegar, Deivid 2026-11-30, question 3 = B): the video being edited has
    #: its own key (minted the first time it is needed; a new video starts without one),
    #: and the group «Para la IA» is folded while `_clip_refs_folded_for` holds that key —
    #: the session's state, per video, never its position, never in the draft, the
    #: browser or the account. Entering the screen lets it go (it always starts unfolded,
    #: also on a phone, question 7).
    _clip_video_key: str = ""
    _clip_refs_folded_for: str = ""
    #: despliegue por parte (Deivid, 2026-11-30): while folded, the parts unfolded again
    #: one by one, by their stable key (`clip_refs_vm.fold_rows`' ``key``)
    _clip_refs_open: list[str] = []
    #: m-25143472 (P2=B): what is chosen in «Mostrar a la IA», in order — each
    #: `{key, kind, origin, source_id, name, thumb, source}`; kept across sources, let go
    #: when the kind changes, put on the tracks by «Agregar N fotos».
    clip_ref_pending: list[dict[str, str]] = []
    #: the source open in the list («¿De dónde?», `clip_refs_vm.SOURCES`; "" = none).
    clip_ref_source: str = ""
    #: the last source used this session: it opens by itself next time (§2.4).
    _clip_ref_last_source: str = ""
    #: «De tus publicaciones»: the carousel opened to choose its photos (its piece id).
    clip_ref_piece_open: str = ""
    #: what the tab said last (the kind changed and the choice was let go, a refusal).
    clip_ref_tab_note: str = ""
    #: m-25143472 (PR B): «Audio» · «De tus publicaciones» — the server's rows
    #: (`load_piece_sounds`, every value text) with `src`, the video's `/r2media` path ▶
    #: plays; how the list is (`""` never read, "loading", "ready", "failed"); the
    #: watch's epoch (a newer watch, or the source closed, stops the asking again);
    #: the paths already minted, by the video's key.
    clip_ref_sounds: list[dict[str, str]] = []
    clip_ref_sounds_state: str = ""
    _clip_ref_sounds_epoch: int = 0
    _clip_ref_sound_srcs: dict[str, str] = {}
    #: the business the sounds were read for (code review: another one drops them).
    _clip_ref_sounds_tenant: str = ""
    #: the seconds of each owner's own audio uploaded in «De tu dispositivo», by its key,
    #: when the file said them (the seconds still free under a part count them).
    _clip_ref_audio_seconds: dict[str, float] = {}
    #: «Agregar» is cutting the chosen sounds (the button waits).
    clip_ref_adding: bool = False
    #: ED-06 (m-25026636, PR 7): «Hacer uno parecido» with `QUALIFY_CLIP_AI_PARTS` on — the
    #: reel's plan is on «Arma tu video»'s timeline as blocks (`plan_blocks`), under the
    #: «Video de inspiración» card, instead of «Orden del clip»'s list.
    clip_reel_blocks: bool = False
    #: m-25143223: the card's «Usamos 44 s de los 63 del reel.» when the laid plan stops
    #: before the reel's end ("" when it covers it whole, or no plan is laid).
    clip_reel_cut: str = ""
    #: m-25143223 (PR B): «Lo que quedó fuera del reel» — the stretches of the reel the
    #: Clip does not use, as the server answered them last (`left_out_vm.span_dict`; asked
    #: again after every change, never kept across one), the AI part a stretch would
    #: replace ("" = none chosen) and the request's token (a stale answer is dropped).
    _clip_left_out_spans: list[dict[str, Any]] = []
    _clip_left_out_target: str = ""
    _clip_left_out_token: int = 0
    #: goes up when everything of it is let go (`_clip_left_out_reset`): a swap that
    #: started before changes nothing.
    _clip_left_out_epoch: int = 0
    #: the tab's state: "" (nothing asked), "loading", "ready" or "error".
    clip_left_out_phase: str = ""
    #: the last swap's line, the contract's refusal and `check_after_swap`'s problems.
    clip_left_out_said: str = ""
    clip_left_out_error: str = ""
    clip_left_out_problems: list[str] = []
    #: a swap is on its way: «Usar en vez de…» is off until it ends (code review).
    clip_left_out_busy: bool = False
    #: ED-06 (design D21): the general panel («¿De qué trata tu video?») is open as the
    #: thing chosen; any block, join or side panel chosen closes it.
    clip_general_open: bool = False
    #: ED-06: goes up when «Pedir una idea» opens or the context is typed — an error of
    #: the editor's proposal (`PartsStartState.error_epoch`) shows only until then.
    clip_idea_epoch: int = 0
    #: ED-06: «atrás» just closed the general panel — the focus goes back to its row.
    _clip_general_left: bool = False
    #: ED-06 (final review): the open general panel pushed its own `?bloque=` entry (on
    #: the editor's step); opened from «Editar» it did not, and «Listo» never walks back.
    _clip_general_addressed: bool = False
    #: ED-06: who proposed the last idea added to the track (`PartsProvenance` as JSON;
    #: None = none). Kept here: the Clip's brief cannot carry it until PR 2 (m-25129406)
    #: — `MediaInputs` refuses `parts_provenance` outside a video by parts today.
    _clip_idea_provenance: dict[str, Any] | None = None
    #: ED-07: why «Juntar con la siguiente» could not join (the provider's words; "").
    clip_ai_merge_error: str = ""
    #: ED-07 (review): the session's business, read from `AuthState` when the timeline
    #: mounts (`remember_clip_tenant`), so the contract also checks that every AI part's
    #: files are this business's (`malformed_key` / `foreign_key`). Backend-only.
    _clip_session_tenant: str = ""
    #: m-25188444: what the preview knows of each reel an AI part comes from, by
    #: `analysis_id` (`reel_wait_provider.guide_entry`: its stored copy's signed path and
    #: its cuts) — read once per analysis, off the render (`load_clip_ai_guides`), for
    #: the business in `_clip_ai_guides_tenant`. Backend-only; emptied with the Clip's
    #: media, so a draft opened again reads its reels again.
    _clip_ai_guides: dict[str, dict[str, Any]] = {}
    _clip_ai_guides_tenant: str = ""
    #: m-25205615 (D9): the seconds an AI part had when the keys of its bars began (by
    #: block id), so Escape gives them back and the joins are judged when the focus
    #: leaves the bar, not at each key. Backend-only.
    _clip_ai_secs_before: dict[str, int] = {}
    #: ED-10's one text (legacy, see `clip_text_start`).
    clip_overlay_text: str = ""
    clip_text_place: str = "bottom"
    #: ED-13 m-25029108 «Texto en pantalla»: up to 3 texts over the video, each a use
    #: `{uid, text, place, start, end, blocks, fade, layout, motion_in, motion_out,
    #: exit_set}` (`clip_texts_vm`): seconds of the final video (`end` -1 = to the end),
    #: the «Fotos y videos» blocks it is stuck to ([] = its own seconds), how long its
    #: animation takes, its background and how it enters and leaves. In the session
    #: only, as every choice of the editor.
    clip_text_uses: list[dict[str, Any]] = []
    #: ED-13 B: the Brand Kit's typography and colours the texts are previewed in
    #: (`creative_provider.clip_text_look`), read on every /create load: the family
    #: name, its uploaded file's `/r2media` path ("" = none) and the palette.
    clip_brand_font: str = ""
    clip_brand_font_path: str = ""
    clip_brand_palette: list[str] = []
    #: Why the last choice in the text's panel was not taken («Abajo» with the
    #: subtitles on), "" = nothing.
    clip_text_error: str = ""
    #: The text the «Texto en pantalla» tab is putting now (the one «+ Texto» just
    #: put, its panel the one on screen), [] = none.
    _clip_text_put: list[str] = []
    #: m-25114465: the text «+ Texto» just put, until its panel closes — its panel says
    #: «Pusiste un texto de …» and, once written and let go, the tracks scroll to it.
    _clip_text_fresh: str = ""
    #: m-25114465: «Pusiste un texto de …» with the seconds it was put at (fixed then).
    _clip_text_fresh_line: str = ""
    #: m-25114465: that text's first save says no generic «Pusiste un texto.».
    _clip_text_quiet: str = ""
    #: The editor before the first key of the text being typed: leaving the field says
    #: what changed (typing is not a change yet), {} = nothing typed.
    _clip_text_before: dict[str, Any] = {}
    #: EF-20 phase 2 (m-25026599): the advice already kept for the Clip's uploaded videos
    #: (`creative_provider.clip_placement_advice`, `PlacementAdvice.to_params` per source
    #: key; {} = none, or the switch off), what it was read for (its business and videos,
    #: `clip_texts_vm.placement_signature`), whether a video had none yet and when it was
    #: read (`time.monotonic`): read once per Clip, never per key. Server-side only: it
    #: lives in the session's state, which logout destroys.
    _clip_placement: dict[str, dict[str, Any]] = {}
    _clip_placement_asked: str = ""
    _clip_placement_missing: bool = False
    _clip_placement_at: float = 0.0
    #: What the warning's button just did, said in that text's panel («Listo: el texto
    #: quedó …», `clip_texts_vm.placement_done_line`) until the editor's next change,
    #: another text chosen or the panel shut.
    _clip_placement_done: str = ""
    _clip_placement_done_line: str = ""
    clip_effect_ids: list[str] = []
    #: ED-04 m-25026627: the layer effects put on the video, each a block of the «Efectos»
    #: rows — `{uid, effect_id, start, end, lane, blocks}` (`clip_editor_vm`, «uses»):
    #: seconds of the final video, the row it sits on and the «Fotos y videos» blocks it
    #: is stuck to ([] = its own seconds, after a drag or ±½ s). The row is the screen's
    #: alone (the recipe never carries it): it lives here, in the session's state, like
    #: every choice of the editor — a reload of the step finds the rows as they were.
    #: «Cámara rápida» stays a flag in `clip_effect_ids`.
    clip_effect_uses: list[dict[str, Any]] = []
    #: «¿En qué partes va?» of «+ Efecto»: the «Fotos y videos» blocks marked.
    clip_effect_parts: list[str] = []
    #: «+ Efecto»'s filter by rubro ("" = the business's own, else «Todos»).
    clip_effect_filter: str = ""
    #: The business's library category, from its Brand Kit rubro ("" = none of its own),
    #: read once when «+ Efecto» first opens.
    clip_effect_category: str = ""
    clip_effect_category_read: bool = False
    #: Why the last effect change was not made, in the effect panel ("" = nothing).
    clip_effect_error: str = ""
    clip_speed: int = editor_contract.FAST_MOTION_DEFAULT
    clip_source_seconds: float = 0.0
    clip_source_key: str = ""
    #: The video's upright size as the browser reports it (0 = not known): EF-03's
    #: `plan_prepare` needs it for the low-resolution warning (ED-03 m-25026623).
    clip_source_width: int = 0
    clip_source_height: int = 0
    #: The browser could not play `clip_source_key` (an error, or no length in ~15 s).
    clip_source_broken: bool = False
    #: ED-01: the `/r2media/<token>` the preview plays an R2 video from (Galería,
    #: Publicaciones, Inspiración), minted server-side for `clip_preview_for` with the
    #: session's own tenant ("" = could not be minted: not playable here).
    clip_preview_url: str = ""
    clip_preview_for: str = ""
    #: The R2 video whose dead path was renewed once already (a second failure breaks it).
    _clip_preview_renewed: str = ""
    #: ED-09: the ORIGINAL's upright size of an own video shown from its 480p copy.
    _clip_copy_sizes: dict[str, list[int]] = {}
    #: ED-11 review: the `/r2media/<token>` path of each OTHER R2 video of the Clip (not
    #: the editor's own, not an upload `/_upload` serves), by key, minted server-side by
    #: `resolve_clip_preview` so the preview in sequence plays and measures it ("" = asked
    #: and not minted: never asked again in a loop).
    _clip_media_urls: dict[str, str] = {}
    #: The other R2 videos whose dead path was renewed once already.
    _clip_media_renewed: list[str] = []
    #: The dead path each of those had, by key: a renewal that gives it back (its token
    #: was still alive: the file itself does not play here) leaves the video broken.
    _clip_media_dead: dict[str, str] = {}
    #: Why a trim handle stopped short («El bloque tiene que durar al menos 1 s.»), "" =
    #: nothing to say.
    clip_cut_error: str = ""
    #: ED-03 (Deivid 2026-11-19: «lo de los tiradores no lo entendí»): the owner already
    #: trimmed a piece with its handles — the hint «Arrastra los bordes para recortar.»
    #: is not shown again in this session.
    clip_trim_hint_seen: bool = False
    #: ED-04 (UX review): the owner already moved an effect to another row — the hint
    #: «Arrástralo arriba o abajo…» is not shown again in this session.
    clip_lane_hint_seen: bool = False
    #: Why the «Velocidad» just tapped is off («Con ×10 tu video duraría 1,2 s.»), "" =
    #: none (Deivid 2026-11-17: an off speed says why, it never looks broken).
    clip_speed_refused: str = ""
    #: The live line of the last change («Cambiaste el pedazo de tu video.»), "" = none.
    clip_edit_notice: str = ""
    #: The stretch before «Cámara rápida» proposed the whole video: unmarking it puts it
    #: back ({} = none kept: the stretch is trimmed to the usual 15 s).
    _clip_fast_before: dict[str, float] = {}
    #: ED-10's text as last kept (legacy, see `clip_text_start`).
    _clip_text_committed: str = ""
    #: "result" once Generar created a piece: it shows below the form, on the same page
    #: (§ request 2026-10-08); "form" = nothing generated yet, or «Crear otro».
    generator_view: str = "form"
    #: «Más opciones» of step 2 («Datos clave») is folded until the operator opens it
    #: (CREAR-2).
    rules_open: bool = False
    #: «Más opciones» of step 3 («Campaña»), folded (CREAR-2).
    campaign_open: bool = False
    #: «Más opciones» of an avatar's step 1 (reference video, brand resources), folded.
    show_more_open: bool = False
    #: The carousel slide in view (§ request 2026-10-08): the generator's result, and
    #: the draft screen's.
    gen_slide: int = 0
    draft_slide: int = 0
    gen_draft_id: str = ""
    gen_draft: DraftVM | None = None
    #: Which variant the result view shows (index into `gen_draft.variants`).
    gen_variant: int = 0
    gen_timed_out: bool = False
    #: «Campaña» (m-24820838): the brand's campaigns, and the one the piece joins —
    #: `NO_CAMPAIGN` (an independent piece), a campaign id, or `NEW_CAMPAIGN` with the
    #: name and colour typed here. Applied to the draft once Generar created it.
    gen_campaigns: list[CampaignOptionVM] = []
    gen_campaign: str = NO_CAMPAIGN
    gen_campaign_new_name: str = ""
    gen_campaign_new_color: str = ""

    # -- /drafts ------------------------------------------------------------
    drafts: list[DraftSummaryVM] = []
    drafts_loading: bool = False
    drafts_error: str = ""

    # -- /drafts/[draft_id] -------------------------------------------------
    draft: DraftVM | None = None
    detail_loading: bool = False
    detail_error: str = ""
    # m-24842981: «Ya probada» / «Por probar» and its help on the publication's page
    # ("" while unknown — the page then shows nothing rather than a guess).
    draft_history_word: str = ""
    draft_history_help: str = ""
    selected_variant_id: str = ""
    edit_hook: str = ""
    edit_caption: str = ""
    edit_hashtags: str = ""
    edit_cta: str = ""
    edit_script: str = ""
    edit_ads_cta_type: str = "LEARN_MORE"
    edit_ads_destination_url: str = ""
    edit_blocking: list[str] = []
    edit_saving: bool = False
    edit_conflict: bool = False
    _edit_revision: int | None = None
    _edit_draft_id: str = ""
    _edit_variant_id: str = ""
    # The copy fields are read-only until the operator presses "Editar"; "Cancelar" puts
    # the saved copy back. Approving is not offered over unsaved edits.
    edit_mode: bool = False
    # Hashtags the brand's catalog associates with the caption's words (read when the
    # editor opens and when the caption loses focus), and the free-form tag being typed.
    edit_catalog_tags: list[str] = []
    edit_hashtag_query: str = ""
    # «Sugerir etiquetas»: Claude reads the WHOLE caption and proposes a mix of popular,
    # niche and local/brand hashtags, grounded in the catalog (`hashtags.caption`).
    ai_hashtags: list[HashtagIdeaVM] = []
    ai_hashtags_loading: bool = False
    ai_hashtags_note: str = ""
    # Which call of «Sugerir etiquetas» may still land: every new call and every reset of
    # the suggestions (`_fill_edit_fields`) moves it, so a late answer finds it changed.
    _ai_hashtags_call: int = 0
    # The CTA field holds several calls to action (`cta_list`); this is the one typed.
    edit_cta_query: str = ""
    # The review decision asks before discarding: "reject" / "regenerate" while the
    # confirmation is open, "" otherwise — a mis-click must not throw a draft away.
    reject_confirm: str = ""
    # m-24842978: the owner just approved this draft on this screen — the decision bar
    # gives way to «Aprobada. Todavía no se publica.» and its way to Tu semana. Cleared
    # whenever a draft (re)loads, so it never claims a decision taken somewhere else.
    just_approved: bool = False
    # …and whether it can be given a day and time yet: an approved publication can still
    # be «aprobada pero no lista»; `approved_note` is why, in the evaluator's words.
    approved_ready: bool = True
    approved_note: str = ""
    action_error: str = ""
    poll_timed_out: bool = False
    poll_elapsed_label: str = ""
    _polling_draft_id: str = ""
    #: m-24820842: «Crear las que faltan» was tapped and is on its way
    finishing_gallery: bool = False
    #: m-24820142: the draft whose 1080p final is being polled ("" = none).
    _final_polling_id: str = ""

    # -- computed -----------------------------------------------------------

    @rx.var
    def content_type_choices(self) -> list[list[str]]:
        return [[opt.value, opt.label] for opt in content_type_options()]

    @rx.var
    def selected_variant(self) -> CopyVariantVM | None:
        if self.draft is None:
            return None
        for variant in self.draft.variants:
            if variant.variant_id == self.selected_variant_id:
                return variant
        return None

    # -- the review editor's helpers -------------------------------------------------

    @rx.var
    def caption_blocking(self) -> list[str]:
        """The brand rules the caption breaks — shown under the caption itself."""
        return [m for m in self.edit_blocking if _is_caption_rule(m)]

    @rx.var
    def other_blocking(self) -> list[str]:
        return [m for m in self.edit_blocking if not _is_caption_rule(m)]

    @rx.var
    def edit_hashtag_chips(self) -> list[str]:
        return hashtag_list(self.edit_hashtags)

    @rx.var
    def hashtag_suggestions(self) -> list[str]:
        """Suggested from what the caption says (catalog matches first)."""
        return caption_hashtag_suggestions(
            self.edit_caption, self.edit_hashtags, extra=self.edit_catalog_tags
        )

    @rx.var
    def hook_count_label(self) -> str:
        return f"{len(self.edit_hook)}/{HOOK_LIMIT}"

    @rx.var
    def caption_count_label(self) -> str:
        return f"{len(self.edit_caption)}/{CAPTION_LIMIT}"

    @rx.var
    def hashtag_count_label(self) -> str:
        """m-25026376 (UX): «N de 5 recomendadas»; the 30 cap stays in `add_hashtag`."""
        return hashtag_count_label(len(hashtag_list(self.edit_hashtags)))

    @rx.var
    def hashtags_over_notice(self) -> str:
        """m-25026376: one line past five tags — a notice, never a block."""
        return hashtags_over_notice(
            len(hashtag_list(self.edit_hashtags)),
            editing=self.edit_mode,
            can_edit=self.draft is not None and self.draft.can_edit,
        )

    @rx.var
    def cta_chips(self) -> list[str]:
        return cta_list(self.edit_cta)

    @rx.var
    def cta_suggestions(self) -> list[str]:
        chosen = set(cta_list(self.edit_cta))
        return [c for c in CTA_SUGGESTIONS if c not in chosen]

    @rx.event
    def add_cta(self, text: str) -> None:
        items = cta_list(self.edit_cta)
        for item in cta_list(text):
            if item not in items:
                items.append(item)
        self.edit_cta = format_ctas(items)

    @rx.event
    def remove_cta(self, text: str) -> None:
        self.edit_cta = format_ctas([c for c in cta_list(self.edit_cta) if c != text])

    @rx.event
    def set_edit_cta_query(self, value: str) -> None:
        self.edit_cta_query = value

    @rx.event
    def add_typed_cta(self) -> None:
        self.add_cta(self.edit_cta_query)
        self.edit_cta_query = ""

    def _ai_ideas(self, kind: str) -> list[HashtagIdeaVM]:
        chosen = set(hashtag_list(self.edit_hashtags))
        return [h for h in self.ai_hashtags if h.kind == kind and h.tag not in chosen]

    @rx.var
    def ai_popular(self) -> list[HashtagIdeaVM]:
        return self._ai_ideas("popular")

    @rx.var
    def ai_niche(self) -> list[HashtagIdeaVM]:
        return self._ai_ideas("nicho")

    @rx.var
    def ai_brand(self) -> list[HashtagIdeaVM]:
        return self._ai_ideas("marca")

    @rx.var
    def ai_pending_count(self) -> int:
        chosen = set(hashtag_list(self.edit_hashtags))
        return sum(1 for h in self.ai_hashtags if h.tag not in chosen)

    @rx.var
    def ai_best_to_add(self) -> list[str]:
        """What «Agregar las N mejores» adds: up to five counting the chosen ones."""
        return best_ideas_to_add(self.ai_hashtags, hashtag_list(self.edit_hashtags))

    @rx.var
    def ai_best_pending_count(self) -> int:
        return len(self.ai_best_to_add)

    @rx.var
    def ai_best_button_label(self) -> str:
        return best_ideas_button_label(self.ai_best_pending_count)

    @rx.event
    def add_all_ai_hashtags(self) -> None:
        """m-25026376: adds only the marked ideas, and only up to five in all."""
        self.add_hashtag(" ".join(self.ai_best_to_add))

    @rx.event(background=True)
    async def suggest_hashtags_ai(self):
        """«Sugerir etiquetas»: the whole caption to Claude, with the catalog's real tags for
        its words (and how often they were seen) as grounding."""
        async with self:
            if self.ai_hashtags_loading:
                return
            caption, current = self.edit_caption, hashtag_list(self.edit_hashtags)
            if not caption.strip():
                self.ai_hashtags_note = "Escribe primero el texto de la publicación."
                return
            self.ai_hashtags_loading = True
            self.ai_hashtags_note = ""
            self._ai_hashtags_call += 1
            call = self._ai_hashtags_call
        try:
            ids = await self._session_ids()
        except Exception as exc:  # noqa: BLE001 — the button must never stay stuck
            logger.warning("caption hashtags: session failed: %s", type(exc).__name__)
            async with self:
                if self._ai_hashtags_call == call:
                    self.ai_hashtags_loading = False
                    self.ai_hashtags_note = (
                        "No se pudieron generar sugerencias ahora. Inténtalo de nuevo."
                    )
            return
        api_key = os.environ.get("QUALIFY_ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            async with self:
                if self._ai_hashtags_call == call:
                    self.ai_hashtags_loading = False
                    self.ai_hashtags_note = "Las sugerencias no están disponibles ahora mismo."
            return

        def run() -> list[HashtagIdeaVM]:
            from qualify_api.claude_tools import Attribution
            from qualify_api.hashtags.caption import (
                FEATURE,
                SeenTag,
                WatchedTag,
                named_in_text,
                suggest_for_caption,
            )

            seen: list[SeenTag] = []
            if ids is not None:
                try:
                    from qualify_api.hashtags import catalog as hashtag_catalog

                    # m-25026377: most watched in the last 90 days first; with no
                    # views known the order is exactly `resolve`'s. The model still
                    # reads `tag (seen_count)` — only the list's order changed.
                    for term in caption_keywords(caption, limit=8):
                        for hit in hashtag_catalog.REPOSITORY.resolve_popular(
                            ids[0], term, limit=4, min_similarity=0.5
                        ):
                            if all(s.tag != hit.hashtag.tag for s in seen):
                                seen.append(SeenTag(hit.hashtag.tag, hit.hashtag.seen_count))
                except Exception as exc:  # noqa: BLE001 — grounding is optional
                    logger.info("caption hashtags: catalog skipped (%s)", type(exc).__name__)
            # m-25032581: the tags that go with the business's rubro tags on the most
            # watched videos of the weekly read. Best effort, like the catalog above.
            watched: list[WatchedTag] = []
            if ids is not None:
                try:
                    from qualify_api.hashtags import catalog as hashtag_catalog
                    from qualify_api.hashtags import weekly as hashtag_weekly

                    rubro = hashtag_weekly.RUBRO_SOURCE.rubro(ids[0]).tags
                    if rubro:
                        watched = [
                            WatchedTag(c.tag, views=c.views, posts=c.posts, kind=c.kind)
                            for c in hashtag_catalog.REPOSITORY.companions(ids[0], rubro)
                        ]
                except Exception as exc:  # noqa: BLE001 — grounding is optional
                    logger.info("caption hashtags: companions skipped (%s)", type(exc).__name__)
            # m-24955649: booked to the session's business («sin negocio» without one)
            attribution = (
                Attribution(tenant_id=ids[0], brand_id=ids[1], feature=FEATURE)
                if ids
                else Attribution.no_business(FEATURE)
            )
            picks = suggest_for_caption(
                caption,
                seen=seen,
                watched=watched,
                current=current,
                api_key=api_key,
                attribution=attribution,
            )
            # Picks come best first (`suggest_for_caption`); the first five eligible are
            # marked — a watched tag only when the text names it (m-25032581).
            return mark_best_ideas(
                [
                    HashtagIdeaVM(
                        tag=p.tag,
                        kind=p.kind,
                        reason=p.reason,
                        seen_label=seen_label(p.seen_count),
                        watched=p.watched,
                        in_text=p.watched and named_in_text(p.tag, caption),
                    )
                    for p in picks
                ]
            )

        try:
            ideas = await asyncio.to_thread(run)
        except Exception as exc:  # noqa: BLE001 — the editor keeps working without it
            logger.warning("caption hashtags failed: %s", type(exc).__name__)
            async with self:
                if self._ai_hashtags_call == call:  # else: another text, nothing to say
                    self.ai_hashtags_loading = False
                    self.ai_hashtags_note = (
                        "No se pudieron generar sugerencias ahora. Inténtalo de nuevo."
                    )
            return
        async with self:
            if self._ai_hashtags_call != call:  # the owner left this text meanwhile
                return
            self.ai_hashtags = ideas
            self.ai_hashtags_loading = False
            self.ai_hashtags_note = "" if ideas else "No hubo sugerencias nuevas para este texto."

    @rx.event
    def add_hashtag(self, tag: str) -> None:
        tags = hashtag_list(self.edit_hashtags)
        for new in hashtag_list(tag):
            if new not in tags and len(tags) < HASHTAG_LIMIT:
                tags.append(new)
        self.edit_hashtags = format_hashtags(tags)

    @rx.event
    def remove_hashtag(self, tag: str) -> None:
        self.edit_hashtags = format_hashtags(
            [t for t in hashtag_list(self.edit_hashtags) if t != tag]
        )

    @rx.event
    def set_edit_hashtag_query(self, value: str) -> None:
        self.edit_hashtag_query = value

    @rx.event
    def add_typed_hashtag(self) -> None:
        self.add_hashtag(self.edit_hashtag_query)
        self.edit_hashtag_query = ""

    @rx.event(background=True)
    async def load_catalog_hashtags(self) -> None:
        """Ask the brand's hashtag catalog what people tag the caption's words with — real
        tags first among the suggestions. Best effort: no catalog, no answer, no error."""
        async with self:
            terms = caption_keywords(self.edit_caption)
        if not terms:
            return
        ids = await self._session_ids()
        if ids is None:
            return
        tenant_id = ids[0]

        def lookup() -> list[str]:
            from qualify_api.hashtags import catalog as hashtag_catalog

            found: list[str] = []
            for term in terms:
                # m-25026377: the catalog's tags most watched lately first
                for hit in hashtag_catalog.REPOSITORY.resolve_popular(
                    tenant_id, term, limit=2, min_similarity=0.55
                ):
                    if hit.hashtag.tag not in found:
                        found.append(hit.hashtag.tag)
            return found[:6]

        try:
            tags = await asyncio.to_thread(lookup)
        except Exception as exc:  # noqa: BLE001 — suggestions never break the editor
            logger.info("hashtag catalog lookup skipped: %s", type(exc).__name__)
            return
        async with self:
            self.edit_catalog_tags = tags

    @rx.var
    def can_approve_now(self) -> bool:
        """§6.5: approve needs a GENERATED draft, a selected variant that passes layer
        1, and no blocking edit failure on screen."""
        variant = self.selected_variant
        return (
            self.draft is not None
            and self.draft.can_approve
            and variant is not None
            and variant.passed
            and not self.edit_blocking
            and not self.edit_mode
            and not self.version_loading
            # founder 2026-10-24: approving counts the videos — not without enough left
            and not self.approve_videos_short
        )

    @rx.var
    def selected_approval_label(self) -> str:
        if self.draft is None or self.selected_variant is None:
            return ""
        version = next(
            (
                row.label
                for row in self.draft.versions
                if row.version_id == self.draft.viewed_version_id
            ),
            "",
        )
        choice = self.selected_variant.label
        return (
            f"Aprobar\u00e1s {version} \u00b7 {choice}" if version else f"Aprobar\u00e1s {choice}"
        )

    @rx.var
    def approve_label(self) -> str:
        """«Aprobar esta versión» over a Seedance 2.5 draft (m-24820142): approving it
        also orders its 1080p final."""
        draft = self.draft
        if draft is not None and draft.video_draft.state == VIDEO_DRAFT:
            return APPROVE_VERSION_LABEL
        return "Aprobar"

    @rx.var
    def review_video_key(self) -> str:
        """EF-18 (m-25026598): the key of the video the piece's page shows — what its
        contact sheet must have been made from ("" = no video, or a previous version on
        screen: the sheet belongs to the version that would be approved)."""
        draft = self.draft
        if draft is None or draft.viewing_previous_version:
            return ""
        return next((item.key for item in draft.media if item.media_type == "video"), "")

    @rx.var
    def kind_is_video(self) -> bool:
        return self.brief_kind in ("avatar_video", "animated_avatar_video")

    @rx.var
    def kind_is_flyer(self) -> bool:
        return self.brief_kind == "static_flyer"

    @rx.var
    def kind_takes_images(self) -> bool:
        """Background and product images: every kind but the creator's script."""
        return self.brief_kind in (
            "avatar_video",
            "animated_avatar_video",
            "static_flyer",
            "carousel",
        )

    # -- the carousel's slides (§ request 2026-10-09) -----------------------------------
    #
    # A strip of thumbnails, Instagram's order (option A, chosen 2026-10-09): «+» offers
    # the three kinds of slide, a thumbnail opens its slide in the editor below.

    @rx.var
    def carousel_slide_count(self) -> int:
        """Slides the carousel will have, the closing one included."""
        return len(self.carousel_slides) + int(self.carousel_closing)

    @rx.var
    def carousel_full(self) -> bool:
        return len(self.carousel_slides) >= _GALLERY_SLIDES

    # -- the gallery (§ request 2026-10-14) --------------------------------------------

    def _three_slides(self) -> list[dict[str, str]]:
        """A gallery opens on its three slides, each a generated scene with no photo yet
        (§ 2026-10-14, «quita las imágenes por defecto»): each one picks its own among
        the catalog product's photos."""
        slides = [_new_slide("generated") for _ in range(_GALLERY_SLIDES)]
        # the title (the hook) opens the gallery: the first slide is what the feed shows
        slides[0]["text"] = "hook"
        return slides

    def _video_slides(self, *, besides: int = -1) -> int:
        return sum(
            1
            for index, slide in enumerate(self.carousel_slides)
            if index != besides and _is_video_slide(slide)
        )

    @rx.var
    def carousel_video_taken(self) -> bool:
        """Another slide already is the gallery's one video."""
        return self._video_slides(besides=self._carousel_index()) >= _GALLERY_MAX_VIDEOS

    @rx.event
    def set_slide_source(self, source: str) -> rx.event.EventSpec | None:
        """The open slide's kind: a generated scene, that scene animated (the gallery's
        one video), or a piece the brand already made (chosen in the picker)."""
        index = self._carousel_index()
        if index < 0:
            return None
        if source == "existing":
            self.piece_picker_open = True
            if not self.piece_items and not self.pieces_loading:
                return CreativeState.load_brand_pieces
            return None
        if source not in _SLIDE_SOURCES:
            return None
        if source == "animated" and self.carousel_video_taken:
            self.carousel_notice = _GALLERY_ONE_VIDEO
            return None
        current = self.carousel_slides[index]
        slide = _new_slide(source)
        slide["uid"] = current.get("uid") or slide["uid"]
        if current["source"] not in ("existing", "stock"):
            slide.update(
                {
                    field: current.get(field, slide.get(field, ""))
                    for field in (
                        "scene",
                        "photo_key",
                        "photo_name",
                        "guide_key",
                        "guide_name",
                        "guide_set",
                        "background",
                        "text",
                        "ref_key",
                        "ref_name",
                        "audio",
                    )
                    if field in current or field in slide
                }
            )
            if source != "animated":
                slide["audio"] = ""  # only the video has sound of its own
                # review: its motion goes with the animation; photo and style stay
                slide["ref_key"], slide["ref_name"] = "", ""
        slides = [dict(s) for s in self.carousel_slides]
        slides[index] = slide
        self.carousel_slides = slides
        self._pinterest_context_epoch += 1
        self._prune_pinterest_sources()
        self.piece_picker_open = False
        self.carousel_notice = ""
        return None

    @rx.event
    def start_slide_drag(self, index: int) -> None:
        """A thumbnail lifted (HTML5 drag and drop): which one moves."""
        self.carousel_drag_from = int(index)

    @rx.event
    def drop_slide(self, index: int) -> None:
        """Dropped on another thumbnail: the lifted slide takes its place; the editor
        follows it."""
        start, target = self.carousel_drag_from, int(index)
        self.carousel_drag_from = -1
        slides = list(self.carousel_slides)
        if start == target or not (0 <= start < len(slides) and 0 <= target < len(slides)):
            return
        slides.insert(target, slides.pop(start))
        self._pinterest_context_epoch += 1
        self.carousel_slides = slides
        self.carousel_selected = target

    @rx.var
    def carousel_slide_rows(self) -> list[dict[str, str]]:
        """The strip's thumbnails: each row with its 1-based number, whether it is the one
        being edited and what its text label says."""
        selected = self._carousel_index()
        plan = self._carousel_plan()
        rows: list[dict[str, str]] = []
        for index, slide in enumerate(self.carousel_slides):
            row = dict(slide)
            # round 14: its photo, else its style (a draft's guide read as one)
            if slide.get("source") in ("generated", "animated"):
                row["photo_key"] = plan[index]["photo"] or plan[index]["guide"]
            row["n"] = str(index + 1)
            row["uid"] = slide.get("uid") or str(index)
            row["selected"] = "1" if index == selected else ""
            row["text_label"] = {"hook": "Título", "cta": "Botón"}.get(slide.get("text", ""), "")
            rows.append(row)
        return rows

    @rx.var
    def carousel_current(self) -> dict[str, str]:
        """The slide open in the editor below the strip ({} with no slides)."""
        index = self._carousel_index()
        if index < 0:
            return {}
        row = dict(self.carousel_slides[index])
        # a slide made before «Con audio» (2026-10-23) reads as silent, not undefined
        row.setdefault("audio", "")
        row["n"] = str(index + 1)
        row["first"] = "1" if index == 0 else ""
        row["last"] = "1" if index == len(self.carousel_slides) - 1 else ""
        return row

    def _carousel_index(self) -> int:
        if not self.carousel_slides:
            return -1
        return max(0, min(self.carousel_selected, len(self.carousel_slides) - 1))

    def _replace_slide(self, index: int, **fields: str) -> None:
        if fields.keys() - {"photo_key", "photo_name", "ref_key", "ref_name"}:
            self._pinterest_context_epoch += 1
        slides = [dict(slide) for slide in self.carousel_slides]
        slides[index].update(fields)
        self.carousel_slides = slides
        self._prune_pinterest_sources()

    @rx.event
    def select_carousel_slide(self, index: int) -> None:
        if 0 <= int(index) < len(self.carousel_slides):
            self._pinterest_context_epoch += 1
            self.carousel_selected = int(index)
            self.carousel_adding = False
            self.piece_picker_open = False
            if self.media_drawer_target in _CLOSE_ON_PICK and self.media_drawer_target != (
                "background"
            ):
                self.media_drawer_open = False  # the slide's own drawer goes with it

    @rx.event
    def toggle_carousel_adding(self) -> None:
        self.carousel_adding = not self.carousel_adding and not self.carousel_full
        self.piece_picker_open = False

    @rx.event
    def add_carousel_slide(self, source: str) -> None:
        """A new slide at the end of the strip, open in the editor."""
        if source not in _SLIDE_SOURCES or self.carousel_full:
            return
        self._pinterest_context_epoch += 1
        self.carousel_slides = [*self.carousel_slides, _new_slide(source)]
        self.carousel_selected = len(self.carousel_slides) - 1
        self.carousel_adding = False

    @rx.event
    def remove_carousel_slide(self, index: int) -> None:
        slides = list(self.carousel_slides)
        index = int(index)
        if 0 <= index < len(slides):
            self._pinterest_context_epoch += 1
            slides.pop(index)
            self.carousel_slides = slides
            self.carousel_selected = max(0, min(self.carousel_selected, len(slides) - 1))
            self._prune_pinterest_sources()

    @rx.event
    def move_carousel_slide(self, index: int, delta: int) -> None:
        """Swap a slide with its neighbour; the editor follows it."""
        slides = list(self.carousel_slides)
        index, target = int(index), int(index) + int(delta)
        if 0 <= index < len(slides) and 0 <= target < len(slides):
            self._pinterest_context_epoch += 1
            slides[index], slides[target] = slides[target], slides[index]
            self.carousel_slides = slides
            self.carousel_selected = target

    @rx.event
    def set_slide_field(self, index: int, field: str, value: str) -> None:
        """One field of one slide, kept to the values `CarouselSlide` takes."""
        allowed = {
            "scene": None,
            "background": ("1", ""),
            "text": (*_SLIDE_TEXTS, "cta"),
            "seconds": SLIDE_SECONDS,
            "audio": ("1", ""),
        }
        index = int(index)
        if field not in allowed or not 0 <= index < len(self.carousel_slides):
            return
        value = str(value)
        if field == "scene":
            value = value[:600]
        elif value not in allowed[field]:  # type: ignore[operator]
            return
        source = self.carousel_slides[index]["source"]
        if source == "existing":
            return  # a reused piece goes as it is
        if source == "stock":
            # a stock video always carries words: the title, or else the CTA button
            if field != "text":
                return
            value = value if value in ("hook", "cta") else "cta"
        elif value == "cta" and field == "text":
            return  # not offered on a generated slide: its scene holds the button
        if field == "audio" and value and source != "animated":
            return  # only the gallery's video has sound of its own (§ 2026-10-23)
        self._replace_slide(index, **{field: value})
        if field == "text" and value == "hook":
            # the title is the same hook on every slide: it goes on one only (2026-10-14)
            slides = [dict(slide) for slide in self.carousel_slides]
            for other, slide in enumerate(slides):
                if other != index and slide.get("text") == "hook":
                    slide["text"] = "cta" if slide.get("source") == "stock" else "none"
            self.carousel_slides = slides

    @rx.event
    def toggle_slide_title(self, index: int) -> None:
        """The title switch of a slide: on here (and off on the others), or off."""
        index = int(index)
        if 0 <= index < len(self.carousel_slides):
            on = self.carousel_slides[index].get("text") != "hook"
            self.set_slide_field(index, "text", "hook" if on else "none")

    @rx.event
    def toggle_slide_background(self, index: int) -> None:
        index = int(index)
        if 0 <= index < len(self.carousel_slides):
            current = self.carousel_slides[index].get("background", "1")
            self.set_slide_field(index, "background", "" if current else "1")

    @rx.event
    def toggle_slide_audio(self, index: int) -> None:
        """«Con audio» on the animated slide (§ request 2026-10-23): its video comes with
        the sound the video model makes for it."""
        index = int(index)
        if 0 <= index < len(self.carousel_slides):
            current = self.carousel_slides[index].get("audio", "")
            self.set_slide_field(index, "audio", "" if current else "1")

    @rx.event
    async def handle_slide_reference_upload(self, files: list[rx.UploadFile]) -> None:
        """The motion reference of the animated slide open in the editor (§ request
        2026-10-19): one video; a new one replaces it."""
        index = self._carousel_index()
        if index < 0 or self.carousel_slides[index]["source"] != "animated":
            return
        saved = await self._save_uploads(files[:1])
        if saved:
            key, name = saved[0]
            self._replace_slide(index, ref_key=key, ref_name=name)

    @rx.event
    def clear_slide_reference(self) -> None:
        index = self._carousel_index()
        if index >= 0:
            self._replace_slide(index, ref_key="", ref_name="")

    @rx.event
    async def handle_slide_photo_upload(self, files: list[rx.UploadFile]) -> None:
        """The product photo of the slide open in the editor (§ 2026-10-09: uploaded in
        the slide itself). One photo per slide; a new one replaces it."""
        index = self._carousel_index()
        if index < 0 or self.carousel_slides[index]["source"] in ("existing", "stock"):
            self._end_photo_upload()  # m-25017273: never a spinner left behind
            return
        saved = await self._save_uploads(files[:1])
        if saved:
            key, name = saved[0]
            self._replace_slide(index, photo_key=key, photo_name=name)

    @rx.event
    def set_slide_photo_from_catalog(self, key: str) -> None:
        """The open slide's photo, picked among the catalog product's — only those.
        Picking the one it already has takes it off (the scene from its words alone)."""
        index = self._carousel_index()
        if index < 0 or key not in self._selected_product_photo_keys:
            return
        slide = self.carousel_slides[index]
        if slide["source"] in ("existing", "stock"):
            return
        if slide.get("photo_key") == key:
            self._replace_slide(index, photo_key="", photo_name="")
        else:
            self._replace_slide(index, photo_key=key, photo_name=_CATALOG_PHOTO)

    @rx.event
    def clear_slide_photo(self) -> None:
        index = self._carousel_index()
        if index >= 0:
            self._replace_slide(index, photo_key="", photo_name="")

    @rx.event
    def set_carousel_closing(self, value: bool) -> None:
        if value and len(self.carousel_slides) >= _CAROUSEL_MAX:
            return
        self.carousel_closing = bool(value)

    @rx.event
    def toggle_piece_picker(self) -> rx.event.EventSpec | None:
        self.piece_picker_open = not self.piece_picker_open
        if self.piece_picker_open and not self.piece_items and not self.pieces_loading:
            return CreativeState.load_brand_pieces
        return None

    @rx.event(background=True)
    async def load_brand_pieces(self) -> None:
        """«De una pieza»: the images and videos of the brand's own drafts. A list that
        cannot be read leaves the picker empty, never the carousel blocked."""
        async with self:
            self.pieces_loading = True
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.pieces_loading = False
            return
        tenant_id, brand_id, _ = ids
        try:
            items = list(await asyncio.to_thread(brand_pieces, tenant_id, brand_id))
        except Exception as exc:  # noqa: BLE001 — the other slides still work
            logger.warning("brand pieces unreadable: %s", type(exc).__name__)
            items = []
        async with self:
            self.piece_items = items
            self.pieces_loading = False
            self._pieces_loaded_at = time.time()

    def _pieces_stale(self) -> bool:
        """Live test 2026-11-03 (broken «Publicaciones» thumbnails): each `view` is an
        `/r2media` token that dies after `VIEW_TTL_SECONDS`; a list read earlier in the
        session must be read again — with fresh tokens — before its pictures expire."""
        return time.time() - self._pieces_loaded_at > PIECE_VIEWS_FRESH_SECONDS

    @rx.event
    def pick_piece(self, key: str) -> None:
        """A file of one of the brand's pieces as the open slide (§ 2026-10-14: the
        gallery's three slides change kind, they are not added) — a video only while no
        other slide is the gallery's one video."""
        item = next((item for item in self.piece_items if item.get("key") == key), None)
        if item is None:
            return
        index = self._carousel_index()
        if item.get("media_type") == "video" and (
            self._video_slides(besides=index) >= _GALLERY_MAX_VIDEOS
        ):
            self.carousel_notice = _GALLERY_ONE_VIDEO
            return
        slide = _new_slide("generated")
        slide.update(
            source="existing",
            key=item["key"],
            label=item.get("label", ""),
            view=item.get("view", ""),
            media_type=item.get("media_type", "image"),
        )
        slides = [dict(s) for s in self.carousel_slides]
        if index >= 0:
            slide["uid"] = slides[index].get("uid") or slide["uid"]
        if index < 0:
            slides.append(slide)
            index = len(slides) - 1
        else:
            slides[index] = slide
        self.carousel_slides = slides
        self.carousel_selected = index
        self._pinterest_context_epoch += 1
        self._prune_pinterest_sources()
        self.piece_picker_open = False
        self.carousel_adding = False
        self.carousel_notice = ""

    @rx.var
    def format_options(self) -> list[list[str]]:
        """[value, label] of the formats the chosen kind offers, its default first."""
        try:
            kind = ContentKind(self.brief_kind)
        except ValueError:
            return []
        if kind is ContentKind.TEMPLATE:
            formats = _TEMPLATE_FORMATS["video" if self.gen_category == "ad" else "template"]
        elif kind is ContentKind.STATIC_FLYER:
            formats = _FLYER_FORMATS
        else:
            formats = kind.formats
        return [[fmt.value, _FORMAT_LABELS[fmt.value]] for fmt in formats]

    @rx.var
    def effective_format(self) -> str:
        options = [value for value, _ in self.format_options]
        if self.brief_format in options:
            return self.brief_format
        return options[0] if options else "feed_4_5"

    @rx.var
    def effective_format_label(self) -> str:
        return _FORMAT_LABELS.get(self.effective_format, "")

    @rx.var
    def gen_views(self) -> list[str]:
        """The views of the chosen option, in order (`generator_views`)."""
        return generator_views(self.gen_category, self.brief_kind)

    def _gen_steps(self) -> list[tuple[str, list[str]]]:
        return generator_steps(
            self.gen_category, self.brief_kind, editor=self._clip_idea_in_editor()
        )

    def _clip_idea_in_editor(self) -> bool:
        """ED-06 (m-25026636): the Clip's context lives in «Arma tu video», so the video
        walks 3 steps — the editor is its step 1, or a reel's plan is on its way to it
        (`_clip_reel_blocks_due`). Off the switches nothing changes: 4 steps."""
        return self.clip_editor_shown or self._clip_reel_blocks_due()

    def _clip_reel_blocks_due(self) -> bool:
        """«Hacer uno parecido» with `QUALIFY_CLIP_AI_PARTS` on (ED-06, PR 7): the reel's
        plan goes into the editor as blocks — while its analysis is on its way, and once
        it is there (`clip_reel_blocks`). A failed analysis or «Armar sin el reel» keeps
        today's 4 steps."""
        if self.clip_reel_blocks:
            return True
        return (
            self.from_reel_ideas
            and clip_editor_vm.editor_shown(
                category=self.gen_category,
                kind=self.brief_kind,
                from_reel=False,
                has_plan=False,
                reel_video=False,
            )
            and ai_block_vm.switch_on()
            and self.reel_wait_phase in (reel_wait_vm.PHASE_WAITING, reel_wait_vm.PHASE_PLANNING)
        )

    def _view_index(self) -> int:
        """The step in front (`gen_step` kept within the kind's steps)."""
        return min(max(self.gen_step, 0), len(self._gen_steps()) - 1)

    @rx.var
    def gen_step_key(self) -> str:
        """The step in front: "show", "say", "how" or "review" (`GENERATOR_STEPS`)."""
        return self._gen_steps()[self._view_index()][0]

    @rx.var
    def gen_step_views(self) -> list[str]:
        """The views the step in front stacks, in order."""
        return self._gen_steps()[self._view_index()][1]

    @rx.var
    def gen_view(self) -> str:
        """The first view of the step in front."""
        return self._gen_steps()[self._view_index()][1][0]

    @rx.var
    def gen_step_count(self) -> str:
        """«Paso N de M» (N6): M counts only this kind's real steps."""
        return f"Paso {self._view_index() + 1} de {len(self._gen_steps())}"

    @rx.var
    def gen_view_steps(self) -> list[dict[str, str]]:
        """The step bar: each step's index, label and whether it is done or current."""
        current = self._view_index()
        editor = self.clip_editor_shown
        return [
            {
                "index": str(index),
                "number": str(index + 1),
                "label": (
                    clip_editor_vm.STEP_TITLE
                    if step == "show" and editor
                    else GENERATOR_STEP_LABELS[step]
                ),
                "done": "true" if index < current else "",
                "current": "true" if index == current else "",
            }
            for index, (step, _views) in enumerate(self._gen_steps())
        ]

    @rx.var
    def gen_is_first_view(self) -> bool:
        return self._view_index() == 0

    @rx.var
    def gen_is_last_view(self) -> bool:
        return self._view_index() == len(self._gen_steps()) - 1

    # -- PASOS-5 (m-24852244): the unified create flow as a step frame ----------------------
    #
    # The create flow is one step frame across the creation steps and the result (the last
    # step's second face). m-24985141: the catalog product is no longer a step of its own —
    # it is optional, chosen in the media drawer's «Tus productos» — so the kind's first
    # step («Qué mostrar», or «Qué decir» for a script) is step 1 and
    # the counter is «Paso N de M», M = this kind's real creation steps (N6: skipped steps
    # never count). See `docs/design-system.md` §4.5.

    #: The step keys the create flow's body dispatches on.
    CREATE_STEP_FORM = "form"
    CREATE_STEP_RESULT = "result"

    #: The step the frame shows: "form" on the creation steps, "result" once a piece is
    #: generated.
    @rx.var
    def create_step_key(self) -> str:
        if self.generator_view == "result":
            return self.CREATE_STEP_RESULT
        return self.CREATE_STEP_FORM

    #: True when the frame owns the page (form, result — not discover/variations).
    @rx.var
    def create_uses_step_frame(self) -> bool:
        return self.gen_mode not in ("discover", "variations")

    @rx.var
    def create_step_m(self) -> int:
        """The flow's total: the creation steps this kind shows (N6)."""
        return max(len(self._gen_steps()), 1)

    @rx.var
    def create_step_n(self) -> int:
        """The flow's 1-based step: 1 = «Qué mostrar» … M = «Revisa y crea» (and the
        result, its second face)."""
        if self.generator_view == "result":
            return self.create_step_m
        return self._view_index() + 1

    @rx.var
    def create_step_title(self) -> str:
        """The step's name as the page's one ``h1`` (§4.5)."""
        if self.generator_view == "result":
            return "Tu publicación"
        if self.gen_step_key == "show" and self.clip_editor_shown:
            return clip_editor_vm.STEP_TITLE  # ED-02 «Arma tu video»
        return GENERATOR_STEP_LABELS.get(self.gen_step_key, "Crear publicación")

    @rx.var
    def create_has_back(self) -> bool:
        """«Atrás» is never on step 1: there the way out is «‹ Inicio»."""
        return self.create_step_n > 1

    @rx.var
    def create_primary_busy(self) -> bool:
        """m-24971284: «Crear» was pressed and the piece is being created — the foot's
        primary shows the kit's ring and says so until the result shows."""
        return self.is_submitting and self.generator_view != "result" and self.gen_is_last_view

    @rx.var(cache=False)
    def create_primary_label(self) -> str:
        """The foot's primary: «Siguiente» (every step but the last), «Crear» (the
        last) — «Creando tu publicación…» while it runs — and «Revisar y aprobar»
        (result). UI-6: a video by parts says «Crear las n partes». Uncached: it reads
        the backend-only plan."""
        if self.generator_view == "result":
            return "Revisar y aprobar"
        if self.gen_is_last_view:
            if self.is_submitting:
                return CREATING_LABEL
            if self._reel_plan_open():
                return reel_parts_vm.create_all_label(len(self._reel_plan))
            return "Crear"
        return "Siguiente"

    @rx.var(cache=False)
    def create_primary_disabled(self) -> bool:
        if self.generator_view == "result":
            return (
                self.gen_draft_id == ""
                or not self.gen_is_done
                or (self.gen_draft is not None and self.gen_draft.queue.cancelled)
            )
        if self.gen_is_last_view:
            if self.is_submitting or self.gen_generating:
                return True
            if self._reel_review_open():
                # UI-6: all or nothing — the body says why (`reel_create_all_reason`)
                return self._reel_review().all_reason != ""
            if self._carousel_too_many():
                return True
            if self._clip_refs_over():
                return True  # m-25142725: an AI part over its cap, off any step
            if self._clip_ai_create_off() or self._clip_blocks_queue_off():
                return (
                    True  # the generation queue is off for AI parts or avatars (its reason beside)
                )
            return self.gen_exhausted != ""
        # UI-2: «Siguiente» waits for the reel's analysis (or for a way forward);
        # ED-13: on «Arma tu video», for texts that can be made (criterion 3)
        return (
            self._reel_wait_holds_next()
            or self._clip_text_holds_next()
            or bool(self._clip_ai_missing())  # ED-07 (D10): each AI part says what happens
        )

    @rx.var(cache=False)
    def create_reason(self) -> str:
        """Why the primary is disabled, read beside the button (§5.8). Empty when valid."""
        if self.generator_view == "result":
            if self.gen_draft is not None and self.gen_draft.queue.cancelled:
                return self.gen_draft.queue.note
            return (
                "Disponible cuando termine de crearse la publicación."
                if not self.gen_is_done
                else ""
            )
        if self._reel_wait_holds_next() and not self.gen_is_last_view:
            return self.reel_wait_reason
        if self._clip_text_holds_next() and not self.gen_is_last_view:
            return self._clip_text_problem()  # ED-13: two texts in one place, …
        if self._clip_ai_missing() and not self.gen_is_last_view:
            return self._clip_ai_missing()  # ED-07 (D10): «Falta contar qué pasa…»
        if self.gen_is_last_view and self._reel_review_open() and not self.is_submitting:
            return self._reel_review().foot_reason  # UI-6: the long one is in the body
        if self.gen_is_last_view and self._carousel_too_many():
            return CAROUSEL_TOO_MANY
        if self.gen_is_last_view and self._clip_refs_over():
            return self._clip_refs_over()[0]  # m-25142725: not on the editor's step only
        if self.gen_is_last_view and self._clip_blocks_queue_off():
            return self._clip_blocks_queue_off()  # AI parts or avatars need the queue on
        if self.gen_is_last_view and self._clip_ai_create_off():
            return ai_block_vm.CREATE_OFF_SHORT  # ED-07: until PR 2 (the body says the rest)
        return ""

    def _carousel_too_many(self) -> bool:
        """A carousel whose slides use more than the brief takes (photo and style are
        each an entry, `MediaInputs.product_keys` ≤ 10): said before «Crear»."""
        if self.brief_kind != "carousel":
            return False
        keys, _roles, _slides = self._carousel_brief_slides(False)
        return len(keys) > MAX_PRODUCT_IMAGES

    @rx.var
    def gen_sections(self) -> list[str]:
        """The sections the chosen kind shows (`generator_sections`)."""
        return generator_sections(self.brief_kind)

    @rx.var
    def gen_section_numbers(self) -> dict[str, int]:
        """Each shown section's number, 1-based: they renumber as the kind changes."""
        return {key: n for n, key in enumerate(generator_sections(self.brief_kind), 1)}

    @rx.var
    def gen_generating(self) -> bool:
        """A piece is being created or is still generating: Generar waits for it."""
        if self.is_submitting:
            return True
        return (
            (self.generator_view == "result" or bool(self.gen_draft_id))
            and not self.gen_timed_out
            and (self.gen_draft is None or self.gen_draft.is_drafting)
        )

    @rx.var
    def template_photo_count(self) -> int:
        """Photos the template would get: the piece's own uploads plus the chosen
        catalog product's still ticked, deduplicated."""
        catalog = [k for k in self._selected_product_photo_keys if k not in self.catalog_off]
        return len(set(self.media_product_keys) | set(catalog))

    def _product_keys_in(self, kind: str) -> list[str]:
        """The product photos a piece of `kind` sends: its own, then — for the kinds
        that take them — the catalog product's still ticked (deduplicated, the piece's
        uploads first — the order `build_props` fills the photo port in; since the
        product is chosen first for every option, 2026-10-14, not only a template)."""
        keys = list(self.media_product_keys)
        if kind in _CATALOG_PHOTO_KINDS:
            keys += [k for k in self._catalog_photos_in() if k not in keys]
            keys = keys[:_MAX_PRODUCTS]
        return keys

    def _catalog_photos_in(self) -> list[str]:
        """The catalog product's photos this piece uses: all but those unticked."""
        return [k for k in self._selected_product_photo_keys if k not in self.catalog_off]

    @rx.var
    def carousel_allowed(self) -> bool:
        """The advertising image is one image (§ request 2026-10-09: "quitar la opción de
        carrusel en imágenes publicitarias") — a carousel is its own kind now. A flyer
        brief stored with `carousel` still regenerates as it was asked."""
        return False

    @rx.var
    def gen_waiting_vendor(self) -> bool:
        """m-24852154: the piece's video waits in line longer than usual — it lands in
        Por aprobar on its own, so the screen says the owner need not wait here."""
        return self.gen_draft is not None and self.gen_draft.waiting_vendor

    @rx.var
    def gen_is_drafting(self) -> bool:
        return self.gen_draft is None or self.gen_draft.is_drafting

    @rx.var
    def gen_is_failed(self) -> bool:
        return self.gen_draft is not None and self.gen_draft.is_failed

    @rx.var
    def gen_is_ready(self) -> bool:
        return (
            self.gen_draft is not None
            and not self.gen_draft.is_drafting
            and not self.gen_draft.is_failed
        )

    @rx.var
    def gen_is_done(self) -> bool:
        """The piece finished generating, well or not: until then «Revisar y aprobar» is
        held back (§ request 2026-10-06 — nothing moves on before the video is there)."""
        return self.gen_draft is not None and not self.gen_draft.is_drafting

    @rx.var
    def gen_is_carousel(self) -> bool:
        """More than one image: shown as a carousel, not one under the other."""
        return _is_carousel(self.gen_draft)

    @rx.var
    def draft_is_carousel(self) -> bool:
        return _is_carousel(self.draft)

    @rx.event
    def gen_slide_step(self, delta: int) -> None:
        self.gen_slide = _slide(self.gen_draft, self.gen_slide + delta)

    @rx.event
    def gen_slide_pick(self, index: int) -> None:
        self.gen_slide = _slide(self.gen_draft, index)

    @rx.event
    def draft_slide_step(self, delta: int) -> None:
        self.draft_slide = _slide(self.draft, self.draft_slide + delta)

    @rx.event
    def draft_slide_pick(self, index: int) -> None:
        self.draft_slide = _slide(self.draft, index)

    @rx.event
    def gen_slide_auto(self) -> None:
        """The carousel's own tick: the next slide, back to the first after the last."""
        self.gen_slide = _next_slide(self.gen_draft, self.gen_slide)

    @rx.event
    def draft_slide_auto(self) -> None:
        self.draft_slide = _next_slide(self.draft, self.draft_slide)

    @rx.var
    def gen_kind(self) -> str:
        return self.gen_draft.kind if self.gen_draft is not None else self.brief_kind

    @rx.var
    def gen_variant_vm(self) -> CopyVariantVM | None:
        if self.gen_draft is None or not self.gen_draft.variants:
            return None
        variants = self.gen_draft.variants
        return variants[min(self.gen_variant, len(variants) - 1)]

    @rx.var
    def gen_variant_labels(self) -> list[list[str]]:
        """[index, label] per variant, for the result view's switch."""
        if self.gen_draft is None:
            return []
        return [[str(i), f"Opción {i + 1}"] for i in range(len(self.gen_draft.variants))]

    @rx.var
    def gen_waiting_label(self) -> str:
        return _GEN_WAITING.get(self.gen_kind, "Creando…")

    @rx.var
    def video_on_seedance(self) -> bool:
        return self.video_engine == "seedance"

    @rx.var
    def gen_failure_brand_fix(self) -> bool:
        """«Crear pieza»'s failed result is fixed in «Tu marca» (UX review 2026-11-03 #4)."""
        return needs_brand_fix(self.gen_failure_label)

    @rx.var
    def create_error_brand_fix(self) -> bool:
        """The form's refusal is fixed in «Tu marca» (UX review 2026-11-03 #4)."""
        return needs_brand_fix(self.create_error)

    @rx.var
    def gen_failure_label(self) -> str:
        """The precise reason when the media step gave one (a vendor without credit…),
        else the failure code's translation."""
        if self.gen_draft is None:
            return ""
        if self.gen_draft.failure_detail:
            return self.gen_draft.failure_detail
        return self.gen_draft.failure.label if self.gen_draft.failure is not None else ""

    def _choices(self, kind: str | None) -> list[dict[str, str]]:
        elements = set(self.brand_element_keys)
        additional_logos = set(self.brand_logo_reference_keys)
        main_scene_logo = self.brand_logo_key
        return [
            {
                **item,
                # "1" when the piece uses it: as its logo / an element / the character
                "chosen": (
                    "1"
                    if item.get("key") == self.brand_logo_key
                    or item.get("key") in elements
                    or item.get("key") in additional_logos
                    else ""
                ),
                "logo_role": (
                    "Logo preferido"
                    if item.get("key") == main_scene_logo
                    else "Variante disponible"
                    if item.get("key") in additional_logos
                    else ""
                ),
                "avatar": "1" if item.get("key") == self.avatar_image_key else "",
            }
            for item in self.brand_media_items
            if kind is None or item.get("kind") == kind
        ]

    @rx.var
    def brand_logo_choices(self) -> list[dict[str, str]]:
        """The primary logo and every selected additional scene logo."""
        return self._choices("logo")

    @rx.var
    def brand_primary_logo_label(self) -> str:
        asset = self._brand_asset(self.brand_logo_key)
        return (asset.get("label") or "Logo") if asset is not None else ""

    @rx.var
    def brand_scene_resource_choices(self) -> list[dict[str, str]]:
        """Chosen secondary logos and elements, ordered like their media payload."""
        if self.brief_kind in ("creator_script", "template"):
            return []
        assets = {item["key"]: item for item in self.brand_media_items}
        return [
            {**assets[key], "usage": assets[key].get("usage", "")}
            for key in (*self.brand_logo_reference_keys, *self.brand_element_keys)
            if key in assets
        ]

    @rx.var
    def brand_additional_resource_count(self) -> int:
        return len(set(self.brand_logo_reference_keys) | set(self.brand_element_keys))

    @rx.var
    def logo_in_scene_label(self) -> str:
        """«¿Dónde lo ponemos?»'s first answer in the words of the piece being made:
        «la foto», «las fotos» or «el video» (review 2026-11-04 #4)."""
        return logo_in_scene_text(self.brief_kind)

    @rx.var
    def brand_logo_usage(self) -> str:
        """The selected logo is either a local signature or part of the scene."""
        return "scene" if self.brand_logo_in_scene else "signature"

    @rx.var
    def brand_logo_scene_note(self) -> str:
        """The selected scene logo's actual usage instruction, ready to review."""
        if self.brief_kind in ("creator_script", "template"):
            return ""
        logo = self._brand_asset(self.brand_logo_key)
        if logo is None:
            return ""
        usage = logo.get("usage", "").strip() or "Sin nota de uso: se integrará donde encaje"
        return f"{logo.get('label') or 'Logo'}: {usage}"

    @rx.var
    def brand_element_choices(self) -> list[dict[str, str]]:
        """«Recursos de tu marca» → the other elements, each with its usage note."""
        return self._choices("element")

    @rx.var
    def brand_media_choices(self) -> list[dict[str, str]]:
        """Every Brand Kit image, for the animated character's «O elige del Brand Kit»."""
        return self._choices(None)

    @rx.var
    def product_items(self) -> list[dict[str, str]]:
        return [
            {"key": key, "name": name}
            for key, name in zip(self.media_product_keys, self.media_product_names, strict=False)
        ]

    @rx.var
    def visible_voices(self) -> list[dict[str, str]]:
        """The listed gender's voices — plus the brand's own clone, always."""
        return [
            voice
            for voice in self.voice_options
            if voice.get("own") == "1" or voice.get("gender") == self.voice_gender
        ]

    @rx.var
    def video_reads_with_voice(self) -> bool:
        """OmniHuman: the script is read in a voice the operator picks (§ 2026-10-16)."""
        return self.video_engine == "omnihuman"

    @rx.var
    def selected_needs_upload(self) -> bool:
        for option in self.route_options:
            if option.key == self.selected_route:
                return option.needs_upload
        return False

    @rx.var
    def palette_colors(self) -> list[str]:
        """Non-empty palette entries, in order — the render-side twin of the filtered
        `parts` every Brand Kit wizard palette handler (`commit_picked_color`,
        `set_swatch_color`, `remove_colour` in `creative_wizard_pages.py`) builds from
        this same string. Rendering `kit_palette.split(",")` directly (the previous
        approach) desyncs from that filtered index the moment the palette is empty or
        carries a stray comma — `"".split(",")` is `['']`, not `[]` — which put one
        phantom swatch on screen for a brand-new kit that no click could ever remove
        (`remove_colour` filters empty entries out of `parts` before indexing, so
        index 0 already pointed past the end of the real list)."""
        return [c.strip() for c in self.kit_palette.split(",") if c.strip()]

    @rx.var
    def has_palette_colors(self) -> bool:
        return bool(self.palette_colors)

    # -- helpers ------------------------------------------------------------

    async def _session_ids(self) -> tuple[UUID, UUID, UUID] | None:
        """(tenant, brand, acting user) for the current session, or None (with the
        reason already stored) when any of the three cannot be resolved."""
        async with self:
            auth = await self.get_state(AuthState)
            session_tenant_id = brand_tenant_id(auth)
            cached_brand_id = self._brand_id
        tenant_id = tenant_uuid(session_tenant_id) if session_tenant_id else None
        if tenant_id is None:
            return None
        brand_id: UUID | None
        if cached_brand_id:
            brand_id = UUID(cached_brand_id)
        else:
            brand_id = await asyncio.to_thread(default_brand_id, tenant_id)
            if brand_id is not None:
                async with self:
                    self._brand_id = str(brand_id)
        if brand_id is None:
            return None
        user_id = await asyncio.to_thread(acting_user_id, tenant_id)
        if user_id is None:
            return None
        return tenant_id, brand_id, user_id

    async def _edit_login_context(self) -> tuple[str, str, str]:
        """Read identity under the caller's state lock; never acquire a nested lock."""
        auth = await self.get_state(AuthState)
        return brand_tenant_id(auth), auth._auth_user_id, auth._session_user_id

    def _apply_kit_form(self, form: KitFormVM) -> None:
        self.kit_positioning = form.positioning
        self.kit_ads_destination_url = form.ads_destination_url
        self.kit_audience = form.audience
        self.kit_regional_variant = form.regional_variant
        self.tone_formal_casual = form.tone_formal_casual
        self.tone_sober_enthusiastic = form.tone_sober_enthusiastic
        self.tone_technical_plain = form.tone_technical_plain
        self.tone_brief_elaborate = form.tone_brief_elaborate
        self.kit_do_examples = form.do_examples
        self.kit_dont_examples = form.dont_examples
        self.kit_banned_words = form.banned_words
        self.kit_forbidden_claims = form.forbidden_claims
        self.kit_cta_patterns = form.cta_patterns
        self.kit_palette = form.palette_rgb
        self.kit_font_heading = form.font_heading
        self.kit_font_body = form.font_body
        self.kit_business_perks = form.business_perks

    def tone_is_custom(self) -> bool:
        """Any of the four axes moved off `TONE_DEFAULT`."""
        return any(
            value != TONE_DEFAULT
            for value in (
                self.tone_formal_casual,
                self.tone_sober_enthusiastic,
                self.tone_technical_plain,
                self.tone_brief_elaborate,
            )
        )

    def _kit_form(self) -> KitFormVM:
        return KitFormVM(
            positioning=self.kit_positioning,
            ads_destination_url=self.kit_ads_destination_url,
            audience=self.kit_audience,
            regional_variant=self.kit_regional_variant,
            tone_formal_casual=self.tone_formal_casual,
            tone_sober_enthusiastic=self.tone_sober_enthusiastic,
            tone_technical_plain=self.tone_technical_plain,
            tone_brief_elaborate=self.tone_brief_elaborate,
            do_examples=self.kit_do_examples,
            dont_examples=self.kit_dont_examples,
            banned_words=self.kit_banned_words,
            forbidden_claims=self.kit_forbidden_claims,
            cta_patterns=self.kit_cta_patterns,
            palette_rgb=self.kit_palette,
            font_heading=self.kit_font_heading,
            font_body=self.kit_font_body,
            business_perks=self.kit_business_perks,
        )

    # -- explicit setters (this Reflex version generates none) ----------------

    @rx.event
    def set_kit_positioning(self, value: str) -> None:
        self.kit_positioning = value

    @rx.event
    def set_kit_ads_destination_url(self, value: str) -> None:
        self.kit_ads_destination_url = value

    @rx.event
    def set_kit_audience(self, value: str) -> None:
        self.kit_audience = value

    @rx.event
    def set_kit_regional_variant(self, value: str) -> None:
        self.kit_regional_variant = value

    @rx.event
    def set_kit_do_examples(self, value: str) -> None:
        self.kit_do_examples = value

    @rx.event
    def set_kit_dont_examples(self, value: str) -> None:
        self.kit_dont_examples = value

    @rx.event
    def set_kit_banned_words(self, value: str) -> None:
        self.kit_banned_words = value

    @rx.event
    def set_kit_forbidden_claims(self, value: str) -> None:
        self.kit_forbidden_claims = value

    @rx.event
    def set_kit_cta_patterns(self, value: str) -> None:
        self.kit_cta_patterns = value

    @rx.event
    def set_kit_palette(self, value: str) -> None:
        self.kit_palette = value

    @rx.event
    def set_kit_font_heading(self, value: str) -> None:
        """The brand's ONE typography (§ request 2026-10-05, "solo haz una tipografía"):
        the body face follows it, so whatever reads `font_body` gets the same family."""
        self.kit_font_heading = value
        self.kit_font_body = value

    @rx.event
    def set_kit_font_body(self, value: str) -> None:
        self.kit_font_body = value

    # -- typography previews (Tu brandboard, § request 2026-10-05) ------------------
    # A typed family name is previewed through Google Fonts: the tile links the family's
    # stylesheet and sets it as `font-family`. A family not on Google Fonts just falls
    # back (the browser ignores a 400 stylesheet), so the preview is best-effort by
    # design — the uploaded file, when there is one, is what the tile really shows.

    @rx.var
    def kit_font_heading_family(self) -> str:
        return font_family_css(self.kit_font_heading)

    @rx.var
    def kit_font_body_family(self) -> str:
        return font_family_css(self.kit_font_body)

    @rx.var
    def kit_font_heading_css_url(self) -> str:
        return google_fonts_url(self.kit_font_heading)

    @rx.var
    def kit_font_body_css_url(self) -> str:
        return google_fonts_url(self.kit_font_body)

    @rx.var
    def kit_typography_summary(self) -> str:
        """¿Todo correcto?'s one-line recap: "Montserrat", or "Montserrat · Inter" for a kit
        saved with two faces before there was only one, or ""."""
        names: list[str] = []
        for name in (self.kit_font_heading.strip(), self.kit_font_body.strip()):
            if name and name not in names:
                names.append(name)
        return " · ".join(names)

    # -- the Brand Kit's list fields, as pills ----------------------------------
    # One computed var per list, each naming its own `kit_*` attr: a `getattr` with a
    # dynamic name inside an `@rx.var` registers no dependency and never recomputes.

    @rx.var
    def kit_do_items(self) -> list[str]:
        return _pill_items(self.kit_do_examples)

    @rx.var
    def kit_dont_items(self) -> list[str]:
        return _pill_items(self.kit_dont_examples)

    @rx.var
    def kit_cta_items(self) -> list[str]:
        return _pill_items(self.kit_cta_patterns)

    @rx.var
    def kit_banned_items(self) -> list[str]:
        return _pill_items(self.kit_banned_words)

    @rx.var
    def kit_claims_items(self) -> list[str]:
        return _pill_items(self.kit_forbidden_claims)

    @rx.var
    def kit_perks_items(self) -> list[str]:
        return _pill_items(self.kit_business_perks)

    @rx.var
    def kit_perks_summary(self) -> str:
        """The closed section's one line: «Estacionamiento gratis · Pago en cuotas»."""
        return " · ".join(_pill_items(self.kit_business_perks))

    @rx.var
    def kit_perks_full(self) -> bool:
        """«Lo que ofrece tu negocio» holds as many as the kit keeps: no more «+»."""
        return len(_pill_items(self.kit_business_perks)) >= BUSINESS_PERKS_MAX

    @rx.var
    def kit_perks_count_label(self) -> str:
        """«3 de 12» — how many the owner has, against the kit's limit."""
        return perks_count_label(len(_pill_items(self.kit_business_perks)))

    @rx.event
    def set_kit_pill_draft(self, field: str, value: str) -> None:
        if field in _KIT_PILL_FIELDS:
            self.kit_pill_drafts = {**self.kit_pill_drafts, field: value}

    @rx.event
    def add_kit_pill(self, field: str) -> None:
        """Enter in a list's pill input: the typed value joins the list (a value already
        there, ignoring case, is not added twice) and the input closes back into "+"."""
        self._add_kit_pill(field)

    def _add_kit_pill(self, field: str) -> None:
        attr = _KIT_PILL_FIELDS.get(field)
        if attr is None:
            return
        value = " ".join(self.kit_pill_drafts.get(field, "").split())
        max_items, max_chars = KIT_PILL_LIMITS.get(field, (0, 0))
        if max_chars:
            # the input already stops at the limit; this only guards a pasted value
            value = value[:max_chars].strip()
        if value:
            items = _pill_items(getattr(self, attr))
            full = bool(max_items) and len(items) >= max_items
            if not full and value.casefold() not in {item.casefold() for item in items}:
                setattr(self, attr, "\n".join([*items, value]))
        self.kit_pill_drafts = {**self.kit_pill_drafts, field: ""}
        if self.kit_pill_adding == field:
            self.kit_pill_adding = ""

    @rx.event
    def open_kit_pill_input(self, field: str) -> None:
        """A list's "+": only now does its input appear (one list at a time)."""
        if field in _KIT_PILL_FIELDS:
            self._clear_kit_pill_edit()
            self.kit_pill_adding = field

    @rx.event
    def kit_pill_add_key(self, key: str) -> None:
        """Escape closes the open input and forgets what was typed."""
        if key == "Escape" and self.kit_pill_adding:
            self.kit_pill_drafts = {**self.kit_pill_drafts, self.kit_pill_adding: ""}
            self.kit_pill_adding = ""

    @rx.event
    def kit_pill_add_blur(self, value: str) -> None:
        """Leaving the input adds what was typed, like Enter; left empty, it just puts
        the "+" back (the same rule as Tu rubro's hashtags)."""
        field = self.kit_pill_adding
        if not field:
            return
        if not value.strip():
            self.kit_pill_drafts = {**self.kit_pill_drafts, field: ""}
            self.kit_pill_adding = ""
            return
        self.kit_pill_drafts = {**self.kit_pill_drafts, field: value}
        self._add_kit_pill(field)

    @rx.event
    def remove_kit_pill(self, field: str, index: int) -> None:
        attr = _KIT_PILL_FIELDS.get(field)
        if attr is None:
            return
        items = _pill_items(getattr(self, attr))
        if 0 <= index < len(items):
            del items[index]
            setattr(self, attr, "\n".join(items))
        # the indices behind any open edit just moved
        self._clear_kit_pill_edit()

    @rx.event
    def start_kit_pill_edit(self, field: str, index: int) -> None:
        """Click on a pill of ¿Todo correcto?: that value becomes an input, in place."""
        attr = _KIT_PILL_FIELDS.get(field)
        if attr is None:
            return
        items = _pill_items(getattr(self, attr))
        if 0 <= index < len(items):
            self.kit_pill_edit_field = field
            self.kit_pill_edit_index = index
            self.kit_pill_edit_value = items[index]

    @rx.event
    def set_kit_pill_edit_value(self, value: str) -> None:
        self.kit_pill_edit_value = value

    @rx.event
    def save_kit_pill_edit(self) -> None:
        """Enter or leaving the input: the edited text replaces the value. Emptied, the
        value goes; turned into one the list already has (ignoring case), the two merge."""
        attr = _KIT_PILL_FIELDS.get(self.kit_pill_edit_field)
        index = self.kit_pill_edit_index
        if attr is not None:
            items = _pill_items(getattr(self, attr))
            if 0 <= index < len(items):
                value = " ".join(self.kit_pill_edit_value.split())
                max_chars = KIT_PILL_LIMITS.get(self.kit_pill_edit_field, (0, 0))[1]
                if max_chars:
                    value = value[:max_chars].strip()
                others = {item.casefold() for i, item in enumerate(items) if i != index}
                if not value or value.casefold() in others:
                    del items[index]
                else:
                    items[index] = value
                setattr(self, attr, "\n".join(items))
        self._clear_kit_pill_edit()

    @rx.event
    def cancel_kit_pill_edit(self) -> None:
        self._clear_kit_pill_edit()

    @rx.event
    def kit_pill_edit_key(self, key: str) -> None:
        """Escape leaves the value as it was."""
        if key == "Escape":
            self._clear_kit_pill_edit()

    def _clear_kit_pill_edit(self) -> None:
        self.kit_pill_edit_field = ""
        self.kit_pill_edit_index = -1
        self.kit_pill_edit_value = ""

    @rx.event
    def set_brief_topic(self, value: str) -> None:
        self.brief_topic = value
        # ED-06: typing takes «Pedir una idea»'s last error away
        self.clip_idea_epoch += 1

    @rx.event
    def set_brief_product_ref(self, value: str) -> None:
        self.brief_product_ref = value

    @rx.event
    def set_brief_must_mention(self, value: str) -> None:
        self.brief_must_mention = value

    @rx.event
    def set_brief_must_avoid(self, value: str) -> None:
        self.brief_must_avoid = value

    @rx.var
    def brief_must_mention_items(self) -> list[str]:
        """CREAR-6: «Debe mencionar» as chips."""
        return phrase_list(self.brief_must_mention)

    @rx.var
    def brief_must_avoid_items(self) -> list[str]:
        """CREAR-6: «Debe evitar» as chips."""
        return phrase_list(self.brief_must_avoid)

    @rx.event
    def set_brief_must_mention_draft(self, value: str) -> None:
        self.brief_must_mention_draft = value

    @rx.event
    def set_brief_must_avoid_draft(self, value: str) -> None:
        self.brief_must_avoid_draft = value

    def _flush_phrase_drafts(self) -> None:
        """CREAR-6 (UX review): a phrase typed but never «Agregar»-ed still counts —
        flushed before anything reads «Debe mencionar» / «Debe evitar» (the summary,
        «Potenciar con IA», Generar), so it is never lost without a word."""
        self.brief_must_mention = add_phrase(self.brief_must_mention, self.brief_must_mention_draft)
        self.brief_must_mention_draft = ""
        self.brief_must_avoid = add_phrase(self.brief_must_avoid, self.brief_must_avoid_draft)
        self.brief_must_avoid_draft = ""

    @rx.event
    def submit_must_mention(self, form: dict) -> None:
        """«Agregar» or Intro in «Debe mencionar»: the phrase the browser sent WITH the
        submit (the form resets itself there at once) — never a draft that later
        keystrokes could still be appending to."""
        phrase = str(form.get("phrase") or "")
        self.brief_must_mention = add_phrase(self.brief_must_mention, phrase)
        self.brief_must_mention_draft = ""

    @rx.event
    def submit_must_avoid(self, form: dict) -> None:
        """As `submit_must_mention`, for «Debe evitar»."""
        phrase = str(form.get("phrase") or "")
        self.brief_must_avoid = add_phrase(self.brief_must_avoid, phrase)
        self.brief_must_avoid_draft = ""

    @rx.event
    def add_must_mention_on_key(self, key: str) -> None:
        """The keyboard's Intro / «Listo» in «Debe mencionar» adds the phrase."""
        if key == "Enter":
            self.brief_must_mention = add_phrase(
                self.brief_must_mention, self.brief_must_mention_draft
            )
            self.brief_must_mention_draft = ""

    @rx.event
    def add_must_avoid_on_key(self, key: str) -> None:
        """The keyboard's Intro / «Listo» in «Debe evitar» adds the phrase."""
        if key == "Enter":
            self.brief_must_avoid = add_phrase(self.brief_must_avoid, self.brief_must_avoid_draft)
            self.brief_must_avoid_draft = ""

    @rx.event
    def add_must_mention(self) -> None:
        self.brief_must_mention = add_phrase(self.brief_must_mention, self.brief_must_mention_draft)
        self.brief_must_mention_draft = ""

    @rx.event
    def add_must_avoid(self) -> None:
        self.brief_must_avoid = add_phrase(self.brief_must_avoid, self.brief_must_avoid_draft)
        self.brief_must_avoid_draft = ""

    @rx.event
    def remove_must_mention(self, phrase: str) -> None:
        self.brief_must_mention = remove_phrase(self.brief_must_mention, phrase)

    @rx.event
    def remove_must_avoid(self, phrase: str) -> None:
        self.brief_must_avoid = remove_phrase(self.brief_must_avoid, phrase)

    @rx.event
    def set_edit_hook(self, value: str) -> None:
        self.edit_hook = value

    @rx.event
    def set_edit_caption(self, value: str) -> None:
        self.edit_caption = value

    @rx.event
    def set_edit_hashtags(self, value: str) -> None:
        self.edit_hashtags = value

    @rx.event
    def set_edit_cta(self, value: str) -> None:
        self.edit_cta = value

    @rx.event
    def set_edit_script(self, value: str) -> None:
        self.edit_script = value

    @rx.event
    def set_edit_ads_cta_type(self, value: str) -> None:
        if value in AD_CTA_LABELS:
            self.edit_ads_cta_type = value

    @rx.event
    def set_edit_ads_destination_url(self, value: str) -> None:
        self.edit_ads_destination_url = value

    @rx.var
    def edit_ads_cta_label(self) -> str:
        return AD_CTA_LABELS.get(AdCTA(self.edit_ads_cta_type), "Más información")

    @rx.event
    def use_brand_ad_url(self) -> None:
        if self.edit_mode and self.draft is not None and self.draft.has_ad_destination:
            self.edit_ads_destination_url = self.draft.brand_ads_destination_url

    # -- /brand -------------------------------------------------------------

    # Slider setters: the radix slider reports `list[int | float]`, so the
    # auto-generated scalar setters cannot receive it — these overrides unpack it.
    @rx.event
    def set_tone_formal_casual(self, value: list[int | float]) -> None:
        self.tone_formal_casual = int(value[0])

    @rx.event
    def set_tone_sober_enthusiastic(self, value: list[int | float]) -> None:
        self.tone_sober_enthusiastic = int(value[0])

    @rx.event
    def set_tone_technical_plain(self, value: list[int | float]) -> None:
        self.tone_technical_plain = int(value[0])

    @rx.event
    def set_tone_brief_elaborate(self, value: list[int | float]) -> None:
        self.tone_brief_elaborate = int(value[0])

    @rx.event(background=True)
    async def load_brand(self) -> None:
        """Runs on every `/brand/manual` and `/brand/connect` `on_load` — not just a
        fresh visit (see `_kit_draft_loaded`'s own comment on the field). `readiness`
        is refreshed every time regardless (it is a derived read, not draft data —
        cheap, and other screens editing the same brand should still be reflected);
        the kit FORM is only fetched and applied the first time this session, so nothing
        already typed into the draft this session is ever silently overwritten.

        Errors never set `_kit_draft_loaded`: a failed load must be retryable on the
        next `on_load` (e.g. re-entering the page), not permanently treated as "already
        loaded" with nothing actually in state.
        """
        async with self:
            if self.kit_saving and self._kit_saving_process != PROCESS:
                self.kit_saving = False  # a save lost with its process; a live one stays
            if self._process != PROCESS:
                # Only the brand pages' buttons start these jobs, and every one of those
                # pages runs this event first: none can be live and unseen here.
                await self._forget_dead_jobs()
                self._process = PROCESS
            self.kit_loading = True
            self.kit_error = ""
            self.kit_load_failed = False
            self.kit_notice = ""
            already_loaded = self._kit_draft_loaded
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.kit_loading = False
                self.kit_error = _NO_SESSION if not self._brand_id else _NO_BRAND
                self.kit_load_failed = True
            return
        tenant_id, brand_id, _ = ids
        try:
            verdict = await asyncio.to_thread(brand_readiness, tenant_id, brand_id)
            form = (
                None
                if already_loaded
                else await asyncio.to_thread(load_kit_form, tenant_id, brand_id)
            )
        except SQLAlchemyError as exc:
            logger.error("brand load failed: %s", type(exc).__name__)
            async with self:
                self.kit_loading = False
                self.kit_error = _DB_ERROR
                self.kit_load_failed = True
            return
        async with self:
            self.readiness = verdict
            if not already_loaded:
                if form is not None:
                    self._apply_kit_form(form)
                self._kit_draft_loaded = True
            self.tone_saved_custom = self.tone_is_custom()
            self.kit_loading = False

    async def _forget_dead_jobs(self) -> None:
        """A new process: what this session had «busy» (voice analysis, the brief and
        brandboard reads, the account analysis, the etiquetas' suggestion) died with the
        old one — and would keep «Guardar» and «Siguiente» disabled for good."""
        from .brand_avatar_panel import BrandAvatarState
        from .brand_documents import BrandDocumentState
        from .creative_wizard_pages import BrandConnectState, BrandWizardState
        from .voice_lab import VoiceLabState

        # Resetting only returns the screen to idle: nothing here starts or repeats a job.
        voice = await self.get_state(VoiceLabState)
        voice.analyzing, voice.analysis_stage, voice.cloning = False, "", False
        (await self.get_state(BrandWizardState)).detecting_fonts = False
        (await self.get_state(BrandAvatarState)).working = False
        docs = await self.get_state(BrandDocumentState)
        docs.brief_busy, docs.brief_stage, docs.brandboard_busy = False, "", False
        connect = await self.get_state(BrandConnectState)
        connect.analyzing = connect.suggesting_hashtags = connect.adding_manual = False
        connect.discovering, connect.discovery_running = False, ""

    @rx.event(background=True)
    async def save_kit_form(self) -> None:
        async with self:
            self.kit_error = ""
            self.kit_notice = ""
            form = self._kit_form()
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.kit_error = _NO_SESSION
            return
        tenant_id, brand_id, user_id = ids
        try:
            await asyncio.to_thread(save_kit, tenant_id, brand_id, user_id, form)
            verdict = await asyncio.to_thread(brand_readiness, tenant_id, brand_id)
        except ValidationError as exc:
            first = exc.errors()[0]
            async with self:
                self.kit_error = _KIT_INVALID + str(first.get("msg", ""))
            return
        except SQLAlchemyError as exc:
            logger.error("kit save failed: %s", type(exc).__name__)
            async with self:
                self.kit_error = _DB_ERROR
            return
        async with self:
            self.readiness = verdict
            self.kit_notice = _KIT_SAVED

    # -- /brand/voice (HITL #0) ---------------------------------------------

    @rx.event(background=True)
    async def load_voice(self) -> None:
        async with self:
            self.voice_loading = True
            self.voice_error = ""
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.voice_loading = False
                self.voice_error = _NO_SESSION
            return
        tenant_id, brand_id, _ = ids
        try:
            verdict = await asyncio.to_thread(brand_readiness, tenant_id, brand_id)
            proposal, active = await asyncio.to_thread(load_voice_screen, tenant_id, brand_id)
        except SQLAlchemyError as exc:
            logger.error("voice load failed: %s", type(exc).__name__)
            async with self:
                self.voice_loading = False
                self.voice_error = _DB_ERROR
            return
        async with self:
            self.readiness = verdict
            self.voice_proposal = proposal
            self.voice_active = active
            self.voice_loading = False

    @rx.event(background=True)
    async def distill_voice(self) -> AsyncIterator[None]:
        """S1 'destilar': propose the next profile from the kit, then reload."""
        async with self:
            self.voice_error = ""
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.voice_error = _NO_SESSION
            return
        tenant_id, brand_id, user_id = ids
        try:
            await asyncio.to_thread(propose_voice, tenant_id, brand_id, user_id)
        except UnknownBrandKit:
            async with self:
                self.voice_error = _NO_KIT_TO_PROPOSE
            return
        except SQLAlchemyError as exc:
            logger.error("voice propose failed: %s", type(exc).__name__)
            async with self:
                self.voice_error = _DB_ERROR
            return
        yield CreativeState.load_voice

    @rx.event(background=True)
    async def approve_voice_version(self, version: int) -> AsyncIterator[None]:
        async with self:
            self.voice_error = ""
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.voice_error = _NO_SESSION
            return
        tenant_id, brand_id, user_id = ids
        try:
            await asyncio.to_thread(approve_voice, tenant_id, brand_id, int(version), user_id)
        except (UnknownVersion, NotProposed):
            async with self:
                self.voice_error = _STALE_PROPOSAL
            yield CreativeState.load_voice
            return
        except SQLAlchemyError as exc:
            logger.error("voice approve failed: %s", type(exc).__name__)
            async with self:
                self.voice_error = _DB_ERROR
            return
        yield CreativeState.load_voice

    # -- /create ------------------------------------------------------------

    @rx.event(background=True)
    async def load_create(self) -> None:
        async with self:
            session_id = self._create_session_id()
            warm_close = False
            if self._reel_editor_load_context:
                auth = await self.get_state(AuthState)
                warm_close = self._consume_editor_close_load(auth.session_tenant_id)
            # ED-04 (Deivid 2026-11-20: «cuando selecciono las fotos la página se
            # recarga»): a step of «Arma tu video»'s own history — choosing or letting go
            # a block (`?bloque=`), a side panel opened or closed («Listo» walks back) —
            # is a `popstate`, and every route change runs this `on_load` again. It must
            # not swap the whole workspace for «Cargando el generador»: that remount was
            # the «recarga» (every picture asked for again)
            warm_editor = not warm_close and self._clip_editor_history_warm()
            # a reload or a reconnect: «Mejorando…» of a run that died gives the button back
            if not warm_editor:
                self._settle_stuck_enhance()
            # A part-sheet Back must keep the row mounted for Radix's return focus.
            # All authentication and data reads below still run for this navigation.
            # RF-10 (m-25119468): «Comparar cuentas» on the reels ideas has its own history
            # step (`?comparar=`); opening, closing or the phone's «atrás» over it is a
            # `popstate` on the page already loaded — the ideas screen stays mounted (its
            # side, filters and list), never swapped for «Cargando el generador»
            warm_ideas = not warm_close and not warm_editor and self._ideas_history_warm()
            self.create_loading = not (warm_close or warm_editor or warm_ideas)
            self.create_error = ""
            if not warm_editor:
                # m-25017273: a photo upload the network cut (or a reload) never reached
                # its handler: the zone must not keep saying «Subiendo…» (a history step
                # of the editor is neither: an upload running keeps going)
                self._end_photo_upload()
                self.upload_error = ""
            # ED-04: a session saved before it may hold its layers the old way
            self._clip_migrate_layers()
            # ED-13: …and ED-10's one text the old way
            self._clip_migrate_texts()
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.create_loading = False
                self.create_error = _NO_SESSION
            return
        tenant_id, brand_id, _ = ids
        async with self:
            content_type = self.brief_content_type
        try:
            verdict = await asyncio.to_thread(brand_readiness, tenant_id, brand_id)
            options = await asyncio.to_thread(route_options_for, tenant_id, brand_id, content_type)
        except SQLAlchemyError as exc:
            logger.error("create load failed: %s", type(exc).__name__)
            async with self:
                self.create_loading = False
                self.create_error = _DB_ERROR
            return
        voice_missing = await self._kit_voice_missing(tenant_id, brand_id)
        try:
            assets = list(await asyncio.to_thread(brand_media, tenant_id, brand_id))
        except Exception as exc:  # the uploads still work: never a reason to block
            logger.warning("brand media unreadable: %s", type(exc).__name__)
            assets = []
        try:
            campaigns = await asyncio.to_thread(brand_campaign_options, tenant_id, brand_id)
        except Exception as exc:  # the piece can still be independent, or a new campaign's
            logger.warning("brand campaigns unreadable: %s", type(exc).__name__)
            campaigns = None
        try:
            cta_phrases: list[str] | None = list(
                await asyncio.to_thread(brand_cta_patterns, tenant_id, brand_id)
            )
        except Exception as exc:  # only a replica's option depends on it: never block
            logger.warning("brand cta phrases unreadable: %s", type(exc).__name__)
            cta_phrases = None
        try:  # ED-13 B: the editor's texts in the brand's typography and colours
            text_look = await asyncio.to_thread(clip_text_look, tenant_id, brand_id)
        except Exception as exc:  # the texts then keep the page's own title typography
            logger.warning("brand text look unreadable: %s", type(exc).__name__)
            text_look = None
        async with self:
            self.readiness = verdict
            # N4 (m-24842973): back on /create (from «Agregar producto») the route the
            # owner had open stays open; only a first visit takes the type's default.
            returning = bool(self.route_options)
            self.route_options = list(options)
            enabled = {opt.key for opt in self.route_options if opt.enabled}
            if not (returning and self.selected_route in enabled):
                self._select_default_route()
            self.kit_voice_missing = voice_missing
            self._set_brand_media(assets)
            if campaigns is not None:
                self._set_gen_campaigns(campaigns)
            # m-24820842: the replica option follows the kit as it is now; a failed read
            # is not «no phrases» — the screen says so, and nothing is sent unseen
            self.brand_cta_unreadable = cta_phrases is None
            if cta_phrases is not None:
                self.brand_cta_phrases = cta_phrases
            if not cta_phrases:
                self.replication_brand_text = False
            if text_look is not None:
                self.clip_brand_font = text_look.font_name
                self.clip_brand_font_path = text_look.font_path
                self.clip_brand_palette = list(text_look.palette)
            self._create_loaded_identity = (str(tenant_id), str(brand_id), session_id)
            self.create_loading = False
            if self.reel_edit_open:
                # A Forward/deep link can open the sheet while this real load is
                # still running. Only its validated, ready context arms the close.
                self._arm_editor_close_load()
        await self._refresh_creations(tenant_id, brand_id)
        # live test 2026-11-03: «Publicaciones» read long ago shows dead thumbnails
        async with self:
            stale = bool(self.piece_items) and self._pieces_stale()
        if stale:
            await CreativeState.load_brand_pieces.fn(self)

    @staticmethod
    async def _kit_voice_missing(tenant_id: UUID, brand_id: UUID) -> bool:
        from .brand_finish import kit_voice_configured

        try:
            return not await asyncio.to_thread(kit_voice_configured, tenant_id, brand_id)
        except Exception as exc:  # a flag, never a reason to block the generator
            logger.warning("brand voice check failed: %s", type(exc).__name__)
            return False

    @rx.event
    def configure_voice(self) -> rx.event.EventSpec:
        """The flag's "Configurar voz": «Tu marca» with «Voz y tono» offered
        (`?seccion=voz`, «Ir a «Voz y tono»») and the way back to the generator."""
        return rx.redirect("/brand/kit?seccion=voz&volver=/create")

    def _select_default_route(self) -> None:
        """Preset the accordion on the content type's default route (§6.4: the first
        submodule open by default), falling back to the first enabled one."""
        try:
            default = ContentType(self.brief_content_type).default_image_route.value
        except ValueError:
            default = "from_upload"
        enabled = {opt.key for opt in self.route_options if opt.enabled}
        if default in enabled:
            self.selected_route = default
        elif enabled:
            self.selected_route = next(opt.key for opt in self.route_options if opt.enabled)

    @rx.event
    def set_objective(self, value: str | list[str]) -> None:
        value = value if isinstance(value, str) else (value[0] if value else "")
        if value in _OBJECTIVES:
            self.brief_objective = value

    @rx.event
    def set_intent(self, value: str | list[str]) -> None:
        value = value if isinstance(value, str) else (value[0] if value else "")
        if value in _INTENTS:
            self.brief_intent = value

    @rx.event(background=True)
    async def set_content_type(self, value: str) -> None:
        """Content type presets the image route (ContentType.default_image_route) and
        re-derives the accordion (GENERATE defensibility depends on the type)."""
        async with self:
            self.brief_content_type = value
        ids = await self._session_ids()
        if ids is None:
            return
        tenant_id, brand_id, _ = ids
        try:
            options = await asyncio.to_thread(route_options_for, tenant_id, brand_id, value)
        except SQLAlchemyError as exc:
            logger.error("route options failed: %s", type(exc).__name__)
            return
        async with self:
            self.route_options = list(options)
            self._select_default_route()

    # -- the content kind and its inputs ------------------------------------------

    @rx.var
    def video_type(self) -> str:
        """Within Clip, which type is chosen; "ad_video" for «Ad» (the template's Reel);
        "" otherwise."""
        if self.gen_category == "ad":
            return "ad_video"
        if self.gen_category != "video":
            return ""
        return self.brief_kind

    @rx.var
    def gen_kind_label(self) -> str:
        """What the piece is called on «¿Todo listo?»: the clip type within Clip — a
        video by parts by that name (UI-6)."""
        if self._reel_plan_open():  # with a reel or without one (m-24921079)
            return reel_parts_vm.PARTS_PIECE_LABEL
        if self.gen_category in ("video", "ad"):
            return VIDEO_TYPE_LABELS.get(self.video_type, "")
        return KIND_LABELS.get(self.brief_kind, "")

    @rx.event
    def toggle_create_options(self) -> None:
        if not self.gen_generating:
            self.create_options_open = not self.create_options_open

    @rx.event
    def choose_category(self, category: str) -> _Events:
        """One option of the panel. Clip opens on its first type unless one of its types
        is already chosen. Another option starts on its first view, with a finished
        piece's result put away (it is in Borradores)."""
        if category not in GEN_CATEGORIES:
            return None
        self.create_options_open = False
        self.gen_mode = "create"
        if category == self.gen_category and (
            category != "video" or self.video_type in VIDEO_TYPES
        ):
            return _with_scroll(None)
        if not self.gen_generating:
            self._back_to_form()
        self.gen_category = category
        self.gen_step = 0
        return _with_scroll(self._set_kind(_CATEGORY_KIND[category]))

    @rx.event
    def choose_video_type(self, video_type: str) -> _Events:
        """Avatar humano · Avatar animado — the first view of Avatar."""
        if video_type not in VIDEO_TYPES:
            return None
        self.gen_mode = "create"
        self.gen_category = "video"
        return self._set_kind(video_type)

    @rx.event
    def open_create_options(self) -> rx.event.EventSpec | None:
        """«Crear una publicación» from the reels ideas (R7, UX re-check 1: a failed run
        waits for Monday — a way to go on): back to the create flow, on the kind already
        chosen, and on a phone the options open in view to pick another."""
        if self.gen_generating:
            return None
        self.gen_mode = "create"
        self.create_options_open = True
        return rx.call_script(
            "if (window.matchMedia('(max-width: 899px)').matches) {"
            " setTimeout(() => document.getElementById('create-kind-options')"
            "?.scrollIntoView({behavior: 'smooth', block: 'center'}), 120); }"
        )

    @rx.event
    def open_discover(self) -> rx.event.EventSpec:
        """The panel's «Descubrir ideas de videos» (ex «Descubrir reels»)."""
        self.create_options_open = False
        self.gen_mode = "discover"
        return _scroll_to_view()

    @rx.event
    def open_variations(self) -> rx.event.EventSpec:
        """The panel's «Variaciones» (m-24803289): ten visual angles of one catalog
        product. Its own state (`VariationsState`) owns the flow; this only puts the
        centre in that mode."""
        self.create_options_open = False
        self.gen_mode = "variations"
        return _scroll_to_view()

    def _forget_ideas_origin(self) -> None:
        """The piece no longer comes from «Hacer uno parecido»: the head goes back to
        Inicio again and no analysis rides with it (UI-1)."""
        self.from_reel_ideas = False
        self._forget_reel_analysis()

    def _forget_reel_analysis(self) -> None:
        """No analysis rides with the piece any more (UI-2): the wait goes away, a poll
        still running stops at its next tick."""
        self._clear_reel_edit()
        self.reel_analysis_id = ""
        self.reel_analysis_status = ""
        # m-24921079: a plan without a reel goes with it (a new piece, another kind…),
        # and a proposal still running for it is dropped
        self.parts_without_reel = False
        self._parts_provenance = None
        # ED-06: a reel's plan laid as blocks goes with its analysis
        self.clip_reel_blocks = False
        self.clip_reel_cut = ""
        self._clip_left_out_reset()
        self.parts_piece += 1
        self._show_reel_wait(reel_wait_vm.IDLE)
        self._reel_poll_token += 1
        self._reel_poll_live = False

    def _show_reel_wait(self, wait: reel_wait_vm.ReelWait) -> None:
        """Store `wait` field by field (caller holds the lock in a background event)."""
        self.reel_wait_phase = wait.phase
        self.reel_wait_stage = wait.stage
        self.reel_wait_value = wait.value
        self.reel_wait_steps = list(wait.steps)
        self.reel_wait_queue_note = wait.queue_note
        self.reel_wait_slow = wait.slow
        self.reel_wait_notice = wait.notice
        self.reel_wait_error_title = wait.error_title
        self.reel_wait_error_body = wait.error_body
        self.reel_wait_pick_other = wait.pick_other
        self.reel_wait_without = wait.without
        self.reel_wait_blocks_next = wait.blocks_next
        self.reel_wait_reason = wait.reason
        self.reel_parts_count = wait.parts
        self.reel_single_part = wait.single_part
        if wait.phase != reel_wait_vm.PHASE_READY:
            self._reel_removed = []
            # no plan outside «ready»: nothing of an earlier reel lingers
            self._set_reel_plan([])

    # -- UI-3 (m-24921077): «Tu video, parte por parte» ------------------------------------

    def _set_reel_plan(self, entries: list[dict[str, Any]]) -> None:
        """Store the plan and everything its list shows, field by field (explicit vars:
        no computed var reads the backend-only plan)."""
        self._reel_plan = [dict(e) for e in entries]
        # «Ver más» stays open only on parts still in the plan (a new plan: none)
        keys = {str(e.get("key")) for e in self._reel_plan}
        self.reel_expanded = [k for k in self.reel_expanded if k in keys]
        if not self._reel_plan and not self.from_reel_ideas:
            # m-24921079: a plan without a reel left with no part is no plan: back to the
            # Clip of today (its strip, and the card to start again)
            self.parts_without_reel = False
            self._parts_provenance = None
        self._refresh_part_rows()
        # a drag lifted before the list changed must not move another unit
        self.reel_drag_from = -1
        self.reel_parts_count = len(self._reel_plan)
        self.reel_plan_empty = parts_start_vm.plan_is_empty(self._reel_plan)
        self.reel_parts_seconds = reel_parts_vm.total_seconds(self._reel_plan)
        self.reel_parts_summary = reel_parts_vm.summary_text(
            self.reel_parts_count, self.reel_parts_seconds
        )
        self._reel_plan_before = []
        self._reel_removed_before = []
        self.reel_undo_text = ""
        self.reel_move_text = ""
        self.reel_parts_notice = ""
        if self.reel_edit_open and not self.reel_edit_new and self.reel_edit_key not in keys:
            self._clear_reel_edit()

    def _refresh_part_rows(self) -> None:
        """The parts list's rows — a new part says «con tu marca» without a product."""
        self.reel_part_rows = reel_parts_vm.part_rows(
            self._reel_plan, has_product=bool(self.selected_product_id)
        )
        self.reel_part_units = reel_parts_vm.part_units(self.reel_part_rows)

    def _reel_plan_open(self) -> bool:
        """The parts list is on screen: a piece from «Hacer uno parecido» whose analysis
        is `ok` and its plan read, or a Clip whose plan was made without a reel
        («Armar mi video por partes», m-24921079)."""
        if self.clip_reel_blocks:
            return False  # ED-06: the reel's plan is on the editor's timeline, not a list
        if self.from_reel_ideas:
            return self.reel_wait_phase == reel_wait_vm.PHASE_READY
        return self.parts_without_reel and self.brief_kind == "clip" and self.reel_parts_count > 0

    # -- UI-4 (m-24921078): a transactional editor of ONE stable part -------------------

    def _parts_images(self) -> list[dict[str, str]]:
        """Parts have no first/last frame slots: ALL the clip's photos are references.
        The chosen product's photos (optional) also prefill a reel that cleared the strip."""
        images = self.clip_images or self.product_previews
        return [{**item, "role": item.get("role") or "product"} for item in images][:9]

    def _part_files(self, keys: list[str], kind: str) -> list[dict[str, str]]:
        known = [
            *self.clip_images,
            *self.clip_videos,
            *self.clip_audios,
            *self.product_previews,
            *self.piece_items,
        ]
        names = {item["key"]: item.get("name") or item.get("label") or "" for item in known}
        label = {"image": "Foto de tu producto", "video": "Tu video", "audio": "Tu audio"}[kind]
        return [{"key": key, "name": names.get(key) or label, "source": "part"} for key in keys]

    @rx.var(cache=False)
    def reel_edit_index(self) -> int:
        if self.reel_edit_new:
            return len(self._reel_plan) + 1
        return next(
            (i for i, e in enumerate(self._reel_plan, 1) if e["key"] == self.reel_edit_key), 0
        )

    @rx.var(cache=False)
    def reel_edit_title(self) -> str:
        total = len(self._reel_plan) + int(self.reel_edit_new) - bool(self._reel_edit_merge_key)
        return f"Parte {self.reel_edit_index} de {total}"

    @rx.var(cache=False)
    def reel_edit_options(self) -> list[dict[str, str]]:
        if not self._reel_edit_draft:
            return []
        return part_editor_vm.options(
            self._reel_edit_draft,
            self.reel_edit_index,
            images=self.reel_edit_images,
            videos=self.reel_edit_videos,
            audios=self.reel_edit_audios,
            durations=self._reel_video_seconds,
            has_product=bool(self.selected_product_id),
        )

    @rx.var(cache=False)
    def reel_edit_tab_mode(self) -> str:
        enabled = [o["mode"] for o in self.reel_edit_options if not o["reason"]]
        return self.reel_edit_mode if self.reel_edit_mode in enabled else next(iter(enabled), "")

    @rx.var(cache=False)
    def reel_edit_save_reason(self) -> str:
        if not self.reel_edit_open:
            return ""
        return part_editor_vm.save_reason(
            self.reel_edit_mode,
            self.reel_edit_text,
            self.reel_edit_options,
            preserved_extend=self._reel_edit_draft.get("plan", {}).get("mode") == "extend",
            has_own_media=bool(self.reel_edit_videos or self.reel_edit_audios),
        )

    @rx.var(cache=False)
    def reel_edit_preview(self) -> dict[str, str]:
        entry = self._reel_edit_draft
        return {
            "source": str(entry.get("source") or ""),
            "start": str(entry.get("start_s") or "0"),
            "end": str(entry.get("end_s") or "0"),
            "seconds": str(entry.get("plan", {}).get("seconds") or 5),
        }

    @rx.var(cache=False)
    def reel_add_reason(self) -> str:
        return self.reel_plan_edit_reason or (
            part_editor_vm.MAX_PARTS_TEXT if len(self._reel_plan) >= 6 else ""
        )

    @rx.var
    def reel_plan_edit_reason(self) -> str:
        return (
            "Ya empezamos a crear este video. "
            "Para cambiar las partes, empieza una publicación nueva."
            if self.is_submitting or self.gen_draft_id
            else ""
        )

    @rx.var(cache=False)
    def reel_missing_description(self) -> bool:
        """«Contar qué pasa en la parte N» on step 5: a part still needs its description
        AND the generation queue is on. Since m-24993023 it also reads the dispatcher
        switch (`parts_queue_on`): with the queue off, describing a part would not unlock
        creating them, so the action hides, as «Volver al paso 2» does."""
        return bool(reel_parts_vm.blocked_parts(self._reel_plan)) and parts_queue_on()

    @rx.var(cache=False)
    def reel_unsupported_parts(self) -> bool:
        """«Cambiar la parte N» on step 5: a part continues the previous one AND the
        generation queue is on. Since m-24993023 it also reads the dispatcher switch
        (`parts_queue_on`): with the queue off the action hides, as «Volver al paso 2»
        does."""
        return bool(reel_parts_vm.unsupported_parts(self._reel_plan)) and parts_queue_on()

    @rx.var(cache=False)
    def reel_describe_label(self) -> str:
        return part_editor_vm.describe_action(reel_parts_vm.blocked_parts(self._reel_plan))

    @rx.var(cache=False)
    def reel_change_label(self) -> str:
        return part_editor_vm.change_action(reel_parts_vm.unsupported_parts(self._reel_plan))

    @rx.var(cache=False)
    def reel_merge_shown(self) -> bool:
        plan = self._reel_edit_draft.get("plan", {})
        return bool(plan.get("analysis_id")) and int(plan.get("seconds") or 0) < 4

    def _begin_reel_edit(self, entry: dict[str, Any], *, new: bool = False) -> None:
        self.media_drawer_open = False  # one drawer at a time: the sheet is one
        self._reel_editor_load_context = ()
        self._reel_edit_epoch += 1
        self._reel_edit_context_epoch += 1
        self._reel_edit_return_id = ""
        self._reel_edit_draft = copy.deepcopy(entry)
        self.reel_edit_key = str(entry["key"])
        self.reel_edit_new = new
        plan = entry["plan"]
        self.reel_edit_mode = str(plan["mode"])
        self.reel_edit_text = str(plan.get("description") or "")
        photos = plan.get("clip_image_keys")
        self.reel_edit_inherit_images = photos is None
        self.reel_edit_images = (
            self._parts_images() if photos is None else self._part_files(photos, "image")
        )
        roles = plan.get("clip_image_roles") or []
        if photos is not None:
            self.reel_edit_images = [
                {**item, "role": roles[i] if i < len(roles) else "product"}
                for i, item in enumerate(self.reel_edit_images)
            ]
        self.reel_edit_videos = self._part_files(plan.get("clip_video_keys") or [], "video")
        self.reel_edit_audios = self._part_files(plan.get("clip_audio_keys") or [], "audio")
        self.reel_edit_error = ""
        self.reel_edit_notice = ""
        self.reel_edit_more = part_editor_vm.more_opens(entry)
        self.reel_merge_reason = "Comprobando si podemos juntarlas…"
        self._reel_edit_merge_key = ""
        self.reel_edit_open = True

    def _open_reel_edit_events(self) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        self.gen_step = 0
        self.generator_view = "form"
        self._arm_editor_close_load()
        return [
            go_to_step(self._CREATE_ROUTE, _PARTS_STEP),
            rx.call_script(f"window.__qPartEditor?.open({self.reel_edit_index});"),
            CreativeState.inspect_part_videos,
            CreativeState.inspect_part_merge,
        ]

    async def _read_part_merge(self) -> tuple[dict[str, Any] | None, str, str, str, int]:
        async with self:
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(auth.session_tenant_id)
            identity = self.reel_edit_key
            epoch = self._reel_edit_epoch
            at = self.reel_edit_index
            following = copy.deepcopy(self._reel_plan[at]) if at < len(self._reel_plan) else None
            current = copy.deepcopy(self._reel_edit_draft)
            if not tenant_id or not current:
                return None, "Tu sesión terminó. Vuelve a entrar.", identity, "", epoch
            current["plan"] = part_editor_vm.updated_plan(
                current["plan"],
                mode=self.reel_edit_mode,
                description=self.reel_edit_text,
                images=self.reel_edit_images,
                inherit_images=self.reel_edit_inherit_images,
                videos=self.reel_edit_videos,
                audios=self.reel_edit_audios,
            )
        try:
            entry, reason = await asyncio.to_thread(
                part_editor_provider.merge_entries, tenant_id, current, following
            )
        except (OSError, SQLAlchemyError, ValueError) as exc:
            logger.warning("part merge read failed (%s)", type(exc).__name__)
            entry, reason = (
                None,
                "No pudimos comprobar estas partes. Haz esta parte nueva o inténtalo otra vez.",
            )
        return entry, reason, identity, str(following["key"]) if following else "", epoch

    @rx.event(background=True)
    async def inspect_part_merge(self) -> None:
        async with self:
            if not self.reel_merge_shown:
                return
        _entry, reason, identity, _next, epoch = await self._read_part_merge()
        async with self:
            if identity == self.reel_edit_key and epoch == self._reel_edit_epoch:
                self.reel_merge_reason = reason

    @rx.event(background=True)
    async def merge_reel_part(self) -> None:
        async with self:
            if not self.reel_merge_shown or self.reel_plan_edit_reason:
                return
        entry, reason, identity, following, epoch = await self._read_part_merge()
        async with self:
            at = self.reel_edit_index
            if (
                identity != self.reel_edit_key
                or epoch != self._reel_edit_epoch
                or self.reel_plan_edit_reason
                or at >= len(self._reel_plan)
                or self._reel_plan[at]["key"] != following
            ):
                return
            if entry is None:
                self.reel_merge_reason = reason
                return
            self._reel_edit_draft = entry
            self._reel_edit_epoch += 1
            self._reel_edit_merge_key = following
            self.reel_edit_text = str(entry["plan"]["description"])
            self.reel_edit_mode = str(entry["plan"]["mode"])
            self.reel_edit_error = ""
            self.reel_edit_notice = part_editor_vm.merged_text(at)

    @rx.event
    def edit_reel_part(self, key: str) -> list | None:
        if (
            not self._reel_plan_open()
            or self.generator_view == "result"
            or self.reel_plan_edit_reason
        ):
            return None
        entry = next((e for e in self._reel_plan if e["key"] == key), None)
        if entry is None:
            return None
        self._begin_reel_edit(entry)
        return self._open_reel_edit_events()

    @rx.event
    def add_reel_part(self) -> list | None:
        if not self._reel_plan_open() or self.generator_view == "result":
            return None
        if self.reel_add_reason:
            self.reel_parts_notice = self.reel_add_reason
            return None
        self._begin_reel_edit(part_editor_vm.new_entry(), new=True)
        return self._open_reel_edit_events()

    @rx.event
    def describe_reel_part(self) -> list | None:
        missing = reel_parts_vm.blocked_parts(self._reel_plan)
        return self.edit_reel_part(str(self._reel_plan[missing[0] - 1]["key"])) if missing else None

    @rx.event
    def change_unsupported_reel_part(self) -> list | None:
        unsupported = reel_parts_vm.unsupported_parts(self._reel_plan)
        return (
            self.edit_reel_part(str(self._reel_plan[unsupported[0] - 1]["key"]))
            if unsupported
            else None
        )

    @rx.event
    def set_reel_edit_text(self, text: str) -> None:
        if self.reel_edit_open:
            self._reel_edit_epoch += 1
            self.reel_edit_text = text
            self.reel_edit_error = ""

    @rx.event
    def set_reel_edit_mode(self, mode: str) -> None:
        if any(o["mode"] == mode and not o["reason"] for o in self.reel_edit_options):
            self._reel_edit_epoch += 1
            self.reel_edit_mode = mode
            self.reel_edit_error = ""

    @rx.event
    def toggle_reel_edit_more(self) -> None:
        self.reel_edit_more = not self.reel_edit_more

    def _create_session_id(self) -> str:
        """A server-injected socket SID changes on a cold load or reconnect."""
        try:
            return str(self.router.session.session_id or "")
        except AttributeError:  # isolated state tests without a request
            return ""

    def _editor_load_context(self, tenant_id: str) -> tuple[str, ...]:
        return (
            str(tenant_id or ""),
            self._brand_id,
            self._create_session_id(),
            self.selected_product_id,
            self.product_source,
            self.gen_category,
            self.brief_kind,
            self.gen_mode,
            str(self.parts_piece),
            self.reel_analysis_id,
            self.gen_draft_id,
            self.brief_content_type,
        )

    def _clip_editor_history_warm(self) -> bool:
        """ED-04: this `load_create` is a step of «Arma tu video»'s own history on the
        page already loaded — the same business, the same socket (a reload or a reconnect
        has another one), the editor on screen and not loading: the workspace stays."""
        identity = self._create_loaded_identity
        return bool(
            len(identity) == 3
            and all(identity)
            and self.create_entered
            and not self.create_loading
            and self.clip_editor_on_screen
            and identity[1:] == (self._brand_id, self._create_session_id())
        )

    def _ideas_history_warm(self) -> bool:
        """RF-10: this `load_create` is a history step of «Ideas para tus reels» on the page
        already loaded — the same business, the same socket, the ideas on screen and not
        loading, and the address still the ideas' (`?modo=ideas`; «Comparar cuentas» keeps
        it on both of its entries): the workspace stays (like `_clip_editor_history_warm`).
        Another `modo` of /create loads as before (review)."""
        identity = self._create_loaded_identity
        try:
            params = self.router.url.query_parameters
        except AttributeError:  # no router outside a request (tests)
            params = {}
        return bool(
            len(identity) == 3
            and all(identity)
            and self.create_entered
            and not self.create_loading
            and self.gen_mode == "discover"
            and create_mode_from_query(params) == IDEAS_MODE
            and identity[1:] == (self._brand_id, self._create_session_id())
        )

    def _arm_editor_close_load(self) -> None:
        identity = self._create_loaded_identity
        self._reel_editor_load_context = ()
        if (
            len(identity) == 3
            and all(identity)
            and self.create_entered
            and not self.create_loading
            and self.create_step_n == _PARTS_STEP
            and identity[1:] == (self._brand_id, self._create_session_id())
        ):
            self._reel_editor_load_context = self._editor_load_context(identity[0])

    def _consume_editor_close_load(self, tenant_id: str) -> bool:
        """Only the armed sheet's canonical close URL may avoid a loading remount."""
        armed = self._reel_editor_load_context
        self._reel_editor_load_context = ()
        # _open_reel_edit_events uses go_to_step('/create', _PARTS_STEP), which drops other
        # query parameters. Only removing its subsequent `parte` entry matches.
        return bool(
            armed
            and self.create_entered
            and not self.create_loading
            and self.create_step_n == _PARTS_STEP
            and self._create_session_id()
            and self.router.url.path.rstrip("/") == self._CREATE_ROUTE
            and dict(self.router.url.query_parameters) == {STEP_PARAM: str(_PARTS_STEP)}
            and armed == self._editor_load_context(tenant_id)
        )

    def _clear_reel_edit(self, *, preserve_history_load: bool = False) -> None:
        if not preserve_history_load:
            self._reel_editor_load_context = ()
        self._reel_edit_epoch += 1
        self._reel_edit_context_epoch += 1
        self._reel_edit_return_id = ""
        self.reel_edit_open = False
        self.reel_edit_key = ""
        self._reel_edit_draft = {}
        self.reel_edit_images = []
        self.reel_edit_videos = []
        self.reel_edit_audios = []
        self.reel_edit_text = ""
        self.reel_edit_error = ""
        self.reel_edit_notice = ""
        self._reel_edit_merge_key = ""

    @rx.event
    def set_reel_edit_open(self, value: bool) -> rx.event.EventSpec | None:
        if value or not self.reel_edit_open:
            return None
        target = (
            part_editor_vm.ADD_ID
            if self.reel_edit_new
            else part_editor_vm.CHANGE_ID + self.reel_edit_key
        )
        self._clear_reel_edit(preserve_history_load=True)
        self._reel_edit_return_id = target
        return rx.call_script(f"window.__qPartEditor?.close({json.dumps(target)});")

    @rx.event
    def restore_reel_edit_focus(self) -> rx.event.EventSpec | None:
        """Radix's close-autofocus event consumes the pre-close stable target once."""
        if self.reel_edit_open:
            return None  # a newer sheet already owns the focus
        target = self._reel_edit_return_id
        self._reel_edit_return_id = ""
        if not target or not self.create_entered or self.create_step_n != _PARTS_STEP:
            return None
        return rx.call_script(f"window.__qPartEditor?.restoreAfterClose({json.dumps(target)});")

    @rx.event
    def save_reel_part(self, form: dict[str, Any] | None = None) -> rx.event.EventSpec | None:
        if not self.reel_edit_open or not self._reel_plan_open():
            return None
        if self.reel_plan_edit_reason:
            self.reel_edit_error = self.reel_plan_edit_reason
            return None
        if form is not None and isinstance(form.get("description"), str):
            self.reel_edit_text = form["description"]
        if self.reel_edit_save_reason:
            # «Guardar» is aria-disabled with its reason shown under it: a click is ignored.
            return None
        if self.reel_edit_new and self.reel_add_reason:
            self.reel_edit_error = self.reel_add_reason
            return None
        key = self.reel_edit_key
        if self._reel_edit_merge_key:
            at = self.reel_edit_index
            if (
                at >= len(self._reel_plan)
                or self._reel_plan[at]["key"] != self._reel_edit_merge_key
            ):
                self.reel_edit_error = (
                    "Cambió el orden de las partes. Cierra la hoja y vuelve a juntarlas."
                )
                return None
        if not self.reel_edit_new and not any(e["key"] == key for e in self._reel_plan):
            self.reel_edit_error = "Esta parte ya no está. Cierra la hoja y elige otra."
            return None
        entry = copy.deepcopy(self._reel_edit_draft)
        entry.setdefault("edit_original_reason", entry.get("reason", ""))
        entry["plan"] = part_editor_vm.updated_plan(
            entry["plan"],
            mode=self.reel_edit_mode,
            description=self.reel_edit_text,
            images=self.reel_edit_images,
            inherit_images=self.reel_edit_inherit_images,
            videos=self.reel_edit_videos,
            audios=self.reel_edit_audios,
        )
        if self.reel_edit_mode != "extend":
            entry["reason"] = "" if self.reel_edit_mode == "edit" else entry.get("reason", "")
        before = copy.deepcopy(self._reel_plan_before)
        removed_before = copy.deepcopy(self._reel_removed_before)
        undo = self.reel_undo_text
        entries = [
            entry if e["key"] == key else e
            for e in self._reel_plan
            if e["key"] != self._reel_edit_merge_key
        ]
        if self.reel_edit_new:
            entries.append(entry)
        self._set_reel_plan(entries)
        # Editing/appending must not destroy UI-3's independent removal history.
        if before:
            before = [
                entry if e["key"] == key else e
                for e in before
                if e["key"] != self._reel_edit_merge_key
            ]
            if self.reel_edit_new:
                before.append(entry)
        self._reel_plan_before, self.reel_undo_text = before, undo
        self._reel_removed_before = removed_before
        self.reel_parts_notice = "Guardaste la parte."
        self._clear_reel_edit(preserve_history_load=True)
        self._reel_edit_return_id = part_editor_vm.CHANGE_ID + key
        return rx.call_script(
            f"window.__qPartEditor?.close({json.dumps(part_editor_vm.CHANGE_ID + key)});"
        )

    @rx.event(background=True)
    async def inspect_part_videos(self) -> None:
        async with self:
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(auth.session_tenant_id)
            identity = self.reel_edit_key
            context_epoch = self._reel_edit_context_epoch
            keys = [
                v["key"] for v in self.reel_edit_videos if v["key"] not in self._reel_video_seconds
            ]
        if tenant_id is None:
            return
        for key in keys:
            try:
                seconds = await asyncio.to_thread(
                    part_editor_provider.video_seconds, tenant_id, key
                )
            except (OSError, SQLAlchemyError, ValueError) as exc:
                logger.warning("part video metadata read failed (%s)", type(exc).__name__)
                seconds = None
            async with self:
                current = await self.get_state(AuthState)
                if (
                    current.session_tenant_id != str(tenant_id)
                    or identity != self.reel_edit_key
                    or context_epoch != self._reel_edit_context_epoch
                ):
                    return
                # Small session cache; cleared along with the piece's media inputs.
                self._reel_video_seconds = {
                    **dict(list(self._reel_video_seconds.items())[-31:]),
                    key: seconds,
                }

    @rx.event
    def remove_part_media(self, kind: str, key: str) -> list | None:
        field = {
            "image": "reel_edit_images",
            "video": "reel_edit_videos",
            "audio": "reel_edit_audios",
        }.get(kind)
        if not self.reel_edit_open or field is None:
            return
        setattr(self, field, [item for item in getattr(self, field) if item["key"] != key])
        self._reel_edit_epoch += 1
        if kind == "image":
            self.reel_edit_inherit_images = False
        self.reel_edit_error = ""
        return [CreativeState.inspect_part_merge] if self.reel_merge_shown else None

    async def _upload_part_media(self, kind: str, files: list[rx.UploadFile]) -> list | None:
        if not self.reel_edit_open:
            return None
        field = {
            "image": "reel_edit_images",
            "video": "reel_edit_videos",
            "audio": "reel_edit_audios",
        }[kind]
        held = getattr(self, field)
        room = (9 if kind == "image" else 3) - len(held)
        if room <= 0:
            self.reel_edit_error = part_editor_vm.media_limit_text(kind)
            return None
        identity = self.reel_edit_key
        saved = await self._save_uploads(files[:room])
        if not self.reel_edit_open or identity != self.reel_edit_key:
            return None
        setattr(
            self,
            field,
            [
                *held,
                *({"key": k, "name": n, "source": "upload", "role": "product"} for k, n in saved),
            ],
        )
        self._reel_edit_epoch += 1
        self.reel_edit_error = self.upload_error or (
            "No caben todos los archivos. Quita uno para agregar otro." if len(files) > room else ""
        )
        if kind == "image":
            self.reel_edit_inherit_images = False
        if kind == "video":
            await self._probe_part_videos([k for k, _ in saved])
        if self.reel_merge_shown:
            self.reel_merge_reason = ""  # an earlier refusal may no longer hold
        # Nothing is chained from an upload (like every other upload handler here): Reflex
        # keeps the upload's response stream open until its whole chain ends, and the
        # owner's next click on the sheet («Quitar») raced that stream. The merge's reason
        # is read again when «Juntar con la siguiente» is pressed.
        return None

    async def _probe_part_videos(self, keys: list[str]) -> None:
        """The length of each new own video, read inside the upload (off the loop) so
        «Tu video, con tu marca» knows at once whether it fits the part."""
        auth = await self.get_state(AuthState)
        tenant_id = tenant_uuid(auth.session_tenant_id)
        if tenant_id is None:
            return
        found: dict[str, float | None] = {}
        for key in keys:
            if key in self._reel_video_seconds:
                continue
            try:
                found[key] = await asyncio.to_thread(
                    part_editor_provider.video_seconds, tenant_id, key
                )
            except (OSError, SQLAlchemyError, ValueError) as exc:
                logger.warning("part video metadata read failed (%s)", type(exc).__name__)
                found[key] = None
        if found:
            # Small session cache; cleared along with the piece's media inputs.
            self._reel_video_seconds = {
                **dict(list(self._reel_video_seconds.items())[-31:]),
                **found,
            }

    @rx.event
    async def handle_part_image_uploads(self, files: list[rx.UploadFile]) -> list | None:
        return await self._upload_part_media("image", files)

    @rx.event
    async def handle_part_video_uploads(self, files: list[rx.UploadFile]) -> list | None:
        return await self._upload_part_media("video", files)

    @rx.event
    async def handle_part_audio_uploads(self, files: list[rx.UploadFile]) -> list | None:
        return await self._upload_part_media("audio", files)

    @rx.var
    def reel_plan_shown(self) -> bool:
        return self._reel_plan_open()

    @rx.var
    def parts_start_shown(self) -> bool:
        """m-24921079: «¿Quieres un video más largo?» under step 1 («Qué mostrar») of a Clip."""
        return parts_start_vm.card_shown(
            self.brief_kind, from_reel=self.from_reel_ideas, has_plan=self._reel_plan_open()
        )

    @rx.var
    def reel_source_href(self) -> str:
        """The original reel's address for «Ver el reel ↗» ("" when not https)."""
        return source_reel_href(self.source_reel)

    @rx.var
    def reel_based_on_text(self) -> str:
        return reel_parts_vm.based_on_text(str(self.source_reel.get("handle") or ""))

    @rx.var(cache=False)
    def reel_usage_lines(self) -> list[str]:
        """«Lo que usa de tu mes»: vistas previas when the parts are created, seconds of
        video when the video is approved (F1 = b) — never money, never a block; nothing
        when no quota is wired. One source: `reel_parts_vm.usage_lines`. Uncached: it
        reads the backend-only plan (a few parts, cheap)."""
        if self.creations_left < 0 or not self._reel_plan:
            return []
        review = self._reel_review() if self._reel_review_open() else None
        return reel_parts_vm.usage_lines(
            self._reel_plan,
            previews=not (review and review.previews_said),
            seconds=not (review and review.seconds_said),
            previews_left=self.previews_left,
            previews_quota=self.previews_quota,
            seconds_left=self.videos_left,
            seconds_quota=self.videos_quota,
            renews=self.creations_renews,
        )

    # -- UI-6 (m-24921081): «Revisa y crea» por partes ------------------------------------

    def _parts_form_problem(self) -> str:
        """What the form still lacks in parts mode: the topic and the campaign — never
        the clip's own checks (a clip that edits the reel asks for a photo) nor its price
        (the parts' month is `reel_parts_vm`'s)."""
        if not self._effective_topic():
            return _TOPIC_REQUIRED
        return self._campaign_problem()

    def _parts_topic(self) -> str:
        """The PARENT's topic (UI-6): the owner's own words, else what the piece is —
        «Reel de {producto}, armado por partes.» — and nothing else. The parent's prompt
        takes `brief.topic` as it is and every part inherits it, so neither the clip's
        «edita el video original» guidance nor the reel's metadata go in (backend,
        2026-11-09); the product travels in `product_ref`. Not client-facing."""
        user = self.brief_topic.strip()
        if user:
            return user
        product = self.brief_product_ref.strip() if self.selected_product_id else ""
        return f"Reel de {product}, armado por partes." if product else "Reel armado por partes."

    def _reel_review(self) -> reel_parts_vm.ReviewActions:
        """Step 5 in parts mode, worked out once per read (a few parts: cheap)."""
        wired = self.creations_left >= 0
        return reel_parts_vm.review_actions(
            self._reel_plan,
            product=self.brief_product_ref if self.selected_product_id else "",
            problem=self._parts_form_problem(),
            previews_left=self.previews_left,
            previews_quota=self.previews_quota if wired else 0,
            seconds_left=self.videos_left,
            seconds_quota=self.videos_quota if wired else 0,
            renews=self.creations_renews,
            # m-24993023: with the generation queue off the parts would never be made
            queue_on=parts_queue_on(),
        )

    def _reel_review_open(self) -> bool:
        """Step 5 of a video by parts is on screen."""
        return self._reel_plan_open() and self._on_summary()

    @rx.var(cache=False)
    def reel_review_text(self) -> str:
        """«Un reel de 18 s en 4 partes, con tu smash doble. Dos conservan el original y
        dos se hacen nuevas.» ("" off step 5 or outside parts mode)."""
        return self._reel_review().summary if self._reel_review_open() else ""

    @rx.var(cache=False)
    def reel_create_all_label(self) -> str:
        return reel_parts_vm.create_all_label(len(self._reel_plan))

    @rx.var(cache=False)
    def reel_try_first_shown(self) -> bool:
        """«Probar solo la parte 1» only with more than one part."""
        return len(self._reel_plan) > 1

    @rx.var(cache=False)
    def reel_create_all_reason(self) -> str:
        """Why «Crear las n partes» is disabled ("" = active) — under the buttons."""
        return self._reel_review().all_reason if self._reel_review_open() else ""

    @rx.var(cache=False)
    def reel_try_first_reason(self) -> str:
        """Why «Probar solo la parte 1» is disabled ("" = active)."""
        return self._reel_review().first_reason if self._reel_review_open() else ""

    @rx.var(cache=False)
    def reel_back_to_parts(self) -> bool:
        """«Volver al paso 2»: the fix is in the parts list."""
        return self._reel_review_open() and self._reel_review().back_to_parts

    @rx.var(cache=False)
    def reel_to_ideas(self) -> bool:
        """«‹ Ideas para tus reels» instead of «Volver al paso 2». Always False since
        UI-4: every blocked part, seen in a reel or not, can be described on «Qué mostrar»
        (`reel_parts_vm.review_actions`)."""
        return self._reel_review_open() and self._reel_review().to_ideas

    @rx.var(cache=False)
    def reel_exhausted(self) -> str:
        """The counter at 0 in parts mode (`ask_more_vm` kind, "" = none): «Pedir más a
        Qualify» goes under the reason that says so, beside the parts' actions."""
        return self._reel_review().exhausted if self._reel_review_open() else ""

    async def _create_reel_parts(self, scope: str) -> AsyncIterator[rx.event.EventSpec]:
        """Both actions of step 5 (UI-6): create the video's PARENT with its plan and
        what the owner asked (`all` / `first`); the creative worker creates the parts
        once its text passes. All or nothing — nothing is sent while the button is
        disabled, and the provider reads the vistas previas again just before. Then the
        result shows, as after Crear (`submit_generator_form`)."""
        async with self:
            if self.is_submitting or self.gen_generating or not self._reel_review_open():
                return
            review = self._reel_review()
            if review.first_reason if scope == "first" else review.all_reason:
                return  # the button is aria-disabled; its reason is on screen
            self.is_submitting = True  # a second tap stops at the guard above
            self.create_error = ""
            self.carried_text_kind = ""
            self._flush_phrase_drafts()
            form = {**self._generator_form(), "topic": self._parts_topic()}
            plans = reel_parts_vm.plans(self._reel_plan)
            removed_plans = reel_parts_vm.plans(self._reel_removed)
            # m-24921079: who proposed a plan without a reel (provenance on the parent)
            provenance = self._parts_provenance
            campaign = (self.gen_campaign, self.gen_campaign_new_name, self.gen_campaign_new_color)
        # ask once for the browser's notifications, as Crear does
        yield rx.call_script(_ASK_NOTIFICATIONS_JS)
        try:
            draft_id = await self._create_draft(
                form,
                keep_submitting=True,
                submit=submit_parts_brief,
                submit_options={
                    "parts": plans,
                    "scope": scope,
                    "provenance": provenance,
                    "removed_parts": removed_plans,
                },
            )
        except Exception as exc:  # noqa: BLE001 — never raw text on screen
            logger.error("parts parent failed: %s", type(exc).__name__)
            # the parts module's own refusals carry owner-facing Spanish in `.text`;
            # anything else says the generic line
            said = getattr(exc, "text", "") if isinstance(exc, _PARTS_REFUSALS) else ""
            async with self:
                self.is_submitting = False
                self.create_error = (
                    said.strip()
                    if isinstance(said, str) and said.strip()
                    else reel_parts_vm.PARTS_UNAVAILABLE_TEXT
                )
            return
        if draft_id is None:
            return
        try:
            campaign_notice = await self._assign_gen_campaign(draft_id, campaign)
            if campaign_notice is not None:
                yield campaign_notice
            async with self:
                self.generator_view = "result"
                self.gen_draft_id = str(draft_id)
                self.gen_price_note = ""
                self.gen_price_ok = False
                self._price_pending = {}
                self.gen_draft = None
                self.gen_variant = 0
                self.gen_slide = 0
                self.gen_timed_out = False
        finally:
            async with self:
                self.is_submitting = False
        yield CreativeState.poll_generator
        yield settle_step()

    @rx.event(background=True)
    async def create_all_reel_parts(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Crear las n partes» (UI-6): one vista previa per part, all or nothing."""
        async for event in self._create_reel_parts("all"):
            yield event

    @rx.event(background=True)
    async def try_first_reel_part(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Probar solo la parte 1» (UI-6): one vista previa; the rest are created later."""
        async for event in self._create_reel_parts("first"):
            yield event

    @rx.event
    def remove_reel_part(self, key: str) -> rx.event.EventSpec | None:
        """«Quitar»: no confirmation; «Quitaste la parte n. Deshacer» right above the
        list (N3), and the keyboard on «Deshacer» (the row it was on is gone)."""
        if not self._reel_plan_open() or self.reel_plan_edit_reason:
            return None
        if not any(e["key"] == key for e in self._reel_plan):
            return None
        if len(self._reel_removed) >= part_editor_vm.MAX_REMOVED:
            # the parent refuses a longer removal history (`too_many`): say it here
            self.reel_parts_notice = part_editor_vm.MAX_REMOVED_TEXT
            return None
        before = [dict(e) for e in self._reel_plan]
        removed_before = copy.deepcopy(self._reel_removed)
        entries, at = reel_parts_vm.remove_part(before, key)
        if at == 0:
            return None
        self._set_reel_plan(entries)
        self._reel_plan_before = before
        self._reel_removed_before = removed_before
        removed = next(e for e in before if e["key"] == key)
        self._reel_removed = [*removed_before, copy.deepcopy(removed)]
        self.reel_undo_text = reel_parts_vm.removed_text(at)
        return _focus_by_id(REEL_PART_UNDO_ID)

    @rx.event
    def toggle_reel_part_text(self, key: str) -> None:
        """«Ver más» / «Ver menos» under a part's description (by its `key`); a key
        that is not a part of the plan is ignored."""
        if key not in {str(e.get("key")) for e in self._reel_plan}:
            return
        if key in self.reel_expanded:
            self.reel_expanded = [k for k in self.reel_expanded if k != key]
        else:
            self.reel_expanded = [*self.reel_expanded, key]

    @rx.event
    def undo_reel_part(self) -> None:
        """«Deshacer»: the plan as it was before the last «Quitar» — the part back in
        its place, in the order it had."""
        if not self._reel_plan_open() or not self._reel_plan_before or self.reel_plan_edit_reason:
            return
        if len(self._reel_plan_before) > part_editor_vm.MAX_PARTS:
            self.reel_parts_notice = part_editor_vm.MAX_PARTS_TEXT
            return
        removed = copy.deepcopy(self._reel_removed_before)
        self._set_reel_plan(self._reel_plan_before)
        self._reel_removed = removed

    def _moved(self, entries: list[dict[str, Any]], before: int, after: int) -> bool:
        """Store a move (never a re-plan, never a model call): the live line says it; a
        move ends the «Deshacer» of an earlier «Quitar» (its snapshot would undo the move
        too)."""
        if before == 0:
            return False
        self._set_reel_plan(entries)
        self.reel_move_text = reel_parts_vm.moved_text(before, after)
        return True

    @rx.event
    def move_reel_part_up(self, key: str) -> rx.event.EventSpec | None:
        """← on a focused card (round 15: no arrows on screen; the keyboard script
        presses a hidden button): the part, and what is stuck to it, one place up."""
        if not self._reel_plan_open() or self.reel_plan_edit_reason:
            return None
        if not self._moved(*reel_parts_vm.move_part(self._reel_plan, key, -1)):
            return None
        return _focus_by_id(f"{REEL_PART_CARD_ID}-{key}")

    @rx.event
    def move_reel_part_down(self, key: str) -> rx.event.EventSpec | None:
        """→ on a focused card: the part, and what is stuck to it, one place down."""
        if not self._reel_plan_open() or self.reel_plan_edit_reason:
            return None
        if not self._moved(*reel_parts_vm.move_part(self._reel_plan, key, 1)):
            return None
        return _focus_by_id(f"{REEL_PART_CARD_ID}-{key}")

    def _unit_index(self, unit: object) -> int:
        """A unit index sent by the browser (the row's `unit`, a string), checked against
        the plan now on screen (-1 when it is not a whole number or names no unit)."""
        try:
            index = int(unit)  # type: ignore[call-overload]
        except (TypeError, ValueError):
            return -1
        return index if 0 <= index < reel_parts_vm.unit_count(self._reel_plan) else -1

    @rx.event
    def start_reel_part_drag(self, unit: str) -> None:
        """A part lifted in «Orden del clip» (`assets/slide-drag.js`): which unit moves."""
        self.reel_drag_from = (
            self._unit_index(unit)
            if self._reel_plan_open() and not self.reel_plan_edit_reason
            else -1
        )

    @rx.event
    def drop_reel_part(self, unit: str) -> None:
        """Dropped on another part: its unit takes that place, `extend` parts with it."""
        start, self.reel_drag_from = self.reel_drag_from, -1
        target = self._unit_index(unit)
        if not self._reel_plan_open() or self.reel_plan_edit_reason or start < 0 or target < 0:
            return
        self._moved(*reel_parts_vm.move_unit(self._reel_plan, start, target))

    @rx.var
    def reel_wait_shown(self) -> bool:
        """Step 2 shows the wait (or its outcome) only for a piece from «Hacer uno
        parecido» with an analysis in play; a normal Clip is untouched."""
        return self.from_reel_ideas and self.reel_wait_phase != reel_wait_vm.PHASE_IDLE

    @rx.var
    def reel_wait_takes_step(self) -> bool:
        """While the reel is being looked at, and when it could not be, «Qué mostrar» shows
        only the wait (or the error) card (`docs/ux-video-por-planos.md` §3a; Deivid,
        2026-11-07); once `ok` or after «Armar sin el reel», «Qué mostrar» is the usual one.
        Explicit fields only (no `getattr`), so it recomputes with them."""
        return self.from_reel_ideas and self.reel_wait_phase in (
            reel_wait_vm.PHASE_WAITING,
            reel_wait_vm.PHASE_PLANNING,
            reel_wait_vm.PHASE_ERROR,
        )

    @rx.var
    def reel_wait_pending(self) -> bool:
        """Still something to poll for (queued, running, or the plan being counted)."""
        return self.reel_wait_shown and self.reel_wait_phase in (
            reel_wait_vm.PHASE_WAITING,
            reel_wait_vm.PHASE_PLANNING,
        )

    def _reel_wait_holds_next(self) -> bool:
        """«Siguiente» and the step bar forward wait for the analysis (UI-2)."""
        return self.from_reel_ideas and self.reel_wait_blocks_next

    def _on_reel_wait_step(self) -> bool:
        """The owner is on «Qué mostrar» (step 1) of the create flow, where the wait lives."""
        return (
            self.gen_mode == "create"
            and self.generator_view == "form"
            and self._gen_steps()[self._view_index()][0] == "show"
        )

    @rx.event
    def reel_go_without(self) -> None:
        """«Armar sin el reel»: stop waiting and forget the analysis; the piece (and the
        head's «‹ Ideas para tus reels») stays, and «Siguiente» goes on. The Clip goes on
        as UI-1 left it — UI-5 gives the real «sin reel» flow later."""
        if not self.from_reel_ideas:
            return
        self._forget_reel_analysis()

    @rx.event
    def leave_reel_wait(self) -> None:
        """The wait unmounted (another step, another page): the poll stops at its next
        tick; mounting the wait again starts a new one."""
        self._reel_poll_token += 1
        self._reel_poll_live = False
        self.reel_poll_live = False

    def _reel_poll_running(self) -> bool:
        """A loop of THIS server process is polling and ticked lately (a mark left by a
        process that restarted, or by a loop that died, does not count)."""
        return (
            self._reel_poll_live
            and self._reel_poll_owner == _PROCESS_ID
            and time.time() - self._reel_poll_beat < _REEL_POLL_STALE_SECONDS
        )

    def _resume_reel_wait(self) -> list[rx.event.EventSpec]:
        """The poll to (re)start when the wait is pending and no loop runs: from the
        page's load, a reconnect's heartbeat or the wait mounting. The view offers
        «Armar sin el reel» meanwhile (`reel_poll_live` False)."""
        if not self.reel_wait_pending or not self._on_reel_wait_step() or self._reel_poll_running():
            return []
        self.reel_poll_live = False
        return [CreativeState.poll_reel_analysis]

    @rx.event
    def reel_wait_heartbeat(self) -> list[rx.event.EventSpec]:
        """The mounted wait is still on screen (every `REEL_WAIT_HEARTBEAT_MS`): keeps the
        poll alive, and restarts it after a reconnect that did not remount the view (a
        server restart keeps the state but not the loop)."""
        self._reel_seen_at = time.time()
        return self._resume_reel_wait()

    @rx.event(background=True)
    async def poll_reel_analysis(self) -> None:
        """Step 2's wait (UI-2): `get_analysis_status` every 3 s until the analysis is
        `ok` (then its plan is counted: «Encontramos {n} partes») or will not come. The
        business is sealed from the session at the start and checked on every tick; the
        id is the server-held `reel_analysis_id`, never an argument nor the address.
        Stops when the business, the id or the step changes, on a terminal state, when
        the wait unmounts, or past `_REEL_POLL_BUDGET_SECONDS`. One loop at a time."""
        async with self:
            if self._reel_poll_running() or not self.reel_wait_pending:
                return
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(auth.session_tenant_id)
            raw_id = self.reel_analysis_id
            try:
                analysis_id = UUID(raw_id) if raw_id else None
            except ValueError:
                analysis_id = None
            if tenant_id is None:
                return
            if analysis_id is None:
                # an `ok`/queued outcome without a readable id: nothing to wait for
                self._show_reel_wait(reel_wait_vm.failed_error())
                return
            self._reel_poll_token += 1
            token = self._reel_poll_token
            self._reel_poll_live = True
            self.reel_poll_live = True
            self._reel_poll_owner = _PROCESS_ID
            self._reel_poll_beat = self._reel_seen_at = time.time()
            products = (self.brief_product_ref,)
            # ED-06: with `QUALIFY_CLIP_AI_PARTS` on, the plan comes as the editor's blocks
            blocks = self._clip_reel_blocks_due()
        started = time.monotonic()

        async def still_mine() -> bool:
            # caller holds the lock
            auth = await self.get_state(AuthState)
            return (
                self._reel_poll_token == token
                # the session's tenant on the right (`test_auth_state`'s write guard)
                and str(tenant_id) == auth.session_tenant_id
                and self.reel_analysis_id == str(analysis_id)
                and self.from_reel_ideas
                and self._on_reel_wait_step()
                # the tab is gone (closed, offline): nothing on screen asks any more
                and time.time() - self._reel_seen_at < _REEL_CLIENT_GONE_SECONDS
            )

        failures = 0
        try:
            while True:
                read = await _read_reel_wait(tenant_id, analysis_id, products, blocks=blocks)
                wait, entries, laid = read if read is not None else (None, [], [])
                if wait is None:
                    failures += 1
                    if failures >= _REEL_POLL_MAX_FAILURES:
                        wait = reel_wait_vm.failed_error()
                else:
                    failures = 0
                async with self:
                    if not await still_mine():
                        return
                    self._reel_poll_beat = time.time()
                    if wait is not None:  # a failed read keeps what was shown
                        due = self._clip_reel_blocks_due()
                        step_key = self._gen_steps()[self._view_index()][0]
                        self._show_reel_wait(wait)
                        if wait.phase == reel_wait_vm.PHASE_READY:
                            # ED-06: the editor with its blocks laid; else (off, or a
                            # plan that does not fit) UI-3's list, as today
                            if not (due and self._clip_lay_reel_blocks(laid)):
                                self._set_reel_plan(entries)
                                if due:
                                    self._reel_blocks_fell_back(step_key)
                        if wait.terminal:
                            return
                if time.monotonic() - started > _REEL_POLL_BUDGET_SECONDS:
                    return
                await asyncio.sleep(_REEL_POLL_SECONDS)
                async with self:
                    if not await still_mine():
                        return  # nothing read for a session that moved on
        finally:
            async with self:
                if self._reel_poll_token == token:
                    self._reel_poll_live = False
                    self.reel_poll_live = False

    @rx.var
    def create_back_label(self) -> str:
        """Where the create flow's «‹» leads (UI-1, `docs/ux-video-por-planos.md` §3a, N7):
        back to «Ideas para tus reels» for a piece opened from there, else Inicio."""
        return IDEAS_BACK_LABEL if self.from_reel_ideas else "Inicio"

    @rx.event
    def exit_create(self) -> rx.event.EventSpec | rx.event.EventHandler:
        """The head's «‹»: a piece opened from «Ideas para tus reels» goes back to the ideas
        (the piece stays as it was, like «Atrás»); any other is «Seguir después»."""
        if not self.from_reel_ideas:
            return CreativeState.save_for_later
        self._flush_phrase_drafts()
        self._forget_ideas_origin()
        self.gen_mode = "discover"
        self.create_options_open = False
        return rx.redirect(IDEAS_RETURN_PATH)

    def _apply_reel_reference(
        self,
        card: dict[str, str],
        imported: dict[str, str],
        analysis_id: str = "",
        analysis_status: str = "",
    ) -> None:
        """Open a fresh Clip while keeping the selected product and its key facts. From
        «Hacer uno parecido» (UI-1) the piece remembers it came from the ideas and which
        shared analysis it asked for; UI-2 also keeps what the request answered
        (`analysis_status`, even without an id) for «Qué mostrar»'s wait."""
        self._clear_reel_edit()
        self._back_to_form()
        self.gen_category = "clip"
        self.gen_mode = "create"
        self.create_options_open = False
        self.clip_images = []
        self.clip_videos = [{"key": imported["key"], "name": imported["name"], "source": "reel"}]
        self.clip_audios = []
        self._clear_clip_notes()
        self.clip_sequence = []
        self.clip_ai_parts = []  # ED-07: a reel's replica has no AI part of its own
        self.clip_refs = []  # m-25142725: …nor references for one
        self._clip_ref_spans = {}
        self._clip_refs_new_video()
        self.clip_reel_blocks = False  # ED-06: its plan comes as blocks once it is read
        self.clip_reel_cut = ""
        self._clip_left_out_reset()
        self.clip_first_frame_key = self.clip_first_frame_name = ""
        self.clip_last_frame_key = self.clip_last_frame_name = ""
        # m-25026509: a fresh clip — the last piece's answer never rides on
        self._forget_audience()
        self._set_kind("clip")
        self._sync_clip_frames()
        # m-24820836: the copiar guidance is a BACKGROUND layer merged under the
        # operator's own context at submit, never an overwrite of ``brief_topic``.
        # ``brief_topic`` is left untouched so the operator's Brand Kit context
        # (colours, typography, texts) stays as the foreground.
        self.replication_context = replication_context(card, self.brief_product_ref)
        # m-24820837: the structured origin, kept alongside the text guidance.
        self.source_reel = source_reel_provenance(card)
        self.from_reel_ideas = True
        self._reel_poll_token += 1  # a poll of an earlier replica stops at its next tick
        self._reel_poll_live = False
        self.reel_analysis_id = analysis_id
        self.reel_analysis_status = analysis_status
        self._show_reel_wait(reel_wait_vm.from_request(analysis_status))
        # m-24820842: every replica starts without the brand's phrases; the owner opts in
        self.replication_brand_text = False
        self.brief_format = "reels_9_16"
        self.clip_duration = "5"
        self.clip_audio = True
        self.clip_subtitles = False
        if not self.brand_logo_key:
            self.brand_logo_key = next(
                (asset["key"] for asset in self.brand_media_items if asset.get("kind") == "logo"),
                "",
            )
        self.own_script_on = False
        self.own_script = ""
        self.gen_direction = DIR_NEXT
        self._reset_gen_campaign()

    # -- a stock video as the product: where it fits (§ request 2026-10-16) -------------

    # -- the clip (§ request 2026-10-14) ----------------------------------------------

    @rx.var
    def product_photo_keys(self) -> list[str]:
        """The catalog product's photos — what a clip can take as a frame or reference."""
        return list(self._selected_product_photo_keys)

    # -- the media pickers (§ request 2026-10-14) ----------------------------------------
    # «en todas partes se pueda ver y seleccionar lo que venga del catálogo, importarlo
    # a mano y/o desde las piezas ya creadas»: each slot that takes a file has the same
    # three tabs. Uploads keep their own handlers; the catalog and the pieces go
    # through `pick_media`, which only places a key the session itself listed.

    @rx.var
    def product_video_keys(self) -> list[str]:
        return list(self._selected_product_video_keys)

    @rx.var
    def product_chip_key(self) -> str:
        """The picture beside the product's name: its photo."""
        return self.selected_product_photo_key

    def _product_row_items(self) -> list[dict[str, str]]:
        """The side panel's «Producto» bubbles (Deivid 2026-11-13, round 9): EVERY
        reference the piece holds — the product's photos, inspiration, videos, audios,
        uploads, the Galería, pieces — each {key, kind}. A Clip: its references (the
        product's photos among them); another kind: its product photos (the catalog's
        still ticked and its own), its background and its reference video. With nothing
        held yet, the chosen product's photos."""
        items: list[dict[str, str]] = []

        def add(key: str, kind: str) -> None:
            if key and not any(i["key"] == key for i in items):
                items.append({"key": key, "kind": kind})

        if self.brief_kind == "clip":
            for image in self.clip_images:
                add(image.get("key", ""), "image")
            for video in self.clip_videos:
                add(video.get("key", ""), "video")
            for audio in self.clip_audios:
                add(audio.get("key", ""), "audio")
        else:
            for photo in self.product_previews:
                add(photo.get("key", ""), "image")
            add(self.media_background_key, "image")
            add(self.reference_video_key, "video")
            if self.brief_kind == "carousel":
                for row in self._carousel_plan():
                    add(row["photo"], "image")
                    add(row["guide"], "image")
                    add(row["motion"], "video")
        if not items and self.selected_product_id:
            add(self.selected_product_photo_key, "image")
            for key in self._selected_product_photo_keys:
                add(key, "image")
        return items

    @rx.var
    def product_row_thumbs(self) -> list[dict[str, str]]:
        """Up to 4 bubbles; with more, 3 and «+N»."""
        items = self._product_row_items()
        return items[:3] if len(items) > 4 else items

    @rx.var
    def product_row_more(self) -> int:
        items = self._product_row_items()
        return len(items) - 3 if len(items) > 4 else 0

    @rx.var
    def product_row_more_narrow(self) -> int:
        """A narrow row shows 2 bubbles (Deivid, round 13: «mínimo 2 + la burbuja con el
        número»): «+N» counts everything else."""
        total = len(self._product_row_items())
        return total - 2 if total > 2 else 0

    @rx.var
    def product_row_total_label(self) -> str:
        """The bubbles' group, read: «7 referencias elegidas»."""
        total = len(self._product_row_items())
        return "1 referencia elegida" if total == 1 else f"{total} referencias elegidas"

    @rx.var
    def product_row_more_narrow_label(self) -> str:
        more = self.product_row_more_narrow
        return "y 1 referencia más" if more == 1 else f"y {more} referencias más"

    @rx.var
    def product_row_more_label(self) -> str:
        """What «+N» says to a screen reader: «y 5 referencias más»."""
        more = self.product_row_more
        return "y 1 referencia más" if more == 1 else f"y {more} referencias más"

    @rx.var
    def piece_images(self) -> list[dict[str, str]]:
        return [item for item in self.piece_items if item.get("media_type") == "image"]

    @rx.var
    def piece_videos(self) -> list[dict[str, str]]:
        return [item for item in self.piece_items if item.get("media_type") == "video"]

    def _piece_files(self, piece: str) -> list[dict[str, str]]:
        """A publication's files in its own order (`brand_pieces`' `position`); a row
        read before rows carried their piece is a piece of its own."""
        files = [i for i in self.piece_items if (i.get("piece") or i.get("key")) == piece]
        return sorted(files, key=lambda i: int(i.get("position") or 0))

    @rx.var
    def clip_piece_tiles(self) -> list[dict[str, str]]:
        """The Clip's «Publicaciones», ONE tile per publication (ED-10, Deivid 2026-11-17:
        «cuando selecciona una galería solo trae una imagen, no todo su contenido»): a
        gallery shows its cover and how many files it has (`count`, "" for a single
        file); `held` is "1" while any file of it is among the Clip's media (a carousel
        the limit cut short is chosen too: a tap takes it out)."""
        held = {item["key"] for item in (*self.clip_images, *self.clip_videos)}
        order: list[str] = []
        files: dict[str, list[dict[str, str]]] = {}
        for item in self.piece_items:
            if item.get("media_type") not in ("image", "video"):
                continue
            piece = item.get("piece") or item.get("key", "")
            if piece not in files:
                order.append(piece)
                files[piece] = []
            files[piece].append(item)
        tiles: list[dict[str, str]] = []
        for piece in order:
            rows = sorted(files[piece], key=lambda i: int(i.get("position") or 0))
            cover = rows[0]
            view = cover.get("view", "") or next((r["view"] for r in rows if r.get("view")), "")
            tiles.append(
                {
                    "piece": piece,
                    "key": cover.get("key", ""),
                    "media_type": cover.get("media_type", "image"),
                    "kind": cover.get("kind", "") or "image",
                    "label": cover.get("label", ""),
                    "view": view,
                    "count": str(len(rows)) if len(rows) > 1 else "",
                    "held": "1" if any(r.get("key") in held for r in rows) else "",
                }
            )
        return tiles

    @rx.event
    def pick_clip_piece(self, piece: str) -> None:
        """A publication of the Clip's «Publicaciones», whole (ED-10): every file of a
        carousel goes into the Clip's media in its carousel order, within the limits
        (what did not fit is said); tapped again with all of it in — or with part of it
        in and no room for the rest (the limit stopped it) — what is in leaves.
        A publication of one file is a tap on that file, as before."""
        rows = self._piece_files(str(piece))
        if not rows:
            return
        slot = {"image": "clip_images", "video": "clip_videos"}

        def held() -> set[str]:
            return {item["key"] for item in (*self.clip_images, *self.clip_videos)}

        self._clip_cap_begin()

        def has_room(target: str) -> bool:
            # ED-12: with «Arma tu video» on, the timeline's 8 blocks are a limit too
            if self.clip_editor_shown and clip_editor_vm.timeline_full(self._clip_tl_media()):
                return False
            if target == "clip_images":
                return self.clip_image_room > 0
            return len(self.clip_videos) < CLIP_MAX_VIDEOS

        self.gallery_pick_note = ""
        inside = [r for r in rows if r.get("key") in held()]
        missing = [r for r in rows if r.get("key") not in held()]
        fits = any(has_room(slot[r["media_type"]]) for r in missing if r.get("media_type") in slot)
        if inside and not fits:
            for row in inside:
                self._pick(slot[row.get("media_type", "image")], "pieces", row["key"])
            return
        added, images_full, videos_full = 0, False, False
        for row in rows:
            target = slot.get(row.get("media_type", ""))
            if target is None:
                continue
            if row["key"] not in held():
                self._pick(target, "pieces", row["key"])
            if row["key"] in held():
                added += 1
            elif target == "clip_images":
                images_full = True
            else:
                videos_full = True
        if self._clip_cap_out:
            # ED-12: the timeline's 8 blocks stopped it — said in the drawer as on the line
            self.gallery_pick_note = self._clip_cap_note()
        elif len(rows) > 1:  # one file says nothing more than it did before
            self.gallery_pick_note = clip_gallery_vm.gallery_partial_text(
                added, len(rows), images_full=images_full, videos_full=videos_full
            )

    @rx.var
    def piece_views(self) -> dict[str, str]:
        """A piece's file → its `/r2media` thumbnail: a piece lives in R2, not in the
        upload store, so this is how a slot shows one it took."""
        views = {item["key"]: item.get("view", "") for item in self.piece_items}
        # an imported stock file lives in R2 too (plan-integracion-stock R2)
        return {**self.stock_views, **views}

    @rx.var
    def picker_tab_view(self) -> dict[str, str]:
        """Each slot's open tab: the one picked, else its first — «Tus productos», or
        «Tu Galería» where the catalog holds no file for it (a background, a motion
        reference)."""
        tabs: dict[str, str] = {}
        for target in _PICKER_TARGETS:
            chosen = self.picker_tabs.get(target, "")
            if chosen == "pinterest" and target not in PINTEREST_IMAGE_TARGETS:
                chosen = ""
            if chosen == "inspiration" and not self._inspiration_allowed(target):
                chosen = ""  # only where the licence lets stock go
            if chosen == "catalog" and target in _NO_CATALOG_TARGETS:
                chosen = ""
            default = "gallery" if target in _NO_CATALOG_TARGETS else "catalog"
            tabs[target] = chosen if chosen in _PICKER_TABS else default
        return tabs

    @rx.var
    def picker_selected(self) -> dict[str, list[str]]:
        """What each slot holds now — the tiles of its tabs show it ticked."""
        slides = self.carousel_slides
        index = max(0, min(self.carousel_selected, len(slides) - 1))
        current = slides[index] if slides else {}
        # a slide holds a photo, or an inspiration video (a stock slide's `key`)
        slide = current.get("photo_key", "") or (
            current.get("key", "") if current.get("source") == "stock" else ""
        )
        catalog = [k for k in self._selected_product_photo_keys if k not in self.catalog_off]
        return {
            "products": [*self.media_product_keys, *catalog],
            "reference": [self.reference_video_key],
            "clip_images": [item["key"] for item in self.clip_images],
            "clip_videos": [item["key"] for item in self.clip_videos],
            "part_images": [item["key"] for item in self.reel_edit_images],
            "part_videos": [item["key"] for item in self.reel_edit_videos],
            "slide": [slide],
            "background": [self.media_background_key],
            "slide_reference": [current.get("ref_key", "")],
            "slide_media": [current.get("photo_key", ""), current.get("ref_key", "")],
            "slide_style": [current.get("guide_key", "")],
            "avatar_refs": [*(i["key"] for i in self.ref_items), self.reference_video_key],
            # m-25143472: what «Mostrar a la IA» has chosen, by kind
            "ref_photo": [p["key"] for p in self.clip_ref_pending if p.get("kind") == "photo"],
            "ref_video": [p["key"] for p in self.clip_ref_pending if p.get("kind") == "video"],
        }

    @rx.var
    def inspiration_held_hits(self) -> dict[str, list[str]]:
        """Each picker's «Inspiración» hits its slot holds now (`media|hit id`): their
        tiles are marked, as «Tus productos» and «Tu Galería» mark theirs. A mixed picker
        looks in the slot of each kind (`_MIXED_SLOTS`)."""
        selected = self.picker_selected
        out: dict[str, list[str]] = {}
        for target, (kind, _several) in _PICKER_TARGETS.items():
            medias = ("image", "video") if kind == "mixed" else (kind,)
            held: list[str] = []
            for media in medias:
                slot = _MIXED_SLOTS.get(target, {}).get(media, target)
                keys = set(selected.get(slot, [])) - {""}
                prefix = f"{media}|"
                held += [
                    ref
                    for ref, key in self.inspiration_hit_keys.items()
                    if ref.startswith(prefix) and key in keys
                ]
            out[target] = held
        return out

    @rx.var
    def product_previews(self) -> list[dict[str, str]]:
        """The product photos the piece uses, as pictures: its own (uploaded or from a
        piece) and the catalog product's still ticked."""
        own = [
            {"key": key, "name": name, "source": "own"}
            for key, name in zip(self.media_product_keys, self.media_product_names, strict=False)
        ]
        catalog = [
            {"key": key, "name": _CATALOG_PHOTO, "source": "catalog"}
            for key in self._selected_product_photo_keys
            if key not in self.catalog_off and key not in self.media_product_keys
        ]
        return [*own, *catalog]

    @rx.event
    def remove_product_preview(self, key: str) -> None:
        """✕ on a product picture: one of the piece's own goes; a catalog one is
        unticked (it stays in the catalog tab)."""
        if key in self.media_product_keys:
            self._drop_product(key)
        elif key in self._selected_product_photo_keys and key not in self.catalog_off:
            self.catalog_off = [*self.catalog_off, key]

    @rx.event
    def set_picker_tab(self, target: str, tab: str) -> list | rx.event.EventSpec | None:
        if target not in _PICKER_TARGETS or tab not in _PICKER_TABS:
            return None
        if tab == "pinterest" and target not in PINTEREST_IMAGE_TARGETS:
            return None
        if target in _NO_CATALOG_TARGETS and tab == "catalog":
            return None
        if tab == "inspiration" and not self._inspiration_allowed(target):
            return None
        self._pinterest_context_epoch += 1
        self.picker_tabs = {**self.picker_tabs, target: tab}
        self._stop_playing()
        if tab == "pinterest":
            from .pinterest_state import PinterestState

            return PinterestState.open_picker(target)
        return self._tab_loads(tab)

    @rx.event
    def open_pinterest(self, target: str) -> rx.event.EventSpec | None:
        """«Buscar en Pinterest», inside «Inspiración» (m-24985141: no tab of its own)."""
        if target not in PINTEREST_IMAGE_TARGETS:
            return None
        self._pinterest_context_epoch += 1
        from .pinterest_state import PinterestState  # noqa: PLC0415

        return PinterestState.open_picker(target)

    def _tab_loads(self, tab: str) -> list | rx.event.EventSpec | None:
        """What a source tab reads the first time it shows."""
        if tab == "inspiration":
            return self._inspiration_searches() or None
        if (
            tab == "pieces"
            and (not self.piece_items or self._pieces_stale())
            and not self.pieces_loading
        ):
            return CreativeState.load_brand_pieces
        if tab == "catalog" and not self.catalog_loaded and not self.catalog_loading:
            return CreativeState.load_catalog_products
        if tab == "gallery":
            from .gen_gallery_pick_state import GenGalleryPickState  # noqa: PLC0415

            return GenGalleryPickState.load
        return None

    def _inspiration_allowed(self, target: str) -> bool:
        """Whether `target`'s picker may search inspiration (`_INSPIRATION_TARGETS`)."""
        return target in _INSPIRATION_TARGETS

    @rx.var
    def inspiration_targets(self) -> list[str]:
        return [t for t in _PICKER_TARGETS if self._inspiration_allowed(t)]

    def _owns_hits(self, target: str) -> bool:
        """Whether `target`'s picker keeps its own hits: the gallery's background and
        slide pickers (live bug 2026-11-04); every other slot shares them as before."""
        return self.brief_kind == _OWN_HITS_KIND and target in _OWN_HITS_TARGETS

    def _own_scope(self, target: str) -> str:
        """Where `target`'s own hits live right now ("" = it shares them)."""
        return _own_scopes(self.brief_kind, self.carousel_slides, self.carousel_selected).get(
            target, ""
        )

    def _own_hits_key(self, target: str, media: str) -> str | None:
        """The key of the hits `target`'s grid shows as its own — None when it shows the
        shared ones (not a gallery picker, or no search of its own yet in this scope:
        then the Brand Kit's hits, as before). The grid and `use_inspiration_hit` both
        ask this: a slide's picker reads only the OPEN slide's search (D5)."""
        scope = self._own_scope(target)
        key = f"{scope}|{media}"
        if scope and key in self.inspiration_own_hits:
            return key
        return None

    # The gallery grids' view (UX review 2026-11-04). Each var reads the fields it
    # depends on itself (a helper's reads would register no dependency).

    @rx.var
    def inspiration_own_shown(self) -> dict[str, list[dict[str, str]]]:
        """«target|media» → the own hits that grid shows: the background's, and the
        open slide's — never another slide's."""
        return _gallery_grids(
            self.brief_kind,
            self.carousel_slides,
            self.carousel_selected,
            self.inspiration_own_hits,
            self.inspiration_own_typed,
            self.inspiration_searching,
        )["shown"]

    @rx.var
    def inspiration_own_view(self) -> list[str]:
        """The «target|media» grids that show their own hits right now."""
        return list(
            _gallery_grids(
                self.brief_kind,
                self.carousel_slides,
                self.carousel_selected,
                self.inspiration_own_hits,
                self.inspiration_own_typed,
                self.inspiration_searching,
            )["shown"]
        )

    @rx.var
    def inspiration_own_empty(self) -> dict[str, str]:
        """«target|media» → what an own search that found nothing says in that grid."""
        return _gallery_grids(
            self.brief_kind,
            self.carousel_slides,
            self.carousel_selected,
            self.inspiration_own_hits,
            self.inspiration_own_typed,
            self.inspiration_searching,
        )["empty"]

    @rx.var
    def inspiration_picker_label(self) -> dict[str, str]:
        """A gallery picker → the line over its grids («Para la diapositiva 2…»); every
        other slot (and every slot outside a gallery) → ""."""
        return _gallery_grids(
            self.brief_kind,
            self.carousel_slides,
            self.carousel_selected,
            self.inspiration_own_hits,
            self.inspiration_own_typed,
            self.inspiration_searching,
        )["labels"]

    @rx.var
    def inspiration_searching_here(self) -> str:
        """The picker on screen whose own search runs (D3/D4: only its «Buscar» spins,
        only its grid says «Buscando…»); "" — none, or another slide's."""
        return _gallery_grids(
            self.brief_kind,
            self.carousel_slides,
            self.carousel_selected,
            self.inspiration_own_hits,
            self.inspiration_own_typed,
            self.inspiration_searching,
        )["searching"]

    def _keep_own_hits(
        self,
        scope: str,
        media: str,
        tiles: list[dict[str, str]],
        items: dict,
        query: str,
        *,
        typed: str,
    ) -> None:
        """A gallery picker's search landed: its hits are its scope's own, the others'
        untouched — unless that search is no longer the running one (review nit
        2026-11-04: «Crear una publicación nueva» mid-flight), then it is dropped."""
        if self.inspiration_searching != scope:
            return
        key = f"{scope}|{media}"
        self.inspiration_own_hits = {**self.inspiration_own_hits, key: tiles}
        self.inspiration_own_typed = {**self.inspiration_own_typed, key: typed}
        self._inspiration_own_items = {**self._inspiration_own_items, key: items}
        self._inspiration_own_queries = {**self._inspiration_own_queries, key: query}

    def _forget_own_hits(self) -> None:
        self.inspiration_own_hits = {}
        self.inspiration_own_typed = {}
        self.inspiration_searching = ""
        self._inspiration_own_items = {}
        self._inspiration_own_queries = {}

    def _inspiration_searches(self) -> list:
        """The Brand Kit searches still to run for the inspiration grids (each bank the
        first time only, as on the product screen)."""
        try:
            self.stock_on = stock_available()
        except Exception:  # noqa: BLE001 — a check must not break the screen
            self.stock_on = False
        if not self.stock_on:
            return []
        searches = []
        if not self.stock_results and not self.stock_loading:
            searches.append(CreativeState.search_stock_from_kit)
        if not self.vstock_results and not self.vstock_loading:
            searches.append(CreativeState.search_stock_videos_from_kit)
        return searches

    @rx.var
    def inspiration_held(self) -> list[str]:
        """The slots already holding a file taken from inspiration: their search folds
        away until «Buscar otra» (§ request 2026-10-19: «que no aparezca de nuevo el
        discovery») — never the background's, which keeps its search."""
        full = INSPIRATION_SLOT_LIMITS
        held: list[str] = []
        for target, keys in self.picker_selected.items():
            # the products slot counts each photo once, as the piece sends them
            keys = (
                self._product_keys_in(self.brief_kind)
                if target == "products"
                else [key for key in keys if key]
            )
            if target == "background" or not any(is_stock_key(key) for key in keys):
                continue
            # live test 2026-11-03: a slot of several («Hasta 3») keeps its search open
            # until it is full — one inspiration must not close it
            if target in full and len(keys) < full[target]:
                continue
            held.append(target)
        return held

    @rx.event
    def reopen_inspiration(self, target: str) -> None:
        if target in _PICKER_TARGETS and target not in self.inspiration_reopened:
            self.inspiration_reopened = [*self.inspiration_reopened, target]

    @rx.event
    def toggle_preview_sound(self) -> None:
        self.preview_sound = not self.preview_sound

    @rx.event(background=True)
    async def use_inspiration_hit(self, target: str, choice_id: str, media: str) -> None:
        """A hit of a slot's «Inspiración» search into the slot: copied to R2 with its
        provenance (a backend download — never a URL the browser chose; an image as it
        is, a video ≤ 15 s without its audio) and picked like any file of the slot. Only
        a hit this session listed, only where the licence lets stock go. A hit already
        imported is not imported again: tapped while the slot holds it, it leaves the
        slot; else it goes back in."""
        async with self:
            spec = _PICKER_TARGETS.get(target)
            video = media == "video"
            if self.inspiration_importing or spec is None or spec[0] not in (media, "mixed"):
                return
            if media not in ("image", "video"):
                return
            if not self._inspiration_allowed(target):
                return
            if target in REF_PICK_TARGETS:
                # m-25143472 (code review): «Mostrar a la IA» refuses BEFORE importing —
                # no tracks, another kind shown, or the part full (the foot says it)
                kind = clip_refs_vm.KIND_OF_TARGET[target]
                if not self._clip_refs_live() or kind != self.clip_ref_kind:
                    return
                known_ref = self.inspiration_hit_keys.get(inspiration_hit_ref(media, choice_id), "")
                chosen = known_ref and known_ref in self._clip_ref_chosen_keys(kind)
                if not chosen and self._clip_ref_full_line(kind):
                    self.clip_ref_tab_note = ""
                    return
            known = self.inspiration_hit_keys.get(inspiration_hit_ref(media, choice_id), "")
            if known and known in self._inspiration_files:
                self._clip_cap_begin()  # ED-12 review: its own count, never an earlier one
                self._pick(_MIXED_SLOTS.get(target, {}).get(media, target), "inspiration", known)
                return
            # live bug 2026-11-04: a gallery picker imports only what ITS grid listed
            own = self._own_hits_key(target, media)
            if own is not None:
                item = self._inspiration_own_items.get(own, {}).get(choice_id)
                query = self._inspiration_own_queries.get(own, "")
            else:
                item = (self._vstock_items if video else self._stock_items).get(choice_id)
                # review 2026-11-03: the words that really brought this hit, never a box
                # left over from another search
                query = (
                    self._vstock_results_query if video else self._stock_results_query
                ) or " ".join(self.vstock_kit_words if video else self.stock_kit_words)
            if item is None:
                return
            self.inspiration_importing = choice_id
            self.stock_error = ""
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.inspiration_importing = ""
                self.stock_error = _STOCK_OFF
            return
        tenant_id, brand_id, user_id = ids
        importer = import_stock_video if video else import_stock_image
        try:
            imported = await asyncio.to_thread(
                lambda: importer(tenant_id, brand_id, user_id, item, query=query)
            )
        except StockUnavailable as exc:
            async with self:
                self.inspiration_importing = ""
                self.stock_error = str(exc.args[0]) if exc.args else _STOCK_OFF
            return
        except Exception as exc:  # noqa: BLE001 — DB, R2, the encoder: say so
            logger.warning("inspiration import failed: %s", type(exc).__name__)
            async with self:
                self.inspiration_importing = ""
                self.stock_error = _STOCK_OFF
            return
        async with self:
            self.inspiration_importing = ""
            self._clip_cap_begin()  # ED-12 review: its own count, never an earlier one
            self._add_inspiration_file(imported, media)
            self.inspiration_hit_keys = {
                **self.inspiration_hit_keys,
                inspiration_hit_ref(media, choice_id): imported["key"],
            }
            # a mixed slot (an animated slide) puts it in the slot of its type
            self._pick(
                _MIXED_SLOTS.get(target, {}).get(media, target), "inspiration", imported["key"]
            )
            # picked: the search folds away again
            self.inspiration_reopened = [t for t in self.inspiration_reopened if t != target]
            # round 14: a slot of one file closes its drawer once it holds the hit
            if (
                target in _CLOSE_ON_PICK
                and self.media_drawer_open
                and self.media_drawer_target == target
            ):
                self.media_drawer_open = False

    def _add_inspiration_file(self, imported: dict[str, str], media: str) -> None:
        key = imported["key"]
        author = imported.get("author") or imported.get("provider_label", "")
        poster = imported.get("poster_view") or imported.get("view", "")
        self.stock_views = {**self.stock_views, key: poster}
        if media == "video" and imported.get("view"):
            self.stock_video_views = {**self.stock_video_views, key: imported["view"]}
        self._inspiration_files = {
            **self._inspiration_files,
            key: {"name": f"{_INSPIRATION} · {author}", "media": media},
        }

    def add_gallery_picks(
        self,
        picks: Sequence[Any],
        target: str = MEDIA_DRAWER_CLIP,
        posters: Mapping[str, str] | None = None,
    ) -> int:
        """m-24985141: what «Tu Galería» resolved (`GalleryPick`s) into `target`. The
        Clip: a photo with its category (a product's «Producto», the business's «Fondo»;
        the role select changes it), a video as a reference video, within its room. A
        slot: each file of its type, as if picked in its other tabs. Returns how many went
        in (one already there counts). ED-11: ``posters`` — a video's key → the picture
        its tile showed (the timeline block shows it). ED-12: with «Arma tu video» on,
        what passes the timeline's 8 blocks is not added (`_clip_cap_note` says it)."""
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        self.gallery_pick_note = ""
        self._clip_cap_begin()
        added = 0
        for pick in picks:
            image = pick.media_type == "image"
            self._gallery_files = {
                **self._gallery_files,
                pick.key: {"name": pick.name, "media": pick.media_type},
            }
            poster = (posters or {}).get(pick.key, "")
            if poster and not image:
                self._clip_posters = {**self._clip_posters, pick.key: poster}
            if target == MEDIA_DRAWER_CLIP:
                slot = "clip_images" if image else "clip_videos"
            else:
                spec = _PICKER_TARGETS.get(target)
                if spec is None:
                    continue
                if spec[0] == "mixed":
                    slot = _MIXED_SLOTS.get(target, {}).get(pick.media_type, "")
                else:
                    slot = target if spec[0] == pick.media_type else ""
                if not slot:
                    continue
            if pick.key in self.picker_selected.get(slot, []):
                added += 1
                continue
            self._pick(slot, "gallery", pick.key)
            if pick.key not in self.picker_selected.get(slot, []):
                continue  # no room left
            added += 1
            # review: a category only where the kind keeps one (never the template)
            if slot == "products" and image and self.brief_kind in REF_LIST_KINDS:
                self._ref_role_from_gallery(pick.key, pick.role)
            field = {"clip_images": "clip_images", "part_images": "reel_edit_images"}.get(slot)
            if field and pick.role in CLIP_IMAGE_ROLES:
                setattr(
                    self,
                    field,
                    [
                        {**item, "role": pick.role} if item["key"] == pick.key else item
                        for item in getattr(self, field)
                    ],
                )
        if added and target == MEDIA_DRAWER_CLIP:
            self._sync_clip_frames()
        return added

    def _brand_catalog_files(self, field: str) -> list[dict[str, str]]:
        files: list[dict[str, str]] = []
        for item in self.catalog_items:
            for key in item.get(field, "").split("\n"):
                if key and not any(f["key"] == key for f in files):
                    files.append({"key": key, "name": item.get("name", "") or "Galería"})
        return files

    def _pickable(self, source: str, key: str, media_type: str) -> str | None:
        """The name a picked file goes by — None for a key the session did not list as
        the catalog product's or as one of the brand's pieces of that type."""
        if source == "catalog":
            if media_type == "image" and key in self._selected_product_photo_keys:
                return _CATALOG_PHOTO
            if media_type == "video" and key in self._selected_product_video_keys:
                return "Video de la Galería"
            return None
        if source == "inspiration":
            item = self._inspiration_files.get(key)
            return item["name"] if item is not None and item["media"] == media_type else None
        if source == "gallery":
            item = self._gallery_files.get(key)
            return item["name"] if item is not None and item["media"] == media_type else None
        if source == "pieces":
            item = next((i for i in self.piece_items if i.get("key") == key), None)
            if item is not None and item.get("media_type") == media_type:
                return item.get("label") or "Publicación"
        return None

    @rx.event
    def pick_media(self, target: str, source: str, key: str) -> list | None:
        """A file of the catalog product or of one of the brand's pieces into a slot —
        a slot of one file takes it (the same one again takes it out), a slot of
        several adds it or takes it out."""
        self._clip_cap_begin()
        self._pick(target, source, key)
        if target in ("part_images", "part_videos"):
            return [CreativeState.inspect_part_videos, CreativeState.inspect_part_merge]
        return self._close_after_single_pick(target, key)

    def _close_after_single_pick(self, target: str, key: str) -> rx.event.EventSpec | None:
        """Round 14: a slot of ONE file (a slide's photo, style, motion, the background)
        closes its drawer as soon as it holds what was chosen."""
        if (
            self.media_drawer_open
            and self.media_drawer_target == target
            and target in _CLOSE_ON_PICK
            and key in self.picker_selected.get(target, [])
        ):
            return self.close_media_drawer()
        return None

    @rx.event
    def pick_mixed_media(self, target: str, source: str, key: str, media: str) -> None:
        """A file of a mixed slot's picker (§ request 2026-10-20: an animated slide shows
        images and videos together): it goes to the slot of its type — an image is the
        slide's photo, a video its motion reference."""
        slot = _MIXED_SLOTS.get(target, {}).get(media)
        if slot is not None:
            self._pick(slot, source, key)

    @rx.event
    async def handle_slide_media_upload(self, files: list[rx.UploadFile]) -> None:
        """The animated slide's one drop zone (§ request 2026-10-20): an image becomes its
        photo, a video its motion reference — one of each; a new one replaces it."""
        from qualify_creative.video import is_video_filename  # noqa: PLC0415 — as the provider

        index = self._carousel_index()
        if index < 0 or self.carousel_slides[index]["source"] != "animated":
            return
        images = [f for f in files if not is_video_filename(f.name or "")]
        videos = [f for f in files if is_video_filename(f.name or "")]
        saved = await self._save_uploads([*images[:1], *videos[:1]])
        if saved and (len(images) > 1 or len(videos) > 1):
            self.upload_error = _SLIDE_MEDIA_EXTRA
        for key, name in saved:
            if is_video_filename(name):
                self._replace_slide(index, ref_key=key, ref_name=name)
            else:
                self._replace_slide(index, photo_key=key, photo_name=name)

    def _pick(self, target: str, source: str, key: str) -> None:
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        spec = _PICKER_TARGETS.get(target)
        if spec is None:
            return
        name = self._pickable(source, key, spec[0])
        if name is None:
            return
        if target in REF_PICK_TARGETS:
            # m-25143472: «Mostrar a la IA» — into the choice, never into the Clip's media
            self._clip_ref_toggle(
                clip_refs_vm.KIND_OF_TARGET[target],
                key,
                name=name,
                source=source,
                source_id=self._clip_ref_source_id(source, key),
            )
            return
        if target in ("part_images", "part_videos"):
            if not self.reel_edit_open:
                return
            image = target == "part_images"
            field = "reel_edit_images" if image else "reel_edit_videos"
            held = getattr(self, field)
            if any(item["key"] == key for item in held):
                held = [item for item in held if item["key"] != key]
            elif len(held) < (9 if image else 3):
                held = [*held, {"key": key, "name": name, "source": source, "role": "product"}]
            else:
                self.reel_edit_error = part_editor_vm.media_limit_text(
                    "image" if image else "video"
                )
                return
            setattr(self, field, held)
            self._reel_edit_epoch += 1
            if image:
                self.reel_edit_inherit_images = False
        elif target == "products":
            if source == "catalog":
                off = self.catalog_off
                self.catalog_off = [k for k in off if k != key] if key in off else [*off, key]
            elif key in self.media_product_keys:
                self._drop_product(key)
            elif len(self.media_product_keys) < _MAX_PRODUCTS:
                self.media_product_keys = [*self.media_product_keys, key]
                self.media_product_names = [*self.media_product_names, name]
                if self.brief_kind in REF_LIST_KINDS and source in (
                    "pieces",
                    "inspiration",
                    "pinterest",
                ):
                    self.ref_roles = {**self.ref_roles, key: "style"}
        elif target == "slide_style":
            index = self._carousel_index()
            if index < 0 or self.carousel_slides[index]["source"] not in _SLIDE_SOURCES:
                return
            if self.carousel_slides[index].get("guide_key") == key:
                self._replace_slide(index, guide_key="", guide_name="", guide_set="1")
            else:
                self._replace_slide(index, guide_key=key, guide_name=name, guide_set="1")
        elif target == "reference":
            held = ("", "") if self.reference_video_key == key else (key, name)
            self.reference_video_key, self.reference_video_name = held
        elif target in ("clip_images", "clip_videos"):
            items = self.clip_images if target == "clip_images" else self.clip_videos
            if any(item["key"] == key for item in items):
                items = [item for item in items if item["key"] != key]
            elif (target == "clip_images" and self.clip_image_room > 0) or (
                target == "clip_videos" and len(items) < CLIP_MAX_VIDEOS
            ):
                item = {"key": key, "name": name, "source": source}
                if target == "clip_images":
                    item["role"] = _default_clip_role(source)
                items = [*items, item]
            if target == "clip_images":
                self.clip_images = items
            else:
                self.clip_videos = items
            self._sync_clip_frames()
        elif target == "background":
            held = ("", "") if self.media_background_key == key else (key, name)
            self.media_background_key, self.media_background_name = held
        elif target == "slide_reference":
            index = self._carousel_index()
            if index < 0 or self.carousel_slides[index]["source"] != "animated":
                return
            if self.carousel_slides[index].get("ref_key") == key:
                self._replace_slide(index, ref_key="", ref_name="")
            else:
                self._replace_slide(index, ref_key=key, ref_name=name)
        elif target == "slide":
            index = self._carousel_index()
            if index < 0 or self.carousel_slides[index]["source"] in ("existing", "stock"):
                return
            if self.carousel_slides[index].get("photo_key") == key:
                self._replace_slide(index, photo_key="", photo_name="")
            else:
                self._replace_slide(index, photo_key=key, photo_name=name)
        self._prune_pinterest_sources()

    # -- «Datos clave» (§ request 2026-10-14) ------------------------------------------

    def _highlight_pairs(self) -> list[list[str]]:
        """The rows that say something, as the brief takes them. With the catalog's
        price present, an owner «Precio» that slipped in is skipped: one price only. An
        emptied catalog row says no price, so the owner's «Precio» then reaches the
        brief — a price is never lost."""
        pairs: list[list[str]] = []
        catalog_price = any(
            is_catalog_price_fact(row) and str(row.get("value", "")).strip()
            for row in self.brief_highlights
        )
        for row in self.brief_highlights[:HIGHLIGHTS_MAX]:
            if catalog_price and is_price_fact(row) and not is_catalog_price_fact(row):
                continue
            name = row.get("key", "").strip()[:HIGHLIGHT_KEY_MAX]
            fact = row.get("value", "").strip()[:HIGHLIGHT_VALUE_MAX]
            if name and fact:
                pairs.append([name, fact])
        return pairs

    @rx.event
    def add_highlight(self) -> None:
        if len(self.brief_highlights) < HIGHLIGHTS_MAX:
            self.brief_highlights = [*self.brief_highlights, {"key": "", "value": ""}]

    @rx.event
    def set_highlight(self, index: int, field: str, value: str) -> None:
        index = int(index)
        if field not in ("key", "value") or not 0 <= index < len(self.brief_highlights):
            return
        if field == "key" and is_catalog_price_fact(self.brief_highlights[index]):
            return  # the catalog price row keeps its name; only the value changes
        # any other name is the owner's to type, «Precio» included: the brief keeps one
        # price (`_highlight_pairs`) and the row says so (`highlight_notes`)
        limit = HIGHLIGHT_KEY_MAX if field == "key" else HIGHLIGHT_VALUE_MAX
        rows = [dict(row) for row in self.brief_highlights]
        rows[index][field] = str(value)[:limit]
        self.brief_highlights = rows

    @rx.event
    def remove_highlight(self, index: int) -> None:
        index = int(index)
        if not 0 <= index < len(self.brief_highlights):
            return
        if is_catalog_price_fact(self.brief_highlights[index]):
            return  # founder 2026-11-04: the product's price cannot be removed
        self.brief_highlights = [row for i, row in enumerate(self.brief_highlights) if i != index]

    @rx.var
    def rules_hint(self) -> str:
        """Step 2's folded «Más opciones» hint — names the catalog price once it is in."""
        return rules_hint(self.brief_highlights)

    @rx.var
    def highlight_notes(self) -> list[str]:
        """The muted note under each «Datos clave» row ("" = none)."""
        catalog = {
            item.get("id", ""): (item.get("price_label", ""), item.get("price_currency", ""))
            for item in self.catalog_items
        }
        return highlight_notes(self.brief_highlights, catalog, price_label)

    # -- «¿A quién le habla este video?» (m-25026509) ---------------------------------

    def _forget_audience(self) -> None:
        """A new piece starts at «Sin preferencia» (m-25026509): every entry that opens
        one calls this — «Crear una publicación nueva», «Crear otra», «Revisar y aprobar
        en Borradores» and «Hacer uno parecido». A price row the old answer kept aside
        comes back first: the next piece is not price-free."""
        hid = self._audience_hides_price()
        self.brief_audience = ""
        self._apply_audience_price(hid)
        self.audience_editing = False
        self._audience_hidden_price = []

    def clip_audience_level(self) -> str:
        """The level a clip (or its video by parts) is asked for: "" for «Sin
        preferencia» and for every other kind, which never sends one."""
        return self.brief_audience if self.brief_kind == "clip" else ""

    def _audience_hides_price(self) -> bool:
        return audience_hides_price(self.clip_audience_level())

    def _apply_audience_price(self, hid_before: bool) -> None:
        """The catalog's «Precio» row follows the audience ONLY when the answer starts
        or stops hiding it (review 2026-11-13): «Sin preferencia», any other answer and a
        kind change that does not cross that line leave the row — owner's edit included
        — exactly as it was. Hidden, the row is kept aside; given back, the owner's own
        value returns (or the catalog's, for a product chosen meanwhile)."""
        hides = self._audience_hides_price()
        if hides == hid_before:
            return
        if hides:
            self._audience_hidden_price = [
                dict(row) for row in self.brief_highlights if is_catalog_price_fact(row)
            ]
            self.brief_highlights = [
                row for row in self.brief_highlights if not is_catalog_price_fact(row)
            ]
            return
        kept = [
            row
            for row in self._audience_hidden_price
            if row.get("product") == self.selected_product_id
        ]
        self._audience_hidden_price = []
        if (
            kept
            and not any(is_catalog_price_fact(row) for row in self.brief_highlights)
            and len(self.brief_highlights) < HIGHLIGHTS_MAX
        ):
            self.brief_highlights = [*kept, *self.brief_highlights]
            return
        self._sync_audience_price()

    def _sync_audience_price(self) -> None:
        """The chosen catalog product's own price row, as a product change puts it
        (`_sync_price_fact`, which leaves it out while the answer hides it)."""
        item = next(
            (i for i in self.catalog_items if i.get("id") == self.selected_product_id), None
        )
        if item is None:
            return
        self._sync_price_fact(self.selected_product_id, item.get("price_label", ""))

    @rx.event
    def set_brief_audience(self, value: str) -> None:
        """The answer, the same in step 3 and in «Armar mi video por partes»."""
        hid = self._audience_hides_price()
        self.brief_audience = audience_value(value)
        self._apply_audience_price(hid)

    @rx.var
    def audience_select_value(self) -> str:
        """The select's value: «Sin preferencia» is `AUDIENCE_NONE` there."""
        return self.brief_audience or AUDIENCE_NONE

    @rx.var
    def audience_answer_label(self) -> str:
        """The answer in words («Sin preferencia» included), for the closed line."""
        return dict(audience_options()).get(self.brief_audience or AUDIENCE_NONE, "")

    @rx.var
    def audience_closed(self) -> bool:
        """«Qué decir» shows the answer as a closed line («A quién le habla: …» ·
        «Cambiar») when the parts card already asked it — the plan came from that card —
        so the question is not asked twice. A plain clip keeps the open question."""
        return (
            self.brief_kind == "clip"
            and self.parts_without_reel
            and not self.from_reel_ideas
            and not self.audience_editing
        )

    @rx.event
    def edit_audience(self) -> None:
        """«Cambiar» on the closed line: the dropdown opens in its place."""
        self.audience_editing = True

    def _price_hidden_by_audience(self) -> bool:
        """The answer hid the chosen catalog product's price (it had one)."""
        if not self._audience_hides_price():
            return False
        item = next(
            (i for i in self.catalog_items if i.get("id") == self.selected_product_id), None
        )
        return bool(item is not None and (item.get("price_label") or "").strip())

    @rx.var
    def audience_no_price(self) -> bool:
        """Say «Este video no mencionará el precio.» (a clip for someone who does not
        know the business yet)."""
        return self._audience_hides_price()

    def _sync_price_fact(self, product_id: str = "", price_label: str = "") -> None:
        """The chosen catalog product's price as a «Dato clave» (founder request
        2026-11-04): the row belongs to the product, so a product change replaces it —
        edited or not — see `prefill_price_fact`. No product (or a stock one) drops it.
        m-25026509: a clip for «Para quien aún no piensa en ti» carries no price, so the
        row is not shown then (`_sync_audience_price` brings it back)."""
        if self._audience_hides_price():
            product_id = ""
        self.brief_highlights = prefill_price_fact(
            self.brief_highlights,
            product_id=product_id,
            price_label=price_label,
            limit=HIGHLIGHTS_MAX,
        )

    @rx.var
    def clip_image_keys(self) -> list[str]:
        return [item["key"] for item in self.clip_images]

    @rx.var
    def clip_reference_tiles(self) -> list[dict[str, str]]:
        """Every chosen reference as the grid's tiles, in the order added: photos (with
        their role, `clip_images[].role` — the one the strip used), the owner's videos
        (never the reel's original), the audios."""
        return clip_gallery_vm.tiles(self.clip_images, self.clip_videos, self.clip_audios)

    @rx.var
    def clip_refs_summary(self) -> str:
        """«2 fotos y 1 video en tus referencias» at the foot of «Arma tu video»'s side
        panel: every reference, an «Inspiración» too (never a block of the timeline)."""
        return clip_gallery_vm.held_text(
            len(self.clip_images), len(self.clip_videos), len(self.clip_audios)
        )

    @rx.var
    def clip_notes_line(self) -> str:
        """What the categories could not add, in one line under the grid."""
        return clip_gallery_vm.notes_line(self.clip_notes)

    @rx.var
    def clip_full_notes(self) -> dict[str, str]:
        """Per category, what it says instead of its drop zone when it is full ("" while
        it takes files)."""
        reel = any(v.get("source") == "reel" for v in self.clip_videos)
        held = {
            clip_gallery_vm.IMAGE: len(self.clip_images),
            clip_gallery_vm.VIDEO: len(self.clip_videos),
            clip_gallery_vm.AUDIO: len(self.clip_audios),
        }
        return {
            kind: clip_gallery_vm.full_text(kind, held=held[kind], reel_video=reel)
            for kind in clip_gallery_vm.KINDS
        }

    @rx.var
    def clip_image_room(self) -> int:
        """Reference images still allowed — the frames are among them (§ 2026-10-14:
        a frame is applied from the references)."""
        return max(CLIP_MAX_IMAGES - len(self.clip_images), 0)

    @rx.var
    def clip_has_references(self) -> bool:
        return bool(
            self.clip_images
            or self.clip_videos
            or self.clip_audios
            or self.brand_element_keys
            or self.brand_logo_reference_keys
            or self.brand_logo_key
        )

    def _set_clip_frame(self, which: str, key: str, name: str) -> None:
        if which == "first":
            self.clip_first_frame_key, self.clip_first_frame_name = key, name
        elif which == "last":
            self.clip_last_frame_key, self.clip_last_frame_name = key, name

    @rx.event
    def set_clip_image_role(self, key: str, role: str) -> None:
        """What a reference image is for (§ request 2026-10-14): the product, the place,
        or a style to borrow — the clip's prompt tells the model."""
        if role not in CLIP_IMAGE_ROLES:
            return
        self.clip_images = [
            {**item, "role": role} if item["key"] == key else item for item in self.clip_images
        ]

    def _clip_strip(self) -> list[dict[str, str]]:
        """The clip's images and videos in `clip_sequence` order. A file the order does
        not know yet goes in: an image at the end; a video just before a closing image
        (two or more files) — so a reference video does not take an image's frame; it
        opens or closes the clip when the operator drags it there, or when it is last."""
        items = {item["key"]: {**item, "kind": "image"} for item in self.clip_images}
        for video in self.clip_videos:
            items.setdefault(video["key"], {**video, "kind": "video"})
        strip = [items[key] for key in self.clip_sequence if key in items]
        for key, item in items.items():
            if any(known["key"] == key for known in strip):
                continue
            if item["kind"] == "video" and len(strip) >= 2 and strip[-1]["kind"] == "image":
                strip.insert(len(strip) - 1, item)
            else:
                strip.append(item)
        return strip

    @rx.var
    def clip_strip(self) -> list[dict[str, str]]:
        """What the clip's draggable strip shows: `{key, name, kind, role, …}`."""
        return self._clip_strip()

    # -- ED-02 m-25026621 · ED-03 m-25026623 · ED-05 m-25026630 «Arma tu video» ----------

    @rx.var
    def clip_editor_shown(self) -> bool:
        """«Arma tu video» replaces «Qué mostrar» on a normal Clip (never a video by parts,
        «Hacer uno parecido» or a reel's replica). Explicit fields: it recomputes."""
        return clip_editor_vm.editor_shown(
            category=self.gen_category,
            kind=self.brief_kind,
            from_reel=self.from_reel_ideas,
            has_plan=self._reel_plan_open(),
            reel_video=has_reel_video(self.clip_videos),
            reel_blocks=self.clip_reel_blocks,  # ED-06: a reel's plan laid as blocks
        )

    @rx.var
    def clip_edit_video_key(self) -> str:
        """The owner's own video the editor works on ("" = only photos)."""
        return clip_editor_vm.own_video(self.clip_videos).get("key", "")

    def _clip_playable(self) -> bool:
        """Whether the browser can play the editor's video: a local key (an upload, or a
        publication's `generated/<tenant>/…` in the upload store) always; an R2 key
        (`t/`, `gallery/`, `reel-windows/`) once `resolve_clip_preview` minted its
        `/r2media/` path. With ED-09 the main video plays its 480p copy once it exists
        (`upload_preview_state.play_key_for`, D-E2); until then, the original."""
        key = clip_editor_vm.own_video(self.clip_videos).get("key", "")
        if not key:
            return False
        if not is_r2_key(key):
            return True
        return self.clip_preview_for == key and bool(self.clip_preview_url)

    @rx.var
    def clip_edit_video_playable(self) -> bool:
        return self._clip_playable()

    @rx.var
    def clip_strip_motion_keys(self) -> list[str]:
        """On «Arma tu video»: the videos of «Orden de tu video» after the one the editor
        plays — they only guide the movement (a note says so under each)."""
        if not self.clip_editor_shown:
            return []
        own = clip_editor_vm.own_video(self.clip_videos).get("key", "")
        return [
            item["key"]
            for item in self.clip_videos
            if item.get("key") and item["key"] != own and item.get("source") != "reel"
        ]

    @rx.var
    def clip_edit_r2_pending(self) -> bool:
        """The editor's video is in R2 and has no `/r2media/` path yet: the preview asks
        for one (`resolve_clip_preview`, through its hidden button)."""
        key = clip_editor_vm.own_video(self.clip_videos).get("key", "")
        return bool(key) and is_r2_key(key) and self.clip_preview_for != key

    @rx.var
    def clip_edit_video_r2(self) -> bool:
        """The editor's video lives in R2: the preview plays `clip_preview_url`."""
        return is_r2_key(clip_editor_vm.own_video(self.clip_videos).get("key", ""))

    @rx.var
    def clip_edit_remote(self) -> bool:
        """The Clip has a video this preview really cannot play — no usable key, or an R2
        path that could not be minted (Pinterest is pictures): it is said plainly and
        «Cortar» is not offered. An R2 video still being minted is not «remote» yet."""
        key = clip_editor_vm.own_video(self.clip_videos).get("key", "")
        videos = [v for v in self.clip_videos if v.get("source") != "reel"]
        if not videos:
            return False
        if not key:
            return True
        if not is_r2_key(key):
            return False
        return self.clip_preview_for == key and not self.clip_preview_url

    @rx.var
    def clip_edit_poster_key(self) -> str:
        """Without a playable video: the first photo, else the first video's thumbnail
        (a stock or a publication's video) — under the text."""
        if self.clip_images:
            return self.clip_images[0]["key"]
        views = self.piece_views
        for video in self.clip_videos:
            if video.get("source") != "reel" and views.get(video.get("key", "")):
                return str(video["key"])
        return ""

    def _clip_edit_key(self) -> str:
        return clip_editor_vm.own_video(self.clip_videos).get("key", "")

    def _clip_cut_known(self) -> bool:
        """The stretch belongs to the video on screen and its length is known."""
        key = self._clip_edit_key()
        return bool(key) and key == self.clip_source_key and self.clip_source_seconds > 0

    def _clip_cut_offered(self) -> bool:
        """The own video can be cut here: the browser plays it and did not fail on it
        (ED-02's «Cortar» tool; ED-10: its block's «Desde/Hasta»)."""
        key = clip_editor_vm.own_video(self.clip_videos).get("key", "")
        broken = self.clip_source_broken and self.clip_source_key == key
        return self._clip_playable() and not broken

    def _clip_can_cut(self) -> bool:
        """…and its length is measured: its stretch can be changed now."""
        return self._clip_cut_offered() and self._clip_cut_known()

    # -- ED-07 m-25026638: the «parte con IA» blocks' order ------------------------------

    def _clip_ai_on(self) -> bool:
        """AI parts on the Clip's timeline: «Arma tu video» shown (`QUALIFY_CLIP_EDITOR`)
        and `QUALIFY_CLIP_AI_PARTS` on (contract §1) — read now, as the server does."""
        return self.clip_editor_shown and ai_block_vm.switch_on()

    def _clip_ai_tokens(self) -> list[str]:
        """The tokens of the AI parts that are on the timeline ([] off the switches)."""
        if not self.clip_ai_parts or not self._clip_ai_on():
            return []
        return [ai_block_vm.token(str(p["uid"])) for p in self.clip_ai_parts]

    def _clip_avatar_on(self) -> bool:
        """«Avatar» on the Clip's timeline: «Arma tu video» shown and at least one kind of
        avatar on (its switches, read now as the server reads them — `clip_avatar_kinds`,
        free). Without it nothing of avatars is read, shown or sent."""
        return self.clip_editor_shown and any(clip_avatar_kinds().values())

    def _clip_avatar_entries(self) -> list[dict[str, str]]:
        """The avatars that are on the timeline ([] off the switches)."""
        if not self.clip_avatars or not self._clip_avatar_on():
            return []
        return [dict(e) for e in self.clip_avatars]

    def _clip_avatar_tokens(self) -> list[str]:
        """The tokens of the avatars on the timeline, in the order the list holds them."""
        return [clip_avatar_vm.token_of(str(e["uid"])) for e in self._clip_avatar_entries()]

    def _clip_block_tokens(self) -> list[str]:
        """Every token in the Clip's order that is not a file: the AI parts' and the
        avatars' (`ai_block_vm.merge_order` places them all alike)."""
        return [*self._clip_ai_tokens(), *self._clip_avatar_tokens()]

    def _clip_order_keys(self) -> list[str]:
        """The Clip's whole order — its files as `_clip_strip` orders them, each AI part's
        and avatar's token in its place (`ai_block_vm.merge_order`). Without either: the
        strip's keys, exactly as before ED-07."""
        files = [item["key"] for item in self._clip_strip()]
        return ai_block_vm.merge_order(files, self.clip_sequence, self._clip_block_tokens())

    def _clip_keep_ai_order(self, keys: list[str]) -> list[str]:
        """`keys` (files only) with the AI parts' and avatars' tokens kept in their places."""
        return ai_block_vm.merge_order(keys, self.clip_sequence, self._clip_block_tokens())

    def _clip_ai_index(self, block_id: str) -> int:
        """The place in `clip_ai_parts` of the AI part `block_id` names (-1 = none)."""
        uid = ai_block_vm.uid_of(block_id)
        if not uid:
            return -1
        return next((n for n, p in enumerate(self.clip_ai_parts) if p.get("uid") == uid), -1)

    def _clip_ai_plan(self, block_id: str) -> dict[str, Any]:
        """The entry of the AI part `block_id` names ({} = none)."""
        at = self._clip_ai_index(block_id)
        return dict(self.clip_ai_parts[at].get("plan") or {}) if at >= 0 else {}

    def _clip_ai_desc_rev(self, block_id: str) -> int:
        """How many times the server changed the AI part's description (0 = never)."""
        at = self._clip_ai_index(block_id)
        return int(self.clip_ai_parts[at].get("desc_rev") or 0) if at >= 0 else 0

    def _clip_ai_put(self, block_id: str, plan: dict[str, Any], *, described: bool = False) -> None:
        """The AI part's entry changed — kept at once (no «Deshacer», as every change).
        `described`: its description was changed by anything but its own field (a join,
        review): its `desc_rev` goes up and the field shows the new words."""
        at = self._clip_ai_index(block_id)
        if at < 0:
            return
        parts = [dict(p) for p in self.clip_ai_parts]
        rev = int(parts[at].get("desc_rev") or 0) + (1 if described else 0)
        parts[at] = {**parts[at], "plan": plan, "desc_rev": rev}
        self.clip_ai_parts = parts

    def _clip_has_product(self) -> bool:
        """A product is chosen (its photos): «Nueva, con tu producto», else «…con tu marca»."""
        return bool(self.selected_product_id) or any(
            i.get("source") == "catalog" for i in self.clip_images
        )

    def _clip_ai_poster(
        self,
        plan: Mapping[str, Any],
        entry: int = -1,
        *,
        blocks: Mapping[str, str] | None = None,
    ) -> str:
        """The AI part's poster before it is made (design §2): the first photo under it on
        «Fotos de referencia» (m-25142725), else the Clip's first — a backend path the
        screen already holds ("" = the block's icon). `blocks`: `_clip_block_thumbs()`
        when the caller already has it (m-25188444 review: one read per sequence)."""
        keys = [str(k) for k in plan.get("clip_image_keys") or ()]
        if entry >= 0 and self.clip_refs:
            plan_now = self._clip_refs_plan()
            part = next((p for p in plan_now["parts"] if int(p["entry"]) == entry), None)
            by_uid = {str(i.get("uid")): i for i in self.clip_refs}
            for uid in (part or {}).get("uses", {}).get("photo", ()):
                keys += [str(k) for k in by_uid.get(uid, {}).get("keys") or ()][:1]
        keys = keys or [i["key"] for i in self.clip_images]
        if not keys:
            return ""
        key = keys[0]
        thumbs = self._clip_block_thumbs() if blocks is None else blocks
        shown = thumbs.get(key) or self.piece_views.get(key, "")
        if shown:
            return str(shown)
        return clip_editor_vm.upload_path(key) if upload_served(key) else ""

    def _clip_ai_segments(self) -> list[dict[str, Any]]:
        """The recipe's stretches, AI blocks included, as the brief takes them."""
        data = editor_contract.to_dict(self._clip_edit_recipe())
        return list(data["segments"])  # type: ignore[arg-type]

    def _clip_ai_problems(self) -> list[dict[str, str]]:
        """What the server would refuse of the AI parts (`ai_block_vm.preflight_problems`:
        `validate_recipe` itself, free, at every change; [] without AI parts)."""
        if not self.clip_ai_parts or not self._clip_ai_on():
            return []
        if not self._clip_session_tenant:
            # review: the files can't be checked without the session's business (read
            # when the timeline mounts) — never skipped in silence: «quítala y agrégala»
            return [ai_block_vm.no_business_problem()]
        return ai_block_vm.preflight_problems(
            # m-25112921: the server checks the AI parts without the avatars' placeholders
            [
                s
                for s in self._clip_ai_segments()
                if not clip_avatar_vm.is_placeholder(str(s.get("key") or ""))
            ],
            ai_block_vm.plans(self.clip_ai_parts, references=True),
            other_ai_children=len(self._clip_avatar_entries()),  # m-25112921: they count
            tenant_id=self._clip_session_tenant,
        )

    @rx.event
    async def remember_clip_tenant(self) -> list[rx.event.EventSpec]:
        """The session's business for the AI parts' file checks — read here, on the
        server, never from the browser (mounted with the timeline). m-25112921: with a kind
        of avatar on, today's avatar count is read once after it; with none, nothing."""
        auth = await self.get_state(AuthState)
        tenant = tenant_uuid(auth.session_tenant_id)
        self._clip_session_tenant = str(tenant) if tenant is not None else ""
        return [CreativeState.load_clip_avatar_reads] if self._clip_avatar_on() else []

    # -- m-25188444: what an AI part not made yet shows in the preview -------------------

    def _clip_ai_reels(self) -> list[dict[str, Any]]:
        """The AI parts' plans when they are on the timeline ([] off the switches)."""
        if not self._clip_ai_tokens():
            return []
        return [dict(p.get("plan") or {}) for p in self.clip_ai_parts]

    @rx.var
    def clip_ai_guide_key(self) -> str:
        """m-25188444: the hidden guide reader's React key — the reels the AI parts come
        from — so laying a reel's plan, opening the editor again or a part that now
        comes from another reel mounts it again (`load_clip_ai_guides`). "" = none."""
        ids = {
            str(plan.get("analysis_id") or "")
            for plan in self._clip_ai_reels()
            if plan.get("shot_indexes")
        }
        return "|".join(sorted(ids - {""}))

    @rx.event
    async def load_clip_ai_guides(self) -> None:
        """m-25188444: reads, on the server and off the render, each reel an AI part
        comes from that the preview does not know yet (`reel_wait_provider
        .ai_part_guides`: one `get_analysis` per analysis, in a thread) for the session's
        own business. The preview reads only what is kept here (`_clip_ai_guide`).

        A read that fails is NOT retried here: the parts show their description until
        the reader mounts again (`clip_ai_guide_key` changes, or the editor opens
        again) — never a loop against a database that is down."""
        plans = self._clip_ai_reels()
        wanted = {
            str(plan.get("analysis_id") or "") for plan in plans if plan.get("shot_indexes")
        } - {""}
        if not wanted:
            return
        try:
            tenant_id = await self._clip_preview_tenant()
        except Exception as exc:  # noqa: BLE001 — a guide is not worth failing the step
            logger.warning("ai part guides tenant not read: %s", type(exc).__name__)
            return
        if tenant_id is None:
            self._clip_ai_guides, self._clip_ai_guides_tenant = {}, ""
            return
        same = self._clip_ai_guides_tenant == str(tenant_id)
        cache = dict(self._clip_ai_guides) if same else {}
        try:
            _guides, kept = await asyncio.to_thread(
                reel_wait_provider.ai_part_guides, tenant_id, plans, cache
            )
        except Exception as exc:  # noqa: BLE001 — no guide: the preview shows the description
            logger.warning("ai part guides not read: %s", type(exc).__name__)
            return
        self._clip_ai_guides = {k: v for k, v in kept.items() if k in wanted}
        self._clip_ai_guides_tenant = str(tenant_id)

    def _clip_ai_guide(self, plan: Mapping[str, Any]) -> tuple[str, float, float]:
        """The reel's stretch of an AI part as already read (`("", 0, 0)` = none) —
        only what was read for the session's own business (review)."""
        tenant = self._clip_ai_guides_tenant
        if not tenant or tenant != self._clip_session_tenant:
            return ("", 0.0, 0.0)
        entry = self._clip_ai_guides.get(str(plan.get("analysis_id") or ""))
        if not entry:
            return ("", 0.0, 0.0)
        return reel_wait_provider.guide_of(entry, [int(i) for i in plan.get("shot_indexes") or ()])

    def _clip_picture(self, key: str, blocks: Mapping[str, str]) -> str:
        """A picture of `key` the screen already holds (`blocks` =
        `_clip_block_thumbs()`), a backend path ("" = none) — never a new read."""
        shown = blocks.get(key) or self.piece_views.get(key, "") or self._clip_posters.get(key, "")
        if shown:
            return str(shown)
        if clip_refs_vm.kind_of_key(key) == "photo" and upload_served(key):
            return clip_editor_vm.upload_path(key)
        return ""

    def _clip_backdrop_ctx(self, blocks: Mapping[str, str]) -> dict[str, Any]:
        """What every AI part's backdrop reads, computed ONCE per sequence (review): the
        blocks' pictures, the references, each one's first picture, those without one,
        the contract's plan and the video's length."""
        refs = [dict(i) for i in self.clip_refs]
        first_pic = {
            str(i.get("uid")): self._clip_picture(str((i.get("keys") or [""])[0]), blocks)
            for i in refs
            if i.get("keys")
        }
        return {
            "blocks": blocks,
            "refs": refs,
            "first_pic": first_pic,
            "skip": {uid for uid, pic in first_pic.items() if not pic},
            "plan": self._clip_refs_plan() if refs else {},
            "total": self._clip_refs_total() if refs else 0.0,
        }

    def _clip_ai_backdrop(
        self, plan: Mapping[str, Any], entry: int, ctx: Mapping[str, Any] | None = None
    ) -> str:
        """m-25188444 D9 (Deivid, 2026-11-30): what sits, dimmed and still, behind an AI
        part's description — the picture of its first reference
        (`clip_refs_vm.first_reference`: a photo, or a video's poster; a video the screen
        has no picture for is passed over like an audio), else the product's photo (its
        block «De tu producto», else the plan's or the Clip's photos, as the poster of
        today), else "" (the dark card). `ctx` is `_clip_backdrop_ctx` (built here when
        not given). `_clip_ai_poster` stays as it is."""
        if ctx is None:
            ctx = self._clip_backdrop_ctx(self._clip_block_thumbs())
        blocks = ctx["blocks"]
        refs = ctx["refs"]
        if refs:
            first_pic = ctx["first_pic"]
            uid = clip_refs_vm.first_reference(
                ctx["plan"], refs, entry, ctx["total"], skip=ctx["skip"]
            )
            if uid:
                return first_pic[uid]
            for item in refs:
                if item.get("origin") == "product":
                    for key in item.get("keys") or ():
                        pic = self._clip_picture(str(key), blocks)
                        if pic:
                            return pic
        keys = [str(k) for k in plan.get("clip_image_keys") or ()]
        keys += [str(i["key"]) for i in self.clip_images]
        for key in keys:
            pic = self._clip_picture(key, blocks)
            if pic:
                return pic
        return ""

    def _clip_ai_number(self, block_id: str) -> int:
        """«Parte con IA n»'s n of `block_id` on the timeline now (0 = not there)."""
        item = next((m for m in self._clip_tl_media() if m["id"] == block_id), None)
        return int(item.get("ai_n") or 0) if item else 0  # type: ignore[call-overload]

    def _clip_add_ai_part(self) -> list[Any]:
        """«Agregar → Parte con IA» (decision 1): a part «Nueva» goes on the track at the
        marker — after the block under it —, with 5 s or what fits under 60 s and the
        chosen product's photos; its panel opens and the preview goes there. Nothing is
        paid or created: it is made at «Crear». Off (8 blocks, 6 AI parts, 60 s) the
        note above «Agregar» says why (`clip_tl_add_note`)."""
        if not self._clip_ai_on():
            return []
        segments = self._clip_ai_segments()
        if ai_block_vm.add_reason(segments, avatars=len(self._clip_avatar_entries())):
            return []
        media = self._clip_tl_media()
        at = clip_editor_vm.index_after_playhead(media, self.clip_edit_playhead)
        uid = ai_block_vm.new_uid(self.clip_ai_parts)
        block = ai_block_vm.token(uid)
        # m-25142725: its photos are the reference tracks' now (what lies under it), never
        # a list of its own (`clip_image_keys` stays None, contract §3.4)
        _segment, plan = ai_block_vm.new_ai_block(
            len(self.clip_ai_parts), seconds=ai_block_vm.new_part_seconds(segments)
        )
        before = self._clip_edit_snapshot()
        self.clip_sequence = ai_block_vm.place_token(self._clip_order_keys(), media, at, block)
        self.clip_ai_parts = [*self.clip_ai_parts, {"uid": uid, "plan": plan, "desc_rev": 0}]
        self.clip_ai_merge_error = ""
        self._clip_edit_changed(before)
        events: list[Any] = list(self._clip_choose(block))
        placed = self._clip_tl_media()
        spot = next((n for n, m in enumerate(placed) if m["id"] == block), len(placed))
        self.clip_edit_playhead = clip_editor_vm.block_start(placed, spot)
        events.append(rx.call_script(clip_editor_vm.jump_script(self.clip_edit_playhead)))
        # design D10: the focus on «¿Qué pasa en esta parte?»
        events.append(rx.call_script(ai_block_vm.focus_description_script()))
        left = ai_block_vm.only_left_line(segments)
        self._clip_say(" ".join(w for w in (ai_block_vm.ADDED_LINE, left) if w))
        return events

    def _clip_remove_ai_part(self, block_id: str) -> list[Any]:
        """«Quitar» on an AI part: its block and its entry go (the later entries' blocks
        keep pointing at their own: the key is the place in `clip_ai_parts`); a text or
        an effect stuck to it follows as with any block; the join into it goes."""
        at = self._clip_ai_index(block_id)
        if at < 0:
            return []
        track, place = self._clip_track_place(block_id)
        number = self._clip_ai_number(block_id)
        before = self._clip_edit_snapshot()
        # m-25142725 (Deivid, option A): its references whole under it go with it
        going = self._clip_ref_whole_under(block_id)
        if going:
            self.clip_refs = clip_refs_vm.compact(
                [i for i in self.clip_refs if str(i.get("uid")) not in going]
            )
        self.clip_ai_parts = [p for n, p in enumerate(self.clip_ai_parts) if n != at]
        self.clip_sequence = [k for k in self.clip_sequence if k != block_id]
        self._clip_keep_joins(
            clip_joins_vm.clean_joins(self.clip_block_joins, self._clip_tl_media())
        )
        self._clip_fit_overlays()  # a shorter video: what went past its end comes in
        gone = self._clip_effects_follow()
        self._clip_edit_changed(before)
        removed = clip_refs_vm.removed_with_line(number, len(going))
        self.clip_edit_notice = self._clip_with_follow(
            self._clip_with_gone(removed or ai_block_vm.removed_line(number), gone)
        )
        return self._clip_removed(track, place)

    # -- m-25112921 (PR A): the avatar blocks on the track -------------------------------

    def _clip_avatar_index(self, block_id: str) -> int:
        """The place in `clip_avatars` of the avatar `block_id` names (-1 = none)."""
        uid = clip_avatar_vm.token_uid(block_id)
        if not uid:
            return -1
        return next((n for n, e in enumerate(self.clip_avatars) if e.get("uid") == uid), -1)

    def _clip_avatar_entry(self, block_id: str) -> dict[str, str]:
        at = self._clip_avatar_index(block_id)
        return dict(self.clip_avatars[at]) if at >= 0 and self._clip_avatar_on() else {}

    def _clip_avatar_put(self, block_id: str, entry: dict[str, str]) -> None:
        at = self._clip_avatar_index(block_id)
        if at < 0:
            return
        entries = [dict(e) for e in self.clip_avatars]
        entries[at] = entry
        self.clip_avatars = entries

    def _clip_avatar_number(self, block_id: str) -> int:
        """«Avatar n»'s n of `block_id` on the timeline now (0 = not there)."""
        item = next((m for m in self._clip_tl_media() if m["id"] == block_id), None)
        return int(item.get("avatar_n") or 0) if item else 0  # type: ignore[call-overload]

    def _clip_avatar_add_off(self) -> str:
        """Why «Agregar → Avatar» is off ("" = on), before any refusal."""
        enabled = clip_avatar_kinds()
        segments = self._clip_ai_segments() if self._clip_local() else []
        total = ai_block_vm.laid_seconds(segments) if segments else 0.0
        return clip_avatar_vm.add_off_reason(
            enabled,
            count=len(self.clip_avatars),
            children=len(self._clip_ai_tokens()) + len(self.clip_avatars),
            blocks=len(segments),
            room_s=int(60.0 - total + 1e-6),
            used=self._clip_avatar_used,
            cap=self._clip_avatar_cap,
            read=self._clip_avatar_read,
        )

    def _clip_add_avatar(self) -> list[Any]:
        """«Agregar → Avatar»: a block goes on the track at the marker — after the block
        under it —, with 5 s (the estimate of its text once it has one), and its panel opens.
        Nothing is paid or created: it is made at «Crear». Off, the note above «Agregar»
        says why (`clip_tl_add_note`)."""
        if not self._clip_avatar_on() or self._clip_avatar_add_off():
            return []
        kind = next((k for k, on in clip_avatar_kinds().items() if on), clip_avatar_vm.PRESENTER)
        entry = clip_avatar_vm.new_entry(self.clip_avatars, kind)
        block = clip_avatar_vm.token_of(entry["uid"])
        media = self._clip_tl_media()
        at = clip_editor_vm.index_after_playhead(media, self.clip_edit_playhead)
        before = self._clip_edit_snapshot()
        self.clip_sequence = ai_block_vm.place_token(self._clip_order_keys(), media, at, block)
        self.clip_avatars = [*self.clip_avatars, entry]
        self._clip_edit_changed(before)
        events: list[Any] = list(self._clip_choose(block))
        placed = self._clip_tl_media()
        spot = next((n for n, m in enumerate(placed) if m["id"] == block), len(placed))
        self.clip_edit_playhead = clip_editor_vm.block_start(placed, spot)
        events.append(rx.call_script(clip_editor_vm.jump_script(self.clip_edit_playhead)))
        events.append(rx.call_script(clip_avatar_vm.focus_script_field()))
        self._clip_say(clip_avatar_vm.ADDED_LINE)
        return events

    def _clip_remove_avatar(self, block_id: str) -> list[Any]:
        """«Quitar» on an avatar: its block and its entry go; a text or an effect stuck to
        it follows as with any block; the join into it goes."""
        at = self._clip_avatar_index(block_id)
        if at < 0:
            return []
        track, place = self._clip_track_place(block_id)
        number = self._clip_avatar_number(block_id)
        before = self._clip_edit_snapshot()
        self.clip_avatars = [e for n, e in enumerate(self.clip_avatars) if n != at]
        self.clip_sequence = [k for k in self.clip_sequence if k != block_id]
        self._clip_avatar_secs_before.pop(block_id, None)
        self._clip_keep_joins(
            clip_joins_vm.clean_joins(self.clip_block_joins, self._clip_tl_media())
        )
        self._clip_fit_overlays()
        gone = self._clip_effects_follow()
        self._clip_edit_changed(before)
        self.clip_edit_notice = self._clip_with_follow(
            self._clip_with_gone(clip_avatar_vm.REMOVED_LINE.format(n=number), gone)
        )
        return self._clip_removed(track, place)

    def _clip_avatar_set_seconds(
        self, block: str, seconds: int, *, side: str = "", say: bool = True
    ) -> bool:
        """The ONE way an avatar's seconds on the track change (its two bars and the keys):
        1 to 30 s and what the video's 60 s leave. The seconds are the SCREEN's — the server
        takes none; they are the time the avatar has to speak and how much text fits. With a
        text the block lasts what the text lasts (`block_seconds`), whatever these say."""
        entry = self._clip_avatar_entry(block)
        if not entry:
            return False
        current = clip_avatar_vm.seconds_of(entry)
        total = ai_block_vm.laid_seconds(self._clip_ai_segments())
        top = clip_avatar_vm.max_seconds(
            current, total, block_s=clip_avatar_vm.block_seconds(entry)
        )
        seconds = min(clip_avatar_vm.clamp_seconds(seconds), top)
        before = self._clip_edit_snapshot()
        self._clip_avatar_put(block, {**entry, "seconds": str(seconds)})
        said = self._clip_ai_fit_joins(block, side, seconds) if side else []
        self._clip_fit_overlays()
        self._clip_effects_follow()
        self._clip_edit_changed(before)
        if say:
            line = clip_avatar_vm.SECONDS_LINE.format(n=self._clip_avatar_number(block), s=seconds)
            self.clip_edit_notice = self._clip_with_follow(" ".join([line, *said]))
        return True

    def _clip_avatar_handle(self, block: str, what: str, number: float) -> None:
        """A bar of an avatar (`drop_clip_block`, from `assets/timeline-drag.js`): both bars
        set the block's whole seconds. Released at `number` ("start" / "end"), a key (`step`),
        Escape (`undo`) or the focus leaving the bar (`settle-…`)."""
        entry = self._clip_avatar_entry(block)
        if not entry or not math.isfinite(number):
            return
        seconds = clip_avatar_vm.seconds_of(entry)
        if what in ai_block_vm.HANDLE_RELEASE:
            self._clip_avatar_secs_before.pop(block, None)
            self._clip_avatar_set_seconds(block, round(number), side=what)
        elif what == ai_block_vm.HANDLE_STEP:
            self._clip_avatar_secs_before.setdefault(block, seconds)
            self._clip_avatar_set_seconds(block, round(number), say=False)
        elif what == ai_block_vm.HANDLE_UNDO:
            back = self._clip_avatar_secs_before.pop(block, None)
            if back is not None and back != seconds:
                self._clip_avatar_set_seconds(block, back)
        elif what in ai_block_vm.HANDLE_SETTLE:
            began = self._clip_avatar_secs_before.pop(block, None)
            before = self._clip_edit_snapshot()
            said = self._clip_ai_fit_joins(block, ai_block_vm.HANDLE_SETTLE[what], seconds)
            if said:
                self._clip_edit_changed(before)
            line = (
                [clip_avatar_vm.SECONDS_LINE.format(n=self._clip_avatar_number(block), s=seconds)]
                if began not in (None, seconds)
                else []
            )
            if line or said:
                self.clip_edit_notice = self._clip_with_follow(" ".join([*line, *said]))

    @rx.event
    def set_clip_avatar_script(self, block: str, text: str) -> None:
        """«Escribe lo que dirá tu avatar»: kept as typed, up to the server's ceiling; a new
        block that has no text yet takes its estimate as its seconds (never one it already
        has: the owner may have stretched it)."""
        entry = self._clip_avatar_entry(block)
        if not entry:
            return
        words = str(text or "")[: clip_avatar_vm.MAX_SECONDS * clip_avatar_vm.CHARS_PER_SECOND * 2]
        if words == entry.get("script", ""):
            return
        self._clip_notice_done()
        grown = {**entry, "script": words}
        if (
            not entry.get("script", "").strip()
            and words.strip()
            and entry.get("seconds") == str(clip_avatar_vm.SECONDS_DEFAULT)
        ):
            grown["seconds"] = str(clip_avatar_vm.start_seconds(words))
        self._clip_avatar_put(block, grown)

    @rx.event
    def set_clip_avatar_field(self, block: str, field: str, value: str) -> None:
        """«¿Cómo es tu presentador?» and the kind of avatar (an animated one is always the
        brand's in this PR: no checkbox, no upload)."""
        entry = self._clip_avatar_entry(block)
        if not entry or field not in ("prompt", "kind"):
            return
        value = str(value or "")
        if field == "kind" and not clip_avatar_kinds().get(value):
            return  # an unknown kind, or one whose switch is off
        self._clip_notice_done()
        self._clip_avatar_put(block, {**entry, field: value[:400]})

    @rx.event
    def step_clip_avatar_seconds(self, delta: int) -> None:
        """«− 1 s» / «+ 1 s» of the chosen avatar's panel: the time it has to speak."""
        block = self.clip_edit_block
        entry = self._clip_avatar_entry(block)
        if not entry:
            return
        step = 1 if int(delta) > 0 else -1
        self._clip_avatar_secs_before.pop(block, None)
        self._clip_avatar_set_seconds(block, clip_avatar_vm.seconds_of(entry) + step, side="end")

    @rx.event
    def give_clip_avatar_seconds(self) -> None:
        """«Darle {E} s» of the long-text warning: the time becomes what the text lasts,
        inside 30 s and what the video's 60 s leave."""
        block = self.clip_edit_block
        entry = self._clip_avatar_entry(block)
        if not entry:
            return
        total = ai_block_vm.laid_seconds(self._clip_ai_segments())
        give = clip_avatar_vm.give_seconds(entry, total)
        if give:
            self._clip_avatar_secs_before.pop(block, None)
            self._clip_avatar_set_seconds(block, give, side="end")

    @rx.event
    def choose_clip_avatar(self, uid: str) -> list[Any]:
        """The reason of «Crear» names an avatar: tapping it chooses that block."""
        block = clip_avatar_vm.token_of(str(uid))
        if self._clip_avatar_index(block) < 0:
            return []
        return list(self._clip_choose(block))

    @rx.event(background=True)
    async def load_clip_avatar_reads(self) -> None:
        """What «Agregar → Avatar» and «Crear» know of today's avatars (count, cap, the
        brand's own): read ONCE, free, and only with a kind of avatar on — with the switches
        off nothing is read (`clip_avatar_reads` returns before touching the database)."""
        async with self:
            if not self._clip_avatar_on():
                return
        ids = await self._session_ids()
        if ids is None:
            return
        tenant_id, brand_id, _ = ids
        reads = await asyncio.to_thread(clip_avatar_reads, tenant_id, brand_id)
        async with self:
            self._clip_avatar_used = reads.used
            self._clip_avatar_cap = reads.cap
            self._clip_avatar_brand_ready = reads.brand_ready
            self._clip_avatar_read = reads.read

    def _clip_avatar_placements(self) -> list[dict[str, Any]]:
        """The avatars for «Crear»: `ClipAvatarPlacement`'s fields in the timeline's order,
        each with the owner's stretches before it ([] without avatars on the timeline)."""
        entries = self._clip_avatar_entries()
        if not entries:
            return []
        _owner, places = clip_avatar_vm.split_segments(self._clip_edit_recipe().segments)
        return clip_avatar_vm.placements(entries, places)

    def _clip_avatar_effects(self) -> list[Any]:
        return list(self._clip_edit_recipe().effects)

    def _clip_avatar_problem(self) -> tuple[str, str]:
        """Why «Crear» cannot take the avatars yet — `(words, uid)`: the rules the server
        checks before it writes anything, said first and in its words ("" = none)."""
        entries = self._clip_avatar_entries()
        if not entries:
            return "", ""
        # each avatar's number on the track: the reasons name it, and tapping one chooses it
        numbers = {
            str(m["avatar"]): int(m.get("avatar_n") or 0)  # type: ignore[call-overload]
            for m in self._clip_tl_media()
            if m.get("kind") == clip_avatar_vm.KIND
        }
        for entry in entries:
            uid = str(entry["uid"])
            if not str(entry.get("script") or "").strip():
                return f"Escribe lo que dirá el avatar {numbers.get(uid, 1)}.", uid
        recipe = self._clip_edit_recipe()
        segments = tuple(recipe.segments)
        ai_plans = ai_block_vm.plans(self.clip_ai_parts, references=True)
        return clip_avatar_vm.track_problem(
            entries,
            segments,
            self._clip_avatar_effects(),
            enabled=clip_avatar_kinds(),
            brand_ready=self._clip_avatar_brand_ready,
            used=self._clip_avatar_used,
            cap=self._clip_avatar_cap,
            read=self._clip_avatar_read,
            ai_parts=bool(self._clip_ai_tokens()),
            extend_after=clip_avatar_vm.extend_follows_avatar(
                [{"key": s.key} for s in segments], ai_plans
            ),
            numbers=numbers,
        )

    @rx.var
    def clip_avatar_problem_uid(self) -> str:
        """The avatar «Crear»'s reason is about ("" = none, or not about one): the reason's
        button chooses that block (`choose_clip_avatar`)."""
        if not self.clip_avatars or not self._clip_avatar_on():
            return ""
        words, tone = self._clip_edit_problem()
        if not words or tone != "warn":
            return ""
        found = self._clip_avatar_problem()
        return found[1] if found[0] == words else ""

    def _clip_blocks_queue_off(self) -> str:
        """Why «Crear» is off with AI parts or avatars on the timeline while the generation
        queue is off ("" = it is not): with the queue off the server would make and charge
        them inline, so nothing is sent — the same words as `submit_parts_brief`."""
        blocks = bool(self._clip_ai_tokens()) or bool(self._clip_avatar_entries())
        return reel_parts_vm.QUEUE_OFF_TEXT if blocks and not parts_queue_on() else ""

    # -- ED-06 m-25026636 (PR 7): the plan's blocks on the track ----------------------

    def _clip_put_ops(self, ops: Sequence[Mapping[str, Any]]) -> tuple[int, int]:
        """`editor_idea_vm.editor_ops` put at the END of the track, in order — nothing
        that is there moves or goes (Deivid, P2 = A): each AI part a new entry with its
        token, each own photo or video a file of the Clip (a file already on the track
        is not put twice: the editor holds one block per file), each join on the block
        it enters. Returns (AI parts put, own blocks put). Kept at once, as every change."""
        order = self._clip_order_keys()
        parts = [dict(p) for p in self.clip_ai_parts]
        images = [dict(i) for i in self.clip_images]
        videos = [dict(v) for v in self.clip_videos]
        photo_seconds = dict(self.clip_photo_seconds)
        photo_turns = dict(self.clip_photo_turns)
        joins = dict(self.clip_block_joins)
        join_seconds = dict(self.clip_join_seconds)
        join_dirs = dict(self.clip_join_dirs)
        ai = own = 0
        for op in ops:
            kind = str(op.get("kind") or "")
            if kind == "ai":
                uid = ai_block_vm.new_uid(parts)
                block = ai_block_vm.token(uid)
                parts.append({"uid": uid, "plan": dict(op.get("plan") or {}), "desc_rev": 0})
                ai += 1
            else:
                block = str(op.get("key") or "")
                if not block or block in order:
                    continue
                item = {"key": block, "name": Path(block).name, "source": "upload"}
                if kind == "photo":
                    images.append({**item, "role": "product"})
                    if op.get("seconds"):
                        photo_seconds[block] = float(op["seconds"])
                    if op.get("rotate"):
                        photo_turns[block] = int(op["rotate"])
                else:
                    videos.append(item)
                own += 1
            order.append(block)
            join = op.get("join") or {}
            if join.get("kind") in clip_joins_vm.KINDS and join["kind"] != clip_joins_vm.CUT:
                joins[block] = str(join["kind"])
                if join.get("seconds"):
                    join_seconds[block] = float(join["seconds"])
                if join.get("direction"):
                    join_dirs[block] = str(join["direction"])
        self.clip_images = images
        self.clip_videos = videos
        self.clip_photo_seconds = photo_seconds
        self.clip_photo_turns = photo_turns
        self.clip_ai_parts = parts
        self.clip_sequence = order
        self.clip_join_seconds = join_seconds
        self.clip_join_dirs = join_dirs
        if clip_joins_vm.joins_enabled():
            self._clip_keep_joins(clip_joins_vm.clean_joins(joins, self._clip_tl_media()))
        return ai, own

    def _clip_lay_reel_blocks(self, ops: Sequence[Mapping[str, Any]]) -> bool:
        """«Hacer uno parecido» with `QUALIFY_CLIP_AI_PARTS` on (design D20): the reel's
        plan opens «Arma tu video» with its blocks already laid (`plan_blocks`), the reel
        itself only as the «Video de inspiración» card — never a block. False (nothing
        changes: today's list follows) without blocks or off the switch. The caller has
        checked that the piece is due (`_clip_reel_blocks_due`, before the wait's «ready»)."""
        if not ops or not ai_block_vm.switch_on():
            return False
        self.clip_videos = [v for v in self.clip_videos if v.get("source") != "reel"]
        self.clip_sequence = []
        self.clip_ai_parts = []
        self._clip_keep_joins({})
        self.clip_reel_blocks = True
        self.clip_edit_block = ""
        ai, own = self._clip_put_ops(ops)
        # m-25143223: a plan that stops before the reel's end says how much it follows
        cut = getattr(ops, "cut", None)
        self.clip_reel_cut = editor_idea_vm.reel_cut_card(cut)
        self._clip_left_out_reset()
        self._clip_say(editor_idea_vm.reel_line(ai, own, cut))
        return True

    def _clip_idea_track(self) -> ClipBlocks:
        """The track as the server's `ClipBlocks` (`after` of a proposal). Raises
        `ValidationError` while an own video is still being read (no length yet)."""
        return editor_idea_vm.track_blocks(
            self._clip_ai_segments() if self._clip_tl_media() else [],
            ai_block_vm.plans(self.clip_ai_parts),
        )

    def _reel_blocks_fell_back(self, step_key: str) -> None:
        """«Hacer uno parecido» could not lay the reel's plan as blocks (ED-06, UX review):
        the list of today comes with «Qué decir» back (3 steps → 4) — the owner stays on
        the same step BY ITS NAME, never by its number, and the list says why."""
        steps = [step for step, _views in self._gen_steps()]
        if step_key in steps:
            self.gen_step = steps.index(step_key)
        self.reel_parts_notice = editor_idea_vm.REEL_FALLBACK_LINE

    def _clip_add_idea(
        self, entries: Sequence[Mapping[str, Any]], provenance: dict[str, Any] | None
    ) -> tuple[bool, str]:
        """«Agregar → Pedir una idea» (Deivid P2 = A): Claude's parts (`propose_parts`, the
        card's entries) go at the END of the track as far as the caps let — 8 blocks, 6 AI
        parts, 60 s (`editor_idea_vm.fit_proposal`, the server's `blocks_from_plan`) —
        and the live line says how many went in and why not the rest. Free: nothing is
        created until «Crear». (placed?, the owner's line). Never half a plan: one Claude
        sent malformed, empty, or with what the editor cannot hold yet is `NOT_PLACED`."""
        if not self._clip_ai_on():
            return False, ""
        if not entries:
            return False, editor_idea_vm.NOT_PLACED
        try:
            plans = editor_idea_vm.plans_of(entries)
        except ValidationError:
            return False, editor_idea_vm.NOT_PLACED
        try:
            after = self._clip_idea_track()
        except ValidationError:
            # an own video still being read has no length yet: nothing is put half-way
            return False, editor_idea_vm.TRACK_NOT_READY_AFTER
        blocks, placed, reason = editor_idea_vm.fit_proposal(plans, after)
        if blocks is None:
            return False, editor_idea_vm.cap_text(reason) or editor_idea_vm.NOT_PLACED
        ops = editor_idea_vm.editor_ops(blocks, start=len(after.segments))
        if not ops:
            return False, editor_idea_vm.NOT_PLACED
        before = self._clip_edit_snapshot()
        self._clip_put_ops(ops)
        # TODO(PR 2, m-25129406): the brief carries it once `MediaInputs` takes
        # `parts_provenance` on a Clip (refused outside a video by parts today)
        self._clip_idea_provenance = dict(provenance) if provenance else None
        self._clip_edit_changed(before)
        line = editor_idea_vm.idea_line(len(plans), placed, reason)
        self._clip_say(line)
        return True, line

    def _clip_idea_off_reason(self) -> str:
        """Why «Pedir una idea» cannot put a part now ("" = it can), said BEFORE Claude is
        asked: the switches off, an own video still being read (UX review), the caps
        «Parte con IA» says before the choque — 8 blocks, 6 AI parts, 60 s (design D22) —,
        or nothing written yet about what the video is about (m-25026636: the button was
        left on with «Cuéntanos de qué trata…» under it)."""
        if not self._clip_ai_on():
            return ai_block_vm.refusal_text("switched_off")
        try:
            self._clip_idea_track()
        except ValidationError:
            return editor_idea_vm.TRACK_NOT_READY
        cap = ai_block_vm.add_reason(
            self._clip_ai_segments(), avatars=len(self._clip_avatar_entries())
        )
        if cap:
            return cap
        # the same test the proposal applies to what it sends (`clean_story`)
        return "" if parts_start_vm.clean_story(self.brief_topic) else editor_idea_vm.STORY_MISSING

    @rx.var
    def clip_idea_off(self) -> str:
        """`_clip_idea_off_reason` for «Proponerme las partes» in «Pedir una idea» ("" off
        the switches: the button is not drawn there)."""
        return self._clip_idea_off_reason() if self._clip_ai_on() else ""

    @rx.var
    def clip_topic_whole(self) -> str:
        """«Todo el video»'s line over an AI part's panel (design D21): the context in
        quotes, or «Cuenta de qué trata tu video: guía el texto.»."""
        return editor_idea_vm.whole_value(self.brief_topic)

    @rx.var
    def clip_topic_row(self) -> str:
        """The folded row with nothing chosen (design D21): «Tu video trata de: «…»», or
        «Cuenta de qué trata tu video: guía el texto.»."""
        return editor_idea_vm.row_text(self.brief_topic)

    @rx.var
    def clip_topic_said(self) -> bool:
        """Something is written: the row's button says «Cambiar», else «Escribir»."""
        return bool(editor_idea_vm.said_topic(self.brief_topic))

    @rx.event
    def finish_clip_idea(self) -> list[Any]:
        """The proposal is on the track (design 03C): «Pedir una idea»'s panel closes by
        itself and the focus goes back to what opened it; the live line stays."""
        if clip_editor_vm.flow_of(self.clip_edit_block) != clip_editor_vm.FLOW_IDEA:
            return []
        return self._clip_close_flow()

    def _clip_open_general(
        self, *field_ids: str, more: bool = False, address: bool = True
    ) -> list[Any]:
        """The general panel opened as the thing chosen (design D21): nothing else chosen,
        «Más opciones» unfolded when `more`, the focus on `field_ids`' first one drawn.
        `address` (on the editor's own step): its `?bloque=de-que-trata` replaces the
        chosen block's. «Editar» from another step passes False: it touches no block
        history at all (review) — the step's own entry is the way back."""
        was_open = self.clip_general_open
        # `_clip_choose`'s first event is the block's address: never emitted here (its
        # walk back would race the push, or leave the step through an inherited entry)
        events: list[Any] = list(self._clip_choose(""))[1:] if address else []
        if not address:
            self._clip_choose("")
        self.clip_general_open = True
        if more:
            self.rules_open = True
        if address and not was_open:
            # UX review P1: `?bloque=de-que-trata` — the phone's «atrás» closes it
            events.insert(0, self._clip_general_url(open_=True))
        if not was_open:
            self._clip_general_addressed = address
        events.append(rx.call_script(editor_idea_vm.focus_script(*field_ids)))
        return events

    @staticmethod
    def _clip_general_url(*, open_: bool) -> rx.event.EventSpec:
        """The general panel's address, as a block's (`clip_editor_vm.block_url_script`):
        pushed when it opens, walked back when «Listo» closes it."""
        slug = editor_idea_vm.GENERAL_SLUG if open_ else ""
        return rx.call_script(
            clip_editor_vm.block_url_script(clip_editor_vm.BLOCK_PARAM, slug, flow=False)
        )

    @rx.event
    def edit_clip_general(self) -> list[Any]:
        """The folded row's (or «Todo el video»'s) «Cambiar» / «Escribir» (design D6, D21):
        the general panel opens — no other sheet — with the focus on «¿De qué trata tu
        video?»."""
        return self._clip_open_general(editor_idea_vm.TOPIC_FIELD_ID)

    @rx.event
    def close_clip_general(self) -> list[Any]:
        """The general panel's «Listo»: back to the folded row (its address entry walked
        back), the focus on its button."""
        if not self.clip_general_open:
            return []
        self.clip_general_open = False
        # final review: only an address this panel pushed is walked back; opened from
        # «Editar» (no address of its own) the word is just dropped — never a
        # `history.back()` that would leave the step
        addressed = self._clip_general_addressed
        self._clip_general_addressed = False
        return [
            self._clip_general_url(open_=False)
            if addressed
            else rx.call_script(editor_idea_vm.release_address_script()),
            rx.call_script(editor_idea_vm.focus_script(editor_idea_vm.ROW_BUTTON_ID)),
        ]

    def _clip_general_leave_step(self, step: rx.event.EventSpec, *, old: int) -> Any:
        """«Siguiente», «Atrás» or the step bar with the general panel open (last review):
        it closes, and no history entry is left behind.

        - Opened with its own address (`?bloque=de-que-trata`, pushed on step 1) and the
          step changes: that entry BECOMES the next step's (`replaceState`, with the state
          `__qStepGo` would have pushed — `editor_idea_vm.replace_with_step_script`); the
          step's own script then finds the address already written and stacks nothing.
          «Atrás» from there walks back to step 1's own entry: no duplicate, no dead one.
        - Opened with its own address and the step does not change («Atrás» on step 1):
          its entry is walked back, as «Listo» does; no step script (nothing moves).
        - Opened without one («Editar», a reload): its word is dropped (`replaceState`)
          before the step's own entry is written, which then never inherits `qBloque`.

        Nothing open: `step` as it was."""
        if not self.clip_general_open:
            return step
        addressed = self._clip_general_addressed
        self.clip_general_open = False
        self._clip_general_addressed = False
        if not addressed:
            return [rx.call_script(editor_idea_vm.release_address_script()), step]
        if self._view_index() == old:
            return [self._clip_general_url(open_=False)]
        target = step_url(self._CREATE_ROUTE, self.create_step_n)
        return [rx.call_script(editor_idea_vm.replace_with_step_script(target)), step]

    @rx.var
    def clip_ai_on(self) -> bool:
        """«Agregar → Parte con IA» is offered (`QUALIFY_CLIP_AI_PARTS` on on «Arma tu
        video»). Off: nothing of ED-07 shows and the Clip is as before."""
        return self._clip_ai_on()

    @rx.var
    def clip_ai_add_off(self) -> bool:
        """«Parte con IA» off in «Agregar»: 8 blocks, 6 AI parts or 60 s already."""
        if not self._clip_ai_on():
            return True
        return (
            ai_block_vm.add_reason(
                self._clip_ai_segments(), avatars=len(self._clip_avatar_entries())
            )
            != ""
        )

    @rx.var
    def clip_seconds_bars_on(self) -> bool:
        """The timeline draws seconds bars: AI parts on, or a kind of avatar on."""
        return self._clip_ai_on() or self._clip_avatar_on()

    @rx.var
    def clip_avatar_add_off(self) -> bool:
        """«Agregar → Avatar» off: both kinds «Próximamente», or what `clip_tl_add_note` says
        (3 on this video, today's cap, 6 children of IA, 8 blocks, 60 s)."""
        if not self.clip_editor_shown or not any(clip_avatar_kinds().values()):
            return True
        return self._clip_avatar_add_off() != ""

    @rx.var
    def clip_avatar_soon(self) -> str:
        """«Próximamente», beside «Avatar», while no kind of avatar is switched on."""
        if self.clip_editor_shown and not any(clip_avatar_kinds().values()):
            return clip_avatar_vm.SOON
        return ""

    @rx.var
    def clip_avatar_chosen(self) -> dict[str, str]:
        """The chosen avatar's panel ({} when the chosen block is not one): its text with
        what fits in its seconds, the warning when the text lasts longer, and its who."""
        block = self.clip_edit_block
        entry = self._clip_avatar_entry(block)
        if not entry:
            return {}
        seconds = clip_avatar_vm.seconds_of(entry)
        script = str(entry.get("script") or "")
        need = clip_avatar_vm.estimate(script)
        long_text = bool(script.strip()) and need > seconds
        kind = str(entry.get("kind") or clip_avatar_vm.PRESENTER)
        enabled = clip_avatar_kinds()
        give = (
            clip_avatar_vm.give_seconds(entry, ai_block_vm.laid_seconds(self._clip_ai_segments()))
            if long_text
            else 0
        )
        return {
            "id": block,
            "name": clip_avatar_vm.name_of(self._clip_avatar_number(block)),
            "script": script,
            "key": f"{block}-{kind}",
            "seconds": str(seconds),
            "seconds_text": f"{seconds} s",
            "fit": clip_avatar_vm.fit_line(seconds),
            "used": clip_avatar_vm.USED_LINE.format(e=need, s=seconds) if script.strip() else "",
            "long": clip_avatar_vm.long_line(need) if long_text else "",
            "give": str(give) if give else "",
            "give_label": clip_avatar_vm.GIVE_LABEL.format(e=give) if give else "",
            "minus_off": "1" if seconds <= clip_avatar_vm.SECONDS_MIN else "",
            "plus_off": "1" if seconds >= clip_avatar_vm.SECONDS_MAX else "",
            "not_created": clip_avatar_vm.NOT_CREATED_LINE,
            "kind": kind,
            "kind_label": clip_avatar_vm.KIND_LABELS.get(kind, ""),
            "kind_help": clip_avatar_vm.KIND_HELP.get(kind, ""),
            "prompt": str(entry.get("prompt") or ""),
            "presenter": "1" if kind == clip_avatar_vm.PRESENTER else "",
            "both_kinds": "1" if all(enabled.get(k) for k in clip_avatar_vm.KINDS) else "",
            "brand_ready": "1" if self._clip_avatar_brand_ready else "",
        }

    @rx.var
    def clip_avatar_kind_rows(self) -> list[dict[str, str]]:
        """The kinds the chosen avatar can be (both switched on), the chosen one marked."""
        entry = self._clip_avatar_entry(self.clip_edit_block)
        if not entry:
            return []
        kind = str(entry.get("kind") or clip_avatar_vm.PRESENTER)
        return clip_avatar_vm.kind_rows(clip_avatar_kinds(), kind)

    @rx.var
    def clip_ai_chosen(self) -> dict[str, str]:
        """The chosen AI part's panel, in strings ({} = none chosen): its name, the full
        mode badge and why («Lo cambiaste tú.»), its description, its seconds control,
        «Video o audio tuyo», «Juntar con la siguiente», «Probar esta parte» and what
        the server would refuse of it, in the contract's words."""
        block = self.clip_edit_block
        if not block or not ai_block_vm.is_token(block) or not self._clip_ai_on():
            return {}
        media = self._clip_tl_media()
        spot = next((n for n, m in enumerate(media) if m["id"] == block), -1)
        if spot < 0:
            return {}
        item = media[spot]
        plan = self._clip_ai_plan(block)
        number = int(item.get("ai_n") or 1)  # type: ignore[call-overload]
        badge = ai_block_vm.mode_badge(plan, has_product=self._clip_has_product())
        segments = self._clip_ai_segments()
        seconds = ai_block_vm.clamp_seconds(plan.get("seconds"))
        control = ai_block_vm.seconds_control(seconds, ai_block_vm.laid_seconds(segments))
        entry_at = int(item.get("entry") or 0)  # type: ignore[call-overload]
        block_at = clip_joins_vm.segment_ids(media).index(block)
        problems = ai_block_vm.problems_of(self._clip_ai_problems(), entry_at, block_at)
        after = media[spot + 1] if spot + 1 < len(media) else None
        merge = ai_block_vm.merge_shown(plan)
        merge_reason = (
            ai_block_vm.merge_needs_ai_next(None if after is None else str(after.get("kind")))
            if merge
            else ""
        )
        try_line, try_reason = ai_block_vm.try_line(
            plan,
            previews_left=self.previews_left,
            previews_quota=self.previews_quota if self.creations_left >= 0 else 0,
            renews=self.creations_renews,
        )
        if not ai_block_vm.AI_TRY_BUILT:
            try_reason = ai_block_vm.TRY_OFF_LINE  # the free try of one part: not wired yet
        refs_problem = clip_refs_vm.part_problem(self._clip_refs_plan(), entry_at)
        return {
            "id": block,
            # the description field's key: a new revision (a join) shows the new words
            "desc_key": f"{block}-{self._clip_ai_desc_rev(block)}",
            "name": ai_block_vm.ai_part_name(number),
            "mode": badge["mode"],
            "full": badge["full"],
            "mode_icon": ai_block_vm.MODE_ICONS.get(badge["mode"], "wand-sparkles"),
            "reason": badge["reason"],
            "changed": badge["changed"],
            "back_to": badge["back_to"],
            "back_label": badge["back_label"],
            "not_created": ai_block_vm.NOT_CREATED_LINE,
            # ux review: without a reel the way is a fact (the badge and these lines)
            "from_reel": "1" if plan.get("analysis_id") else "",
            "mode_fact": ai_block_vm.mode_fact(has_product=self._clip_has_product()),
            "mode_help": ai_block_vm.NO_REEL_MODE_TEXT,
            "description": str(plan.get("description") or ""),
            "missing": ""
            if str(plan.get("description") or "").strip()
            else ai_block_vm.missing_description_line(number),
            "seconds": control["value"],
            "seconds_text": control["text"],
            "seconds_help": control["help"],
            "minus_reason": control["minus_reason"],
            "plus_reason": control["plus_reason"],
            "seconds_note": control["note"],
            # m-25142725: what it looks at is the reference tracks' («Lo que la IA mira
            # aquí»); over the model's cap, the contract's words
            "refs_problem": refs_problem,
            # Deivid (option A): said before «Quitar», only when it has some
            "refs_go": clip_refs_vm.GO_WITH_PART if self._clip_ref_whole_under(block) else "",
            "merge_shown": "1" if merge else "",
            "merge_reason": merge_reason or self.clip_ai_merge_error,
            "try_line": try_line,
            "try_reason": try_reason,
            "problem": " ".join(problems),
        }

    @rx.var
    def clip_ai_options(self) -> list[dict[str, str]]:
        """«¿Cómo la hacemos?» of the chosen AI part: the three ways, the one chosen and
        why each that cannot be chosen is off (`ai_block_vm.mode_options`)."""
        block = self.clip_edit_block
        if not ai_block_vm.is_token(block) or not self._clip_ai_on():
            return []
        segments = self._clip_ai_segments()
        at = next(
            (n for n, s in enumerate(segments) if s.get("key") == self._clip_ai_key(block)), -1
        )
        if at < 0:
            return []
        plan = self._clip_ai_plan(block)
        plan_entry = self._clip_ai_index(block)
        rows = ai_block_vm.mode_options(
            {"plan": plan, "person": False, "reason": ""},
            segments,
            ai_block_vm.plans(self.clip_ai_parts),
            at,
            extend_on=part_extend_available(),
            has_product=self._clip_has_product(),
            images=self._clip_ai_ref_photos(at_entry=plan_entry),
        )
        for row in rows:
            row["icon"] = ai_block_vm.MODE_ICONS[row["mode"]]
        return rows

    def _clip_ai_key(self, block_id: str) -> str:
        """The recipe key (`ai_part:<n>`) of the AI part `block_id` names ("" = none)."""
        at = self._clip_ai_index(block_id)
        return ai_block_vm.ai_part_key(at) if at >= 0 else ""

    def _clip_ai_ref_photos(self, *, at_entry: int) -> list[dict[str, str]]:
        """The photos under the AI part `at_entry` on «Fotos de referencia» (m-25142725),
        as `mode_options` reads a part's photos."""
        plan_now = self._clip_refs_plan()
        part = next((p for p in plan_now["parts"] if int(p["entry"]) == at_entry), None)
        by_uid = {str(i.get("uid")): i for i in self.clip_refs}
        return [
            {"key": str(k)}
            for uid in (part or {}).get("uses", {}).get("photo", ())
            for k in by_uid.get(uid, {}).get("keys") or ()
        ]

    @rx.event
    def set_clip_ai_mode(self, mode: str) -> None:
        """«¿Cómo la hacemos?»: a way that can be chosen now — leaving «Nueva» drops its
        «Video o audio tuyo» (`with_mode`); back to the rule's proposal, «Lo cambiaste
        tú.» goes."""
        block = self.clip_edit_block
        option = next((o for o in self.clip_ai_options if o["mode"] == mode), None)
        if option is None or option["reason"] or option["chosen"]:
            return
        number = self._clip_ai_number(block)
        self._clip_notice_done()
        before = self._clip_refs_plan()
        self._clip_ai_put(block, ai_block_vm.with_owner_mode(self._clip_ai_plan(block), mode))
        self.clip_edit_notice = self._clip_mode_said(ai_block_vm.mode_line(number, mode), before)

    def _clip_mode_said(self, line: str, before: Mapping[str, Any]) -> str:
        """The mode's own line, then (m-25142725, plegar §3) a video or audio of the part
        no longer used — after that line without saying the way twice (UX review)."""
        ignored = clip_refs_vm.mode_ignored_line(
            self.clip_refs,
            before,
            self._clip_refs_plan(),
            self._clip_refs_total(),
            short=bool(line),
        )
        return f"{line} {ignored}" if line and ignored else line or ignored

    @rx.event
    def set_clip_ai_description(self, block: str, text: str) -> None:
        """«¿Qué pasa en esta parte?» of the AI part `block` — the field names its own
        part (review: a debounced value may arrive after another part was chosen, and
        must never land there); a part no longer there is ignored. Kept after a pause
        while typing and when the field is left, as typed, and sent trimmed
        (`ai_block_vm.plans`); the live line speaks once the words really changed."""
        plan = self._clip_ai_plan(block)
        if not plan:
            return
        words = str(text or "")[:PART_DESCRIPTION_MAX]
        if words == str(plan.get("description") or ""):
            return
        changed = words.strip() != str(plan.get("description") or "").strip()
        self._clip_notice_done()
        self._clip_ai_put(block, {**plan, "description": words})
        if changed:
            self.clip_edit_notice = ai_block_vm.DESCRIPTION_LINE.format(
                n=self._clip_ai_number(block)
            )

    @rx.event
    def step_clip_ai_seconds(self, delta: int) -> None:
        """«− 1 s» / «+ 1 s»: whole seconds, 1 to 10, never past 60 s (its reason says
        why one is off); the texts and effects past the new end come in."""
        block = self.clip_edit_block
        row = self.clip_ai_chosen
        if not row:
            return
        step = 1 if int(delta) > 0 else -1
        if (step > 0 and row["plus_reason"]) or (step < 0 and row["minus_reason"]):
            return
        self._clip_ai_secs_before.pop(block, None)
        self._clip_ai_set_seconds(block, int(row["seconds"]) + step, side="end")

    def _clip_ai_set_seconds(
        self,
        block: str,
        seconds: int,
        *,
        side: str = "",
        handles: bool = False,
        say: bool = True,
    ) -> bool:
        """The ONE way the whole seconds of an AI part change (m-25205615): «− 1 s» /
        «+ 1 s» of its panel and the two bars of the timeline both come here. Kept inside
        1 s and the most it may last now (10 s, or what the video's 60 s leave); the texts
        and effects past the new end come in; the references and what comes after follow.
        `side` ("start" / "end"): the joins are judged now — the one on that side goes
        to «Corte» first when a transition no longer fits; "" leaves them (the keys of a
        bar: they are judged when the focus leaves it). `handles`: the change comes from a
        bar — refused for a part already created — and says the bars' live line; `say`
        False leaves the live line alone (the keys: it is said when the focus leaves)."""
        plan = self._clip_ai_plan(block)
        if not plan or (handles and not ai_block_vm.seconds_editable(self._clip_ai_state(block))):
            return False
        current = ai_block_vm.clamp_seconds(plan.get("seconds"))
        top = ai_block_vm.max_seconds(current, ai_block_vm.laid_seconds(self._clip_ai_segments()))
        seconds = min(ai_block_vm.clamp_seconds(seconds), top)
        before = self._clip_edit_snapshot()
        self._clip_ai_put(block, ai_block_vm.with_seconds(plan, seconds))
        said = self._clip_ai_fit_joins(block, side, seconds) if side else []
        self._clip_fit_overlays()
        self._clip_effects_follow()
        self._clip_edit_changed(before)
        if not say:
            return True
        number = self._clip_ai_number(block)
        line = (
            self._clip_ai_handles_line(block, seconds)
            if handles
            else ai_block_vm.seconds_line(number, seconds)
        )
        self.clip_edit_notice = self._clip_with_follow(" ".join([line, *said]))
        return True

    def _clip_ai_state(self, block_id: str) -> str:
        """The creation state of the AI part `block_id` names ("" = not created: the
        only state a part has today; a created one will carry its `PartState` here)."""
        at = self._clip_ai_index(block_id)
        return str(self.clip_ai_parts[at].get("state") or "") if at >= 0 else ""

    def _clip_ai_handles_line(self, block: str, seconds: int) -> str:
        """The bars' live line for the part `block`: it says the blocks after it slid only
        when it is not the last block of the video."""
        media = self._clip_tl_media()
        last = bool(media) and media[-1]["id"] == block
        return ai_block_vm.handles_line(self._clip_ai_number(block), seconds, last=last)

    def _clip_ai_fit_joins(self, block_id: str, side: str, seconds: int) -> list[str]:
        """What is on the timeline NOW decides (the owner's drop, or the focus leaving a
        bar): while a transition into the AI part or into the block after it no longer
        fits its seconds (`clip_joins_vm.room_problems`, the server's rule), one goes to
        «Corte» — first the one on the side of the bar that moved — and the line says so.
        Returns those lines ([] = everything still fits)."""
        said: list[str] = []
        blends = (clip_joins_vm.FADE, clip_joins_vm.WIPE)
        while self.clip_block_joins:
            media = self._clip_tl_media()
            ids = clip_joins_vm.segment_ids(media)
            if block_id not in ids:
                break
            at = ids.index(block_id)
            if at not in clip_joins_vm.room_problems(clip_editor_vm.timeline_segments(media)):
                break
            after = ids[at + 1] if at + 1 < len(ids) else ""
            order = (block_id, after) if side == "start" else (after, block_id)
            pick = next(
                (j for j in order if j and self.clip_block_joins.get(j) in blends),
                "",
            )
            if not pick:
                break
            kind = self.clip_block_joins[pick]
            other = ids[at - 1] if pick == block_id else pick
            place = next((n for n, m in enumerate(media) if m["id"] == other), 0)
            label = timeline_vm.media_label(media[place], place + 1)
            self._clip_keep_joins({k: v for k, v in self.clip_block_joins.items() if k != pick})
            said.append(
                ai_block_vm.join_cut_line(
                    ai_block_vm.the_block(label), seconds, clip_joins_vm.LABELS[kind].lower()
                )
            )
        return said

    # -- m-25205615 D9 P1 = B (2026-12-19): the START bar moves the border with the block
    #    before it ---------------------------------------------------------------------------

    def _clip_ai_edge_info(
        self, media: list[dict[str, object]], at: int
    ) -> tuple[dict[str, Any] | None, str]:
        """The block before the AI part at `at` of `media`, as the start bar sees it:
        `(edge, "")` when it can give or take whole seconds (a photo 1-5 s, a part not created
        yet 1-10 s, a piece of the own video inside its material at its speed), `(None, why)`
        when the bar is off (a part already created, an avatar, a video not measured…), and
        `(None, "")` for the first block, whose start bar keeps changing the seconds."""
        if at <= 0 or at >= len(media):
            return None, ""
        prev = media[at - 1]
        kind, pid = str(prev.get("kind") or ""), str(prev["id"])
        label = timeline_vm.media_label(prev, at)  # `at`: the block before's place, from 1
        if kind == "photo":
            now = float(prev.get("dur") or clip_photos_vm.DEFAULT_SECONDS)  # type: ignore[arg-type]
            low, high = float(timeline_vm.PHOTO_MIN_S), float(timeline_vm.PHOTO_MAX_S)
            return ai_block_vm.edge_data("photo", pid, now, low, high, label), ""
        if kind == ai_block_vm.TL_KIND:
            if not ai_block_vm.seconds_editable(self._clip_ai_state(pid)):
                return None, ai_block_vm.edge_off(ai_block_vm.EDGE_OFF_CREATED, label)
            now = float(ai_block_vm.clamp_seconds(self._clip_ai_plan(pid).get("seconds")))
            low, high = float(ai_block_vm.SECONDS_MIN), float(ai_block_vm.SECONDS_MAX)
            return ai_block_vm.edge_data("ai", pid, now, low, high, label), ""
        if kind == "video" and self._clip_can_cut():
            own = self._clip_edit_key()
            key, index = clip_editor_vm.piece_of(pid)
            pieces = self._clip_pieces()
            if own and key == own and 0 <= index < len(pieces):
                start, end, speed = pieces[index]
                low_s, high_s = clip_editor_vm.trim_bounds(
                    edge="end",
                    start=start,
                    end=end,
                    length=self.clip_source_seconds,
                    speed=speed,
                )
                step = speed if speed > 0 else 1.0
                return (
                    ai_block_vm.edge_data(
                        "video",
                        pid,
                        (end - start) / step,
                        (low_s - start) / step,
                        (high_s - start) / step,
                        label,
                    ),
                    "",
                )
        # m-25112921: an avatar lasts what its text lasts — its own words, the pattern of #944
        template = (
            ai_block_vm.EDGE_OFF_AVATAR
            if label.startswith("Avatar")
            else ai_block_vm.EDGE_OFF_OTHER
        )
        return None, ai_block_vm.edge_off(template, label)

    def _clip_ai_at(self, block: str) -> int:
        """The place of the AI part `block` among «Fotos y videos» (-1 = not there)."""
        return next((n for n, m in enumerate(self._clip_tl_media()) if m["id"] == block), -1)

    def _clip_ai_edge(self, block: str, want: int, *, step: bool = False) -> bool:
        """D9 P1 = B: the START bar of the AI part `block`, not created yet, asks for `want`
        seconds. The part takes them from the block before it (or gives them back): ONE
        change for both, decided HERE from the state — never from what the script said: the
        part stays in 1-10 s, the block before inside its own limits (a photo 1-5 s, another
        part not created 1-10 s, a piece of the own video inside its material). What comes
        after does not move and the total stays. The joins are judged now; with `step` (a
        key) they are judged when the focus leaves. Whether anything changed."""
        plan = self._clip_ai_plan(block)
        if not plan or not ai_block_vm.seconds_editable(self._clip_ai_state(block)):
            return False
        media = self._clip_tl_media()
        at = next((n for n, m in enumerate(media) if m["id"] == block), -1)
        if at <= 0:
            # the first block has nobody to take seconds from: it grows on its right, as before
            return self._clip_ai_set_seconds(
                block, want, side="" if step else "start", handles=True, say=not step
            )
        edge, off = self._clip_ai_edge_info(media, at)
        if edge is None:
            if step and off:  # an arrow on a bar that is off: the reason is said, not only shown
                self.clip_edit_notice = off
            return False
        seconds = ai_block_vm.clamp_seconds(plan.get("seconds"))
        gain = ai_block_vm.edge_gain(seconds, int(want), edge)
        if not gain:
            return False
        self._clip_ref_change_starts()
        before = self._clip_edit_snapshot()
        prev = media[at - 1]
        pid, kind = str(prev["id"]), str(prev.get("kind") or "")
        now = float(edge["len"])
        if kind == "photo":
            self.clip_photo_seconds = clip_photos_vm.with_seconds(
                self.clip_photo_seconds, pid, now - gain
            )
        elif kind == ai_block_vm.TL_KIND:
            other = self._clip_ai_plan(pid)
            self._clip_ai_put(pid, ai_block_vm.with_seconds(other, round(now - gain)))
        else:
            _key, index = clip_editor_vm.piece_of(pid)
            pieces = [list(p) for p in self._clip_pieces()]
            speed = float(pieces[index][2]) or 1.0
            pieces[index][1] = round(float(pieces[index][1]) - gain * speed, 2)
            self._clip_store_pieces(pieces)
            # as `_clip_trim`: the trim the border made wins — back to normal speed keeps it,
            # never the stretch from before the speed-up
            self.clip_trim_hint_seen = True
            self.clip_speed_refused = ""
            self._clip_fast_before = {}
        new = seconds + gain
        self._clip_ai_put(block, ai_block_vm.with_seconds(plan, new))
        said = [] if step else self._clip_ai_fit_edge_joins(block, new)
        # (the settle after keys judges the joins; `_clip_ai_edge_line` names the block before)
        self._clip_fit_overlays()
        self._clip_effects_follow()
        self._clip_edit_changed(before)
        self._clip_refs_sync()
        if not step:  # a key says its line once, when the focus leaves (as the old way)
            label = timeline_vm.media_label(prev, at)
            line = ai_block_vm.edge_line(
                self._clip_ai_number(block), new, ai_block_vm.the_block(label), now - gain
            )
            self.clip_edit_notice = self._clip_with_follow(" ".join([line, *said]))
        return True

    def _clip_ai_edge_line(self, block: str, seconds: int) -> str:
        """The live line after the border moved: the part and the block before it, as they
        are now."""
        media = self._clip_tl_media()
        at = next((n for n, m in enumerate(media) if m["id"] == block), -1)
        if at <= 0:
            return self._clip_ai_handles_line(block, seconds)
        prev = media[at - 1]
        label = timeline_vm.media_label(prev, at)
        return ai_block_vm.edge_line(
            self._clip_ai_number(block),
            seconds,
            ai_block_vm.the_block(label),
            timeline_vm.media_length(prev),  # type: ignore[arg-type]
        )

    def _clip_ai_fit_edge_joins(self, block: str, seconds: int) -> list[str]:
        """The joins after the border moved: the part's own (`_clip_ai_fit_joins`, on its
        start side) and the block before's, on its end side."""
        said = self._clip_ai_fit_joins(block, "start", seconds)
        media = self._clip_tl_media()
        at = next((n for n, m in enumerate(media) if m["id"] == block), -1)
        if at > 0:
            prev = media[at - 1]
            length = int(round(timeline_vm.media_length(prev)))  # type: ignore[arg-type]
            said += self._clip_ai_fit_joins(str(prev["id"]), "end", length)
        return said

    def _clip_ai_handle(self, block: str, what: str, number: float) -> None:
        """A bar of an AI part not created yet (`drop_clip_block`, from
        `assets/timeline-drag.js`): released at `number` seconds ("start" / "end"), a key
        (`step`: the seconds it takes the bar to), Escape (`undo`) or the focus leaving it
        (`settle-…`)."""
        plan = self._clip_ai_plan(block)
        # review: a part already created has no seconds bars; a number that is not one
        # (nan, inf) is no position
        if not plan or not ai_block_vm.seconds_editable(self._clip_ai_state(block)):
            return
        if not math.isfinite(number):
            return
        seconds = ai_block_vm.clamp_seconds(plan.get("seconds"))
        if what in (ai_block_vm.HANDLE_EDGE, ai_block_vm.HANDLE_EDGE_STEP) or (
            what == "start" and self._clip_ai_at(block) > 0
        ):
            # D9 P1 = B: a start bar of a part with a block before it — one change for both
            step = what == ai_block_vm.HANDLE_EDGE_STEP
            had = block in self._clip_ai_secs_before
            if step:  # the focus leaving says the line once (`settle-start`)
                self._clip_ai_secs_before.setdefault(block, seconds)
            else:
                self._clip_ai_secs_before.pop(block, None)
            if not self._clip_ai_edge(block, round(number), step=step) and step and not had:
                # nothing changed (a bar that is off, a limit): nothing is left stored
                self._clip_ai_secs_before.pop(block, None)
        elif what in ai_block_vm.HANDLE_RELEASE:
            self._clip_ai_secs_before.pop(block, None)
            self._clip_ai_set_seconds(block, round(number), side=what, handles=True)
        elif what == ai_block_vm.HANDLE_STEP:
            self._clip_ai_secs_before.setdefault(block, seconds)
            # the script says where the key takes the bar (whole seconds), never how far:
            # a key heard twice cannot add up twice
            self._clip_ai_set_seconds(block, round(number), handles=True, say=False)
        elif what == ai_block_vm.HANDLE_UNDO:
            back = self._clip_ai_secs_before.pop(block, None)
            # Escape says its line once when it really changes the seconds (the settle that
            # follows finds `began` gone, so it does not repeat it); nothing to undo = silent
            if back is not None and back != seconds:
                self._clip_ai_set_seconds(block, back, handles=True)
        elif what in ai_block_vm.HANDLE_SETTLE:
            # the focus left the bar: the joins are judged now, like the release of a drag
            # (undo and preview follow), and the live line of the keys is said once
            began = self._clip_ai_secs_before.pop(block, None)
            before = self._clip_edit_snapshot()
            side = ai_block_vm.HANDLE_SETTLE[what]
            said = (
                self._clip_ai_fit_edge_joins(block, seconds)
                if side == "start" and self._clip_ai_at(block) > 0
                else self._clip_ai_fit_joins(block, side, seconds)
            )
            if said:
                self._clip_edit_changed(before)
            lines = []
            if began not in (None, seconds):
                lines.append(
                    self._clip_ai_edge_line(block, seconds)
                    if side == "start" and self._clip_ai_at(block) > 0
                    else self._clip_ai_handles_line(block, seconds)
                )
            if lines or said:
                self.clip_edit_notice = self._clip_with_follow(" ".join([*lines, *said]))

    def _clip_ai_next_id(self, block_id: str) -> str:
        """The id of the AI part right after `block_id` on the timeline ("" = none, or
        not an AI part)."""
        media = self._clip_tl_media()
        spot = next((n for n, m in enumerate(media) if m["id"] == block_id), -1)
        if not 0 <= spot < len(media) - 1:
            return ""
        after = media[spot + 1]
        return str(after["id"]) if after.get("kind") == ai_block_vm.TL_KIND else ""

    @rx.event(background=True)
    async def merge_clip_ai_part(self) -> None:
        """«Juntar con la siguiente» on a short AI part of a reel with another AI part
        right after it: today's rule decides (`part_editor_provider.merge_entries` →
        `parts_plan.merge_short_part`, the reel's analysis read off the event loop); the
        joined part takes the first one's place and the next one goes. Refused, its
        words show in the panel. Review: once the rule answered, nothing is joined unless
        both parts are still side by side and unchanged."""
        async with self:
            block = self.clip_edit_block
            row = self.clip_ai_chosen
            if not row or not row.get("merge_shown") or row.get("merge_reason"):
                return
            following_id = self._clip_ai_next_id(block)
            current = {"plan": self._clip_ai_plan(block)}
            following = {"plan": self._clip_ai_plan(following_id)} if following_id else None
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(auth.session_tenant_id)
        if tenant_id is None:
            return
        try:
            entry, reason = await asyncio.to_thread(
                part_editor_provider.merge_entries, tenant_id, current, following
            )
        except (OSError, SQLAlchemyError, ValueError) as exc:
            logger.warning("ai part merge read failed (%s)", type(exc).__name__)
            entry, reason = None, part_editor_vm.MERGE_UNAVAILABLE_TEXT
        async with self:
            if (
                self.clip_edit_block != block
                or following is None
                or self._clip_ai_next_id(block) != following_id
                or self._clip_ai_plan(block) != current["plan"]
                or self._clip_ai_plan(following_id) != following["plan"]
            ):
                return  # moved, removed or changed meanwhile: nothing is joined
            if entry is None:
                self.clip_ai_merge_error = reason
                return
            self._clip_ai_apply_merge(block, following_id, dict(entry["plan"]))

    def _clip_ai_apply_merge(self, block: str, following_id: str, plan: dict[str, Any]) -> None:
        """The joined part takes `block`'s place and the next one (`following_id`) goes.
        Its description is the server's now: its revision goes up, so the panel's field
        (uncontrolled, keyed by id and revision) shows the joined words."""
        number = self._clip_ai_number(block)
        before = self._clip_edit_snapshot()
        # m-25142725: the next part's references stay under the joined one — those past
        # its end (two parts of 6 s join into one of 10 s) are cut to it
        theirs = self._clip_ref_whole_under(following_id)
        self._clip_ai_put(block, plan, described=True)
        gone = self._clip_ai_index(following_id)
        self.clip_ai_parts = [p for n, p in enumerate(self.clip_ai_parts) if n != gone]
        self.clip_sequence = [k for k in self.clip_sequence if k != following_id]
        self.clip_ai_merge_error = ""
        self._clip_keep_joins(
            clip_joins_vm.clean_joins(self.clip_block_joins, self._clip_tl_media())
        )
        self._clip_effects_follow()
        self._clip_edit_changed(before)
        joined = next((sp for sp in self._clip_ai_spans() if sp["id"] == block), None)
        if theirs and joined is not None:
            self._clip_refs_store(
                clip_refs_vm.fit_into(self.clip_refs, theirs, (joined["start"], joined["end"]))
            )
        seconds = ai_block_vm.clamp_seconds(plan.get("seconds"))
        self.clip_edit_notice = self._clip_with_follow(ai_block_vm.merged_line(number, seconds))

    # -- m-25143223 (PR B): «Ver qué quedó fuera» -----------------------------------------

    def _clip_left_out_reset(self) -> None:
        """Nothing of «Lo que quedó fuera del reel» rides on: a read still running is
        dropped at its end (the token moves)."""
        self._clip_left_out_spans = []
        self._clip_left_out_target = ""
        self._clip_left_out_token += 1
        self.clip_left_out_phase = ""
        self.clip_left_out_said = ""
        self.clip_left_out_error = ""
        self.clip_left_out_problems = []
        self.clip_left_out_busy = False
        self._clip_left_out_epoch += 1  # a swap still running changes nothing

    def _clip_left_out_analysis(self) -> UUID | None:
        """The reel's analysis the laid plan came from (the server-held id)."""
        try:
            return UUID(self.reel_analysis_id) if self.reel_analysis_id else None
        except ValueError:
            return None

    def _clip_left_out_live(self) -> bool:
        """«Ver qué quedó fuera» is offered (Deivid 2026-11-27, option A): the AI parts on
        (`QUALIFY_CLIP_AI_PARTS`, read now, as the server does), the reel's plan laid as
        blocks and cut short of the reel (`clip_reel_cut`). Off: nothing of it shows."""
        return (
            self.clip_reel_blocks
            and self.clip_reel_cut != ""
            and self._clip_left_out_analysis() is not None
            and self._clip_ai_on()
        )

    def _clip_left_out_part(self, block_id: str) -> bool:
        """`block_id` is an AI part on the timeline now that comes from THIS reel."""
        if not ai_block_vm.is_token(block_id) or self._clip_ai_number(block_id) <= 0:
            return False
        raw = str(self._clip_ai_plan(block_id).get("analysis_id") or "")
        try:
            return bool(raw) and UUID(raw) == self._clip_left_out_analysis()
        except ValueError:
            return False

    def _clip_left_out_parts(self) -> list[tuple[str, int]]:
        """The Clip's AI parts that come from THIS reel, `(block id, n)` in track order."""
        return [
            (str(item["id"]), int(item.get("ai_n") or 0))  # type: ignore[call-overload]
            for item in self._clip_tl_media()
            if item.get("kind") == ai_block_vm.TL_KIND and self._clip_left_out_part(str(item["id"]))
        ]

    def _clip_left_out_aim(self) -> str:
        """The AI part a stretch would replace: the one chosen while it is still a part of
        the reel, else the only one when there is exactly one, else "" (step 1 asks)."""
        return left_out_vm.aimed_part(self._clip_left_out_target, self._clip_left_out_parts())

    def _clip_left_out_target_n(self) -> int:
        """«Parte con IA n»'s n of the part a stretch would replace (0 = none chosen)."""
        aim = self._clip_left_out_aim()
        return self._clip_ai_number(aim) if aim else 0

    def _clip_left_out_entries(self, skip: int = -1) -> list[VideoPartPlan]:
        """The Clip's AI entries as the contract reads them, but the one at `skip` (the
        part being replaced: `span_entry` takes the Clip WITHOUT it)."""
        out: list[VideoPartPlan] = []
        for at, plan in enumerate(ai_block_vm.plans(self.clip_ai_parts, references=True)):
            if at == skip:
                continue
            try:
                out.append(VideoPartPlan.model_validate(plan))
            except ValidationError:
                continue
        return out

    def _clip_left_out_blocks(self) -> ClipBlocks | None:
        """The track as the server's `ClipBlocks` (None while an own video has no length
        yet, or the editor holds what the type refuses)."""
        try:
            return editor_idea_vm.track_blocks(
                self._clip_ai_segments(), ai_block_vm.plans(self.clip_ai_parts, references=True)
            )
        except (ValidationError, ValueError, TypeError):
            return None

    def _clip_left_out_request(self) -> tuple[int, UUID, tuple[str, ...], Any] | None:
        """What the next read asks — (token, analysis, products, the Clip as it is NOW) —
        or None off the switch. Never an old id: every answer replaces the last one."""
        analysis_id = self._clip_left_out_analysis()
        if analysis_id is None or not self._clip_left_out_live():
            return None
        self._clip_left_out_token += 1
        self.clip_left_out_phase = "loading"
        blocks = self._clip_left_out_blocks()
        used: Any = blocks if blocks is not None else self._clip_left_out_entries()
        return self._clip_left_out_token, analysis_id, (self.brief_product_ref,), used

    def _clip_left_out_store(self, token: int, spans: list[dict[str, Any]] | None) -> None:
        """The read's answer, unless another request came after it."""
        if token != self._clip_left_out_token:
            return
        if spans is None:
            self._clip_left_out_spans = []
            self.clip_left_out_phase = "error"
            return
        self._clip_left_out_spans = [dict(s) for s in spans]
        self.clip_left_out_phase = "ready"

    def _clip_open_left_out(self, target: str, *, opener: str = "") -> list[Any]:
        """The side panel on «Lo que quedó fuera del reel», aimed at `target` when it is
        an AI part of the reel ("" = none: step 1 asks which, or the only one is taken),
        and the list read again. `opener`: what the focus goes back to when it closes (an
        element id, or a timeline block's id — `FLOW_FOCUS_SCRIPT`)."""
        if not self._clip_left_out_live():
            return []
        aimed = target if self._clip_left_out_part(target) else ""
        events = self._clip_open_flow(clip_editor_vm.FLOW_LEFT_OUT, opener=opener)
        self._clip_left_out_target = aimed
        self.clip_left_out_said = ""
        self.clip_left_out_error = ""
        self.clip_left_out_problems = []
        self.clip_left_out_phase = "loading"
        self.clip_left_out_busy = False  # review: never stuck off from an earlier swap
        events.append(CreativeState.load_clip_left_out)
        return events

    @rx.event
    def open_clip_left_out(self) -> list[Any]:
        """The «Video de inspiración» card's «Ver qué quedó fuera»: the list, aimed at the
        AI part chosen if it comes from the reel; closed, the focus goes back to it."""
        return self._clip_open_left_out(self.clip_edit_block, opener=left_out_vm.OPEN_ID)

    @rx.event
    def open_clip_left_out_for_part(self) -> list[Any]:
        """The chosen AI part's «Cambiar por otro tramo del reel»: the list, aimed at it;
        closed, the focus goes back to that part's block on the timeline."""
        block = self.clip_edit_block
        if not self._clip_left_out_part(block):
            return []
        return self._clip_open_left_out(block, opener=block)

    @rx.event
    def choose_clip_left_out_part(self, block_id: str) -> Any:
        """Step 1's «Parte con IA n» (UX review): the part a stretch will replace; the
        list of stretches shows under `TARGET_LINE`, and the focus goes to that line."""
        if clip_editor_vm.flow_of(
            self.clip_edit_block
        ) != clip_editor_vm.FLOW_LEFT_OUT or not self._clip_left_out_part(str(block_id)):
            return None
        self._clip_left_out_target = str(block_id)
        self.clip_left_out_said = ""
        self.clip_left_out_error = ""
        self.clip_left_out_problems = []
        return rx.call_script(left_out_vm.FOCUS_AFTER_SWAP_SCRIPT)

    @rx.event
    def retry_clip_left_out(self) -> Any:
        """The tab's «Intentar de nuevo» after a failed read."""
        if clip_editor_vm.flow_of(self.clip_edit_block) != clip_editor_vm.FLOW_LEFT_OUT:
            return None
        self.clip_left_out_phase = "loading"
        return CreativeState.load_clip_left_out

    @rx.event(background=True)
    async def load_clip_left_out(self) -> None:
        """The tab's list: one read of the reel's analysis, off the event loop, with the
        session's business sealed at the start. Nothing paid."""
        async with self:
            if clip_editor_vm.flow_of(self.clip_edit_block) != clip_editor_vm.FLOW_LEFT_OUT:
                return
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(auth.session_tenant_id)
            if tenant_id is None:
                self.clip_left_out_phase = "error"
                return
            ask = self._clip_left_out_request()
            if ask is None:
                self.clip_left_out_phase = ""
                return
        await _fetch_left_out(self, tenant_id, *ask)

    @rx.event(background=True)
    async def swap_clip_left_out(self, span_id: str) -> AsyncIterator[Any]:
        """«Usar en vez de la parte con IA n»: the server builds the stretch's part
        (`span_entry`, the reel read off the event loop) and it takes the chosen part's
        place (`_clip_left_out_apply`); refused, the contract's words show in the tab.
        Then the list is asked again at once and the focus goes to the swap's line.
        Review: «Usar…» is off while one runs (`clip_left_out_busy`), and nothing changes
        unless the part is still there and unchanged once the server answered — then the
        list is asked again anyway, so the tap never does nothing in silence. Nothing paid."""
        async with self:
            target = self._clip_left_out_aim()
            span = next(
                (
                    s
                    for s in self._clip_left_out_spans
                    if s.get("id") == span_id and s.get("swappable")
                ),
                None,
            )
            analysis_id = self._clip_left_out_analysis()
            if (
                self.clip_left_out_busy
                or span is None
                or analysis_id is None
                or not self._clip_left_out_live()
                or not target
            ):
                return
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(auth.session_tenant_id)
            if tenant_id is None:
                return
            before = self._clip_ai_plan(target)
            used = self._clip_left_out_entries(skip=self._clip_ai_index(target))
            products = (self.brief_product_ref,)
            epoch = self._clip_left_out_epoch
            self.clip_left_out_error = ""
            self.clip_left_out_busy = True
        settled = False
        try:
            try:
                plan, refused = await asyncio.to_thread(
                    left_out_provider.swap_entry,
                    tenant_id,
                    analysis_id,
                    str(span_id),
                    used,
                    products,
                )
            except Exception as exc:  # noqa: BLE001 — said in the tab, never a crash
                logger.warning("left-out swap unreadable: %s", type(exc).__name__)
                plan, refused = None, left_out_vm.SWAP_FAILED
            async with self:
                settled = True
                current = epoch == self._clip_left_out_epoch
                if current:
                    # review: an older swap never turns «Usar…» on under a newer one
                    self.clip_left_out_busy = False
                stale = (
                    not current
                    or not self._clip_left_out_part(target)
                    or self._clip_ai_plan(target) != before
                    # review: the other parts changed too (`span_entry` read them)
                    or self._clip_left_out_entries(skip=self._clip_ai_index(target)) != used
                )
                # moved, removed or changed meanwhile: nothing is swapped, the list is new
                if stale:
                    self.clip_left_out_said = ""
                elif plan is None:
                    self.clip_left_out_error = refused
                else:
                    self._clip_left_out_apply(target, plan, span)
                ask = self._clip_left_out_request()
        finally:
            if not settled:
                # review: cancelled while the server answered — «Usar…» is on again
                async with self:
                    if epoch == self._clip_left_out_epoch:
                        self.clip_left_out_busy = False
        if ask is not None:
            await _fetch_left_out(self, tenant_id, *ask)
        if not stale:
            yield rx.call_script(left_out_vm.FOCUS_AFTER_SWAP_SCRIPT)

    def _clip_left_out_apply(
        self, target: str, plan: Mapping[str, Any], span: Mapping[str, Any]
    ) -> None:
        """The stretch's part takes `target`'s place (Deivid, option A): same block, same
        token — its texts, effects, joins and references stay —, its entry and seconds
        the stretch's. A join that no longer fits goes back to «Corte» and the line says
        so; the references follow their part as always (`_clip_with_follow`); then the
        Clip is checked as the contract says (`check_after_swap`)."""
        number = self._clip_ai_number(target)
        before = self._clip_edit_snapshot()
        self._clip_ai_put(target, dict(plan), described=True)
        self.clip_ai_merge_error = ""
        dropped = self._clip_left_out_fit_joins(target)
        self._clip_fit_overlays()
        self._clip_effects_follow()
        self._clip_edit_changed(before)
        line = left_out_vm.swapped_line(
            number, float(span.get("start_s") or 0.0), float(span.get("end_s") or 0.0), dropped
        )
        self.clip_edit_notice = self._clip_with_follow(line)
        self.clip_left_out_said = self.clip_edit_notice
        self.clip_left_out_problems = self._clip_left_out_problems()

    def _clip_left_out_fit_joins(self, target: str) -> list[str]:
        """After a swap, the joins beside `target` that no longer fit (the server's room
        check, `clip_joins_vm.room_problems`) go: its own first («before»), then the next
        block's («after») if the part is still too short. Returns the sides dropped."""
        ids = clip_joins_vm.segment_ids(self._clip_tl_media())
        if target not in ids:
            return []
        at = ids.index(target)
        following = ids[at + 1] if at + 1 < len(ids) else ""
        dropped: list[str] = []
        for side, block in (("before", target), ("after", following)):
            if not block or block not in self.clip_block_joins:
                continue
            if at not in clip_joins_vm.room_problems(self._clip_edit_recipe().segments):
                break
            self._clip_keep_joins({k: v for k, v in self.clip_block_joins.items() if k != block})
            dropped.append(side)
        return dropped

    def _clip_left_out_problems(self) -> list[str]:
        """`check_after_swap`'s problems, in the contract's words ([] = it may be made)."""
        blocks = self._clip_left_out_blocks()
        if blocks is None:
            return []
        tenant = tenant_uuid(self._clip_session_tenant) if self._clip_session_tenant else None
        return left_out_vm.problem_texts(check_after_swap(blocks, tenant_id=tenant), blocks.seconds)

    @rx.var
    def clip_left_out_on(self) -> bool:
        """The card's «Ver qué quedó fuera» and the tab are offered (`_clip_left_out_live`)."""
        return self._clip_left_out_live()

    @rx.var
    def clip_left_out_shortcut(self) -> bool:
        """The chosen AI part's «Cambiar por otro tramo del reel»: it comes from the reel."""
        return self._clip_left_out_live() and self._clip_left_out_part(self.clip_edit_block)

    @rx.var
    def clip_left_out_rows(self) -> list[dict[str, str]]:
        """The tab's stretches (`left_out_vm.rows`), each with «Usar en vez de la parte
        con IA n» only while an AI part of the reel is aimed at."""
        if not self._clip_left_out_live():
            return []
        return left_out_vm.rows(self._clip_left_out_spans, self._clip_left_out_target_n())

    @rx.var
    def clip_left_out_head(self) -> str:
        """The line over the tab: step 2's part a stretch would replace, step 1's «¿Qué
        parte…?», or that no AI part of this reel is left (`left_out_vm.head_line`)."""
        if not self._clip_left_out_live():
            return ""
        return left_out_vm.head_line(
            self._clip_left_out_target_n(), len(self._clip_left_out_parts())
        )

    @rx.var
    def clip_left_out_aimed(self) -> bool:
        """Step 2: a part is aimed at — the stretches show (else step 1's choice)."""
        return self._clip_left_out_live() and self._clip_left_out_target_n() > 0

    @rx.var
    def clip_left_out_parts(self) -> list[dict[str, str]]:
        """Step 1's buttons: each AI part of the reel, «Parte con IA n»."""
        if not self._clip_left_out_live():
            return []
        return left_out_vm.part_choices(self._clip_left_out_parts())

    def _clip_ai_create_off(self) -> str:
        """Why «Crear» is off with AI parts on the timeline ("" = it is not): until PR 2
        (m-25129406) the server refuses them (`recipe_unavailable`), so nothing is sent."""
        if ai_block_vm.AI_CREATE_BUILT or not self._clip_ai_tokens():
            return ""
        return ai_block_vm.CREATE_OFF_LINE

    @rx.var
    def clip_ai_review(self) -> dict[str, str]:
        """«Revisa y crea» with AI parts (design D12, 04A): the two spends apart — «Ahora,
        al crear» and «Después, al aprobar» —, «Si una parte no sale…» and why «Crear» is
        off for now ({} without AI parts on the timeline)."""
        if not self._clip_ai_tokens():
            return {}
        wired = self.creations_left >= 0
        plans = ai_block_vm.plans(self.clip_ai_parts)
        lines = ai_block_vm.review_cost_lines(
            self._clip_ai_segments(),
            plans,
            previews_left=self.previews_left,
            previews_quota=self.previews_quota if wired else 0,
            seconds_left=self.videos_left,
            seconds_quota=self.videos_quota if wired else 0,
        )
        return {**lines, "off": self._clip_ai_create_off() or self._clip_blocks_queue_off()}

    @rx.var
    def clip_ai_review_shown(self) -> bool:
        """«Revisa y crea» shows what the AI parts use (they are on the timeline)."""
        return bool(self._clip_ai_tokens())

    # -- m-25142725: the reference tracks under «Fotos y videos» --------------------------

    def _clip_refs_live(self) -> bool:
        """The reference tracks are drawn: the AI parts on and at least one on the
        timeline (without AI parts the group is not drawn — its references are kept)."""
        return self._clip_ai_on() and bool(self._clip_ai_tokens())

    def _clip_refs_total(self) -> float:
        return clip_editor_vm.media_total(self._clip_tl_media())

    def _clip_ai_spans(self) -> list[dict[str, Any]]:
        """Each AI part's seconds on the timeline now ([] without any)."""
        if not self._clip_ai_tokens():
            return []
        return clip_refs_vm.ai_spans(self._clip_tl_media())

    def _clip_refs_plan(self) -> dict[str, Any]:
        """What each AI part takes from the tracks — the contract's answer
        (`clip_refs_vm.plan`: `references_for_parts` and `reference_notices` of the brief
        the timeline makes), asked once per state of the timeline."""
        if not self._clip_refs_live():
            return {"parts": [], "used_by": {}, "ignored": {}, "unused": [], "caps": {}}
        media = self._clip_tl_media()
        return clip_refs_vm.plan_cached(
            self.clip_refs,
            self._clip_ai_segments(),
            ai_block_vm.plans(self.clip_ai_parts, references=True),
            clip_refs_vm.ai_spans(media),
            clip_editor_vm.media_total(media),
            pins=self.source_pins,  # m-25143472: a Pin's image names its Pin
        )

    def _clip_ref_thumbs(self, keys: Sequence[str] = ()) -> dict[str, str]:
        """A picture for each reference's file: one the screen already holds (a block's,
        a view path), else the upload route's for a photo — never a new read."""
        wanted = list(keys) or [k for i in self.clip_refs for k in i.get("keys") or ()]
        blocks = self._clip_block_thumbs()
        out: dict[str, str] = {}
        for key in wanted:
            seen = blocks.get(key) or self.piece_views.get(key, "")
            if not seen and clip_refs_vm.kind_of_key(key) == "photo" and upload_served(key):
                seen = clip_editor_vm.upload_path(key)
            out[key] = str(seen or "")
        return out

    def _clip_ref_rows(self) -> list[dict[str, str]]:
        if not self._clip_refs_live():
            return []
        return clip_refs_vm.rows(
            self.clip_refs,
            self._clip_refs_plan(),
            self._clip_refs_total(),
            thumbs=self._clip_ref_thumbs(),
            spans=self._clip_ai_spans(),
        )

    def _clip_ref_item(self, block_id: str) -> dict[str, Any]:
        uid = clip_refs_vm.uid_of(block_id)
        if not uid:
            return {}
        return next((dict(i) for i in self.clip_refs if str(i.get("uid")) == uid), {})

    def _clip_refs_store(self, items: list[dict[str, Any]]) -> None:
        if not self.clip_refs or not items:
            # m-25142725 (plegar): without references there is nothing folded — the next
            # first one starts the group unfolded
            self._clip_refs_unfold()
        now = self._clip_ai_span_map()
        pending = self._clip_ref_spans
        movers: set[str] = set()
        if pending and pending != now:
            # third review: a move no sync saw yet is applied first to the references that
            # were already there (the new ones were laid against the timeline as it is)
            held = {str(i.get("uid")) for i in self.clip_refs}
            old = [i for i in items if str(i.get("uid")) in held]
            new = [i for i in items if str(i.get("uid")) not in held]
            moved, _went, _stayed = clip_refs_vm.follow(old, pending, now, self._clip_refs_total())
            # code review: the old ones that followed their part were moved by the system —
            # they give way; the one the owner just put keeps its row
            was = {str(i.get("uid")): (i.get("start"), i.get("end")) for i in old}
            movers = {
                str(i.get("uid"))
                for i in moved
                if was.get(str(i.get("uid"))) != (i.get("start"), i.get("end"))
            }
            items = [*moved, *new]
        # m-25142725: the new one was laid against the rows as they were — any two of a
        # kind over each other on a row now are taken apart (stable: the rest stay put)
        self.clip_refs = clip_refs_vm.restack(items, self._clip_refs_total(), movers)
        # laid against the timeline as it is now
        self._clip_ref_spans = self._clip_ai_span_map()

    def _clip_refs_over(self) -> list[str]:
        """Each AI part over its model's cap, in words (decision 4: «Siguiente» off)."""
        if not self._clip_refs_live():
            return []
        return clip_refs_vm.over_lines(self._clip_refs_plan())

    @rx.var
    def clip_ref_shown(self) -> bool:
        """The group «✦ Para la IA · no sale en tu video» is drawn."""
        return self._clip_refs_live()

    def _clip_ref_rows_shown(self) -> list[dict[str, str]]:
        """The references the unfolded rows show: all of them, or — with some part folded
        (despliegue por parte, Deivid 2026-11-30) — only those of the parts unfolded."""
        rows = self._clip_ref_rows()
        if not self._clip_refs_folded():
            return rows
        keep = clip_refs_vm.open_uids(self._clip_refs_fold_view()[0], self._clip_refs_open)
        return [r for r in rows if clip_refs_vm.uid_of(str(r["id"])) in keep]

    @rx.var
    def clip_ref_lanes(self) -> list[list[dict[str, str]]]:
        return clip_refs_vm.lanes(self._clip_ref_rows_shown())[0]

    @rx.var
    def clip_ref_lane_names(self) -> list[dict[str, str]]:
        return clip_refs_vm.lanes(self._clip_ref_rows_shown())[1]

    @rx.var
    def clip_ref_folded(self) -> str:
        """The one row for the kinds with nothing («Sin videos ni audios de referencia»);
        only with every part unfolded (it belongs to none)."""
        if not self._clip_refs_live() or self._clip_refs_folded():
            return ""
        return clip_refs_vm.lanes(self._clip_ref_rows())[2]

    @rx.var
    def clip_ref_columns(self) -> list[dict[str, str]]:
        """One column per AI part across the tracks (iris; amber over a cap)."""
        if not self._clip_refs_live():
            return []
        return clip_refs_vm.columns(self._clip_ai_spans(), self._clip_refs_plan())

    @rx.var
    def clip_ref_card_rows(self) -> list[dict[str, str]]:
        """The card under the line for each AI part over a cap, with its way to the part
        («Ver las fotos de esta parte»)."""
        if not self._clip_refs_live():
            return []
        return clip_refs_vm.over_cards(self._clip_refs_plan(), self._clip_ai_spans())

    # -- m-25142725 (plegar, Deivid 2026-11-30): the group «Para la IA» folded ----------

    def _clip_refs_new_video(self) -> None:
        """Another video: a new key when it is first needed, so it starts unfolded."""
        self._clip_video_key = ""
        self._clip_refs_unfold()

    def _clip_video_id(self) -> str:
        if not self._clip_video_key:
            self._clip_video_key = uuid4().hex
        return self._clip_video_key

    def _clip_refs_unfold(self) -> None:
        """Every part unfolded (the start: a new video, entering, no reference left)."""
        self._clip_refs_folded_for = ""
        self._clip_refs_open = []

    def _clip_refs_folded(self) -> bool:
        """Some part of THIS video is folded (the lane of short rows shows)."""
        return bool(self._clip_refs_folded_for) and (
            self._clip_refs_folded_for == self._clip_video_key
        )

    def _clip_refs_open_keys(self, keys: Sequence[str]) -> None:
        """Those parts unfolded; once none is folded any more, everything is unfolded."""
        if not self._clip_refs_folded():
            return
        self._clip_refs_open = list(dict.fromkeys([*self._clip_refs_open, *keys]))
        rows = self._clip_refs_fold_view()[0]
        if rows and all(r["key"] in self._clip_refs_open for r in rows):
            self._clip_refs_unfold()

    def _clip_refs_unfold_for(self, block_id: str) -> None:
        """A reference just put: only the part(s) it falls in unfold (question 4)."""
        keys = clip_refs_vm.keys_of(self._clip_refs_fold_view()[0], clip_refs_vm.uid_of(block_id))
        self._clip_refs_open_keys(keys)

    def _clip_refs_fold_view(
        self,
    ) -> tuple[list[dict[str, str]], list[list[dict[str, str]]]]:
        if not self._clip_refs_live():
            return [], []
        return clip_refs_vm.fold_rows(
            self.clip_refs,
            self._clip_refs_plan(),
            self._clip_refs_total(),
            thumbs=self._clip_ref_thumbs(),
            spans=self._clip_ai_spans(),
        )

    @rx.var
    def clip_ref_has_refs(self) -> bool:
        """At least one reference on the tracks: only then is there a toggle (§2.5)."""
        return bool(self._clip_ref_rows())

    @rx.var
    def clip_refs_collapsed(self) -> bool:
        """Some part is folded: the lane of short rows shows and the header says «Ver
        más» (session state, per video — question 3)."""
        return self._clip_refs_folded() and bool(self._clip_ref_rows())

    @rx.var
    def clip_refs_open_parts(self) -> list[str]:
        """Despliegue por parte (Deivid, 2026-11-30): the parts unfolded, by their stable
        key (`clip_refs_vm.OFF_KEY` for the rows under no part); every part when none is
        folded."""
        rows = self._clip_refs_fold_view()[0]
        if not self._clip_refs_folded():
            return [r["key"] for r in rows]
        return [r["key"] for r in rows if r["key"] in self._clip_refs_open]

    @rx.var
    def clip_refs_lanes_hidden(self) -> bool:
        """`#q-tl-refs` hidden: some part folded and none unfolded."""
        return self.clip_refs_collapsed and not self._clip_ref_rows_shown()

    @rx.var
    def clip_ref_fold_rows(self) -> list[dict[str, str]]:
        """Folded (Deivid after the live test, 2026-11-30): one short row under each AI
        part, as long as the part, and one over the references under no part
        (`clip_refs_vm.fold_rows`) — an unfolded part's row is its «Ver menos»."""
        rows = self._clip_refs_fold_view()[0]
        open_keys = set(self._clip_refs_open) if self._clip_refs_folded() else set()
        return [{**r, "open": "1" if r["key"] in open_keys else ""} for r in rows]

    @rx.var
    def clip_ref_fold_bubbles(self) -> list[list[dict[str, str]]]:
        """Each short row's bubbles, in the rows' order."""
        return self._clip_refs_fold_view()[1]

    @rx.event
    def toggle_clip_refs(self) -> list[Any]:
        """The header: with every part unfolded, «Ver menos» folds them all — the chosen
        reference's panel closes (question 5), the live line says so and the focus goes to
        the short row of the part at the playhead (else the first); with some part folded,
        «Ver más» unfolds them all and the focus stays on the header."""
        if not self._clip_refs_live() or not self._clip_ref_rows():
            return []
        if self._clip_refs_folded():
            self._clip_refs_unfold()
            if self.clip_edit_notice == clip_refs_vm.FOLD_LINE:
                self.clip_edit_notice = ""  # unfolding says nothing (§3)
            return [rx.call_script(clip_refs_vm.focus_script(clip_refs_vm.TOGGLE_ID))]
        events: list[Any] = []
        if clip_refs_vm.is_ref(self.clip_edit_block):
            events += self._clip_choose("")
        self._clip_refs_folded_for = self._clip_video_id()
        self._clip_refs_open = []
        self.clip_edit_notice = clip_refs_vm.FOLD_LINE
        target = clip_refs_vm.fold_focus_id(self._clip_refs_fold_view()[0], self.clip_edit_playhead)
        events.append(rx.call_script(clip_refs_vm.focus_script(target)))
        return events

    @rx.event
    def toggle_clip_ref_part(self, key: str) -> list[Any]:
        """A part's short row (despliegue por parte, Deivid 2026-11-30): folded, it unfolds
        only that part — the focus on its first reference (top-most, then left-most), else
        its «Ver menos»; unfolded («Ver menos»), it folds it again — its chosen reference's
        panel closes and the focus goes back to its short row."""
        if not self._clip_refs_live() or not self._clip_refs_folded():
            return []
        rows = self._clip_refs_fold_view()[0]
        mine = [r for r in rows if r["key"] == key]
        if not mine:
            return []
        row_id = mine[0]["id"]
        uids = clip_refs_vm.open_uids(rows, [key])
        if key in self._clip_refs_open:
            self._clip_refs_open = [k for k in self._clip_refs_open if k != key]
            events: list[Any] = []
            block = self.clip_edit_block
            if clip_refs_vm.is_ref(block) and clip_refs_vm.uid_of(block) in uids:
                still = clip_refs_vm.open_uids(rows, self._clip_refs_open)
                if clip_refs_vm.uid_of(block) not in still:
                    events += self._clip_choose("")
            events.append(rx.call_script(clip_refs_vm.focus_script(row_id)))
            return events
        first = clip_refs_vm.first_ref(self._clip_ref_rows(), uids)
        self._clip_refs_open_keys([key])
        if first:
            return [rx.call_script(clip_refs_vm.focus_ref_script(first, row_id))]
        return [rx.call_script(clip_refs_vm.focus_script(row_id))]

    @rx.event
    def show_clip_ref_part(self, block_id: str) -> list[Any]:
        """The cap card's «Ver las fotos de esta parte»: that part unfolds (the owner asked
        for it) and it is chosen, with «Lo que la IA mira aquí»."""
        if not self._clip_refs_live() or not ai_block_vm.is_token(block_id):
            return []
        if not any(s["id"] == block_id for s in self._clip_ai_spans()):
            return []
        self._clip_refs_open_keys([block_id])
        return self._clip_choose(block_id)

    @rx.var
    def clip_ref_chosen(self) -> dict[str, str]:
        """The chosen reference's panel, in strings ({} = none chosen)."""
        block = self.clip_edit_block
        if not clip_refs_vm.is_ref(block) or not self._clip_refs_live():
            return {}
        out = clip_refs_vm.panel(
            self._clip_ref_item(block), self._clip_refs_plan(), self._clip_refs_total()
        )
        out.pop("photos", None)
        return {k: str(v) for k, v in out.items()}

    @rx.var
    def clip_ref_chosen_photos(self) -> list[dict[str, str]]:
        """A product's block: each of its photos, removed one by one."""
        block = self.clip_edit_block
        if not clip_refs_vm.is_ref(block) or not self._clip_refs_live():
            return []
        item = self._clip_ref_item(block)
        out = clip_refs_vm.panel(
            item,
            self._clip_refs_plan(),
            self._clip_refs_total(),
            thumbs=self._clip_ref_thumbs(item.get("keys") or ()),
        )
        return [dict(p) for p in out.get("photos") or ()]

    @rx.var
    def clip_ai_refs(self) -> list[dict[str, str]]:
        """«Lo que la IA mira aquí» of the chosen AI part."""
        block = self.clip_edit_block
        if not ai_block_vm.is_token(block) or not self._clip_refs_live():
            return []
        item = next((m for m in self._clip_tl_media() if m["id"] == block), None)
        if item is None:
            return []
        return clip_refs_vm.ai_box(
            self.clip_refs,
            self._clip_refs_plan(),
            int(item.get("entry") or 0),  # type: ignore[call-overload]
            self._clip_refs_total(),
            thumbs=self._clip_ref_thumbs(),
        )

    @rx.var
    def clip_ref_where(self) -> str:
        """The tab's line: where the new reference goes, or why it cannot go yet."""
        if not self._clip_ai_on():
            return ""
        span = clip_refs_vm.target_span(
            self._clip_ai_spans(), self.clip_edit_playhead, self._clip_ref_target
        )
        if span is None:
            return clip_refs_vm.NO_AI_PART
        return clip_refs_vm.WHERE_LINE.format(n=span["n"])

    @rx.var
    def clip_ref_can_add(self) -> bool:
        return self._clip_refs_live()

    @rx.var
    def clip_ref_products(self) -> list[dict[str, str]]:
        """«De tus productos»: the products' photos (or videos) of the kind chosen, each
        `{key, name, thumb}` — what the Catálogo already gave this screen."""
        if not self._clip_ai_on() or self.clip_ref_kind == "audio":
            return []
        field = "photo_keys" if self.clip_ref_kind == "photo" else "video_keys"
        found: list[dict[str, str]] = []
        for product in self.catalog_items:
            for key in str(product.get(field) or "").split("\n"):
                if key and clip_refs_vm.kind_of_key(key) == self.clip_ref_kind:
                    found.append({"key": key, "name": str(product.get("name") or "")})
        found = found[:24]
        thumbs = self._clip_ref_thumbs([f["key"] for f in found])
        return [{**f, "thumb": thumbs.get(f["key"], "")} for f in found]

    @rx.var
    def clip_ref_products_none(self) -> str:
        return clip_refs_vm.NO_PRODUCT_MEDIA.get(self.clip_ref_kind, "")

    @rx.event
    def set_clip_ref_kind(self, value: str | list[str]) -> list[Any]:
        """«Foto · Video · Audio». m-25143472: what was chosen of another kind is let go
        and said (§2.5); the source open stays when the new kind offers it, else the
        first one opens (§2.3)."""
        kind = value[0] if isinstance(value, list) and value else value
        if kind not in clip_refs_vm.KINDS or kind == self.clip_ref_kind:
            return []
        self.clip_ref_kind = str(kind)
        self.clip_ref_pending, line = clip_refs_vm.keep_kind(self.clip_ref_pending, str(kind))
        self.clip_ref_tab_note = line
        self.clip_ref_piece_open = ""
        offered = self._clip_ref_sources()
        if self.clip_ref_source not in offered:
            return self._clip_ref_open_source(
                clip_refs_vm.open_source(
                    str(kind),
                    self._clip_ref_last_source,
                    has_catalog=bool(self.catalog_items),
                    product_videos=self._clip_ref_product_videos(),
                )
            )
        # m-25143472 (PR B): «De tus publicaciones» kept open reads what the new kind shows
        # in it (the sounds in «Audio», the publications' files elsewhere)
        if self.clip_ref_source == clip_refs_vm.SRC_PIECES:
            return self._clip_ref_open_source(self.clip_ref_source)
        return []

    @rx.event
    def open_clip_refs_folded(self) -> list[Any]:
        """The folded row's «Agregar» (UX review): the tab, on the first kind it names."""
        if not self._clip_refs_live():
            return []
        held = {str(i.get("kind")) for i in self.clip_refs}
        self.clip_ref_kind = clip_refs_vm.first_folded_kind(
            [k for k in clip_refs_vm.KINDS if k not in held]
        )
        return self._clip_open_refs()

    @rx.var
    def clip_ref_add_off(self) -> bool:
        """«Agregar → Mostrar a la IA» off without AI parts (its note says why)."""
        return self._clip_ai_on() and not self._clip_ai_tokens()

    def _clip_open_refs(self, target: str = "", source: str = "") -> list[Any]:
        """«Agregar → Referencia para la IA» (or the AI part's «Agregar una referencia»):
        the side panel on its tab; the products are read as «Tus productos» reads them."""
        if not self._clip_ai_on():
            return []
        events = self._clip_open_flow(clip_editor_vm.FLOW_REF)
        self._clip_ref_target = target
        loads = self._tab_loads("catalog") if not self.catalog_items else None
        if loads is not None:
            events += loads if isinstance(loads, list) else [loads]
        # m-25143472 (§2.4): the last source used opens by itself
        events += self._clip_ref_open_source(
            source
            or clip_refs_vm.open_source(
                self.clip_ref_kind,
                self._clip_ref_last_source,
                has_catalog=bool(self.catalog_items),
                product_videos=self._clip_ref_product_videos(),
            )
        )
        return events

    @rx.event
    def open_clip_ref_for_part(self) -> list[Any]:
        """The chosen AI part's «Agregar una referencia»: the tab, aimed at that part."""
        block = self.clip_edit_block
        if not ai_block_vm.is_token(block):
            return []
        return self._clip_open_refs(block)

    def _clip_ref_put(
        self, kind: str, keys: list[str], *, name: str = "", source: str = "upload"
    ) -> list[Any]:
        """A reference under the AI part aimed at (the panel's, else the playhead's, else
        the nearest), as long as it (notas §9); refused over the part's cap. Then the side
        panel closes and its block is chosen. `source`: where the file came from (kept
        for «Usar también en el video»)."""
        span = self._clip_ref_room(kind, len(keys))
        if span is None or not keys:
            return []
        item = clip_refs_vm.new_item(
            self.clip_refs, kind, keys, float(span["start"]), float(span["end"]), name=name
        )
        item["source"] = source
        self._clip_refs_store([*self.clip_refs, item])
        self._clip_ref_target = ""
        # m-25142725 (plegar, question 4 = A; despliegue por parte): adding one unfolds the
        # part it falls in, the new one chosen with its panel — the only time a part
        # unfolds without its row, with «Ver las fotos de esta parte»
        self._clip_refs_unfold_for(clip_refs_vm.ref_id(item["uid"]))
        events = list(self._clip_close_flow())
        events += self._clip_choose(clip_refs_vm.ref_id(item["uid"]))
        self._clip_say(clip_refs_vm.added_line(kind, int(span["n"])))
        return events

    def _clip_ref_room(self, kind: str, count: int = 1) -> Mapping[str, Any] | None:
        """The AI part a new reference goes under, or None — and the live line says why
        when it does not fit (40 references, the part's cap). Asked BEFORE anything is
        stored (code review: never an orphan upload)."""
        span = clip_refs_vm.target_span(
            self._clip_ai_spans(), self.clip_edit_playhead, self._clip_ref_target
        )
        if span is None or kind not in clip_refs_vm.KINDS:
            return None
        held = sum(len(i.get("keys") or ()) for i in self.clip_refs)
        if held + count > clip_refs_vm.REFERENCES_MAX:
            self._clip_say(clip_refs_vm.TOO_MANY)
            return None
        full = clip_refs_vm.room_for(self._clip_refs_plan(), int(span["entry"]), kind, count)
        if full:
            self._clip_say(full)
            return None
        return span

    @rx.event
    def add_clip_ref_key(self, key: str) -> list[Any]:
        """«De tus productos»: a photo or a video of a product, chosen."""
        kind = clip_refs_vm.kind_of_key(key)
        if not self._clip_ai_on() or kind != self.clip_ref_kind:
            return []
        known = {
            k
            for p in self.catalog_items
            for field in ("photo_keys", "video_keys")
            for k in str(p.get(field) or "").split("\n")
            if k
        }
        if key not in known:
            return []
        # m-25143472 (P2=B): chosen (or let go), with its number; «Agregar» puts them
        name = next(
            (
                str(p.get("name") or "")
                for p in self.catalog_items
                if key in str(p.get("photo_keys") or "").split("\n")
                or key in str(p.get("video_keys") or "").split("\n")
            ),
            "",
        )
        self._clip_ref_toggle(kind, key, name=name, source="catalog")
        return []

    @rx.event
    async def handle_clip_ref_uploads(self, files: list[rx.UploadFile]) -> list[Any]:
        """«De tu dispositivo»: the file stored as «Subir» stores it (the business's own
        folder) and put under the AI part aimed at — only the types the contract takes
        (`reference_type`); another is said and never stored. Nothing is read nor paid."""
        if not files or not self._clip_ai_on():
            return []
        kind = self.clip_ref_kind
        typed = [f for f in files if clip_refs_vm.kind_of_key(f.name or "") == kind]
        if not typed:
            self._clip_say(clip_refs_vm.WRONG_TYPE)
            return []
        if self._clip_ref_room(kind) is None:
            return []  # nothing is stored that could not go in
        # m-25143472 (UX review): several at once, up to what still fits — nothing is
        # stored past the cap (the foot says it)
        room = self._clip_ref_left(kind) - len(self._clip_ref_chosen_keys(kind))
        kept = typed[: max(room, 0)]
        if not kept:
            return []
        self.upload_error = ""
        saved = await self._save_uploads(kept)
        if not saved:
            if self.upload_error:
                self._clip_say(self.upload_error)
            return []
        if kind == "audio":
            # m-25143472 (PR B): each stored audio's seconds, from its header, paired with
            # its file by position (None when it does not say them, or takes over 5 s) —
            # the seconds still free under a part count them
            known: dict[str, float] = {}
            for (key, _name), upload in zip(saved, kept, strict=False):
                seconds = await _measure_upload_audio(getattr(upload, "file", None))
                if seconds is not None:
                    known[key] = seconds
            if known:
                self._clip_ref_audio_seconds = {**self._clip_ref_audio_seconds, **known}
        # m-25143472 (P2=B): each upload is chosen with the rest, «Agregar» puts them
        for key, name in saved:
            self._clip_ref_toggle(kind, key, name=name, source="upload")
        self._clip_ref_used_source(clip_refs_vm.SRC_PHONE)
        return []

    @rx.var
    def clip_ref_upload_room(self) -> int:
        """How many files «De tu dispositivo» still takes (`max_files`, at least 1)."""
        if not self._clip_refs_live():
            return 1
        kind = self.clip_ref_kind
        return max(self._clip_ref_left(kind) - len(self._clip_ref_chosen_keys(kind)), 1)

    @rx.var
    def clip_ref_phone_picks(self) -> list[dict[str, str]]:
        """«De tu dispositivo»: what was uploaded and chosen, shown under its zone with its
        number (a tap lets it go)."""
        return [
            {
                "key": str(p["key"]),
                "name": str(p.get("name") or ""),
                "thumb": str(p.get("thumb") or ""),
            }
            for p in clip_refs_vm.pending_of(self.clip_ref_pending, self.clip_ref_kind)
            if p.get("source") == "upload"
        ]

    @rx.var
    def clip_ref_held(self) -> list[str]:
        """The files of the kind already under the AI part aimed at: their tiles show
        «Ya está», drawn off."""
        span = self._clip_ref_span() if self._clip_refs_live() else None
        if span is None:
            return []
        return sorted(
            clip_refs_vm.held_keys(
                self.clip_refs, span, self.clip_ref_kind, self._clip_refs_total()
            )
        )

    @rx.event
    def drop_clip_ref_pick(self, key: str) -> None:
        """A chosen tile of «De tu dispositivo» tapped: let go (the numbers close up)."""
        self.drop_clip_ref_pending(str(key))
        self.clip_ref_tab_note = ""

    # -- m-25143472 (PR A): the sources of «Mostrar a la IA», several at once -----------

    def _clip_ref_product_videos(self) -> bool:
        """A product holds a video: «Video» offers «De tus productos» (§2.3)."""
        return any(str(p.get("video_keys") or "").strip() for p in self.catalog_items)

    def _clip_ref_sources(self) -> list[str]:
        return clip_refs_vm.sources_for(
            self.clip_ref_kind, product_videos=self._clip_ref_product_videos()
        )

    def _clip_ref_span(self) -> Mapping[str, Any] | None:
        """The AI part what is chosen goes under: the panel's, else the playhead's."""
        return clip_refs_vm.target_span(
            self._clip_ai_spans(), self.clip_edit_playhead, self._clip_ref_target
        )

    def _clip_ref_cap(self, kind: str) -> int:
        return int(clip_refs_vm.caps().get(kind) or 0)

    def _clip_ref_left(self, kind: str) -> int:
        """How many files of `kind` still fit under the AI part aimed at: the model's
        cap less what is under it already, each key once (`clip_refs_vm.room_left`)."""
        span = self._clip_ref_span()
        if span is None:
            return 0
        return clip_refs_vm.room_left(
            self.clip_refs, span, kind, self._clip_refs_total(), self._clip_ref_cap(kind)
        )

    def _clip_ref_chosen_keys(self, kind: str) -> list[str]:
        return [str(p["key"]) for p in clip_refs_vm.pending_of(self.clip_ref_pending, kind)]

    def _clip_ref_full_line(self, kind: str) -> str:
        """Why nothing more of `kind` can be chosen ("" = it can): the signed «Llegaste a
        9 fotos…» once the choice reached the cap, or «La parte con IA 1 ya tiene…» when
        the part was full before."""
        span = self._clip_ref_span()
        if span is None:
            return clip_refs_vm.NO_AI_PART
        left = self._clip_ref_left(kind)
        count = len(self._clip_ref_chosen_keys(kind))
        if count < left:
            return ""
        cap = self._clip_ref_cap(kind) or clip_refs_vm.REFERENCES_MAX
        if count == 0:
            return clip_refs_vm.cap_full(kind, int(span["n"]), cap)
        return clip_refs_vm.cap_reached_line(kind, cap, int(span["n"]))

    def _clip_ref_source_id(self, source: str, key: str) -> str:
        """What names a picked file's source: a publication's id, else ""."""
        if source == "pieces":
            item = next((i for i in self.piece_items if i.get("key") == key), {})
            return str(item.get("piece") or "")
        return ""

    def _clip_ref_toggle(
        self,
        kind: str,
        key: str,
        *,
        name: str = "",
        source: str = "",
        source_id: str = "",
        thumb: str = "",
    ) -> None:
        """A file tapped in any source: chosen with its number, or let go; refused past
        the cap or when it is under the part already («Ya está») — the tab says why."""
        if kind != self.clip_ref_kind or self._clip_ref_span() is None:
            return
        origin = clip_refs_vm.ORIGIN_OF_SOURCE.get(source, "owner")
        thumbs = self._clip_ref_thumbs([key])
        pick = {
            "key": key,
            "kind": kind,
            "origin": origin,
            "source_id": source_id,
            "name": name,
            "thumb": thumb or thumbs.get(key, "") or self.piece_views.get(key, ""),
            "source": source,
        }
        span = self._clip_ref_span()
        held = (
            clip_refs_vm.held_keys(self.clip_refs, span, kind, self._clip_refs_total())
            if span is not None
            else set()
        )
        self.clip_ref_pending, why = clip_refs_vm.toggle_pending(
            self.clip_ref_pending, pick, room=self._clip_ref_left(kind), held=held
        )
        if why == "held":
            self.clip_ref_tab_note = clip_refs_vm.ALREADY_HERE_LINE[kind].format(
                n=span["n"] if span is not None else 1
            )
        elif why == "cap":
            # UX review: the cap is said once, in the foot (`clip_ref_foot`)
            self.clip_ref_tab_note = ""
        else:
            self.clip_ref_tab_note = ""
            self._clip_ref_used_source(self.clip_ref_source)

    def _clip_ref_used_source(self, source: str) -> None:
        if source in clip_refs_vm.SOURCES:
            self._clip_ref_last_source = source

    def _clip_ref_open_source(self, source: str) -> list[Any]:
        """The source `source` opens in the list (one at a time) and what it reads the
        first time it shows (its publications, the Galería, the banks, the boards)."""
        if not self._clip_ai_on():
            return []
        offered = self._clip_ref_sources()
        if source not in offered:
            source = ""
        if not source and len(offered) == 1:
            source = offered[0]  # UX review: a kind with one source keeps it open
        self.clip_ref_source = source
        self.clip_ref_piece_open = ""
        if source == clip_refs_vm.SRC_PIECES and self.clip_ref_kind == "audio":
            # m-25143472 (PR B): the sound of the videos — read now, and again while a
            # video is still being measured (`watch_clip_ref_sounds`)
            return self._clip_sounds_watch()
        if source == clip_refs_vm.SRC_PINTEREST:
            from .pinterest_state import PinterestState  # noqa: PLC0415

            self._pinterest_context_epoch += 1
            return [PinterestState.open_picker(clip_refs_vm.PICK_TARGETS["photo"])]
        tab = {
            clip_refs_vm.SRC_PIECES: "pieces",
            clip_refs_vm.SRC_GALLERY: "gallery",
            clip_refs_vm.SRC_STOCK: "inspiration",
            clip_refs_vm.SRC_PRODUCTS: "catalog",
        }.get(source, "")
        loads = self._tab_loads(tab) if tab else None
        events = [] if loads is None else (loads if isinstance(loads, list) else [loads])
        if source == clip_refs_vm.SRC_GALLERY and self.clip_ref_kind in clip_refs_vm.PICK_TARGETS:
            from .gen_gallery_pick_state import GenGalleryPickState  # noqa: PLC0415

            # its tiles show what is chosen, with the numbers of the whole choice
            events.append(
                GenGalleryPickState.sync_for(clip_refs_vm.PICK_TARGETS[self.clip_ref_kind])
            )
        return events

    @rx.event
    def set_clip_ref_source(self, value: str | list[str]) -> list[Any]:
        """A source's header tapped: it opens (the one before closes) or, open, closes.
        What is chosen stays (§2.5)."""
        if not self._clip_ai_on():
            return []
        source = value[0] if isinstance(value, list) and value else value
        return self._clip_ref_open_source(str(source or ""))

    @rx.var
    def clip_ref_sources_offered(self) -> list[str]:
        """The sources the kind shown offers (§2.3): the others are not drawn."""
        return self._clip_ref_sources() if self._clip_ai_on() else []

    @rx.var
    def clip_ref_source_lines(self) -> dict[str, str]:
        """Each source's line for the kind shown («Las fotos de tu catálogo»…)."""
        return dict(clip_refs_vm.SOURCE_LINES.get(self.clip_ref_kind, {}))

    @rx.var
    def clip_ref_pin_numbers(self) -> dict[str, str]:
        """«De Pinterest»: each chosen Pin's number, by the Pin's id (its tile)."""
        numbers = clip_refs_vm.pending_numbers(self.clip_ref_pending, "photo")
        return {
            str(p["source_id"]): numbers[str(p["key"])]
            for p in clip_refs_vm.pending_of(self.clip_ref_pending, "photo")
            if p.get("origin") == "pinterest" and p.get("source_id")
        }

    @rx.var
    def clip_ref_numbers(self) -> dict[str, str]:
        """Each chosen file's number, by its key (the disc of `choice_card_number`)."""
        return clip_refs_vm.pending_numbers(self.clip_ref_pending, self.clip_ref_kind)

    @rx.var
    def clip_ref_foot(self) -> dict[str, str]:
        """The tab's foot: its live line, the button's words, whether it is off, the
        cap's words above the grid (amber) and «Solo para guiar a la IA…» under the button
        while something chosen comes from Inspiración or Pinterest."""
        span = self._clip_ref_span() if self._clip_refs_live() else None
        if span is None:
            return {
                "status": "",
                "button": clip_refs_vm.ADD_NONE,
                "off": "1",
                "cap": "",
                "guide": "",
                "seconds": "",
            }
        kind = self.clip_ref_kind
        chosen = clip_refs_vm.pending_of(self.clip_ref_pending, kind)
        left = self._clip_ref_left(kind)
        cap = self._clip_ref_cap(kind) or clip_refs_vm.REFERENCES_MAX
        full = self._clip_ref_full_line(kind)
        # code review: by the file's key, as the server judges it
        pins = self._clip_pin_keys()
        guide = any(clip_refs_vm.guide_only(str(p.get("key") or ""), pins) for p in chosen)
        status = clip_refs_vm.foot_line(kind, len(chosen), left, int(span["n"]), cap)
        seconds = ""
        if kind == "audio":
            # m-25143472 (PR B, UX review option A): the seconds of sound still free on a
            # second line; with less than the model's minimum, only the cap's line
            free = self._clip_sound_seconds_left(span)
            if clip_refs_vm.sound_room_gone(free, self._clip_sound_min_s()):
                status, seconds = clip_refs_vm.sound_no_room(), ""
            else:
                seconds = clip_refs_vm.seconds_line(free)
        adding = self.clip_ref_adding and kind == "audio"
        return {
            "status": status,
            "button": clip_refs_vm.ADDING_SOUNDS
            if adding
            else clip_refs_vm.foot_button(kind, len(chosen)),
            "off": "" if chosen and not adding else "1",
            "cap": full if chosen else "",
            "guide": "1" if guide else "",
            "seconds": seconds,
        }

    @rx.var
    def clip_ref_full(self) -> bool:
        """Nothing more of the kind fits: the tiles not chosen are drawn off."""
        if not self._clip_refs_live():
            return False
        return bool(self._clip_ref_full_line(self.clip_ref_kind))

    @rx.var
    def clip_ref_where_many(self) -> str:
        """The box on top (§3): where what is chosen goes, and that it is not in the video."""
        span = self._clip_ref_span() if self._clip_ai_on() else None
        if span is None:
            return clip_refs_vm.NO_AI_PART if self._clip_ai_on() else ""
        return clip_refs_vm.WHERE_MANY.format(n=span["n"])

    @rx.var
    def clip_ref_piece_tiles(self) -> list[dict[str, str]]:
        """«De tus publicaciones»: one tile per publication with a file of the kind."""
        if not self._clip_ai_on() or self.clip_ref_kind == "audio":
            return []
        return clip_refs_vm.piece_tiles(self.piece_items, self.clip_ref_kind, self.clip_ref_pending)

    @rx.var
    def clip_ref_piece_files(self) -> list[dict[str, str]]:
        """The carousel opened (P4=A): its photos, each chosen one by one."""
        if not self.clip_ref_piece_open:
            return []
        return clip_refs_vm.piece_files(
            self.piece_items, self.clip_ref_piece_open, self.clip_ref_kind
        )

    @rx.var
    def clip_ref_piece_title(self) -> str:
        """«Combo Vecino · carrusel de 4 fotos»."""
        tile = next(
            (t for t in self.clip_ref_piece_tiles if t["piece"] == self.clip_ref_piece_open),
            None,
        )
        return clip_refs_vm.carousel_line(tile["label"], int(tile["count"])) if tile else ""

    @rx.event
    def pick_clip_ref_piece(self, piece: str) -> None:
        """A publication tapped: a carousel opens (or closes) to choose its photos one by
        one (P4=A); a publication of one file is chosen (or let go) at once."""
        files = clip_refs_vm.piece_files(self.piece_items, str(piece), self.clip_ref_kind)
        if not files:
            return
        if len(files) > 1:
            self.clip_ref_piece_open = "" if self.clip_ref_piece_open == piece else str(piece)
            return
        self.clip_ref_piece_open = ""
        target = clip_refs_vm.PICK_TARGETS.get(self.clip_ref_kind)
        if target is not None:
            self._pick(target, "pieces", files[0]["key"])

    @rx.event
    def pick_clip_ref_piece_file(self, key: str) -> None:
        """One photo (or video) of a publication, chosen or let go."""
        target = clip_refs_vm.PICK_TARGETS.get(self.clip_ref_kind)
        if target is not None:
            self._pick(target, "pieces", str(key))

    @rx.event
    def add_clip_ref_pending(self) -> list[Any]:
        """«Agregar N fotos»: one block per chosen file under the AI part aimed at, as
        long as it, in the order of their numbers, stacked (§2.5); the panel closes and
        the first is chosen. Refused past the part's cap or the 40 references."""
        kind = self.clip_ref_kind
        chosen = clip_refs_vm.pending_of(self.clip_ref_pending, kind)
        if not chosen or not self._clip_refs_live():
            return []
        if self.clip_ref_adding:
            return []  # PR B: the sounds of the last «Agregar» are still being cut
        span = self._clip_ref_room(kind, len(chosen))
        if span is None:
            return []
        if kind == "audio" and any(p.get("source") == "pieces" for p in chosen):
            # m-25143472 (PR B): a piece's sound is cut first, off the event loop
            self.clip_ref_adding = True
            self.clip_ref_tab_note = ""
            return [CreativeState.add_clip_ref_sounds(str(span["id"]))]
        items, uids = clip_refs_vm.add_pending(self.clip_refs, chosen, kind, span)
        self._clip_notice_done()
        self._clip_refs_store(items)
        # m-25142725 (plegar): the part they went under unfolds (they share it)
        self._clip_refs_unfold_for(clip_refs_vm.ref_id(uids[0]))
        self.clip_ref_pending = [p for p in self.clip_ref_pending if p.get("kind") != kind]
        self.clip_ref_tab_note = ""
        self._clip_ref_target = ""
        self._prune_pinterest_sources()
        events = list(self._clip_close_flow())
        events += self._clip_choose(clip_refs_vm.ref_id(uids[0]))
        self._clip_say(clip_refs_vm.added_many_line(kind, len(uids), int(span["n"])))
        return events

    def drop_clip_ref_pending(self, key: str) -> bool:
        """«Tu Galería»: a chosen tile tapped again is let go."""
        before = len(self.clip_ref_pending)
        self.clip_ref_pending = [p for p in self.clip_ref_pending if p.get("key") != key]
        return len(self.clip_ref_pending) != before

    # -- m-25143472 (PR B): «Audio» · «De tus publicaciones», the sound of the pieces ----

    def _clip_sounds_watching(self) -> bool:
        """The sounds are on screen: «Mostrar a la IA» open, on «Audio», with «De tus
        publicaciones» open — while it is, an unmeasured row asks for the list again."""
        return (
            self._clip_ai_on()
            and clip_editor_vm.flow_of(self.clip_edit_block) == clip_editor_vm.FLOW_REF
            and self.clip_ref_kind == "audio"
            and self.clip_ref_source == clip_refs_vm.SRC_PIECES
        )

    def _clip_sounds_watch(self) -> list[Any]:
        """A new watch of the sounds (an older one stops at its next turn)."""
        self._clip_ref_sounds_epoch += 1
        if not self.clip_ref_sounds or self.clip_ref_sounds_state == "failed":
            self.clip_ref_sounds_state = "loading"
        return [CreativeState.watch_clip_ref_sounds(self._clip_ref_sounds_epoch)]

    @rx.event
    def retry_clip_ref_sounds(self) -> list[Any]:
        """«Probar de nuevo» after the list could not be read."""
        if not self._clip_sounds_watching():
            return []
        return self._clip_sounds_watch()

    async def _clip_sound_ids(self) -> tuple[UUID, UUID] | None:
        """The session's business and brand, read on the server from `AuthState` —
        never what the browser names. None without a session or a brand."""
        async with self:
            auth = await self.get_state(AuthState)
            tenant = auth.session_tenant_id
            cached = self._brand_id
        tenant_id = tenant_uuid(tenant) if tenant else None
        if tenant_id is None:
            return None
        if cached:
            return tenant_id, UUID(cached)
        brand_id = await asyncio.to_thread(default_brand_id, tenant_id)
        if brand_id is None:
            return None
        async with self:
            self._brand_id = str(brand_id)
        return tenant_id, brand_id

    @rx.event(background=True)
    async def watch_clip_ref_sounds(self, epoch: int) -> None:
        """«De tus publicaciones» in «Audio»: the sound of each video created in Qualify
        (`load_piece_sounds`, off the event loop), with the path ▶ plays. While a row is
        not measured yet («Revisando su sonido…») it asks again, waiting 4, 8, 16 and then
        30 s; it stops when every row is measured, when the source, the kind or the panel
        is closed, when a newer watch started — and, code review, when the rows not
        measured stay the same for `SOUNDS_STALE_ROUNDS` readings or after
        `SOUNDS_POLL_ROUNDS`: those then say «No pudimos revisar su sonido». A failure
        anywhere ends in «failed» («Probar de nuevo»), never «loading». Without a brand
        the list is empty (the empty state), never an error. A list read for another
        business is dropped."""
        rounds = 0
        stale = 0
        last: frozenset[str] = frozenset()
        while True:
            try:
                ids = await self._clip_sound_ids()
                rows: list[dict[str, str]] = []
                if ids is not None:
                    rows = [dict(r) for r in await load_piece_sounds(ids[0], ids[1])]
                async with self:
                    if self._clip_ref_sounds_epoch != epoch:
                        return
                    tenant = str(ids[0]) if ids is not None else ""
                    if tenant != self._clip_ref_sounds_tenant:
                        # another business: nothing of the last one stays
                        self._clip_ref_sounds_tenant = tenant
                        self._clip_ref_sound_srcs = {}
                        self.clip_ref_sounds = []
                    # each watch mints its paths again once (a token lives an hour)
                    known = dict(self._clip_ref_sound_srcs) if rounds else {}
                srcs = (
                    await _mint_sound_srcs(ids[0], rows, known) if ids is not None and rows else {}
                )
            except Exception as exc:  # noqa: BLE001 — the phone stays a source
                logger.warning("piece sounds unreadable: %s", type(exc).__name__)
                async with self:
                    if self._clip_ref_sounds_epoch == epoch:
                        self.clip_ref_sounds_state = "failed"
                return
            waiting = clip_refs_vm.unmeasured_keys(rows)
            stale = stale + 1 if waiting and waiting == last else (1 if waiting else 0)
            last = waiting
            stuck = bool(waiting) and (
                stale >= clip_refs_vm.SOUNDS_STALE_ROUNDS
                or rounds >= clip_refs_vm.SOUNDS_POLL_ROUNDS - 1
            )
            async with self:
                if self._clip_ref_sounds_epoch != epoch:
                    return
                self._clip_ref_sound_srcs = {**known, **srcs}
                shown = clip_refs_vm.mark_unreadable(rows, waiting) if stuck else rows
                self.clip_ref_sounds = [
                    {**r, "src": self._clip_ref_sound_srcs.get(str(r.get("key") or ""), "")}
                    for r in shown
                ]
                self.clip_ref_sounds_state = "ready"
                again = self._clip_sounds_watching() and bool(waiting) and not stuck
            if not again:
                return
            await _clip_sound_pause(clip_refs_vm.poll_wait(rounds))
            rounds += 1
            async with self:
                if self._clip_ref_sounds_epoch != epoch or not self._clip_sounds_watching():
                    return

    def _clip_sound_min_s(self) -> float:
        """The active model's shortest reference audio, in seconds."""
        try:
            return float(piece_sound_limits()["min_s"])
        except (KeyError, ValueError):
            return 0.0

    def _clip_sound_under(self, span: Mapping[str, Any]) -> list[str]:
        """The audios already under the AI part `span`, each key once."""
        return sorted(
            clip_refs_vm.held_keys(self.clip_refs, span, "audio", self._clip_refs_total())
        )

    def _clip_sound_seconds_left(self, span: Mapping[str, Any]) -> float:
        """The seconds of sound still free under `span` (`piece_sound_seconds_left`):
        what is under it plus what is chosen — a piece's sound by its key, or by the
        seconds its row says while chosen; an owner's audio by the seconds its file said
        at upload (`_clip_ref_audio_seconds`), else 0, as the server counts it."""
        chosen = [str(p["key"]) for p in clip_refs_vm.pending_of(self.clip_ref_pending, "audio")]
        measured = {
            **self._clip_ref_audio_seconds,
            **clip_refs_vm.sound_measures(self.clip_ref_sounds, self.clip_ref_pending),
        }
        return float(
            piece_sound_seconds_left([*self._clip_sound_under(span), *chosen], None, measured)
        )

    def _clip_sound_held_pieces(self, span: Mapping[str, Any]) -> set[str]:
        """The pieces whose sound is already under `span` («Ya está»)."""
        return {clip_refs_vm.piece_of_sound_key(k) for k in self._clip_sound_under(span)} - {""}

    @rx.var
    def clip_ref_sound_rows(self) -> list[dict[str, str]]:
        """«De tus publicaciones» in «Audio»: each video's row (`clip_refs_vm.sound_rows`)
        — the ones that cannot be chosen drawn off: no sound, a problem, already under
        the part, or the part full (3 audios, or no seconds of sound left)."""
        if not self._clip_ai_on() or self.clip_ref_kind != "audio":
            return []
        span = self._clip_ref_span() if self._clip_refs_live() else None
        held: set[str] = set()
        full = True
        if span is not None:
            held = self._clip_sound_held_pieces(span)
            full = bool(self._clip_ref_full_line("audio")) or (
                self._clip_sound_seconds_left(span) < self._clip_sound_min_s() - 0.05
            )
        return clip_refs_vm.sound_rows(
            self.clip_ref_sounds, self.clip_ref_pending, held_pieces=held, full=full
        )

    @rx.var
    def clip_ref_sounds_empty(self) -> dict[str, str]:
        """The empty state (screen 2 G), only once the list was read and every video
        measured: `{"line", "help"}` ("" while the list shows)."""
        if self.clip_ref_sounds_state != "ready":
            return {"line": "", "help": ""}
        line, help_text = clip_refs_vm.sounds_empty(self.clip_ref_sounds)
        return {"line": line, "help": help_text}

    @rx.event
    def pick_clip_ref_sound(self, key: str) -> None:
        """A row's checkbox: the video's sound chosen with its number, or let go. One
        that cannot be used says why; past the 3 audios or the seconds of the part, the
        foot says it."""
        if self.clip_ref_kind != "audio" or self.clip_ref_adding:
            return
        row = next((r for r in self.clip_ref_sounds if r.get("key") == key), None)
        if row is None:
            return
        if str(key) not in self._clip_ref_chosen_keys("audio"):
            if not clip_refs_vm.sound_pickable(row):
                self.clip_ref_tab_note = str(row.get("problem") or "")
                return
            span = self._clip_ref_span() if self._clip_refs_live() else None
            if span is None:
                return
            if str(row.get("piece") or "") in self._clip_sound_held_pieces(span):
                self.clip_ref_tab_note = clip_refs_vm.ALREADY_HERE_LINE["audio"].format(n=span["n"])
                return
            if self._clip_sound_seconds_left(span) < self._clip_sound_min_s() - 0.05:
                self.clip_ref_tab_note = ""  # the foot says it
                return
        self._clip_ref_toggle(
            "audio",
            str(key),
            name=str(row.get("label") or ""),
            source="pieces",
            source_id=str(row.get("piece") or ""),
            thumb=str(row.get("view") or ""),
        )

    @rx.event(background=True)
    async def add_clip_ref_sounds(self, part_id: str) -> AsyncIterator[Any]:
        """«Agregar N audios» with a piece's sound among them: each one is cut by the
        server (`make_piece_sound_reference`: local, free; at most the seconds still free
        under the part, on the first free row) and lands as its own block under the AI
        part, in the order of their numbers, with the reference the server made
        (`origin="piece"`, `source_id` the piece). A refused one is not added: its words
        are said; a shortened one adds the server's notice to the live line. Code
        review: whatever fails on the way says the server's «failed» words, and the
        button never stays waiting (`clip_ref_adding` is let go in `finally`)."""
        events: list[Any] = []
        try:
            async with self:
                chosen = clip_refs_vm.pending_of(self.clip_ref_pending, "audio")
                span = next((s for s in self._clip_ai_spans() if s["id"] == part_id), None)
                if not chosen or span is None or not self._clip_refs_live():
                    return
                start, end = clip_refs_vm.landing(span)
                taken = self._clip_sound_under(span)
                measured = dict(self._clip_ref_audio_seconds)
                laid = [dict(i) for i in self.clip_refs]
            ids = await self._clip_sound_ids()
            results: list[tuple[dict[str, Any], dict[str, Any]]] = []
            for pick in chosen:
                key = str(pick.get("key") or "")
                if pick.get("source") != "pieces":
                    results.append((pick, {"phone": True}))
                    taken.append(key)
                    laid.append(clip_refs_vm.new_item(laid, "audio", [key], start, end))
                    continue
                result: dict[str, Any]
                if ids is None:
                    result = {"error": clip_refs_vm.sound_failed()}
                else:
                    row = clip_refs_vm.new_item(laid, "audio", [key], start, end)["row"]
                    try:
                        result = dict(
                            await make_piece_sound_reference(
                                ids[0],
                                ids[1],
                                key,
                                start_s=start,
                                end_s=end,
                                row=int(row),
                                model=None,
                                max_seconds=piece_sound_seconds_left(taken, None, measured),
                            )
                        )
                    except Exception as exc:  # noqa: BLE001 — said as the server's «failed»
                        logger.warning("piece sound not cut: %s", type(exc).__name__)
                        result = {"error": clip_refs_vm.sound_failed()}
                reference = result.get("reference") if not result.get("error") else None
                if isinstance(reference, Mapping) and reference.get("key"):
                    taken.append(str(reference["key"]))
                    laid.append(
                        clip_refs_vm.new_item(laid, "audio", [str(reference["key"])], start, end)
                    )
                elif not result.get("error"):
                    result = {"error": clip_refs_vm.sound_failed()}
                results.append((pick, result))
            async with self:
                events = self._clip_sounds_land(part_id, results)
        except Exception as exc:  # noqa: BLE001 — the owner reads the server's «failed»
            logger.warning("piece sounds not added: %s", type(exc).__name__)
            async with self:
                self.clip_ref_tab_note = clip_refs_vm.sound_failed()
        finally:
            async with self:
                self.clip_ref_adding = False
        for event in events:
            yield event

    def _clip_sounds_land(
        self, part_id: str, results: Sequence[tuple[Mapping[str, Any], Mapping[str, Any]]]
    ) -> list[Any]:
        """What `add_clip_ref_sounds` cut, on the tracks: one block per audio under the
        AI part `part_id`, as long as it, stacked in their order; the panel closes on the
        first. Code review: judged again against the tracks as they are NOW — one let go
        meanwhile is skipped, and one past the cap of audios or the seconds still free is
        not added («Ya no caben más audios en esta parte con IA.»). The live line:
        «Agregaste 2 audios de referencia…» plus the server's notices (named by their
        video when several were added) and the refusals; nothing added → the tab says
        why."""
        done = {str(pick.get("key") or "") for pick, _result in results}
        still = {
            str(p.get("key") or "") for p in clip_refs_vm.pending_of(self.clip_ref_pending, "audio")
        }
        span = next((s for s in self._clip_ai_spans() if s["id"] == part_id), None)
        if span is None or not self._clip_refs_live():
            self.clip_ref_tab_note = clip_refs_vm.SOUNDS_PART_GONE
            return []
        start, end = clip_refs_vm.landing(span)
        total = self._clip_refs_total()
        cap = self._clip_ref_cap("audio")
        known = dict(self._clip_ref_audio_seconds)
        items = [dict(i) for i in self.clip_refs]
        uids: list[str] = []
        notices: list[tuple[str, str]] = []
        refused: list[str] = []
        for pick, result in results:
            name = str(pick.get("name") or "")
            if str(pick.get("key") or "") not in still:
                continue  # let go while it was being cut
            if result.get("error"):
                refused.append(clip_refs_vm.sound_refused(name, str(result["error"])))
                continue
            phone = bool(result.get("phone"))
            key = str(pick["key"]) if phone else str(result["reference"]["key"])
            seconds = (
                float(known.get(key) or 0.0)
                if phone
                else float(result.get("used_seconds") or clip_refs_vm.sound_key_seconds(key))
            )
            under = sorted(clip_refs_vm.held_keys(items, span, "audio", total))
            free = float(piece_sound_seconds_left(under, None, known))
            if (
                clip_refs_vm.room_left(items, span, "audio", total, cap) < 1
                or seconds > free + 0.05
            ):
                refused.append(clip_refs_vm.sound_refused(name, clip_refs_vm.sound_no_room()))
                continue
            if phone:
                item = clip_refs_vm.new_item(
                    items,
                    "audio",
                    [key],
                    start,
                    end,
                    origin=str(pick.get("origin") or "owner"),
                    source_id=str(pick.get("source_id") or ""),
                    name=name,
                )
                item["source"] = str(pick.get("source") or "upload")
            else:
                reference = result["reference"]
                item = clip_refs_vm.new_item(
                    items,
                    "audio",
                    [key],
                    start,
                    end,
                    origin=str(reference.get("origin") or "piece"),
                    source_id=str(reference.get("source_id") or pick.get("source_id") or ""),
                    name=name,
                )
                item["source"] = "pieces"
                notice = str(result.get("notice") or "")
                if not notice and result.get("trimmed"):
                    notice = clip_refs_vm.trimmed_line(float(result.get("used_seconds") or 0))
                if notice:
                    notices.append((name, notice))
            items.append(item)
            uids.append(str(item["uid"]))
        # what this «Agregar» took is let go: added, or refused (its words say why)
        self.clip_ref_pending = [
            p
            for p in self.clip_ref_pending
            if not (p.get("kind") == "audio" and str(p.get("key") or "") in done)
        ]
        if not uids:
            self.clip_ref_tab_note = " ".join(refused)
            return []
        self._clip_notice_done()
        self._clip_refs_store(items)
        self._clip_refs_unfold_for(clip_refs_vm.ref_id(uids[0]))
        self.clip_ref_tab_note = ""
        self._clip_ref_target = ""
        events = list(self._clip_close_flow())
        events += self._clip_choose(clip_refs_vm.ref_id(uids[0]))
        line = clip_refs_vm.added_many_line("audio", len(uids), int(span["n"]))
        said = (
            [clip_refs_vm.trimmed_named(title, notice) for title, notice in notices]
            if len(uids) > 1
            else list(dict.fromkeys(notice for _title, notice in notices))
        )
        self._clip_say(" ".join([line, *said, *refused]))
        return events

    def _clip_refs_put_product(self, product_id: str, name: str, keys: list[str]) -> None:
        """Decision 2: the chosen product's photos as ONE block along the whole video,
        «De tu producto» (`origin="product"`), replacing the last product's."""
        if not self._clip_ai_on() or self.brief_kind != "clip":
            return
        # code review: within the brief's 40 references — what does not fit is said
        others = sum(
            len(i.get("keys") or ()) for i in self.clip_refs if i.get("origin") != "product"
        )
        room = max(clip_refs_vm.REFERENCES_MAX - others, 0)
        photos = [k for k in dict.fromkeys(keys) if clip_refs_vm.kind_of_key(k) == "photo"]
        self._clip_refs_store(
            clip_refs_vm.product_item(self.clip_refs, product_id, name, photos[:room])
        )
        if self._clip_refs_live() and any(i.get("origin") == "product" for i in self.clip_refs):
            line = clip_refs_vm.PRODUCT_LINE.format(product=name or "tu producto")
            self._clip_say(f"{line} {clip_refs_vm.TOO_MANY}" if len(photos) > room else line)
        elif photos and not room and self._clip_refs_live():
            self._clip_say(clip_refs_vm.TOO_MANY)

    def _clip_ref_time(self, block_id: str, start: float, end: float) -> None:
        """A reference's new seconds (a handle dragged, or moved with the arrows)."""
        item = self._clip_ref_item(block_id)
        if not item:
            return
        edges = clip_refs_vm.edges_of(self._clip_ai_spans())
        self._clip_notice_done()
        self._clip_refs_store(
            clip_refs_vm.set_time(
                self.clip_refs, item["uid"], start, end, self._clip_refs_total(), edges=edges
            )
        )
        self._clip_ref_said(block_id)

    def _clip_ref_shift(self, block_id: str, start: float, row: int | None = None) -> None:
        item = self._clip_ref_item(block_id)
        if not item:
            return
        edges = clip_refs_vm.edges_of(self._clip_ai_spans())
        total = self._clip_refs_total()
        # UX + code review: whether the row asked for is refused, decided on the rows as
        # they are BEFORE the move (they are renumbered and restacked after it)
        why, product, kept = (
            clip_refs_vm.row_refusal(
                self.clip_refs, item["uid"], start, total, edges=edges, row=row
            )
            if row is not None
            else ("", "", True)
        )
        was = (item.get("start"), item.get("end"))
        self._clip_notice_done()
        self._clip_refs_store(
            clip_refs_vm.shift(self.clip_refs, item["uid"], start, total, edges=edges, row=row)
        )
        self._clip_ref_said(block_id)
        if not why:
            return
        now = self._clip_ref_item(block_id)
        if not now:
            return
        refused = clip_refs_vm.row_refused_line(
            now,
            clip_refs_vm.numbers_of(self.clip_refs, total),
            product if why == "product" else None,
            kept=kept,
        )
        # its seconds changed too: the row's words, then where it is used now
        moved = (now.get("start"), now.get("end")) != was
        said = self.clip_edit_notice
        self.clip_edit_notice = f"{refused} {said}" if moved and said else refused

    def _clip_ref_said(self, block_id: str) -> None:
        """The live line once a reference moved: where it is used now."""
        row = next((r for r in self._clip_ref_rows() if r["id"] == block_id), None)
        if row is None:
            return
        used_by = self._clip_refs_plan().get("used_by") or {}
        uid = clip_refs_vm.uid_of(block_id)
        used = list(used_by.get(uid, ()))
        item = self._clip_ref_item(block_id)
        numbers = clip_refs_vm.numbers_of(self.clip_refs, self._clip_refs_total())
        self.clip_edit_notice = clip_refs_vm.now_line(item, numbers, used)

    def _clip_ref_key(self, block_id: str, edge: str, key: str) -> None:
        """The keyboard on a reference: ←/→ ½ s (on a handle, that edge), ↑/↓ a row."""
        row = next((r for r in self._clip_ref_rows() if r["id"] == block_id), None)
        if row is None:
            return
        start = float(row["start"])
        end = start + float(row["length"])
        if key in ("ArrowUp", "ArrowDown") and not edge:
            lane = int(row["lane"]) + (-1 if key == "ArrowUp" else 1)
            kind = row.get("ref_kind", "")
            rows_of_kind = 1 + max(
                (int(i.get("row") or 0) for i in self.clip_refs if i.get("kind") == kind),
                default=0,
            )
            # as the drag: ↓ on the last row opens no new one (rows come by themselves)
            if 0 <= lane < rows_of_kind:
                self._clip_ref_shift(block_id, start, lane)
            return
        if key not in ("ArrowLeft", "ArrowRight"):
            return
        step = timeline_vm.STEP_S * (-1 if key == "ArrowLeft" else 1)
        if edge == "start":
            self._clip_ref_time(block_id, start + step, end)
        elif edge == "end":
            self._clip_ref_time(block_id, start, end + step)
        else:
            self._clip_ref_shift(block_id, start + step)

    def _clip_ref_drop(self, block_id: str, what: str, number: float) -> None:
        """A reference dragged: «time» (its new start), «time@N» (…on row N of its kind),
        «start»/«end» (a handle released at that second)."""
        row = next((r for r in self._clip_ref_rows() if r["id"] == block_id), None)
        if row is None:
            return
        start = float(row["start"])
        end = start + float(row["length"])
        if what == "start":
            self._clip_ref_time(block_id, min(number, end - clip_refs_vm.MIN_S), end)
        elif what == "end":
            self._clip_ref_time(block_id, start, max(number, start + clip_refs_vm.MIN_S))
        elif what == "time" or what.startswith("time@"):
            lane = what.partition("@")[2]
            self._clip_ref_shift(block_id, number, int(lane) if lane.isdigit() else None)

    def _clip_ref_remove(self, block_id: str) -> list[Any]:
        """«Quitar» on the bar, without asking: free, and put back as easily."""
        item = self._clip_ref_item(block_id)
        if not item:
            return []
        track, place = self._clip_track_place(block_id)
        numbers = clip_refs_vm.numbers_of(self.clip_refs, self._clip_refs_total())
        self._clip_notice_done()
        self._clip_refs_store(clip_refs_vm.remove(self.clip_refs, item["uid"]))
        self.clip_edit_notice = clip_refs_vm.removed_line(item, numbers)
        return self._clip_removed(track, place)

    @rx.event
    def remove_clip_ref_photo(self, key: str) -> list[Any]:
        """A product's block: one of its photos out («Quitar esta foto»)."""
        block = self.clip_edit_block
        item = self._clip_ref_item(block)
        if not item or key not in (item.get("keys") or ()):
            return []
        self._clip_notice_done()
        product = str(item.get("name") or "").strip() or "tu producto"
        self._clip_refs_store(clip_refs_vm.remove_key(self.clip_refs, item["uid"], key))
        if not self._clip_ref_item(block):
            events = self._clip_choose("")
            self.clip_edit_notice = clip_refs_vm.LAST_PHOTO_REMOVED_LINE.format(product=product)
            if self._clip_ref_last_gone():
                # m-25142725 (plegar, mockup 06): no reference left — «Agregar»
                events.append(rx.call_script(clip_refs_vm.last_removed_focus_script(None)))
            return events
        self.clip_edit_notice = clip_refs_vm.PHOTO_REMOVED_LINE.format(product=product)
        return []

    @rx.event
    def copy_clip_ref_to_video(self) -> list[Any]:
        """Decision 6, «Usar también en el video»: the chosen photo or video reference
        goes as a block of its own on «Fotos y videos», at the join nearest where it
        starts — what comes after moves on. It counts for the 8 blocks and the 60 s; a
        file already on «Fotos y videos» is not put twice (one block per file). Free: the
        two are copies apart (the same key may be in `segments` and `clip_references`)."""
        block = self.clip_edit_block
        item = self._clip_ref_item(block)
        if not item or item.get("kind") == "audio" or item.get("origin") == "product":
            return []
        key = str((item.get("keys") or [""])[0])
        media = self._clip_tl_media()
        if any(m.get("key") == key for m in media):
            self._clip_say(clip_refs_vm.ALREADY_IN_VIDEO[str(item["kind"])])
            return []
        why = ai_block_vm.add_reason(
            self._clip_ai_segments(), avatars=len(self._clip_avatar_entries())
        )
        if clip_editor_vm.timeline_full(media):
            self._clip_say(clip_editor_vm.FULL_LINE)
            return []
        if item["kind"] == "video" and not clip_gallery_vm.room(
            clip_gallery_vm.VIDEO, len(self.clip_images), len(self.clip_videos), 0
        ):
            # code review: the Clip's own 3 videos, the same note «Subir» says
            self._clip_say(clip_editor_vm.video_cap_line(1, most=clip_gallery_vm.MAX_VIDEOS))
            return []
        if why and why != ai_block_vm.FULL_AI_LINE:
            self._clip_say(why)  # 60 s already: nothing more fits
            return []
        row = next((r for r in self._clip_ref_rows() if r["id"] == block), None)
        if row is None:
            return []
        # code review: the copy must fit whole under 60 s — a photo its seconds, a video
        # its known length (else the reference's own)
        needed = (
            clip_editor_vm.PHOTO_SECONDS
            if item["kind"] == "photo"
            else float(self.clip_media_seconds.get(key) or float(row["length"]))
        )
        laid = ai_block_vm.laid_seconds(self._clip_ai_segments())
        if laid + needed > ai_block_vm.CLIP_MAX_SECONDS + 1e-6:
            self._clip_say(clip_refs_vm.NO_ROOM_IN_VIDEO)
            return []
        at = clip_refs_vm.nearest_join(media, float(row["start"]))
        what = clip_refs_vm.subject(
            item, clip_refs_vm.numbers_of(self.clip_refs, self._clip_refs_total())
        )[0]
        before = self._clip_edit_snapshot()
        self._clip_aim(at)
        # its own source when known (a product's, a copy of an own block's), else «upload»
        entry = {"key": key, "name": Path(key).name, "source": str(item.get("source") or "upload")}
        if item["kind"] == "photo":
            self.clip_images = [*self.clip_images, {**entry, "role": "product"}]
        else:
            self.clip_videos = [*self.clip_videos, entry]
        self._sync_clip_frames()  # third review: as `_clip_move_media` (its place, frames)
        self._clip_insert_at = -1
        self._clip_jump_s = -1.0
        self._clip_edit_changed(before)
        placed = self._clip_tl_media()
        spot = next((n for n, m in enumerate(placed) if m.get("key") == key), -1)
        if spot >= 0:
            self.clip_edit_notice = clip_refs_vm.COPIED_TO_VIDEO.format(
                what=what,
                clock=timeline_vm.clock(clip_editor_vm.block_start(placed, spot)),
                block=timeline_vm.media_label(placed[spot], spot + 1),
            )
            self.clip_edit_notice = self._clip_with_follow(self.clip_edit_notice)
        return []

    @rx.var
    def clip_ref_copy_shown(self) -> bool:
        """«Usar también como referencia» in the panel of an own photo or video."""
        if not self._clip_refs_live():
            return False
        chosen = self.clip_tl_chosen
        # m-25143472: a block that only guides the AI is MOVED («Pasar a referencias»)
        if chosen.get("nfv"):
            return False
        return chosen.get("kind", "") in ("photo", "video")

    @rx.event
    def copy_clip_block_to_refs(self) -> list[Any]:
        """Decision 5, «Usar también como referencia»: the chosen own photo or video
        copied JUST UNDER its block, on «Fotos/Videos de referencia» — under no AI part,
        the live line says so (`reference_unused`)."""
        if not self._clip_refs_live():
            return []
        block = self.clip_edit_block
        row = next((r for r in self._clip_tl_rows() if r["id"] == block), None)
        media = next((m for m in self._clip_tl_media() if m["id"] == block), None)
        if row is None or media is None or row.get("kind") not in ("photo", "video"):
            return []
        key = str(media.get("key") or "")
        kind = clip_refs_vm.kind_of_key(key)
        if kind not in ("photo", "video"):
            self._clip_say(clip_refs_vm.WRONG_TYPE)
            return []
        if sum(len(i.get("keys") or ()) for i in self.clip_refs) >= clip_refs_vm.REFERENCES_MAX:
            self._clip_say(clip_refs_vm.TOO_MANY)
            return []
        start = float(row["start"])
        end = start + float(row["length"])
        # code review: never past the cap of a part it would land under
        plan_now = self._clip_refs_plan()
        for span in self._clip_ai_spans():
            if clip_refs_vm.applies(start, end, span["start"], span["end"]):
                full = clip_refs_vm.room_for(plan_now, int(span["entry"]), kind)
                if full:
                    self._clip_say(full)
                    return []
        item = clip_refs_vm.new_item(self.clip_refs, kind, [key], start, end)
        owned = next((i for i in (*self.clip_images, *self.clip_videos) if i.get("key") == key), {})
        item["source"] = str(owned.get("source") or "upload")
        self._clip_notice_done()
        self._clip_refs_store([*self.clip_refs, item])
        # m-25142725 (plegar, question 4 = A): adding a reference — whatever the way —
        # unfolds the part it falls in (despliegue por parte), the new one chosen with its
        # panel open
        events: list[Any] = []
        if self._clip_refs_folded():
            self._clip_refs_unfold_for(clip_refs_vm.ref_id(item["uid"]))
            events = self._clip_choose(clip_refs_vm.ref_id(item["uid"]))
        used = (self._clip_refs_plan().get("used_by") or {}).get(item["uid"], [])
        article = "la" if row["kind"] == "photo" else "el"
        line = clip_refs_vm.COPIED_TO_REFS.format(
            what=f"{article} {clip_refs_vm.lower_label(row['label'])}",
            track=clip_refs_vm.TRACK_NAMES[kind],
        )
        self.clip_edit_notice = line if used else f"{line} {clip_refs_vm.COPIED_UNUSED}"
        return events

    # -- m-25143472: what only guides the AI, inside the video (P5, P6, P7, P9) ----------

    def _clip_pin_keys(self) -> set[str]:
        return {str(s.get("image_key") or "") for s in self.source_pins} - {""}

    def _clip_nfv_keys(self, media: Sequence[Mapping[str, Any]] | None = None) -> dict[str, str]:
        """The timeline's photos and videos that only guide the AI, by their KEY as the
        server judges them (`clip_refs_vm.guide_only`: a stock key, a Pin's image) —
        key → "stock"/"pinterest". Only with the AI parts on."""
        if not self._clip_ai_on():
            return {}
        pins = self._clip_pin_keys()
        out: dict[str, str] = {}
        for item in media if media is not None else self._clip_tl_media():
            if item.get("kind") not in ("photo", "video"):
                continue
            key = str(item.get("key") or "")
            found = clip_refs_vm.guide_only(key, pins)
            if found:
                out[key] = found
        return out

    def _clip_nfv_blocks(self) -> list[dict[str, str]]:
        """P9=A: each block `j` the server would refuse with `reference_not_for_video`
        (`segments[j].key`, the contract's own `not_for_video_problems`), as the card
        under the line names it — «La foto 3 de «Fotos y videos» es de Inspiración…» —
        with its short words for «Siguiente» and what its buttons do."""
        if not self._clip_ai_on():
            return []
        segments = self._clip_ai_segments()
        pins = self._clip_pin_keys()
        bad = clip_refs_vm.not_for_video_blocks(segments, pins)
        if not bad:
            return []
        media = self._clip_tl_media()
        with_ai = bool(self._clip_ai_tokens())
        out: list[dict[str, str]] = []
        # code review: the block is found by `segments[j].key` (never its position), and
        # one card per file — a video cut in pieces is one file
        seen: set[str] = set()
        for at in bad:
            key = str(segments[at].get("key") or "") if at < len(segments) else ""
            if not key or key in seen:
                continue
            seen.add(key)
            place = next((n for n, m in enumerate(media) if str(m.get("key")) == key), -1)
            if place < 0:
                continue
            item = media[place]
            kind = "video" if item.get("kind") == "video" else "photo"
            source = clip_refs_vm.guide_only(key, pins) or "stock"
            n = place + 1
            out.append(
                {
                    "id": str(item["id"]),
                    "kind": kind,
                    "text": clip_refs_vm.nfv_card(kind, n, source, ai_parts=with_ai),
                    "foot": clip_refs_vm.nfv_foot(kind, n, source, ai_parts=with_ai),
                    "see": clip_refs_vm.SEE_BLOCK[kind].format(n=n),
                    "move": "1" if with_ai else "",
                }
            )
        return out

    @rx.var
    def clip_nfv_cards(self) -> list[dict[str, str]]:
        """The card under the line for each block that only guides the AI (P9=A), with
        «Pasar a referencias» (with AI parts) and «Ver la foto n»."""
        return self._clip_nfv_blocks()

    @rx.var
    def clip_nfv_chosen(self) -> dict[str, str]:
        """The panel of the chosen block of «Fotos y videos» when it only guides the AI:
        what it is and «Pasar a referencias» with the AI part it lands under; without AI
        parts only how to fix it (every field "" for any other block)."""
        none = {"text": "", "hint": "", "move": "", "move_help": ""}
        block = self.clip_edit_block
        if not block or not self._clip_ai_on():
            return none
        media = self._clip_tl_media()
        at = next((n for n, m in enumerate(media) if m["id"] == block), -1)
        if at < 0:
            return none
        item = media[at]
        source = self._clip_nfv_keys(media).get(str(item.get("key") or ""), "")
        if not source:
            return none
        rows = timeline_vm.media_blocks([dict(m) for m in media])
        start = float(rows[at]["start"])
        span = clip_refs_vm.nearest_span(
            self._clip_ai_spans(), start, start + float(rows[at]["length"])
        )
        kind = "video" if item.get("kind") == "video" else "photo"
        return clip_refs_vm.nfv_panel(kind, source, n_part=int(span["n"]) if span else 0)

    @rx.event
    def move_clip_block_to_refs(self, block_id: str = "") -> list[Any]:
        """P5=A, «Pasar a referencias»: the block of «Fotos y videos» that only guides the
        AI leaves the video (what came after moves up, as when it is taken out) and goes
        on «Fotos/Videos de referencia» under the nearest AI part, with its same length.
        Moved, never copied. Free."""
        block = str(block_id or self.clip_edit_block)
        if not self._clip_refs_live():
            return []
        media = self._clip_tl_media()
        at = next((n for n, m in enumerate(media) if m["id"] == block), -1)
        if at < 0:
            return []
        item = media[at]
        key = str(item.get("key") or "")
        if not self._clip_nfv_keys(media).get(key):
            return []
        kind = "video" if item.get("kind") == "video" else "photo"
        rows = timeline_vm.media_blocks([dict(m) for m in media])
        start, length = float(rows[at]["start"]), float(rows[at]["length"])
        span = clip_refs_vm.nearest_span(self._clip_ai_spans(), start, start + length)
        if span is None:
            return []
        # code review: a piece of the own video cut with «Cortar» moves alone (the other
        # pieces stay); otherwise the file leaves whole — every block it has, said
        piece = (
            len(self.clip_cut_pieces) > 1
            and key == self._clip_edit_key()
            and block in self._clip_media_ids()
        )
        seconds = (
            length
            if piece
            else sum(
                float(r["length"])
                for r, m in zip(rows, media, strict=True)
                if str(m.get("key")) == key
            )
        )
        return self._clip_move_to_refs(
            key,
            kind,
            str(span["id"]),
            block_n=at + 1,
            piece_block=block if piece else "",
            seconds=seconds,
        )

    @rx.var
    def clip_media_to_refs(self) -> bool:
        """P6=A: the Clip has AI parts — «Foto o video» does not offer Inspiración nor
        Pinterest, and a box at its end leads to «Mostrar a la IA»."""
        return bool(self._clip_ai_tokens())

    @rx.var
    def clip_movable_refs(self) -> list[dict[str, str]]:
        """P7=A: the Clip's Inspiración and Pinterest photos and videos (never drawn on the
        timeline), each `{key, kind, name, tag, thumb}` — «Pasar a referencias» beside its
        ✕, while the Clip has AI parts."""
        if not self._clip_ai_tokens():
            return []
        out = []
        for item in (*self.clip_images, *self.clip_videos):
            source = str(item.get("source") or "")
            if source not in ("stock", "inspiration", "pinterest") or not item.get("key"):
                continue
            key = str(item["key"])
            kind = "video" if item in self.clip_videos else "photo"
            # code review: only what really only guides the AI (by its key) is offered
            guide = clip_refs_vm.guide_only(key, self._clip_pin_keys())
            if not guide:
                continue
            out.append(
                {
                    "key": key,
                    "kind": kind,
                    "name": str(item.get("name") or ""),
                    "tag": clip_refs_vm.TILE_ONLY_AI.format(
                        source=clip_refs_vm.FOREIGN_WORDS[guide]
                    ),
                }
            )
        return out

    @rx.event
    def move_clip_media_to_refs(self, key: str) -> list[Any]:
        """P7=A: an Inspiración or Pinterest file of «¿Con qué lo armamos?» passes to the
        reference tracks under the AI part at the playhead (else the nearest), as long as
        it — it was never a block of the video. Moved, never copied."""
        if not self._clip_refs_live():
            return []
        # code review: only what really only guides the AI moves (by its key)
        if not clip_refs_vm.guide_only(str(key), self._clip_pin_keys()):
            return []
        item = next((i for i in self.clip_images if i.get("key") == key), None)
        kind = "photo"
        if item is None:
            item = next((i for i in self.clip_videos if i.get("key") == key), None)
            kind = "video"
        if item is None:
            return []
        span = clip_refs_vm.target_span(self._clip_ai_spans(), self.clip_edit_playhead)
        if span is None:
            return []
        return self._clip_move_to_refs(str(key), kind, str(span["id"]), block_n=0)

    def _clip_move_to_refs(
        self,
        key: str,
        kind: str,
        part_id: str,
        *,
        block_n: int,
        piece_block: str = "",
        seconds: float = 0.0,
    ) -> list[Any]:
        """Out of the Clip's media (a piece of the own video alone: `piece_block`), onto
        the tracks under the AI part `part_id`, as long as it (P5=A, mockup 03 B), with
        its origin by its key. Everything that can refuse is asked BEFORE anything is
        taken out (code review): a refusal leaves the video as it was."""
        if sum(len(i.get("keys") or ()) for i in self.clip_refs) >= clip_refs_vm.REFERENCES_MAX:
            self._clip_say(clip_refs_vm.TOO_MANY)
            return []
        target = next((s for s in self._clip_ai_spans() if s["id"] == part_id), None)
        if target is None:
            return []
        full = clip_refs_vm.room_for(self._clip_refs_plan(), int(target["entry"]), kind)
        if full:
            self._clip_say(full)
            return []
        source = clip_refs_vm.guide_only(key, self._clip_pin_keys()) or "stock"
        held = next((i for i in (*self.clip_images, *self.clip_videos) if i.get("key") == key), {})
        name = str(held.get("name") or "")
        origin, source_id = clip_refs_vm.moved_origin(key, self.source_pins)
        pin = next((dict(s) for s in self.source_pins if s.get("image_key") == key), None)
        before = self._clip_edit_snapshot()
        self._clip_ref_change_starts()
        if piece_block:
            # only that piece leaves, as the bar's «Quitar» takes it out
            _key, index = clip_editor_vm.piece_of(piece_block)
            count = len(self._clip_pieces())
            pieces = [list(p) for n, p in enumerate(self._clip_pieces()) if n != index]
            self._clip_store_pieces(pieces)
            self._clip_fit_overlays()
            gone = self._clip_effects_follow(clip_editor_vm.removed_mapping(key, count, index))
        else:
            # out of the video exactly as the bar's «Quitar» takes it out (the AI parts
            # after it move up, their references with them; the effects follow)
            if kind == "photo":
                CreativeState.remove_clip_image.fn(self, key)
            else:
                CreativeState.remove_clip_video.fn(self, key)
            self.clip_sequence = [k for k in self.clip_sequence if k != key]
            self._clip_fit_overlays()  # a shorter video: what went past its end comes in
            gone = self._clip_effects_follow()
        self._clip_edit_changed(before)
        self._clip_refs_sync()
        # the part as it is now (a block before it left: it moved up)
        span = next((s for s in self._clip_ai_spans() if s["id"] == part_id), target)
        start, end = clip_refs_vm.landing(span)
        item = clip_refs_vm.new_item(
            self.clip_refs,
            kind,
            [key],
            start,
            end,
            origin=origin,
            source_id=source_id,
            name=name,
        )
        item["source"] = "pinterest" if origin == "pinterest" else "inspiration"
        self._clip_refs_store([*self.clip_refs, item])
        # m-25142725 (plegar): the part it went under unfolds, so the chosen one shows
        self._clip_refs_unfold_for(clip_refs_vm.ref_id(item["uid"]))
        if pin is not None and origin == "pinterest":
            # its Pin goes with it (the ✕ above let it go with the video's file)
            self.source_pins = [
                *(s for s in self.source_pins if s.get("image_key") != key),
                pin,
            ]
        events = self._clip_choose(clip_refs_vm.ref_id(item["uid"]))
        line = (
            clip_refs_vm.moved_line(kind, block_n, int(span["n"]), seconds)
            if block_n
            else clip_refs_vm.MOVED_TILE_LINE[kind].format(
                source=clip_refs_vm.FOREIGN_WORDS[source], m=span["n"]
            )
        )
        # code review: as «Quitar», an effect that went with the block is said
        self.clip_edit_notice = self._clip_with_follow(self._clip_with_gone(line, gone))
        return events

    @rx.event
    def open_clip_refs_inspiration(self) -> list[Any]:
        """P6=A, «Ir a «Mostrar a la IA»»: the tab, on «Foto», with «Inspiración gratis»
        open."""
        if not self._clip_refs_live():
            return []
        if self.clip_ref_kind != "photo":
            self.clip_ref_kind = "photo"
            self.clip_ref_pending, self.clip_ref_tab_note = clip_refs_vm.keep_kind(
                self.clip_ref_pending, "photo"
            )
        return self._clip_open_refs(source=clip_refs_vm.SRC_STOCK)

    def _clip_ai_span_map(self) -> dict[str, list[float]]:
        return {s["id"]: [s["start"], s["end"]] for s in self._clip_ai_spans()}

    def _clip_refs_sync(self) -> None:
        """Decision 3: once any change moved the AI parts (a part moved or resized, a
        block before it added, removed or trimmed, a join…), a reference that sat whole
        under one of them follows it; the others stay, and the live line says so. Compared
        with where the parts were last (`_clip_ref_spans`), so it is never done twice.
        Called once at the end of each change that may move the parts. Then (m-25142725)
        no two references of a kind are left over each other on a row: a shorter video
        cuts them to its end, and two cut onto the same seconds are taken apart — the cut
        one goes to the first row of its kind free for it (stable: a no-op when nothing
        clashes, so a total that did not change changes nothing). A reference that only
        changed row is not said: the owner did not move it."""
        self._clip_refs_follow_parts()
        if self.clip_refs:
            total = self._clip_refs_total()
            # code review: what the shorter video cut or pushed in gives way; the rest stay
            cut = clip_refs_vm.cut(self.clip_refs, total)
            stacked = clip_refs_vm.restack(self.clip_refs, total, cut)
            # `restack` only ever changes rows: the rows say whether anything moved
            if [i["row"] for i in stacked] != [int(i.get("row") or 0) for i in self.clip_refs]:
                self.clip_refs = stacked

    def _clip_refs_follow_parts(self) -> None:
        """`_clip_refs_sync`'s first half: the references under a moved AI part follow it."""
        now = self._clip_ai_span_map()
        before = dict(self._clip_ref_spans)
        self._clip_ref_spans = now
        if not self.clip_refs or not before or before == now:
            # nothing moved since: what an earlier sync of THIS change said stays (several
            # paths sync in one change; `_clip_with_follow` says it once and lets it go)
            return
        items, went, stayed = clip_refs_vm.follow(
            self.clip_refs, before, now, self._clip_refs_total()
        )
        if not went and not stayed:
            return
        self.clip_refs = items
        numbers = {s["id"]: int(s["n"]) for s in self._clip_ai_spans()}
        said = [clip_refs_vm.follow_line([numbers.get(p, 0) for p in went])] if went else []
        if stayed and self._clip_refs_folded():
            # m-25142725 (plegar §3): with the group folded, where to tap to check them —
            # it never unfolds by itself
            said.append(clip_refs_vm.stayed_folded_line(len(stayed)))
        elif stayed:
            # UX review: only one stayed — it is named, with the parts it sits under
            still = [i for i in items if str(i.get("uid")) in stayed]
            under = [
                numbers[p]
                for p in (clip_refs_vm.parts_under(still[0], before) if len(still) == 1 else [])
                if p in numbers
            ]
            said.append(
                clip_refs_vm.stayed_line(
                    still,
                    clip_refs_vm.numbers_of(items, self._clip_refs_total()),
                    under,
                )
            )
        # a second sync of the same change replaces what the first one said (never twice)
        line = self.clip_edit_notice
        previous = self._clip_ref_followed
        if previous:
            line = line.replace(previous, "").strip()
        self._clip_ref_followed = " ".join(said)
        # last review: the line of before this change is never kept in front of the words
        # — only what THIS change wrote goes first (`_clip_ref_own`)
        self.clip_edit_notice = self._clip_join_follow(line if self._clip_ref_own else "")

    def _clip_ref_change_starts(self) -> None:
        """A change of the editor starts: what the references said about an earlier one
        goes, and nothing of this change has written the live line yet."""
        self._clip_ref_followed = ""
        self._clip_ref_own = False

    def _clip_ref_whole_under(self, block_id: str) -> list[str]:
        """The references whole under the AI part `block_id` now."""
        if not self.clip_refs:
            return []
        return clip_refs_vm.whole_under(
            clip_refs_vm.resolved(self.clip_refs, self._clip_refs_total()),
            self._clip_ai_span_map(),
            block_id,
        )

    def _clip_with_follow(self, line: str) -> str:
        """`line` — this change's own words — and, after it, what the references under a
        moved AI part did, said once at the end. Marks the line as this change's."""
        self._clip_ref_own = True
        return self._clip_join_follow(line)

    def _clip_join_follow(self, line: str) -> str:
        said = self._clip_ref_followed
        if not said:
            return line
        line = line.replace(said, "").strip()
        return " ".join(w for w in (line, said) if w)

    # -- ED-10 m-25026648: the timeline -------------------------------------------------

    def _clip_tl_media(self) -> list[dict[str, object]]:
        """«Fotos y videos» on the timeline (`clip_editor_vm.timeline_media`), each photo
        block at its own seconds and turn (ED-14, `clip_photos_vm.apply_photo_settings`):
        every reader — the rows, the preview, the recipe, where a new block goes — sees
        them."""
        own = self._clip_edit_key()
        known = self._clip_cut_known()
        media = clip_editor_vm.timeline_media(
            self._clip_strip(),
            own_key=own if known else "",
            cut_start=self.clip_cut_start,
            cut_end=self._clip_end_real() if known else 0.0,
            speed=self.clip_edit_speed_real,
            rotate=self.clip_rotate,
            lengths={
                **self.clip_media_seconds,
                **({own: self.clip_source_seconds} if known else {}),
            },
            pieces=self.clip_cut_pieces if known else [],
        )
        media = clip_photos_vm.apply_photo_settings(
            media, self.clip_photo_seconds, self.clip_photo_turns
        )
        # ED-07: the AI parts in their places — a block like any other from here on;
        # m-25112921: and the avatars, built by their own module
        parts = self.clip_ai_parts if self._clip_ai_on() else []
        avatars = self._clip_avatar_entries()
        if parts or avatars:
            extra = {
                clip_avatar_vm.token_of(str(e["uid"])): clip_avatar_vm.track_item(e, 1)
                for e in avatars
            }
            media = ai_block_vm.timeline_items(media, self._clip_order_keys(), parts, extra)
            count = 0
            for item in media:
                if item.get("kind") == clip_avatar_vm.KIND:
                    count += 1
                    item["avatar_n"] = count  # its number among the avatars, in track order
        # m-25114465: each join's choice, on the block after it (and its overlap on the
        # block before): every reader then lays the blocks as the video comes out
        return clip_joins_vm.apply_joins(
            media,
            self.clip_block_joins,
            enabled=clip_joins_vm.joins_enabled(),
            local=self.clip_editor_shown,
            seconds=self.clip_join_seconds,
            directions=self.clip_join_dirs,
        )

    # -- m-25114465 «Tocar la unión»: how two blocks of «Fotos y videos» meet -------------

    def _clip_join_rows(self) -> list[dict[str, str]]:
        """`clip_joins_vm.join_rows` of the timeline now ([] off the switch)."""
        if not clip_joins_vm.joins_enabled() or not self.clip_editor_shown:
            return []
        media = self._clip_tl_media()
        starts = [clip_editor_vm.block_start(media, index) for index in range(len(media))]
        return clip_joins_vm.join_rows(
            media,
            clip_editor_vm.timeline_segments(media),
            local=self.clip_editor_shown,
            open_id=self.clip_join_open,
            starts=starts,
        )

    @rx.var
    def clip_tl_joins(self) -> list[dict[str, str]]:
        """Every join between two blocks, as the timeline draws them (`join_rows`) — read
        ONCE per change: the other join vars and the events read these rows."""
        return self._clip_join_rows()

    @rx.var
    def clip_join_chosen(self) -> dict[str, str]:
        """The open join's row ({} = none open)."""
        open_id = self.clip_join_open
        return next((row for row in self.clip_tl_joins if row["id"] == open_id), {})

    @rx.var
    def clip_join_hint(self) -> str:
        """ux review: how to find the joins («Toca el punto…») — with two blocks or more,
        until the owner chooses ANY join the first time, «Corte» included
        (`clip_join_used`)."""
        rows = self.clip_tl_joins
        if not rows or self.clip_join_used:
            return ""
        return clip_joins_vm.FIND_HINT

    @rx.var
    def clip_join_slower(self) -> str:
        """ux review: beside «Crear», only while some join is not «Corte» — and only with
        the join's panel CLOSED (open, the panel says it itself: never twice)."""
        if self.clip_join_open:
            return ""
        return clip_joins_vm.slower_line([row["kind"] for row in self.clip_tl_joins])

    @rx.var
    def clip_join_choices(self) -> list[dict[str, str]]:
        """The open join's choices (`option_rows`: «Corte», then what fits)."""
        row = self.clip_join_chosen
        return clip_joins_vm.option_rows(row) if row else []

    @rx.event
    def open_clip_join(self, block_id: str) -> list[rx.event.EventSpec]:
        """A join tapped (or Enter): its panel shows, nothing else chosen; tapped again,
        it closes."""
        if not any(row["id"] == block_id for row in self.clip_tl_joins):
            return []
        was = self.clip_join_open
        events = list(self._clip_choose(""))  # (it closes any join too)
        self.clip_join_open = "" if was == block_id else block_id
        if self.clip_join_open:
            # ux review: its panel comes into view, the focus on the option marked
            events.append(rx.call_script(f"window.__qTimeline?.revealJoin({json.dumps(block_id)})"))
        return events

    @rx.event
    def close_clip_join(self) -> list[rx.event.EventSpec]:
        """«Listo» on a join's panel: it closes and the focus goes back to its point."""
        block_id = self.clip_join_open
        self.clip_join_open = ""
        if not block_id:
            return []
        return [rx.call_script(f"window.__qTimeline?.focusJoin({json.dumps(block_id)})")]

    @rx.event
    def set_clip_join(self, value: str | list[str]) -> None:
        """The open join takes `value` — only a kind it offers now («Corte» always)."""
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        kind = value[0] if isinstance(value, list) and value else value
        row = self.clip_join_chosen
        if not row or not isinstance(kind, str) or kind not in row["offered"].split(","):
            return
        media = self._clip_tl_media()
        ids = clip_joins_vm.segment_ids(media)
        at = ids.index(row["id"]) if row["id"] in ids else 1
        joins = dict(self.clip_block_joins)
        seconds = dict(self.clip_join_seconds)
        if kind == clip_joins_vm.CUT:
            joins.pop(row["id"], None)
        else:
            # Deivid 2026-11-26: it starts at the library's default, or at the longest
            # that fits when the default does not
            fit = clip_joins_vm.fit_seconds(clip_editor_vm.timeline_segments(media), at, kind)
            start = clip_joins_vm.start_seconds(kind, fit)
            if start is None:
                return
            joins[row["id"]] = kind
            seconds[row["id"]] = start
        self.clip_join_seconds = seconds
        self.clip_join_used = True
        self._clip_keep_joins(clip_joins_vm.clean_joins(joins, media))
        self._clip_notice_done()
        self.clip_edit_notice = clip_joins_vm.put_line(
            row["before_label"], row["after_label"], kind
        )
        self._clip_ref_own = True
        # code review: a join moves the parts after it — their references go with them
        self._clip_refs_sync()

    def _clip_keep_joins(self, joins: dict[str, str]) -> None:
        """The joins kept, with only their own durations and directions."""
        self.clip_block_joins = joins
        self.clip_join_seconds = clip_joins_vm.clean_by_join(self.clip_join_seconds, joins)
        self.clip_join_dirs = clip_joins_vm.clean_by_join(self.clip_join_dirs, joins)

    @rx.var
    def clip_join_seconds_value(self) -> float:
        """The open join's duration bar: its value, and its ends (`join_rows`)."""
        return float(self.clip_join_chosen.get("seconds") or 0.0)

    @rx.var
    def clip_join_seconds_min(self) -> float:
        return float(self.clip_join_chosen.get("seconds_min") or 0.0)

    @rx.var
    def clip_join_seconds_max(self) -> float:
        return float(self.clip_join_chosen.get("seconds_max") or 0.0)

    @rx.var
    def clip_join_directions(self) -> list[dict[str, str]]:
        """The open wipe's directions (`direction_rows`)."""
        row = self.clip_join_chosen
        return clip_joins_vm.direction_rows(row) if row.get("has_direction") else []

    @rx.event
    def set_clip_join_seconds(self, value: list[float] | float | str) -> None:
        """The duration bar (0,1 s a step; Radix sends a list). Never past what fits now
        (`fit_seconds`, the server's room): a longer value is brought to it."""
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        row = self.clip_join_chosen
        seconds = clip_joins_vm.seconds_from_slider(value)
        if not row or not row.get("has_seconds") or seconds is None or not row.get("fit"):
            return
        low, fit = float(row["seconds_min"]), float(row["fit"])
        chosen = min(max(clip_joins_vm.snap_seconds(seconds), low), fit)
        if abs(chosen - float(row["seconds"] or 0)) < 1e-9:
            return
        self.clip_join_seconds = {**self.clip_join_seconds, row["id"]: chosen}
        self._clip_notice_done()
        self.clip_edit_notice = clip_joins_vm.seconds_put_line(
            row["before_label"], row["after_label"], chosen
        )
        self._clip_ref_own = True
        self._clip_refs_sync()

    @rx.event
    def set_clip_join_direction(self, value: str | list[str]) -> None:
        """A wipe's direction («Izquierda · Derecha · Arriba · Abajo»)."""
        way = value[0] if isinstance(value, list) and value else value
        row = self.clip_join_chosen
        if not row or not row.get("has_direction") or not isinstance(way, str):
            return
        if way not in row["directions"].split(",") or way == row["direction"]:
            return
        self.clip_join_dirs = {**self.clip_join_dirs, row["id"]: way}
        self._clip_notice_done()
        self.clip_edit_notice = clip_joins_vm.direction_put_line(row["after_label"], way)

    def _clip_effect_resolved(
        self, media: list[dict[str, object]] | None = None
    ) -> list[dict[str, object]]:
        """ED-04: the effects put, at their seconds now (`resolve_effect_uses`: one stuck
        to its blocks follows them)."""
        media = self._clip_tl_media() if media is None else media
        return clip_editor_vm.resolve_effect_uses(self.clip_effect_uses, media)

    def _clip_text_resolved(
        self, media: list[dict[str, object]] | None = None
    ) -> list[dict[str, object]]:
        """ED-13: the texts put, at their seconds now (`resolve_text_uses`: one stuck to
        its blocks follows them; one with its own seconds stays inside the video)."""
        media = self._clip_tl_media() if media is None else media
        return clip_texts_vm.resolve_text_uses(self.clip_text_uses, media)

    def _clip_tl_overlays(self, media: list[dict[str, object]]) -> list[dict[str, object]]:
        """«Textos» then «Efectos» (ED-13: the written texts in time order, a text in a
        clash marked `warn`)."""
        return clip_editor_vm.timeline_overlays(
            texts=clip_texts_vm.timeline_text_overlays(
                self._clip_text_resolved(media), subtitles=self._clip_subtitles_on()
            ),
            effect_uses=self._clip_effect_resolved(media),
        )

    def _clip_tl(self) -> tuple[list[dict[str, object]], list[dict[str, object]], float]:
        media = self._clip_tl_media()
        total = clip_editor_vm.media_total(media)
        return media, self._clip_tl_overlays(media), total

    def _clip_block_thumbs(self) -> dict[str, str]:
        """ED-11 (m-25026650): each file's picture on the timeline, a backend path ("" =
        the icon and the name) — only what the screen already holds
        (`clip_editor_vm.block_thumbs`)."""
        return clip_editor_vm.block_thumbs(
            self._clip_strip(),
            views=self.piece_views,
            posters=self._clip_posters,
            is_served=upload_served,
        )

    def _clip_tl_rows(self) -> list[dict[str, str]]:
        """Every block's row (media, texts, effects), for the chosen one and the panel.
        The own video's pieces and the texts and effects have handles the screen moves
        (ED-03: a piece is trimmed or lengthened inside its video, `trim_bounds`); a photo
        has its end handle and its panel's limit line (ED-14, `_clip_photo_fields`);
        other videos have none yet (a later ticket)."""
        media, overlays, total = self._clip_tl()
        mine = self._clip_edit_key()
        own = mine if self._clip_can_cut() else ""
        pieces = self._clip_pieces() if own else []
        rows = timeline_vm.media_blocks(media)  # type: ignore[arg-type]
        full = clip_editor_vm.timeline_full(media)
        thumbs = self._clip_block_thumbs()
        guides = self._clip_nfv_keys(media)
        # m-25205615: how long the video lasts now — the seconds bars of an AI part stop
        # where its 60 s do (only read when an AI part is on the timeline)
        laid = (
            sum(timeline_vm.media_length(m) for m in media)  # type: ignore[arg-type]
            if any(m.get("kind") in (ai_block_vm.TL_KIND, clip_avatar_vm.KIND) for m in media)
            else 0.0
        )
        for position, (row, item) in enumerate(zip(rows, media, strict=True)):
            # ED-11: the file's picture (every piece of a file shows the same one)
            row["thumb"] = thumbs.get(str(item["key"]), "")
            # m-25143472: a file that only guides the AI, judged by its key as the server
            # does (a stock copy marked as the owner's too): amber, with its panel
            row["nfv"] = guides.get(str(item["key"]), "")
            if row["nfv"]:
                row["warn"] = "1"
                # UX review: «Foto 3 · Inspiración», and its name says why it is amber
                row.update(clip_refs_vm.nfv_row(row, row["nfv"]))
            # ED-11b: an uploaded video's frame strip, once the server made it (its cells:
            # `clip_tl_frames`); until then the picture of before
            drawn = self._clip_strip_draw(item)
            if drawn is not None:
                row.update(drawn[1])
            # `mine`: a piece of the editor's own video; `own`: …and it can be cut now
            key, index = clip_editor_vm.piece_of(row["id"])
            row["mine"] = "1" if mine and key == mine else ""
            row["own"] = "1" if own and key == own else ""
            # m-25114465 (live test): why a piece of the own video cannot be cut, from
            # THIS block's facts
            row["cut_note"] = self._clip_cut_note(key) if row["mine"] and not row["own"] else ""
            row["handles"] = ""
            if row["own"] and 0 <= index < len(pieces):
                row.update(self._clip_handle_fields(pieces[index]))
            elif item.get("kind") == "photo":
                # ED-14: a photo's end handle and the panel's line at its edges
                row.update(self._clip_photo_fields(item, full, media))
            elif item.get("kind") == clip_avatar_vm.KIND:
                # m-25112921: an avatar — its name, its seconds and its two bars (the
                # screen's seconds: the server takes none)
                row.update(
                    clip_avatar_vm.row_fields(
                        item,
                        self._clip_avatar_entry(str(item["id"])),
                        start_s=float(row["start"]),
                        clip_seconds=laid,
                        before_frames=clip_joins_vm.frames_of(item.get("join_s")),
                        after_frames=clip_joins_vm.frames_of(item.get("tail_s")),
                        fps=clip_joins_vm.rate(),
                        free_frames=clip_joins_vm.min_free_frames(),
                    )
                )
            elif item.get("kind") == ai_block_vm.TL_KIND:
                # ED-07: a «parte con IA» — its badge, line, state and poster; no handles
                plan = self._clip_ai_plan(str(item["id"]))
                # D9 P1 = B: what the block before lets the start bar do
                edge, off = self._clip_ai_edge_info(media, position)
                row.update(
                    ai_block_vm.row_fields(
                        item,
                        plan,
                        start_s=float(row["start"]),
                        poster=self._clip_ai_poster(plan, int(item.get("entry") or 0)),  # type: ignore[call-overload]
                        has_product=self._clip_has_product(),
                        state=self._clip_ai_state(str(item["id"])),
                        clip_seconds=laid,
                        before_frames=clip_joins_vm.frames_of(item.get("join_s")),
                        after_frames=clip_joins_vm.frames_of(item.get("tail_s")),
                        fps=clip_joins_vm.rate(),
                        free_frames=clip_joins_vm.min_free_frames(),
                        edge=edge,
                        off=off,
                    )
                )
        return [
            *rows,
            *timeline_vm.overlay_blocks(overlays, "text", total),  # type: ignore[arg-type]
            *timeline_vm.overlay_blocks(overlays, "effect", total),  # type: ignore[arg-type]
            # m-25142725: the reference tracks' blocks (none without AI parts)
            *self._clip_ref_rows(),
        ]

    # -- ED-11b m-25029110: the frame strip under each uploaded video's block -------------

    def _clip_strip_of(self, key: str) -> dict[str, Any]:
        """`key`'s strip as read for the session's business ({} = none yet)."""
        strip = self._clip_frame_strips.get(key)
        return strip if isinstance(strip, dict) and strip.get("url") else {}

    def _clip_strip_draw(
        self, item: Mapping[str, object]
    ) -> tuple[list[dict[str, str]], dict[str, str]] | None:
        """One video block's strip, computed once: its cells (`timeline_vm.strip_cells`:
        the tiles of the stretch it uses, at its speed) and its row's style
        (`strip_style`); None without a strip or without a cell to draw."""
        if item.get("kind") != "video":
            return None
        strip = self._clip_strip_of(str(item.get("key") or ""))
        if not strip:
            return None
        try:
            cells = timeline_vm.strip_cells(
                float(item["src_start"]),  # type: ignore[arg-type]
                float(item["src_end"]),  # type: ignore[arg-type]
                timeline_vm.speed_of(dict(item)),
                frames=int(strip["frames"]),
                columns=int(strip["columns"]),
                rows=int(strip["rows"]),
                interval_s=float(strip.get("interval_s") or 1),
                offset_s=float(strip.get("offset_s", 0.5)),
            )
            style = timeline_vm.strip_style(
                str(strip["url"]),
                columns=int(strip["columns"]),
                rows=int(strip["rows"]),
                tile_width=int(strip["tile_width"]),
                tile_height=int(strip["tile_height"]),
            )
        except (KeyError, TypeError, ValueError):
            return None
        return (cells, style) if cells and style["strip"] else None

    @rx.var
    def clip_tl_frames(self) -> dict[str, list[dict[str, str]]]:
        """ED-11b: each video block's strip cells, by the block's id (a block with no
        strip is left out: it keeps its picture)."""
        if not self._clip_frame_strips:
            return {}
        frames: dict[str, list[dict[str, str]]] = {}
        for item in self._clip_tl_media():
            drawn = self._clip_strip_draw(item)
            if drawn is not None:
                frames[str(item["id"])] = drawn[0]
        return frames

    @rx.var
    def clip_strip_videos(self) -> str:
        """ED-11b: the hidden strip reader's React key — the Clip's videos AND the blocks
        of «Fotos y videos» as laid now — so a video added or taken away, and any change
        of the timeline (a trim, a cut, a move, a speed), mounts it again
        (`watch_clip_frame_strips`, which arms a reader only when none is alive: live
        test 2026-11-26, a reader that gave up is armed again when the owner touches the
        editor)."""
        if not self.clip_editor_shown:
            return ""
        keys = upload_preview_state.strip_video_keys(self.clip_videos)
        if not keys:
            return ""
        laid = ";".join(
            f"{row['id']}@{row['start']}+{row['length']}" for row in self.clip_tl_media_rows
        )
        return "|".join(keys) + "#" + laid

    def _clip_strips_settled(self, keys: Sequence[str], tenant: str) -> bool:
        """A reader need not start: one is alive for these videos and business (it keeps
        its own waits), or the last reader of these videos ended with nothing on its way
        a short while ago — strips made (their paths still good:
        `PIECE_VIEWS_FRESH_SECONDS`) or never coming. Other videos: read again."""
        if self._clip_strip_tenant != tenant:
            return False
        sig, now = "|".join(keys), time.time()
        alive = self._clip_strip_beat > 0 and (
            now - self._clip_strip_beat < upload_preview_state.STRIP_READER_ALIVE_SECONDS
        )
        if alive and self._clip_strip_watch and self._clip_strip_keys == sig:
            return True
        return (
            self._clip_strip_done_keys == sig
            and now - self._clip_strip_done_at < PIECE_VIEWS_FRESH_SECONDS
        )

    @rx.event
    async def watch_clip_frame_strips(self) -> rx.event.EventSpec | None:
        """ED-11b: the timeline (re)mounted, or changed: arm a reader — server-side, with
        the session's own business — unless one is alive or the strips are all fresh
        (`_clip_strips_settled`). A strip of another business, or of a video no longer
        here, is forgotten."""
        keys = upload_preview_state.strip_video_keys(self.clip_videos)
        if not self.clip_editor_shown or not keys:
            self._clip_strip_watch = ""  # a reader still running stops
            return None
        try:
            tenant_id = await self._clip_preview_tenant()
        except Exception as exc:  # noqa: BLE001 — a strip is not worth failing the step
            logger.warning("frame strips tenant not read: %s", type(exc).__name__)
            return None
        if tenant_id is None:
            self._clip_strip_watch = ""
            self._clip_frame_strips = {}
            return None
        if self._clip_strips_settled(keys, str(tenant_id)):
            return None
        self._clip_strip_watch = uuid4().hex  # never repeats, not even after a reset
        self._clip_strip_keys = "|".join(keys)
        self._clip_strip_beat = time.time()
        if str(tenant_id) != self._clip_strip_tenant:
            self._clip_frame_strips = {}
            self._clip_strip_done_keys = ""
        self._clip_strip_tenant = str(tenant_id)
        kept = {k: v for k, v in self._clip_frame_strips.items() if k in keys}
        if kept != self._clip_frame_strips:
            self._clip_frame_strips = kept
        return CreativeState.read_clip_frame_strips(self._clip_strip_watch)

    async def _clip_strip_still_mine(self, watch: str, tenant_id: UUID) -> bool:
        """Under the lock: this reader still owns the timeline — no newer reader, the
        editor still shown, and the session still in the business it read for (a logout
        or another business in between stops it)."""
        if watch != self._clip_strip_watch or not self.clip_editor_shown:
            return False
        if self._clip_strip_tenant != str(tenant_id):
            return False
        try:
            return await self._clip_preview_tenant() == tenant_id
        except Exception as exc:  # noqa: BLE001 — no session: stop, show nothing new
            logger.warning("frame strips session not read: %s", type(exc).__name__)
            return False

    @rx.event(background=True)
    async def read_clip_frame_strips(self, watch: str) -> None:
        """Read the strips of the Clip's uploaded videos, again while one is still on its
        way — waiting longer each time (`upload_preview_state.strip_waits`: 6 s, 12 s,
        30 s, then a minute) for up to `STRIP_GIVE_UP_SECONDS` — and ask, in the
        background, once per video and reader (the service never repeats work), for a
        strip that is wanted. Before every read and every ask, and before keeping a read,
        it checks it still owns the timeline (`_clip_strip_still_mine`: no newer reader,
        the editor on screen, the same business). It checks in (`_clip_strip_beat`) so a
        remount or a timeline change does not start a second one; when it ends, the next
        change arms a new one. Nothing here fails the screen: the picture of before
        stays."""
        async with self:
            keys = upload_preview_state.strip_video_keys(self.clip_videos)
            tenant_id = tenant_uuid(self._clip_strip_tenant)
            brand_hint = str(self._brand_id or "")
        if tenant_id is None or not keys:
            return
        asked: set[str] = set()
        waits = upload_preview_state.strip_waits()
        try:
            for attempt in range(len(waits) + 1):
                if attempt:
                    await asyncio.sleep(waits[attempt - 1])
                async with self:
                    if not await self._clip_strip_still_mine(watch, tenant_id):
                        return
                    self._clip_strip_beat = time.time()
                read = await asyncio.to_thread(
                    upload_preview_state.read_strips, tenant_id, keys, frozenset(asked)
                )
                async with self:
                    if not await self._clip_strip_still_mine(watch, tenant_id):
                        return  # drop the read: it may be of a business no longer here
                    strips = {k: v for k, v in self._clip_frame_strips.items() if k in keys}
                    strips.update(read.strips)
                    if strips != self._clip_frame_strips:
                        self._clip_frame_strips = strips
                    if not read.waiting:  # these videos are settled for a while
                        self._clip_strip_done_keys = "|".join(keys)
                        self._clip_strip_done_at = time.time()
                for key in read.ask:
                    if key not in asked:
                        asked.add(key)
                        upload_preview_provider.ask_for_preview(tenant_id, brand_hint, key)
                if not read.waiting:
                    return
        finally:
            async with self:
                if watch == self._clip_strip_watch:
                    self._clip_strip_beat = 0.0  # ended: the next change arms a new one

    def _clip_cut_note(self, key: str) -> str:
        """m-25114465 (live test): the panel's line for a block of the own video that
        cannot be cut now. «No pudimos mostrar tu video aquí…» (`PREVIEW_BROKEN`) only
        when the browser really failed on THIS file (`clip_source_broken` for its key) or
        its address could not be made (minted "" — a renewal that failed too, even for a
        video measured before). Anything else (its address being made or renewed, its
        length not read yet) is a wait (`CUT_WAITING`).

        Before, the line followed `_clip_playable()` alone — whether the own video has a
        minted `/r2media/` path right now —, which is also False while that path is being
        RENEWED (a `-1` from the preview in sequence clears `clip_preview_for` to ask for
        a new one): a video the browser had already measured and was playing read as
        broken."""
        failed = (self.clip_source_broken and self.clip_source_key == key) or (
            is_r2_key(key) and self.clip_preview_for == key and not self.clip_preview_url
        )
        return clip_editor_vm.PREVIEW_BROKEN if failed else clip_editor_vm.CUT_WAITING

    def _clip_handle_fields(self, piece: tuple[float, float, float]) -> dict[str, str]:
        """ED-03: the trim handles of a piece of the own video — their ARIA range in
        seconds of the video (`trim_bounds`: inside its material, never under the least a
        piece takes, never over A9's minute) and their exact values, for
        `assets/timeline-drag.js` too."""
        start, end, speed = float(piece[0]), float(piece[1]), float(piece[2])
        fields = {"handles": "1"}
        for edge, now in (("start", start), ("end", end)):
            low, high = clip_editor_vm.trim_bounds(
                edge=edge, start=start, end=end, length=self.clip_source_seconds, speed=speed
            )
            fields[f"{edge}_now"] = f"{round(now, 2):g}"
            fields[f"{edge}_min"] = f"{low:g}"
            fields[f"{edge}_max"] = f"{high:g}"
        return fields

    @rx.var
    def clip_tl_media_rows(self) -> list[dict[str, str]]:
        return [row for row in self._clip_tl_rows() if row["track"] == timeline_vm.TRACK_MEDIA]

    @rx.var
    def clip_tl_text_rows(self) -> list[dict[str, str]]:
        return [row for row in self._clip_tl_rows() if row["track"] == timeline_vm.TRACK_TEXT]

    @rx.var
    def clip_tl_effect_rows(self) -> list[dict[str, str]]:
        return [row for row in self._clip_tl_rows() if row["track"] == timeline_vm.TRACK_EFFECT]

    def _clip_lane_count(self) -> int:
        """ED-04: how many rows «Efectos» shows — the ones in use (always compact, one
        when there is no effect: Deivid 2026-11-20, no «+ Pista»)."""
        used = [int(u["lane"]) for u in self._clip_effect_resolved()]  # type: ignore[call-overload]
        return max(used, default=0) + 1

    @rx.var
    def clip_tl_effect_lanes(self) -> list[list[dict[str, str]]]:
        """ED-04: the effect blocks, row by row — rows that come and go on their own
        (Deivid 2026-11-20)."""
        lanes: list[list[dict[str, str]]] = [[] for _ in range(self._clip_lane_count())]
        for row in self._clip_tl_rows():
            if row["track"] == timeline_vm.TRACK_EFFECT:
                lane = min(max(int(row.get("lane") or 0), 0), len(lanes) - 1)
                lanes[lane].append(row)
        return lanes

    @rx.var
    def clip_tl_effect_lane_names(self) -> list[dict[str, str]]:
        """Each row's name and its empty name."""
        count = self._clip_lane_count()
        return [
            {
                "index": str(lane),
                "name": clip_editor_vm.lane_name(lane + 1, count),
                "empty": clip_editor_vm.lane_empty_name(lane + 1, count),
            }
            for lane in range(count)
        ]

    @rx.var
    def clip_tl_total(self) -> str:
        media = self._clip_tl_media()
        total = clip_editor_vm.media_total(media)
        # m-25114465: a transition (0,4 s, 0,5 s…) leaves the video off the ½ s grid — the
        # track's length is then exact, as each block's (`timeline_vm.exact`)
        if any(clip_joins_vm.tail_of(item) for item in media):
            return timeline_vm.exact(total)
        return timeline_vm.num(total)

    @rx.var
    def clip_tl_ticks(self) -> list[dict[str, str]]:
        return timeline_vm.ticks(clip_editor_vm.media_total(self._clip_tl_media()))

    @rx.var
    def clip_tl_chosen(self) -> dict[str, str]:
        """The chosen block's row ({} = nothing chosen, or a flow is open). ED-13: a
        text chosen and emptied has no block while it is empty — its panel and bar
        stay (`_clip_text_current`)."""
        if not self.clip_edit_block or clip_editor_vm.is_flow(self.clip_edit_block):
            return {}
        row = timeline_vm.find_block(self._clip_tl_rows(), self.clip_edit_block)
        if not row and self._clip_text_current():
            return {"id": self.clip_edit_block, "kind": "text", "label": clip_texts_vm.TITLE}
        return row

    @rx.var
    def clip_tl_chosen_kind(self) -> str:
        return self.clip_tl_chosen.get("kind", "")

    @rx.var
    def clip_tl_chosen_label(self) -> str:
        return self.clip_tl_chosen.get("label", "")

    @rx.var
    def clip_tl_selected(self) -> str:
        """The id the timeline marks chosen ("" with a flow open)."""
        return self.clip_tl_chosen.get("id", "")

    @rx.var
    def clip_tl_flow(self) -> str:
        """The flow «Agregar» opened in the side panel ("" = none)."""
        return clip_editor_vm.flow_of(self.clip_edit_block)

    @rx.var
    def clip_flow_drawer_open(self) -> bool:
        """The ONE side panel «Agregar» opened (Deivid, 2026-11-16/17), on its tab — never
        while another drawer is up (one at a time, never nested). Explicit fields: it
        recomputes."""
        return bool(clip_editor_vm.flow_of(self.clip_edit_block)) and not self.media_drawer_open

    def _clip_speed_target(self) -> str:
        """The piece «Velocidad» is about: the chosen piece of the own video, else its
        first one ("" = no own video)."""
        own = self._clip_edit_key()
        if not own:
            return ""
        block = self.clip_edit_block
        if block and clip_editor_vm.piece_of(block)[0] == own:
            return block
        return clip_editor_vm.piece_id(own, 0)

    def _clip_target_piece(self) -> tuple[float, float, float] | None:
        _key, index = clip_editor_vm.piece_of(self._clip_speed_target())
        pieces = self._clip_pieces()
        return pieces[index] if self._clip_speed_target() and 0 <= index < len(pieces) else None

    @rx.var
    def clip_tl_speed(self) -> str:
        """«Velocidad» of the chosen piece (ED-03, «Por pedazo»): «1» or ×2…×20."""
        piece = self._clip_target_piece()
        speed = piece[2] if piece is not None else self.clip_edit_speed_real
        return str(int(round(speed))) if speed > 1.0 + 1e-6 else clip_editor_vm.SPEED_NORMAL

    @rx.var
    def clip_tl_speed_offered(self) -> bool:
        """«Velocidad» shows on the editor's own video ALWAYS (Deivid 2026-11-17): a speed
        that cannot be used is off and says why (`clip_speed_reasons`)."""
        return bool(self._clip_edit_key())

    def _clip_whole_speed_reasons(self) -> dict[str, str]:
        """«Cámara rápida» of the WHOLE video (its first minute at most): the effect's
        own rule (`clip_editor_vm.speed_reasons`)."""
        return clip_editor_vm.speed_reasons(self.clip_source_seconds, known=self._clip_cut_known())

    def _clip_speeds_whole(self) -> bool:
        """The own video is ONE stretch at normal speed: sped up, it takes the whole video
        (its first minute at most, A9) — ED-10's «Velocidad», kept with «Por pedazo»
        while the video is not cut (B6: the preview and the recipe show that video)."""
        if self.clip_cut_pieces or not self._clip_cut_known():
            return False
        pieces = self._clip_pieces()
        return len(pieces) == 1 and pieces[0][2] <= 1.0 + 1e-6

    def _clip_speed_reasons(self, block_id: str = "") -> dict[str, str]:
        """«Velocidad» of one piece (`block_id`, else `_clip_speed_target`): on only when
        the whole video with that piece at that speed lasts 3–60 s and the piece keeps
        its least and A9's minute (`clip_editor_vm.piece_speed_reasons`). One stretch at
        normal speed is judged as it would be sped up: the whole video (`whole_end`)."""
        target = block_id or self._clip_speed_target()
        media = self._clip_tl_media()
        if self._clip_speeds_whole():
            end = clip_editor_vm.whole_end(self.clip_source_seconds)
            media = [
                {**m, "src_start": 0.0, "src_end": end} if m.get("id") == target else m
                for m in media
            ]
        return clip_editor_vm.piece_speed_reasons(media, target, known=self._clip_cut_known())

    @rx.var
    def clip_speed_reasons(self) -> dict[str, str]:
        """«Velocidad»'s value → why it is off ("" = on), for the chosen piece."""
        return self._clip_speed_reasons()

    @rx.var
    def clip_speed_note(self) -> str:
        """The line under «Velocidad»: why the speed just tapped is off; or, with every
        speed off on a piece under 6 s, that it needs 6 s ("" = nothing to say)."""
        if self.clip_speed_refused:
            return self.clip_speed_refused
        piece = self._clip_target_piece()
        if (
            self._clip_cut_known()
            and piece is not None
            and piece[1] - piece[0] < clip_editor_vm.FAST_MIN_SOURCE_SECONDS - 1e-6
            and all(
                why
                for value, why in self._clip_speed_reasons().items()
                if value != clip_editor_vm.SPEED_NORMAL
            )
        ):
            return clip_editor_vm.FAST_NEEDS_LONGER
        return ""

    def _clip_layer_ids(self) -> list[str]:
        """The layer effects «+ Efecto» offers (their loop exists: Vapor, Humo, Brasas)."""
        return [
            row["id"]
            for row in self.clip_edit_effect_rows
            if row["id"] != editor_contract.FAST_MOTION
        ]

    def _clip_effect_categories(self) -> dict[str, tuple[str, ...]]:
        return {
            effect_id: clip_editor_vm.effect_categories(effect_id)
            for effect_id in self._clip_layer_ids()
        }

    @rx.var
    def clip_effect_filters(self) -> list[dict[str, str]]:
        """ED-04 (Deivid 2026-11-16): «Todos» and the library's categories — the
        business's first — to filter «+ Efecto» by rubro."""
        return [
            {"value": value, "text": text}
            for value, text in clip_editor_vm.effect_filters(
                self._clip_layer_ids(), self._clip_effect_categories(), self.clip_effect_category
            )
        ]

    def _clip_effect_filter_shown(self) -> str:
        ids = self._clip_layer_ids()
        categories = self._clip_effect_categories()
        values = [
            value
            for value, _text in clip_editor_vm.effect_filters(
                ids, categories, self.clip_effect_category
            )
        ]
        # the filter hidden (one category or none): every effect stays in view
        if len(values) <= 2:
            return clip_editor_vm.FILTER_ALL
        if self.clip_effect_filter in values:
            return self.clip_effect_filter
        return clip_editor_vm.default_filter(ids, categories, self.clip_effect_category)

    @rx.var
    def clip_effect_filter_shown(self) -> str:
        """The filter on screen: the one chosen, else the business's own category when
        an effect has it, else «Todos»."""
        return self._clip_effect_filter_shown()

    @rx.var
    def clip_tl_effect_choices(self) -> list[dict[str, str]]:
        """«+ Efecto»'s list: the layer effects whose loop exists (Vapor, Humo, Brasas:
        EF-08) under the filter — the business's rubro first; «Todos» lists every one —
        each with its category's name and whether it is of the business's rubro."""
        rows = {
            row["id"]: row
            for row in self.clip_edit_effect_rows
            if row["id"] != editor_contract.FAST_MOTION
        }
        categories = self._clip_effect_categories()
        business = self.clip_effect_category
        shown = clip_editor_vm.filter_effects(
            list(rows),
            categories,
            business=business,
            chosen=self._clip_effect_filter_shown(),
        )
        chosen = self._clip_effect_filter_shown()
        out: list[dict[str, str]] = []
        for effect_id in shown:
            cats = categories.get(effect_id, ())
            mine = bool(business and business in cats)
            # UX review: no second tag saying what «De tu rubro» or the filter already says
            category = (
                ""
                if mine or chosen in cats
                else ", ".join(clip_editor_vm.CATEGORY_LABELS.get(c, c) for c in cats)
            )
            out.append(
                {
                    **rows[effect_id],
                    "category": category,
                    "mine": "1" if mine else "",
                    "put_label": clip_editor_vm.put_label(rows[effect_id]["label"], mine=mine),
                }
            )
        return out

    @rx.var
    def clip_effect_filter_offered(self) -> bool:
        """«Ver efectos por rubro» only with more than one category to choose from."""
        return len(self.clip_effect_filters) > 2

    # -- ED-10: the preview in sequence (ED-01b) of the timeline -------------------------

    def _clip_seq_sources(self) -> dict[str, str]:
        """Each file's playable address (photos and videos the browser can load): the
        upload route for what it serves (`upload_served`: a local key, an owner upload
        `t/{tenant}/uploads/…`), a publication's `/r2media` picture, the editor's own R2
        video's minted path, any other R2 video's minted path (`_clip_media_urls`); ""
        for what it cannot load here (the block is a card)."""
        own = self._clip_edit_key()
        views = self.piece_views
        minted = self._clip_media_urls
        out: dict[str, str] = {}
        for item in self._clip_strip():
            key = str(item.get("key") or "")
            if not key:
                continue
            if item.get("kind") == "image":
                view = views.get(key, "")
                if view:
                    out[key] = clip_editor_vm.SEQ_BASE + view
                elif upload_served(key):
                    out[key] = clip_editor_vm.SEQ_BASE + clip_editor_vm.upload_path(key)
                continue
            if key == own and is_r2_key(key):
                if self._clip_playable():
                    out[key] = clip_editor_vm.SEQ_BASE + self.clip_preview_url
            elif upload_served(key):
                out[key] = clip_editor_vm.SEQ_BASE + clip_editor_vm.upload_path(key)
            elif minted.get(key):
                out[key] = clip_editor_vm.SEQ_BASE + minted[key]
        return out

    def _clip_media_unresolved(self) -> list[str]:
        """ED-11 review: the Clip's other R2 videos (not the editor's own, not an upload
        `/_upload` serves) with no path asked for yet — `resolve_clip_preview` mints each
        once, so the preview in sequence plays and measures every video."""
        if not self.clip_editor_shown:
            return []
        own = self._clip_edit_key()
        minted = self._clip_media_urls
        keys: list[str] = []
        for item in self._clip_strip():
            key = str(item.get("key") or "")
            if (
                item.get("kind") == "video"
                and key
                and key != own
                and key not in minted
                and key not in keys
                and is_r2_key(key)
                and not upload_served(key)
            ):
                keys.append(key)
        return keys

    def _clip_sequence(self, *, guides: bool = True) -> edit_sequence.PreviewSequence:
        """The preview's sequence. `guides` False (the texts, effects and «slower»
        vars, which never read them): the AI parts' guides and backdrops are skipped."""
        media, overlays, _total = self._clip_tl()
        # a video's poster: the same picture its timeline block shows (ED-11)
        thumbs = self._clip_block_thumbs()
        ctx: dict[str, Any] | None = None  # m-25188444: built once, on the first AI part
        for item in media:
            if item["kind"] == "video" and thumbs.get(str(item["key"])):
                item["thumb"] = clip_editor_vm.SEQ_BASE + thumbs[str(item["key"])]
            elif item["kind"] == ai_block_vm.TL_KIND:
                # ED-07: an AI part not made yet shows its poster (design 01)
                plan = self._clip_ai_plan(str(item["id"]))
                entry = int(item.get("entry") or 0)  # type: ignore[call-overload]
                poster = self._clip_ai_poster(plan, entry, blocks=thumbs)
                item["thumb"] = clip_editor_vm.SEQ_BASE + poster if poster else ""
                if not guides:
                    continue
                # m-25188444: its reel's stretch as a guide, else its description over
                # the picture of D9 (also where the stretch does not load: D12)
                if ctx is None:
                    ctx = self._clip_backdrop_ctx(thumbs)
                source, start, end = self._clip_ai_guide(plan)
                backdrop = self._clip_ai_backdrop(plan, entry, ctx)
                item["ai_guide"] = {
                    "mode": str(plan.get("mode") or "reference"),
                    "description": str(plan.get("description") or ""),
                    "guide_url": clip_editor_vm.SEQ_BASE + source if source else "",
                    "guide_start": start,
                    "guide_end": end,
                    "backdrop": clip_editor_vm.SEQ_BASE + backdrop if backdrop else "",
                }
        urls = {}
        for effect_id in self._clip_used_effect_ids():
            effect = editor_contract.effect_of(effect_id)
            if effect is not None and effect.preview_asset:
                url = editor_contract.preview_effect_url(effect, _ASSETS_ROOT)
                # m-25120474: an R2 preview lives on the backend's origin, like the videos
                if editor_contract.is_backend_effect_url(url):
                    url = clip_editor_vm.SEQ_BASE + url
                urls[effect_id] = url
        return edit_sequence.from_timeline(
            media,
            overlays,
            self._clip_seq_sources(),
            effect_urls=urls,
            missing_text=ai_block_vm.MISSING_DESCRIPTION,
        )

    @rx.var
    def clip_seq_json(self) -> str:
        """The preview in sequence of the timeline (`edit_sequence.PreviewSequence`):
        the same blocks as the tracks, so the playhead and the preview are one clock."""
        return self._clip_sequence().to_json()

    @rx.var
    def clip_seq_texts(self) -> list[dict[str, str]]:
        """ED-13: each text with its background and the brand's colours for it."""
        return [
            clip_texts_vm.preview_text_row(
                i,
                text=o.text,
                place=o.place,
                layout=o.layout,
                palette=self.clip_brand_palette,
                box_color=o.box_color,
                text_color=o.text_color,
                size=o.size,
            )
            for i, o in enumerate(self._clip_sequence(guides=False).texts)
        ]

    @rx.var
    def clip_text_font_family(self) -> str:
        """ED-13 B: the texts' `font-family` in the preview — the brand's uploaded font
        file, else its family name, "" = the page's title typography."""
        return clip_texts_vm.brand_font_family(
            self.clip_brand_font, has_file=bool(self.clip_brand_font_path)
        )

    @rx.var
    def clip_text_font_css_url(self) -> str:
        """The Google Fonts stylesheet of the brand's family when it has no file ("")."""
        if self.clip_brand_font_path:
            return ""
        return google_fonts_url(self.clip_brand_font)

    @rx.var
    def clip_seq_effects(self) -> list[dict[str, str]]:
        # ED-04: each layer at the library's default intensity (the final video's)
        return [
            {"url": o.url, "index": str(i), "opacity": f"{o.opacity:g}"}
            for i, o in enumerate(self._clip_sequence(guides=False).effects)
        ]

    @rx.var
    def clip_seq_slower(self) -> bool:
        return self._clip_sequence(guides=False).slower

    @rx.var
    def clip_seq_resolve(self) -> bool:
        """Some video of the Clip has no playable path yet — the editor's own R2 video or
        any other R2 video (`_clip_media_unresolved`): the screen asks for them (the
        preview in sequence has no «pending» button of its own)."""
        return self.clip_edit_r2_pending or bool(self._clip_media_unresolved())

    @rx.var
    def clip_fast_on(self) -> bool:
        return editor_contract.FAST_MOTION in self.clip_effect_ids and bool(
            clip_editor_vm.own_video(self.clip_videos)
        )

    @rx.var
    def clip_edit_speed_real(self) -> float:
        """The speed the final video plays the stretch at (1 without «Cámara rápida»)."""
        fast = editor_contract.FAST_MOTION in self.clip_effect_ids and bool(
            clip_editor_vm.own_video(self.clip_videos)
        )
        return float(self.clip_speed) if fast else 1.0

    @rx.var
    def clip_edit_effect_srcs(self) -> list[str]:
        """The loops of the chosen layer effects whose file exists under `assets/effects/`
        (EF-08 made Vapor, Humo and Brasas): one missing is not drawn, so nothing 404s."""
        srcs: list[str] = []
        for effect_id in self._clip_used_effect_ids():
            effect = editor_contract.effect_of(effect_id)
            if effect is not None and effect.preview_asset:
                url = editor_contract.preview_effect_url(effect, _ASSETS_ROOT)
                # m-25120474: an R2 preview lives on the backend's origin, like the videos
                if editor_contract.is_backend_effect_url(url):
                    url = clip_editor_vm.SEQ_BASE + url
                if url and url not in srcs:
                    srcs.append(url)
        return srcs

    def _clip_used_effect_ids(self) -> list[str]:
        """Every effect on the video: «Cámara rápida»'s flag and each layer put (ED-04:
        `clip_effect_uses`), once each, in the order they were put."""
        used = [*self.clip_effect_ids, *(str(u.get("effect_id")) for u in self.clip_effect_uses)]
        return list(dict.fromkeys(used))

    @rx.var
    def clip_edit_effect_rows(self) -> list[dict[str, str]]:
        """«Efectos»'s list: `{id, label, on}` — a layer (Vapor, Humo, Brasas) only while
        its loop exists under `assets/effects/` (EF-08 made all three; the final video lays
        the same library layer, B6 m-25048789), and no «Cámara rápida» with photos only."""
        own = bool(clip_editor_vm.own_video(self.clip_videos))
        rows = []
        for effect in editor_contract.effects_offered(has_own_video=own):
            if not editor_contract.effect_available(effect, _ASSETS_ROOT):
                continue
            on = effect.effect_id in self._clip_used_effect_ids()
            # «Cámara rápida» needs a video of 15 s or more (measured); a marked one can
            # always be unmarked
            off = (
                effect.effect_id == editor_contract.FAST_MOTION
                and not on
                and not self._clip_fast_allowed()
            )
            rows.append(
                {
                    "id": effect.effect_id,
                    "label": effect.label,
                    "on": "true" if on else "",
                    "off": "true" if off else "",
                    "reason": self._clip_fast_off_reason() if off else "",
                }
            )
        return rows

    def _clip_fast_allowed(self) -> bool:
        """«Cámara rápida» can be marked: the video is measured and at least one speed
        leaves it 3–60 s long (6 s or more for ×2)."""
        return self._clip_cut_known() and any(
            not why
            for value, why in self._clip_whole_speed_reasons().items()
            if value != clip_editor_vm.SPEED_NORMAL
        )

    def _clip_fast_off_reason(self) -> str:
        """Why «Cámara rápida» cannot be marked: too short (or not read yet), else what
        the fastest speed would leave («Con ×20 tu video duraría 65 s.»)."""
        reasons = self._clip_whole_speed_reasons()
        whys = [why for value, why in reasons.items() if why and value != "1"]
        return whys[-1] if whys else clip_editor_vm.FAST_NEEDS_LONGER

    def _clip_fast_impossible(self) -> float:
        """With «Cámara rápida» marked: how long even the WHOLE video lasts at ×5 when that
        is still under 3 s (0.0 otherwise) — nothing a cut can fix; it stays out of the
        recipe while this is on screen."""
        key = self._clip_edit_key()
        if (
            editor_contract.FAST_MOTION not in self.clip_effect_ids
            or not key
            or key != self.clip_source_key
            or self.clip_source_seconds <= 0
        ):
            return 0.0
        slowest = min(editor_contract.FAST_MOTION_SPEEDS)
        seconds, _warning = clip_editor_vm.fast_check(
            key=key, start=0.0, end=self.clip_source_seconds, speed=slowest
        )
        return seconds if 0 < seconds < clip_editor_vm.FAST_MIN_SECONDS else 0.0

    @rx.var
    def clip_cut_ready(self) -> bool:
        key = clip_editor_vm.own_video(self.clip_videos).get("key", "")
        return bool(key) and key == self.clip_source_key and self.clip_source_seconds > 0

    @rx.var
    def clip_cut_check(self) -> list[str]:
        """ED-03 (m-25026623): «Cortar» judged by EF-03's own `plan_prepare` (pure) —
        `[refusal, warning]` in the owner's words ("" each when none)."""
        key = clip_editor_vm.own_video(self.clip_videos).get("key", "")
        if not key or key != self.clip_source_key:
            return ["", ""]
        refusal, warning = "", ""
        # each piece after «Cortar» is judged as EF-03 will prepare it
        pieces = self._clip_pieces() or [(self.clip_cut_start, self.clip_cut_end, 1.0)]
        for start, end, _speed in pieces:
            no, careful = clip_editor_vm.prepare_check(
                key=key,
                start=start,
                end=end,
                rotate=self.clip_rotate,
                speed=1.0,
                width=self.clip_source_width,
                height=self.clip_source_height,
                duration=self.clip_source_seconds,
            )
            refusal, warning = refusal or no, warning or careful
        # a publication Qualify made (720p) did not come from the phone: the advice to
        # upload the original from it does not apply (QA 2026-11-14)
        if clip_editor_vm.video_source(self.clip_videos, key) in clip_editor_vm.MADE_HERE:
            warning = ""
        return [refusal, warning]

    def _clip_end_real(self) -> float:
        """Where the stretch really ends: the slider's end sits on the half-second grid,
        rounded UP so the video's last frames stay reachable (a 12.04 s video ends at
        12.5), but what the owner reads and what lasts is never past the video's length:
        min(end, length)."""
        if self.clip_source_seconds > 0:
            return min(self.clip_cut_end, self.clip_source_seconds)
        return self.clip_cut_end

    def _clip_pieces(self) -> list[tuple[float, float, float]]:
        """The own video's pieces in the video's order, `(start, end, speed)` each: the
        ones «Cortar» made (ED-03, «Por pedazo»: each its own speed), else the one stretch
        at its speed (empty while there is none)."""
        default = self.clip_edit_speed_real
        if self.clip_cut_pieces:
            return [
                (float(p[0]), float(p[1]), clip_editor_vm.piece_speed(p, default))
                for p in self.clip_cut_pieces
            ]
        end = self._clip_end_real()
        return [(self.clip_cut_start, end, default)] if end > self.clip_cut_start else []

    def _clip_set_stretch_speed(self, speed: float) -> None:
        """The one stretch's speed: «Cámara rápida» at `speed` (its flag in
        `clip_effect_ids` and `clip_speed`), or normal (no flag)."""
        fast = editor_contract.FAST_MOTION
        if speed > 1.0 + 1e-6:
            self.clip_speed = int(round(speed))
            if fast not in self.clip_effect_ids:
                self.clip_effect_ids = [*self.clip_effect_ids, fast]
        elif fast in self.clip_effect_ids:
            self.clip_effect_ids = [e for e in self.clip_effect_ids if e != fast]

    def _clip_store_pieces(self, pieces: list[list[float]]) -> None:
        """ED-03: the own video's pieces as they are now, `[start, end, speed]` each. One
        piece is the one stretch again (`clip_cut_start`/`_end`, its speed as «Cámara
        rápida»'s); several keep their own speeds in `clip_cut_pieces`, and the
        whole-video «Cámara rápida» flag goes (each piece says its speed)."""
        if len(pieces) == 1:
            start, end, speed = (float(x) for x in pieces[0][:3])
            self.clip_cut_start, self.clip_cut_end = start, end
            self.clip_cut_pieces = []
            self._clip_set_stretch_speed(speed)
            return
        self.clip_cut_pieces = [[float(p[0]), float(p[1]), float(p[2])] for p in pieces]
        fast = editor_contract.FAST_MOTION
        if fast in self.clip_effect_ids:
            self.clip_effect_ids = [e for e in self.clip_effect_ids if e != fast]
        self._clip_fast_before = {}

    def _clip_span(self) -> tuple[float, float]:
        """`(start, end)` as long as what the pieces use of the source together (the one
        stretch itself without a cut)."""
        used = sum(p[1] - p[0] for p in self._clip_pieces())
        return self.clip_cut_start, self.clip_cut_start + used

    @rx.var
    def clip_cut_end_shown(self) -> float:
        """The preview's stretch end (the real one: `_clip_end_real`)."""
        return self._clip_end_real()

    @rx.var
    def clip_fast_warning(self) -> str:
        """«Cámara rápida» outside a reel's 3–60 s, by EF-04's `plan_speed`: a warning
        ("" otherwise)."""
        key = clip_editor_vm.own_video(self.clip_videos).get("key", "")
        fast = editor_contract.FAST_MOTION in self.clip_effect_ids
        if not fast or not key or key != self.clip_source_key:
            return ""
        if self.clip_cut_end <= self.clip_cut_start:
            return ""
        impossible = self._clip_fast_impossible()
        if impossible:
            return clip_editor_vm.fast_impossible_line(impossible)
        start, end = self._clip_span()
        _seconds, warning = clip_editor_vm.fast_check(
            key=key, start=start, end=end, speed=self.clip_speed
        )
        return warning

    @rx.var
    def clip_cut_range_text(self) -> str:
        return clip_editor_vm.range_line(self.clip_cut_start, self._clip_end_real())

    @rx.var
    def clip_cut_usage_text(self) -> str:
        start, end = self._clip_span()
        return clip_editor_vm.usage_line(max(end - start, 0.0))

    @rx.var
    def clip_cut_start_text(self) -> str:
        return editor_contract.clock_text(0.0)

    @rx.var
    def clip_cut_total_text(self) -> str:
        return editor_contract.clock_text(self.clip_source_seconds)

    @rx.var
    def clip_speed_line(self) -> str:
        """«Tu video durará {s} s.» under «Velocidad»: the WHOLE video, every piece at its
        own speed (the recipe's total, as the backend reads it) — "" until the length is
        known, or out of 3–60 s (the warning under the timeline says it then)."""
        if not self._clip_cut_known() or self.clip_cut_end <= self.clip_cut_start:
            return ""
        segments = self._clip_edit_recipe().segments
        seconds = clip_editor_vm.recipe_seconds(segments)
        low, high = clip_editor_vm.LOCAL_MIN_SECONDS, clip_editor_vm.LOCAL_MAX_SECONDS
        judged = clip_editor_vm.local_length(segments)  # as the server judges 3–60 s
        if not low - 1e-6 <= judged <= high + 1e-6:
            return ""
        return clip_editor_vm.duration_line(seconds)

    @rx.var
    def clip_editor_on_screen(self) -> bool:
        """«Arma tu video» is the step in front: the «Producto» row's «Cambiar» opens the
        editor's side panel on «¿Con qué lo armamos?» while it is (Deivid 2026-11-17)."""
        return (
            self.generator_view == "form" and self.gen_step_key == "show" and self.clip_editor_shown
        )

    def _clip_edit_snapshot(self) -> dict[str, object]:
        """The editor's choices before a change — which also starts the change: what the
        references said about an earlier one is let go (m-25142725)."""
        self._clip_ref_change_starts()
        return self._clip_edit_snapshot_now()

    def _clip_edit_snapshot_now(self) -> dict[str, object]:
        return clip_editor_vm.snapshot(
            start=self.clip_cut_start,
            end=self.clip_cut_end,
            rotate=self.clip_rotate,
            effects=self.clip_effect_ids,
            speed=self.clip_speed,
            order=self._clip_order_keys(),  # ED-07: an AI part moved is an order changed
            texts=self._clip_text_resolved(),
            pieces=self.clip_cut_pieces,
        )

    def _clip_edit_changed(self, before: dict[str, object]) -> None:
        """D-E6: a change is kept at once; the live line says what changed, until the next
        change or until the owner leaves the step. Deivid 2026-11-19 («quitemos el botón
        de deshacer»): there is no «Deshacer» any more — the snapshots only find the
        words of the line (`clip_editor_vm.change_message`)."""
        self._clip_notice_done()
        # m-25143223 (code review): what the last swap said and found was about it — any
        # other change lets it go (a swap writes its own right after this)
        self.clip_left_out_said = ""
        self.clip_left_out_error = ""
        self.clip_left_out_problems = []
        # m-25114465: once any change of a text just put was said, its next save speaks
        self._clip_text_quiet = ""
        # EF-20: «Listo: el texto quedó …» was about the last change only
        self._clip_placement_done = self._clip_placement_done_line = ""
        # m-25114465: the joins follow the blocks — none on the first, none of a block gone
        if self.clip_block_joins:
            self._clip_keep_joins(
                clip_joins_vm.clean_joins(self.clip_block_joins, self._clip_tl_media())
            )
        after = self._clip_edit_snapshot_now()
        line = clip_editor_vm.change_message(before, after)
        if line:
            self.clip_edit_notice = line
            self._clip_ref_own = True  # m-25142725: this change's own words
        # m-25142725: the references whole under an AI part that moved go with it
        self._clip_refs_sync()

    def _reset_clip_editor(self) -> None:
        self.clip_edit_block = ""
        self.clip_edit_playhead = 0.0
        self._clip_clear_legacy_text()
        self.clip_text_uses = []
        self.clip_text_error = ""
        self._clip_text_put = []
        self._clip_text_fresh = self._clip_text_quiet = self._clip_text_fresh_line = ""
        self._clip_placement_done = self._clip_placement_done_line = ""
        self._clip_text_before = {}
        self.clip_effect_times = {}
        self.clip_media_seconds = {}
        self.clip_cut_start = 0.0
        self.clip_cut_end = 0.0
        self.clip_cut_pieces = []
        self.clip_flow_opener = ""
        self._clip_insert_at = -1
        self._clip_drop_at = -1
        self._clip_jump_s = -1.0
        self._clip_drop_refused = ""
        self._clip_notice_once = ""
        self._clip_cap_begin()
        self.clip_rotate = 0
        self.clip_photo_seconds = {}
        self.clip_photo_turns = {}
        self.clip_block_joins = {}
        self.clip_join_seconds = {}
        self.clip_join_dirs = {}
        self.clip_join_used = False
        self.clip_join_open = ""
        # ED-07: the AI parts go with the Clip they were put in
        self.clip_ai_parts = []
        self._clip_ai_secs_before = {}
        # m-25112921: and the avatars (what was read of the day stays: it is the business's)
        self.clip_avatars = []
        self._clip_avatar_secs_before = {}
        # m-25142725: and so do their references
        self.clip_refs = []
        self._clip_ref_spans = {}
        self._clip_ref_target = ""
        self._clip_refs_new_video()
        # m-25143472: and what was chosen in «Mostrar a la IA»
        self.clip_ref_pending = []
        self.clip_ref_piece_open = ""
        self.clip_ref_tab_note = ""
        # m-25143472 (PR B): the seconds of the owner's audios go with them; a watch of
        # the sounds stops at its next turn (the list itself is the business's, kept)
        self._clip_ref_audio_seconds = {}
        self._clip_ref_sounds_epoch += 1
        self.clip_ref_adding = False
        # ED-06: and so do the reel's plan laid as blocks and the last idea's provenance
        self.clip_reel_blocks = False
        self.clip_reel_cut = ""
        self._clip_left_out_reset()
        self._clip_idea_provenance = None
        self.clip_general_open = False
        self.clip_ai_merge_error = ""
        self.clip_effect_ids = []
        self.clip_effect_uses = []
        self.clip_effect_parts = []
        self.clip_effect_filter = ""
        self.clip_effect_error = ""
        self.clip_speed = editor_contract.FAST_MOTION_DEFAULT
        self.clip_source_seconds = 0.0
        self.clip_source_key = ""
        self.clip_source_width = 0
        self.clip_source_height = 0
        self.clip_source_broken = False
        self.clip_preview_url = ""
        self.clip_preview_for = ""
        self._clip_preview_renewed = ""
        self._clip_media_urls = {}
        self._clip_media_renewed = []
        self._clip_media_dead = {}
        self.clip_cut_error = ""
        self.clip_speed_refused = ""
        self.clip_edit_notice = ""
        self._clip_fast_before = {}

    def _clip_edit_recipe(self) -> editor_contract.PartRecipe:
        """B6 (m-25048789): the editor's recipe as the timeline shows it — every block in
        its order (photos, the own video's pieces at its speed and turn, other videos)
        and the layer effects at their seconds (`clip_editor_vm.recipe_of`); ED-13
        (m-25029108): its written texts as `text_layers`, in time order (top first when
        two start together), inside the video's length (`clip_texts_vm.with_texts`)."""
        media = self._clip_tl_media()
        recipe = clip_editor_vm.recipe_of(
            video_key=self._clip_edit_key() if self._clip_cut_known() else "",
            start=self.clip_cut_start,
            end=self._clip_end_real(),
            rotate=self.clip_rotate,
            effects=self.clip_effect_ids,
            speed=self.clip_speed,
            timeline=media,
            effect_uses=self._clip_effect_resolved(media),
        )
        layers = clip_texts_vm.text_layers_for_recipe(
            self._clip_text_resolved(media),
            total=clip_editor_vm.recipe_seconds(recipe.segments),
        )
        return clip_texts_vm.with_texts(recipe, layers)

    def _clip_local(self) -> bool:
        """The Clip is made here from the owner's photos and videos (EF-06 `local`): the
        editor is on screen and its timeline holds at least one of them. Without any, the
        Clip is what it was before the editor (references for the AI)."""
        return self.clip_editor_shown and bool(self._clip_tl_media())

    @rx.var
    def clip_edit_local(self) -> bool:
        """`_clip_local`: «Duración», «Con sonido» and «Subtítulos» are the AI's choices —
        a video made here lasts what its timeline lasts, silent, with its own texts."""
        return self._clip_local()

    def _clip_source_tabs(self) -> tuple[str, ...]:
        """The Clip selector's sources on offer. With the owner's photos or videos on the
        timeline (`_clip_local`) the video is made from them only, so «Inspiración» —
        a reference for the AI that would then block «Crear» (`NOT_IN_VIDEO`) — is not
        offered (B6 UX review); an empty timeline is the AI's Clip, which uses it."""
        if self._clip_local() or self._clip_ai_tokens():
            # m-25143472 (P6=A): with AI parts, Inspiración and Pinterest go to «Mostrar a
            # la IA» (`clip_media_to_refs`), never into «Fotos y videos»
            return tuple(tab for tab in CLIP_SOURCE_TABS if tab != "inspiration")
        return CLIP_SOURCE_TABS

    @rx.var
    def clip_source_tab_shown(self) -> str:
        """The Clip selector's chosen source as shown: one no longer offered
        (`_clip_source_tabs`) shows «Tus productos»."""
        tab = self.clip_source_tab
        return tab if tab in self._clip_source_tabs() else "catalog"

    def _clip_edit_problem(self) -> tuple[str, str]:
        """B6: why «Crear» cannot make the editor's video yet (`recipe_problem`), with
        what the editor already measured — ("", "") when it can."""
        if not self.clip_editor_shown:
            return "", ""
        media = self._clip_tl_media()
        own = self._clip_edit_key()
        known = dict(self.clip_media_seconds)
        if self._clip_cut_known():
            known[own] = self.clip_source_seconds
        unmeasured = [
            str(item["key"])
            for item in media
            if item.get("kind") == "video" and float(known.get(str(item["key"])) or 0) <= 0
        ]
        sources = self._clip_seq_sources()
        broken = self.clip_source_broken and self.clip_source_key == own
        pending = self.clip_edit_r2_pending  # the own R2 video's path is being minted
        minting = set(self._clip_media_unresolved())  # …and the other R2 videos' paths
        waiting = bool(unmeasured) and all(
            (bool(sources.get(key)) or (key == own and pending) or key in minting)
            and not (broken and key == own)
            for key in unmeasured
        )
        found = clip_editor_vm.recipe_problem(
            self._clip_edit_recipe(),
            unmeasured=unmeasured,
            waiting=waiting,
            not_in_video=clip_editor_vm.ai_only(
                self.clip_images, self.clip_videos, self.clip_audios
            ),
            speed_offered=self._clip_fast_allowed(),
            texts_line=self._clip_text_problem(media),
            # m-25143472 (P7=A): with AI parts those files can pass to «Mostrar a la IA»
            ai_parts=bool(self._clip_ai_tokens()),
        )
        if not found[0] and self._clip_ai_on():
            # m-25143472 (P9=A): the server's `reference_not_for_video`, said first
            guides = self._clip_nfv_blocks()
            if guides:
                return guides[0]["foot"], "warn"
        if found[0]:
            return found
        # m-25112921: what the server would refuse of the avatars (smoke over one, 3 a day,
        # a text longer than its block…), in its words, before «Crear»
        avatar = self._clip_avatar_problem()[0] if self.clip_avatars else ""
        if avatar:
            return avatar, "warn"
        if not self._clip_ai_tokens():
            queue = self._clip_blocks_queue_off()
            return (queue, "info") if queue else found
        # ED-07: what the server would refuse of the AI parts (8 blocks, 6 AI parts, 60 s,
        # «Sigue a la anterior»…), in the contract's words, before «Crear»; then why
        # «Crear» is off for now (PR 2)
        problems = self._clip_ai_problems()
        if problems:
            return problems[0]["text"], "warn"
        # m-25142725: an AI part over its cap is said by its own cards under the line
        # (`clip_ref_card_rows`), never twice here
        off = self._clip_ai_create_off() or self._clip_blocks_queue_off()
        return (off, "info") if off else ("", "")

    @rx.var
    def clip_edit_problem(self) -> list[str]:
        """`[words, tone]` of `_clip_edit_problem`, under the editor's timeline — the same
        words «Crear» says (`_clip_problem`); `["", ""]` when it can be made."""
        return list(self._clip_edit_problem())

    @rx.var
    def clip_edit_seconds(self) -> str:
        """How long the editor's video lasts («8», «8,5»), as the backend makes it."""
        return editor_contract.seconds_text(
            clip_editor_vm.recipe_seconds(self._clip_edit_recipe().segments)
        )

    def _clip_edit_media(self) -> dict[str, object]:
        """B6 (m-25048789): the editor's video for the brief — EF-06's `local` Clip, made
        by the creative worker at cost 0 from `segments` (the timeline's photos and
        videos), with its `text_layers` (place, seconds, fade) and its layer `effects`
        (seconds), in EF-02's shape (`editor_contract.to_dict`; the v1 `text_layer` key
        is left out). It is silent and has no subtitles: the AI's sound and subtitles do
        not apply. Only on «Arma tu video» with something on its timeline: without it the
        Clip is the AI's, as before (a text or effect alone stops «Crear»,
        `_clip_edit_problem`). Nothing goes as `edit_recipe` any more; a stored brief
        with it still reads (`MediaInputs` ignores unknown keys)."""
        if not self._clip_local():
            return {}
        data = editor_contract.to_dict(self._clip_edit_recipe())
        # m-25112921: the avatars' placeholders are the screen's — the brief carries the
        # owner's stretches only; the avatars go beside it (`_clip_avatar_placements`)
        # A join into an avatar's placeholder goes with it, and the stretch that comes right
        # after one enters with a cut: `ClipAvatarPlacement` carries no transition (§14.6)
        kept: list[dict[str, Any]] = []
        after_avatar = False
        for seg in data["segments"]:  # type: ignore[attr-defined]
            if clip_avatar_vm.is_placeholder(str(seg["key"])):
                after_avatar = True
                continue
            kept.append(
                {k: v for k, v in seg.items() if k != "transition_in"} if after_avatar else seg
            )
            after_avatar = False
        data["segments"] = kept
        # ED-07 (contract §2): the AI parts' entries go with their blocks — only while
        # they are on the timeline (the switches on), so off nothing changes
        ai: dict[str, object] = {}
        if self._clip_ai_tokens():
            # m-25142725 (contract §3.4): what each part looks at goes on the tracks
            # (`references_version` 1) — never as the entries' or the Clip's old keys,
            # which a brief on the tracks may not carry (`references_and_old_fields`): the
            # Clip's photos and videos are its blocks (`segments`) already
            ai = {
                "ai_parts": ai_block_vm.plans(self.clip_ai_parts, references=True),
                "references_version": 1,
                "clip_references": clip_refs_vm.brief_references(
                    self.clip_refs, self._clip_refs_total()
                ),
                "clip_image_keys": [],
                "clip_image_roles": [],
                "clip_video_keys": [],
                "clip_audio_keys": [],
                # m-25143472: the Pin behind each Pin's image on the tracks
                "source_pins": clip_refs_vm.brief_pins(
                    self.clip_refs, self.source_pins, self._clip_refs_total()
                ),
            }
        return {
            "clip_reference_mode": "local",
            "segments": data["segments"],
            "text_layers": data["text_layers"],
            "effects": data["effects"],
            "clip_audio": False,
            "clip_subtitles": False,
            **ai,
        }

    async def _clip_preview_tenant(self) -> UUID | None:
        """The session's own business — never one the browser names."""
        auth = await self.get_state(AuthState)
        return tenant_uuid(auth.session_tenant_id)

    @rx.event
    async def resolve_clip_preview(self) -> None:
        """ED-01: the `/r2media/<token>` path of the editor's R2 video (`issue_view_path`,
        1 h, Range/206, the business's own prefix only), minted here — server-side, with
        the session's tenant. The preview asks for it (its hidden resolve button) when it
        shows an R2 video with no path yet (`clip_edit_r2_pending`): on its first sight
        of the video, after a pick from Publicaciones or Galería, and after a reload —
        a token each time. A local video needs none. A path that cannot be minted
        leaves "" (not playable); whatever fails on the way (the session included), the
        video is never left «pending» — the script asks only once.

        The state outlives a reload, and a token lives 1 h: an old path can die while the
        page shows it. The browser then reports the video broken (`report_clip_source`)
        and, for an R2 video, the editor clears `clip_preview_for` ONCE so the script asks
        again; this mints a new path. If that renewal gives the same path back (the token
        was still alive: the file itself failed) or the new one fails too, the video stays
        broken.

        ED-11 review: the same call mints the path of every OTHER R2 video of the Clip
        (`_clip_media_unresolved`: a second publication, a Galería or stock video) into
        `_clip_media_urls`, each once ("" when it cannot be minted), so the preview in
        sequence plays and measures every video. Those videos stay without handles or
        «Cortar» (another ticket); only the own video is cut."""
        if not self.clip_editor_shown:
            return
        key = self._clip_edit_key()
        own_due = bool(key) and is_r2_key(key) and self.clip_preview_for != key
        if not own_due and not self._clip_media_unresolved():
            return
        tenant_id: UUID | None = None
        try:
            tenant_id = await self._clip_preview_tenant()
        except Exception as exc:  # noqa: BLE001 — a preview is not worth failing the step
            logger.warning("clip preview session not read: %s", type(exc).__name__)
        if own_due:
            url = ""
            old_url = self.clip_preview_url
            try:
                if tenant_id is not None:
                    play = await upload_preview_state.play_key_for(self, tenant_id, key)
                    url = await asyncio.to_thread(issue_view_path, tenant_id, play, "video")
            except Exception as exc:  # noqa: BLE001 — a preview is not worth failing the step
                logger.warning("clip preview token not issued: %s", type(exc).__name__)
                url = ""
            finally:
                if key == self._clip_edit_key():
                    self.clip_preview_for, self.clip_preview_url = key, url
                    if self._clip_preview_renewed == key and url and url == old_url:
                        # renewed and nothing changed: the file itself does not play here
                        # — broken as the browser's own report leaves it (no «Cortar»)
                        self.clip_source_broken = True
                        self.clip_source_key = key
                        self.clip_source_seconds = 0.0
        await self._resolve_clip_media(tenant_id)

    async def _resolve_clip_media(self, tenant_id: UUID | None) -> None:
        """Mint the `/r2media` path of each other R2 video still without one, server-side
        with the session's tenant (`issue_view_path` refuses another business's key). Each
        key is asked once: a failure leaves "" and is never asked again in a loop; a
        video added while this runs is minted in the same call. A renewal that gives back
        the path that died (`issue_view_path` reuses a token with more than 15 min left:
        the file itself does not play here) leaves "" too: broken, as the own video in
        `resolve_clip_preview`, so «Crear» says it cannot read its length."""
        asked: set[str] = set()
        while True:
            due = [key for key in self._clip_media_unresolved() if key not in asked]
            if not due:
                return
            for key in due:
                asked.add(key)
                url = ""
                try:
                    if tenant_id is not None:
                        url = await asyncio.to_thread(issue_view_path, tenant_id, key, "video")
                except Exception as exc:  # noqa: BLE001 — a preview is not worth failing
                    logger.warning("clip media token not issued: %s", type(exc).__name__)
                    url = ""
                if url and url == self._clip_media_dead.get(key):
                    url = ""  # renewed and nothing changed: broken, never asked again
                self._clip_media_urls = {**self._clip_media_urls, key: url}

    @rx.event
    def report_clip_source(self, key: str, seconds: float, width: int = 0, height: int = 0) -> None:
        """The single-stretch preview's report (`edit_preview`): `_report_clip_source`."""
        self._report_clip_source(key, seconds, width, height)

    @rx.event
    def report_clip_media(self, key: str, seconds: float, width: int = 0, height: int = 0) -> None:
        """ED-10: the preview in sequence measured one of the timeline's videos. Its length
        places it on the timeline; the editor's own video goes on to
        `_report_clip_source` (the stretch it proposes, «Cortar»'s checks).

        ED-11 review: another R2 video the browser cannot play from its minted path (its
        1 h token died after a reload) gets a new one, ONCE — its path is dropped (and kept
        in `_clip_media_dead`), so the screen asks `resolve_clip_preview` again; a second
        failure leaves it broken (its path "", a card: «Crear» says `LENGTH_UNKNOWN`
        instead of waiting), and a video that plays may renew again later."""
        try:
            value = float(seconds)
        except (TypeError, ValueError):
            return
        if key and value > 0 and self.clip_media_seconds.get(key) != round(value, 2):
            self.clip_media_seconds = {**self.clip_media_seconds, key: round(value, 2)}
        if key == self._clip_edit_key():
            self._report_clip_source(key, value, width, height)
            return
        renewed = self._clip_media_renewed
        url = self._clip_media_urls.get(key)
        if value > 0 and key in renewed:
            self._clip_media_renewed = [k for k in renewed if k != key]
            self._clip_media_dead = {k: v for k, v in self._clip_media_dead.items() if k != key}
        elif value < 0 and url and key not in renewed:
            self._clip_media_renewed = [*renewed, key]
            self._clip_media_dead = {**self._clip_media_dead, key: url}
            self._clip_media_urls = {k: v for k, v in self._clip_media_urls.items() if k != key}
        elif value < 0 and url:
            # the renewed path fails too: broken (its path "", a card) — `_clip_edit_problem`
            # stops waiting and says it cannot read its length (LENGTH_UNKNOWN)
            self._clip_media_urls = {**self._clip_media_urls, key: ""}

    def _report_clip_source(
        self, key: str, seconds: float, width: int = 0, height: int = 0
    ) -> None:
        """The browser measured the owner's video (`edit_preview`'s hidden button): its
        length and its upright size (`videoWidth`/`videoHeight`). A new video gets the
        proposed stretch — the whole of it, up to 15 s (E3) — without a live line:
        the owner changed nothing. A negative length = the browser could not play it (an
        error, or no length after ~15 s): «Cortar» stops waiting and is not offered."""
        try:
            seconds = float(seconds)
            width, height = int(width or 0), int(height or 0)
        except (TypeError, ValueError):
            return
        if key != self._clip_edit_key():
            return
        if seconds < 0:
            if is_r2_key(key) and self._clip_preview_renewed != key:
                # an R2 path that died (its 1 h token, after a reload): ask for a new one,
                # once — the preview goes «pending» and its script calls
                # `resolve_clip_preview` again
                self._clip_preview_renewed = key
                self.clip_preview_for = ""
                return
            self.clip_source_key = key
            self.clip_source_broken = True
            self.clip_source_seconds = 0.0
            return
        if seconds == 0:
            return
        fresh = key != self.clip_source_key or self.clip_cut_end <= 0
        self.clip_source_broken = False
        self._clip_preview_renewed = ""  # it plays: a later expiry may renew again
        self.clip_source_key = key
        self.clip_source_seconds = round(seconds, 2)
        width, height = upload_preview_state.reported_size(self, key, width, height)
        self.clip_source_width, self.clip_source_height = max(width, 0), max(height, 0)
        if fresh:
            whole = editor_contract.whole_video(key, seconds)
            self.clip_cut_start, self.clip_cut_end = whole.start_s, whole.end_s
            count = len(self.clip_cut_pieces)
            self.clip_cut_pieces = []
            if count > 1:
                self._clip_effects_follow(clip_editor_vm.collapse_mapping(key, count))
            self.clip_rotate = 0
            self.clip_edit_notice = ""
            # a stretch kept from another video never comes back on this one
            self._clip_fast_before = {}
        else:
            self.clip_cut_start, self.clip_cut_end = editor_contract.clamp_stretch(
                self.clip_cut_start, self.clip_cut_end, seconds
            )

    @rx.event
    def rotate_clip_video(self) -> rx.event.EventSpec | None:
        """«Girar»: a quarter turn clockwise per tap, seen at once."""
        if not self._clip_edit_key():
            return None
        before = self._clip_edit_snapshot()
        self.clip_rotate = editor_contract.rotate_quarter(self.clip_rotate)
        return self._clip_edit_changed(before)

    # -- ED-13 m-25029108: «Texto en pantalla» ----------------------------------------------

    def _clip_clear_legacy_text(self) -> None:
        """ED-10's one text, emptied (ED-13 keeps every text in `clip_text_uses`)."""
        self.clip_overlay_text = ""
        self._clip_text_committed = ""
        self.clip_text_place = "bottom"
        self.clip_text_start = 0.0
        self.clip_text_end = -1.0

    def _clip_migrate_texts(self) -> None:
        """A session saved before ED-13 keeps ED-10's one text in `clip_overlay_text`
        (with `clip_text_place`, `clip_text_start`, `clip_text_end`): it becomes text 1 of
        `clip_text_uses` — its own seconds, an end -1 still open — and those fields are
        left empty, so it is never on the video twice. Nothing typed: nothing to do."""
        typed = (self._clip_text_committed or self.clip_overlay_text).strip()
        if not typed:
            return
        self.clip_text_uses = clip_texts_vm.migrate_legacy_text(
            text=typed,
            place=self.clip_text_place,
            start=self.clip_text_start,
            end=self.clip_text_end,
            uses=self.clip_text_uses,
        )
        self._clip_clear_legacy_text()

    def _clip_subtitles_on(self) -> bool:
        """«Agregar subtítulos con tu texto» is on: «Abajo» is theirs (Deivid 2026-11-23)."""
        return bool(self.clip_subtitles)

    def _clip_text_problem(self, media: list[dict[str, object]] | None = None) -> str:
        """What stops the texts ("" = nothing): two in one place at once (criterion 3),
        more than 3, or one «Abajo» under the subtitles (`clip_texts_vm.texts_problem`)."""
        if not self.clip_editor_shown:
            return ""
        return clip_texts_vm.texts_problem(
            self._clip_text_resolved(media), subtitles=self._clip_subtitles_on()
        )

    @rx.var
    def clip_text_problem(self) -> str:
        """`_clip_text_problem`: said in the text's panel and under the timeline, and it
        stops «Siguiente» on «Arma tu video» (criterion 3)."""
        return self._clip_text_problem()

    def _clip_text_holds_next(self) -> bool:
        """«Siguiente» waits on «Arma tu video» while the texts cannot be made."""
        return bool(self.clip_editor_on_screen) and bool(self._clip_text_problem())

    def _clip_ai_missing(self) -> str:
        """ED-07 (design D10): «Siguiente» waits on «Arma tu video» until every AI part
        says what happens in it — «Falta contar qué pasa en la parte con IA 1.» ("")."""
        if not self.clip_editor_on_screen or not self._clip_ai_tokens():
            return ""
        # m-25143472 (P9=A): «Siguiente» off while a block of «Fotos y videos» only
        # guides the AI, with its short words
        guides = self._clip_nfv_blocks()
        if guides:
            return guides[0]["foot"]
        for item in self._clip_tl_media():
            if item.get("kind") != ai_block_vm.TL_KIND:
                continue
            plan = self._clip_ai_plan(str(item["id"]))
            if not str(plan.get("description") or "").strip():
                return ai_block_vm.missing_description_line(int(item.get("ai_n") or 1))  # type: ignore[call-overload]
        # m-25142725 (decision 4): «Siguiente» off while an AI part takes more references
        # than its model's cap, with its reason
        over = self._clip_refs_over()
        return over[0] if over else ""

    def _clip_text_flow(self) -> bool:
        return clip_editor_vm.flow_of(self.clip_edit_block) == clip_editor_vm.FLOW_TEXT

    def _clip_text_current(self) -> str:
        """The text whose panel shows: in the «Texto en pantalla» tab the one being put;
        else the chosen text block's — even while it is empty ("" = none)."""
        present = {str(u.get("uid")) for u in self.clip_text_uses}
        if self._clip_text_flow():
            return next((uid for uid in self._clip_text_put if uid in present), "")
        uid = clip_texts_vm.text_uid(self.clip_edit_block)
        return uid if uid in present else ""

    @rx.var
    def clip_text_panel_on(self) -> bool:
        """A text's panel shows (the tab's, or the chosen text block's)."""
        return bool(self._clip_text_current())

    @rx.var
    def clip_text_panel_row(self) -> dict[str, str]:
        """That panel as strings (`clip_texts_vm.text_panel_row`), {} = none."""
        uid = self._clip_text_current()
        if not uid:
            return {}
        media = self._clip_tl_media()
        resolved = self._clip_text_resolved(media)
        use = next((u for u in resolved if u["uid"] == uid), None)
        if use is None:
            return {}
        row = clip_texts_vm.text_panel_row(
            use,
            media,
            subtitles=self._clip_subtitles_on(),
            palette=self.clip_brand_palette,
            placement=self._clip_placement_kept(),
            taken=self._clip_text_places_taken(resolved, use),
        )
        # m-25114465: said inside the (modal) panel, where a screen reader still hears it
        # — the seconds it was PUT at, fixed then (it is said in the past tense)
        row["added_line"] = self._clip_text_fresh_line if uid == self._clip_text_fresh else ""
        # EF-20 UX review: what «Poner el texto arriba» did, in the same live region as
        # the warning it replaces (never both at once)
        done = uid == self._clip_placement_done and not row["placement_warning"]
        row["placement_done"] = self._clip_placement_done_line if done else ""
        return row

    @staticmethod
    def _clip_text_places_taken(
        resolved: list[dict[str, object]], use: Mapping[str, object]
    ) -> list[str]:
        """EF-20: the places other written texts take at `use`'s seconds (the warning's
        button never offers them: two texts in one place stop «Siguiente»)."""
        return clip_texts_vm.places_taken(
            resolved,
            str(use["uid"]),
            start=float(use["start"]),  # type: ignore[arg-type]
            end=float(use["end"]),  # type: ignore[arg-type]
        )

    def _clip_placement_kept(self) -> list[dict[str, Any]]:
        """EF-20 phase 2: the kept advice of the Clip's videos now, in their order (a video
        taken out of the Clip no longer counts)."""
        kept = self._clip_placement
        return [kept[key] for key in clip_texts_vm.placement_keys(self.clip_videos) if key in kept]

    @rx.event
    async def load_clip_placement(self) -> None:
        """EF-20 phase 2 (m-25026599): read the advice already kept for the Clip's uploaded
        videos. Two hidden readers call it: the timeline's (`clip_placement_videos`, so
        «+ Texto» already knows where a new text is born, decision A) and the text
        panel's (`clip_placement_mount`, another text or video set). It reads only when
        due — once per Clip (its business and videos), and again only when a video had
        none yet and a minute went by (`clip_texts_vm.placement_ask_due`). With the switch
        off (`QUALIFY_VIDEO_PLACEMENT_AI`) it does nothing at all: no session lookup, no
        thread. Server-side with the session's own business; it only reads (the
        `media-worker` made the advice). Whatever fails, the panel shows nothing new."""
        if not placement_enabled():
            return
        keys = clip_texts_vm.placement_keys(self.clip_videos)
        if not keys:
            return
        try:
            tenant_id = await self._clip_preview_tenant()
        except Exception as exc:  # noqa: BLE001 — a hint is never worth failing the panel
            logger.warning("placement advice tenant not read: %s", type(exc).__name__)
            return
        if tenant_id is None:
            return
        signature = clip_texts_vm.placement_signature(str(tenant_id), keys)
        now = time.monotonic()
        if not clip_texts_vm.placement_ask_due(
            signature,
            asked=self._clip_placement_asked,
            missing=self._clip_placement_missing,
            asked_at=self._clip_placement_at,
            now=now,
        ):
            return
        if signature != self._clip_placement_asked:
            self._clip_placement = {}  # another Clip or business: nothing of the last one
        self._clip_placement_asked = signature
        self._clip_placement_at = now
        try:
            read = await asyncio.to_thread(clip_placement_advice, tenant_id, keys)
        except Exception as exc:  # noqa: BLE001 — the provider never raises; belt and braces
            logger.warning("placement advice not read: %s", type(exc).__name__)
            read = ClipPlacementRead(failed=True, waiting=True)
        # a failed read keeps what this Clip already showed; a video still without advice
        # (and only an uploaded one: the others never get it) is asked again later
        if not read.failed:
            self._clip_placement = dict(read.advice)
        self._clip_placement_missing = read.waiting

    @rx.var
    def clip_placement_videos(self) -> str:
        """EF-20 decision A: the timeline's hidden reader's React key — the Clip's videos
        only — so the advice is already kept when «+ Texto» puts a text (it is born in the
        recommended place), not just once a text's panel is open."""
        return "|".join(clip_texts_vm.placement_keys(self.clip_videos))

    @rx.var
    def clip_placement_mount(self) -> str:
        """EF-20 phase 2: the hidden reader's React key in the text's panel — the text and
        the Clip's videos — so another text or another video set mounts it again and
        `load_clip_placement` runs (it reads only when due)."""
        keys = clip_texts_vm.placement_keys(self.clip_videos)
        return f"{self._clip_text_current()}|" + "|".join(keys)

    @rx.var
    def clip_text_fade_s(self) -> float:
        """The panel's text's fade as a number, for its slider (0,3–1 s)."""
        uid = self._clip_text_current()
        use = next((u for u in self.clip_text_uses if str(u.get("uid")) == uid), None)
        return clip_texts_vm.normalize_fade(use.get("fade") if use else None)

    @rx.var
    def clip_text_color_rows(self) -> list[dict[str, str]]:
        """ED-13 (Deivid 2026-11-23): the colour chips of «Franja» / «Recuadro de tu color»
        for the text in the panel (`clip_texts_vm.box_color_rows`), [] for the others."""
        uid = self._clip_text_current()
        if not uid:
            return []
        media = self._clip_tl_media()
        use = next((u for u in self._clip_text_resolved(media) if u["uid"] == uid), None)
        if use is None:
            return []
        return clip_texts_vm.box_color_rows(use, self.clip_brand_palette)

    @rx.var
    def clip_text_add_reason(self) -> str:
        """Why «+ Texto» puts nothing now ("" = it does): nothing to put it over, or 3
        texts already (criterion 2)."""
        return clip_texts_vm.add_reason(self.clip_text_uses, self._clip_tl_media())

    @rx.var
    def clip_text_full(self) -> bool:
        """3 texts: «+ Texto» is off and says why (criterion 2)."""
        return len(self.clip_text_uses) >= clip_texts_vm.TEXTS_MAX

    @rx.var
    def clip_text_warning(self) -> str:
        """The panel's warning: why the last choice was not taken, else what stops the
        texts ("" = none)."""
        return self.clip_text_error or self._clip_text_problem()

    def _clip_text_new(self) -> str:
        """«+ Texto» (the ticket): an EMPTY text (Deivid 2026-11-20: the generated hook is
        never copied in) in the first free gap of «Textos» (m-25114465,
        `clip_texts_vm.text_from_playhead`: from the marker, else the earliest of the
        video; with no gap, from the marker to the end) — «En el medio» while the
        subtitles take «Abajo». Put away from the marker (on the ½ s magnet), the marker
        goes to where it starts, so the preview shows it while it is typed; its panel says
        its seconds (`clip_text_panel_row["added_line"]`, a polite live region inside the
        modal panel); once written and let go, the timeline scrolls to its block
        (`_clip_choose`). Its id, or "" when none fits (`clip_text_add_reason`)."""
        media = self._clip_tl_media()
        uses, uid, why = clip_texts_vm.text_from_playhead(
            self.clip_text_uses,
            media,
            playhead=self.clip_edit_playhead,
            place=clip_texts_vm.default_place(subtitles=self._clip_subtitles_on()),
        )
        if why:
            return ""
        # EF-20, Deivid's decision A: with kept advice for the Clip it is born in the
        # recommended place (or the next free one that does not cover the product); no
        # advice: as before. Only this new text — one that has a place never moves.
        subtitles = self._clip_subtitles_on()
        born = clip_texts_vm.new_text_place(
            self._clip_placement_kept(),
            clip_texts_vm.resolve_text_uses(uses, media),
            uid,
            subtitles=subtitles,
        )
        if born != clip_texts_vm.default_place(subtitles=subtitles):
            uses = clip_texts_vm.set_place(uses, uid, born, subtitles=subtitles)
        self.clip_text_uses = uses
        self._clip_text_put = [uid]
        self.clip_text_error = ""
        self._clip_text_before = {}
        # m-25114465: just put — its panel says its seconds; its first save stays quiet
        self._clip_text_fresh = uid
        self._clip_text_quiet = uid
        new = next(
            (u for u in clip_texts_vm.resolve_text_uses(uses, media) if u["uid"] == uid), None
        )
        self._clip_text_fresh_line = ""
        if new is not None:
            start, end = float(new["start"]), float(new["end"])  # type: ignore[arg-type]
            self._clip_text_fresh_line = clip_texts_vm.added_line(start, end)
            if abs(start - timeline_vm.snap(self.clip_edit_playhead)) > 0.005:
                self.clip_edit_playhead = start
        return uid

    def _clip_text_leave(self, old: str) -> None:
        """A text let go (its block, or the «Texto en pantalla» tab): what was being typed
        says its line, and a text left empty is not kept (`drop_empty`). Leaving the tab
        ends the put."""
        tab = clip_editor_vm.flow_of(old) == clip_editor_vm.FLOW_TEXT
        if not tab and not clip_texts_vm.text_uid(old):
            return
        if self._clip_text_before:
            before, self._clip_text_before = self._clip_text_before, {}
            self._clip_text_said(before)
        kept = clip_texts_vm.drop_empty(self.clip_text_uses)
        if len(kept) != len(self.clip_text_uses):
            self.clip_text_uses = kept
        # leaving the tab ends the put
        self._clip_text_put = []
        self._clip_text_fresh = self._clip_text_quiet = self._clip_text_fresh_line = ""
        self.clip_text_error = ""

    def _clip_text_said(self, before: dict[str, object]) -> None:
        """What typing changed, in the live line — but not the first save of a text
        «+ Texto» just put (m-25114465): its panel already said «Pusiste un texto de …»,
        so the generic «Pusiste un texto.» is not said twice. Later edits say theirs."""
        if self._clip_text_quiet:
            self._clip_text_quiet = ""
            return
        self._clip_edit_changed(before)

    def _clip_text_has(self, uid: str) -> bool:
        return any(str(u.get("uid")) == uid for u in self.clip_text_uses)

    @rx.event
    def set_clip_text_value(self, uid: str, value: str) -> None:
        """Typing in «Qué dice» (at most 120 characters): the preview follows the keys;
        the live line waits until the field is left (`commit_clip_text`)."""
        if not isinstance(value, str) or not self._clip_text_has(uid):
            return
        if not self._clip_text_before:
            self._clip_text_before = self._clip_edit_snapshot()
        uses = clip_texts_vm.set_text(self.clip_text_uses, uid, value)
        lowered = clip_texts_vm.size_went_down(self.clip_text_uses, uses, uid)
        self.clip_text_uses = uses
        self.clip_text_error = ""
        if lowered:  # round 4: written past «Grande»'s limit, it went back to «Mediana»
            self._clip_say(clip_texts_vm.SIZE_DOWN_LINE)

    @rx.event
    def commit_clip_text(self, uid: str = "", _value: str = "") -> None:
        """The field left: the live line says what typing changed («Pusiste un texto.»).
        The side panel stays open on its tab (Deivid 2026-11-17)."""
        before, self._clip_text_before = self._clip_text_before, {}
        if before:
            self._clip_text_said(before)

    @rx.event
    def set_clip_text_place(self, uid: str, place: str | list[str]) -> None:
        """«Arriba · En el medio · Abajo». «Abajo» is off while the subtitles are on: it
        says why and the text stays where it is (Deivid 2026-11-23)."""
        value = place[0] if isinstance(place, list) and place else place
        self._clip_text_set_place(uid, value)

    @rx.event
    def use_clip_text_placement(self, uid: str) -> rx.event.EventSpec | None:
        """EF-20 phase 2: «Poner el texto arriba», the warning's button — the ONLY way the
        advice moves a text, and only when the owner taps it (Deivid 2026-11-23: never by
        itself, never blocking). The place is the one the warning shows now, worked out
        here (never one the browser names); without a warning it does nothing. The
        button then leaves the page: the focus goes to the place chosen (ux-designer)."""
        if not isinstance(uid, str) or uid != self._clip_text_current():
            return None
        resolved = self._clip_text_resolved()
        use = next((u for u in resolved if str(u.get("uid")) == uid), None)
        if use is None:
            return None
        hint = clip_texts_vm.placement_hint(
            self._clip_placement_kept(),
            str(use.get("place")),
            subtitles=self._clip_subtitles_on(),
            taken=self._clip_text_places_taken(resolved, use),
        )
        if not hint["use_place"]:
            return None
        self._clip_text_set_place(uid, hint["use_place"])
        # UX review: said once, inside the panel (its live region), not by a toast nor
        # again by the timeline's line («Cambiaste el lugar del texto.»), which sits
        # behind the modal panel
        self.clip_edit_notice = ""
        self._clip_placement_done = uid
        self._clip_placement_done_line = hint["done"]
        block = clip_texts_vm.text_block_id(uid)
        return rx.call_script(clip_texts_vm.focus_place_script(block))

    def _clip_text_set_place(self, uid: str, value: object) -> None:
        """`set_clip_text_place`'s rule, shared with the warning's button."""
        if not isinstance(value, str) or not self._clip_text_has(uid):
            return
        subtitles = self._clip_subtitles_on()
        if not clip_texts_vm.place_offered(value, subtitles=subtitles):
            if value in clip_texts_vm.PLACES:
                self.clip_text_error = clip_texts_vm.SUBTITLES_BOTTOM_LINE
            return
        before = self._clip_text_snap()  # chosen while typing: one line for both
        self.clip_text_uses = clip_texts_vm.set_place(
            self.clip_text_uses, uid, value, subtitles=subtitles
        )
        self.clip_text_error = ""
        self._clip_edit_changed(before)

    def _clip_text_snap(self) -> dict[str, object]:
        """The editor before this change: from before the first key when something is
        being typed (one line says both), else now."""
        before = self._clip_text_before or self._clip_edit_snapshot()
        self._clip_text_before = {}
        return before

    def _clip_text_store(self, uid: str, uses: list[dict[str, object]]) -> None:
        """A text moved or trimmed by hand: kept with its own seconds (Deivid: moving it
        lets its blocks go) and said in the live line."""
        if uses == self.clip_text_uses:
            return
        before = self._clip_text_snap()
        self.clip_text_uses = uses
        self.clip_text_error = ""
        self._clip_edit_changed(before)

    @rx.event
    def nudge_clip_text(self, uid: str, edge: str, delta: float) -> None:
        """←/→ on a text's focused handle: that edge ½ s,
        inside the video, the text never under 1 s (`clip_texts_vm.nudge_text`)."""
        try:
            step = float(delta)
        except (TypeError, ValueError):
            return
        if edge not in ("start", "end") or not self._clip_text_has(uid):
            return
        media = self._clip_tl_media()
        self._clip_text_store(
            uid, clip_texts_vm.nudge_text(self.clip_text_uses, media, uid, edge, step)
        )

    def _clip_text_time(self, uid: str, start: float, end: float) -> None:
        """A text's block dragged (a whole move: same length) or one of its handles: its
        new seconds, on the ½ s magnet, inside the video."""
        media = self._clip_tl_media()
        use = next((u for u in self._clip_text_resolved(media) if u["uid"] == uid), None)
        if use is None:
            return
        old_start, old_end = float(use["start"]), float(use["end"])  # type: ignore[arg-type]
        moved_start, moved_end = abs(start - old_start) > 0.005, abs(end - old_end) > 0.005
        uses = self.clip_text_uses
        if moved_start and moved_end:
            new = clip_texts_vm.shift_text(uses, media, uid, start - old_start)
        elif moved_start:
            new = clip_texts_vm.nudge_text(uses, media, uid, "start", start - old_start)
        elif moved_end:
            new = clip_texts_vm.nudge_text(uses, media, uid, "end", end - old_end)
        else:
            return
        self._clip_text_store(uid, new)

    @rx.event
    def set_clip_text_fade(self, uid: str, value: list[float] | float | str) -> None:
        """«Tarda en entrar y salir»'s slider, from 0,3 to 1 s, 0,1 s a step (Deivid
        2026-11-24: a slider, no «− 0,1 s / + 0,1 s»). Radix sends a list."""
        if not self._clip_text_has(uid):
            return
        fade = clip_texts_vm.fade_from_slider(value)
        if fade is None:
            return
        uses = clip_texts_vm.set_fade(self.clip_text_uses, uid, fade)
        if uses == self.clip_text_uses:
            return
        before = self._clip_text_snap()
        self.clip_text_uses = uses
        self._clip_edit_changed(before)

    def _clip_text_apply(self, uid: str, change: Any) -> bool:
        """`change(uses, uid)` on the text in the panel; True when something changed
        (said in the live line)."""
        if not self._clip_text_has(uid):
            return False
        uses = change(self.clip_text_uses, uid)
        if uses == self.clip_text_uses:
            return False
        before = self._clip_text_snap()
        self.clip_text_uses = uses
        self.clip_text_error = ""
        self._clip_edit_changed(before)
        return True

    def _clip_text_demo(
        self, uid: str, which: str, *, force: bool = False
    ) -> rx.event.EventSpec | None:
        """ED-13 D: the preview shows the chosen motion once, from 0,3 s before it (not
        with prefers-reduced-motion: the script checks; the panel's «Ver cómo se mueve»
        forces it)."""
        media = self._clip_tl_media()
        use = next((u for u in self._clip_text_resolved(media) if u["uid"] == uid), None)
        if use is None:
            return None
        begin, end = clip_texts_vm.motion_demo(use, which, clip_editor_vm.media_total(media))
        return rx.call_script(clip_texts_vm.show_motion_script(begin, end, force=force))

    @rx.event
    def set_clip_text_layout(self, uid: str, layout: str) -> None:
        """«Fondo de las letras»: Sombra · Franja · Recuadro de tu color · Sin fondo."""
        if layout not in clip_texts_vm.LAYOUT_NAMES:
            return
        self._clip_text_apply(uid, lambda uses, t: clip_texts_vm.set_layout(uses, t, layout))

    @rx.event
    def set_clip_text_box_color(self, uid: str, color: str) -> None:
        """ED-13 (Deivid 2026-11-23): a chip of «Color de la franja» / «Color del
        recuadro» — the Brand Kit's colours, black or white; the live line says it."""
        palette = list(self.clip_brand_palette)
        changed = self._clip_text_apply(
            uid, lambda uses, t: clip_texts_vm.set_box_color(uses, t, color, palette)
        )
        if changed:
            self._clip_say(clip_texts_vm.BOX_COLOR_CHANGED_LINE)

    @rx.event
    def set_clip_text_text_color(self, uid: str, color: str) -> None:
        """ED-13 round 3 (Deivid 2026-11-23): a chip of «Color de las letras» under «Sin
        fondo» — the same colours; the live line says it."""
        palette = list(self.clip_brand_palette)
        changed = self._clip_text_apply(
            uid, lambda uses, t: clip_texts_vm.set_text_color(uses, t, color, palette)
        )
        if changed:
            self._clip_say(clip_texts_vm.TEXT_COLOR_CHANGED_LINE)

    @rx.event
    def set_clip_text_size(self, uid: str, size: str | list[str]) -> None:
        """ED-13 round 4 (Deivid 2026-11-23): «Pequeña · Mediana · Grande». «Grande» for a
        text over `LARGE_MAX` characters is off: its reason is the line under it."""
        value = size[0] if isinstance(size, list) and size else size
        if not isinstance(value, str) or value not in clip_texts_vm.SIZE_NAMES:
            return
        changed = self._clip_text_apply(uid, lambda uses, t: clip_texts_vm.set_size(uses, t, value))
        if changed:
            self._clip_say(clip_texts_vm.SIZE_CHANGED_LINE)

    @rx.event
    def set_clip_text_motion_in(self, uid: str, motion: str) -> rx.event.EventSpec | None:
        """«Cómo entra»: the exit goes with it until the owner chose one. «Letra por
        letra» for a text over 40 characters is off: its reason is the line under it."""
        if motion not in clip_texts_vm.MOTION_IN_NAMES:
            return None
        changed = self._clip_text_apply(
            uid, lambda uses, t: clip_texts_vm.set_motion_in(uses, t, motion)
        )
        return self._clip_text_demo(uid, "in") if changed else None

    @rx.event
    def set_clip_text_motion_out(self, uid: str, motion: str) -> rx.event.EventSpec | None:
        """«Cómo sale»: chosen, it no longer goes with the entrance."""
        if motion not in clip_texts_vm.MOTION_OUT_NAMES:
            return None
        changed = self._clip_text_apply(
            uid, lambda uses, t: clip_texts_vm.set_motion_out(uses, t, motion)
        )
        return self._clip_text_demo(uid, "out") if changed else None

    @rx.event
    def show_clip_text_motion(self, uid: str) -> rx.event.EventSpec | None:
        """«Ver cómo se mueve» (prefers-reduced-motion): its entrance, once, on demand."""
        return self._clip_text_demo(uid, "in", force=True)

    def _clip_texts_follow(self, mapping: dict[str, list[str]] | None = None) -> list[str]:
        """ED-13: after «Fotos y videos» changed (moved, cut, trimmed, removed), the texts
        follow their blocks with the same `mapping` as the effects (`follow_text_media`:
        one per group of blocks still side by side, gone with its blocks). The names of
        the written texts that went, for the live line («el texto «2×1»»)."""
        uses = clip_texts_vm.normalize_text_uses(self.clip_text_uses)
        followed, _gone = clip_texts_vm.follow_text_media(uses, self._clip_tl_media(), mapping)
        kept = {str(u["uid"]) for u in followed}
        names = [
            f"el texto «{str(u['text']).strip()}»"
            for u in uses
            if str(u["uid"]) not in kept and str(u.get("text") or "").strip()
        ]
        if followed != self.clip_text_uses:
            self.clip_text_uses = followed
        return names

    @rx.event
    def toggle_clip_effect(self, effect_id: str) -> rx.event.EventSpec | None:
        """Mark or unmark an effect of the list (several may go together)."""
        effect = editor_contract.effect_of(effect_id)
        if effect is None:
            return None
        if effect.needs_own_video and not self._clip_edit_key():
            return None
        if not editor_contract.effect_available(effect, _ASSETS_ROOT):
            return None  # a layer whose loop does not exist yet is never offered
        if effect.preview_asset:
            return None  # ED-04: a layer is put with «+ Efecto» (`add_clip_effect`)
        marking = effect_id not in self.clip_effect_ids
        if marking and effect_id == editor_contract.FAST_MOTION and not self._clip_fast_allowed():
            return None  # shown off, with its reason: a video under 15 s
        before = self._clip_edit_snapshot()
        if effect_id in self.clip_effect_ids:
            self.clip_effect_ids = [e for e in self.clip_effect_ids if e != effect_id]
            if effect_id == editor_contract.FAST_MOTION and self._clip_cut_known():
                # back to the stretch from before «Cámara rápida»; without one, the
                # whole video at normal speed is trimmed to the usual 15 s (E3)
                kept = self._clip_fast_before
                if kept:
                    start, end = editor_contract.clamp_stretch(
                        kept["start"], kept["end"], self.clip_source_seconds
                    )
                elif self.clip_cut_end - self.clip_cut_start > (
                    editor_contract.DEFAULT_STRETCH_SECONDS
                ):
                    whole = editor_contract.whole_video(
                        self.clip_source_key, self.clip_source_seconds
                    )
                    start, end = whole.start_s, whole.end_s
                else:
                    start, end = self.clip_cut_start, self.clip_cut_end
                self.clip_cut_start, self.clip_cut_end = start, end
                count = len(self.clip_cut_pieces)
                self.clip_cut_pieces = []
                self._clip_fast_before = {}
                if count > 1:
                    self._clip_effects_follow(
                        clip_editor_vm.collapse_mapping(self._clip_edit_key(), count)
                    )
        else:
            self.clip_effect_ids = [*self.clip_effect_ids, effect_id]
            if effect_id == editor_contract.FAST_MOTION and self._clip_cut_known():
                # sped up, the whole video fits: propose all of it (no 15 s cap) and the
                # speed whose result is closest to 5 s — one change, one line
                self._clip_fast_before = {
                    "start": self.clip_cut_start,
                    "end": self.clip_cut_end,
                }
                whole = editor_contract.whole_video(self.clip_source_key, self.clip_source_seconds)
                had_cut = (self.clip_cut_start, self.clip_cut_end) != (
                    whole.start_s,
                    whole.end_s,
                )
                start, end, speed = clip_editor_vm.fast_proposal(self.clip_source_seconds)
                self.clip_cut_start, self.clip_cut_end, self.clip_speed = start, end, speed
                count = len(self.clip_cut_pieces)
                self.clip_cut_pieces = []  # sped up, the whole video is one piece again
                if count > 1:
                    self._clip_effects_follow(
                        clip_editor_vm.collapse_mapping(self._clip_edit_key(), count)
                    )
                self._clip_edit_changed(before)
                # the live line says what it did to the stretch
                self.clip_edit_notice = clip_editor_vm.fast_on_line(
                    speed,
                    had_cut=had_cut,
                    capped=self.clip_source_seconds > clip_editor_vm.SOURCE_MAX_SECONDS + 0.005,
                )
                self.clip_edit_notice = self._clip_with_follow(self.clip_edit_notice)
                return None
        return self._clip_edit_changed(before)

    @rx.event
    def set_clip_speed(self, value: str | list[str]) -> rx.event.EventSpec | None:
        """«Velocidad»: ×2 · ×3 · ×5 · ×10 · ×20 — only a speed that is on — of the piece
        it is about (`_clip_speed_target`; ED-03, «Por pedazo»)."""
        try:
            speed = int(str(value).lstrip("×x"))
        except ValueError:
            return None
        if speed not in editor_contract.FAST_MOTION_SPEEDS:
            return None
        CreativeState.set_clip_block_speed.fn(self, self._clip_speed_target(), str(speed))
        return None

    # -- ED-10 m-25026648: the timeline's events ------------------------------------------

    def _clip_block_url(self, block: str) -> rx.event.EventSpec:
        """The address says which block is chosen (`?bloque=video-2`, N3): pushed for the
        first one, replaced for the next, walked back when let go — only through an entry
        this page load pushed (`clip_editor_vm.block_url_script`: after a reload, walking
        back reloaded the whole page, Deivid 2026-11-20). A flow «Agregar» opened (its side
        panel) adds the same kind of entry without a word: «atrás» closes the panel first."""
        media, overlays, _total = self._clip_tl()
        flow = clip_editor_vm.is_flow(block)
        slug = clip_editor_vm.block_slug(media, overlays, block) if block and not flow else ""
        if clip_refs_vm.is_ref(block):
            # m-25142725: `?bloque=referencia-foto-2`
            slug = clip_refs_vm.slug(self.clip_refs, block, clip_editor_vm.media_total(media))
        return rx.call_script(
            clip_editor_vm.block_url_script(clip_editor_vm.BLOCK_PARAM, slug, flow=flow)
        )

    def _clip_text_let_go(self, old: str, new: str) -> str:
        """`old` is let go for `new` (`_clip_text_leave`: what typing changed is said, an
        empty text goes, the put ends). m-25114465: when that closes the panel of a text
        «+ Texto» just put — towards nothing chosen or a flow, never another block — and
        the text was written and kept, its block (now drawn) to scroll the tracks to
        sideways; else ""."""
        fresh = self._clip_text_fresh
        self._clip_text_leave(old)
        # EF-20 review: «Listo: el texto quedó …» belongs to the panel it was said in —
        # another text chosen or the panel closed lets it go
        self._clip_placement_done = self._clip_placement_done_line = ""
        closing = not new or clip_editor_vm.is_flow(new)
        if closing and fresh and self._clip_text_has(fresh) and not self._clip_text_fresh:
            return clip_texts_vm.text_block_id(fresh)
        return ""

    def _clip_choose(self, block: str, *, keep_aim: bool = False) -> list[rx.event.EventSpec]:
        """One thing under the timeline at a time: a block (its panel) or a flow. ED-12
        review: leaving «Foto o video» for anything else lets its place go — what comes
        in next goes at the end, as before — unless the panel is closing (`keep_aim`:
        «Tu Galería»'s files still go in, then `jump_clip_preview` lets it go)."""
        self._clip_notice_done()
        shown = ""  # m-25114465: a text just put, to scroll to once its panel closes
        media = clip_editor_vm.FLOW_MEDIA
        if (
            not keep_aim
            and clip_editor_vm.flow_of(self.clip_edit_block) == media
            and clip_editor_vm.flow_of(block) != media
        ):
            self._clip_insert_at = -1
        # m-25114465: one thing under the timeline at a time — a block or a flow closes a join
        self.clip_join_open = ""
        # ED-06: … and the general panel (design D21)
        self.clip_general_open = False
        if block != self.clip_edit_block:
            # a handle's «hasta aquí» and an off speed's «why» belong to their block
            self.clip_cut_error = ""
            self.clip_speed_refused = ""
            self.clip_effect_error = ""
            # ED-13: a text let go says what typing changed; left empty, it goes
            shown = self._clip_text_let_go(self.clip_edit_block, block)
        self.clip_edit_block = block
        events = [self._clip_block_url(block)]
        if block:
            events.append(rx.call_script(f"window.__qTimeline?.reveal({json.dumps(block)})"))
        if shown:
            events.append(rx.call_script(clip_editor_vm.reveal_new_script(shown)))
        return events

    @rx.event
    def select_clip_block(self, block_id: str) -> list[rx.event.EventSpec]:
        """A block tapped (or Enter): it is chosen and its panel shows; tapped again, it
        lets go."""
        rows = self._clip_tl_rows()
        if not any(row["id"] == block_id for row in rows):
            return []
        return self._clip_choose("" if self.clip_edit_block == block_id else block_id)

    def _clip_close_flow(self) -> list[Any]:
        """The side panel closes («Listo», ✕, Escape, the backdrop): what «Tu Galería»
        holds chosen goes in first — as the media drawer's close always did (UX review)
        — then nothing is chosen and the focus goes back to what opened it."""
        from .gen_gallery_pick_state import GenGalleryPickState  # noqa: PLC0415

        media = clip_editor_vm.flow_of(self.clip_edit_block) == clip_editor_vm.FLOW_MEDIA
        events: list[Any] = list(self._clip_choose("", keep_aim=True))
        if media:
            self._stop_playing()
            events.append(GenGalleryPickState.finish(MEDIA_DRAWER_CLIP))
            # ED-12: once the last of «Tu Galería» went in, the preview jumps to what
            # was added and the next files go at the end again
            events.append(CreativeState.jump_clip_preview)
        return events

    @rx.event
    def done_clip_block(self) -> list[Any]:
        """«Listo» (or Escape): nothing chosen; a side panel open closes."""
        block = self.clip_edit_block
        if clip_editor_vm.is_flow(block):
            return self._clip_close_flow()
        # the panel goes away with the choice: the focus goes back to the block, as
        # Escape does (ED-10 UX review)
        return [*self._clip_choose(""), *([self._clip_focus_after(block)] if block else [])]

    @staticmethod
    def _clip_focus_after(block_id: str) -> rx.event.EventSpec:
        """The focus once a block's panel goes away: that block (`block_id`), or «+»
        ("") — `window.__qTimeline.focusAfter` waits for the re-render."""
        return rx.call_script(f"window.__qTimeline?.focusAfter({json.dumps(block_id)})")

    def _clip_track_place(self, block_id: str) -> tuple[str, int]:
        """A block's track and its place in it (0-based), `("", -1)` for none."""
        for row in self._clip_tl_rows():
            if row["id"] == block_id:
                same = [r["id"] for r in self._clip_tl_rows() if r["track"] == row["track"]]
                return row["track"], same.index(block_id)
        return "", -1

    def _clip_ref_last_gone(self, track: str = "") -> bool:
        """A reference track lost its last block and the group still shows (thin line)."""
        if track and track not in clip_refs_vm.KIND_OF_TL:
            return False
        return self._clip_refs_live() and not self._clip_ref_rows()

    def _clip_removed(self, track: str, index: int) -> list[Any]:
        """After «Quitar»: nothing chosen, and the focus on the block now in the removed
        one's place in its track (the next one), else on «+» (ED-10 UX review)."""
        same = [r["id"] for r in self._clip_tl_rows() if r["track"] == track]
        following = same[index] if 0 <= index < len(same) else ""
        if self._clip_ref_last_gone(track):
            # m-25142725 (plegar, mockup 06): the last reference went — «Agregar» of
            # «Sin referencias todavía», else as before
            return [
                *self._clip_choose(""),
                rx.call_script(clip_refs_vm.last_removed_focus_script(following)),
            ]
        return [*self._clip_choose(""), self._clip_focus_after(following)]

    @rx.event
    def set_clip_flow_drawer_open(self, value: bool) -> list[Any]:
        """The side panel: its ✕, Escape and the backdrop close it as «Listo» does.
        Never acts while another drawer is the one up."""
        if value or self.media_drawer_open or not clip_editor_vm.is_flow(self.clip_edit_block):
            return []
        return self._clip_close_flow()

    def _clip_media_flow(self, tab: str = "") -> list[Any]:
        """«¿Con qué lo armamos?» in the side panel: the SAME selector the Clip's media
        drawer has («Tus productos · Tu Galería · Subir · Publicaciones · Inspiración»),
        on the drawer's own target so its tabs, loads and «Tu Galería» work as there —
        but in this panel (Deivid 2026-11-17: never a second panel on top)."""
        from .gen_gallery_pick_state import GenGalleryPickState  # noqa: PLC0415

        self.media_drawer_target = MEDIA_DRAWER_CLIP
        self.media_drawer_open = False
        self.product_change_note = ""
        self.product_seed_note = ""
        self._stop_playing()
        if not tab and not self.selected_product_id:
            tab = "catalog"  # Deivid 2026-11-13: «Tus productos» first while none is chosen
        if tab in CLIP_SOURCE_TABS:
            self.clip_source_tab = tab
        if self.clip_source_tab not in self._clip_source_tabs():
            self.clip_source_tab = "catalog"  # «Inspiración» is not offered here now
        loads = self._tab_loads(self.clip_source_tab)
        events: list[Any] = [GenGalleryPickState.reset_choice]
        if loads is not None:
            events += loads if isinstance(loads, list) else [loads]
        return events

    def _clip_open_flow(self, flow: str, *, tab: str = "", opener: str = "") -> list[Any]:
        if flow not in clip_editor_vm.FLOWS:
            return []
        already = clip_editor_vm.flow_of(self.clip_edit_block) == flow
        before = self.clip_edit_block
        self.clip_flow_opener = opener
        events: list[Any] = list(self._clip_choose(clip_editor_vm.FLOW_MARK + flow))
        if flow == clip_editor_vm.FLOW_IDEA and not already:
            self.clip_idea_epoch += 1  # ED-06: reopened, the last error goes
        if flow == clip_editor_vm.FLOW_EFFECT and not already:
            # ED-04: «¿En qué partes va?» opens on the block that was chosen, else on all
            ids = self._clip_media_ids()
            self.clip_effect_parts = [before] if before in ids else ids
            self.clip_effect_error = ""
            if not self.clip_effect_category_read:
                events.append(CreativeState.load_clip_effect_rubro)
        if flow == clip_editor_vm.FLOW_MEDIA and not already:
            # ED-12: what is chosen goes in after the block under the marker
            media = self._clip_tl_media()
            if clip_editor_vm.timeline_full(media):
                self._clip_insert_at = -1
            else:
                self._clip_aim(clip_editor_vm.index_after_playhead(media, self.clip_edit_playhead))
        if flow == clip_editor_vm.FLOW_MEDIA and not (already and not tab):
            events += self._clip_media_flow(tab)
        if flow == clip_editor_vm.FLOW_TEXT and not self._clip_text_current():
            # ED-13: «+ Texto» puts an empty text from the marker to the end and
            # opens its panel (none fits: the tab says why, `clip_text_add_reason`)
            before_s = self.clip_edit_playhead
            uid = self._clip_text_new()
            if uid:
                # m-25114465: put elsewhere than the marker, the preview goes there first
                # (an empty text has no block yet: the timeline scrolls to it once it is
                # written and its panel closes, `_clip_choose`)
                if abs(self.clip_edit_playhead - before_s) > 0.005:
                    events.append(
                        rx.call_script(clip_editor_vm.jump_script(self.clip_edit_playhead))
                    )
                events.append(rx.call_script(clip_texts_vm.focus_field_script()))
        return events

    @rx.event
    def open_clip_flow(self, flow: str) -> list[Any]:
        """«Agregar» → «Foto o video», «Texto», «Efecto» or «Pedir una idea»: the ONE
        side panel opens on that tab (Deivid 2026-11-17). ED-13: «Texto» puts a new
        text from the marker and opens its panel; with 3 texts it is off. ED-12: with 8
        photos or videos «Foto o video» is off. Why is said ONCE, by the note above
        «Agregar» (`clip_tl_add_note`, the «+»'s `aria-describedby`) — m-25114465 (live
        test): not again on the timeline's live line, where it read twice in a row.
        ED-07: «Parte con IA» puts one on the track at the marker and opens its panel."""
        if flow == ai_block_vm.ADD_KEY:
            return self._clip_add_ai_part()
        if flow == clip_avatar_vm.KIND:
            return self._clip_add_avatar()  # m-25112921: «Avatar» goes on the track too
        if flow == clip_editor_vm.FLOW_REF:
            return self._clip_open_refs()  # m-25142725: «Mostrar a la IA»
        if flow == clip_editor_vm.FLOW_LEFT_OUT:
            return self._clip_open_left_out(self.clip_edit_block)  # m-25143223
        if flow == clip_editor_vm.FLOW_MEDIA and clip_editor_vm.timeline_full(
            self._clip_tl_media()
        ):
            return []
        if flow == clip_editor_vm.FLOW_TEXT and self.clip_text_full:
            return []
        return self._clip_open_flow(flow)

    @rx.event
    def switch_clip_flow(self, flow: str | list[str]) -> list[Any]:
        """A tab of the side panel chosen: the panel stays, on that tab."""
        value = flow[0] if isinstance(flow, list) and flow else flow
        if not isinstance(value, str) or not clip_editor_vm.is_flow(self.clip_edit_block):
            return []
        if clip_editor_vm.flow_of(self.clip_edit_block) == value:
            return []
        if value == clip_editor_vm.FLOW_REF:
            return self._clip_open_refs()  # m-25142725: only with the AI parts on
        if value == clip_editor_vm.FLOW_LEFT_OUT:
            # m-25143223: only while the reel was cut; aimed at the part it was before
            return self._clip_open_left_out(
                self._clip_left_out_target, opener=self.clip_flow_opener
            )
        # back on «¿Con qué lo armamos?», its source is the one left open
        return self._clip_open_flow(value, tab=self.clip_source_tab, opener=self.clip_flow_opener)

    @rx.event
    def hear_clip_time(self, t: float, reason: str = "") -> None:
        """The preview's clock rested (a pause or a seek): where a new text or effect
        starts."""
        try:
            self.clip_edit_playhead = max(float(t), 0.0)
        except (TypeError, ValueError):
            return

    def _clip_media_ids(self) -> list[str]:
        return [str(item["id"]) for item in self._clip_tl_media()]

    def _clip_move_media(self, block_id: str, index: int) -> None:
        """A video or a photo to its new place on the timeline: the Clip's order of
        files follows (the AI's opening and closing frames too, as in «Orden de tu
        video»), with «Moviste el video 2.»."""
        media = self._clip_tl_media()
        moved = timeline_vm.move_to(media, block_id, index)  # type: ignore[arg-type]
        if [item["id"] for item in moved] == [item["id"] for item in media]:
            return
        # the pieces «Cortar» made of the own video stay side by side (the recipe is
        # the own video's pieces in order; the other files are references): a move
        # that would split them up is not taken
        own = self._clip_edit_key()
        at = [i for i, item in enumerate(moved) if own and item["key"] == own]
        if at and at[-1] - at[0] + 1 != len(at):
            return
        before = self._clip_edit_snapshot()
        mapping: dict[str, list[str]] = {}
        if len(self.clip_cut_pieces) > 1:
            order = [clip_editor_vm.piece_of(str(moved[i]["id"]))[1] for i in at]
            self.clip_cut_pieces = [list(self.clip_cut_pieces[n]) for n in order]
            mapping = clip_editor_vm.order_mapping(own, order)
        shown = list(dict.fromkeys(str(m["key"]) for m in moved))
        keys = self._clip_order_keys()  # ED-07: the AI parts move too
        self.clip_sequence = clip_editor_vm.reorder_keys(keys, shown)
        self._sync_clip_frames()
        # ED-04: an effect stuck to a block moves with it (one whose blocks are no longer
        # side by side becomes one per group)
        self._clip_effects_follow(mapping)
        self._clip_edit_changed(before)
        if self.clip_edit_notice:
            # ED-07: an AI part says its number before and after («ahora es la parte con IA 1»)
            was = next((int(m.get("ai_n") or 0) for m in media if m["id"] == block_id), 0)  # type: ignore[call-overload]
            self.clip_edit_notice = self._clip_with_follow(
                timeline_vm.moved_text(moved, block_id, was=was)  # type: ignore[arg-type]
            )
        pieces_now = [str(moved[i]["id"]) for i in at]
        if self.clip_edit_block in pieces_now:
            # a piece's id is its place: the chosen piece keeps being the chosen one
            place = pieces_now.index(self.clip_edit_block)
            self.clip_edit_block = clip_editor_vm.piece_id(own, place)

    # -- ED-12 m-25029107: photos and videos put in at a place of the timeline ----------

    def _clip_aim(self, index: int) -> None:
        """What goes in next lands at block `index` of the timeline (clamped to its
        ends). The order known now is written first, so only files added after this
        count as new (`_clip_place_fresh`)."""
        media = self._clip_tl_media()
        self.clip_sequence = self._clip_order_keys()
        self._clip_insert_at = min(max(int(index), 0), len(media))

    def _clip_place_fresh(self) -> None:
        """Files the Clip did not hold before (`clip_sequence` does not know them yet)
        go to the block aimed at, in the order they came; the next ones go after them.
        The preview jumps to the first one (`_clip_jump_s`) and the live line says it
        («Agregaste la foto 2.»). Nothing aimed (-1): they go where `_clip_strip` puts
        them, as before."""
        at = self._clip_insert_at
        if at < 0:
            return
        known = set(self.clip_sequence)
        strip = self._clip_strip()
        fresh = [item["key"] for item in strip if item["key"] not in known]
        if not fresh:
            return
        media = self._clip_tl_media()
        keys = self._clip_order_keys()  # ED-07: the AI parts keep their places
        self.clip_sequence = clip_editor_vm.insert_order(keys, media, fresh, at)
        placed = self._clip_tl_media()
        spots = [i for i, item in enumerate(placed) if item["key"] in fresh]
        if not spots:
            return  # a reference for the AI only (Inspiración, Pinterest): not a block
        self._clip_insert_at = spots[-1] + 1
        if self._clip_jump_s < 0:
            # several added in a row: the preview goes to the first of them
            self._clip_jump_s = clip_editor_vm.block_start(placed, spots[0])
        # the marker on the last one added: «+ Foto o video» again puts the next after it
        self.clip_edit_playhead = clip_editor_vm.block_start(placed, spots[-1])
        self._clip_say(clip_editor_vm.added_line(placed, spots))

    def _clip_cap_begin(self) -> None:
        """An owner action that may bring photos or videos starts counting from zero."""
        self._clip_cap_added = 0
        self._clip_cap_out = []

    def _clip_cap_note(self) -> str:
        """What the timeline's 8 blocks left out of the current action ("" = nothing).
        «ya tiene 8» only when the timeline really is full (ED-12 UX review S1)."""
        full = clip_editor_vm.timeline_full(self._clip_tl_media())
        return clip_editor_vm.cap_line(self._clip_cap_added, self._clip_cap_out, full=full)

    def _clip_say(self, line: str, *, before: str | None = None) -> None:
        """The editor's live line (`clip_edit_notice`, a `role=status`). ED-12 UX review
        S7: the same words said again would change nothing in the page and a screen
        reader would stay quiet — so a repeat toggles a thin space at its end
        (`clip_editor_vm.SAY_AGAIN`): the text changes, what is read does not.
        ``before``: the line the page shows now, when this event already changed it."""
        shown = self.clip_edit_notice if before is None else before
        if line and shown == line:
            line = f"{line}{clip_editor_vm.SAY_AGAIN}"
        self.clip_edit_notice = line
        self._clip_ref_own = True  # m-25142725: this change's own words

    def _clip_cap_refuse(self, kinds: Sequence[str]) -> None:
        """Files the action brought that are left out before they are even stored."""
        self._clip_cap_out = [*self._clip_cap_out, *kinds]

    def _clip_cap_trim(self) -> list[str]:
        """ED-12 (Deivid: «que se elimine el último con el aviso»): with «Arma tu video»
        on, the timeline never passes `SEGMENTS_MAX` blocks, whichever way files came in
        (the drawer's «Tu Galería», «Subir», «Publicaciones» — a carousel or a gallery
        whole —, a product's media, files dropped on the timeline). The files the Clip
        did not hold before (`clip_sequence` does not know them yet) go in from the first
        chosen while they fit; the rest are not added — nothing already there leaves,
        and what was stored stays stored. The own video's pieces count one each
        (`clip_editor_vm.keep_within_cap`). Editor off: the Clip's own 9 photos / 3
        videos rule, unchanged. Returns the kind of each file THIS call left out (ED-12
        review: the live line says only what this call did, never an earlier count)."""
        if not self.clip_editor_shown:
            return []
        known = set(self.clip_sequence)
        kind = {
            **{v["key"]: "video" for v in self.clip_videos},
            **{i["key"]: "photo" for i in self.clip_images},
        }
        fresh = [
            *(i["key"] for i in self.clip_images if i["key"] not in known),
            *(v["key"] for v in self.clip_videos if v["key"] not in known),
        ]
        if not fresh:
            return []
        kept, out = clip_editor_vm.keep_within_cap(fresh, self._clip_tl_media())
        self._clip_cap_added += len(kept)
        if not out:
            return []
        gone = set(out)
        left = [kind[key] for key in out]
        self._clip_cap_refuse(left)
        self.clip_images = [i for i in self.clip_images if i["key"] not in gone]
        self.clip_videos = [v for v in self.clip_videos if v["key"] not in gone]
        return left

    def _clip_jump_events(self) -> list[rx.event.EventSpec]:
        """The preview to where the last files went in (criterion: «la vista previa
        salta ahí»), once."""
        seconds = self._clip_jump_s
        self._clip_jump_s = -1.0
        return [rx.call_script(clip_editor_vm.jump_script(seconds))] if seconds >= 0 else []

    @rx.event
    def jump_clip_preview(self) -> list[rx.event.EventSpec]:
        """After «¿Con qué lo armamos?» closed and what «Tu Galería» held went in: the
        preview goes to the first file added, and the next files go at the end again."""
        self._clip_insert_at = -1
        return self._clip_jump_events()

    @rx.var
    def clip_tl_full(self) -> bool:
        """The timeline holds 8 photos or videos: «+ Foto o video» is off (criterion 6)."""
        return clip_editor_vm.timeline_full(self._clip_tl_media())

    @rx.var
    def clip_tl_add_note(self) -> str:
        """Said above «Agregar» while it cannot take more photos or videos, or (ED-13,
        criterion 2) more texts. m-25114465 (live test): while the «Texto en pantalla»
        tab SHOWS why no text goes in — open with no text of its own (`_text_tab`:
        `clip_text_add_reason`) — the note leaves it out, so it is never on screen twice.
        With that tab on a text (the 3rd just put), the note still says it: «Texto» is
        off and something must say why."""
        lines = []
        if clip_editor_vm.timeline_full(self._clip_tl_media()):
            lines.append(clip_editor_vm.FULL_LINE)
        elif self._clip_ai_on():
            # ED-07: «Parte con IA» off — 6 AI parts or 60 s (8 blocks is the line above)
            why = ai_block_vm.add_reason(
                self._clip_ai_segments(), avatars=len(self._clip_avatar_entries())
            )
            if why:
                lines.append(why)
        if self._clip_avatar_on() and not clip_editor_vm.timeline_full(self._clip_tl_media()):
            # m-25112921: «Avatar» off — 3 on this video, today's cap, 6 children of IA, 60 s
            why = self._clip_avatar_add_off()
            if why and why not in lines:
                lines.append(why)
        if self._clip_ai_on() and not self._clip_ai_tokens() and not lines:
            lines.append(clip_refs_vm.NO_AI_PART)  # m-25142725: «Mostrar a la IA» off
        tab_says = self._clip_text_flow() and not self._clip_text_current()
        if len(self.clip_text_uses) >= clip_texts_vm.TEXTS_MAX and not tab_says:
            lines.append(clip_texts_vm.TEXTS_FULL)
        return " ".join(lines)

    @rx.event
    async def handle_clip_timeline_uploads(
        self, files: list[rx.UploadFile]
    ) -> list[rx.event.EventSpec] | None:
        """Files of the computer dropped on the timeline (criterion 4): uploaded through
        the SAME flow as «Subir» (`_upload_clip_kind`: its rooms, names and notes) and
        put where they were dropped (`drop_clip_block` «place» aimed it just before).
        Never more than the timeline's 8 photos or videos: the first ones dropped go in,
        the rest are not even stored, and the live line says how many did not
        (`clip_editor_vm.cap_line`)."""
        from qualify_creative.video import is_video_filename  # noqa: PLC0415 — as the provider

        def kinds(dropped: list[rx.UploadFile]) -> list[str]:
            return ["video" if is_video_filename(f.name or "") else "photo" for f in dropped]

        self._clip_cap_begin()
        shown = self.clip_edit_notice
        aimed = self._clip_insert_at  # «Foto o video» open: its place (-1 = none)
        drop_at = self._clip_drop_at
        refused = self._clip_drop_refused
        self._clip_drop_refused = ""
        try:
            media = self._clip_tl_media()
            room = clip_editor_vm.media_room(media)
            if not files:
                return None  # the browser refused all of it: its line is already said
            if room <= 0:
                # nit 7: the full timeline's words and what the browser refused, together
                self._clip_cap_refuse(kinds(files))
                self._clip_say_drop(self._clip_cap_note(), refused)
                return None
            if drop_at >= 0:
                self._clip_aim(drop_at)
            elif self._clip_insert_at < 0:
                self._clip_aim(clip_editor_vm.index_after_playhead(media, self.clip_edit_playhead))
            # A drop with photos and videos mixed stores its photos first, then its videos
            # (one upload per kind, as «Subir»): within what fits, the videos land after
            # the photos, whatever their order in the drop.
            taken = files[:room]
            self._clip_cap_refuse(kinds(files[room:]))
            images = [f for f in taken if not is_video_filename(f.name or "")]
            videos = [f for f in taken if is_video_filename(f.name or "")]
            self._clear_clip_notes()
            self.clip_edit_notice = ""
            videos_refused = 0
            if images:
                await self._upload_clip_kind(clip_gallery_vm.IMAGE, images)
            if videos:
                videos_refused = await self._upload_clip_kind(clip_gallery_vm.VIDEO, videos)
            self._clip_say_drop(self._clip_drop_line(videos_refused), refused, before=shown)
            return self._clip_jump_events()
        finally:
            # ED-12 review: a drop's gap is used once — an upload that fails or never
            # comes leaves nothing aimed for what comes in next; a drop with no gap of its
            # own, made while «Foto o video» is open, keeps that panel's place — moved on
            # past what went in, as a pick there does
            self._clip_drop_at = -1
            if drop_at >= 0 or aimed < 0:
                self._clip_insert_at = -1

    def _clip_drop_line(self, videos_refused: int) -> str:
        """What a drop of the computer's files says once it was stored (ED-12 UX review
        S1). What passed the 8 is said in place of «Agregaste…» (it says how many went
        in). When the Clip's own 3 videos refused some, ONE sentence says it and counts
        the videos the 8 left out too («No agregamos los 2 videos: ya tienes 3 videos, el
        máximo…»); the 8's sentence, if any, then speaks only of photos: two short true
        sentences. The other notes of «Subir» (its 9 photos) follow."""
        added_words = self.clip_edit_notice
        out = self._clip_cap_out
        notes = dict(self.clip_notes)
        if videos_refused <= 0:
            lines = [self._clip_cap_note() or added_words]
        else:
            photos_out = [kind for kind in out if kind == "photo"]
            videos_out = len(out) - len(photos_out)
            full = clip_editor_vm.timeline_full(self._clip_tl_media())
            photo_line = clip_editor_vm.cap_line(self._clip_cap_added, photos_out, full=full)
            # (no reel case: with a reel's video the editor is not shown)
            video_line = clip_editor_vm.video_cap_line(
                videos_refused + videos_out, most=clip_gallery_vm.MAX_VIDEOS
            )
            lines = [photo_line or added_words, video_line]
            notes.pop(clip_gallery_vm.VIDEO, None)  # said above, with the 8's videos summed
        lines += [n for n in notes.values() if n]
        return " ".join(dict.fromkeys(n for n in lines if n))

    def _clip_say_drop(self, line: str, refused: str, *, before: str | None = None) -> None:
        """A drop's line, with what the browser refused of it (said once: the editor's
        next action takes the line away)."""
        self._clip_say(" ".join(n for n in (line, refused) if n), before=before)
        self._clip_notice_once = self.clip_edit_notice if refused else ""

    @rx.event
    def clip_timeline_files_rejected(self, rejected: list[dict[str, Any]]) -> None:
        """What the timeline's drop refused in the browser: another type says «Ese
        archivo no es una foto ni un video. Prueba con otro.»; too heavy, the size."""
        line = clip_editor_vm.timeline_rejected_line(rejected)
        if line:
            self._clip_say(line)
            self._clip_drop_refused = line
            self._clip_notice_once = self.clip_edit_notice

    def _clip_notice_done(self) -> None:
        """What a drop refused is said once (Deivid review): the editor's next action —
        choosing a block, opening «Agregar», a change, another drop — takes the line
        away, or puts its own words in its place. Not the preview's clock: it also moves
        by itself to what a drop added. A drop's gap no upload used (the browser refused
        all of it) goes too (ED-12 review)."""
        self._clip_drop_at = -1
        once = self._clip_notice_once
        self._clip_notice_once = ""
        if once and self.clip_edit_notice == once:
            self.clip_edit_notice = ""

    def _clip_overlay(self, block_id: str) -> dict[str, object]:
        _media, overlays, _total = self._clip_tl()
        return next((row for row in overlays if row["id"] == block_id), {})

    def _clip_set_overlay_time(self, block_id: str, start: float, end: float) -> None:
        """A text or an effect at its new seconds (½ s, inside the video, ≥ 1 s)."""
        row = self._clip_overlay(block_id)
        if not row:
            return
        _media, _overlays, total = self._clip_tl()
        if row["kind"] == "effect" and row.get("uid"):
            self._clip_set_use_time(str(row["uid"]), start, end, total)
            return
        if row["kind"] == "text":
            # ED-13: by its id; moved by hand it lets its blocks go
            self._clip_text_time(str(row.get("uid") or ""), start, end)

    def _clip_shift(self, block_id: str, delta: float) -> None:
        """←/→ on a text or effect: the whole block ½ s (`timeline_vm.shift`)."""
        row = self._clip_overlay(block_id)
        if not row:
            return
        _media, overlays, total = self._clip_tl()
        moved = timeline_vm.shift(overlays, block_id, delta, total)  # type: ignore[arg-type]
        new = next(item for item in moved if item["id"] == block_id)
        self._clip_set_overlay_time(block_id, float(new["start"]), float(new["end"]))

    @rx.event
    def nudge_clip_block(self, block_id: str, edge: str, delta: float) -> rx.event.EventSpec | None:
        """←/→ on a focused handle (`clip_block_key`): when a text or effect starts or
        ends, a photo's seconds. No panel has «− ½ s / + ½ s» any more (Deivid
        2026-11-24: the times change by dragging the handles); a video has no
        «Desde/Hasta» (Deivid 2026-11-17: one «Cortar» where the marker is)."""
        if edge not in ("start", "end"):
            return None
        try:
            delta = float(delta)
        except (TypeError, ValueError):
            return None
        if clip_refs_vm.is_ref(block_id):
            # m-25142725: a reference's edge, ½ s
            self._clip_ref_key(block_id, edge, "ArrowLeft" if delta < 0 else "ArrowRight")
            return None
        uid = clip_texts_vm.text_uid(block_id)
        if uid:
            CreativeState.nudge_clip_text.fn(self, uid, edge, delta)
            return None
        if self._clip_photo_place(block_id):
            # ED-14: ←/→ on a photo's end handle; it has no start
            if edge == "end":
                self._clip_photo_nudge(block_id, delta)
            return None
        row = self._clip_overlay(block_id)
        if not row:
            return None
        _media, overlays, _total = self._clip_tl()
        media = self._clip_tl_media()
        _m, nudged = timeline_vm.nudge(media, overlays, block_id, edge, delta)  # type: ignore[arg-type]
        new = next(item for item in nudged if item["id"] == block_id)
        self._clip_set_overlay_time(block_id, float(new["start"]), float(new["end"]))
        return None

    @rx.event
    def clip_block_key(self, block_id: str, edge: str, key: str) -> list[rx.event.EventSpec]:
        """The keyboard on the timeline (§3.7): Escape lets the block go; ←/→ on a video
        or photo moves it one place (D-T6: no buttons), on a text or effect ½ s, and on a
        handle that edge ½ s."""
        self._clip_notice_done()
        if key == "Escape" and edge == "join":
            # m-25114465: Escape in a join's panel closes it, as «Listo» (the script has
            # already put the focus back on its point)
            self.clip_join_open = ""
            return []
        if key == "Escape":
            return self._clip_choose("") if self.clip_edit_block else []
        if clip_refs_vm.is_ref(block_id):
            # m-25142725: a reference — ←/→ ½ s (a handle: that edge), ↑/↓ a row
            self._clip_ref_key(block_id, edge, key)
            return [self._clip_block_url(self.clip_edit_block)] if self.clip_edit_block else []
        if key in ("ArrowUp", "ArrowDown") and not edge:
            # ED-04: ↑/↓ on an effect moves it to the row above or below
            uid = clip_editor_vm.use_uid(block_id)
            use = next((u for u in self._clip_effect_resolved() if u["uid"] == uid), None)
            if uid and use is not None:
                label = clip_editor_vm.effect_label(str(use["effect_id"]))
                here = int(use["lane"])  # type: ignore[call-overload]
                count = self._clip_lane_count()
                alone = sum(1 for u in self._clip_effect_resolved() if u["lane"] == here) == 1
                if key == "ArrowUp" and here == 0:
                    self.clip_edit_notice = clip_editor_vm.lane_top_line(label)
                elif key == "ArrowDown" and here == count - 1 and alone:
                    self.clip_edit_notice = clip_editor_vm.lane_bottom_line(label)
                else:
                    lane = here + (-1 if key == "ArrowUp" else 1)
                    self._clip_move_use(uid, lane, stepped=True)
            return []
        if key not in ("ArrowLeft", "ArrowRight") or not block_id:
            return []
        step = -1 if key == "ArrowLeft" else 1
        if edge in ("start", "end") and self._clip_photo_place(block_id):
            # ED-14: a photo's end handle, ½ s per arrow (a photo has no start handle)
            if edge == "end":
                self._clip_photo_nudge(block_id, step * clip_photos_vm.NUDGE_S)
            return []
        if edge in ("start", "end") and block_id in self._clip_media_ids():
            # ED-03: a handle of the own video's piece, ½ s of the video per arrow
            self._clip_trim_step(block_id, edge, step * timeline_vm.STEP_S)
            return []
        if edge in ("start", "end"):
            spec = CreativeState.nudge_clip_block.fn(
                self, block_id, edge, step * timeline_vm.STEP_S
            )
            return [spec] if spec is not None else []
        ids = self._clip_media_ids()
        if block_id in ids:
            self._clip_move_media(block_id, ids.index(block_id) + step)
        else:
            self._clip_shift(block_id, step * timeline_vm.STEP_S)
        return [self._clip_block_url(self.clip_edit_block)] if self.clip_edit_block else []

    @rx.event
    def drop_clip_block(self, block_id: str, what: str, value: float) -> list[rx.event.EventSpec]:
        """Drag and drop (Deivid, 2026-11-16): a video or photo dropped at a new place
        («move», its index), or a text or effect at a new start («time», seconds)."""
        try:
            number = float(value)
        except (TypeError, ValueError):
            return []
        self._clip_notice_done()
        if what == "place":
            # ED-12: files of the computer dropped there; their upload follows
            # (`handle_clip_timeline_uploads`)
            self._clip_drop_refused = ""
            if clip_editor_vm.timeline_full(self._clip_tl_media()):
                self._clip_drop_at = -1
                self._clip_say(clip_editor_vm.FULL_LINE)
            else:
                self._clip_drop_at = max(int(round(number)), 0)
            return []
        if clip_refs_vm.is_ref(block_id):
            # m-25142725: a reference moved or trimmed like a text or an effect
            self._clip_ref_drop(block_id, what, number)
            return [self._clip_block_url(self.clip_edit_block)] if self.clip_edit_block else []
        if what in ai_block_vm.HANDLE_WHATS and ai_block_vm.is_token(block_id):
            # m-25205615 (D9): the seconds bars of an AI part not created yet
            if self._clip_ai_on():
                self._clip_ai_handle(block_id, what, number)
            return []
        if what in ai_block_vm.HANDLE_WHATS and clip_avatar_vm.is_placeholder(block_id):
            # m-25112921: the two bars of an avatar set its seconds (the screen's only)
            if self._clip_avatar_on():
                self._clip_avatar_handle(block_id, what, number)
            return []
        if what == "move" and block_id in self._clip_media_ids():
            self._clip_move_media(block_id, int(round(number)))
        elif what in ("start", "end") and self._clip_photo_place(block_id):
            # ED-14: a photo's end handle dropped at its new seconds (½ s magnet, 1–5 s)
            if what == "end":
                self._clip_photo_set(block_id, clip_photos_vm.from_drag(number))
            return []
        elif what in ("start", "end") and block_id in self._clip_media_ids():
            # ED-03: a trim handle dragged (finger or mouse) to a second of the video
            self._clip_trim(block_id, what, number)
            return []
        elif what in ("start", "end"):
            # a text's or an effect's handle dragged: that edge, in the final video
            row = self._clip_overlay(block_id)
            if not row:
                return []
            start, end = float(row["start"]), float(row["end"])  # type: ignore[arg-type]
            least = editor_contract.SEGMENT_MIN_SECONDS
            # on the ½ s magnet, as a whole block's drag («time»): the timeline and the
            # preview show the same seconds
            number = timeline_vm.snap(number)
            if what == "start":
                self._clip_set_overlay_time(block_id, min(number, end - least), end)
            else:
                self._clip_set_overlay_time(block_id, start, max(number, start + least))
        elif what == "time" or what.startswith("time@"):
            row = self._clip_overlay(block_id)
            if not row:
                return []
            length = float(row["end"]) - float(row["start"])  # type: ignore[arg-type]
            start = timeline_vm.snap(number)
            lane_text = what.partition("@")[2]
            uid = str(row.get("uid") or "")
            # ED-04: an effect dragged up or down onto another row of «Efectos»
            if uid and lane_text.isdigit() and int(lane_text) != int(row.get("lane") or 0):  # type: ignore[call-overload]
                self._clip_move_use(uid, int(lane_text), start)
            else:
                self._clip_set_overlay_time(block_id, start, start + length)
        else:
            return []
        return [self._clip_block_url(self.clip_edit_block)] if self.clip_edit_block else []

    @rx.event
    def set_clip_block_speed(self, block_id: str, value: str | list[str]) -> None:
        """«Velocidad» of ONE piece of the editor's video (D-T3; Deivid 2026-11-19, «Por
        pedazo»): «Normal» or ×2/×3/×5/×10/×20 — the ones that are on — changes only that
        piece's speed (its stretch stays; the blocks after it close up). One change, one
        one line; an off one only says why."""
        own = self._clip_edit_key()
        if not own or not isinstance(value, str) or clip_editor_vm.piece_of(block_id)[0] != own:
            return
        ids = self._clip_media_ids()
        _key, index = clip_editor_vm.piece_of(block_id)
        pieces = [list(p) for p in self._clip_pieces()]
        if block_id not in ids or not 0 <= index < len(pieces):
            return
        try:
            speed = int(value)
        except ValueError:
            return
        if speed != 1 and speed not in editor_contract.FAST_MOTION_SPEEDS:
            return
        # an off speed (on only for a 3–60 s video, the piece's least, A9) says why
        why = self._clip_speed_reasons(block_id).get(str(speed), "")
        if why:
            self.clip_speed_refused = why
            return
        self.clip_speed_refused = ""
        if abs(pieces[index][2] - speed) < 1e-6:
            return
        before = self._clip_edit_snapshot()
        number = ids.index(block_id) + 1
        if len(pieces) == 1 and self._clip_cut_known():
            # ONE stretch (not cut): ED-10's «Velocidad» — sped up from normal it takes
            # the whole video (its first minute, A9) and back to normal it gets its stretch
            # back; between two speeds only the speed changes
            if pieces[0][2] <= 1.0 + 1e-6:
                whole = editor_contract.whole_video(own, self.clip_source_seconds)
                had_cut = (self.clip_cut_start, self.clip_cut_end) != (whole.start_s, whole.end_s)
                self._clip_fast_before = {"start": self.clip_cut_start, "end": self.clip_cut_end}
                end = clip_editor_vm.whole_end(self.clip_source_seconds)
                self._clip_store_pieces([[0.0, end, float(speed)]])
                self._clip_fit_overlays()  # ED-04: a shorter or longer video: texts and
                self._clip_effects_follow()  # effects inside it, none over another
                self._clip_edit_changed(before)
                self.clip_edit_notice = clip_editor_vm.fast_on_line(
                    speed,
                    had_cut=had_cut,
                    capped=self.clip_source_seconds > clip_editor_vm.SOURCE_MAX_SECONDS + 0.005,
                )
                self.clip_edit_notice = self._clip_with_follow(self.clip_edit_notice)
                return
            if speed == 1:
                # the stretch from before the speed-up — unless the owner trimmed since
                # (`_clip_trim` lets it go): then the last trim stays (review ED-03)
                kept = self._clip_fast_before
                start, end = self.clip_cut_start, self.clip_cut_end
                if kept:
                    start, end = editor_contract.clamp_stretch(
                        kept["start"], kept["end"], self.clip_source_seconds
                    )
                self._clip_store_pieces([[start, end, 1.0]])
                self._clip_fit_overlays()  # ED-04: a shorter or longer video: texts and
                self._clip_effects_follow()  # effects inside it, none over another
                self._clip_fast_before = {}
                self._clip_edit_changed(before)
                self.clip_edit_notice = clip_editor_vm.FAST_OFF_LINE
                self.clip_edit_notice = self._clip_with_follow(self.clip_edit_notice)
                return
        pieces[index][2] = float(speed)
        self._clip_store_pieces(pieces)
        self._clip_fit_overlays()  # ED-04: a shorter or longer video: texts and effects
        self._clip_effects_follow()  # inside it, none over another on a row
        self._clip_edit_changed(before)
        self.clip_edit_notice = clip_editor_vm.speed_changed_line(number, speed)
        self.clip_edit_notice = self._clip_with_follow(self.clip_edit_notice)

    @rx.event
    def clip_block_action(self, label: str) -> list[rx.event.EventSpec]:
        """The chosen block's bar. «Quitar»: a video or a photo leaves the Clip (as its
        ✕ in «Fotos y videos»), the text or an effect leaves the video (the live line
        says which). ED-14: «Girar» of a photo turns that block a quarter clockwise."""
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        block = self.clip_edit_block
        uid = clip_texts_vm.text_uid(block)
        if uid and self._clip_text_has(uid):
            return self._clip_text_action(label, uid)
        if not block or clip_editor_vm.is_flow(block):
            return []
        if label == clip_editor_vm.ROTATE:
            number = self._clip_photo_place(block)
            if number:
                media = self._clip_tl_media()
                file_key = next((str(m["key"]) for m in media if m["id"] == block), "")
                self._clip_notice_done()
                self.clip_photo_turns = clip_photos_vm.with_turn(
                    self.clip_photo_turns, block, file_key
                )
                self.clip_edit_notice = clip_photos_vm.turned_line(
                    number, clip_photos_vm.turn_of(self.clip_photo_turns, block)
                )
            return []
        if label != clip_editor_vm.REMOVE:
            return []
        if ai_block_vm.is_token(block):
            return self._clip_remove_ai_part(block)  # ED-07: a «parte con IA»
        if clip_avatar_vm.is_placeholder(block):
            return self._clip_remove_avatar(block)  # m-25112921: an avatar
        if clip_refs_vm.is_ref(block):
            return self._clip_ref_remove(block)  # m-25142725: a reference
        key, index = clip_editor_vm.piece_of(block)
        track, place = self._clip_track_place(block)
        media = self._clip_tl_media()
        number = next((n for n, m in enumerate(media, start=1) if m["id"] == block), 0)
        kind = next((str(m["kind"]) for m in media if m["id"] == block), "video")
        if (
            len(self.clip_cut_pieces) > 1
            and key == self._clip_edit_key()
            and block in self._clip_media_ids()
        ):
            # after «Cortar»: only that piece leaves; the last one left is the stretch
            before = self._clip_edit_snapshot()
            count = len(self._clip_pieces())
            pieces = [list(p) for n, p in enumerate(self._clip_pieces()) if n != index]
            # the last one left is the stretch again, at its own speed
            self._clip_store_pieces(pieces)
            self._clip_fit_overlays()  # a shorter video: what went past its end comes in
            gone = self._clip_effects_follow(clip_editor_vm.removed_mapping(key, count, index))
            self._clip_edit_changed(before)
            self.clip_edit_notice = self._clip_with_follow(
                self._clip_with_gone(clip_editor_vm.removed_line("video", number), gone)
            )
            return self._clip_removed(track, place)
        if block in self._clip_media_ids():
            # ED-03: the blocks after it close up (the track has no gaps) and the line
            # says which one left
            if any(item["key"] == block for item in self.clip_videos):
                CreativeState.remove_clip_video.fn(self, block)
            else:
                CreativeState.remove_clip_image.fn(self, block)
            self._clip_fit_overlays()  # a shorter video: what went past its end comes in
            gone = self._clip_effects_follow()
            self.clip_edit_notice = self._clip_with_follow(
                self._clip_with_gone(clip_editor_vm.removed_line(kind, number), gone)
            )
            return self._clip_removed(track, place)
        row = self._clip_overlay(block)
        if not row:
            return []
        before = self._clip_edit_snapshot()
        # ED-04: only that block of the effect leaves (its other uses stay)
        effect_id = str(row["effect_id"])
        self.clip_effect_uses = [
            u for u in self._clip_effect_resolved() if u["uid"] != str(row.get("uid"))
        ]
        self.clip_effect_error = ""
        self._clip_edit_changed(before)
        self.clip_edit_notice = clip_editor_vm.effect_removed_line(effect_id)
        return self._clip_removed(track, place)

    def _clip_text_action(self, label: str, uid: str) -> list[rx.event.EventSpec]:
        """ED-13: a text's bar — «Editar texto» puts the focus in its field;
        «Quitar» takes it off the video (its block and the live line say so)."""
        if label == clip_editor_vm.TEXT_EDIT:
            return [rx.call_script(clip_texts_vm.focus_field_script())]
        if label != clip_editor_vm.REMOVE:
            return []
        track, place = self._clip_track_place(self.clip_edit_block)
        before = self._clip_edit_snapshot()
        self._clip_text_before = {}
        self.clip_text_uses = clip_texts_vm.remove_text(self.clip_text_uses, uid)
        self._clip_edit_changed(before)
        self.clip_edit_notice = clip_texts_vm.TEXT_REMOVED_LINE
        return self._clip_removed(track or timeline_vm.TRACK_TEXT, max(place, 0))

    # -- ED-03 m-25026623: the trim handles of the own video's pieces ----------------------

    def _clip_trim_stop(
        self,
        edge: str,
        wanted: float,
        bounds: tuple[float, float],
        piece: tuple[float, float],
        speed: float,
    ) -> str:
        """Why a handle stopped short of where it was taken ("" = it did not): the piece
        would be too short (`too_short_text`), or take over A9's minute of the video
        (`SOURCE_TOO_LONG`). The video's own start and end need no words: the handle
        simply goes no further (its `aria-valuemin`/`-max`)."""
        low, high = bounds
        _start, _end = piece
        if edge == "start":
            if wanted > high + 0.005:
                return clip_editor_vm.too_short_text(speed)
            if wanted < low - 0.005 and low > 0.005:
                return clip_editor_vm.SOURCE_TOO_LONG
            return ""
        if wanted < low - 0.005:
            return clip_editor_vm.too_short_text(speed)
        if wanted > high + 0.005 and high < self.clip_source_seconds - 0.005:
            return clip_editor_vm.SOURCE_TOO_LONG
        return ""

    def _clip_fit_overlays(self) -> list[str]:
        """§3.5: once the video is shorter, a text or an effect that went past its new end
        is cut to it (kept so: lengthening the video again does not bring its old end back)
        and never left under 1 s. Their names, for the live line («el texto», «Vapor»)."""
        _media, _overlays, total = self._clip_tl()
        least = editor_contract.SEGMENT_MIN_SECONDS
        # the latest start on the ½ s magnet (rounded down: never under 1 s), as the
        # timeline places texts and effects
        step = timeline_vm.STEP_S
        latest = max(math.floor((total - least) / step + 1e-6) * step, 0.0)
        names: list[str] = []
        # ED-13: a text with its own seconds past the new end ends with the video now
        # (one stuck to its blocks follows them by itself)
        texts: list[dict[str, Any]] = []
        moved = False
        for text in self.clip_text_uses:
            fitted = dict(text)
            if not text.get("blocks"):
                start, end = float(text.get("start") or 0.0), float(text.get("end", -1.0))
                if end >= 0 and end > total + 0.005:
                    fitted["end"] = clip_texts_vm.OPEN_END
                if start > latest + 0.005:
                    fitted["start"] = latest
            moved = moved or (fitted != text and bool(str(text.get("text") or "").strip()))
            texts.append(fitted)
        if texts != self.clip_text_uses:
            self.clip_text_uses = texts
        if moved:
            names.append("el texto")
        # ED-04: a use with its own seconds past the new end is cut to it (one stuck to
        # its blocks follows them by itself); `_clip_effects_follow`, which every change
        # of «Fotos y videos» runs after this, then keeps a row free of overlaps
        uses: list[dict[str, Any]] = []
        for use in self.clip_effect_uses:
            start, end = float(use.get("start") or 0.0), float(use.get("end") or 0.0)
            if use.get("blocks") or (end <= total + 0.005 and start <= latest + 0.005):
                uses.append(use)
                continue
            uses.append({**use, "start": min(start, latest), "end": min(end, total)})
            effect = editor_contract.effect_of(str(use.get("effect_id")))
            names.append(effect.label if effect is not None else str(use.get("effect_id")))
        if uses != self.clip_effect_uses:
            self.clip_effect_uses = uses
        return names

    def _clip_trim(self, block_id: str, edge: str, value: float) -> bool:
        """ED-03: a handle of a piece of the own video taken to `value` (a second of the
        video, the handle's own unit): the piece is trimmed or lengthened inside its video
        (`trim_bounds`), the blocks after it close up (the track has no gaps), a text or an
        effect past the new end is cut to it, and the live line says so.
        Whether anything changed."""
        own = self._clip_edit_key()
        if edge not in ("start", "end") or not own or not self._clip_can_cut():
            return False
        key, index = clip_editor_vm.piece_of(block_id)
        ids = self._clip_media_ids()
        pieces = [list(p) for p in self._clip_pieces()]
        if key != own or block_id not in ids or not 0 <= index < len(pieces):
            return False
        try:
            wanted = float(value)
        except (TypeError, ValueError):
            return False
        start, end, speed = (float(x) for x in pieces[index][:3])
        bounds = clip_editor_vm.trim_bounds(
            edge=edge, start=start, end=end, length=self.clip_source_seconds, speed=speed
        )
        new = clip_editor_vm.trim_value(wanted, bounds)
        self.clip_cut_error = self._clip_trim_stop(edge, wanted, bounds, (start, end), speed)
        if abs(new - (start if edge == "start" else end)) < 0.005:
            return False
        before = self._clip_edit_snapshot()
        pieces[index] = [new, end, speed] if edge == "start" else [start, new, speed]
        self._clip_store_pieces(pieces)
        fitted = self._clip_fit_overlays()
        self._clip_effects_follow()  # ED-04: nothing overlaps on a row afterwards
        self.clip_trim_hint_seen = True  # it was understood: the hint goes
        self.clip_speed_refused = ""
        # the last trim wins: back to normal speed keeps it, never the stretch from
        # before the speed-up
        self._clip_fast_before = {}
        self._clip_edit_changed(before)
        longer = pieces[index][1] - pieces[index][0] > end - start
        line = clip_editor_vm.trim_line(ids.index(block_id) + 1, longer=longer)
        extra = clip_editor_vm.fitted_line(fitted)
        self.clip_edit_notice = f"{line} {extra}" if extra else line
        self.clip_edit_notice = self._clip_with_follow(self.clip_edit_notice)
        return True

    # -- ED-14 m-25029109: a photo's seconds and turn ------------------------------------------

    def _clip_photo_place(self, block_id: str) -> int:
        """The place (1-based, counting every block) of photo block `block_id` on the
        timeline; 0 = not a photo there."""
        if not block_id:
            return 0
        return clip_photos_vm.photo_place(self._clip_tl_media(), block_id)

    def _clip_photo_fields(
        self, item: dict[str, object], full: bool, media: list[dict[str, object]]
    ) -> dict[str, str]:
        """A photo row's end handle and its panel's buttons (`photo_row_fields`); at 5 s
        with the timeline full, the line suggests another photo only if one can still
        be lengthened (`other_room`, Deivid 2026-11-24)."""
        seconds = float(item.get("dur") or clip_photos_vm.DEFAULT_SECONDS)  # type: ignore[arg-type]
        room = clip_photos_vm.other_room(media, clip_photos_vm.block_key(item))
        return clip_photos_vm.photo_row_fields(seconds, full=full, room=room)

    def _clip_photo_seconds_now(self, block_id: str) -> float:
        media = self._clip_tl_media()
        item = next((m for m in media if m["id"] == block_id), None)
        if item is None:
            return clip_photos_vm.DEFAULT_SECONDS
        return float(item.get("dur") or clip_photos_vm.DEFAULT_SECONDS)  # type: ignore[arg-type]

    def _clip_photo_set(self, block_id: str, seconds: float) -> bool:
        """Photo block `block_id` shows `seconds` (normalized: ½ s magnet, 1–5 s): the
        blocks after it move (no gaps), a text or an effect past a shorter video's end is
        cut to it, effects stuck to blocks follow, and the live line says so. Whether
        anything changed."""
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        number = self._clip_photo_place(block_id)
        if not number:
            return False
        now = self._clip_photo_seconds_now(block_id)
        new = clip_photos_vm.normalize(seconds)
        if abs(new - now) < 0.005:
            return False
        self._clip_notice_done()
        self.clip_photo_seconds = clip_photos_vm.with_seconds(
            self.clip_photo_seconds, block_id, new
        )
        fitted = self._clip_fit_overlays()
        self._clip_effects_follow()
        line = clip_photos_vm.changed_line(number, new)
        extra = clip_editor_vm.fitted_line(fitted)
        self.clip_edit_notice = f"{line} {extra}" if extra else line
        self._clip_ref_own = True
        self._clip_refs_sync()  # m-25142725: the AI parts after it moved
        return True

    def _clip_photo_nudge(self, block_id: str, delta: float) -> None:
        """←/→ on a photo's focused end handle: ½ s; at 1 s or 5 s nothing moves. The
        reason is shown ONCE, under the panel's «Se ve N s» (`row["limit"]`, the handle's
        `aria-describedby`): the live line does not repeat it (ED-14 UX review)."""
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        media = self._clip_tl_media()
        now = self._clip_photo_seconds_now(block_id)
        new, why = clip_photos_vm.nudge(
            now,
            delta,
            full=clip_editor_vm.timeline_full(media),
            room=clip_photos_vm.other_room(media, block_id),
        )
        if why:
            return
        self._clip_photo_set(block_id, new)

    def _clip_trim_step(self, block_id: str, edge: str, delta: float) -> None:
        """←/→ on a trim handle: that edge ½ s of the video, on the ½ s grid."""
        _key, index = clip_editor_vm.piece_of(block_id)
        pieces = self._clip_pieces()
        if not 0 <= index < len(pieces):
            return
        now = float(pieces[index][0] if edge == "start" else pieces[index][1])
        moved = timeline_vm.snap(now + delta)
        if abs(moved - now) < 0.005:
            moved = now + delta
        self._clip_trim(block_id, edge, moved)

    @rx.var
    def clip_trim_hint(self) -> str:
        """«Arrastra los bordes para recortar.» while a video with trim handles is chosen,
        until the owner trims for the first time; ED-04 (UX review): «Arrástralo arriba o
        abajo para pasarlo a otra pista.» while an effect is chosen, until it first changes
        row ("" = nothing to say)."""
        if not self.clip_edit_block:
            return ""
        row = timeline_vm.find_block(self._clip_tl_rows(), self.clip_edit_block)
        if row.get("kind") == "effect":
            return "" if self.clip_lane_hint_seen else clip_editor_vm.LANE_HINT
        if self.clip_trim_hint_seen:
            return ""
        if row.get("kind") == "video" and row.get("handles") == "1":
            return clip_editor_vm.TRIM_HINT
        return ""

    @rx.var
    def clip_source_too_long_line(self) -> str:
        """A9 (m-25042483) in the video's panel, before «Crear»: the piece chosen — or the
        one under the marker, the one «Cortar» would split — takes over a minute of its
        video. «Cortar» is the way out, so it stays on ("" = nothing to say)."""
        block = self.clip_edit_block
        own = self._clip_edit_key()
        if not block or not own or clip_editor_vm.piece_of(block)[0] != own:
            return ""
        media = self._clip_tl_media()
        for target in (clip_editor_vm.block_at(media, own, self.clip_edit_playhead), block):
            item = next((m for m in media if m["id"] == target), None)
            if item is not None and clip_editor_vm.source_too_long(
                float(item.get("src_start") or 0.0),  # type: ignore[arg-type]
                float(item.get("src_end") or 0.0),  # type: ignore[arg-type]
            ):
                return clip_editor_vm.SOURCE_TOO_LONG
        return ""

    def _clip_cut_plan(self) -> tuple[int, float, str]:
        """«Cortar» with a piece of the own video chosen: `(piece index, source second,
        "")`, or `(-1, 0.0, why not)` ("" as the reason = not a block «Cortar» is for).
        It cuts the piece UNDER THE MARKER, not only the chosen one (Deivid 2026-11-17:
        «porque el cortar se desactiva cuando corto una vez?»): after a cut the marker
        rests on the line between the two halves, and moving it into any piece of the
        same video makes «Cortar» work there."""
        block = self.clip_edit_block
        own = self._clip_edit_key()
        if not block or not own or clip_editor_vm.piece_of(block)[0] != own:
            return -1, 0.0, ""
        if not self._clip_can_cut():
            return -1, 0.0, ""
        media = self._clip_tl_media()
        # ED-03: the recipe takes 8 stretches in all — photos and other videos count
        if len(media) >= editor_contract.SEGMENTS_MAX:
            return -1, 0.0, clip_editor_vm.CUT_FULL
        target = clip_editor_vm.block_at(media, own, self.clip_edit_playhead) or block
        point, why = clip_editor_vm.split_check(media, target, self.clip_edit_playhead)
        return (-1, 0.0, why) if why else (clip_editor_vm.piece_of(target)[1], point, "")

    @rx.var
    def clip_cut_here_reason(self) -> str:
        """Why «Cortar» is off right now, in a few words ("" = it cuts)."""
        index, _point, why = self._clip_cut_plan()
        return "" if index >= 0 else (why or clip_editor_vm.CUT_NOT_HERE)

    @rx.event
    def cut_clip_video(self) -> list[rx.event.EventSpec]:
        """«Cortar» (Deivid 2026-11-17): the piece of the own video under the marker
        splits in two there — the stretch before it and the one after, each its own
        block (and its own `SourceSegment`), at the video's speed. Its line says which one."""
        index, point, _why = self._clip_cut_plan()
        if index < 0:
            return []
        before = self._clip_edit_snapshot()
        ids = self._clip_media_ids()
        cut_id = clip_editor_vm.piece_id(self._clip_edit_key(), index)
        number = ids.index(cut_id) + 1 if cut_id in ids else 0
        pieces = [list(p) for p in self._clip_pieces()]
        count = len(pieces)
        start, end, speed = pieces[index]
        # both halves keep the piece's speed (ED-03, «Por pedazo»)
        pieces[index : index + 1] = [[start, point, speed], [point, end, speed]]
        self._clip_store_pieces(pieces)
        # ED-04: an effect stuck to the piece goes on both halves
        self._clip_effects_follow(clip_editor_vm.cut_mapping(self._clip_edit_key(), count, index))
        self._clip_edit_changed(before)
        if self.clip_edit_notice and number:
            self.clip_edit_notice = clip_editor_vm.cut_line(number)
            self.clip_edit_notice = self._clip_with_follow(self.clip_edit_notice)
        # the marker rests on the line between the halves: the piece that starts there
        # is chosen, so «Cortar» is ready again as soon as the marker moves into it
        return self._clip_choose(clip_editor_vm.piece_id(self._clip_edit_key(), index + 1))

    @rx.event
    def add_clip_effect(self, effect_id: str) -> list[rx.event.EventSpec]:
        """«+ Efecto» → one of the list (ED-04 m-25026627): it goes on the parts marked in
        «¿En qué partes va?» — one effect per group of parts side by side, stuck to them —
        on the first row where nothing else is at that time (a new row when none). The
        first one put is chosen (its title, Empieza/Termina and «Listo» show). Out of the
        side panel (no parts marked yet) it goes on the whole video."""
        media = self._clip_tl_media()
        ids = [str(item["id"]) for item in media]
        flow = clip_editor_vm.flow_of(self.clip_edit_block) == clip_editor_vm.FLOW_EFFECT
        parts = [b for b in self.clip_effect_parts if b in ids] if flow else ids
        block = self._clip_put_effect(effect_id, parts)
        if not block:
            return []
        # m-25114465: the timeline scrolls to it (it may sit on a row out of view)
        return [
            *self._clip_choose(block),
            rx.call_script(clip_editor_vm.reveal_new_script(block)),
        ]

    # -- ED-04 m-25026627: the effects as blocks -------------------------------------------

    def _clip_migrate_layers(self) -> None:
        """A session saved before ED-04 keeps its layer effects as ids in
        `clip_effect_ids` (and their seconds in `clip_effect_times`): each becomes a use —
        its seconds, else the whole video stuck to every block — so it is never on the
        video twice. «Cámara rápida» stays a flag in `clip_effect_ids`."""
        layers = [
            e
            for e in self.clip_effect_ids
            if (effect := editor_contract.effect_of(e)) is not None and effect.preview_asset
        ]
        if not layers and not self.clip_effect_times:
            return
        media = self._clip_tl_media()
        ids = [str(item["id"]) for item in media]
        total = clip_editor_vm.media_total(media)
        uses = [dict(u) for u in self.clip_effect_uses]
        lanes = max(self._clip_lane_count(), 1)
        for effect_id in layers:
            if any(u.get("effect_id") == effect_id for u in uses):
                continue
            span = list(self.clip_effect_times.get(effect_id) or [])
            start, end = (float(span[0]), float(span[1])) if len(span) == 2 else (0.0, total)
            lane = clip_editor_vm.pick_lane(uses, (start, end), lanes=lanes)
            lanes = max(lanes, lane + 1)
            uses.append(
                {
                    "uid": clip_editor_vm.new_effect_uid(uses),
                    "effect_id": effect_id,
                    "start": start,
                    "end": end,
                    "lane": lane,
                    "blocks": [] if len(span) == 2 else ids,
                }
            )
        self.clip_effect_uses = uses
        self.clip_effect_ids = [e for e in self.clip_effect_ids if e not in layers]
        self.clip_effect_times = {}

    def _clip_effects_follow(self, mapping: dict[str, list[str]] | None = None) -> list[str]:
        """After «Fotos y videos» changed: the own video's pieces renamed (`mapping`), the
        uses follow their blocks (`follow_media`: split per group, gone with their blocks).
        The names of the effects that went (for the live line). ED-13: the texts follow
        too, with the same `mapping` (`_clip_texts_follow`), and the written ones
        that went are named first."""
        texts_gone = self._clip_texts_follow(mapping)
        uses = [dict(u) for u in self.clip_effect_uses]
        if mapping:
            uses = clip_editor_vm.remap_effect_blocks(uses, mapping)
        media = self._clip_tl_media()
        followed = clip_editor_vm.follow_media(uses, media)
        # never two on one row at once (Deivid 2026-11-20): an effect that moved with its
        # blocks onto another of its row goes to the first row where it fits; one with
        # its own seconds that the shorter video squeezed onto a neighbour takes the free
        # room of its row, or another row (`settle_lanes`)
        followed, _lanes = clip_editor_vm.settle_lanes(
            followed,
            lanes=self._clip_lane_count(),
            total=clip_editor_vm.media_total(media),
        )
        followed = clip_editor_vm.compact_lanes(followed)
        kept = {str(u.get("uid")) for u in followed}
        gone = [
            clip_editor_vm.effect_label(str(u.get("effect_id")))
            for u in uses
            if str(u.get("uid")) not in kept
        ]
        if followed != self.clip_effect_uses:
            self.clip_effect_uses = followed
        return [*texts_gone, *gone]

    @staticmethod
    def _clip_with_gone(line: str, gone: list[str]) -> str:
        extra = clip_editor_vm.effects_gone_line(gone)
        return f"{line} {extra}" if extra else line

    def _clip_effect_room(
        self, others: list[dict[str, object]], effect_id: str, groups: int
    ) -> str:
        """Why `groups` more uses of `effect_id` do not fit ("" = they do): 8 effects in
        all, and the library's `max_per_part` of each."""
        room = clip_editor_vm.EFFECTS_MAX - len(others)
        if room <= 0:
            return clip_editor_vm.EFFECTS_FULL
        if groups > room:
            return clip_editor_vm.effects_room_line(groups, room)
        most = clip_editor_vm.effect_max_uses(effect_id)
        if sum(1 for u in others if u.get("effect_id") == effect_id) + groups > most:
            return clip_editor_vm.effect_repeat_full_line(
                clip_editor_vm.effect_label(effect_id), most
            )
        return ""

    def _clip_place_groups(
        self,
        others: list[dict[str, object]],
        effect_id: str,
        groups: list[list[str]],
        media: list[dict[str, object]],
        *,
        uid: str = "",
        prefer: int = 0,
    ) -> list[dict[str, Any]] | None:
        """The uses of `effect_id` on `groups` (the first keeps `uid`), each on a row
        where nothing else is at that time — `prefer` first, else a new row — or None
        when the effect is already on at that time (`clip_effect_error` says so)."""
        spans = clip_editor_vm.block_spans(media)
        lanes = self._clip_lane_count()
        new: list[dict[str, Any]] = []
        for n, group in enumerate(groups):
            span = clip_editor_vm.group_span(spans, group)
            if clip_editor_vm.same_effect_clash([*others, *new], effect_id, span):
                self.clip_effect_error = clip_editor_vm.effect_same_time_line(
                    clip_editor_vm.effect_label(effect_id)
                )
                return None
            lane = clip_editor_vm.pick_lane([*others, *new], span, lanes=lanes, prefer=prefer)
            lanes = max(lanes, lane + 1)
            new_uid = (
                uid
                if n == 0 and uid
                else clip_editor_vm.new_effect_uid([*others, *new, *self.clip_effect_uses])
            )
            new.append(
                {
                    "uid": new_uid,
                    "effect_id": effect_id,
                    "start": span[0],
                    "end": span[1],
                    "lane": lane,
                    "blocks": list(group),
                }
            )
        return new

    def _clip_put_effect(self, effect_id: str, parts: list[str]) -> str:
        """ED-04: `effect_id` put on `parts` (one use per group side by side). The block
        of the first one put, or "" with why not in `clip_effect_error`."""
        effect = editor_contract.effect_of(effect_id)
        if (
            effect is None
            or not effect.preview_asset
            or not editor_contract.effect_available(effect, _ASSETS_ROOT)
        ):
            return ""
        media = self._clip_tl_media()
        groups = clip_editor_vm.part_groups(media, parts)
        if not groups:
            self.clip_effect_error = (
                clip_editor_vm.PARTS_NONE if media else clip_editor_vm.NEEDS_MEDIA
            )
            return ""
        uses = self._clip_effect_resolved(media)
        why = self._clip_effect_room(uses, effect_id, len(groups))
        if why:
            self.clip_effect_error = why
            return ""
        # Deivid 2026-11-20 (round 6): no «¿En qué pista va?» — the first row where it
        # fits, else a new one; it changes row by dragging (↑/↓ with the keyboard)
        new = self._clip_place_groups(uses, effect_id, groups, media)
        if not new:
            return ""
        self.clip_effect_uses = [*uses, *new]
        self.clip_effect_error = ""
        self.clip_edit_notice = clip_editor_vm.effect_put_line(effect.label, len(new))
        return clip_editor_vm.effect_block_id(str(new[0]["uid"]))

    def _clip_set_use_time(self, uid: str, start: float, end: float, total: float) -> None:
        """A use dragged, its handle moved or ±½ s: it gets its own seconds (no longer
        stuck to its blocks), never over another effect on its row nor over another use of
        the same effect (Deivid 2026-11-20: «que nunca se solape encima del otro») — a
        handle stops at its edge; a whole block dropped where another is takes only the
        free room there (`fit_in_gap`), and under 1 s of room it goes back, saying why."""
        uses = self._clip_effect_resolved()
        use = next((u for u in uses if u["uid"] == uid), None)
        if use is None:
            return
        effect_id = str(use["effect_id"])
        old = (float(use["start"]), float(use["end"]))  # type: ignore[arg-type]
        least = editor_contract.SEGMENT_MIN_SECONDS
        obstacles = clip_editor_vm.effect_obstacles(
            uses,
            uid=uid,
            effect_id=effect_id,
            lane=int(use["lane"]),  # type: ignore[call-overload]
        )
        moved_start, moved_end = abs(start - old[0]) > 0.005, abs(end - old[1]) > 0.005
        trimmed = False
        if moved_start and moved_end:
            length = old[1] - old[0]
            begin = min(max(start, 0.0), max(total - length, 0.0))
            fit = clip_editor_vm.fit_in_gap((begin, begin + length), obstacles, total, least)
            if fit is None:
                self.clip_effect_error = self.clip_edit_notice = clip_editor_vm.EFFECT_NO_ROOM_LINE
                return
            trimmed = fit[1] - fit[0] < length - 0.005
            start, end = fit
        elif moved_start:
            start = min(clip_editor_vm.clamp_edge("start", start, old, obstacles), end - least)
        elif moved_end:
            end = max(clip_editor_vm.clamp_edge("end", end, old, obstacles), start + least)
        else:
            return
        start, end = round(max(start, 0.0), 2), round(min(end, total), 2)
        if end - start < least - 1e-6 or (
            abs(start - old[0]) < 0.005 and abs(end - old[1]) < 0.005
        ):
            return
        self.clip_effect_uses = [
            {**u, "start": start, "end": end, "blocks": []} if u["uid"] == uid else u for u in uses
        ]
        self.clip_effect_error = ""
        line = clip_editor_vm.effect_time_line(effect_id)
        self.clip_edit_notice = f"{line} {clip_editor_vm.EFFECT_TRIMMED_TAIL}" if trimmed else line

    def _clip_effect_marked(self, media: list[dict[str, object]]) -> list[str]:
        """«¿En qué partes va?»'s marks in «+ Efecto» (round 6: a chosen effect's panel
        no longer asks — it stays stuck to its blocks)."""
        ids = [str(item["id"]) for item in media]
        if clip_editor_vm.flow_of(self.clip_edit_block) == clip_editor_vm.FLOW_EFFECT:
            return [b for b in self.clip_effect_parts if b in ids]
        return []

    @rx.var
    def clip_effect_part_rows(self) -> list[dict[str, str]]:
        """«¿En qué partes va?» of «+ Efecto»: the «Fotos y videos» blocks as boxes —
        «Video 1» and when it plays —, marked as they are for the next effect."""
        media = self._clip_tl_media()
        marked = set(self._clip_effect_marked(media))
        spans = clip_editor_vm.block_spans(media)
        rows: list[dict[str, str]] = []
        for row in timeline_vm.media_blocks(media):  # type: ignore[arg-type]
            start, end = spans.get(row["id"], (0.0, 0.0))
            # m-25129389: to the tenth — a 4,7 s video ends at 0:04,7, never «0:04,5»
            time = f"de {timeline_vm.clock_tenth(start)} a {timeline_vm.clock_tenth(end)}"
            rows.append(
                {
                    "id": row["id"],
                    "label": row["label"],
                    "time": time,
                    "name": f"{row['label']}, {time}",
                    "on": "1" if row["id"] in marked else "",
                }
            )
        return rows

    @rx.var
    def clip_effect_add_reason(self) -> str:
        """Why «+ Efecto» puts nothing now ("" = it does): nothing to put it on, 8
        effects already (the ticket's words), or no part marked."""
        media = self._clip_tl_media()
        if not media:
            return clip_editor_vm.NEEDS_MEDIA
        if len(self._clip_effect_resolved(media)) >= clip_editor_vm.EFFECTS_MAX:
            return clip_editor_vm.EFFECTS_FULL
        if not self._clip_effect_marked(media):
            return clip_editor_vm.PARTS_NONE
        return ""

    def _clip_lane_title(self, lane: int, count: int | None = None) -> str:
        """A row as the timeline names it: «Efectos», «Efectos 2»."""
        rows = self._clip_lane_count() if count is None else count
        return clip_editor_vm.lane_name(lane + 1, max(rows, lane + 1))

    def _clip_move_use(
        self, uid: str, lane: int, start: float | None = None, *, stepped: bool = False
    ) -> bool:
        """ED-04: use `uid` onto row `lane` — dragged up or down (`start`: where it was
        dropped in time too) or ↑/↓ on its block; `lane` one past the last row is a
        new row (dragged under the last one). There it takes only the free room of that
        row (Deivid 2026-11-20: «que se acorte al tamaño que sobre en la pista»): trimmed,
        it gets its own seconds; under 1 s of room it stays and the line says why. The row
        it leaves disappears when empty. Whether it moved."""
        uses = self._clip_effect_resolved()
        use = next((u for u in uses if u["uid"] == uid), None)
        count = self._clip_lane_count()
        if use is None or not 0 <= lane <= count:
            return False
        alone = sum(1 for u in uses if int(u["lane"]) == int(use["lane"])) == 1  # type: ignore[call-overload]
        if lane == count and alone:
            return False  # a new row under it would be the same row again
        old = (float(use["start"]), float(use["end"]))  # type: ignore[arg-type]
        length = old[1] - old[0]
        total = clip_editor_vm.media_total(self._clip_tl_media())
        begin = old[0] if start is None else round(min(max(float(start), 0.0), total - length), 2)
        timed = abs(begin - old[0]) > 0.005
        span = (begin, round(begin + length, 2))
        if lane == int(use["lane"]) and not timed:  # type: ignore[call-overload]
            return False
        if lane == int(use["lane"]):  # type: ignore[call-overload]
            self._clip_set_use_time(uid, span[0], span[1], total)
            return True
        obstacles = clip_editor_vm.effect_obstacles(
            uses, uid=uid, effect_id=str(use["effect_id"]), lane=lane
        )
        fit = clip_editor_vm.fit_in_gap(span, obstacles, total, editor_contract.SEGMENT_MIN_SECONDS)
        if fit is None:
            why = clip_editor_vm.lane_busy_line(self._clip_lane_title(lane, max(count, lane + 1)))
            self.clip_effect_error = self.clip_edit_notice = why
            return False
        trimmed = fit[1] - fit[0] < length - 0.005
        moved: dict[str, Any] = {**use, "lane": lane}
        if timed or trimmed:
            moved.update(start=fit[0], end=fit[1], blocks=[])
        new = clip_editor_vm.compact_lanes([moved if u["uid"] == uid else u for u in uses])
        self.clip_effect_uses = new
        self.clip_effect_error = ""
        landed = next(int(u["lane"]) for u in new if u["uid"] == uid)  # type: ignore[call-overload]
        label = clip_editor_vm.effect_label(str(use["effect_id"]))
        rows = max(int(u["lane"]) for u in new) + 1  # type: ignore[call-overload]
        line = (
            clip_editor_vm.lane_stepped_line(label, up=lane < int(use["lane"]))  # type: ignore[call-overload]
            if stepped
            else clip_editor_vm.lane_moved_line(label, self._clip_lane_title(landed, rows))
        )
        self.clip_edit_notice = f"{line} {clip_editor_vm.EFFECT_TRIMMED_TAIL}" if trimmed else line
        self.clip_lane_hint_seen = True  # it was understood: the hint goes
        return True

    @rx.event
    def toggle_clip_effect_part(self, block_id: str) -> None:
        """A box of «¿En qué partes va?» in «+ Efecto»: the parts the next effect goes on
        — each group of parts side by side is one effect, stuck to its blocks (Deivid
        2026-11-17)."""
        media = self._clip_tl_media()
        ids = [str(item["id"]) for item in media]
        if block_id not in ids:
            return
        if clip_editor_vm.flow_of(self.clip_edit_block) != clip_editor_vm.FLOW_EFFECT:
            return
        parts = [b for b in self.clip_effect_parts if b in ids]
        parts = [b for b in parts if b != block_id] if block_id in parts else [*parts, block_id]
        self.clip_effect_parts = [b for b in ids if b in parts]
        self.clip_effect_error = ""

    @rx.event
    def set_clip_effect_filter(self, value: str | list[str]) -> None:
        """«+ Efecto»'s filter: «Todos» or a category (Deivid 2026-11-16)."""
        chosen = value[0] if isinstance(value, list) and value else value
        if isinstance(chosen, str) and chosen in [row["value"] for row in self.clip_effect_filters]:
            self.clip_effect_filter = chosen

    @rx.event
    async def load_clip_effect_rubro(self) -> None:
        """The business's rubro (Brand Kit `connect.sector` / `rubro_text`), read once,
        server-side with the session's own business: «+ Efecto» lists its effects first
        (Deivid 2026-11-16). Whatever fails, the list still shows every effect."""
        if self.clip_effect_category_read:
            return
        self.clip_effect_category_read = True
        try:
            tenant_id = await self._clip_preview_tenant()
            if tenant_id is None:
                return
            brand_id = (
                UUID(self._brand_id)
                if self._brand_id
                else await asyncio.to_thread(default_brand_id, tenant_id)
            )
            if brand_id is None:
                return
            sector, rubro = await asyncio.to_thread(business_kind, tenant_id, brand_id)
        except Exception as exc:  # noqa: BLE001 — a filter is not worth failing the panel
            logger.warning("business rubro not read: %s", type(exc).__name__)
            return
        self.clip_effect_category = clip_editor_vm.business_category(sector=sector, rubro=rubro)

    def _sync_clip_frames(self) -> None:
        """The frames follow the strip's order (§ requests 2026-10-14/19: «según el
        orden sea el clip inicial/final», videos included): the first file opens the
        clip, the last — when there are two or more — closes it. A video as a frame
        lends its first frame to open the clip and its last one to close it
        (`MediaProducer._clip_frame`). ED-12: files that just went in take the place
        «Arma tu video» aimed at (`_clip_insert_at`) before the frames are read — once
        what passes the timeline's 8 blocks was left out (`_clip_cap_trim`), which the
        live line then says."""
        shown = self.clip_edit_notice
        left_out = self._clip_cap_trim()
        self._clip_place_fresh()
        if left_out:  # ED-12 review: only what THIS sync left out is said
            self._clip_say(self._clip_cap_note(), before=shown)
        strip = self._clip_strip()
        keys = [item["key"] for item in strip]
        self.clip_sequence = self._clip_keep_ai_order(keys)  # ED-07
        # the images and the videos keep the strip's order too: the references between
        # the frames reach the model in the order the operator gave them
        for name in ("clip_images", "clip_videos"):
            items = getattr(self, name)
            ordered = sorted(items, key=lambda item: keys.index(item["key"]))
            if [i["key"] for i in ordered] != [i["key"] for i in items]:
                setattr(self, name, ordered)
        # A replica keeps the original video's frames. Product images are appearance
        # references, never a replacement opening/closing shot from the catalog.
        editing = any(item.get("source") == "reel" for item in self.clip_videos)
        # Pinterest is inspiration, never implicitly copied as an opening/closing frame.
        frames = [] if editing else [item for item in strip if item.get("source") != "pinterest"]
        first = frames[0] if frames else None
        last = frames[-1] if len(frames) > 1 else None
        self._set_clip_frame("first", *((first["key"], first["name"]) if first else ("", "")))
        self._set_clip_frame("last", *((last["key"], last["name"]) if last else ("", "")))
        self._clip_prune_photos()
        self._clip_prune_joins()
        # m-25142725 (third review): every path that changes «Fotos y videos» passes here
        # — a Galería pick, the strip reordered, a product seeded or dropped, Pinterest —:
        # the references follow their AI parts once, whatever moved them
        self._clip_refs_sync()

    def _clip_prune_joins(self) -> None:
        """m-25114465 review: every way a block leaves or moves (its ✕, «Quitar», the
        strip reordered…) goes through `_sync_clip_frames` — a join whose block is gone or
        now first is forgotten, and the open join's panel closes with its block."""
        if not self.clip_block_joins and not self.clip_join_open:
            return
        media = self._clip_tl_media()
        kept = clip_joins_vm.clean_joins(self.clip_block_joins, media)
        if kept != self.clip_block_joins:
            self._clip_keep_joins(kept)
        after_first = set(clip_joins_vm.segment_ids(media)[1:])
        if self.clip_join_open and self.clip_join_open not in after_first:
            self.clip_join_open = ""

    def _clip_prune_photos(self) -> None:
        """ED-14: a photo that left the Clip (its ✕, «Quitar», unmarked in the Galería,
        another product…) forgets its seconds and turn — chosen again, it comes in at 2 s
        and upright. Every way a photo leaves goes through `_sync_clip_frames`."""
        if not self.clip_photo_seconds and not self.clip_photo_turns:
            return
        media = self._clip_tl_media()
        seconds = clip_photos_vm.prune(self.clip_photo_seconds, media)
        turns = clip_photos_vm.prune_turns(self.clip_photo_turns, media)
        if seconds != self.clip_photo_seconds:
            self.clip_photo_seconds = seconds
        if turns != self.clip_photo_turns:
            self.clip_photo_turns = turns

    @rx.event
    def start_clip_image_drag(self, index: int) -> None:
        """A file of the strip lifted (`assets/slide-drag.js`): which one moves."""
        self.clip_drag_from = int(index)

    @rx.event
    def drop_clip_image(self, index: int) -> None:
        """Dropped on another file — an image or a video: it takes that place, and the
        frames follow."""
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        start, target = self.clip_drag_from, int(index)
        self.clip_drag_from = -1
        keys = [item["key"] for item in self._clip_strip()]
        if start == target or not (0 <= start < len(keys) and 0 <= target < len(keys)):
            return
        keys.insert(target, keys.pop(start))
        self.clip_sequence = self._clip_keep_ai_order(keys)  # ED-07
        self._sync_clip_frames()

    async def _add_clip_files(self, kind: str, files: list[rx.UploadFile]) -> int:
        """Store `files` as clip references of `kind` (`clip_gallery_vm` kinds) up to
        the room the brief allows; how many did NOT fit (said, never silently dropped)."""
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        free = clip_gallery_vm.room(
            kind, len(self.clip_images), len(self.clip_videos), len(self.clip_audios)
        )
        if not files or free <= 0:
            return len(files)  # nothing to store: `upload_error` is left as it was
        saved = await self._save_uploads(files[:free])
        if kind == clip_gallery_vm.IMAGE:
            self.clip_images = [
                *self.clip_images,
                *(
                    {"key": key, "name": name, "source": "upload", "role": "product"}
                    for key, name in saved
                ),
            ]
        elif kind == clip_gallery_vm.VIDEO:
            await upload_preview_provider.ask_for_previews(self, [k for k, _n in saved])  # ED-09
            self.clip_videos = [
                *self.clip_videos,
                *({"key": key, "name": name, "source": "upload"} for key, name in saved),
            ]
        elif kind == clip_gallery_vm.AUDIO:
            self.clip_audios = [
                *self.clip_audios,
                *({"key": key, "name": name, "source": "upload"} for key, name in saved),
            ]
        if kind in (clip_gallery_vm.IMAGE, clip_gallery_vm.VIDEO):
            self._sync_clip_frames()
            self._clip_refs_sync()  # m-25142725: put before an AI part, it moved
        return max(len(files) - free, 0)

    def _show_clip_note(self, kind: str) -> None:
        """A category's note: what its zone refused in the browser, then what the upload
        could not take — whichever event came first."""
        both = (self._clip_reject_notes.get(kind, ""), self._clip_upload_notes.get(kind, ""))
        self.clip_notes = {**self.clip_notes, kind: " ".join(n for n in both if n)}

    def _clear_clip_notes(self) -> None:
        self._clip_upload_notes = {}
        self._clip_reject_notes = {}
        self.clip_notes = {kind: "" for kind in clip_gallery_vm.KINDS}

    async def _upload_clip_kind(self, kind: str, files: list[rx.UploadFile]) -> int:
        """A category's drop: stored within its room; what did not fit is said there.
        Returns how many did not fit (ED-12: the timeline's drop words them itself)."""
        refused = await self._add_clip_files(kind, files)
        held = {
            clip_gallery_vm.IMAGE: len(self.clip_images),
            clip_gallery_vm.VIDEO: len(self.clip_videos),
            clip_gallery_vm.AUDIO: len(self.clip_audios),
        }[kind]
        reel = any(v.get("source") == "reel" for v in self.clip_videos)
        note = clip_gallery_vm.refused_text(kind, refused, held=held, reel_video=reel)
        self._clip_upload_notes = {**self._clip_upload_notes, kind: note}
        self._show_clip_note(kind)
        return refused

    @rx.event
    def clip_files_rejected(self, kind: str, rejected: list[dict[str, Any]]) -> None:
        """What a category's zone refused in the browser before uploading (a type that
        does not go there, over 200 MB): said in its own subsection."""
        if kind not in clip_gallery_vm.KINDS:
            return
        note = clip_gallery_vm.rejected_text(rejected, kind)
        self._clip_reject_notes = {**self._clip_reject_notes, kind: note}
        self._show_clip_note(kind)

    @rx.event
    async def handle_clip_image_uploads(self, files: list[rx.UploadFile]) -> None:
        self._clip_cap_begin()
        await self._upload_clip_kind(clip_gallery_vm.IMAGE, files)

    @rx.event
    def remove_clip_image(self, key: str) -> None:
        self._clear_clip_notes()
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        self.clip_images = [item for item in self.clip_images if item["key"] != key]
        self._sync_clip_frames()
        self._prune_pinterest_sources()
        self._clip_refs_sync()  # m-25142725: the AI parts after it moved

    @rx.event
    async def handle_clip_video_uploads(self, files: list[rx.UploadFile]) -> None:
        self._clip_cap_begin()
        await self._upload_clip_kind(clip_gallery_vm.VIDEO, files)

    @rx.event
    def remove_clip_video(self, key: str) -> None:
        self._clear_clip_notes()
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        was_reel = any(
            item["key"] == key and item.get("source") == "reel" for item in self.clip_videos
        )
        self.clip_videos = [item for item in self.clip_videos if item["key"] != key]
        if was_reel:
            # m-24820837: without the original video the piece is no longer a replica:
            # its source goes with it, so a later clip never drags a foreign reel.
            self.source_reel = {}
            self._forget_ideas_origin()
            # m-24820842: nor its guidance or its brand-text choice — a now-motion clip
            # must not carry a former replica's directions in its topic
            self.replication_context = ""
            self.replication_brand_text = False
        self._sync_clip_frames()
        self._clip_refs_sync()  # m-25142725: the AI parts after it moved

    def drop_clip_reference(self, key: str) -> bool:
        """«Tu Galería» (m-25026648): a tile already among the Clip's references, tapped
        again, leaves them — a photo or a video, as its own ✕ does. False when `key` is
        not among them."""
        if key and any(item["key"] == key for item in self.clip_images):
            CreativeState.remove_clip_image.fn(self, key)
            return True
        if key and any(item["key"] == key for item in self.clip_videos):
            CreativeState.remove_clip_video.fn(self, key)
            return True
        return False

    @rx.event
    async def handle_clip_audio_uploads(self, files: list[rx.UploadFile]) -> None:
        await self._upload_clip_kind(clip_gallery_vm.AUDIO, files)

    @rx.event
    def remove_clip_audio(self, key: str) -> None:
        self._clear_clip_notes()
        self.clip_audios = [item for item in self.clip_audios if item["key"] != key]

    def _clip_reference_items(self) -> list[dict[str, str]]:
        """The reference images that are not frames — a frame goes once, as the frame."""
        frames = (self.clip_first_frame_key, self.clip_last_frame_key)
        return [item for item in self.clip_images if item["key"] not in frames]

    @rx.var
    def clip_pinterest_sources(self) -> list[dict[str, str]]:
        return selected_sources(self.source_pins, self.clip_images)

    @rx.var
    def picker_pinterest_sources(self) -> dict[str, list[dict[str, str]]]:
        sources, selected = self.source_pins, self.picker_selected
        return {
            target: [
                dict(source) for source in sources if source.get("image_key") in selected[target]
            ]
            for target in PINTEREST_IMAGE_TARGETS
        }

    def _pinterest_intent(self, target: str) -> tuple[str, ...]:
        """A server-held destination, never the slide index after a remote await."""
        if target not in PINTEREST_TARGETS or self.brief_kind == "creator_script":
            return ()
        if target in ("clip_images", *REF_PICK_TARGETS) and self.brief_kind != "clip":
            return ()
        if target in REF_PICK_TARGETS and not self._clip_refs_live():
            return ()  # m-25143472: only while the Clip has AI parts
        slide = {}
        if target in ("slide", "slide_media"):
            index = self._carousel_index()
            if self.brief_kind != "carousel" or index < 0:
                return ()
            slide = self.carousel_slides[index]
            if slide.get("source") not in ("generated", "animated") or not slide.get("uid"):
                return ()
        return (
            target,
            self.gen_category,
            self.gen_mode,
            self.brief_kind,
            self.brief_format,
            self.gen_draft_id,
            self.generator_view,
            str(self.create_entry_epoch),
            str(self._pinterest_context_epoch),
            slide.get("uid", ""),
            slide.get("source", ""),
            self.selected_product_id,
            self.picker_tabs.get(target, ""),
        )

    def _pinterest_media_snapshot(self, target: str) -> dict[str, object]:
        """Protect current media during one import while allowing edits between choices."""
        if target == "clip_images":
            return {"images": [dict(image) for image in self.clip_images]}
        if target in REF_PICK_TARGETS:
            # m-25143472: the import goes into the choice of the kind still shown
            return {"kind": self.clip_ref_kind}
        if target == "products":
            return {
                "keys": list(self.media_product_keys),
                "catalog_off": list(self.catalog_off),
                "catalog_photos": list(self._selected_product_photo_keys),
            }
        if target == "background":
            return {"key": self.media_background_key}
        index = self._carousel_index()
        return {"slide": dict(self.carousel_slides[index])} if index >= 0 else {}

    def _pinterest_problem(self, target: str) -> str:
        if not self._pinterest_intent(target):
            return "Elige el tipo de publicación y abre Pinterest en la foto que quieras usar."
        if target == "clip_images" and self.clip_image_room < 1:
            return "Ya tienes 9 imágenes. Quita una referencia antes de agregar otra."
        if target in REF_PICK_TARGETS:
            return self._clip_ref_full_line(clip_refs_vm.KIND_OF_TARGET[target])
        if target == "products" and len(self.media_product_keys) >= _MAX_PRODUCTS:
            return "Quita una foto antes de agregar otra referencia."
        return ""

    def _selected_pinterest_keys(self) -> set[str]:
        return {
            *self.media_product_keys,
            self.media_background_key,
            *(item.get("key", "") for item in self.clip_images),
            self.clip_first_frame_key,
            self.clip_last_frame_key,
            *(slide.get("photo_key", "") for slide in self.carousel_slides),
            # m-25143472: a Pin's image on the tracks, or chosen to go there
            *clip_refs_vm.pin_keys_of(self.clip_refs),
            *(p.get("key", "") for p in self.clip_ref_pending if p.get("origin") == "pinterest"),
        } - {""}

    def _prune_pinterest_sources(self) -> None:
        held = self._selected_pinterest_keys()
        self.source_pins = [
            source for source in self.source_pins if source.get("image_key") in held
        ]

    def _pinterest_media_sources(self, media: dict[str, object]) -> list[dict[str, str]]:
        keys = {
            *media.get("product_keys", []),
            *media.get("clip_image_keys", []),
            media.get("background_key"),
            media.get("clip_first_frame_key"),
            media.get("clip_last_frame_key"),
        }
        return [dict(source) for source in self.source_pins if source.get("image_key") in keys]

    def _apply_pinterest_reference(
        self, key: str, name: str, source: dict[str, str], *, target: str = "clip_images"
    ) -> bool:
        """Apply one confirmed image without changing format or claiming catalog ownership."""
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        if self._pinterest_problem(target) or source.get("image_key") != key:
            return False
        if target in REF_PICK_TARGETS:
            # m-25143472: chosen, with the Pin's id as its source; its provenance below
            self.source_pins = [
                *(item for item in self.source_pins if item.get("image_key") != key),
                dict(source),
            ]
            self._clip_ref_toggle(
                "photo",
                key,
                name=name,
                source="pinterest",
                source_id=str(source.get("pin_id") or ""),
            )
            self._prune_pinterest_sources()
            return any(p.get("key") == key for p in self.clip_ref_pending)
        if target == "clip_images":
            self._clip_cap_begin()  # ED-12 review: its own count, never an earlier one
            self.clip_images = [
                *self.clip_images,
                {"key": key, "name": name, "source": "pinterest", "role": "style"},
            ]
            self._sync_clip_frames()
        elif target == "products":
            if key not in self.media_product_keys:
                self.media_product_keys = [*self.media_product_keys, key]
                self.media_product_names = [*self.media_product_names, name]
        elif target == "background":
            self.media_background_key, self.media_background_name = key, name
        else:
            index = self._carousel_index()
            self._replace_slide(index, photo_key=key, photo_name=name)
        self.source_pins = [
            *(item for item in self.source_pins if item.get("image_key") != key),
            dict(source),
        ]
        self._prune_pinterest_sources()
        return True

    def _clip_media(self) -> dict[str, object]:
        """A clip's frames, references and selected resources from its own brand."""
        is_reel_edit = any(item.get("source") == "reel" for item in self.clip_videos)
        return {
            "duration_seconds": int(self.clip_duration),
            "clip_audio": self.clip_audio,
            "clip_subtitles": self.clip_subtitles,
            "clip_first_frame_key": self.clip_first_frame_key or None,
            "clip_last_frame_key": (
                self.clip_last_frame_key or None if self.clip_first_frame_key else None
            ),
            # the frames are applied from the references: they go as frames, once
            "clip_image_keys": [item["key"] for item in self._clip_reference_items()],
            "source_pins": selected_sources(self.source_pins, self.clip_images),
            "clip_image_roles": [
                item.get("role") or "product" for item in self._clip_reference_items()
            ],
            # a video is a motion reference even when it also lends the opening or
            # closing frame; without Seedance 2.x the producer falls back to the frames
            "clip_video_keys": [item["key"] for item in self.clip_videos],
            "clip_reference_mode": "edit" if is_reel_edit else "motion",
            # m-24820837: the reel this piece is a replica of — only while its original
            # video is still in the clip (a normal clip never drags a foreign reel)
            "source_reel": dict(self.source_reel) if is_reel_edit and self.source_reel else None,
            # m-24820842: Brand Kit CTAs on the reel's existing text — replicas only
            "replication_brand_text": is_reel_edit and self.replication_brand_text,
            "clip_audio_keys": [item["key"] for item in self.clip_audios],
            "product_source": self.product_source,
            "brand_logo_key": self.brand_logo_key or None,
            # Placement follows the operator's words and scene in the backend.
            # A previous UI session's signature toggle cannot override that policy.
            "brand_logo_in_scene": True,
            **self._logo_placement_media(),
            "brand_logo_reference_keys": list(self.brand_logo_reference_keys),
            "brand_element_keys": list(self.brand_element_keys),
            **self._clip_edit_media(),
        }

    @rx.event
    def next_view(self) -> rx.event.EventSpec | list[Any] | None:
        """«Siguiente»: the next step. Nothing is checked here — only the summary says
        what is missing — so with the same kind and format as last time, writing the
        topic and «Siguiente» reach «Crear» (CREAR-2). PASOS-5: writes ``?paso=N`` and
        scrolls the panel to the top + focuses the title (N6b)."""
        if self.reel_edit_open:
            return self.set_reel_edit_open(False)
        self._flush_phrase_drafts()
        if self._reel_wait_holds_next():
            return None  # UI-2: the reel's analysis is not in yet
        if self._clip_text_holds_next():
            return None  # ED-13: the texts say what to change (criterion 3)
        if self._clip_ai_missing():
            return None  # ED-07 (D10): every AI part says what happens in it
        old = self._view_index()
        self.gen_step = self._view_index() + 1
        self.gen_step = self._view_index()
        self.gen_direction = DIR_NEXT if self._view_index() >= old else DIR_BACK
        self.create_error = ""
        self.clip_edit_notice = ""  # the live line lasts until the owner leaves the step
        return self._clip_general_leave_step(
            go_to_step("/create", self.create_step_n, back=self._view_index() < old), old=old
        )

    @rx.event
    def prev_view(self) -> rx.event.EventSpec | list[Any]:
        """«Atrás»: the previous step; what was written stays in the state. PASOS-5:
        writes ``?paso=N`` (back) and scrolls the panel to the top + focuses the title."""
        if self.reel_edit_open:
            return self.set_reel_edit_open(False)
        self._flush_phrase_drafts()
        old = self._view_index()
        self.gen_step = max(self._view_index() - 1, 0)
        self.gen_direction = DIR_BACK
        self.create_error = ""
        self.clip_edit_notice = ""  # the live line lasts until the owner leaves the step
        return self._clip_general_leave_step(
            go_to_step("/create", self.create_step_n, back=True), old=old
        )

    @rx.event
    def go_to_view(self, index: str) -> rx.event.EventSpec | list[Any] | None:
        """A step of the step bar: any step, back or ahead — only the context is
        required, and the summary says what is missing. PASOS-5: writes ``?paso=N``."""
        self._flush_phrase_drafts()
        old = self._view_index()
        try:
            wanted = int(index)
        except ValueError:
            return None
        if wanted > old and self._reel_wait_holds_next():
            return None  # UI-2: not past «Qué mostrar» while the reel's analysis is not in
        if wanted > old and self._clip_text_holds_next():
            return None  # ED-13: not past «Arma tu video» while its texts cannot be made
        if wanted > old and self._clip_ai_missing():
            return None  # ED-07 (D10): nor while an AI part does not say what happens
        if wanted > old and self._clip_refs_over():
            return None  # m-25142725: nor past an AI part over its cap, from any step
        self.gen_step = wanted
        self.gen_step = self._view_index()
        self.gen_direction = DIR_BACK if self._view_index() < old else DIR_NEXT
        self.create_error = ""
        self.clip_edit_notice = ""  # the live line lasts until the owner leaves the step
        return self._clip_general_leave_step(
            go_to_step("/create", self.create_step_n, back=self._view_index() < old), old=old
        )

    @rx.event
    def edit_view(self, view: str) -> rx.event.EventSpec | list[Any] | None:
        """A summary row's «Editar»: the step that holds `view`, with that step's «Más
        opciones» unfolded when the row lives behind it."""
        base, more, _ = view.partition(SHOW_MORE_SUFFIX)
        editor = self._clip_idea_in_editor()
        index = generator_step_of(self.gen_category, self.brief_kind, base, editor=editor)
        if index < 0:
            return None
        old = self._view_index()
        self.gen_step = index
        self.gen_direction = DIR_BACK if index < old else DIR_NEXT
        events: list[Any] = []
        if editor and base in ("topic", "rules"):
            # ED-06 (UX review): each row to the editor's general panel, open, with the
            # focus on its own field — the context, «¿A quién le habla?» (`topic:more`)
            # or «Datos clave», those two with «Más opciones» unfolded
            if base == "rules":
                fields = editor_idea_vm.RULES_FIELDS_BY_VIEW.get(
                    view, editor_idea_vm.RULES_FIELD_IDS
                )
                events = self._clip_open_general(*fields, more=True, address=False)
            elif more:
                events = self._clip_open_general(
                    *editor_idea_vm.AUDIENCE_FIELD_IDS, more=True, address=False
                )
            else:
                events = self._clip_open_general(editor_idea_vm.TOPIC_FIELD_ID, address=False)
        elif base == "rules":
            self.rules_open = True
        elif base == "campaign" or (base == "channel" and more):
            # step 3's «Más opciones» holds the campaign and a clip's «Con sonido»
            self.campaign_open = True
        elif more:
            self.show_more_open = True
        self.create_error = ""
        self.clip_edit_notice = ""  # the live line lasts until the owner leaves the step
        step = go_to_step(self._CREATE_ROUTE, self.create_step_n, back=index < old)
        return [step, *events] if events else step

    # -- PASOS-5 (m-24852244): the step frame's address and settle -----------------------

    #: The create flow's route (the step frame writes ``/create?paso=N``).
    _CREATE_ROUTE = "/create"

    def _show_create_step(self, n: int) -> None:
        """Show step ``n`` of the create flow (1 = «Qué mostrar» … M = «Revisa y crea»).
        m-24985141: no product is required, so no step is refused. An old address from
        before (``?paso=5`` when the product was step 1) clamps to the last step. The
        result (step M's second face) is shown only when a piece was generated."""
        m = self.create_step_m
        n = min(max(n, 1), m)
        self.gen_step = n - 1  # paso 1 → gen_step 0 (show), paso 4 → gen_step 3 (review)
        self.gen_step = self._view_index()  # clamp to the kind's real steps
        # the last step with a generated piece shows the result; otherwise the step
        if n >= m and self.generator_view == "result":
            pass  # stay on the result
        else:
            self.generator_view = "form"

    @rx.event
    def enter_create_step(self) -> list[rx.event.EventSpec]:
        """The step frame's ``on_load`` (PASOS-5): reads ``?paso=N`` and shows that step
        (a value out of range falls on the nearest step). Idempotent — also the
        ``on_pop`` handler (``step_frame(on_pop=...)``). The ``step_sync`` in the body
        writes the address once this handler has decided the step (``create_entered``).
        Returns ``settle_step`` (scroll the panel to the top + focus the title)."""
        if self.create_entered:
            # Browser history also carries the part sheet. Read its actual address
            # before deciding whether a page step changed and should take the focus.
            return [
                rx.call_script(
                    "window.location.search", callback=CreativeState.reconcile_reel_editor_route
                ),
                *self._resume_reel_wait(),
            ]
        raw = self.router.url.query_parameters.get(STEP_PARAM, "")
        m = self.create_step_m
        requested = parse_step_param(raw, m) if raw else self.create_step_n
        old = self.create_step_n
        self.media_drawer_open = False  # a browser step change: never two drawers
        if self.gen_mode not in ("discover", "variations"):
            self._show_create_step(requested)
        if self.create_step_n != old:
            self.gen_direction = DIR_BACK if self.create_step_n < old else DIR_NEXT
        self.create_entry_epoch += 1
        self.create_entered = True
        self.create_resume_pending = False
        # m-25142725 (question 7): entering — a resumed video too — starts unfolded
        self._clip_refs_unfold()
        settle = rx.call_script(
            step_entry_script(
                self._CREATE_ROUTE, self.create_step_n, self.create_entry_epoch, raw or None
            )
            + step_settle_script()
        )
        # UI-2: a pending wait resumes from the page's load too (a reload, a deep link)
        return [
            settle,
            rx.call_script(
                "window.location.search", callback=CreativeState.reconcile_reel_editor_route
            ),
            *self._resume_reel_wait(),
        ]

    @rx.event
    def reconcile_reel_editor_route(self, search: str) -> list:
        """Read the actual browser address after pushState/popstate. Resolving a URL
        position to a stable key happens once; editing thereafter always uses that key."""
        params = urllib.parse.parse_qs(search.lstrip("?"), keep_blank_values=True)
        raw = params.get(STEP_PARAM, [""])[0]
        step = parse_step_param(raw, self.create_step_m) if raw else self.create_step_n
        old = self.create_step_n
        if step != old or "parte" in params:
            self.media_drawer_open = False  # never two drawers
        # ED-10 (N3/N5): `?bloque=video-2` chooses that block of «Arma tu video»; an
        # address without it (the phone's «atrás») lets the chosen block go first
        reveal, sideways = self._clip_block_from_address(
            params.get(clip_editor_vm.BLOCK_PARAM, [""])[0], same_step=step == old
        )
        # a step reached through the history: the live line does not come back with it.
        # Only `?bloque=` changing (choosing or letting go a block — «Quitar», «Listo» walk
        # back through that entry) is the same step: the line stays.
        if step != old or "parte" in params:
            self.clip_edit_notice = ""
        if self.gen_mode not in ("discover", "variations"):
            self._show_create_step(step)
        events = []
        if self.create_step_n != old or step != self.create_step_n:
            self.gen_direction = DIR_BACK if self.create_step_n < old else DIR_NEXT
            self.create_entry_epoch += 1
            events.append(
                rx.call_script(
                    step_entry_script(
                        self._CREATE_ROUTE, self.create_step_n, self.create_entry_epoch, raw or None
                    )
                    + step_settle_script()
                )
            )
        self.create_resume_pending = False
        if reveal:
            events.append(rx.call_script(f"window.__qTimeline?.reveal({json.dumps(reveal)})"))
        if self._clip_general_left:
            self._clip_general_left = False
            events.append(rx.call_script(editor_idea_vm.focus_script(editor_idea_vm.ROW_BUTTON_ID)))
        if sideways:  # m-25114465: «atrás» closed a text just put: the tracks go to it
            events.append(rx.call_script(clip_editor_vm.reveal_new_script(sideways)))
        at = part_editor_vm.position(
            params.get("parte"),
            len(self._reel_plan) + int(self.reel_edit_open and self.reel_edit_new),
        )
        if (
            at
            and step == _PARTS_STEP
            and self._reel_plan_open()
            and self.generator_view != "result"
            and not self.reel_plan_edit_reason
        ):
            if not self.reel_edit_open or at != self.reel_edit_index:
                if at > len(self._reel_plan):
                    return []
                self._begin_reel_edit(self._reel_plan[at - 1])
                self._arm_editor_close_load()
            return [
                *events,
                rx.call_script("window.__qPartEditor?.focus();"),
                CreativeState.inspect_part_videos,
                CreativeState.inspect_part_merge,
            ]
        target = (
            part_editor_vm.ADD_ID
            if self.reel_edit_new
            else part_editor_vm.CHANGE_ID + self.reel_edit_key
        )
        was_open = self.reel_edit_open
        pending_return = self._reel_edit_return_id
        self._clear_reel_edit(
            preserve_history_load=old == self.create_step_n == _PARTS_STEP and "parte" not in params
        )
        if was_open:
            if self.create_step_n == _PARTS_STEP:
                self._reel_edit_return_id = target
            events.append(
                rx.call_script(f"window.__qPartEditor?.close({json.dumps(target)}, false);")
            )
        elif old == self.create_step_n == _PARTS_STEP and "parte" not in params:
            # close()'s history.back can arrive before Radix's delayed exit hook.
            # This is still the same close transaction, not a new editing context.
            self._reel_edit_return_id = pending_return
        if "parte" in params:
            events.append(rx.call_script(_clear_part_query_script(params["parte"])))
        return events

    def _clip_block_from_address(self, slug: str, *, same_step: bool = True) -> tuple[str, str]:
        """`?bloque=` read back (a reload, a deep link, «atrás»/«adelante»): the block it
        names is chosen; no word lets a chosen block go — and closes a flow «Agregar»
        opened in the side panel (with the media drawer it opened: «atrás» closes the
        panels first). The id to bring into view ("" = none), and (m-25114465) the block
        of a text «+ Texto» just put whose panel this closed, to scroll the tracks to
        sideways ("" = none)."""
        if not self.clip_editor_shown:
            return "", ""
        if slug == editor_idea_vm.GENERAL_SLUG:
            # ED-06: the general panel's own address (a reload, «adelante»)
            self.clip_edit_block = ""
            self.clip_join_open = ""
            self.clip_general_open = True
            # m-25026638: the address carries it, so «atrás» from here closes it
            self._clip_general_addressed = True
            return "", ""
        if not slug and self.clip_general_open and (self._clip_general_addressed or not same_step):
            # ED-06 (UX review P1): «atrás» closes the general panel; the focus goes back
            # to its row's «Cambiar» / «Escribir» (`reconcile_reel_editor_route`).
            # m-25026638 (live test): opened by «Editar» (no address of its own) it stays
            # open when the address of its own step comes back — «Editar»'s own step
            # change walks back through the history (`__qStepGo`) and that `popstate` is
            # not the owner's «atrás»
            self.clip_general_open = False
            self._clip_general_left = True
            return "", ""
        if not slug:
            if clip_editor_vm.flow_of(self.clip_edit_block) == clip_editor_vm.FLOW_MEDIA:
                if self.media_drawer_open and self.media_drawer_target == MEDIA_DRAWER_CLIP:
                    self.media_drawer_open = False
                    self._stop_playing()
            # m-25114465: as the other ways out — the put ends, an empty text goes
            side = self._clip_text_let_go(self.clip_edit_block, "")
            self.clip_edit_block = ""
            return "", side
        media, overlays, _total = self._clip_tl()
        block = clip_editor_vm.block_from_slug(media, overlays, slug)
        side = (
            self._clip_text_let_go(self.clip_edit_block, block)
            if block != self.clip_edit_block
            else ""
        )
        self.clip_edit_block = block
        return block, side

    #: PASOS-5: ``enter_create_step`` is also the ``on_pop`` handler (idempotent).
    pop_create_step = enter_create_step

    @rx.event
    def leave_create_frame(self) -> None:
        """The frame unmounted: the next visit's first render must not write this
        visit's step into the address before ``enter_create_step`` reads ``?paso=``."""
        self.create_entered = False
        self._reel_editor_load_context = ()

    @rx.event
    def save_for_later(self) -> rx.event.EventSpec:
        """«Seguir después» (N2, founder 2026-10-25): saves what the owner carries and
        goes to Inicio, where a half-written piece appears with «Seguir»."""
        self._flush_phrase_drafts()
        self.create_resume_pending = bool(
            self.selected_product_id or self.brief_topic.strip() or self.source_pins
        )
        return rx.redirect("/")

    @rx.event
    def create_back(self) -> rx.event.EventSpec | None:
        """One step back, including the result's review. Step 1 has no «Atrás»."""
        if self.generator_view == "result":
            self.generator_view = "form"
            self.gen_step = len(self._gen_steps()) - 1
            self.gen_direction = DIR_BACK
            self.gen_price_note = ""  # the piece's own note, not the next one's
            self.gen_price_ok = False
            return settle_step()
        if self.gen_is_first_view:
            return None
        return self.prev_view()

    @rx.event
    def create_continue(self) -> _Events:
        """The fixed foot dispatches the current step's existing action."""
        if self.create_primary_disabled:
            return None
        if self.generator_view == "result":
            if self.gen_kind == "shot_video":
                return None  # UI-7: approved only on «Tu video completo»
            return self.review_in_drafts()
        if self.gen_is_last_view:
            if self._reel_plan_open():
                return CreativeState.create_all_reel_parts  # UI-6: «Crear las n partes»
            return CreativeState.submit_generator_form
        return self.next_view()

    # -- «Campaña» (m-24820838): the campaign the piece joins, optional ----------------

    def _set_gen_campaigns(self, options: list[CampaignOptionVM]) -> None:
        """The brand's campaigns; a chosen one that is gone leaves the piece independent."""
        self.gen_campaigns = list(options)
        known = {option.id for option in options}
        if self.gen_campaign not in (NO_CAMPAIGN, NEW_CAMPAIGN, *known):
            self.gen_campaign = NO_CAMPAIGN

    @rx.event
    def set_gen_campaign(self, value: str) -> None:
        """«Sin campaña», one of the brand's, or «+ Nueva campaña» — which preselects the
        next colour of the palette, as the planner does."""
        known = {option.id for option in self.gen_campaigns}
        if value not in (NO_CAMPAIGN, NEW_CAMPAIGN, *known):
            return
        self.gen_campaign = value
        if value == NEW_CAMPAIGN and self.gen_campaign_new_color not in COLOR_LABELS:
            self.gen_campaign_new_color = suggested_color(self.gen_campaigns)
        self.create_error = ""

    @rx.event
    def set_gen_campaign_new_name(self, value: str) -> None:
        self.gen_campaign_new_name = value
        self.create_error = ""

    @rx.event
    def set_gen_campaign_new_color(self, color: str) -> None:
        if color in COLOR_LABELS:
            self.gen_campaign_new_color = color

    def _campaign_problem(self) -> str:
        """A new campaign needs a valid name (`campaigns.clean_name` says why not)."""
        if self.gen_campaign != NEW_CAMPAIGN:
            return ""
        try:
            clean_name(self.gen_campaign_new_name)
        except InvalidCampaignName as exc:
            return str(exc)
        return ""

    @rx.var
    def gen_campaign_hint(self) -> str:
        """Live test 2026-11-03: the campaign kept by «Crear otra» is named while
        «Más opciones» is folded. A Clip made here (`_clip_local`) has no sound nor
        subtitles to choose: its hint names the campaign only (B6 UX review)."""
        clip = self.brief_kind == "clip" and not self._clip_local()
        if self.gen_campaign == NEW_CAMPAIGN:
            name = " ".join(self.gen_campaign_new_name.split())
            return campaign_hint(name, clip=clip, new=True)
        chosen = next((c for c in self.gen_campaigns if c.id == self.gen_campaign), None)
        return campaign_hint(chosen.name if chosen is not None else "", clip=clip)

    def _campaign_summary(self) -> str:
        if self.gen_campaign == NEW_CAMPAIGN:
            name = " ".join(self.gen_campaign_new_name.split())
            return f"Nueva: {name}" if name else "Nueva (falta el nombre)"
        chosen = next((c for c in self.gen_campaigns if c.id == self.gen_campaign), None)
        return chosen.name if chosen is not None else "Sin campaña (publicación independiente)"

    def _reset_gen_campaign(self) -> None:
        self.gen_campaign = NO_CAMPAIGN
        self.gen_campaign_new_name = ""
        self.gen_campaign_new_color = ""

    async def _assign_gen_campaign(
        self, draft_id: UUID, choice: tuple[str, str, str]
    ) -> rx.event.EventSpec | None:
        """Generar's last step: the new draft joins the chosen campaign (a new one is
        created in the draft's brand). Only `campaign_id` is written, so the generation
        running meanwhile is untouched. A failure keeps the piece and says so; a new
        campaign is selected, now listed (since 2026-11-03 «Crear otra» starts without one).
        Called outside the state lock."""
        value, new_name, new_color = choice
        if value == NO_CAMPAIGN:
            return None
        ids = await self._session_ids()
        if ids is None:
            return rx.toast.error(
                "Tu publicación se está creando, pero no se pudo guardar su campaña."
            )
        tenant_id, brand_id, user_id = ids
        try:
            await asyncio.to_thread(
                lambda: apply_post_choice(
                    tenant_id,
                    draft_id,
                    value,
                    new_name=new_name,
                    new_color=new_color,
                    user_id=user_id,
                )
            )
        except Exception as exc:  # noqa: BLE001 — the piece exists; only its campaign failed
            logger.warning("generated piece campaign failed: %s", type(exc).__name__)
            return rx.toast.error(
                "Tu publicación se está creando, pero no se pudo guardar su campaña: "
                + campaign_error_message(exc)
            )
        if value != NEW_CAMPAIGN:
            return None
        try:
            options = await asyncio.to_thread(brand_campaign_options, tenant_id, brand_id)
        except Exception as exc:  # the campaign is saved; the list refreshes on the next load
            logger.warning("brand campaigns unreadable: %s", type(exc).__name__)
            return None
        wanted = " ".join(new_name.split()).casefold()
        created = next((c for c in options if c.name.casefold() == wanted), None)
        async with self:
            self._set_gen_campaigns(options)
            if created is not None:
                self.gen_campaign = created.id
                self.gen_campaign_new_name = ""
        return None

    @rx.event
    def choose_kind(self, key: str) -> _Events:
        """One of the kinds, directly (the picker goes through `choose_category` /
        `choose_video_type`)."""
        return self._set_kind(key)

    def _set_kind(self, key: str) -> _Events:
        """An avatar kind on OmniHuman loads its voices the first time it is chosen;
        the template kind, the catalog."""
        if key not in _ENABLED_KINDS:
            return None
        self._pinterest_context_epoch += 1
        if key == "template" and (
            self.brand_logo_reference_keys
            or self.brand_element_keys
            or (self.brand_logo_key and self.brand_logo_in_scene)
        ):
            had_additional_resources = bool(
                self.brand_logo_reference_keys or self.brand_element_keys
            )
            self.brand_logo_reference_keys = []
            self.brand_element_keys = []
            self.brand_resources_notice = (
                "Las plantillas usan un solo logo, en su espacio para el logo."
                + (
                    " Quitamos las otras imágenes de tu marca que habías elegido."
                    if had_additional_resources
                    else ""
                )
            )
        if key != "clip":
            # live test 2026-11-03: another kind is not a replica — nothing of the reel
            # (guidance, origin, brand-text choice, its video) rides on into its brief
            self._forget_replica()
        hid = self._audience_hides_price()
        self.brief_kind = key
        # m-25026509: the audience is a clip's — leaving or entering a clip whose answer
        # hides the price moves the row; any other kind change leaves it alone
        self._apply_audience_price(hid)
        self.brief_format = ""  # each kind starts on its own default format
        self.create_error = ""
        # the cards and the original of «Mejorar mi texto» belong to the kind's own field
        # (a flyer's is its scene): another kind must not get that text back
        self._forget_context_versions()
        if key != "static_flyer":
            self.media_carousel = False
        if key in ("avatar_video", "animated_avatar_video"):
            self.video_engine = configured_video_engine()
            self._fit_duration()
            loads: list[rx.event.EventHandler] = []
            if self.video_engine == "omnihuman" and not self.voice_options:
                loads.append(CreativeState.load_voice_options)
            if key == "animated_avatar_video":
                # § request 2026-10-20: the character comes from the Brand Kit
                loads.append(CreativeState.load_brand_character)
            if loads:
                return loads
        if key == "carousel" and len(self.carousel_slides) != _GALLERY_SLIDES:
            # the gallery opens on its three slides (§ 2026-10-14)
            self.carousel_slides = self._three_slides()
            self.carousel_selected = 0
            self.carousel_closing = False
        if key == "clip" and not self.clip_images and self.selected_product_photo_key:
            # the catalog product chosen first: ALL its photos and videos are references
            # (m-24985141, Deivid), its main photo the clip's opening frame by default
            self._seed_clip_product()
        if key == "template" and not self.catalog_items:
            return CreativeState.load_catalog_products
        return None

    # -- the template kind: the catalog product ---------------------------------------------

    @rx.event(background=True)
    async def load_catalog_products(self) -> None:
        """The picker of «¿Qué anuncias?» for the template kind: the brand's products,
        with their primary photo. A catalog that cannot be read does not block the
        step — the operator can still upload the photos by hand."""
        async with self:
            self.catalog_loading = True
            self.catalog_error = ""
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.catalog_loading = False
                self.catalog_error = _NO_SESSION
            return
        tenant_id, brand_id, _ = ids
        try:
            items = await asyncio.to_thread(catalog_products, tenant_id, brand_id)
        except SQLAlchemyError as exc:
            logger.error("catalog products failed: %s", type(exc).__name__)
            async with self:
                self.catalog_loading = False
                self.catalog_error = _CATALOG_ERROR
            return
        async with self:
            self.catalog_loaded = True
            previous = self.catalog_items
            self.catalog_items = [dict(item) for item in items]
            self.catalog_loading = False
            self._refresh_price_fact(previous)
            self._apply_product_from_query()

    def _refresh_price_fact(self, previous: list[dict[str, str]]) -> None:
        """The catalog was read again with a product chosen: its «Precio» follows the
        catalog (`refresh_price_fact`). A stock image or no product: nothing to do."""
        product_id = self.selected_product_id
        if not product_id or self.product_source != "catalog":
            return

        def label(items: list[dict[str, str]]) -> str | None:
            item = next((i for i in items if i.get("id") == product_id), None)
            return item.get("price_label", "") if item else None

        new_label = label(self.catalog_items) or ""
        old_label = label(previous)
        self.brief_highlights = refresh_price_fact(
            self.brief_highlights,
            product_id=product_id,
            # an unknown previous price (first read) is no change: the edit stays
            old_label=new_label if old_label is None else old_label,
            new_label=new_label,
            limit=HIGHLIGHTS_MAX,
        )

    def _apply_product_from_query(self) -> None:
        """«Crear publicación con este producto» (m-24842972): `/create?producto=<id>`
        opens with that product chosen (m-24985141: the side panel's «Producto» row and
        «Tus productos» show it; «Cambiar» changes it). The id is only taken when THIS
        business's catalog — read under RLS — lists it: another tenant's product, a
        deleted one or a malformed id is ignored without an error, and the piece goes on
        without a product."""
        try:
            params = self.router.url.query_parameters
        except AttributeError:  # no router outside a request (tests, background start)
            params = {}
        wanted = product_id_from_query(params)
        mode = create_mode_from_query(params)
        if mode == VARIATIONS_MODE:
            # m-24842973 (N4): back from «Agregar producto» in Variaciones — the centre
            # reopens on Variaciones (`VariationsState.load_from_query` picks the new
            # product there). Whatever the owner had chosen and written here stays.
            self.gen_mode = "variations"
            if self.selected_product_id:
                return
        elif mode == IDEAS_MODE:
            # R7 (m-24854854, UX review 4): back from «Negocios parecidos al tuyo» on the
            # brand page — the centre reopens on the reels ideas, as the owner left it
            self.gen_mode = "discover"
            if self.selected_product_id:
                return
        if not wanted or not any(i.get("id") == wanted for i in self.catalog_items):
            return
        if self.selected_product_id != wanted:
            self.choose_product(wanted)

    @rx.event
    def choose_product(self, product_id: str) -> None:
        """Pick (or unpick) the catalog product the piece is about: the brief's
        `product_ref` becomes its name (what `DbProductCatalog` resolves), its photos
        ride along as the piece's product keys, and an empty topic takes the name."""
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        if self.selected_product_id == product_id:
            self.clear_product()
            return
        item = next((i for i in self.catalog_items if i.get("id") == product_id), None)
        if item is None:
            return
        self._drop_product_references()
        self.selected_product_id = product_id
        self._product_changed()
        self.product_source = "catalog"
        self.brief_product_ref = item.get("name", "")
        self.selected_product_photo_key = item.get("photo_key", "")
        self._selected_product_photo_keys = [
            key for key in item.get("photo_keys", "").split("\n") if key
        ]
        self._selected_product_video_keys = [
            key for key in item.get("video_keys", "").split("\n") if key
        ]
        self.catalog_off = []
        # the product's price is a «Dato clave» from the start (2026-10-14; filled in
        # from the catalog since 2026-11-04): before, the copy only ever got the name
        self._sync_price_fact(product_id, item.get("price_label", ""))
        # live test 2026-11-03: the default follows the product — never the owner's text
        if not self.brief_topic.strip() or self.brief_topic.strip() == self._topic_default:
            self.brief_topic = item.get("name", "")
            self._topic_default = self.brief_topic.strip()
        self._seed_clip_product()
        # m-25142725 (decision 2): its photos, one block along the whole video on
        # «Fotos de referencia» — only with the AI parts on
        main = self.selected_product_photo_key
        self._clip_refs_put_product(
            product_id,
            item.get("name", ""),
            [*([main] if main else []), *self._selected_product_photo_keys],
        )
        self.create_error = ""

    def _drop_product_references(self) -> None:
        """m-24985141: the product can change after the Clip took its files — the
        earlier product's photos and videos leave the Clip's references (a new product
        must not keep the old one's), and the owner is told."""
        self.product_change_note = ""
        self.product_seed_note = ""
        if any(i.get("origin") == "product" for i in self.clip_refs):
            # m-25142725: the last product's block leaves «Fotos de referencia»
            self.clip_refs = clip_refs_vm.without_product(self.clip_refs)
        photos = set(self._selected_product_photo_keys)
        videos = set(self._selected_product_video_keys)

        def came(item: dict[str, str], keys: set[str]) -> bool:
            return item.get("source") == "catalog" and item.get("key") in keys

        if not any(came(i, photos) for i in self.clip_images) and not any(
            came(v, videos) for v in self.clip_videos
        ):
            return
        self.clip_images = [i for i in self.clip_images if not came(i, photos)]
        self.clip_videos = [v for v in self.clip_videos if not came(v, videos)]
        self._sync_clip_frames()
        self.product_change_note = product_removed_note(self.brief_product_ref)

    def _seed_clip_product(self) -> None:
        """A Clip takes ALL the product's photos and videos as «Producto» references
        (m-24985141, Deivid: «debería traer toda la media de ese producto»), the main
        photo first (the opening frame), within its 9 photos and 3 videos — what does not
        fit is said, never dropped in silence."""
        if self.brief_kind != "clip":
            return
        self._clip_cap_begin()
        main = self.selected_product_photo_key
        photos = [main] if main else []
        photos += [k for k in self._selected_product_photo_keys if k and k not in photos]
        held = {i["key"] for i in self.clip_images}
        new_photos = [k for k in photos if k not in held]
        fit_photos = new_photos[: self.clip_image_room]
        held_videos = {v["key"] for v in self.clip_videos}
        new_videos = [k for k in self._selected_product_video_keys if k not in held_videos]
        fit_videos = new_videos[: max(CLIP_MAX_VIDEOS - len(self.clip_videos), 0)]
        if fit_photos:
            self.clip_images = [
                *(
                    {"key": k, "name": _CATALOG_PHOTO, "source": "catalog", "role": "product"}
                    for k in fit_photos
                ),
                *self.clip_images,
            ]
        if fit_videos:
            self.clip_videos = [
                *self.clip_videos,
                *(
                    {"key": k, "name": "Video de tu producto", "source": "catalog"}
                    for k in fit_videos
                ),
            ]
        if fit_photos or fit_videos:
            self._sync_clip_frames()
        # ED-12 review: counted once synced — the timeline's 8 may have left some out
        photos_now = {i["key"] for i in self.clip_images}
        videos_now = {v["key"] for v in self.clip_videos}
        photos_in = sum(1 for k in fit_photos if k in photos_now)
        videos_in = sum(1 for k in fit_videos if k in videos_now)
        self.product_seed_note = product_seed_note(
            self.brief_product_ref,
            photos_in=photos_in,
            photos_out=len(new_photos) - photos_in,
            videos_in=videos_in,
            videos_out=len(new_videos) - videos_in,
        )

    def _parts_on_screen(self) -> bool:
        """A video's parts made WITHOUT a reel are planned: a product change empties
        them (m-24921079), so it asks first. A reel's plan stays — nothing to ask."""
        return self._reel_plan_open() and self.parts_without_reel and not self.from_reel_ideas

    @rx.var
    def product_confirm_removes(self) -> bool:
        """The open question is about taking the product out (not changing it)."""
        return self.product_confirm == _REMOVE_PRODUCT

    @rx.event
    def pick_catalog_product(self, product_id: str) -> None:
        """«Tus productos»: a tap makes it THE product of the piece (one at a time; the
        same one again takes it out). The drawer stays open on it. With a video's parts
        planned, it asks first (`product_confirm`)."""
        if self._parts_on_screen() and product_id != self.selected_product_id:
            self.product_confirm = product_id
            return
        if self._parts_on_screen() and product_id == self.selected_product_id:
            self.product_confirm = _REMOVE_PRODUCT
            return
        self.choose_product(product_id)

    @rx.event
    def remove_catalog_product(self) -> None:
        """«Quitar el producto»: the piece goes on without one (m-24985141: optional).
        With a video's parts planned, it asks first."""
        if self._parts_on_screen():
            self.product_confirm = _REMOVE_PRODUCT
            return
        self.clear_product()

    @rx.event
    def confirm_product_change(self) -> None:
        """«Cambiar producto»: the change the owner asked for, and the parts are made
        again with the new one."""
        wanted, self.product_confirm = self.product_confirm, ""
        if wanted == _REMOVE_PRODUCT:
            self.clear_product()
        elif wanted:
            self.choose_product(wanted)

    @rx.event
    def set_product_confirm_open(self, value: bool) -> None:
        """«Dejar como está», Esc: nothing changes."""
        if not value:
            self.product_confirm = ""

    @rx.event
    def change_product(self) -> list[rx.event.EventSpec | rx.event.EventHandler] | None:
        """«Cambiar» / «Elegir producto» on the side panel's «Producto» row: the media
        drawer on «Tus productos» — the Clip's own drawer for a Clip, the product alone
        for any other kind."""
        if self.clip_editor_on_screen:
            # Deivid 2026-11-17: the row is back above the options; on «Arma tu video»
            # its «Cambiar» opens the editor's ONE side panel on «¿Con qué lo armamos?»
            return self._clip_open_flow(
                clip_editor_vm.FLOW_MEDIA, tab="catalog", opener=PRODUCT_ROW_ID
            )
        target = MEDIA_DRAWER_CLIP if self.gen_category == "clip" else MEDIA_DRAWER_PRODUCT
        return self.open_media_drawer(target, "catalog", PRODUCT_ROW_ID)

    # -- m-24985141: the media drawer — ONE way in for a slot's files ---------------------

    def _media_drawer_tab(self) -> str:
        target = self.media_drawer_target
        if target == MEDIA_DRAWER_CLIP:
            return self.clip_source_tab
        if target == MEDIA_DRAWER_PRODUCT:
            return "catalog"
        return self.picker_tab_view.get(target, "catalog")

    @rx.event
    def open_media_drawer(
        self, target: str, tab: str = "", opener: str = ""
    ) -> list[rx.event.EventSpec | rx.event.EventHandler] | None:
        """«Elegir fotos, videos o audios» (and each slot's «Elegir …»): the selector in
        the design system's drawer. `tab` opens it on one source; `opener` is the id
        the focus goes back to when it closes. One drawer at a time, never nested."""
        if target not in (MEDIA_DRAWER_CLIP, MEDIA_DRAWER_PRODUCT, *_PICKER_TARGETS):
            return None
        self.media_drawer_target = target
        self.media_drawer_opener = opener
        self.media_drawer_open = True
        self.product_change_note = ""
        self.product_seed_note = ""
        self._stop_playing()
        if not tab and not self.selected_product_id and target not in _NO_CATALOG_TARGETS:
            tab = "catalog"  # Deivid 2026-11-13: «Tus productos» first while none is chosen
        if target == MEDIA_DRAWER_CLIP and tab in CLIP_SOURCE_TABS:
            self.clip_source_tab = tab
        elif target in _PICKER_TARGETS and tab in _PICKER_TABS:
            self.picker_tabs = {**self.picker_tabs, target: tab}
        from .gen_gallery_pick_state import GenGalleryPickState  # noqa: PLC0415

        loads = self._tab_loads(self._media_drawer_tab())
        events: list = [GenGalleryPickState.reset_choice]
        if loads is not None:
            events += loads if isinstance(loads, list) else [loads]
        return events

    @rx.event
    def set_clip_source_tab(self, tab: str | list[str]) -> list | rx.event.EventSpec | None:
        """The Clip drawer's «Tus productos · Tu Galería · Subir · Publicaciones ·
        Inspiración»."""
        value = tab[0] if isinstance(tab, list) and tab else tab
        if value not in self._clip_source_tabs():
            return None
        self.clip_source_tab = str(value)
        self._stop_playing()
        return self._tab_loads(self.clip_source_tab)

    def close_media_drawer(self) -> rx.event.EventSpec:
        """Closed: the focus goes back to the button that opened it."""
        self.media_drawer_open = False
        self._stop_playing()
        opener = self.media_drawer_opener
        return rx.call_script(
            f"setTimeout(()=>document.getElementById({json.dumps(opener)})?.focus(),0)"
            if opener
            else "void 0"
        )

    @rx.event
    def set_media_drawer_open(self, value: bool) -> Any:
        """The drawer's Esc, backdrop and ✕: what «Agregar» does — what is chosen in
        «Tu Galería» goes in, and it closes (UX review)."""
        if value:
            return None
        from .gen_gallery_pick_state import GenGalleryPickState  # noqa: PLC0415

        return GenGalleryPickState.finish("")

    @rx.var
    def media_drawer_title(self) -> str:
        target = self.media_drawer_target
        if target == MEDIA_DRAWER_PRODUCT:
            return "Tus productos"
        return _MEDIA_DRAWER_TITLES.get(target, clip_gallery_vm.PICK_LABEL)

    @rx.var
    def media_drawer_summary(self) -> str:
        """What the slot holds now, under the drawer (beside «Agregar»)."""
        target = self.media_drawer_target
        if target == MEDIA_DRAWER_PRODUCT:
            if not self.selected_product_id:
                return "Sin producto"
            return f"Producto: {self.brief_product_ref}"
        if target == MEDIA_DRAWER_CLIP:
            return clip_gallery_vm.held_text(
                len(self.clip_images), len(self.clip_videos), len(self.clip_audios)
            )
        held = [k for k in self.picker_selected.get(target, []) if k]
        return slot_held_text(len(held), video=_PICKER_TARGETS.get(target, ("",))[0] == "video")

    # -- m-24985141 round 11: the single reference list of Avatar and the ad image -------

    def _uses_ref_list(self) -> bool:
        """The kinds that keep their photos in the single list with a category."""
        return self.brief_kind in REF_LIST_KINDS

    def _ref_role_from_gallery(self, key: str, origin_role: str) -> None:
        """A Galería photo just added to the list: a product's is «Producto»; the
        business's is the place — or «Estilo» when there already is one."""
        if origin_role == "place":
            if self.media_background_key:
                self.ref_roles = {**self.ref_roles, key: "style"}
            else:
                self._make_place(key)
        else:
            self.ref_roles = {**self.ref_roles, key: "product"}

    def _take_out_of_products(self, key: str) -> str:
        """`key` leaves the product photos (it becomes the place); its name."""
        name = ""
        if key in self.media_product_keys:
            name = self.media_product_names[self.media_product_keys.index(key)]
            self._drop_product(key)
        elif key in self._selected_product_photo_keys and key not in self.catalog_off:
            self.catalog_off = [*self.catalog_off, key]
            name = _CATALOG_PHOTO
        return name or "Foto"

    def _back_to_products(self, key: str, name: str, role: str) -> None:
        """`key` (the earlier place) goes back among the photos with `role`."""
        if key in self._selected_product_photo_keys:
            self.catalog_off = [k for k in self.catalog_off if k != key]
        elif key not in self.media_product_keys:
            self.media_product_keys = [*self.media_product_keys, key]
            self.media_product_names = [*self.media_product_names, name or "Foto"]
        self.ref_roles = {**self.ref_roles, key: role}

    def _make_place(self, key: str) -> None:
        """`key` is THE place (the background). Only one photo can be: the earlier one
        becomes «Estilo», and the owner is told — never dropped in silence."""
        if key == self.media_background_key:
            return
        name = self._take_out_of_products(key)
        previous, previous_name = self.media_background_key, self.media_background_name
        self.media_background_key, self.media_background_name = key, name
        self.ref_roles = {**self.ref_roles, key: "place"}
        if previous:
            self._back_to_products(previous, previous_name, "style")
            self.ref_role_note = REF_ONE_PLACE_NOTE

    @rx.event
    def set_ref_role(self, key: str, role: str) -> None:
        """The category of a photo of the list: «Producto», «Fondo» or «Estilo». The
        list keeps its order (the one on screen is frozen first)."""
        if role not in CLIP_IMAGE_ROLES:
            return
        self.ref_order = [i["key"] for i in self.ref_items]
        self.ref_role_note = ""
        if role == "place":
            self._make_place(key)
            return
        if key == self.media_background_key:
            name = self.media_background_name
            self.media_background_key, self.media_background_name = "", ""
            self._back_to_products(key, name, role)
            return
        self.ref_roles = {**self.ref_roles, key: role}

    @rx.event
    def remove_ref(self, key: str) -> None:
        """✕ on a photo of the list."""
        self.ref_role_note = ""
        if key == self.media_background_key:
            self.clear_background()
        else:
            self.remove_product_preview(key)

    @rx.var
    def ref_items(self) -> list[dict[str, str]]:
        """The single list, each photo with its category, in the list's own order
        (`ref_order`; a photo it does not know yet goes after, as it came)."""
        return _ordered(self._ref_items_unordered(), self.ref_order)

    def _ref_items_unordered(self) -> list[dict[str, str]]:
        items: list[dict[str, str]] = []
        if self.media_background_key:
            items.append(
                {
                    "key": self.media_background_key,
                    "name": self.media_background_name,
                    "role": "place",
                }
            )
        for photo in self.product_previews:
            role = self.ref_roles.get(photo["key"], "product")
            items.append(
                {
                    "key": photo["key"],
                    "name": photo.get("name", ""),
                    "role": role if role in ("product", "style") else "product",
                }
            )
        return items

    # -- m-24985141 round 14 (Deivid, «Uno para todo»): each slide chooses its own ------

    def _carousel_plan(self) -> list[dict[str, str]]:
        """Each slide's photo, style and motion — what the owner chose in it. A slide
        made from a piece or a stock video takes none. Drafts from before keep theirs: a
        slide whose photo is an inspiration image and has no style of its own (the guide
        of 2026-11-03) reads it as its style, with the product it named as its photo."""
        plan: list[dict[str, str]] = []
        for slide in self.carousel_slides:
            if slide.get("source") not in _SLIDE_SOURCES:
                plan.append({"photo": "", "guide": "", "motion": ""})
                continue
            photo, guide = slide.get("photo_key", ""), slide.get("guide_key", "")
            if not slide.get("guide_set") and is_stock_key(photo):
                # an inspiration image as the photo is a style (re-review: never a
                # product the owner did not choose); a draft's named product stays
                photo, guide = (guide if guide and not is_stock_key(guide) else ""), photo
            motion = slide.get("ref_key", "") if slide.get("source") == "animated" else ""
            plan.append({"photo": photo, "guide": guide, "motion": motion})
        return plan

    @rx.var
    def carousel_current_plan(self) -> dict[str, str]:
        """The open slide's photo, style and motion."""
        index = self._carousel_index()
        plan = self._carousel_plan()
        return plan[index] if 0 <= index < len(plan) else {}

    @rx.event
    def open_slide_drawer(self, which: str) -> list | None:
        """«Elegir/Cambiar foto · estilo · movimiento · fondo» of the open slide: the
        media drawer on that slot (the photo opens on «Tus productos»)."""
        target = _SLIDE_DRAWER_TARGETS.get(which)
        if target is None:
            return None
        return self.open_media_drawer(
            target, "catalog" if which == "photo" else "", f"slide-open-{which}"
        )

    @rx.event
    async def handle_avatar_ref_uploads(self, files: list[rx.UploadFile]) -> None:
        """The avatar's references drop zone (round 13): a photo joins the list as
        «Producto», a video is its reference video (one: a new one replaces it)."""
        from qualify_creative.video import is_video_filename  # noqa: PLC0415

        room = max(_MAX_PRODUCTS - len(self.media_product_keys), 0)
        all_images = [f for f in files if not is_video_filename(f.name or "")]
        all_videos = [f for f in files if is_video_filename(f.name or "")]
        images, videos = all_images[:room], all_videos[:1]
        saved = await self._save_uploads([*images, *videos])
        for key, name in saved:
            if is_video_filename(name):
                self.reference_video_key, self.reference_video_name = key, name
            else:
                self.media_product_keys = [*self.media_product_keys, key]
                self.media_product_names = [*self.media_product_names, name]
        # review: what did not fit is said, never dropped in silence
        note = ref_uploads_left_text(
            len(all_images) - len(images), len(all_videos) - len(videos), _MAX_PRODUCTS
        )
        if note and not self.upload_error:
            self.upload_error = note

    @rx.event
    def ref_files_rejected(self, rejected: list[dict[str, Any]]) -> None:
        """What the references' zone refused in the browser (over 200 MB, another
        type): said under the list."""
        self.upload_error = clip_gallery_vm.rejected_text(rejected, clip_gallery_vm.MIXED)

    @rx.event
    def clear_slide_style(self) -> None:
        index = self._carousel_index()
        if index >= 0:
            self._replace_slide(index, guide_key="", guide_name="", guide_set="1")

    @rx.event
    async def handle_slide_style_upload(self, files: list[rx.UploadFile]) -> None:
        """The open slide's style, uploaded: one photo; a new one replaces it."""
        index = self._carousel_index()
        if index < 0 or self.carousel_slides[index]["source"] not in _SLIDE_SOURCES:
            self._end_photo_upload()
            return
        saved = await self._save_uploads(files[:1])
        if saved:
            key, name = saved[0]
            self._replace_slide(index, guide_key=key, guide_name=name, guide_set="1")

    def _carousel_brief_slides(self, place: bool) -> tuple[list[str], list[str], list[dict]]:
        """The slides as `CarouselSlide`s (round 14): photo only → `product_index`; photo
        and guide → `product_index` the guide, `guide_product_index` the photo; guide only
        → `product_index` the guide, `guide_alone`; nothing → none. `product_keys` holds
        every photo a slide uses (a photo no slide shows is not sent), with its role."""
        plan = self._carousel_plan()
        # review: by (key, role) — one photo can be a slide's product and another slide's
        # style; each index points at the entry with its own role
        # the same photo as a slide's photo and its style is sent as the photo alone
        # (re-review); the panel keeps showing what the owner chose
        plan = [
            {**row, "guide": ""} if row["photo"] and row["photo"] == row["guide"] else row
            for row in plan
        ]
        entries: list[tuple[str, str]] = []
        for row in plan:
            for field, role in (("photo", "product"), ("guide", "composition")):
                if row[field] and (row[field], role) not in entries:
                    entries.append((row[field], role))
        keys = [key for key, _ in entries]
        roles = [role for _, role in entries]

        def at(key: str, role: str) -> int:
            return entries.index((key, role))

        out: list[dict] = []
        for slide, row in zip(self.carousel_slides, plan, strict=True):
            if slide["source"] == "existing":
                out.append({"source": "existing", "object_key": slide["key"]})
                continue
            if slide["source"] == "stock":
                text = slide.get("text") if slide.get("text") in ("hook", "cta") else "cta"
                out.append({"source": "stock", "object_key": slide["key"], "text": text})
                continue
            photo, guide = row["photo"], row["guide"]
            indices: dict[str, object] = {"product_index": None}
            if photo and guide:
                indices = {
                    "product_index": at(guide, "composition"),
                    "guide_product_index": at(photo, "product"),
                }
            elif photo:
                indices = {"product_index": at(photo, "product")}
            elif guide:
                indices = {"product_index": at(guide, "composition"), "guide_alone": True}
            out.append(
                {
                    "source": slide["source"],
                    "scene_prompt": slide.get("scene", "").strip(),
                    **indices,
                    "use_background": place and bool(slide.get("background")),
                    "text": slide.get("text", "none"),
                    "seconds": int(slide.get("seconds", "5")),
                    **(
                        {
                            "reference_video_key": row["motion"] or None,
                            "audio": bool(slide.get("audio")),
                        }
                        if slide["source"] == "animated"
                        else {}
                    ),
                }
            )
        return keys, roles, out

    def _product_image_roles(self, product_keys: list[str]) -> list[str]:
        """«Producto» → "product", «Estilo» → "composition", aligned with the keys."""
        return [_role_of(self.ref_roles.get(key, ""), key) for key in product_keys]

    def gallery_room(self, target: str) -> tuple[int, int]:
        """How many more photos and videos `target` takes from «Tu Galería»: the Clip
        counts its grid (9 / 3); a slot of one file takes one (a new one replaces it)."""
        if target == MEDIA_DRAWER_CLIP:
            return self.clip_image_room, CLIP_MAX_VIDEOS - len(self.clip_videos)
        if target == "products":
            return max(_MAX_PRODUCTS - len(self.media_product_keys), 0), 0
        if target == "avatar_refs":
            # one reference video: a new one replaces it
            return max(_MAX_PRODUCTS - len(self.media_product_keys), 0), 1
        if target in (
            "slide",
            "slide_style",
            "background",
            "reference",
            "slide_reference",
            "slide_media",
        ):
            spec = _PICKER_TARGETS[target][0]
            return (1 if spec in ("image", "mixed") else 0), (
                1 if spec in ("video", "mixed") else 0
            )
        if target in REF_PICK_TARGETS:
            # m-25143472: what still fits under the AI part, less what is chosen already
            kind = clip_refs_vm.KIND_OF_TARGET[target]
            left = max(self._clip_ref_left(kind) - len(self._clip_ref_chosen_keys(kind)), 0)
            return (left, 0) if kind == "photo" else (0, left)
        if target == "part_images":
            return max(9 - len(self.reel_edit_images), 0), 0
        if target == "part_videos":
            return 0, max(3 - len(self.reel_edit_videos), 0)
        spec = _PICKER_TARGETS.get(target)
        if spec is None:
            return 0, 0
        media = spec[0]
        return (1 if media in ("image", "mixed") else 0), (1 if media in ("video", "mixed") else 0)

    @rx.event
    async def handle_reference_upload(self, files: list[rx.UploadFile]) -> None:
        """Clip and Ad's «Referencia»: one video."""
        saved = await self._save_uploads(files[:1])
        if saved:
            self.reference_video_key, self.reference_video_name = saved[0]

    @rx.event
    def clear_reference_video(self) -> None:
        self.reference_video_key = ""
        self.reference_video_name = ""

    def _product_changed(self) -> None:
        """m-24921079: the piece is about another product. A proposal still running is
        dropped, and a plan made WITHOUT a reel goes (its parts describe the earlier
        product): back to today's Clip, its card shown again and new. A reel's plan
        stays — it describes the reel, not the product."""
        self._clear_reel_edit()
        self.parts_piece += 1
        if self.parts_without_reel and not self.from_reel_ideas:
            self._set_reel_plan([])  # an empty plan without a reel is no plan
        elif self._reel_plan:
            self._refresh_part_rows()

    @rx.event
    def clear_product(self) -> None:
        self._clip_ref_change_starts()  # m-25142725: a new change starts
        if self.selected_product_id:
            self._product_changed()
        else:
            self._clear_reel_edit()
            self.parts_piece += 1  # m-24921079: a proposal still running is dropped
        self._drop_product_references()
        self.selected_product_id = ""
        self.product_source = "catalog"
        self.selected_product_photo_key = ""
        self._selected_product_photo_keys = []
        self._selected_product_video_keys = []
        self.catalog_off = []
        self.brief_product_ref = ""
        self._sync_price_fact()  # the price row goes with its product
        # the name a product left as the topic goes with it (live test 2026-11-03)
        if self._topic_default and self.brief_topic.strip() == self._topic_default:
            self.brief_topic = ""
        self._topic_default = ""

    # -- the product from stock (plan-integracion-stock R2, 2026-10-16) --------------------

    @rx.var
    def stock_any_loading(self) -> bool:
        return self.stock_loading or self.vstock_loading

    @rx.var
    def inspiration_shared_error(self) -> str:
        """The callout over a gallery picker (UX review 2026-11-04 D1): the bank down, an
        import that failed — never a shared «no encontramos», which each grid says for
        itself (another picker's search must not read as this one's)."""
        if self.stock_error == _STOCK_NO_IMAGES:
            return ""
        return self.stock_error

    @rx.var
    def inspiration_query_view(self) -> dict[str, str]:
        """Every inspiration slot's own box, "" until typed — a key for each, so the
        inputs stay controlled."""
        return {t: self.inspiration_queries.get(t, "") for t in _INSPIRATION_TARGETS}

    @rx.event
    def set_inspiration_query(self, target: str, value: str) -> None:
        if target in _INSPIRATION_TARGETS:
            self.inspiration_queries = {**self.inspiration_queries, target: value[:100]}

    @rx.event
    def inspiration_search_on_enter(self, target: str, key: str) -> rx.event.EventSpec | None:
        """As ``stock_search_on_enter``: on Enter or the button, never while typing."""
        return CreativeState.search_inspiration(target) if key == "Enter" else None

    @rx.event(background=True)
    async def search_inspiration(self, target: str) -> None:
        """A slot's «Buscar» / Enter: ITS words; with its box empty, the Brand Kit's
        (those hits belong to every slot again)."""
        async with self:
            if target not in _INSPIRATION_TARGETS:
                return
            # review 2026-11-03: one search at a time — a second «Buscar» while one runs
            # would relabel the first slot's hits (the button already shows the wait)
            if self.stock_loading or self.vstock_loading:
                return
            typed = self.inspiration_queries.get(target, "").strip()
            # live bug 2026-11-04: a gallery picker's hits — typed or the Brand Kit's —
            # land in its own grid only, never in the background's or a slide's
            # UX review 2026-11-04 (D5): a slide's search belongs to the OPEN slide
            scope = self._own_scope(target) if self._owns_hits(target) else ""
            if scope:
                self.inspiration_searching = scope
                # review nit 3: this grid's tiles give way to «Buscando…» — a video
                # playing among them stops, it must not start again when results land
                old = self.inspiration_own_hits.get(f"{scope}|video", [])
                if self.hit_playing and any(t.get("id") == self.hit_playing for t in old):
                    self.hit_playing = ""
        if scope:
            try:
                images = (
                    self._stock_search(more=False, text=typed, into=scope)
                    if typed
                    else self._stock_kit_search(into=scope)
                )
                await asyncio.gather(
                    images,
                    self._vstock_search(more=False, from_kit=not typed, text=typed, into=scope),
                )
            finally:
                async with self:
                    if self.inspiration_searching == scope:
                        self.inspiration_searching = ""
            return
        # the slot owns the hits only when they land (`owner`), never before
        owner = target if typed else ""
        images = (
            self._stock_search(more=False, text=typed, owner=owner)
            if typed
            else self._stock_kit_search()
        )
        await asyncio.gather(
            images, self._vstock_search(more=False, from_kit=not typed, text=typed, owner=owner)
        )

    @rx.event
    def play_stock_video(self, choice_id: str) -> None:
        """«Ver» on a stock video: the bank's small rendition plays inside its own tile —
        only a hit this session listed (the URL comes from our own search, never the
        page); starting another stops the one playing."""
        own = [
            t
            for key, tiles in self.inspiration_own_hits.items()
            if key.endswith("|video")
            for t in tiles
        ]
        tile = next((t for t in [*self.vstock_results, *own] if t.get("id") == choice_id), None)
        if tile is not None and tile.get("preview"):
            self.hit_playing, self.file_playing = choice_id, ""

    @rx.event
    def play_media(self, key: str) -> None:
        """The round play on a video in a slot's picker: it plays inside its tile — only
        a file the session listed (the product's, or one of the brand catalog's)."""
        if key in self._selected_product_video_keys or any(
            v["key"] == key for v in self._brand_catalog_files("video_keys")
        ):
            self.hit_playing, self.file_playing = "", key

    @rx.event
    def stop_stock_video(self) -> None:
        self._stop_playing()

    def _stop_playing(self) -> None:
        self.hit_playing = ""
        self.file_playing = ""

    @rx.event(background=True)
    async def search_stock_from_kit(self) -> None:
        await self._stock_kit_search()

    async def _stock_kit_search(self, *, more: bool = False, into: str = "") -> None:
        """Search with the Brand Kit's words (`kit_search_queries`: rubro, hashtags,
        niche, catalog products) — several at once, mixed into one page (§ request
        2026-10-16: «búsquedas en paralelo para más opciones»). The words used show
        above the results; the box stays free for the operator's own search. «Ver más»
        asks every word for its next page. `into`: the gallery picker whose own grid
        takes the first page (live bug 2026-11-04) — the shared hits stay as they were."""
        if into:
            more = False
        async with self:
            if self.stock_loading:
                return
            page = self.stock_page + 1 if more else 1
            known_queries = list(self._stock_kit_queries) if more else []
            self.stock_loading = True
            self.stock_error = ""
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.stock_loading = False
                self.stock_error = _STOCK_OFF
            return
        tenant_id, brand_id, _ = ids
        try:
            queries = known_queries or await asyncio.to_thread(
                kit_search_queries, tenant_id, brand_id
            )
            if not queries:
                async with self:
                    self.stock_loading = False
                    self.stock_error = _STOCK_NO_KIT
                return
            words, tiles, items, has_more = await asyncio.to_thread(
                lambda: search_stock_from_kit(tenant_id, queries, page=page)
            )
        except StockUnavailable as exc:
            async with self:
                self.stock_loading = False
                self.stock_error = str(exc.args[0]) if exc.args else _STOCK_OFF
            return
        except Exception as exc:  # noqa: BLE001 — Redis, network, DB: the box still works
            logger.warning("stock kit search failed: %s", type(exc).__name__)
            async with self:
                self.stock_loading = False
                self.stock_error = _STOCK_OFF
            return
        async with self:
            if into:
                # D1: «no encontramos» goes in that picker's own grid, not the callout
                self._keep_own_hits(into, "image", tiles, items, " ".join(words), typed="")
                self.stock_loading = False
                return
            self.stock_from_kit = True
            self._stock_kit_queries = queries
            if more:
                known = {t["id"] for t in self.stock_results}
                self.stock_results = self.stock_results + [t for t in tiles if t["id"] not in known]
                self._stock_items = {**self._stock_items, **items}
            else:
                self.stock_kit_words = words
                self.stock_results = tiles
                self._stock_items = items
                # the Brand Kit's words: every slot's hits, recorded as the kit's query
                self.stock_results_for = ""
                self._stock_results_query = " ".join(words)
            self.stock_page = page
            self.stock_has_more = has_more
            self.stock_loading = False
            if not self.stock_results:
                self.stock_error = _STOCK_NO_IMAGES

    async def _stock_search(
        self, *, more: bool, text: str | None = None, owner: str = "", into: str = ""
    ) -> None:
        """A typed image search: `text` (a slot's own words), else the product
        screen's box; `owner` the slot whose hits they become ("" = the product
        screen's, shown everywhere); `into` a gallery picker that keeps them in its own
        grid (live bug 2026-11-04), the shared hits untouched."""
        if into:
            more = False
        async with self:
            if self.stock_loading:
                return
            text = (self.stock_query if text is None else text).strip()
            if not text:
                self.stock_error = "Escribe qué buscas, por ejemplo «hamburguesa»."
                return
            page = self.stock_page + 1 if more else 1
            self.stock_loading = True
            self.stock_error = ""
            if not more and not into:
                self.stock_from_kit = False
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.stock_loading = False
                self.stock_error = _STOCK_OFF
            return
        try:
            tiles, items, has_more = await asyncio.to_thread(
                lambda: search_stock_images(ids[0], text, page=page)
            )
        except StockUnavailable as exc:
            async with self:
                self.stock_loading = False
                self.stock_error = str(exc.args[0]) if exc.args else _STOCK_OFF
            return
        except Exception as exc:  # noqa: BLE001 — Redis, network: the screen stays usable
            logger.warning("stock search failed: %s", type(exc).__name__)
            async with self:
                self.stock_loading = False
                self.stock_error = _STOCK_OFF
            return
        async with self:
            if into:
                self._keep_own_hits(into, "image", tiles, items, text, typed=text)
                self.stock_loading = False
                return
            if more:
                known = {t["id"] for t in self.stock_results}
                fresh = [t for t in tiles if t["id"] not in known]
                self.stock_results = self.stock_results + fresh
                self._stock_items = {**self._stock_items, **items}
            else:
                self.stock_results = tiles
                self._stock_items = items
                self.stock_results_for = owner
                self._stock_results_query = text
            self.stock_page = page
            self.stock_has_more = has_more
            self.stock_loading = False
            if not self.stock_results:
                self.stock_error = _STOCK_NO_IMAGES

    # -- the videos on «Stock» (§ requests 2026-10-16/17): searched with the images ---

    @rx.event(background=True)
    async def search_stock_videos_from_kit(self) -> None:
        await self._vstock_search(more=False, from_kit=True)

    async def _vstock_search(
        self,
        *,
        more: bool,
        from_kit: bool,
        text: str | None = None,
        owner: str = "",
        into: str = "",
    ) -> None:
        """The video bank: the Brand Kit's words, or `text` (else `vstock_query`);
        `owner` and `into` as in `_stock_search`."""
        if into:
            more = False
        async with self:
            if self.vstock_loading:
                return
            page = self.vstock_page + 1 if more else 1
            text = (self.vstock_query if text is None else text).strip()
            known_queries = list(self._vstock_kit_queries) if more else []
            self.vstock_loading = True
            self.vstock_error = ""
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.vstock_loading = False
                self.vstock_error = _STOCK_OFF
            return
        tenant_id, brand_id, _ = ids
        words: list[str] = []
        queries: list[str] = []
        try:
            if from_kit:
                queries = known_queries or await asyncio.to_thread(
                    kit_search_queries, tenant_id, brand_id
                )
                if not queries:
                    async with self:
                        self.vstock_loading = False
                        self.vstock_error = _STOCK_NO_KIT
                    return
                words, tiles, items, has_more = await asyncio.to_thread(
                    lambda: search_stock_from_kit(tenant_id, queries, page=page, media="video")
                )
            else:
                tiles, items, has_more = await asyncio.to_thread(
                    lambda: search_stock_images(tenant_id, text, page=page, media="video")
                )
        except StockUnavailable as exc:
            async with self:
                self.vstock_loading = False
                self.vstock_error = str(exc.args[0]) if exc.args else _STOCK_OFF
            return
        except Exception as exc:  # noqa: BLE001 — Redis, network, DB: the panel still works
            logger.warning("stock video search failed: %s", type(exc).__name__)
            async with self:
                self.vstock_loading = False
                self.vstock_error = _STOCK_OFF
            return
        async with self:
            if into:
                # D2: the video grid says it found none, in its own grid
                query = " ".join(words) if from_kit else text
                typed = "" if from_kit else text
                self._keep_own_hits(into, "video", tiles, items, query, typed=typed)
                self.vstock_loading = False
                return
            self.vstock_from_kit = from_kit
            if from_kit:
                self._vstock_kit_queries = queries
            if more:
                known = {t["id"] for t in self.vstock_results}
                self.vstock_results = self.vstock_results + [
                    t for t in tiles if t["id"] not in known
                ]
                self._vstock_items = {**self._vstock_items, **items}
            else:
                self.vstock_kit_words = words
                self.vstock_results = tiles
                self._vstock_items = items
                self.stock_results_for = "" if from_kit else owner
                self._vstock_results_query = " ".join(words) if from_kit else text
                if self.hit_playing not in items:
                    self.hit_playing = ""
            self.vstock_page = page
            self.vstock_has_more = has_more
            self.vstock_loading = False
            if not self.vstock_results:
                self.vstock_error = _STOCK_NO_VIDEOS

    @rx.event(background=True)
    async def load_voice_options(self) -> None:
        """The presenter's voices (§ 2026-10-16): the brand's own clone first when it is
        ready — and so the default — then the public Spanish ones. No vendor call."""
        async with self:
            if self.voices_loading:
                return
            self.voices_loading = True
            self.voices_error = ""
        ids = await self._session_ids()
        tenant_id, brand_id = (ids[0], ids[1]) if ids is not None else (None, None)
        try:
            options = await asyncio.to_thread(voice_options, tenant_id, brand_id)
        except Exception as exc:  # noqa: BLE001 — the picker must still open
            logger.warning("voice options failed: %s", type(exc).__name__)
            options = []
        async with self:
            self.voice_options = options
            self.voices_error = "" if options else _VOICES_DOWN
            self._sync_voice()
            self.voices_loading = False

    @rx.event
    def set_voice_id(self, value: str) -> None:
        self.voice_id = value

    @rx.event
    def set_human_avatar_mode(self, value: str | list[str]) -> None:
        """Mujer / Hombre / Personalizado. A gender also switches the voices to it."""
        value = value if isinstance(value, str) else (value[0] if value else "")
        if value not in (*_GENDERS, "custom"):
            return
        self.human_avatar_mode = value
        if value in _GENDERS:
            self.voice_gender = value
        self._sync_voice()

    def _ad_mode(self) -> str:
        """`AdImageMode` for the advertising image, from the photos it has: both, one
        of them, or the scene alone (§ 2026-10-12: no photo is required). The catalog
        product chosen first counts as its product photo (2026-10-14) — before, with no
        upload the mode was the scene alone and the catalog's photos were dropped."""
        has_product = bool(self.media_product_keys or self._catalog_photos_in())
        if has_product and self.media_background_key:
            return "both"
        if self.media_background_key:
            return "background"
        if has_product:
            return "product"
        return "scene"

    @rx.event
    def set_ad_scene_prompt(self, value: str) -> None:
        self.ad_scene_prompt = value

    @rx.event
    def set_human_avatar_prompt(self, value: str) -> None:
        self.human_avatar_prompt = value

    @rx.event
    def set_voice_gender(self, value: str | list[str]) -> None:
        value = value if isinstance(value, str) else (value[0] if value else "")
        if value in _GENDERS:
            self.voice_gender = value
            self._sync_voice()

    def _sync_voice(self) -> None:
        """Keep the chosen voice inside the listed gender: the first one of that gender
        when the current one is not (or none is chosen yet)."""
        voices = [
            v
            for v in self.voice_options
            if v.get("own") == "1" or v.get("gender") == self.voice_gender
        ]
        if not any(v.get("id") == self.voice_id for v in voices):
            self.voice_id = voices[0]["id"] if voices else ""

    @rx.event
    def set_avatar_source(self, value: str | list[str]) -> None:
        value = value if isinstance(value, str) else (value[0] if value else "")
        if value in ("ai", "image"):
            self.avatar_source = value

    @rx.event
    def set_avatar_prompt(self, value: str) -> None:
        self.avatar_prompt = value

    @rx.event
    def set_avatar_rights_confirmed(self, value: bool) -> None:
        self.avatar_rights_confirmed = bool(value)

    @rx.event
    def set_own_script_on(self, value: bool) -> None:
        self.own_script_on = bool(value)

    @rx.event
    def set_media_subtitles(self, value: bool) -> None:
        self.media_subtitles = bool(value)

    @rx.event
    def set_own_script(self, value: str) -> None:
        self.own_script = value

    @rx.event
    def set_media_carousel(self, value: bool) -> None:
        self.media_carousel = bool(value) and self.carousel_allowed

    @rx.event
    def set_brief_format(self, value: str | list[str]) -> None:
        value = value if isinstance(value, str) else (value[0] if value else "")
        if value in {v for v, _ in self.format_options}:
            self.brief_format = value
            if not value.startswith("feed_"):
                self.media_carousel = False

    @rx.event
    def choose_gen_variant(self, value: str | list[str]) -> None:
        value = value if isinstance(value, str) else (value[0] if value else "0")
        try:
            self.gen_variant = max(int(value), 0)
        except ValueError:
            self.gen_variant = 0

    @rx.event
    def review_in_drafts(self) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        """«Revisar y aprobar en Borradores»: the piece moves on to Borradores, and the
        generator starts over — coming back to «Crear pieza» shows its first screen, not
        the piece already sent (§ request 2026-10-08). The reset clears the animated
        avatar's character too while the kind stays: it is loaded again from the Brand
        Kit, or the next piece would be blocked (review 2026-10-20)."""
        draft_id = self.gen_draft_id
        self._back_to_form()
        self.brief_topic = ""
        self._forget_audience()  # m-25026509: the next piece starts at «Sin preferencia»
        self._forget_context_versions()  # the last piece's cards never reach the next
        self.replication_context = ""
        self.carried_text_kind = ""
        self._reset_media_inputs()
        self._reset_gen_campaign()
        self.media_drawer_open = False
        self.product_change_note = ""
        self.product_seed_note = ""
        self.gallery_pick_note = ""
        self.product_confirm = ""
        events: list[rx.event.EventSpec | rx.event.EventHandler] = []
        if self.brief_kind == "animated_avatar_video":
            events.append(CreativeState.load_brand_character)
        if draft_id:
            events.append(rx.redirect(f"/drafts/{draft_id}"))
        events.append(_parts_start_reset())  # m-24921079: the next piece's card is new
        return events

    #: UX review 2026-11-03: the kind of the piece «Hacer otra versión de esta» came
    #: from, while its text is still in the field ("" = the text is this piece's own).
    carried_text_kind: str = ""

    @rx.var
    def carried_text_notice(self) -> bool:
        """«Este texto viene de tu publicación anterior»: the owner changed the kind
        after «Hacer otra versión de esta» and the last piece's text is still there."""
        if not self.carried_text_kind or self.brief_kind == self.carried_text_kind:
            return False
        text = self.ad_scene_prompt if self.brief_kind == "static_flyer" else self.brief_topic
        return bool(text.strip())

    @rx.event
    def clear_carried_text(self) -> None:
        """«Borrarlo»: the last piece's text leaves the field (and its «Deshacer»)."""
        self._set_context_text("")
        self._forget_context_versions()
        self.carried_text_kind = ""

    @rx.event
    def new_generation(self) -> rx.event.EventSpec:
        """«Hacer otra versión de esta»: the result goes away and the form, inputs kept,
        is back on top — to try a variation. PASOS-5 (H8 sub): scrolls ``main.q-panel``
        (never ``window``) to the top + focuses the title, via the frame's
        ``settle_step``."""
        self._back_to_form()
        # live test 2026-11-03: another version keeps the form's inputs, but not a reel
        # replica's guidance, origin and video, nor the previous piece's campaign (it
        # showed up preselected on the next clip)
        self._forget_replica()
        self._reset_gen_campaign()
        self.carried_text_kind = self.brief_kind if self._user_topic_text() else ""
        self.gen_direction = DIR_BACK
        return go_to_step(self._CREATE_ROUTE, self.create_step_n, back=True)

    def _start_clean(self) -> list[rx.event.EventHandler]:
        """A new publication starts with the brand only (UX review 2026-11-03): no text,
        «Datos clave», phrases, logos, catalog product, references or campaign of the
        last piece. The kind stays; an animated avatar reloads its character."""
        self._back_to_form()
        self.brief_topic = ""
        self._forget_audience()
        self.brief_highlights = []
        self.brief_must_mention = ""
        self.brief_must_avoid = ""
        self.brief_must_mention_draft = ""
        self.brief_must_avoid_draft = ""
        self._forget_context_versions()
        self.carried_text_kind = ""
        self.create_error = ""
        self._forget_replica()
        self._reset_media_inputs()
        self._reset_gen_campaign()
        self.media_drawer_open = False
        self.product_change_note = ""
        self.product_seed_note = ""
        self.gallery_pick_note = ""
        self.product_confirm = ""
        if self.brief_kind == "animated_avatar_video":
            return [CreativeState.load_brand_character]
        return []

    @rx.event
    def start_new_piece(self) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        """«Crear una publicación nueva»: back to the first step, starting clean."""
        events: list[rx.event.EventSpec | rx.event.EventHandler] = list(self._start_clean())
        events.append(_parts_start_reset())  # m-24921079: the new piece's card is new
        self.gen_direction = DIR_BACK
        events.append(go_to_step(self._CREATE_ROUTE, self.create_step_n, back=True))
        return events

    def _forget_replica(self) -> None:
        """The piece is no longer a reel replica: its guidance (merged into the topic),
        its origin, its brand-text choice and the reel's video all go, so what is SENT
        for the next piece carries nothing of it."""
        self.replication_context = ""
        self.source_reel = {}
        self._forget_ideas_origin()
        self.replication_brand_text = False
        if has_reel_video(self.clip_videos):
            self.clip_videos = [v for v in self.clip_videos if v.get("source") != "reel"]
            self._sync_clip_frames()

    def _back_to_form(self) -> None:
        self._pinterest_context_epoch += 1
        self.generator_view = "form"
        self.finish_gallery_note = ""
        self.gen_price_note = ""
        self.gen_price_ok = False
        self.gen_step = 0
        self.gen_draft = None
        self.gen_draft_id = ""
        self.gen_variant = 0
        self.gen_slide = 0
        self.gen_timed_out = False
        self.create_error = ""

    @rx.event(background=True)
    async def poll_generator(self) -> AsyncIterator[rx.event.EventSpec]:
        """The result view waits here: the draft is read until it leaves `drafting`
        (an avatar video can take several minutes). It keeps watching while the owner
        reviews the form; starting another piece stops it. When the piece lands it says so
        (§ request 2026-10-09): a toast in the app, and the browser's own notification
        when the tab is not in front — generation goes on while the operator is away."""
        # m-24973458: the menu's «Crear publicación» shows the ring from now on
        yield GenerationState.refresh
        async with self:
            draft_id = self.gen_draft_id
        ids = await self._session_ids()
        if ids is None or not draft_id:
            return
        tenant_id = ids[0]
        started = time.monotonic()
        while True:
            try:
                vm = await asyncio.to_thread(draft_detail, tenant_id, UUID(draft_id))
            except SQLAlchemyError as exc:
                logger.warning("generator poll failed: %s", type(exc).__name__)
                vm = None
            outcome = ""
            stopped = False
            async with self:
                if self.gen_draft_id != draft_id:
                    stopped = True  # another piece, or back to the form
                elif vm is not None:
                    self.gen_draft = vm
                    if not vm.is_drafting:
                        outcome = "failed" if vm.is_failed else "ready"
                elif time.monotonic() - started > _GEN_POLL_BUDGET_SECONDS:
                    self.gen_timed_out = True
                    stopped = True
                if not stopped and vm is not None and vm.queue.queued:
                    started = time.monotonic()
                if (
                    not stopped
                    and not outcome
                    and time.monotonic() - started > _GEN_POLL_BUDGET_SECONDS
                ):
                    self.gen_timed_out = True
                    stopped = True
                # a «Precio» edit that will not reach the catalog after all says so
                kept = self._drop_pending_price(draft_id) if stopped else ""
            if stopped:
                if kept:
                    yield rx.toast.info(kept)
                return
            if outcome:
                if vm is not None and vm.queue.cancelled:
                    async with self:
                        kept = self._drop_pending_price(draft_id)
                    if kept:
                        yield rx.toast.info(kept)
                    return
                if vm is not None and vm.can_finish_gallery:
                    await self._load_finish_note(tenant_id, ids[1], UUID(draft_id))
                if outcome == "ready" and vm is not None and vm.kind == "shot_video":
                    # UI-7: a video by parts is not «lista» when its text is — its parts
                    # and their join still come (the parts' panel says how they go); the
                    # menu's ring still drops now
                    yield GenerationState.refresh
                else:
                    for event in _generation_done_events(outcome):
                        yield event
                if outcome == "ready":
                    for event in await self._sync_catalog_price(tenant_id, draft_id):
                        yield event
                else:
                    async with self:
                        kept = self._drop_pending_price(draft_id)
                    if kept:
                        yield rx.toast.info(kept)
                return
            await asyncio.sleep(_GEN_POLL_SECONDS)

    def _price_edit_snapshot(self) -> dict[str, str]:
        """The catalog «Precio» as the owner left it for this piece, when it differs
        from the catalog's (caller holds the lock): `{product_id, value, currency}`."""
        product_id = self.selected_product_id
        if not product_id or self.product_source != "catalog":
            return {}
        item = next((i for i in self.catalog_items if i.get("id") == product_id), None)
        if item is None:
            return {}
        value = catalog_price_edit(
            self.brief_highlights,
            product_id=product_id,
            catalog_label=item.get("price_label", ""),
        )
        if value is None:
            return {}
        return {
            "product_id": product_id,
            "value": value,
            "currency": item.get("price_currency", ""),
            "before": item.get("price_label", "").strip(),
        }

    def _drop_pending_price(self, draft_id: str) -> str:
        """The piece `draft_id` will not write its «Precio» back (failed, cancelled,
        left or timed out): forget the edit — a later retry must not write it
        unexpectedly — and return what to tell the owner ("" when there was none).
        Caller holds the lock."""
        pending = self._price_pending
        if pending.get("draft_id") != draft_id:
            return ""
        self._price_pending = {}
        return price_kept_text(pending.get("before", ""))

    def _price_outcome(self, draft_id: str, text: str, *, ok: bool) -> list[rx.event.EventSpec]:
        """The write-back's result: a toast, and the note on the piece's result while it
        is the one on screen (caller holds the lock)."""
        # only while that piece's result is still what the owner looks at
        if self.gen_draft_id == draft_id and self.generator_view == "result":
            self.gen_price_note = text
            self.gen_price_ok = ok
        return [rx.toast.success(text) if ok else rx.toast.warning(text)]

    async def _sync_catalog_price(self, tenant_id: UUID, draft_id: str) -> list[rx.event.EventSpec]:
        """The piece `draft_id` was made: the «Precio» edited for it goes to the catalog
        (founder 2026-11-04) — only while that row still belongs to the chosen product,
        the value still differs from the catalog's and it reads as an amount in the
        product's currency. Never before success, never twice (`_price_pending` is
        taken first). Called outside the state lock."""
        async with self:
            pending = self._price_pending
            if pending.get("draft_id") != draft_id:
                return []
            self._price_pending = {}
            product_id = pending.get("product_id", "")
            before = pending.get("before", "")
            if (
                self.selected_product_id != product_id
                or self.product_source != "catalog"
                or not any(row.get("product", "") == product_id for row in self.brief_highlights)
            ):
                # switched or unpicked meanwhile: the catalog stays as it is, and says so
                return [rx.toast.info(price_kept_text(before))]
            value = pending.get("value", "")
            currency = pending.get("currency", "")
            if value.strip() == before:
                return []
            if not currency.strip():
                # a price with no currency in «Galería»: nothing to read it in
                return self._price_outcome(draft_id, price_write_failed_text(before), ok=False)
            amount = parse_owner_price(value, currency)
            if amount is None:
                return self._price_outcome(draft_id, price_unreadable_text(before, value), ok=False)
        label = price_label(amount, currency)
        changed_elsewhere = False
        try:
            # no last-write-wins: a price changed meanwhile (another tab, the Catálogo
            # screen) is the owner's newer word, so it is left alone
            now = (
                await asyncio.to_thread(product_price_label, tenant_id, UUID(product_id))
            ).strip()
            changed_elsewhere = now != before
            if not changed_elsewhere and label != now:
                await asyncio.to_thread(update_product_price, tenant_id, UUID(product_id), amount)
        except (UnknownProduct, CatalogError, SQLAlchemyError) as exc:
            logger.warning("catalog price write-back failed: %s", type(exc).__name__)
            async with self:
                return self._price_outcome(draft_id, price_write_failed_text(before), ok=False)
        if changed_elsewhere:
            async with self:
                return self._price_outcome(draft_id, PRICE_CHANGED_ELSEWHERE, ok=False)
        current = before
        async with self:
            self.catalog_items = [
                {**i, "price_label": label} if i.get("id") == product_id else i
                for i in self.catalog_items
            ]
            # the row is the catalog's again, unless the owner kept typing meanwhile
            self.brief_highlights = [
                {**row, "value": label}
                if row.get("product", "") == product_id and row.get("value", "").strip() == value
                else dict(row)
                for row in self.brief_highlights
            ]
            if label == current:
                return []
            return self._price_outcome(draft_id, price_synced_text(label), ok=True)

    @rx.event
    def set_media_duration(self, value: str | list[str]) -> None:
        """Only a length the control offers: a presenter's is one of `duration_choices`
        (5, 10, 15 or 30 s, those the month pays for), never 45 or 60 s (m-24851829)."""
        value = value if isinstance(value, str) else (value[0] if value else "")
        if self._is_presenter():
            if value in self._duration_choices():
                self.media_duration = self.presenter_duration = value
        elif value in self._duration_choices():
            self.media_duration = value

    @rx.event
    def set_clip_duration(self, value: str | list[str]) -> None:
        value = value if isinstance(value, str) else (value[0] if value else "")
        if value in self._clip_duration_choices():
            self.clip_duration = value

    @rx.event
    def set_clip_audio(self, value: bool) -> None:
        """«Con audio» for a clip (§ request 2026-10-23)."""
        self.clip_audio = bool(value)

    @rx.event
    def set_clip_subtitles(self, value: bool) -> None:
        """«Agregar subtítulos con tu texto» for a clip (founder, 2026-11-03)."""
        self.clip_subtitles = bool(value)

    def _is_reel_replica(self) -> bool:
        """The clip edits a discovered reel: its original video is still in it."""
        return has_reel_video(self.clip_videos)

    @rx.var
    def clip_is_reel_replica(self) -> bool:
        """m-24820842: only a reel replica shows «Usar tus frases para invitar a comprar».
        Reads ``self.clip_videos`` here (not through a method) so Reflex tracks it."""
        return has_reel_video(self.clip_videos)

    @rx.var
    def brand_cta_lines(self) -> list[str]:
        """m-24820842: the Brand Kit phrases the replica option would use, one a line."""
        return cta_lines(self.brand_cta_phrases)

    @rx.event
    def set_replication_brand_text(self, value: bool) -> None:
        """m-24820842: the replica's brand phrases on the reel's own text — on only for a
        reel replica whose Brand Kit has phrases to put there (otherwise it does nothing)."""
        self.replication_brand_text = (
            bool(value)
            and bool(self.brand_cta_phrases)
            and not self.brand_cta_unreadable
            and self._is_reel_replica()
        )

    async def _save_uploads(self, files: list[rx.UploadFile]) -> list[tuple[str, str]]:
        """Store uploaded files under the tenant's namespace; `(key, name)` each. Sets
        `upload_error` and returns nothing on a missing session or unreadable file."""
        try:
            # inside the `try`: a missing session too ends the zone's «Subiendo…»
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(auth.session_tenant_id)
            if tenant_id is None:
                self.upload_error = _NO_SESSION
                return []
            saved: list[tuple[str, str]] = []
            for upload in files:
                # the client's name, reduced to a safe basename (PR #100 review): a crafted
                # `../x` or `..\x` must never write outside the tenant's own folder
                name = safe_upload_name(upload.name or "imagen")
                try:
                    if is_photo_name(name):
                        # m-25017273: a photo is checked, converted (HEIC → JPEG) and
                        # downscaled before it is stored — never the 50 MB original
                        problem = _photo_size_problem(upload, name)
                        if problem:
                            self.upload_error = problem
                            return []
                        upload.file.seek(0)
                        # waits its turn on the event loop, never in a worker thread
                        photo = await normalize_photo_when_free(upload.file, name)
                        name = photo.name
                        key = await save_upload_bytes(tenant_id, photo.data, name)
                    else:
                        # CM-9 (m-24957283): to R2, `t/<tenant>/uploads/…`, streamed, once
                        key = await save_upload(tenant_id, upload, name)
                except PhotoUnreadable:
                    self.upload_error = photo_upload_vm.UNREADABLE_TEXT.format(name=name)
                    return []
                except PhotoTooBig:
                    self.upload_error = photo_upload_vm.TOO_BIG_PIXELS_TEXT
                    return []
                except PhotoBusy:
                    self.upload_error = photo_upload_vm.BUSY_TEXT
                    return []
                except UploadNotKept as exc:
                    self.upload_error = refusal_text(exc, name)
                    return []
                except Exception:
                    self.upload_error = _UPLOAD_FAILED
                    return []
                saved.append((key, name))
            self.upload_error = ""
            return saved
        finally:
            self._end_photo_upload()

    def _end_photo_upload(self) -> None:
        """m-25017273: the zone stops saying «Subiendo…» (done, refused, or abandoned)."""
        self.photo_upload_id = ""
        self.photo_upload_percent = 0

    @rx.event
    def begin_photo_upload(self, upload_id: str, many: bool = False) -> None:
        """m-25017273: a photo was picked in `upload_id`'s zone — the zone shows
        «Subiendo tu foto…» («tus fotos» when `many`) until the upload handler is done
        (it clears this)."""
        self.upload_error = ""
        self.photo_upload_id = str(upload_id)[:64]
        self.photo_upload_many = bool(many)
        self.photo_upload_percent = 0

    @rx.var
    def photo_upload_text(self) -> str:
        """«Subiendo tu foto… 45 %», then «Preparando tu foto…» (m-25017273)."""
        return photo_upload_vm.progress_text(self.photo_upload_percent, self.photo_upload_many)

    @rx.event
    def photo_upload_progress(self, progress: dict[str, Any]) -> None:
        """The browser's own count of bytes sent. Only while a zone is uploading: a late
        progress event after the handler finished never brings the spinner back."""
        if not self.photo_upload_id:
            return
        try:
            fraction = float(progress.get("progress", 0) or 0)
        except (TypeError, ValueError, AttributeError):
            return
        percent = min(100, max(0, int(fraction * 100)))
        if percent > self.photo_upload_percent:
            self.photo_upload_percent = percent

    @rx.event
    def photo_upload_rejected(self, rejected: list[dict[str, Any]]) -> None:
        """What the picker refused before uploading (a type that is not a photo, over
        50 MB, too many): the owner's sentence, nothing sent."""
        self._end_photo_upload()
        self.upload_error = photo_upload_vm.rejection_text(rejected)

    @rx.event
    async def handle_background_upload(self, files: list[rx.UploadFile]) -> None:
        saved = await self._save_uploads(files[:1])
        if saved:
            self.media_background_key, self.media_background_name = saved[0]

    @rx.event
    async def handle_product_uploads(self, files: list[rx.UploadFile]) -> None:
        room = _MAX_PRODUCTS - len(self.media_product_keys)
        saved = await self._save_uploads(files[: max(room, 0)])
        self.media_product_keys = [*self.media_product_keys, *(k for k, _ in saved)]
        self.media_product_names = [*self.media_product_names, *(n for _, n in saved)]

    @rx.event
    async def handle_avatar_upload(self, files: list[rx.UploadFile]) -> None:
        saved = await self._save_uploads(files[:1])
        if saved:
            self.avatar_image_key, self.avatar_image_name = saved[0]

    def _brand_asset(self, key: str) -> dict[str, str] | None:
        """The Brand Kit image behind `key` — None for anything else, so the picker can
        never place a key the session's own Brand Kit did not list."""
        return next((item for item in self.brand_media_items if item.get("key") == key), None)

    def _set_brand_media(self, assets: list[dict[str, str]]) -> None:
        """Refreshing the picker removes selections deleted from the current brand."""
        previous_logo = self.brand_logo_key
        previous_additional_logos = list(self.brand_logo_reference_keys)
        previous_elements = list(self.brand_element_keys)
        self.brand_media_items = assets
        logos = {item["key"] for item in assets if item.get("kind") == "logo"}
        elements = {item["key"] for item in assets if item.get("kind") == "element"}
        if self.brand_logo_key not in logos:
            self.brand_logo_key = ""
            self.brand_logo_in_scene = True
        self.brand_logo_reference_keys = [
            key
            for key in self.brand_logo_reference_keys
            if key in logos and key != self.brand_logo_key
        ]
        if not self.brand_logo_key and self.brand_logo_reference_keys:
            self.brand_logo_key = self.brand_logo_reference_keys[0]
            self.brand_logo_reference_keys = self.brand_logo_reference_keys[1:]
            self.brand_logo_in_scene = True
        self.brand_element_keys = [key for key in self.brand_element_keys if key in elements]
        self.brand_resources_notice = (
            "Cambiaron algunas imágenes de tu marca. Revisa lo que elegiste antes de crear."
            if previous_logo != self.brand_logo_key
            or previous_additional_logos != self.brand_logo_reference_keys
            or previous_elements != self.brand_element_keys
            else ""
        )

    @rx.event
    def toggle_brand_logo(self, key: str) -> None:
        """The first logo is primary; later selected variants become scene references."""
        asset = self._brand_asset(key)
        if asset is None or asset.get("kind") != "logo":
            return
        self.brand_resources_notice = ""
        if self.brand_logo_key == key:
            self.brand_logo_key = ""
            self.brand_logo_in_scene = True
            if self.brand_logo_reference_keys:
                self.brand_logo_key = self.brand_logo_reference_keys[0]
                self.brand_logo_reference_keys = self.brand_logo_reference_keys[1:]
                self.brand_logo_in_scene = True
        elif key in self.brand_logo_reference_keys:
            self.brand_logo_reference_keys = [k for k in self.brand_logo_reference_keys if k != key]
        elif self.brief_kind == "template" or not self.brand_logo_key:
            self.brand_logo_key = key
            self.brand_logo_in_scene = True
        elif self._brand_reference_room():
            self.brand_logo_reference_keys = [*self.brand_logo_reference_keys, key]

    def _brand_reference_room(self) -> bool:
        """Secondary logos and elements share a visible, non-truncating selection cap."""
        if (
            len(set(self.brand_logo_reference_keys) | set(self.brand_element_keys))
            < MAX_BRAND_ELEMENTS
        ):
            return True
        self.brand_resources_notice = (
            "Ya elegiste 6 imágenes de tu marca, que es el máximo. Quita una para agregar otra."
        )
        return False

    #: «Recursos de tu marca» → «Más opciones»: the other brand images (UX review
    #: 2026-11-03), folded until the owner opens them.
    brand_more_open: bool = False

    @rx.event
    def toggle_brand_more_open(self) -> None:
        self.brand_more_open = not self.brand_more_open

    @rx.event
    def set_brand_logo_usage(self, value: str | list[str]) -> None:
        """Choose how this piece uses the logo, without adding a second copy."""
        value = value if isinstance(value, str) else (value[0] if value else "")
        if (
            value not in ("signature", "scene")
            or not self.brand_logo_key
            or self.brief_kind == "creator_script"
        ):
            return
        self.brand_logo_in_scene = value == "scene"

    @rx.event
    def toggle_brand_element(self, key: str) -> None:
        """«Recursos de tu marca»: an element (a mascot, a pattern, the bag…) the piece
        uses as its usage note says — in, or out again."""
        asset = self._brand_asset(key)
        if asset is None or asset.get("kind") != "element":
            return
        self.brand_resources_notice = ""
        if key in self.brand_element_keys:
            self.brand_element_keys = [k for k in self.brand_element_keys if k != key]
        elif self.brief_kind == "template":
            self.brand_resources_notice = (
                "Las plantillas solo usan tu logo. "
                "Para usar otras imágenes de tu marca, elige una imagen o un video."
            )
        elif self._brand_reference_room():
            self.brand_element_keys = [*self.brand_element_keys, key]

    @rx.event
    def use_brand_avatar_image(self, key: str) -> None:
        """«Del Brand Kit» as the animated character (a mascot, the isotipo…)."""
        asset = self._brand_asset(key)
        if asset is None:
            return
        if self.avatar_image_key == key:
            self.avatar_image_key, self.avatar_image_name = "", ""
            return
        self.avatar_image_key, self.avatar_image_name = key, asset.get("label", "")

    @rx.event
    def remove_product(self, key: str) -> None:
        self._drop_product(key)

    def _drop_product(self, key: str) -> None:
        pairs = [
            (k, n)
            for k, n in zip(self.media_product_keys, self.media_product_names, strict=False)
            if k != key
        ]
        self.media_product_keys = [k for k, _ in pairs]
        self.media_product_names = [n for _, n in pairs]
        self._prune_pinterest_sources()

    @rx.event
    def clear_background(self) -> None:
        self.media_background_key = ""
        self.media_background_name = ""
        self._prune_pinterest_sources()

    @rx.event
    def clear_avatar_image(self) -> None:
        self.avatar_image_key = ""
        self.avatar_image_name = ""

    def _kind_problem(self) -> str:
        """What the chosen kind still needs, in the operator's words ("" when ready)."""
        if self.brief_kind == "clip":
            return self._clip_problem()
        return self._presenter_problem() or self._details_problem()

    def _clip_problem(self) -> str:
        if any(item.get("source") == "reel" for item in self.clip_videos):
            if len(self.clip_videos) != 1:
                return "Una réplica usa un solo video original. Quita los otros videos."
            # review #5 (m-24985141): what replaces the original's product is a photo
            # marked «Producto» — a place or a style is not it
            if not any(i.get("role", "product") == "product" for i in self.clip_images):
                return (
                    "Para copiar este video necesitamos una foto de tu producto. Elígela en "
                    "«Elegir fotos, videos o audios», en la pestaña «Tus productos»."
                )
            if self.clip_audios:
                return "Quita los audios de referencia para conservar la edición del original."
        if len(self.clip_images) > CLIP_MAX_IMAGES:
            return f"Un clip admite hasta {CLIP_MAX_IMAGES} fotos. Quita alguna."
        if self.clip_last_frame_key and not self.clip_first_frame_key:
            return "Para usar un fotograma final, elige primero el inicial."
        # B6 (m-25048789, EF-06 option A): the editor's video says why it cannot be made
        # (under 3 s or over 60 s with its seconds, …) and «Crear» does not go on
        return self._clip_edit_problem()[0]

    def _presenter_problem(self) -> str:
        """The wizard's «¿Quién lo presenta?» step: the avatar or character, and the
        voice. Only the two avatar kinds have a presenter."""
        reads = self.video_engine == "omnihuman"
        if self.brief_kind == "avatar_video":
            if self.human_avatar_mode == "custom" and not self.human_avatar_prompt.strip():
                return "Describe cómo es la persona que va a presentar el video."
        if self.brief_kind == "animated_avatar_video":
            # § 2026-10-20: the character is the Brand Kit's, nothing to fill in here
            if self.brand_character_loading:
                return "Estamos cargando el personaje de tu marca."
            if self.brand_character_error:
                return self.brand_character_error
            if self.avatar_source == "ai" and not self.avatar_prompt.strip():
                return _NO_BRAND_CHARACTER
            if self.avatar_source == "image":
                if not self.avatar_image_key:
                    return _NO_BRAND_CHARACTER
                if not self.avatar_rights_confirmed:
                    return "Confirma que tienes derecho a animar esa imagen."
        if (
            self.brief_kind in ("avatar_video", "animated_avatar_video")
            and reads
            and not self.voice_id
        ):
            return "Elige la voz que va a leer el guion."
        return ""

    def _effective_topic(self) -> str:
        """What the piece is about: the ad image's scene is its whole brief (§ request
        2026-10-08), every other kind says it in «¿Qué quieres…?».

        m-24820836: the «copiar» reel reference is a BACKGROUND layer merged under the
        operator's foreground. The brand identity (the operator's context) takes priority
        over mimicking the reel's look, so the foreground is sent first and the replication
        guidance second."""
        if self.brief_kind == "static_flyer":
            return self.ad_scene_prompt.strip()
        user = self.brief_topic.strip()
        # only a clip that still edits the reel takes its guidance (defence in depth:
        # a stale context must never reach another kind's brief)
        replica = self.brief_kind == "clip" and has_reel_video(self.clip_videos)
        base = self.replication_context.strip() if replica else ""
        if not base:
            return user
        if not user:
            # fallback so the form still validates if the operator types nothing
            return base
        # foreground (brand identity) + background (reel structure) merged into one topic
        return f"{user}{_REPLICA_MARKER}{base}"

    def _logo_as_signature(self) -> bool:
        """«¿Dónde lo ponemos?» → «En una esquina, como firma», on a piece that places
        a logo in its images (a template's logo always goes in its slot)."""
        return (
            bool(self.brand_logo_key)
            and not self.brand_logo_in_scene
            and self.brief_kind not in ("template", "creator_script")
        )

    def _logo_placement_media(self) -> dict[str, object]:
        """«¿Dónde lo ponemos?» as `MediaInputs.brand_logo_placement` ("scene" |
        "signature", m-24820842): the owner's choice travels as a field, so the topic
        keeps only their words (it used to carry «Pon mi logo en una esquina, como
        firma.»; briefs stored that way still work, and `owner_topic` hides the line)."""
        if not self.brand_logo_key:
            return {}
        if self.brief_kind in ("template", "creator_script"):
            return {}  # a template's logo goes in its slot; a script has no images
        return {"brand_logo_placement": "signature" if self._logo_as_signature() else "scene"}

    def _user_topic_text(self) -> str:
        """The operator's own words — the FOREGROUND only, never the «copiar» background
        layer. «Potenciar con IA» rewrites only this, so the reel-reference structure stays
        intact and the merge in ``_effective_topic`` keeps the background underneath."""
        if self.brief_kind == "static_flyer":
            return self.ad_scene_prompt.strip()
        return self.brief_topic.strip()

    # -- the animated avatar's character, from the Brand Kit (§ request 2026-10-20) -----

    brand_character_loading: bool = False
    brand_character_error: str = ""
    #: What the summary calls it («El avatar de tu marca», «La mascota de tu marca…»).
    brand_character_label: str = ""

    @rx.event(background=True)
    async def load_brand_character(self) -> None:
        """The character the «Avatar animado» video animates: the Brand Kit's drawn
        avatar, else a mascot described from the kit (`creative_provider.brand_character`).
        No picker: the operator does not choose it here any more."""
        async with self:
            if self.brand_character_loading:
                return
            self.brand_character_loading = True
            self.brand_character_error = ""
        ids = await self._session_ids()
        try:
            found = (
                await asyncio.to_thread(brand_character, ids[0], ids[1]) if ids is not None else {}
            )
        except Exception as exc:  # noqa: BLE001 — the DB or R2: say so, never crash
            logger.warning("brand character failed: %s", type(exc).__name__)
            found = None
        async with self:
            self.brand_character_loading = False
            if found is None:
                self.brand_character_error = _DB_ERROR
                return
            if not found:
                self.brand_character_error = _NO_BRAND_CHARACTER
                self.brand_character_label = ""
                return
            self.brand_character_label = found.get("name", "")
            if found.get("source") == "image":
                # an image Qualify drew for the brand: its rights are the brand's own
                self.avatar_source = "image"
                self.avatar_image_key = found.get("key", "")
                self.avatar_image_name = found.get("name", "")
                self.avatar_rights_confirmed = True
                self.avatar_prompt = ""
            else:
                self.avatar_source = "ai"
                self.avatar_prompt = found.get("prompt", "")
                self.avatar_image_key, self.avatar_image_name = "", ""
                self.avatar_rights_confirmed = False

    # -- «Potenciar con IA» on the context (§ request 2026-10-20) -------------------------

    #: The rewrite is on its way.
    context_enhancing: bool = False
    context_enhance_error: str = ""
    #: Facts the model says it added that the operator never gave — shown to check.
    context_enhance_note: str = ""
    #: The operator's own text the versions were written from: «Volver a mi texto» puts
    #: it back ("" = no versions shown).
    context_before_enhance: str = ""
    #: m-25017274: the cards of the last press — `{"label", "text"}`, in approach order.
    context_versions: list[dict[str, str]] = []
    #: The card whose text is in the field (-1 = none: the original or an edit).
    context_choice: int = -1
    #: Every version shown since the original was set, for «Otra versión» (backend only).
    _context_shown: list[str] = []
    #: m-25017274 review: scene versions dropped for showing text in a press where none
    #: survived, and the text they were written from: the next press of that same text
    #: sends them as versions not to repeat (each retry is a paid call).
    _context_rejected: list[str] = []
    _context_rejected_for: str = ""
    #: Which run owns `context_enhancing`, and since when (backend only).
    _context_enhance_token: str = ""
    _context_enhance_started: float = 0.0

    def _settle_stuck_enhance(self) -> None:
        """UX review 2026-11-03: «Mejorando…» never spins forever. A run that died with
        the server (its token is gone) or that outlived the limit gives the button back,
        saying the text stayed as it was. Runs on page load and on every reconnect (both
        re-run the page's on_load) and before a new attempt."""
        if not self.context_enhancing:
            return
        alive = self._context_enhance_token in _ENHANCE_RUNNING
        fresh = time.time() - self._context_enhance_started < ENHANCE_TIMEOUT_SECONDS
        if alive and fresh:
            return
        self.context_enhancing = False
        self._context_enhance_token = ""
        self.context_enhance_error = _ENHANCE_TIMED_OUT

    def _own_enhance(self, token: str) -> bool:
        """The run `token` still owns the button: it switches it off and may write. A
        run settled meanwhile (`_settle_stuck_enhance`) or replaced writes nothing."""
        if self._context_enhance_token != token:
            return False
        self.context_enhancing = False
        self._context_enhance_token = ""
        return True

    def _set_context_text(self, text: str) -> None:
        """The context field of the chosen kind: the flyer's scene, else the topic."""
        if self.brief_kind == "static_flyer":
            self.ad_scene_prompt = text[:_SCENE_MAX_CHARS]
        else:
            self.brief_topic = text

    def _piece_label(self) -> str:
        """What the piece is, in the operator's words — for the AI and the summary."""
        if self.gen_category == "video":
            return VIDEO_TYPE_LABELS.get(self.brief_kind, "Avatar")
        if self.gen_category == "ad":
            return VIDEO_TYPE_LABELS["ad_video"]
        return _CATEGORY_TITLES.get(self.gen_category, KIND_LABELS.get(self.brief_kind, ""))

    def _forget_context_versions(self) -> None:
        """The cards, the original they came from and their notes go (another kind, a
        clean start): nothing of another field's text can come back."""
        self.context_before_enhance = ""
        self.context_versions = []
        self.context_choice = -1
        self._context_shown = []
        self._context_rejected = []
        self._context_rejected_for = ""
        self.context_enhance_note = ""
        self.context_enhance_error = ""

    def _in_context_round(self, field: str) -> bool:
        """The field still holds the original or an untouched card — of this press or of
        an earlier one of the same round: a new press asks for more versions of the same
        original instead of rewriting a rewrite."""
        if not self.context_versions or not self.context_before_enhance:
            return False
        return field == self.context_before_enhance.strip() or any(
            field == text.strip()
            for text in (
                *self._context_shown,
                *(version.get("text", "") for version in self.context_versions),
            )
        )

    @rx.event(background=True)
    async def enhance_context(self, again: bool = False) -> None:
        """«Mejorar mi texto» (m-25017274): three versions of the operator's context with
        the Brand Kit, the piece's «Datos clave», the publication's kind and format, no
        new facts (`context_ai`), shown as cards. The field is NOT touched: the operator's
        original stays in it until a card is chosen (`choose_context_version`), and
        «Volver a mi texto» brings it back. ``again`` («Otra versión»), or a press while
        the field still holds the original or a card, asks again from the ORIGINAL and
        sends every version shown so far so none is repeated. Free: no creación is
        consumed. A failure keeps the field and the cards as they were. Never longer than
        `ENHANCE_TIMEOUT_SECONDS`."""
        async with self:
            self._settle_stuck_enhance()
            if self.context_enhancing:
                return
            # m-24820836: enhance rewrites the FOREGROUND only — the operator's own
            # context — never the «copiar» reel-reference background layer. The merge in
            # ``_effective_topic`` puts the background back underneath at submit.
            field = self._user_topic_text()
            same_round = bool(self.context_versions and self.context_before_enhance) and (
                again or self._in_context_round(field)
            )
            text = self.context_before_enhance.strip() if same_round else field
            previous = (list(self._context_shown) if same_round else []) + (
                list(self._context_rejected) if self._context_rejected_for == text else []
            )
            previous = previous[-PREVIOUS_VERSIONS_SENT:]
            self.context_enhance_note = ""
            if len(text) < _ENHANCE_MIN_CHARS:
                self.context_enhance_error = _ENHANCE_TOO_SHORT
                return
            token = uuid4().hex
            _ENHANCE_RUNNING.add(token)
            self._context_enhance_token = token
            self._context_enhance_started = time.time()
            self.context_enhancing = True
            self.context_enhance_error = ""
            # no `_flush_phrase_drafts()` here: the phrase fields stay on screen on
            # this step, so a half-typed phrase turned into a chip would remain
            # visible in its field (live test 2026-11-03); submit and leaving the
            # step still capture it
            content_types = {opt.value: opt.label for opt in content_type_options()}
            form = {
                "text": text,
                "piece": self._piece_label(),
                "scene": self.brief_kind == "static_flyer",
                "product": self.brief_product_ref,
                "highlights": self._highlight_pairs(),
                "must_mention": self.brief_must_mention,
                "must_avoid": self.brief_must_avoid,
                "content_type": content_types.get(self.brief_content_type, ""),
                "format": _FORMAT_LABELS.get(self.effective_format, ""),
                "previous_versions": previous,
            }
        try:
            ids = await self._session_ids()
            if ids is None:
                async with self:
                    if self._own_enhance(token):
                        self.context_enhance_error = _NO_SESSION
                return
            try:
                proposal = await asyncio.wait_for(
                    asyncio.to_thread(
                        lambda: enhance_generator_context(ids[0], ids[1], **form)  # type: ignore[arg-type]
                    ),
                    timeout=ENHANCE_TIMEOUT_SECONDS,
                )
                # The provider normalizes its versions; do not strip requested symbols again.
                versions = [v for v in proposal.versions if len(v.text) <= PROPOSAL_MAX_CHARS]
                if not versions:
                    longest = max((len(v.text) for v in proposal.versions), default=0)
                    raise ContextTooLong(longest, PROPOSAL_MAX_CHARS)
            except ContextTooLong as exc:
                async with self:
                    if self._own_enhance(token):
                        self.context_enhance_error = str(exc)
                return
            except ContextNoUsableVersion as exc:
                # every version was dropped (a scene that showed text): the field stays,
                # «Tu texto quedó igual», and the next press is told not to repeat them
                logger.warning("context enhancement: no usable version (%s)", exc)
                async with self:
                    if self._own_enhance(token):
                        self.context_enhance_error = _ENHANCE_TIMED_OUT
                        if exc.rejected:
                            kept = (
                                self._context_rejected if self._context_rejected_for == text else []
                            )
                            self._context_rejected = [*kept, *exc.rejected][
                                -PREVIOUS_VERSIONS_SENT:
                            ]
                            self._context_rejected_for = text
                return
            except TimeoutError:
                logger.warning("context enhancement timed out after %ss", ENHANCE_TIMEOUT_SECONDS)
                async with self:
                    if self._own_enhance(token):
                        self.context_enhance_error = _ENHANCE_TIMED_OUT
                return
            except Exception as exc:  # noqa: BLE001 — no key, a refusal, the network: say so
                logger.warning("context enhancement failed: %s: %s", type(exc).__name__, exc)
                async with self:
                    if self._own_enhance(token):
                        self.context_enhance_error = _ENHANCE_FAILED
                return
            async with self:
                if not self._own_enhance(token):
                    return
                if self._user_topic_text() != field:
                    # typed over meanwhile: the operator's newer words win
                    self.context_enhance_error = _ENHANCE_STALE
                    return
                # the foreground only; the background layer is never part of the original
                self.context_before_enhance = text
                self.context_versions = [
                    {"label": _CONTEXT_APPROACH_LABELS.get(v.approach, ""), "text": v.text}
                    for v in versions
                ]
                # only the newest are ever sent back (`PREVIOUS_VERSIONS_SENT`)
                self._context_shown = [
                    *previous,
                    *(v.text for v in versions),
                    *proposal.rejected,  # dropped ones too: never asked for again
                ][-PREVIOUS_VERSIONS_SENT:]
                self._context_rejected = []
                self._context_rejected_for = ""
                self.context_choice = -1
                if proposal.added_facts:
                    self.context_enhance_note = _ENHANCE_ADDED_VERSIONS + "; ".join(
                        proposal.added_facts
                    )
        finally:
            _ENHANCE_RUNNING.discard(token)

    @rx.event
    def choose_context_version(self, index: int) -> rx.event.EventSpec | None:
        """A card: its text fills the field (scrolled into view, so the owner sees where
        it went); the original stays restorable."""
        if self.context_enhancing or not 0 <= index < len(self.context_versions):
            return None
        self._set_context_text(self.context_versions[index].get("text", ""))
        self.context_choice = index
        self.context_enhance_error = ""
        return _scroll_field_into_view(CONTEXT_FIELD_ID)

    @rx.event
    def undo_enhance_context(self) -> None:
        """«Volver a mi texto»: the operator's original back in the field. The cards
        stay, so another one can still be chosen."""
        if self.context_before_enhance:
            self._set_context_text(self.context_before_enhance)
        self.context_choice = -1
        self.context_enhance_error = ""

    @rx.var
    def context_is_original(self) -> bool:
        """The field holds the original the cards were written from."""
        return self._user_topic_text() == self.context_before_enhance.strip()

    @rx.var
    def context_chosen(self) -> int:
        """The card marked as chosen: only while the field still holds its text (an edit
        takes the mark away)."""
        index = self.context_choice
        if not 0 <= index < len(self.context_versions):
            return -1
        text = self.context_versions[index].get("text", "").strip()
        return index if self._user_topic_text() == text else -1

    @rx.var
    def context_text_edited(self) -> bool:
        """Cards are shown but the field holds neither the original nor a card: a press of
        «Mejorar mi texto» starts again from these new words."""
        return bool(self.context_versions) and not self._in_context_round(self._user_topic_text())

    # -- «Creaciones del mes» (CREAR-5, m-24848531): never money ------------------------

    #: The month's balance; -1 = no quota wired (the screens say nothing about it).
    creations_left: int = -1
    creations_quota: int = 0
    #: The day it renews, as the owner reads it («1 de noviembre»; "" = unknown).
    creations_renews: str = ""
    #: The month's videos (counted at approval) and vistas previas (at creation) —
    #: founder, 2026-10-24; a quota of 0 = none wired.
    videos_left: int = 0
    videos_quota: int = 0
    previews_left: int = 0
    previews_quota: int = 0
    #: m-24852129: what the live 90-day packs still bring, per counter, and the day the
    #: first of them expires as the owner reads it (included in the counters above).
    extra_left: int = 0
    extra_expires: str = ""
    extra_videos_left: int = 0
    extra_videos_expires: str = ""
    extra_previews_left: int = 0
    extra_previews_expires: str = ""

    def _exhausted(self, price: CreationPrice | None) -> str:
        """The counter at 0 that keeps the piece in the form from being created ("" =
        none): Crear is disabled and the ask-more block offered (m-24852129)."""
        if self.creations_left < 0 or price is None:
            return ""
        return exhausted_kind(
            weight=price.weight,
            videos=price.videos,
            creations_left=self.creations_left,
            videos_left=self.videos_left,
            video_quota=self.videos_quota,
            previews_left=self.previews_left,
            preview_quota=self.previews_quota,
        )

    def _exhausted_text(self, kind: str) -> str:
        quota = {
            EXHAUSTED_VIDEOS: self.videos_quota,
            EXHAUSTED_PREVIEWS: self.previews_quota,
        }.get(kind, self.creations_quota)
        return exhausted_text(kind, quota)

    @rx.var(cache=False)
    def gen_exhausted(self) -> str:
        """On the summary: which counter at 0 keeps this piece from being created —
        `creations`, `videos` or `previews` — or "" (m-24852129)."""
        if not self._on_summary():
            return ""
        if self._reel_plan_open():
            return ""  # UI-6: by parts it is `reel_exhausted`, under its reason
        return self._exhausted(self._creations_price())

    def _previews_short(self, price: CreationPrice) -> str:
        """What a video whose vistas previas the month cannot pay says ("" = it can).
        Its videos are not asked here: they are counted when the owner approves."""
        if self.creations_left < 0 or self.previews_quota <= 0 or price.videos <= 0:
            return ""
        if price.videos <= self.previews_left:
            return ""
        return previews_short_text(
            price.videos, self.previews_left, self.previews_quota, renews=self.creations_renews
        )

    def _not_enough_text(self, missing: int) -> str:
        """«Te faltan N…» plus what to do now: something simpler — only when anything is
        left at all — or wait until the quota renews (UX review 2026-10-23)."""
        return not_enough_creations_text(
            missing,
            quota=self.creations_quota,
            renews=self.creations_renews,
            advice=SHORT_ADVICE_SIMPLER if self.creations_left > 0 else "",
        )

    def _fit_duration(self) -> None:
        """A length the month no longer pays for is not left chosen: the longest one it
        still pays for is (UX review 2026-10-23, §4.4 values already filled in) — the
        presenter's and the clip's. A presenter starts on the length the owner last
        chose for one, when it is still offered (m-24851829)."""
        choices = self._duration_choices()
        if self._is_presenter() and self.presenter_duration in choices:
            self.media_duration = self.presenter_duration
        elif choices and self.media_duration not in choices:
            self.media_duration = choices[-1]
        clip = self._clip_duration_choices()
        if clip and self.clip_duration not in clip:
            self.clip_duration = clip[-1]

    def _is_presenter(self) -> bool:
        return is_presenter_request(self.brief_kind, self.video_engine)

    def _creations_price(self) -> CreationPrice | None:
        """What the piece in the form would use — the same rule the service charges
        with (`qualify_creative.creations`). None when the table does not price it."""
        kind = self.brief_kind
        clip = kind == "clip"
        return self._price_for(
            int(self.clip_duration or 5) if clip else int(self.media_duration or 30)
        )

    def _price_for(self, seconds: int) -> CreationPrice | None:
        """`_creations_price` at another length — what a duration control may offer. A
        clip is priced at ITS length (`clip_duration`, m-24851828), with its reference
        videos and sound as the brief will carry them."""
        kind = self.brief_kind
        clip = kind == "clip"
        slides = self.carousel_slides if kind == "carousel" else []
        animated = [s for s in slides if s.get("source") == "animated"]
        own = self.own_script.strip() if self.own_script_on and self._is_presenter() else ""
        try:
            return weight_for_request(
                kind,
                duration_seconds=seconds,
                video_engine=self.video_engine,
                own_script_chars=len(own),
                generated_slides=sum(1 for s in slides if s.get("source") == "generated"),
                animated_slide_seconds=tuple(int(s.get("seconds") or 5) for s in animated),
                animated_slide_references=tuple(
                    bool(s.get("reference_video_key")) for s in animated
                ),
                reference_videos=len(self.clip_videos) if clip else 0,
                audio=self.clip_audio if clip else False,
                # EF-06 (D3): the editor's video made here uses nothing of the month
                local=clip and self._clip_local(),
            )
        except (CreationNotOffered, ValueError):
            return None

    def _creations_problem(self) -> str:
        """Without enough creations nothing is created (\"\" = it can be paid)."""
        if self.creations_left < 0:
            return ""
        price = self._creations_price()
        if price is None:
            if self._is_presenter() and not (self.own_script_on and self.own_script.strip()):
                return _PRESENTER_LENGTHS
            return PRESENTER_TOO_LONG if self._is_presenter() else VIDEO_TOO_LONG
        exhausted = self._exhausted(price)
        if exhausted:
            return self._exhausted_text(exhausted)
        if price.weight > self.creations_left:
            return self._not_enough_text(price.weight - self.creations_left)
        return self._previews_short(price)

    @rx.var
    def creations_left_text(self) -> str:
        """«Te quedan 18 de 30 este mes» ("" with no quota)."""
        if self.creations_left < 0:
            return ""
        return creations_left_label(
            self.creations_left,
            self.creations_quota,
            self.videos_left,
            self.videos_quota,
            self.previews_left,
            self.previews_quota,
            extras=(
                self.extra_left,
                self.extra_expires,
                self.extra_videos_left,
                self.extra_videos_expires,
                self.extra_previews_left,
                self.extra_previews_expires,
            ),
        )

    @rx.var(cache=False)
    def gen_creations_notice(self) -> str:
        """On the summary, before Crear: what this piece uses and what would be left —
        the presenter's in the founder's words. "" when it cannot be paid (the problem
        above Crear says so) or with no quota."""
        if self.creations_left < 0 or not self._on_summary() or self._reel_plan_open():
            return ""  # UI-6: by parts, «Lo que usa de tu mes» says it
        price = self._creations_price()
        if price is None or price.weight > self.creations_left or self._previews_short(price):
            return ""
        if price.weight <= 0:
            # a generated video uses no creations: what it will use of the month's
            # video seconds once approved is said here too (VE-21 U1)
            return self._video_seconds_notice(price)
        video = self.brief_kind in ("clip", "avatar_video", "animated_avatar_video") or (
            self.gen_category == "ad"
        )
        return creations_use_notice(
            price.weight,
            self.creations_left,
            self.creations_quota,
            presenter=price.is_presenter,
            video=video,
        )

    @rx.var(cache=False)
    def video_seconds_notice(self) -> str:
        """Under «Duración» (VE-21 U1, m-24921139): what this video will use of the
        brand's month of video seconds once approved, at the length chosen now — the
        brand's own quota and balance (plan + packs). "" with no quota or no seconds."""
        if self.creations_left < 0:
            return ""
        return self._video_seconds_notice(self._creations_price())

    def _video_seconds_notice(self, price: CreationPrice | None) -> str:
        if price is None or price.video_seconds <= 0 or self.videos_quota <= 0:
            return ""
        return video_seconds_use_notice(price.video_seconds, self.videos_left, self.videos_quota)

    @rx.var(cache=False)
    def gen_presenter_fallback(self) -> str:
        """A presenter the month cannot pay, when a shorter one fits: the screen offers
        the longest that fits instead (CREAR-5 v2: under 25 left, the 15 s at 13; under
        13, the 10 s at 9; under 9, the 5 s at 5)."""
        if self.creations_left < 0 or not self._on_summary() or not self._is_presenter():
            return ""
        if self.own_script_on and self.own_script.strip():
            return ""  # its length is the script's: nothing to switch
        price = self._creations_price()
        if price is not None and price.weight <= self.creations_left:
            return ""
        fits = load_weights().longest_presenter_within(self.creations_left)
        if fits is None or self.media_duration == str(fits[0]):
            return ""
        return presenter_fallback_text(*fits)

    @rx.var
    def duration_choices(self) -> list[str]:
        """The lengths offered: a presenter is priced up to 30 s, and under a short
        month only the lengths it still pays for (CREAR-5) — at least the shortest."""
        return self._duration_choices()

    def _duration_choices(self) -> list[str]:
        """v2 (founder, 2026-10-24): a presenter is offered at 5, 10, 15 and 30 s only —
        the rows of the weights table; 45 and 60 s are never offered. An avatar on
        Seedance is a generated video: 5 or 10 s, charged in seconds of video (v3)."""
        table = load_weights()
        if self.brief_kind in ("avatar_video", "animated_avatar_video") and not (
            self._is_presenter()
        ):
            if table.videos is not None:
                return [str(s) for s in table.videos.offered_seconds]
            return list(DURATIONS)
        if not is_presenter_request(self.brief_kind, self.video_engine):
            return list(DURATIONS)
        lengths = [step.up_to for step in table.presenter_by_seconds]
        if self.creations_left >= 0:
            fits = [s for s in lengths if table.presenter(s) <= self.creations_left]
            lengths = fits or lengths[:1]
        return [str(s) for s in lengths]

    @rx.var
    def clip_duration_choices(self) -> list[str]:
        """A clip's lengths: 5 or 10 s; v3 (VE-21) charges each its own seconds at approval,
        and the month never narrows the choice (founder, 2026-10-24);
        when no video is left the summary says so."""
        return self._clip_duration_choices()

    def _clip_duration_choices(self) -> list[str]:
        if any(item.get("source") == "reel" for item in self.clip_videos):
            return ["5"]
        return list(CLIP_DURATIONS)

    @rx.event
    def use_short_presenter(self) -> None:
        """«Usar el más corto»: the longest presenter the month still pays for."""
        table = load_weights()
        fits = table.longest_presenter_within(max(self.creations_left, 0))
        self.media_duration = self.presenter_duration = str((fits or table.shortest_presenter)[0])
        self.create_error = ""

    async def _refresh_creations(self, tenant_id: UUID, brand_id: UUID) -> None:
        """Re-read the month's balance; never a reason to break the screen."""
        try:
            balance = await asyncio.to_thread(creations_balance, tenant_id, brand_id)
        except Exception as exc:  # noqa: BLE001 — the service still refuses what it cannot pay
            logger.warning("creations balance unreadable: %s", type(exc).__name__)
            return
        async with self:
            if balance is None:
                self.creations_left, self.creations_quota, self.creations_renews = -1, 0, ""
                self.videos_left, self.videos_quota = 0, 0
                self.previews_left, self.previews_quota = 0, 0
                self._set_extras((0, "", 0, "", 0, ""))
            else:
                (
                    self.creations_left,
                    self.creations_quota,
                    self.creations_renews,
                    self.videos_left,
                    self.videos_quota,
                    self.previews_left,
                    self.previews_quota,
                ) = balance[:7]
                self._set_extras(balance[7] if len(balance) > 7 else (0, "", 0, "", 0, ""))
                self._fit_duration()

    def _set_extras(self, extras: tuple[int, str, int, str, int, str]) -> None:
        (
            self.extra_left,
            self.extra_expires,
            self.extra_videos_left,
            self.extra_videos_expires,
            self.extra_previews_left,
            self.extra_previews_expires,
        ) = extras

    # -- «Resumen» (§ request 2026-10-20): every option's last view, where Generar is ------

    def _on_summary(self) -> bool:
        return self._gen_steps()[self._view_index()][0] == "review"

    @rx.var(cache=False)
    def gen_problem(self) -> str:
        """What still keeps Generar from running ("" = ready) — shown on the summary
        before the operator presses it. Uncached (it reads most of the form), so it is
        only worked out while the summary is on screen (review 2026-10-20)."""
        if not self._on_summary() or self._reel_plan_open():
            return ""  # UI-6: by parts, the reason is said under its buttons
        return self._form_problem()

    @rx.var(cache=False)
    def gen_summary(self) -> list[dict[str, str]]:
        """The summary's rows: `{label, value, index, view, href}` — `index` the view that
        edits it («Editar»), "" when it is not one of this option's views; `href` a link
        the value opens ("" = plain text). Empty off the summary view, like
        `gen_problem`."""
        if not self._on_summary():
            return []
        kind = self.brief_kind
        # UI-6: a video by parts shows what its parent takes, not a single clip's inputs
        parts = self._reel_plan_open()
        rows: list[dict[str, str]] = []

        def row(label: str, value: str, view: str = "", href: str = "", thumb: str = "") -> None:
            # CREAR-2: «Editar» goes to the step that holds the view
            base = view.partition(SHOW_MORE_SUFFIX)[0]
            step = (
                generator_step_of(self.gen_category, kind, base, editor=self._clip_idea_in_editor())
                if view
                else -1
            )
            index = str(step) if step >= 0 else ""
            rows.append(
                {
                    "label": label,
                    "value": value or "—",
                    "index": index,
                    "view": view if index else "",
                    "href": href,
                    # a picture beside the value (the logo: UX review 2026-11-03)
                    "thumb": thumb,
                }
            )

        row(
            "Qué creamos",
            reel_parts_vm.PARTS_PIECE_LABEL if parts else self._piece_label(),
            "avatar_type",
        )
        row("Producto", self.brief_product_ref if self.selected_product_id else "Sin producto")
        if parts:
            # «Editar» goes back to «Qué mostrar», where the parts are
            row("Partes", self.reel_parts_summary, "reference")
        if kind == "avatar_video":
            mode = self.human_avatar_mode
            presenter = (
                f"Personalizado: {self.human_avatar_prompt.strip()}"
                if mode == "custom"
                else {"female": "Mujer", "male": "Hombre"}.get(mode, mode)
            )
            row("Presentador", presenter, "presenter")
        if kind == "animated_avatar_video":
            character = (
                "Cargando tu marca…"
                if self.brand_character_loading
                else self.brand_character_label or self.brand_character_error
            )
            row("Personaje", character)  # the Brand Kit's: nothing to edit here
        if kind in ("avatar_video", "animated_avatar_video") and self.video_engine == "omnihuman":
            voice = next((v["name"] for v in self.voice_options if v["id"] == self.voice_id), "")
            row("Voz", voice or "La de tu marca", "presenter" if kind == "avatar_video" else "")
        if self.gen_category in ("video", "ad"):
            # an avatar's reference is in «Guion y fondo» since 2026-10-20
            # behind step 1's «Más opciones» for an avatar (UX review, N6)
            where = "details" + SHOW_MORE_SUFFIX if self.gen_category == "video" else "reference"
            row("Video de referencia", self.reference_video_name or "Ninguno", where)
        if kind == "clip" and not parts:
            first, last = self.clip_first_frame_name, self.clip_last_frame_name
            row(
                "Referencias",
                clip_references_text(
                    images=len(self.clip_images),
                    videos=len(self.clip_videos),
                    audios=len(self.clip_audios),
                ),
                "reference",
            )
            frames = " → ".join(name for name in (first, last) if name)
            row("Abre y cierra", frames or "Desde la descripción", "reference")
            if self._clip_reference_items():
                row("Fotos del medio", _CLIP_MIDDLE_NOTE, "reference")
            if has_reel_video(self.clip_videos):
                # m-24820842: what the replica does with the original's texts
                row(
                    "Textos del video",
                    REPLICA_TEXT_ON if self.replication_brand_text else REPLICA_TEXT_OFF,
                    "reference",
                )
        if kind == "carousel":
            names = {"generated": "Imagen", "animated": "Video", "stock": "Video de inspiración"}
            slides = " · ".join(
                f"{n}. {names.get(slide.get('source', ''), 'De una publicación')}"
                for n, slide in enumerate(self.carousel_slides, 1)
            )
            row("Diapositivas", slides or "Sin diapositivas", "details")
        if kind == "static_flyer":
            row(
                "Fotos",
                flyer_photos_text(
                    background=bool(self.media_background_key),
                    products=len(self._product_keys_in("static_flyer")),
                ),
                "details",
            )
        if kind == "template":
            row("Fotos", str(self.template_photo_count), "details")
        if kind in (
            "avatar_video",
            "animated_avatar_video",
            "static_flyer",
            "template",
            "carousel",
            "clip",
        ):
            asset = self._brand_asset(self.brand_logo_key) if self.brand_logo_key else None
            others = [self._brand_asset(key) for key in self.brand_logo_reference_keys]
            row(
                "Recursos de tu marca",
                brand_resources_text(
                    logo_label=(asset.get("label") or "Logo")
                    if asset is not None
                    else ("Logo" if self.brand_logo_key else ""),
                    other_logos=len(self.brand_logo_reference_keys),
                    elements=len(self.brand_element_keys),
                    other_logo_labels=tuple(
                        (other.get("label") or "") if other is not None else "" for other in others
                    ),
                ),
                "reference"
                if kind == "clip"
                else "details" + SHOW_MORE_SUFFIX
                if self.gen_category == "video"
                else "details",
                thumb=(asset.get("view") or "") if asset is not None else "",
            )
            if kind != "template" and self.brand_logo_key:
                # repeats the owner's «¿Dónde lo ponemos?» (UX review 2026-11-03)
                row(
                    "Dónde irá tu logo",
                    logo_placement_text(kind, in_scene=self.brand_logo_in_scene),
                    "reference"
                    if kind == "clip"
                    else "details" + SHOW_MORE_SUFFIX
                    if self.gen_category == "video"
                    else "details",
                )
        content_type = dict((opt.value, opt.label) for opt in content_type_options()).get(
            self.brief_content_type, ""
        )
        local = kind == "clip" and not parts and self._clip_local()
        length = (
            f" · {self.media_duration} s"
            if kind == "creator_script"
            # B6: the editor's video lasts what its timeline lasts, not «Duración»'s
            else f" · {self.clip_edit_seconds} s"
            if local
            else f" · {self.clip_duration} s"
            if kind == "clip" and not parts
            else ""
        )
        row(
            "Publicación",
            f"{content_type} · {_FORMAT_LABELS.get(self.effective_format, '')}{length}",
            "channel",
        )
        if kind == "clip" and not local:
            # its own row: «Editar» opens step 3's «Más opciones», where the switch is
            # (UX review 2026-10-24, N2/N6). B6: the editor's video is silent — no row
            row(
                "Sonido",
                "Con sonido" if self.clip_audio else "Sin sonido",
                "channel" + SHOW_MORE_SUFFIX,
            )
            row(
                "Subtítulos",
                CLIP_SUBTITLES_SUMMARY if self.clip_subtitles else "Sin subtítulos",
                "channel" + SHOW_MORE_SUFFIX,
            )
        facts = " · ".join(f"{name}: {fact}" for name, fact in self._highlight_pairs())
        # m-25026509: the price the answer hid is said, never shown as «Ninguno»
        empty = AUDIENCE_SUMMARY_NO_PRICE if self._price_hidden_by_audience() else "Ninguno"
        row("Datos clave", facts or empty, "rules")
        if self.brief_must_mention.strip():
            row("Debe mencionar", self.brief_must_mention.strip(), editor_idea_vm.MENTION_VIEW)
        if self.brief_must_avoid.strip():
            row("Debe evitar", self.brief_must_avoid.strip(), editor_idea_vm.AVOID_VIEW)
        if self.clip_audience_level():
            # m-25026509: an optional answer, listed only when given (like «Debe evitar»)
            row(
                AUDIENCE_SUMMARY_LABEL,
                dict(audience_options()).get(self.clip_audience_level(), ""),
                # ED-06: in the editor its «Editar» goes to its own selector
                "topic" + SHOW_MORE_SUFFIX if self._clip_idea_in_editor() else "topic",
            )
        replica = kind == "clip" and has_reel_video(self.clip_videos)
        if kind == "static_flyer":
            row("Escena", self._effective_topic() or "Falta: es lo único obligatorio", "topic")
        elif replica and self.replication_context.strip():
            # live test 2026-11-03: the owner's own words only — the replica's guidance is
            # the app's, sent as before but never shown as if the owner had written it
            row("Contexto", self.brief_topic.strip() or REPLICA_OWN_TOPIC_EMPTY, "topic")
        else:
            row(
                # ED-06 (UX review): with the editor, the general panel's own name
                editor_idea_vm.PANEL_TITLE if self._clip_idea_in_editor() else "Contexto",
                self._effective_topic() or "Falta: es lo único obligatorio",
                "topic",
            )
        if replica and self.source_reel:
            row(
                "Basado en el reel",
                source_reel_text(self.source_reel),
                href=source_reel_href(self.source_reel),
            )
        row("Campaña", self._campaign_summary(), "campaign")
        return rows

    def _details_problem(self) -> str:
        """The wizard's kind step: the ad's scene, or the operator's own script. The
        ad's photos are optional (§ 2026-10-12)."""
        if self.brief_kind == "static_flyer" and not self.ad_scene_prompt.strip():
            return _SCENE_REQUIRED
        if self.kind_is_video and self.own_script_on and not self.own_script.strip():
            return "Escribe tu guion o apaga «Escribir mi propio guion»."
        if self.brief_kind == "template" and self.template_photo_count < _TEMPLATE_MIN_PHOTOS:
            return _TEMPLATE_PHOTO_REQUIRED
        if self.brief_kind == "carousel":
            if len(self.carousel_slides) != _GALLERY_SLIDES:
                return f"Un carrusel tiene {_GALLERY_SLIDES} diapositivas."
            if self._video_slides() > _GALLERY_MAX_VIDEOS:
                return "Un carrusel lleva como máximo 1 video."
        return ""

    def _form_problem(self) -> str:
        """The first thing the form still lacks, in the order of its sections — what
        Generar says above its button ("" when it may generate)."""
        if not self._effective_topic():
            return _SCENE_REQUIRED if self.brief_kind == "static_flyer" else _TOPIC_REQUIRED
        return self._kind_problem() or self._campaign_problem() or self._creations_problem()

    @rx.event
    def toggle_rules(self) -> None:
        self.rules_open = not self.rules_open

    @rx.event
    def toggle_campaign_open(self) -> None:
        self.campaign_open = not self.campaign_open

    @rx.event
    def toggle_show_more(self) -> None:
        self.show_more_open = not self.show_more_open

    def _media_inputs(self) -> dict[str, object]:
        kind = self.brief_kind
        if kind == "clip":
            media = self._clip_media()
            if self._reel_plan_open():
                images = self._parts_images()
                media["clip_image_keys"] = [item["key"] for item in images]
                media["clip_image_roles"] = [item.get("role") or "product" for item in images]
            return media
        takes_images = kind != "creator_script"
        # the ad image sends whichever photos were uploaded; its mode says which
        is_ad = kind == "static_flyer"
        is_template = kind == "template"
        takes_background = takes_images and not is_template
        takes_products = takes_images
        product_keys = self._product_keys_in(kind) if takes_products else []
        media: dict[str, object] = {
            # «Ad» (the «Video publicitario») renders the template's video in the chosen
            # format, «Plantilla» its still (§ 2026-10-13; «Ad» since 2026-10-14)
            **({"template_video": self.gen_category == "ad"} if is_template else {}),
            # Clip and Ad's reference clip (§ 2026-10-14), kept on the brief
            "reference_video_key": (
                self.reference_video_key or None
                if self.gen_category in _SINGLE_REFERENCE_CATEGORIES
                else None
            ),
            "duration_seconds": int(self.media_duration),
            "background_key": self.media_background_key or None if takes_background else None,
            "product_keys": product_keys,
            # where the product came from (catalog or inspiration) — provenance, not a
            # permission: the licence guard lets stock product photos through either way
            "product_source": self.product_source,
            "carousel": self.media_carousel and self.carousel_allowed and takes_products,
            # «Recursos de tu marca» (§ 2026-10-06): apart from the background/products;
            # never for a real creator's script, which does not offer them (2026-10-08)
            "brand_logo_key": (self.brand_logo_key or None) if takes_images else None,
            "brand_logo_in_scene": True,
            **self._logo_placement_media(),
            "brand_logo_reference_keys": (
                list(self.brand_logo_reference_keys) if takes_images and not is_template else []
            ),
            "brand_element_keys": (
                list(self.brand_element_keys) if takes_images and not is_template else []
            ),
        }
        if kind in REF_LIST_KINDS and product_keys:
            # m-24985141 round 11: «Producto» / «Estilo» of the single list
            media["product_image_roles"] = self._product_image_roles(product_keys)
        if is_ad:
            media["ad_mode"] = self._ad_mode()
            media["scene_prompt"] = self.ad_scene_prompt.strip()
        if kind == "carousel":
            # round 12: «Tus fotos» shared out among the slides (`_carousel_brief_slides`)
            photos, roles, slides = self._carousel_brief_slides(bool(media["background_key"]))
            media.update(product_keys=photos, slides=slides, closing_slide=self.carousel_closing)
            if photos:
                media["product_image_roles"] = roles
            else:
                media.pop("product_image_roles", None)
            media["source_pins"] = self._pinterest_media_sources(media)
            return media
        if kind in ("avatar_video", "animated_avatar_video"):
            media["video_engine"] = self.video_engine
            if self.own_script_on:
                media["own_script"] = self.own_script.strip()
            if self.video_engine == "omnihuman":
                # the voice that reads it: "brand" or a public one (§ 2026-10-16), and the
                # subtitles of what it says — OmniHuman's only (m-24828920)
                media["voice_id"] = self.voice_id
                media["subtitles"] = self.media_subtitles
            # no library: the presenter is described (§ 2026-10-07) or the operator's image
            if kind == "avatar_video":
                described = (
                    self.human_avatar_prompt.strip()
                    if self.human_avatar_mode == "custom"
                    else _PRESENTERS.get(self.human_avatar_mode, "")
                )
                media.update(avatar_source="ai", avatar_prompt=described)
                media["source_pins"] = self._pinterest_media_sources(media)
                return media
            media["avatar_source"] = self.avatar_source
            if self.avatar_source == "ai":
                media["avatar_prompt"] = self.avatar_prompt.strip()
            else:
                media.update(
                    avatar_image_key=self.avatar_image_key,
                    avatar_rights_confirmed=self.avatar_rights_confirmed,
                )
            media["source_pins"] = self._pinterest_media_sources(media)
            return media
        media["source_pins"] = self._pinterest_media_sources(media)
        return media

    def _reset_media_inputs(self) -> None:
        self._clear_reel_edit()
        self._reel_video_seconds = {}
        self._reel_removed = []
        self._reel_removed_before = []
        self.reel_parts_notice = ""
        self._pinterest_context_epoch += 1
        self.gallery_pick_note = ""
        self._clip_posters = {}
        # m-25188444: the reels' guides are read again (a stored copy may be purged)
        self._clip_ai_guides = {}
        self._clip_ai_guides_tenant = ""
        self._clip_frame_strips = {}
        self._clip_strip_watch = ""  # a reader still running stops
        self._clip_strip_beat = 0.0
        self._clip_strip_keys = ""
        self._clip_strip_done_keys = ""
        self._clip_strip_done_at = 0.0
        self.source_pins = []
        self.clear_product()
        self.brand_logo_key = ""
        self.brand_logo_in_scene = True
        self.brand_logo_reference_keys = []
        self.brand_element_keys = []
        self.brand_resources_notice = ""
        self.media_background_key = ""
        self.media_background_name = ""
        self.ref_roles = {}
        self.ref_role_note = ""
        self.ref_order = []
        self._forget_own_hits()
        self.media_product_keys = []
        self.media_product_names = []
        self.media_carousel = False
        self.carousel_slides = _default_slides()
        self.carousel_closing = False
        self.carousel_selected = 0
        self.carousel_adding = False
        self.piece_picker_open = False
        self.avatar_prompt = ""
        self.human_avatar_prompt = ""
        self.ad_scene_prompt = ""
        self._forget_context_versions()  # the scene's cards go with the scene
        self.avatar_image_key = ""
        self.avatar_image_name = ""
        self.avatar_rights_confirmed = False
        self.brand_character_label = ""
        self.brand_character_error = ""
        self.reference_video_key = ""
        self.reference_video_name = ""
        self.source_reel = {}
        self._forget_ideas_origin()
        self.replication_brand_text = False
        self.clip_first_frame_key = ""
        self.clip_first_frame_name = ""
        self.clip_last_frame_key = ""
        self.clip_last_frame_name = ""
        self.clip_images = []
        self.clip_videos = []
        self.clip_sequence = []
        self.clip_audios = []
        self._clear_clip_notes()
        self.clip_audio = True
        self.clip_subtitles = False
        self.clip_duration = "5"
        self._reset_clip_editor()

    @rx.event
    def select_route(self, key: str) -> None:
        for option in self.route_options:
            if option.key == key and option.enabled:
                self.selected_route = key
                self.upload_error = ""
                return

    @rx.event
    async def handle_photo_upload(self, files: list[rx.UploadFile]) -> None:
        """Receive the FROM_UPLOAD photo. FOREGROUND on purpose (Reflex forbids
        background handlers that receive uploads). The file lands under a
        tenant-namespaced key — the logout-hygiene rule of §6."""
        if not files:
            return
        auth = await self.get_state(AuthState)
        tenant_id = tenant_uuid(auth.session_tenant_id)
        if tenant_id is None:
            self.upload_error = _NO_SESSION
            return
        upload = files[0]
        name = safe_upload_name(upload.name or "photo")  # PR #100 review, as above
        try:
            key = await save_upload(tenant_id, upload, name)  # CM-9: R2, once
        except UploadNotKept as exc:
            self.upload_error = refusal_text(exc, name)
            return
        except Exception:
            self.upload_error = _UPLOAD_FAILED
            return
        self.staged_media_key = key
        self.staged_media_name = name
        self.upload_error = ""

    @rx.event(background=True)
    async def submit_brief_form(self) -> AsyncIterator[rx.event.EventSpec]:
        """/create's form: the image route picked in the accordion."""
        async with self:
            if self.is_submitting:
                return
            if not self.brief_topic.strip():
                self.create_error = _TOPIC_REQUIRED
                return
            if self.selected_needs_upload and not self.staged_media_key:
                self.create_error = _UPLOAD_REQUIRED
                return
            self.is_submitting = True
            self.create_error = ""
            self._flush_phrase_drafts()
            form = {
                "objective": self.brief_objective,
                "content_type": self.brief_content_type,
                "topic": self.brief_topic,
                "product_ref": self.brief_product_ref,
                "intent": self.brief_intent,
                "image_route": self.selected_route,
                "source_media_key": self.staged_media_key,
                "must_mention": self.brief_must_mention,
                "must_avoid": self.brief_must_avoid,
            }
        draft_id = await self._create_draft(form)
        if draft_id is not None:
            async with self:
                self.brief_topic = ""
                self._forget_context_versions()  # nor its cards and «Ver otras versiones»
                self.replication_context = ""
                self.source_reel = {}
                self._forget_ideas_origin()
                self.replication_brand_text = False
                self.staged_media_key = ""
                self.staged_media_name = ""
            yield rx.redirect(f"/drafts/{draft_id}")

    @rx.event(background=True)
    async def submit_generator_form(self) -> AsyncIterator[rx.event.EventSpec]:
        """The content generator on /signals (`content_generator.py`): the content kind
        and its inputs; the image route is derived from them
        (`creative_provider.submit_brief`)."""
        async with self:
            if self.is_submitting or self.gen_generating:
                return
            problem = self._form_problem()
            if problem:
                self.create_error = problem
                return
            self.is_submitting = True
            self.create_error = ""
            # the text is this piece's now: no «viene de tu publicación anterior» notice
            self.carried_text_kind = ""
            self._flush_phrase_drafts()
            form = self._generator_form()
            # m-25112921: a Clip with AI parts and/or avatars goes to the server in ONE call
            # (`submit_clip_blocks_brief`): both are checked and charged before anything is
            # written. Without either it is the plain brief, exactly as before.
            placements = self._clip_avatar_placements()
            blocks_call = bool(placements) or bool(self._clip_ai_tokens())
            price_edit = self._price_edit_snapshot()
            template_form = self._template_form() if self.brief_kind == "template" else None
            campaign = (self.gen_campaign, self.gen_campaign_new_name, self.gen_campaign_new_color)
        # A template the router cannot make from what the piece has is said here, before
        # anything is created (it used to be checked on «¿Todo listo?»).
        if template_form is not None:
            blocker = await self._template_blocker(template_form)
            if blocker:
                async with self:
                    self.is_submitting = False
                    self.create_error = _TEMPLATE_BLOCKED + blocker
                return
        yield CreativeState.preview_prompt  # the prompt it sends, in the console
        # ask once for the browser's notifications, so the piece can say "listo" even
        # when the operator went to another tab meanwhile (§ request 2026-10-09)
        yield rx.call_script(_ASK_NOTIFICATIONS_JS)
        # m-24971284: «Crear» stays busy until the result shows — `_create_draft` keeps
        # the flag on success, and every exit below clears it (a refusal already did).
        try:
            draft_id = await self._create_draft(
                form,
                keep_submitting=True,
                submit=submit_clip_blocks_brief if blocks_call else None,
                submit_options={"avatar_blocks": placements} if blocks_call else None,
            )
            if draft_id is None:
                return
            campaign_notice = await self._assign_gen_campaign(draft_id, campaign)
            if campaign_notice is not None:
                yield campaign_notice
            # The piece shows below the form, on the same page (§ request 2026-10-08).
            async with self:
                self.generator_view = "result"
                self.gen_draft_id = str(draft_id)
                self.gen_price_note = ""
                self.gen_price_ok = False
                self._price_pending = (
                    {**price_edit, "draft_id": str(draft_id)} if price_edit else {}
                )
                self.gen_draft = None
                self.gen_variant = 0
                self.gen_slide = 0
                self.gen_timed_out = False
                self.is_submitting = False
        finally:
            async with self:
                self.is_submitting = False
        yield CreativeState.poll_generator
        yield settle_step()

    def _generator_form(self) -> dict[str, object]:
        """The generator's brief as `creative_provider.build_brief` takes it — what
        Generar submits and what «¿Todo listo?» previews (caller holds the lock)."""
        level = self.clip_audience_level()
        return {
            # m-25026509: the reader the owner picked sets the objective; none keeps it
            "objective": objective_for_level(level, self.brief_objective),
            "awareness_level": level or None,
            "content_type": self.brief_content_type,
            "topic": self._effective_topic(),
            "product_ref": self.brief_product_ref,
            "intent": self.brief_intent,
            "image_route": "",
            "source_media_key": "",
            "must_mention": self.brief_must_mention,
            "must_avoid": self.brief_must_avoid,
            "highlights": self._highlight_pairs(),
            "kind": self.brief_kind,
            "media": self._media_inputs(),
            "content_format": self.effective_format,
            "variants_requested": _SCRIPT_OPTIONS if self.brief_kind == "creator_script" else 1,
        }

    @rx.event(background=True)
    async def preview_prompt(self) -> None:
        """On Generar: the copy prompt it sends, printed to the console
        (`trace.copy_prompt`, § request 2026-10-06) — nothing is created or spent. Only a
        debugging aid: any failure is logged and the screen is left alone."""
        ids = await self._session_ids()
        if ids is None:
            return
        tenant_id, brand_id, _ = ids
        async with self:
            form = self._generator_form()
        try:
            await asyncio.to_thread(lambda: preview_brief_prompt(tenant_id, brand_id, **form))
        except Exception as exc:  # a preview must never break the generator
            logger.warning("prompt preview failed: %s: %s", type(exc).__name__, exc)

    def _template_form(self) -> dict[str, object]:
        """What `template_blocker` needs to judge the template (caller holds the lock)."""
        return {
            "content_type": self.brief_content_type,
            "product_ref": self.brief_product_ref,
            "product_keys": list(self._media_inputs()["product_keys"]),  # type: ignore[arg-type]
            "source_media_key": self.staged_media_key,
            "content_format": self.effective_format,
        }

    async def _template_blocker(self, form: dict[str, object]) -> str:
        """Whether the router's template can be made from what the piece has — what
        «¿Cómo la hacemos?» used to say. A check that cannot run blocks nothing: the
        draft then says what failed. Called outside the state lock."""
        ids = await self._session_ids()
        if ids is None:
            return ""
        try:
            return await asyncio.to_thread(lambda: template_blocker(ids[0], ids[1], **form))
        except Exception as exc:  # noqa: BLE001 — the render either works or says why
            logger.warning("template check failed: %s", type(exc).__name__)
            return ""

    async def _create_draft(
        self,
        form: dict[str, object],
        *,
        keep_submitting: bool = False,
        submit: Callable[..., UUID] | None = None,
        submit_options: dict[str, Any] | None = None,
    ) -> UUID | None:
        """Create the draft from a form — shared by both forms. Must be called outside
        the state lock, with `is_submitting` already set; clears it either way and
        leaves the reason in `create_error` when nothing was created.
        ``keep_submitting`` leaves it set on success, for a caller that still has work
        before the result shows and clears it itself (m-24971284). `submit` is the
        provider that creates it — `submit_parts_brief` for a video by parts (UI-6),
        with `submit_options`."""
        options = submit_options or {}
        submit = submit or submit_brief  # looked up now: tests replace `submit_brief`
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.is_submitting = False
                self.create_error = _NO_SESSION
            return None
        tenant_id, brand_id, user_id = ids
        from qualify_api.creative.local_cap import LocalDailyCapReached
        from qualify_api.creative.video_pipeline.recipe import RecipeRefused

        try:
            draft_id = await asyncio.to_thread(
                lambda: submit(tenant_id, brand_id, user_id, **options, **form)
            )
        except PartsPreviewsShort as exc:
            # UI-6: the vistas previas read just before do not reach — nothing created.
            # The refreshed counters put the reason (and «Volver al paso 2») beside the
            # buttons; only when they still do not show it is it said as an error.
            await self._refresh_creations(tenant_id, brand_id)
            async with self:
                self.is_submitting = False
                review = self._reel_review() if self._reel_review_open() else None
                shown = (
                    ""
                    if review is None
                    else review.first_reason
                    if exc.parts == 1
                    else review.all_reason
                )
                if not shown:
                    self.create_error = reel_parts_vm.previews_short_reason(
                        exc.parts,
                        exc.use.left,
                        exc.use.quota,
                        renewal_day_label(exc.use.renews_on),
                    )
            return None
        except BrandNotReady:
            async with self:
                self.is_submitting = False
                self.create_error = _BRIEF_NOT_READY
            return None
        except RouteBlockedByPolicy as exc:
            async with self:
                self.is_submitting = False
                self.create_error = route_blocked_text(exc.detail)
            return None
        except NotEnoughCreations as exc:
            # CREAR-5: the month cannot pay — nothing was created
            await self._refresh_creations(tenant_id, brand_id)
            async with self:
                self.is_submitting = False
                self.create_error = (
                    self._not_enough_text(exc.missing)
                    if exc.missing
                    else previews_short_text(
                        exc.previews,
                        exc.previews_left,
                        self.previews_quota,
                        renews=self.creations_renews,
                    )
                )
            return None
        except CreationNotOffered:
            async with self:
                self.is_submitting = False
                self.create_error = PRESENTER_TOO_LONG if self._is_presenter() else VIDEO_TOO_LONG
            return None
        except LocalDailyCapReached as exc:
            # EF-15: today's videos made with the owner's photos and videos are spent —
            # its own sentence, before the generic `ValueError` line below
            async with self:
                self.is_submitting = False
                self.create_error = exc.text
            return None
        except RecipeRefused as exc:
            # B6 (m-25048789): the backend refused the editor's video before anything was
            # written or charged — under 3 s or over 60 s says its seconds (EF-06 option
            # A), the queue off says so; any other piece keeps the generic line. Only the
            # Clip made here, or a problem of the whole piece (no `part`), is told in the
            # editor's words: a part of a video by parts out of 3–60 s is not «tu video»
            logger.warning("recipe refused: %s", ", ".join(p.code for p in exc.problems)[:300])
            async with self:
                self.is_submitting = False
                local = self._clip_local()
                # ED-13: a text «Abajo» under the subtitles is said in the editor's words
                # whatever part it is in
                subs = clip_texts_vm.SUBTITLES_CODE
                mine = [p for p in exc.problems if local or p.part is None or p.code == subs]
                codes = [p.code for p in mine]
                seconds = next(
                    (p.duration_s for p in mine if p.code == "local_length_out_of_range"),
                    None,
                )
                ours = local or bool(
                    {
                        "local_unavailable",
                        "local_length_out_of_range",
                        "segment_source_too_long",
                        subs,
                    }
                    & set(codes)
                )
                segments = self._clip_edit_recipe().segments if local else ()
                self.create_error = (
                    clip_editor_vm.refusal_line(
                        codes, seconds, segments, speed_offered=self._clip_fast_allowed()
                    )
                    if ours
                    else _BRIEF_INVALID
                )
            return None
        except ClipAvatarRefused as exc:
            # m-25112921: an avatar (or an AI part beside one) refused before anything was
            # written or paid, today's cap included — its owner words, never `str(exc)`
            logger.warning("clip blocks refused: %s", exc.code)
            await self._refresh_creations(tenant_id, brand_id)
            async with self:
                self.is_submitting = False
                self.create_error = exc.owner_message
            return None
        except (PartsUnavailable, PartsOverBudget) as exc:
            # the generation queue is off, or the team's cap cannot pay the parts: nothing
            # was written (the server's own words)
            async with self:
                self.is_submitting = False
                self.create_error = exc.text
            return None
        except (ValidationError, ValueError) as exc:
            # the validators' messages only — never `input_value`, which holds the form
            why = (
                "; ".join(str(e.get("msg", "")) for e in exc.errors())
                if isinstance(exc, ValidationError)
                else str(exc)
            )
            logger.warning("brief refused: %s", why[:300])
            async with self:
                self.is_submitting = False
                # live test 2026-11-03: a scene plan's refusal is written for the owner
                # (what to change, in Spanish) — say it instead of the generic line
                # `prepare_new_brief` re-raises a scene plan's refusal as a
                # BrandReferenceError: its `detail` is owner-facing Spanish too
                self.create_error = (
                    str(exc)
                    if isinstance(exc, ScenePlanError)
                    else exc.detail
                    if isinstance(exc, BrandReferenceError)
                    else _BRIEF_INVALID
                )
            return None
        except SQLAlchemyError as exc:
            logger.error("submit brief failed: %s", type(exc).__name__)
            async with self:
                self.is_submitting = False
                self.create_error = _DB_ERROR
            return None
        if not keep_submitting:
            async with self:
                self.is_submitting = False
        await self._refresh_creations(tenant_id, brand_id)
        return draft_id

    # -- /drafts ------------------------------------------------------------

    @rx.event(background=True)
    async def load_drafts(self) -> None:
        async with self:
            self.drafts_loading = True
            self.drafts_error = ""
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.drafts_loading = False
                self.drafts_error = _NO_SESSION
            return
        tenant_id, brand_id, _ = ids
        try:
            # Through the service: its listing runs the reaper first (§7.4).
            data = await asyncio.to_thread(list_drafts, tenant_id, brand_id)
        except SQLAlchemyError as exc:
            logger.error("drafts load failed: %s", type(exc).__name__)
            async with self:
                self.drafts_loading = False
                self.drafts_error = _DB_ERROR
            return
        async with self:
            self.drafts = list(data)
            self.drafts_loading = False

    # -- /drafts/[draft_id] (HITL #2) ----------------------------------------

    def _poll_on_screen(self, polling_id: str) -> bool:
        """m-25016656: the polled draft is on screen — its own page, or a page with no
        draft route (the generator). Never another draft's URL whose read failed."""
        if self._polling_draft_id != polling_id:
            return False
        return getattr(self, "draft_id", "") == "" or str(self._route_draft_id()) == polling_id

    def _route_draft_id(self) -> UUID | None:
        """The dynamic route arg, parsed. Refuses junk rather than querying with it."""
        raw = getattr(self, "draft_id", "")
        try:
            return UUID(str(raw))
        except (ValueError, AttributeError):
            return None

    def _apply_detail(self, vm: DraftVM) -> None:
        keep_edit = (
            self.edit_mode
            and self.draft is not None
            and self.draft.draft_id == vm.draft_id
            and any(v.variant_id == self.selected_variant_id for v in vm.variants)
        )
        if self.draft is None or self.draft.draft_id != vm.draft_id:
            self.draft_slide = 0  # another draft opens on its first slide
            self.edit_saving = False
            self.edit_conflict = False
            self._edit_revision = None
        self.draft = vm
        current = {v.variant_id for v in vm.variants}
        if self.selected_variant_id not in current:
            self.selected_variant_id = vm.variants[0].variant_id if vm.variants else ""
        if not keep_edit:
            self._fill_edit_fields()

    version_loading: bool = False

    @rx.event(background=True)
    async def view_version(self, requested_version_id: str) -> None:
        async with self:
            if self.version_loading or self.edit_saving or self.edit_mode:
                return
            draft_id = self._route_draft_id()
            version_id = tenant_uuid(requested_version_id)
            if draft_id is None or (requested_version_id and version_id is None):
                return
            self.version_loading = True
            self.action_error = ""
            context = await self._edit_login_context()
        try:
            ids = await self._session_ids()
            if ids is None:
                return
            vm = await asyncio.to_thread(
                preview_draft_version if version_id else draft_detail,
                ids[0],
                draft_id,
                *([version_id] if version_id else []),
            )
            if vm is None:
                raise UnknownDraft(str(draft_id))
            async with self:
                if (
                    self._route_draft_id() == draft_id
                    and await self._edit_login_context() == context
                ):
                    self.edit_mode = False
                    self.just_approved = False
                    self.draft_slide = 0
                    self._apply_detail(vm)
            await self._load_approval_videos(
                ids[0], draft_id, version_id if vm.viewing_previous_version else None
            )
        except UnknownDraft:
            async with self:
                self.action_error = _DRAFT_GONE
        except (ValueError, SQLAlchemyError) as exc:
            async with self:
                self.action_error = str(exc) if isinstance(exc, ValueError) else _DB_ERROR
        finally:
            async with self:
                self.version_loading = False

    queue_cancelling: bool = False

    @rx.event(background=True)
    async def cancel_queue(self, requested_draft_id: str) -> None:
        ids = await self._session_ids()
        async with self:
            draft_id = tenant_uuid(requested_draft_id)
            if ids is None or draft_id is None or self.queue_cancelling:
                return
            self.queue_cancelling = True
            self.action_error = ""
        tenant_id, brand_id, _ = ids
        try:
            await asyncio.to_thread(cancel_draft_queue, tenant_id, draft_id)
        except QueueCancellationUnavailable:
            async with self:
                self.action_error = CANCEL_NOT_AVAILABLE
        except SQLAlchemyError:
            async with self:
                self.action_error = _DB_ERROR
        finally:
            try:
                vm = await asyncio.to_thread(draft_detail, tenant_id, draft_id)
                async with self:
                    if (
                        vm is not None
                        and self.draft is not None
                        and self.draft.draft_id == str(draft_id)
                    ):
                        self._refresh_video(vm)
                    if vm is not None and self.gen_draft_id == str(draft_id):
                        self.gen_draft = vm
                    if vm is not None and vm.queue.cancelled:
                        if self._final_polling_id == str(draft_id):
                            self._final_polling_id = ""
                        if self._polling_draft_id == str(draft_id):
                            self._polling_draft_id = ""
            except SQLAlchemyError:
                async with self:
                    self.action_error = _DB_ERROR
            finally:
                async with self:
                    self.queue_cancelling = False
        await self._refresh_creations(tenant_id, brand_id)

    def _refresh_video(self, vm: DraftVM) -> None:
        """The piece on screen read again while its 1080p final is made (m-24820142):
        its media, badge and draft state change — the operator's edits in progress
        (caption, hook, CTA, hashtags) and the AI hashtag suggestions are left exactly
        as they are (`_fill_edit_fields` runs only when the operator opens the editor or
        a piece is loaded, never from a poll)."""
        self.draft = vm

    def _final_poll_on_screen(self, polling_id: str) -> bool:
        """Whether the final poll for `polling_id` still owns the slot AND its piece is
        the one the page shows: a poll for a piece no longer on screen stops, silently."""
        return (
            self._final_polling_id == polling_id
            and self.draft is not None
            and self.draft.draft_id == polling_id
        )

    def _fill_edit_fields(self) -> None:
        # Suggestions belong to the text they were made for: a call still on its way is
        # dropped and the button freed (also heals a flag a server restart left on).
        self._ai_hashtags_call += 1
        self.ai_hashtags_loading = False
        for variant in self.draft.variants if self.draft is not None else ():
            if variant.variant_id == self.selected_variant_id:
                self.edit_hook = variant.hook
                self.edit_caption = variant.caption
                self.edit_hashtags = variant.hashtags_text
                self.edit_cta = variant.cta
                self.edit_script = variant.script
                self.edit_ads_cta_type = variant.ads_cta_type
                self.edit_ads_destination_url = variant.ads_destination_url
                self.edit_blocking = list(variant.failure_labels)
                self.ai_hashtags = []
                self.ai_hashtags_note = ""
                self.edit_catalog_tags = []
                self.edit_hashtag_query = ""
                self.edit_cta_query = ""
                return

    @rx.event(background=True)
    async def load_draft(self) -> AsyncIterator[None]:
        async with self:
            self.detail_loading = True
            self.detail_error = ""
            self.action_error = ""
            self.poll_timed_out = False
            self.edit_mode = False
            self.just_approved = False
            draft_id = self._route_draft_id()
            context = await self._edit_login_context()
        if draft_id is None:
            async with self:
                self.detail_loading = False
                self.detail_error = _DRAFT_GONE
            return
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.detail_loading = False
                self.detail_error = _NO_SESSION
            return
        tenant_id, brand_id, _ = ids
        try:
            vm = await asyncio.to_thread(draft_detail, tenant_id, draft_id)
        except SQLAlchemyError as exc:
            logger.error("draft load failed: %s", type(exc).__name__)
            async with self:
                self.detail_loading = False
                self.detail_error = _DB_ERROR
            return
        async with self:
            if self._route_draft_id() != draft_id or await self._edit_login_context() != context:
                return
            self.detail_loading = False
            self.draft_history_word = ""
            self.draft_history_help = ""
            if vm is None:
                self.detail_error = _DRAFT_GONE
                return
            self._apply_detail(vm)
            should_poll = vm.is_drafting and self._polling_draft_id != str(draft_id)
            if should_poll:
                self._polling_draft_id = str(draft_id)
            # m-24820142: a final still being made when the piece is opened
            final_poll = self._starts_final_poll(vm)
        await self._load_regen_creations(tenant_id, brand_id, draft_id)
        await self._load_approval_videos(tenant_id, draft_id)
        await self._load_recreate_note(tenant_id, brand_id, draft_id, vm.video_draft.expired)
        if should_poll:
            yield CreativeState.poll_draft
        if final_poll:
            yield CreativeState.poll_final
        if vm.status not in _HISTORY_STATUSES:  # before approval it helps no decision
            return
        word, help_text = await _history_texts(tenant_id, draft_id)
        async with self:
            if self.draft is not None and self.draft.draft_id == str(draft_id):
                self.draft_history_word = word
                self.draft_history_help = help_text

    @rx.event(background=True)
    async def poll_draft(self) -> AsyncIterator[rx.event.EventSpec]:
        """Poll while DRAFTING. Backs off 1s → 2s → 4s, caps at 5s, gives up at 5 min
        with a visible timeout state (§6.6). Since 2026-10-09 (pendientes §5) the poll
        outlives the screen: opening another draft or another page no longer stops it —
        the generation is running anyway — it only stops refreshing a detail that is not
        on screen, and when the draft lands it says so (toast; the browser's own
        notification when the tab is behind)."""
        # m-24973458: the menu's «Crear publicación» shows the ring from now on
        yield GenerationState.refresh
        async with self:
            polling_id = self._polling_draft_id
        draft_id = tenant_uuid(polling_id)  # UUID-or-None parse, same shape as tenants
        if draft_id is None:
            return
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self._polling_draft_id = ""
            return
        tenant_id, _, _ = ids
        started = time.monotonic()
        attempt = 0
        try:
            while True:
                elapsed = time.monotonic() - started
                async with self:
                    queued = self.draft is not None and self.draft.queue.queued
                if queued:
                    started = time.monotonic()
                if elapsed >= _POLL_BUDGET_SECONDS and not queued:
                    async with self:
                        if self._poll_on_screen(polling_id):
                            self.poll_timed_out = True
                            self.detail_error = _POLL_TIMEOUT
                    return
                delay = _POLL_DELAYS[attempt] if attempt < len(_POLL_DELAYS) else _POLL_CAP_SECONDS
                attempt += 1
                await asyncio.sleep(delay)
                try:
                    vm = await asyncio.to_thread(draft_detail, tenant_id, draft_id)
                except SQLAlchemyError as exc:
                    logger.error("draft poll failed: %s", type(exc).__name__)
                    continue  # transient; the budget above still bounds the loop
                outcome = ""
                async with self:
                    # still the draft on screen? then its detail is refreshed; otherwise
                    # the poll only waits for the end to say so
                    on_screen = self._poll_on_screen(polling_id)
                    if on_screen:
                        self.poll_elapsed_label = f"{int(time.monotonic() - started)} s"
                    if vm is not None:
                        if on_screen and not (self.draft and self.draft.viewing_previous_version):
                            self._apply_detail(vm)
                        if not vm.is_drafting:
                            outcome = "failed" if vm.is_failed else "ready"
                if outcome:
                    if vm is not None and vm.queue.cancelled:
                        return
                    if on_screen and vm is not None and vm.can_finish_gallery:
                        await self._load_finish_note(tenant_id, ids[1], draft_id)
                    for event in _generation_done_events(outcome, source="draft"):
                        yield event
                    return
        finally:
            async with self:
                if self._polling_draft_id == polling_id:
                    self._polling_draft_id = ""

    @rx.event
    def select_variant(self, variant_id: str) -> None:
        self.selected_variant_id = variant_id
        self.edit_mode = False
        self._fill_edit_fields()

    @rx.event
    def start_edit(self):
        if self.edit_mode or self.draft is None or self.draft.viewing_previous_version:
            return None
        if self.draft.is_own_media:  # m-25019217: an own-media piece is never edited
            return None
        self._edit_revision = self.draft.revision
        self._edit_draft_id = self.draft.draft_id
        self._edit_variant_id = self.selected_variant_id
        self.edit_conflict = False
        self.action_error = ""
        self.edit_mode = True
        return CreativeState.load_catalog_hashtags

    @rx.event
    def cancel_edit(self) -> None:
        """Discard unsaved changes: the fields show the saved copy again."""
        self.edit_mode = False
        self.edit_conflict = False
        self._edit_revision = None
        self._fill_edit_fields()

    @rx.event(background=True)
    async def reload_conflicted_edit(self) -> None:
        async with self:
            if self.edit_saving or not self.edit_conflict:
                return
            self.edit_mode = False
            self.edit_conflict = False
            self._edit_revision = None
            self.action_error = ""
        await self._reload_detail()

    async def _edit_response_current(
        self,
        context: tuple[str, str, str],
        draft_id: str,
        variant_id: str,
        route_id: UUID | None,
    ) -> bool:
        try:
            return (
                self.draft is not None
                and self.draft.draft_id == draft_id
                and self.selected_variant_id == variant_id
                and self._route_draft_id() == route_id
                and await self._edit_login_context() == context
            )
        except (SQLAlchemyError, ValueError):
            return False

    @rx.event(background=True)
    async def save_edit(self) -> None:
        """Re-run layer 1 over the edit IN THE ACT (§6.5): blocking failures render and
        keep the approve button disabled with the reason."""
        async with self:
            if self.edit_saving or self.edit_conflict or not self.selected_variant_id:
                return
            if self.draft is None:
                return
            if self.draft.has_ad_destination and (
                self._edit_revision is None
                or self._edit_draft_id != self.draft.draft_id
                or self._edit_variant_id != self.selected_variant_id
            ):
                self.action_error = "Vuelve a abrir la edición antes de guardar el anuncio."
                return
            self.edit_saving = True
            self.action_error = ""
            variant_id = self.selected_variant_id
            draft_id, route_id = self.draft.draft_id, self._route_draft_id()
            context = await self._edit_login_context()
            hook, caption = self.edit_hook, self.edit_caption
            hashtags, cta = self.edit_hashtags, self.edit_cta
            script = self.edit_script if self.draft is not None and self.draft.has_script else None
            ad_fields = (
                {
                    "ads_cta_type": self.edit_ads_cta_type,
                    "ads_destination_url": self.edit_ads_destination_url,
                    "expected_revision": self._edit_revision,
                }
                if self.draft is not None and self.draft.has_ad_destination
                else {}
            )
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.edit_saving = False
                self.action_error = _NO_SESSION
            return
        tenant_id, _, user_id = ids
        async with self:
            if not await self._edit_response_current(context, draft_id, variant_id, route_id):
                return
        try:
            failures = await asyncio.to_thread(
                lambda: edit_variant(
                    tenant_id,
                    UUID(variant_id),
                    user_id,
                    hook=hook,
                    caption=caption,
                    hashtags=hashtags,
                    cta=cta,
                    script=script,
                    **ad_fields,
                )
            )
        except (UnknownVariant, UnknownDraft):
            async with self:
                if not await self._edit_response_current(context, draft_id, variant_id, route_id):
                    return
                self.edit_saving = False
                self.action_error = _DRAFT_GONE
            return
        except DraftEditConflict as exc:
            async with self:
                if not await self._edit_response_current(context, draft_id, variant_id, route_id):
                    return
                self.edit_saving = False
                self.edit_conflict = True
                self.action_error = str(exc)
            return
        except InvalidTransition:
            # The FSM refuses edits once the draft is staged, published or failed — e.g.
            # it was published while this screen was open. Reload to show where it is.
            async with self:
                if not await self._edit_response_current(context, draft_id, variant_id, route_id):
                    return
                self.edit_saving = False
                self.edit_mode = False
                self.action_error = _NOT_EDITABLE
            await self._reload_detail()
            return
        except SQLAlchemyError as exc:
            logger.error("edit failed: %s", type(exc).__name__)
            async with self:
                if not await self._edit_response_current(context, draft_id, variant_id, route_id):
                    return
                self.edit_saving = False
                self.action_error = _DB_ERROR
            return
        async with self:
            if not await self._edit_response_current(context, draft_id, variant_id, route_id):
                return
            self.edit_saving = False
            self.edit_blocking = list(failures)
            if not failures:
                self.edit_mode = False  # saved: back to read-only
                self._edit_revision = None
        if not failures:
            await self._reload_detail()

    async def _reload_detail(self) -> None:
        async with self:
            draft_id = self._route_draft_id()
            context = await self._edit_login_context()
        ids = await self._session_ids()
        if ids is None or draft_id is None:
            return
        tenant_id, _, _ = ids
        try:
            vm = await asyncio.to_thread(draft_detail, tenant_id, draft_id)
        except SQLAlchemyError as exc:
            logger.error("detail reload failed: %s", type(exc).__name__)
            return
        async with self:
            if (
                vm is not None
                and self._route_draft_id() == draft_id
                and await self._edit_login_context() == context
            ):
                self._apply_detail(vm)

    @rx.event(background=True)
    async def approve_selected(self) -> AsyncIterator[rx.event.EventSpec]:
        """Approve the selected variant (the FSM guard requires one). Approving no
        longer downloads anything (founder, 2026-10-06): the media has its own download
        under it, and the approved POST is ready for the Planificador."""
        async with self:
            draft = self.draft
            variant = self.selected_variant
            if draft is None or variant is None:
                self.action_error = _VARIANT_REQUIRED
                return
            if not self.can_approve_now:
                return
            self.action_error = ""
            draft_uuid = self._route_draft_id()
        if draft_uuid is None:
            return
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.action_error = _NO_SESSION
            return
        tenant_id, _, user_id = ids
        try:
            if draft.viewing_previous_version:
                vm = await asyncio.to_thread(
                    approve_draft_version,
                    tenant_id,
                    draft_uuid,
                    UUID(variant.variant_id),
                    user_id,
                    UUID(draft.viewed_version_id),
                )
            else:
                vm = await asyncio.to_thread(
                    approve_draft, tenant_id, draft_uuid, UUID(variant.variant_id), user_id
                )
        except ValueError as exc:
            async with self:
                self.action_error = str(exc)
            return
        except (UnknownDraft, UnknownVariant):
            async with self:
                self.action_error = _DRAFT_GONE
            return
        except ApprovalBlocked as exc:
            # ticket 24803289: a variations piece whose copy quotes a price that is not
            # the catalog's — the operator edits the copy, then approves
            async with self:
                self.action_error = exc.detail
            return
        except DraftExpired as exc:
            # m-24820142: a 480p draft too old to make its final — the operator regenerates
            async with self:
                self.action_error = exc.detail
            return
        except NotEnoughCreations as exc:
            # founder 2026-10-24: approving counts the videos, all or nothing — without
            # enough left nothing was approved and the piece waits as it was
            await self._load_approval_videos(tenant_id, draft_uuid)
            async with self:
                self.action_error = self.approve_videos_text or videos_short_text(
                    exc.videos, exc.videos_left, exc.video_quota or self.videos_quota
                )
            return
        except SQLAlchemyError as exc:
            logger.error("approve failed: %s", type(exc).__name__)
            async with self:
                self.action_error = _DB_ERROR
            return
        ready, note = await self._schedule_readiness(tenant_id, str(draft_uuid))
        async with self:
            self._apply_detail(vm)
            self.just_approved = True
            self.approved_ready = ready
            self.approved_note = note
            start_poll = self._starts_final_poll(vm)
        # The toast goes with the card, never instead of it — and it never says or
        # suggests the publication is already out. It follows the piece, not whether a
        # poll had to start (one may already run for it): a 1080p final being made or
        # that could not be ordered comes first (m-24820142), and then no day and time
        # is offered — the card says why (`approved_hold_note`).
        notice = approval_notice(vm.video_draft, ready=ready)
        yield getattr(rx.toast, notice.kind)(notice.text)
        yield PendingState.refresh_now  # m-24842963: the menu's count drops now
        yield _tiktok_check_final()  # m-24945954: no «Enviar a TikTok» before the final
        if start_poll:
            yield CreativeState.poll_final

    #: Before approving a piece with videos (founder, 2026-10-24; in seconds, ADR 44 F1 =
    #: (b)): «Al aprobar usas 10 de tus 40 segundos de video del mes. Te quedarían 30.»
    approve_videos_text: str = ""
    approve_videos_short: bool = False

    async def _load_approval_videos(
        self, tenant_id: UUID, draft_id: UUID, version_id: UUID | None = None
    ) -> None:
        try:
            quote = await asyncio.to_thread(
                approval_videos, tenant_id, draft_id, *([version_id] if version_id else [])
            )
        except Exception as exc:  # noqa: BLE001 — the service still refuses what it cannot pay
            logger.warning("approval videos unreadable: %s", type(exc).__name__)
            quote = None
        async with self:
            if quote is None:
                self.approve_videos_text, self.approve_videos_short = "", False
                return
            videos, left, quota, renews = quote
            self.approve_videos_short = quota > 0 and videos > left
            self.approve_videos_text = (
                videos_short_text(videos, left, quota, renews=renews)
                if self.approve_videos_short
                else approval_videos_notice(videos, left, quota)
                if quota > 0
                else ""
            )

    #: Under «Crearla otra vez», before it is pressed (founder, 2026-10-24): «Usa 1 de
    #: tus vistas previas. Te quedan {p}.»
    recreate_note: str = ""

    async def _load_recreate_note(
        self, tenant_id: UUID, brand_id: UUID, draft_id: UUID, expired: bool
    ) -> None:
        note = ""
        if expired:
            try:
                note = await asyncio.to_thread(recreate_note, tenant_id, brand_id, draft_id)
            except Exception as exc:  # noqa: BLE001 — the button still says what it does
                logger.warning("recreate note unreadable: %s", type(exc).__name__)
        async with self:
            self.recreate_note = note

    @rx.event(background=True)
    async def recreate_expired(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Crearla otra vez» (founder, 2026-10-24): the vista previa expired, so a new
        piece is made from the same request (one vista previa per video) and opened."""
        async with self:
            self.action_error = ""
            draft_uuid = self._route_draft_id()
        if draft_uuid is None:
            return
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.action_error = _NO_SESSION
            return
        tenant_id, brand_id, user_id = ids
        try:
            new_id = await asyncio.to_thread(recreate_draft, tenant_id, draft_uuid, user_id)
        except NotEnoughCreations as exc:
            await self._refresh_creations(tenant_id, brand_id)
            async with self:
                self.action_error = (
                    self._not_enough_text(exc.missing)
                    if exc.missing
                    else previews_short_text(
                        exc.previews,
                        exc.previews_left,
                        self.previews_quota or load_weights().monthly_preview_quota,
                        renews=self.creations_renews,
                    )
                )
            return
        except (UnknownDraft, BrandNotReady):
            async with self:
                self.action_error = _DRAFT_GONE
            return
        except SQLAlchemyError as exc:
            logger.error("recreate failed: %s", type(exc).__name__)
            async with self:
                self.action_error = _DB_ERROR
            return
        yield PendingState.refresh_now
        yield rx.redirect(f"/drafts/{new_id}")

    @rx.var
    def show_approved_next(self) -> bool:
        """m-24842978: the «Aprobada. Todavía no se publica.» card — right after this
        screen approved the draft, and only while it is still approved (saving an edit
        sends it back to review)."""
        return self.just_approved and self.draft is not None and self.draft.status == "approved"

    @rx.var
    def approved_can_schedule(self) -> bool:
        """«Elegir día y hora» on the «Aprobada» card: the publication can be planned
        (m-24842978) and its own video does not hold it back — a 1080p final being made
        or that could not be ordered cannot be scheduled yet (m-24820142)."""
        draft = self.draft
        return self.approved_ready and draft is not None and draft.status == "approved"

    @rx.var
    def approved_hold_note(self) -> str:
        """Why the «Aprobada» card offers no day and time: the final's own words first,
        then the evaluator's (`approved_note`)."""
        draft = self.draft
        held = final_pending_note(draft.video_draft) if draft is not None else ""
        return held or self.approved_note

    @rx.event
    def go_schedule(self):
        """«Elegir día y hora»: Tu semana opens its assign drawer on this publication
        (`/planner?post=<id>`, the same door as the gallery's «Asignar»)."""
        if self.draft is None:
            return None
        return rx.redirect(f"/planner?post={self.draft.draft_id}")

    @rx.event
    def go_publish_now(self):
        """«Publicar ahora» (m-24842985): the same drawer with «Ahora» already chosen. It
        still waits for the owner's «Programar» there — nothing goes out from here."""
        if self.draft is None:
            return None
        return rx.redirect(f"/planner?post={self.draft.draft_id}&cuando=ahora")

    @rx.event
    def go_create_another(self):
        """«Crear otra publicación»: back to the start of the generator, starting clean
        (UX review 2026-11-03) — unless a piece is still being created there."""
        self.just_approved = False
        events: list[rx.event.EventSpec | rx.event.EventHandler] = []
        if self.gen_generating:
            # a new piece: nothing of the last one's replica or campaign (live test
            # 2026-11-03); the running piece's form stays until it is done
            self._forget_replica()
            self._reset_gen_campaign()
        else:
            events.extend(self._start_clean())
        events.append(rx.redirect("/create"))
        return events

    #: CREAR-5: what «Pedir otra versión» uses and what would be left ("" = no quota).
    regen_creations_text: str = ""
    #: …and whether the month still pays for it.
    regen_creations_short: bool = False
    #: What «Crear las que faltan» uses, under the button ("" = no creations apply: an
    #: unlimited plan or the quota off say nothing about creations — review 2026-11-04).
    finish_gallery_note: str = ""

    async def _load_finish_note(self, tenant_id: UUID, brand_id: UUID, draft_id: UUID) -> None:
        """`finish_gallery_note` for a gallery that just failed on «Crear pieza»'s result —
        the same quote the piece's own page reads (`_load_regen_creations`)."""
        try:
            quote = await asyncio.to_thread(regeneration_creations, tenant_id, brand_id, draft_id)
        except Exception as exc:  # noqa: BLE001 — the note is a courtesy; the charge is not
            logger.warning("finish note unreadable: %s", type(exc).__name__)
            quote = None
        async with self:
            self.finish_gallery_note = _finish_note(quote)

    async def _load_regen_creations(self, tenant_id: UUID, brand_id: UUID, draft_id: UUID) -> None:
        try:
            quote = await asyncio.to_thread(regeneration_creations, tenant_id, brand_id, draft_id)
        except Exception as exc:  # noqa: BLE001 — the service still refuses what it cannot pay
            logger.warning("regeneration creations unreadable: %s", type(exc).__name__)
            quote = None
        async with self:
            self.finish_gallery_note = _finish_note(quote)
            if quote is None:
                self.regen_creations_text, self.regen_creations_short = "", False
                return
            weight, left, quota, renews, previews, previews_left, preview_quota = quote
            previews = previews if preview_quota > 0 else 0
            previews_short = previews > previews_left
            self.regen_creations_short = weight > left or previews_short
            if weight > left:
                self.regen_creations_text = not_enough_creations_text(
                    weight - left, quota=quota, renews=renews
                )
            elif previews_short:
                self.regen_creations_text = previews_short_text(
                    previews, previews_left, preview_quota, renews=renews
                )
            elif weight > 0:
                self.regen_creations_text = creations_use_notice(
                    weight, left, quota, subject="La nueva versión"
                )
            else:
                # a video's new version: a vista previa, said only when few are left
                self.regen_creations_text = previews_left_label(
                    previews_left - previews, preview_quota
                )

    @staticmethod
    async def _schedule_readiness(tenant_id: UUID, draft_id: str) -> tuple[bool, str]:
        """m-24842978: «Elegir día y hora» only for a publication Tu semana can plan. The
        same reader as the gallery; if it cannot be read the way is offered anyway and
        Tu semana, the real gate, says what is missing."""
        try:
            gallery = await asyncio.to_thread(load_gallery, tenant_id)
            return schedule_readiness(list(gallery.posts), draft_id)
        except Exception as exc:  # noqa: BLE001 — the approval already stands
            logger.warning("readiness after approve failed: %s", type(exc).__name__)
            return True, ""

    def _starts_final_poll(self, vm: DraftVM) -> bool:
        """Whether `vm` has a 1080p final being made that nobody polls yet — and claim
        it (m-24820142)."""
        if not vm.video_draft.rendering:
            return False
        if self._final_polling_id == vm.draft_id:
            return False
        self._final_polling_id = vm.draft_id
        return True

    async def _finish_gallery(self, draft_uuid: UUID) -> DraftVM | None:
        """«Crear las que faltan» (m-24820842): the failed gallery goes back to generation
        to make only its missing slides. The reason in `action_error` when it cannot."""
        async with self:
            if self.finishing_gallery:  # a double tap: the first one is on its way
                return None
            self.finishing_gallery = True
        try:
            ids = await self._session_ids()
            if ids is None:
                async with self:
                    self.action_error = _NO_SESSION
                return None
            tenant_id, brand_id, user_id = ids
            try:
                vm = await asyncio.to_thread(finish_gallery, tenant_id, draft_uuid, user_id)
            except UnknownDraft:
                async with self:
                    self.action_error = _DRAFT_GONE
                return None
            except NothingToFinish as exc:
                async with self:
                    self.action_error = exc.detail
                return None
            except InvalidTransition:
                async with self:
                    self.action_error = _GALLERY_NOT_FAILED
                return None
            except NotEnoughCreations as exc:
                await self._refresh_creations(tenant_id, brand_id)
                async with self:
                    self.action_error = (
                        not_enough_creations_text(exc.missing)
                        if exc.missing
                        else previews_short_text(
                            exc.previews,
                            exc.previews_left,
                            load_weights().monthly_preview_quota,
                            renews=self.creations_renews,
                        )
                    )
                return None
            except SQLAlchemyError as exc:
                logger.error("gallery finish failed: %s", type(exc).__name__)
                async with self:
                    self.action_error = _DB_ERROR
                return None
            await self._refresh_creations(tenant_id, brand_id)
            return vm
        finally:
            async with self:
                self.finishing_gallery = False

    @rx.event(background=True)
    async def finish_gallery_generated(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Crear las que faltan» on «Crear pieza»'s result: the same piece goes back to
        waiting, and the screen watches it as after «Crear»."""
        async with self:
            self.action_error = ""
            draft_id = self.gen_draft_id
        if not draft_id:
            return
        vm = await self._finish_gallery(UUID(draft_id))
        if vm is None:
            return
        async with self:
            if self.gen_draft_id != draft_id:
                return
            self.gen_draft = vm
            self.gen_timed_out = False
        yield CreativeState.poll_generator

    @rx.event(background=True)
    async def finish_gallery_current(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Crear las que faltan» on the piece's own page."""
        async with self:
            self.action_error = ""
            draft_uuid = self._route_draft_id()
        if draft_uuid is None:
            return
        vm = await self._finish_gallery(draft_uuid)
        if vm is None:
            return
        async with self:
            self._apply_detail(vm)
            should_poll = vm.is_drafting and self._polling_draft_id != vm.draft_id
            if should_poll:
                self._polling_draft_id = vm.draft_id
        yield PendingState.refresh_now
        if should_poll:
            yield CreativeState.poll_draft

    @rx.event(background=True)
    async def retry_final_render(self) -> AsyncIterator[rx.event.EventSpec]:
        """«Reintentar video final» (m-24820142): order again a final that failed."""
        async with self:
            self.action_error = ""
            draft_uuid = self._route_draft_id()
        if draft_uuid is None:
            return
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.action_error = _NO_SESSION
            return
        tenant_id, _, _ = ids
        try:
            vm = await asyncio.to_thread(retry_final, tenant_id, draft_uuid)
        except UnknownDraft:
            async with self:
                self.action_error = _DRAFT_GONE
            return
        except InvalidTransition:
            async with self:
                self.action_error = (
                    "Primero aprueba la publicación; después preparamos el video final."
                )
            return
        except DraftExpired as exc:
            async with self:
                self.action_error = exc.detail
            return
        except SQLAlchemyError as exc:
            logger.error("final retry failed: %s", type(exc).__name__)
            async with self:
                self.action_error = _DB_ERROR
            return
        async with self:
            self._apply_detail(vm)
            rendering = self._starts_final_poll(vm)
        if rendering:
            yield CreativeState.poll_final

    @rx.event(background=True)
    async def poll_final(self) -> AsyncIterator[rx.event.EventSpec]:
        """Watch the piece on screen every few seconds while its 1080p final is made
        (m-24820142), and say when it lands or fails.

        Each tick reads only the piece's draft-video state (`final_video_state`: the
        draft row and its draft videos); the whole piece is read again only when that
        state changes, when the poll ends, or on its last tick — and then only the
        video parts of the screen are refreshed (`_refresh_video`), never the
        operator's edits in progress. One poll at a time (`_final_polling_id`), and only
        for the piece the page shows: checked on every tick, so when another piece is
        opened (with or without a final of its own) or another poll takes the slot this
        one stops without a word — no toast lands on a piece that is not on screen.
        Bounded by `_FINAL_POLL_BUDGET_SECONDS`, which outlasts the stale threshold: a
        final a dead process left turns retryable inside the window, and the last tick
        refreshes the piece so «Reintentar» shows without a reload."""
        # m-24973458: the menu's «Crear publicación» shows the ring from now on
        yield GenerationState.refresh
        async with self:
            polling_id = self._final_polling_id
            shown = (
                self.draft.video_draft
                if self.draft is not None and self.draft.draft_id == polling_id
                else None
            )
        draft_id = tenant_uuid(polling_id)
        if draft_id is None:
            return
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self._final_polling_id = ""
            return
        tenant_id, _, _ = ids
        started = time.monotonic()
        try:
            while True:
                await asyncio.sleep(_FINAL_POLL_SECONDS)
                last_tick = time.monotonic() - started >= _FINAL_POLL_BUDGET_SECONDS
                async with self:
                    if not self._final_poll_on_screen(polling_id):
                        return  # another piece is on screen, or another poll took over
                try:
                    if os.environ.get("QUALIFY_CREATIVE_DISPATCHER", "inline") == "queue":
                        queue = await asyncio.to_thread(draft_queue, tenant_id, draft_id)
                        async with self:
                            if self._final_poll_on_screen(polling_id):
                                import dataclasses

                                self.draft = dataclasses.replace(self.draft, queue=queue)
                    video = await asyncio.to_thread(final_video_state, tenant_id, draft_id)
                except SQLAlchemyError as exc:
                    logger.error("final poll failed: %s", type(exc).__name__)
                    if last_tick:
                        return
                    continue
                if video is None:
                    return
                step = final_poll_step(video)
                if video != shown or step != FINAL_POLL_CONTINUE or last_tick:
                    try:
                        vm = await asyncio.to_thread(draft_detail, tenant_id, draft_id)
                    except SQLAlchemyError as exc:
                        logger.error("final poll reload failed: %s", type(exc).__name__)
                        vm = None
                    async with self:
                        if not self._final_poll_on_screen(polling_id):
                            return
                        if vm is not None:
                            self._refresh_video(vm)
                            shown = video
                    if vm is not None and step != FINAL_POLL_CONTINUE:
                        # m-24945954: the final settled — the TikTok card asks the gate
                        # again, so «Enviar a TikTok» appears without a reload
                        yield _tiktok_check_final()
                if step == FINAL_POLL_CONTINUE:
                    if last_tick:
                        return
                    continue
                if step == FINAL_POLL_DONE:
                    # the final no longer holds the publication back: the «Aprobada»
                    # card asks Tu semana's reader again whether it can be planned now
                    # (m-24842978), and offers «Elegir día y hora» only then
                    ready, note = await self._schedule_readiness(tenant_id, polling_id)
                    async with self:
                        if not self._final_poll_on_screen(polling_id):
                            return
                        self.approved_ready = ready
                        self.approved_note = note
                    yield rx.toast.success(FINAL_READY_TEXT if ready else FINAL_READY_NOT_READY)
                elif step == FINAL_POLL_FAILED:
                    yield rx.toast.error("No pudimos generar el video final. Puedes reintentarlo.")
                return
        finally:
            async with self:
                if self._final_polling_id == polling_id:
                    self._final_polling_id = ""

    @rx.event
    def ask_reject(self, regenerate: bool) -> None:
        self.reject_confirm = "regenerate" if regenerate else "reject"

    @rx.event
    def set_reject_confirm_open(self, value: bool) -> None:
        if not value:
            self.reject_confirm = ""

    @rx.event
    def confirm_reject(self):
        regenerate = self.reject_confirm == "regenerate"
        self.reject_confirm = ""
        return CreativeState.reject_current(regenerate)

    @rx.event(background=True)
    async def reject_current(self, regenerate: bool) -> AsyncIterator[None]:
        async with self:
            self.action_error = ""
            draft_uuid = self._route_draft_id()
        if draft_uuid is None:
            return
        ids = await self._session_ids()
        if ids is None:
            async with self:
                self.action_error = _NO_SESSION
            return
        tenant_id, brand_id, user_id = ids
        from qualify_api.creative.local_cap import LocalDailyCapReached

        try:
            vm = await asyncio.to_thread(
                lambda: reject_draft(
                    tenant_id,
                    draft_uuid,
                    user_id,
                    reason="rejected from HITL #2",
                    regenerate=bool(regenerate),
                )
            )
        except UnknownDraft:
            async with self:
                self.action_error = _DRAFT_GONE
            return
        except LocalDailyCapReached as exc:
            # EF-15: another version would pass today's videos made with the owner's
            # photos and videos — the piece stays as it was
            async with self:
                self.action_error = exc.text
            return
        except InvalidTransition:
            # The draft moved on (another tab, or an already-rejected/approved draft):
            # say so instead of letting the FSM error reach the generic Reflex toast.
            async with self:
                self.action_error = _NOT_REJECTABLE
            return
        except NotEnoughCreations as exc:
            # CREAR-5: the month cannot pay another version — the piece stays as it was
            await self._load_regen_creations(tenant_id, brand_id, draft_uuid)
            async with self:
                # the dialog's own sentence carries the day the quota renews
                self.action_error = (
                    self.regen_creations_text
                    if self.regen_creations_short
                    else not_enough_creations_text(exc.missing)
                    if exc.missing
                    else previews_short_text(
                        exc.previews,
                        exc.previews_left,
                        load_weights().monthly_preview_quota,
                        renews=self.creations_renews,
                    )
                )
            return
        except SQLAlchemyError as exc:
            logger.error("reject failed: %s", type(exc).__name__)
            async with self:
                self.action_error = _DB_ERROR
            return
        async with self:
            self._apply_detail(vm)
            should_poll = vm.is_drafting and self._polling_draft_id != vm.draft_id
            if should_poll:
                self._polling_draft_id = vm.draft_id
        if regenerate:
            await self._load_regen_creations(tenant_id, brand_id, draft_uuid)
        yield PendingState.refresh_now  # m-24842963: discarded or regenerated, recount
        if should_poll:
            # the regeneration says "listo" even from another tab (pendientes §5)
            yield rx.call_script(_ASK_NOTIFICATIONS_JS)
            yield CreativeState.poll_draft


# ---------------------------------------------------------------------------------------
# Typography previews (pure helpers, tested without Reflex)

GOOGLE_FONTS_CSS = "https://fonts.googleapis.com/css2"


def _clean_family(name: str) -> str:
    """A family name as typed, minus what would break a CSS string or a URL: quotes,
    backslashes, braces, semicolons — a family name never legitimately holds them."""
    return " ".join(re.sub(r'["\\{};<>]', "", name).split())


def font_family_css(name: str) -> str:
    """The `font-family` for a typed family name — quoted, with a generic fallback so a
    family the browser cannot load degrades to the page's own sans; `inherit` for none."""
    clean = _clean_family(name)
    return f'"{clean}", sans-serif' if clean else "inherit"


def google_fonts_url(name: str) -> str:
    """The Google Fonts stylesheet for a family name ("" for none): regular + bold, so
    the "Aa" and the sample line both render in it when the family exists there."""
    clean = _clean_family(name)
    if not clean:
        return ""
    # encoded, so a typed "&", "#" or "%" can neither add a parameter nor break the URL
    family = urllib.parse.quote_plus(clean)
    return f"{GOOGLE_FONTS_CSS}?family={family}:wght@400;700&display=swap"
