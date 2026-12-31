"""The five Brand Content Engine screens (design §6): /brand, /brand/voice, /create,
/drafts and /drafts/[draft_id].

Views only — every fact they render arrives pre-computed in a `creative_vm` dataclass,
and every action goes through `CreativeState`. Built on the `ui` shell (`app_shell` /
`page_header` / `page_body`, docs/design-system.md §4); status colors follow the
design-system tones (icon + label, never color alone). Material (Liquid Glass, lote E2):
blocks are `ui.card` or the `.q-rv-*` / `.q-gcard` card-material
classes, controls the `.q-cr-*` classes — all in `assets/qualify-creative.css`; no
colour, shadow or blur is written in this module.
"""

from __future__ import annotations

import reflex as rx
from qualify_creative.ad_destination import AD_CTA_LABELS
from reflex.utils.imports import ImportVar
from reflex.vars import VarData

from . import clip_avatar_vm, clip_text_ai_vm, contact_sheet_vm
from .campaign_provider import COLOR_LABELS, NO_CAMPAIGN
from .campaign_state import CampaignState
from .clip_text_ai_state import ClipTextAiState
from .clip_text_ai_view import clip_text_ai
from .clip_wait_ui import (
    avatar_needs_owner,
    avatar_waiting,
    clip_wait_box,
    clip_wait_one_watcher,
    clip_wait_or,
    clip_wait_watcher,
)
from .contact_sheet_panel import contact_sheet_panel
from .content_generator import generator_page
from .creative_state import (
    ACTION_ERROR_ID,
    APPROVED_NEXT_ID,
    GENERATION_STAGES,
    REEL_WAIT_HEARTBEAT_MS,
    CreativeState,
    _scroll_field_into_view,
)
from .creative_vm import (
    AI_LABEL_HINT,
    APPROVE_AI_PARTS_NOTE,
    APPROVE_TRIMMED_NOTE,
    BEST_IDEA_HINT,
    BEST_IDEA_MARK,
    FINISH_GALLERY_MANY,
    FINISH_GALLERY_ONE,
    HARD_RULES_HINT,
    HASHTAG_KIND_LABELS,
    LONG_DESIGN_TEXT,
    LONG_DESIGN_TITLE,
    PREVIEW_RECOVERING_TEXT,
    PURGED_TEXT,
    RECREATE_LABEL,
    REGENERATE_LABEL,
    SOURCE_REEL_HINT,
    VIDEO_DRAFT,
    VIDEO_EXPIRED,
    VIDEO_FINAL_READY,
    VIDEO_NOTICE_ID,
    VIDEO_RETRY_ID,
    CopyVariantVM,
    GapVM,
    MediaVM,
    RouteOptionVM,
    SourceVM,
    ToneRowVM,
)
from .discard_dialog import (
    DISCARD_FAILED_FINAL_TEXT,
    DISCARD_PARTS_SECONDS_TEXT,
    discard_dialog,
)
from .download_buttons import piece_download_button
from .gallery_state import GalleryState
from .media_carousel import media_carousel
from .planner_back import ficha_back_link
from .planner_vm import (
    CARD_ACTION_PLANNER,
    CARD_ACTION_REVIEW,
    CARD_ACTION_SCHEDULE,
    CARD_ACTION_VIEW,
    CARD_ACTION_WAIT,
    GALLERY_FILTER_ALL,
    PENDING_STATE_FILTERS,
    TEMPERATURE_COLD,
    TEMPERATURE_HOT,
    TEMPERATURE_ICONS,
    VIEW_POSTS,
    VIEW_STICKERS,
)
from .post_card import (
    campaign_badge,
    color_swatches,
    destination_badge,
    grid_src,
    kind_chip,
    media_fill,
    readiness_note,
    temperature_icon,
    viewable_src,
)
from .promotion_entry import card_promotion_link, promotion_link
from .promotion_state import PromotionState
from .r2_media import BACKEND_BASE
from .seasonal_ui import fold_summary
from .stale_notice import approved_notice, review_notice
from .stories_page import story_share_block, story_share_button_id
from .story_mark_ui import (
    story_ad_offered,
    story_mark_control,
    story_page_ad_offer,
    story_page_phone_actions,
)
from .ui import (
    app_shell,
    assistant_panel,
    assistant_toggle,
    button_link,
    callout,
    card,
    choice_card,
    choice_chip,
    clear_filters_button,
    decision_foot,
    dropzone,
    empty_state,
    filter_row,
    filter_select,
    form_field,
    loading_spinner,
    page_body,
    page_header,
    progress_panel,
    retry_callout,
    signal_pill,
    skeleton_rows,
    soon_badge,
    suggestion_card,
    tone_badge,
)
from .ui import tokens as T
from .ui.steps import REASON_ID_PAGE
from .whatsapp_form_vm import TOO_LONG

# ---------------------------------------------------------------------------
# Shared scaffolding


def _screen(topbar_title: str, topbar_subtitle: str, *body: rx.Component) -> rx.Component:
    return app_shell(page_header(topbar_title, topbar_subtitle), *body)


def _padded(*children: rx.Component) -> rx.Component:
    return page_body(*children)


def _error_callout(message: rx.Var[str]) -> rx.Component:
    return callout(message, "error")


def _card(*children: rx.Component, **props) -> rx.Component:
    """`ui.card` with the children stacked — every creative panel is a vertical stack."""
    return card(
        rx.vstack(*children, spacing="3", align_items="start", width="100%"),
        padding="1.25rem 1.5rem",
        **props,
    )


def status_badge(status: rx.Var[str], label: rx.Var[str], tone: rx.Var[str]) -> rx.Component:
    """Status pill: pre-computed label + tone from the VM, icon per status family."""
    icon = rx.match(
        status,
        ("drafting", loading_spinner("sm")),
        ("generated", rx.icon("eye", size=14)),
        ("approved", rx.icon("circle-check", size=14)),
        ("published", rx.icon("circle-check", size=14)),
        ("staged", rx.icon("clock", size=14)),
        ("rejected", rx.icon("circle-x", size=14)),
        ("failed", rx.icon("triangle-alert", size=14)),
        rx.icon("circle-help", size=14),
    )
    icon = rx.cond(label == "Cancelado", rx.icon("circle-x", size=14), icon)
    return rx.badge(icon, label, color_scheme=tone, variant="soft", size="2")


# ---------------------------------------------------------------------------
# Readiness (§6.1: what is missing links to the screen that fixes it)


def _gap_row(gap: GapVM) -> rx.Component:
    return rx.hstack(
        rx.icon("circle-alert", size=15, color=T.tone_color("warn", 9)),
        rx.text(gap.label, size="2"),
        rx.spacer(),
        rx.link(gap.fix_label, href=gap.fix_route, size="2"),
        width="100%",
        align="center",
    )


def readiness_panel() -> rx.Component:
    """Completeness meter + the gap list. Never a disabled button without the fix."""
    return rx.cond(
        CreativeState.readiness,
        _card(
            rx.hstack(
                rx.text("Completitud del sustrato de marca", size="2", weight="medium"),
                rx.spacer(),
                rx.text(
                    CreativeState.readiness.completeness_pct.to_string(),
                    "%",
                    size="2",
                    color=T.TEXT_MUTED,
                ),
                width="100%",
                align="center",
            ),
            rx.progress(value=CreativeState.readiness.completeness_pct, max=100, width="100%"),
            rx.text(
                "Los ejemplos de copy pesan más que la paleta: completa primero lo que "
                "mueve el resultado.",
                size="1",
                color=T.TEXT_MUTED,
            ),
            rx.cond(
                CreativeState.readiness.gaps.length() > 0,
                rx.vstack(
                    rx.text("Qué falta", size="1", color=T.TEXT_MUTED),
                    rx.foreach(CreativeState.readiness.gaps, _gap_row),
                    spacing="2",
                    align_items="start",
                    width="100%",
                ),
                rx.hstack(
                    rx.icon("circle-check", size=15, color=T.tone_color("ok", 9)),
                    rx.text("La marca está lista para generar.", size="2"),
                    align="center",
                ),
            ),
        ),
        rx.fragment(),
    )


# ---------------------------------------------------------------------------
# /brand — the kit editor (§6.2)


def _tone_slider(
    left: str, right: str, value: rx.Var[int], handler: rx.event.EventHandler
) -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.text(left, size="1", color=T.TEXT_MUTED),
            rx.spacer(),
            rx.text(right, size="1", color=T.TEXT_MUTED),
            width="100%",
        ),
        rx.slider(value=[value], on_change=handler, min=0, max=100, step=1, width="100%"),
        rx.text(value.to_string(), size="1", color=T.TEXT_MUTED),
        spacing="1",
        width="100%",
        align_items="start",
    )


def _labeled_area(
    label: str, value: rx.Var[str], handler: rx.event.EventHandler, placeholder: str = ""
) -> rx.Component:
    return rx.vstack(
        rx.text(label, size="2", weight="medium"),
        rx.text_area(
            value=value, on_change=handler, placeholder=placeholder, width="100%", rows="3"
        ),
        spacing="1",
        width="100%",
        align_items="start",
    )


def _kit_accordion() -> rx.Component:
    """Identity / voice / visual / restrictions, per the §6.2 table."""
    return rx.accordion.root(
        rx.accordion.item(
            header="Identidad",
            content=rx.vstack(
                _labeled_area(
                    "Posicionamiento",
                    CreativeState.kit_positioning,
                    CreativeState.set_kit_positioning,
                    "Qué es la marca y por qué importa",
                ),
                _labeled_area(
                    "Audiencia",
                    CreativeState.kit_audience,
                    CreativeState.set_kit_audience,
                    "A quién le habla",
                ),
                rx.vstack(
                    rx.text("Idioma y variante regional", size="2", weight="medium"),
                    # A select, not free text: es-CO and es-ES produce different copy
                    # and the model drifts to Spain if the variant is not pinned.
                    rx.select(
                        ["es-CO", "es-VE", "es-MX", "es-AR", "es-ES"],
                        value=CreativeState.kit_regional_variant,
                        on_change=CreativeState.set_kit_regional_variant,
                        size="2",
                    ),
                    spacing="1",
                    align_items="start",
                ),
                spacing="3",
                width="100%",
                align_items="start",
            ),
            value="identity",
        ),
        rx.accordion.item(
            header="Voz",
            content=rx.vstack(
                _tone_slider(
                    "formal",
                    "coloquial",
                    CreativeState.tone_formal_casual,
                    CreativeState.set_tone_formal_casual,
                ),
                _tone_slider(
                    "sobrio",
                    "entusiasta",
                    CreativeState.tone_sober_enthusiastic,
                    CreativeState.set_tone_sober_enthusiastic,
                ),
                _tone_slider(
                    "técnico",
                    "llano",
                    CreativeState.tone_technical_plain,
                    CreativeState.set_tone_technical_plain,
                ),
                _tone_slider(
                    "breve",
                    "elaborado",
                    CreativeState.tone_brief_elaborate,
                    CreativeState.set_tone_brief_elaborate,
                ),
                _labeled_area(
                    "Ejemplos que SÍ suenan a la marca (uno por línea)",
                    CreativeState.kit_do_examples,
                    CreativeState.set_kit_do_examples,
                ),
                _labeled_area(
                    "Ejemplos que NO suenan a la marca (uno por línea)",
                    CreativeState.kit_dont_examples,
                    CreativeState.set_kit_dont_examples,
                ),
                _labeled_area(
                    "Patrones de llamado a la acción (uno por línea)",
                    CreativeState.kit_cta_patterns,
                    CreativeState.set_kit_cta_patterns,
                ),
                spacing="3",
                width="100%",
                align_items="start",
            ),
            value="voice",
        ),
        rx.accordion.item(
            header="Visual",
            content=rx.vstack(
                _labeled_area(
                    "Paleta de colores (hex, separados por coma)",
                    CreativeState.kit_palette,
                    CreativeState.set_kit_palette,
                    "#0A3D2E, #F2C94C",
                ),
                rx.text(
                    "El logo, la plantilla de marca y las imágenes de referencia se "
                    "gestionan aparte (subida a R2 pendiente en este corte).",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                spacing="3",
                width="100%",
                align_items="start",
            ),
            value="visual",
        ),
        rx.accordion.item(
            header="Restricciones",
            content=rx.vstack(
                _labeled_area(
                    "Palabras vetadas (una por línea)",
                    CreativeState.kit_banned_words,
                    CreativeState.set_kit_banned_words,
                ),
                _labeled_area(
                    "Claims prohibidos (uno por línea)",
                    CreativeState.kit_forbidden_claims,
                    CreativeState.set_kit_forbidden_claims,
                ),
                callout(
                    "Esto se comprueba siempre, incluso si desactivas el resto.",
                    "warn",
                    icon="shield-alert",
                ),
                spacing="3",
                width="100%",
                align_items="start",
            ),
            value="restrictions",
        ),
        collapsible=True,
        type="multiple",
        default_value=["identity"],
        variant="surface",
        width="100%",
    )


def brand_index() -> rx.Component:
    return _screen(
        "Tu marca",
        "El sustrato de marca del que sale cada pieza.",
        _padded(
            rx.cond(CreativeState.kit_error != "", _error_callout(CreativeState.kit_error)),
            rx.cond(
                CreativeState.kit_notice != "",
                callout(CreativeState.kit_notice, "ok", icon="circle-check"),
            ),
            readiness_panel(),
            rx.cond(
                CreativeState.kit_loading,
                skeleton_rows(1, height="16rem", radius=T.RADIUS_CARD),
                rx.vstack(
                    _kit_accordion(),
                    rx.hstack(
                        rx.spacer(),
                        button_link(
                            "Perfil de voz →",
                            variant="soft",
                            size="2",
                            href="/brand/voice",
                        ),
                        rx.button(
                            rx.icon("save", size=15),
                            "Guardar kit",
                            on_click=CreativeState.save_kit_form,
                            size="2",
                        ),
                        width="100%",
                        spacing="3",
                    ),
                    spacing="4",
                    width="100%",
                ),
            ),
        ),
    )


# ---------------------------------------------------------------------------
# /brand/voice — HITL #0 (§6.3: each field next to its evidence)


def _tone_row(row: ToneRowVM) -> rx.Component:
    return rx.table.row(
        rx.table.cell(row.label),
        rx.table.cell(row.value.to_string(), text_align="right"),
        rx.table.cell(row.kit_value.to_string(), text_align="right"),
        rx.table.cell(
            rx.cond(
                row.differs,
                tone_badge("difiere", "warn"),
                rx.fragment(),
            )
        ),
    )


def _source_row(source: SourceVM) -> rx.Component:
    return rx.hstack(
        rx.icon("file-text", size=14, color=T.TEXT_FAINT),
        rx.text(source.kind_label, size="2", weight="medium"),
        rx.text("«", source.excerpt, "»", size="2", color=T.TEXT_MUTED),
        spacing="2",
        align="center",
        width="100%",
    )


def _chip(text: rx.Var[str]) -> rx.Component:
    return rx.badge(text, variant="surface", color_scheme="gray", size="1")


def _voice_profile_card() -> rx.Component:
    proposal = CreativeState.voice_proposal
    return _card(
        rx.hstack(
            rx.heading(
                "Perfil de voz propuesto · v", proposal.version.to_string(), size="4", as_="h2"
            ),
            rx.spacer(),
            tone_badge(proposal.status_label, "warn", size="2"),
            width="100%",
            align="center",
        ),
        rx.table.root(
            rx.table.header(
                rx.table.row(
                    rx.table.column_header_cell("Ejes de tono"),
                    rx.table.column_header_cell("destilado", text_align="right"),
                    rx.table.column_header_cell("del kit", text_align="right"),
                    rx.table.column_header_cell(""),
                )
            ),
            rx.table.body(rx.foreach(proposal.tone_rows, _tone_row)),
            variant="surface",
            width="100%",
        ),
        rx.cond(
            proposal.lexicon.length() > 0,
            rx.vstack(
                rx.text("Léxico propio", size="1", color=T.TEXT_MUTED),
                rx.hstack(rx.foreach(proposal.lexicon, _chip), spacing="2", wrap="wrap"),
                spacing="1",
                align_items="start",
                width="100%",
            ),
        ),
        rx.cond(
            proposal.avoid_lexicon.length() > 0,
            rx.vstack(
                rx.text("Léxico a evitar", size="1", color=T.TEXT_MUTED),
                rx.hstack(rx.foreach(proposal.avoid_lexicon, _chip), spacing="2", wrap="wrap"),
                spacing="1",
                align_items="start",
                width="100%",
            ),
        ),
        rx.cond(
            proposal.sources.length() > 0,
            rx.vstack(
                rx.text("Fuentes", size="1", color=T.TEXT_MUTED),
                rx.foreach(proposal.sources, _source_row),
                spacing="2",
                align_items="start",
                width="100%",
            ),
        ),
        rx.hstack(
            rx.spacer(),
            button_link(
                # S1 distills deterministically from the kit, so editing the proposal
                # = editing the kit and distilling again.
                rx.icon("pencil", size=15),
                "Editar el kit",
                variant="soft",
                size="2",
                href="/brand",
            ),
            rx.button(
                rx.icon("refresh-cw", size=15),
                "Volver a destilar",
                variant="soft",
                size="2",
                on_click=CreativeState.distill_voice,
            ),
            rx.button(
                rx.icon("circle-check", size=15),
                "Aprobar",
                size="2",
                on_click=CreativeState.approve_voice_version(proposal.version),
                disabled=~proposal.can_approve,
            ),
            width="100%",
            spacing="3",
        ),
    )


def _voice_empty_state() -> rx.Component:
    """No proposal yet. When the kit is not distillable, say WHAT is missing and where
    to fix it (the §6.3 InsufficientEvidence posture) instead of a bare button."""
    return _card(
        rx.heading("Aún no hay un perfil de voz propuesto", size="4", as_="h2"),
        rx.cond(
            CreativeState.readiness & CreativeState.readiness.can_distill,
            rx.vstack(
                rx.text(
                    "El brand kit tiene evidencia suficiente. Destila la primera "
                    "propuesta y revísala antes de aprobar.",
                    size="2",
                    color=T.TEXT_MUTED,
                ),
                rx.button(
                    rx.icon("sparkles", size=15),
                    "Destilar del brand kit",
                    on_click=CreativeState.distill_voice,
                    size="2",
                ),
                spacing="3",
                align_items="start",
            ),
            rx.vstack(
                rx.text(
                    "No hay evidencia suficiente para proponer una voz sin inventarla. "
                    "Completa esto primero:",
                    size="2",
                    color=T.TEXT_MUTED,
                ),
                rx.cond(
                    CreativeState.readiness,
                    rx.foreach(CreativeState.readiness.gaps, _gap_row),
                ),
                spacing="3",
                align_items="start",
                width="100%",
            ),
        ),
    )


def _voice_section() -> rx.Component:
    """Voice, folded into /brand (founder, 2026-08-18): in S1 the profile derives
    deterministically from the kit, so a dedicated review screen was ceremony. The
    approval (HITL #0) survives as an ACTION here; a separate evidence screen returns
    with LLM distillation (S2/S3), where there is real evidence to review."""
    return rx.vstack(
        rx.heading("Voz de marca", size="5", as_="h2"),
        rx.text(
            "Se activa con tu aprobación; es la voz con la que se escribe cada pieza.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        _voice_body(),
        spacing="3",
        width="100%",
        margin_top="1.5rem",
    )


def _voice_body() -> rx.Component:
    return rx.vstack(
        rx.cond(CreativeState.voice_error != "", _error_callout(CreativeState.voice_error)),
        rx.cond(
            CreativeState.voice_active,
            callout(
                rx.text(
                    "Perfil activo: v",
                    CreativeState.voice_active.version.to_string(),
                    ". Aprobar una nueva propuesta lo reemplaza.",
                ),
                "ok",
                icon="badge-check",
            ),
        ),
        rx.cond(
            CreativeState.voice_loading,
            skeleton_rows(1, height="14rem", radius=T.RADIUS_CARD),
            rx.cond(
                CreativeState.voice_proposal,
                _voice_profile_card(),
                _voice_empty_state(),
            ),
        ),
        spacing="3",
        width="100%",
    )


# ---------------------------------------------------------------------------
# /create — the brief (§6.4)


def _objective_button(value: str, label: str) -> rx.Component:
    """The chosen objective is solid in the `ok` tone, the others soft gray. Two buttons
    under a `cond` rather than a conditional `color_scheme`: the tone's scale comes
    from `T.tone_scheme`, which is a Python mapping, not a Var."""
    selected = CreativeState.brief_objective == value
    return rx.cond(
        selected,
        rx.button(
            label,
            variant="solid",
            on_click=CreativeState.set_objective(value),
            size="2",
            **T.tone_scheme("ok"),
        ),
        rx.button(
            label,
            variant="soft",
            color_scheme="gray",
            on_click=CreativeState.set_objective(value),
            size="2",
        ),
    )


def _route_option(option: RouteOptionVM) -> rx.Component:
    """One submodule of the image accordion — visible even when blocked, with the
    reason; GENERATE carries its ⚠ warning BEFORE being chosen."""
    selected = CreativeState.selected_route == option.key
    header = rx.hstack(
        rx.cond(
            selected,
            rx.icon("circle-dot", size=16, color=T.tone_color("accent", 9)),
            rx.icon("circle", size=16, color=T.TEXT_FAINT),
        ),
        rx.text(option.title, size="2", weight="medium"),
        rx.cond(
            option.badge != "",
            rx.badge(option.badge, color_scheme=option.badge_tone, variant="soft", size="1"),
        ),
        rx.spacer(),
        rx.text(option.cost_label, size="1", color=T.TEXT_MUTED),
        width="100%",
        align="center",
    )
    expanded = rx.vstack(
        rx.text(option.description, size="2", color=T.TEXT_MUTED),
        rx.cond(
            option.warning != "",
            callout(option.warning, "error"),
        ),
        rx.cond(
            option.needs_upload,
            rx.vstack(
                dropzone(
                    rx.vstack(
                        rx.icon("image-up", size=22, color=T.TEXT_FAINT),
                        rx.text("Arrastra tu foto o haz clic para elegirla", size="2"),
                        align="center",
                        spacing="2",
                    ),
                    upload_id="creative_photo",
                    accept={"image/*": [".png", ".jpg", ".jpeg", ".webp"]},
                    max_files=1,
                    on_drop=CreativeState.handle_photo_upload(
                        rx.upload_files(upload_id="creative_photo")
                    ),
                    variant="compact",
                    padding="1.5rem",
                    width="100%",
                ),
                rx.cond(
                    CreativeState.staged_media_name != "",
                    rx.hstack(
                        rx.icon("circle-check", size=14, color=T.tone_color("ok", 9)),
                        rx.text("Foto lista: ", CreativeState.staged_media_name, size="2"),
                        align="center",
                    ),
                ),
                rx.cond(
                    CreativeState.upload_error != "",
                    rx.text(CreativeState.upload_error, size="2", color=T.tone_color("error", 11)),
                ),
                spacing="2",
                width="100%",
                align_items="start",
            ),
        ),
        spacing="3",
        width="100%",
        align_items="start",
        padding_top="0.5rem",
    )
    return rx.cond(
        option.enabled,
        choice_card(
            header,
            rx.cond(selected, expanded),
            selected=selected,
            on_select=CreativeState.select_route(option.key),
            width="100%",
        ),
        choice_card(
            header,
            rx.text(option.disabled_reason, size="1", color=T.TEXT_MUTED),
            selected=False,
            disabled=True,
            width="100%",
        ),
    )


def _create_form() -> rx.Component:
    return rx.vstack(
        _card(
            rx.text("Objetivo", size="2", weight="medium"),
            rx.hstack(
                _objective_button("awareness", "Reconocimiento"),
                _objective_button("consideration", "Consideración"),
                _objective_button("lead", "Captar contacto"),
                _objective_button("sale", "Vender"),
                spacing="2",
                wrap="wrap",
            ),
            rx.text("Tipo de pieza", size="2", weight="medium"),
            rx.select.root(
                rx.select.trigger(width="100%"),
                rx.select.content(
                    rx.foreach(
                        CreativeState.content_type_choices,
                        lambda pair: rx.select.item(pair[1], value=pair[0]),
                    ),
                ),
                value=CreativeState.brief_content_type,
                on_change=CreativeState.set_content_type,
            ),
            rx.text("Tema o producto", size="2", weight="medium"),
            rx.text_area(
                value=CreativeState.brief_topic,
                on_change=CreativeState.set_brief_topic,
                placeholder="Qué anuncia esta pieza",
                width="100%",
                rows="2",
            ),
            rx.text("Plataforma y formato", size="2", weight="medium"),
            rx.hstack(
                tone_badge("Instagram · Post de feed 4:5", "ok"),
                # D8: the 9:16 is its own render inside Meta's safe zones, never a crop of
                # the 4:5; it comes in a later cut.
                rx.hstack(
                    rx.text("Anuncio en Reels 9:16", size="2", color=T.TEXT_MUTED),
                    soon_badge(),
                    spacing="2",
                    align="center",
                ),
                spacing="2",
                wrap="wrap",
            ),
            rx.text("Destino", size="2", weight="medium"),
            rx.hstack(
                rx.button(
                    "Orgánico",
                    variant=rx.cond(CreativeState.brief_intent == "organic", "solid", "soft"),
                    color_scheme="gray",
                    on_click=CreativeState.set_intent("organic"),
                    size="2",
                ),
                rx.button(
                    "Anuncio",
                    variant=rx.cond(CreativeState.brief_intent == "ads", "solid", "soft"),
                    color_scheme="gray",
                    on_click=CreativeState.set_intent("ads"),
                    size="2",
                ),
                rx.button(
                    "Ambos",
                    variant=rx.cond(CreativeState.brief_intent == "both", "solid", "soft"),
                    color_scheme="gray",
                    on_click=CreativeState.set_intent("both"),
                    size="2",
                ),
                spacing="2",
            ),
        ),
        _card(
            rx.text("La imagen", size="2", weight="medium"),
            rx.text(
                "El orden ES la recomendación: de «ningún píxel se toca» a «la imagen se inventa».",
                size="1",
                color=T.TEXT_MUTED,
            ),
            rx.foreach(CreativeState.route_options, _route_option),
        ),
        _card(
            rx.text("Restricciones opcionales", size="2", weight="medium"),
            rx.input(
                value=CreativeState.brief_must_mention,
                on_change=CreativeState.set_brief_must_mention,
                placeholder="Debe mencionar (ej.: envío gratis)",
                width="100%",
            ),
            rx.input(
                value=CreativeState.brief_must_avoid,
                on_change=CreativeState.set_brief_must_avoid,
                placeholder="Debe evitar (ej.: barato)",
                width="100%",
            ),
        ),
        rx.hstack(
            rx.spacer(),
            rx.button(
                rx.icon("sparkles", size=16),
                "Generar borrador",
                on_click=CreativeState.submit_brief_form,
                loading=CreativeState.is_submitting,
                size="3",
            ),
            width="100%",
        ),
        spacing="4",
        width="100%",
    )


def _create_blocked() -> rx.Component:
    """§6.1: never a disabled generate button without an explanation + the fix link."""
    return _card(
        rx.heading("La marca aún no está lista para generar", size="4", as_="h2"),
        rx.text(
            "Antes de encargar contenido hay que completar el sustrato: es lo que hace "
            "que cada pieza suene a TU marca.",
            size="2",
            color=T.TEXT_MUTED,
        ),
        rx.cond(
            CreativeState.readiness,
            rx.foreach(CreativeState.readiness.gaps, _gap_row),
        ),
    )


def create_index() -> rx.Component:
    """/create is the content generator (`content_generator.py`), moved here from
    /signals (§ request 2026-09-30). The BrandReadiness gate is lifted for now: the
    screen no longer swaps the form for `_create_blocked()`. The service still refuses
    a brand with no kit or no voice at all, and that refusal shows as the generator's
    error. `_create_form()` / `_create_blocked()` stay, unrouted, for when the gate
    comes back. Since the same day it is a step-by-step wizard like the Brand Kit
    (`content_generator.generator_page`)."""
    return generator_page()


# ---------------------------------------------------------------------------
# /drafts — the POST gallery (QUA-118)


# m-24842981 (CREAR-3): one glyph per card state (`planner_vm.CARD_STATES`).
_CARD_STATE_ICON = {
    "review": "eye",
    "missing": "circle-alert",
    "ready": "circle-check",
    "scheduled": "calendar-check",
    "used": "history",
    "discarded": "circle-x",
    "drafting": "loader",
    "preparing": "loader",
}
# The glyph on each card's one main button, by what it does (`planner_vm.CARD_ACTION_*`).
_CARD_ACTION_ICON = {
    CARD_ACTION_REVIEW: "pencil-line",
    CARD_ACTION_SCHEDULE: "calendar-plus",
    CARD_ACTION_VIEW: "eye",
    CARD_ACTION_PLANNER: "calendar-days",
    CARD_ACTION_WAIT: "loader",
}


def _gallery_state_badge(post) -> rx.Component:
    """The publication's state on its media, in words: glyph + «Por revisar» · «Le falta
    algo» · «Lista para programar» · «Ya salió» · «Descartada» (m-24842981)."""
    return rx.box(
        rx.match(
            post.card_state,
            *[(key, rx.icon(icon, size=12)) for key, icon in _CARD_STATE_ICON.items()],
            rx.icon("circle", size=12),
        ),
        rx.text(post.card_label, as_="span"),
        class_name="q-gstate q-gstate--" + post.gallery_state,
    )


def _card_main_button(post, *, approved: bool = False) -> rx.Component:
    """The card's ONE main button (m-24842981): «Revisar» while it waits for you,
    «Programar» once it is ready, «Ver» when there is nothing left to do. Never filled,
    because it repeats on every card (§10.20-3): soft accent when it asks something of the
    owner, soft gray when it only shows; disabled, saying «Preparando
    el video final», while its final is being made (review 2026-10-24, finding 8)."""

    # m-24986801: from «Aprobados», Tu semana's way back says «‹ Aprobados»
    assign = GalleryState.assign_from_approved if approved else GalleryState.assign

    def icon() -> rx.Component:
        return rx.match(
            post.card_action,
            *[(key, rx.icon(name, size=15)) for key, name in _CARD_ACTION_ICON.items()],
            rx.icon("eye", size=15),
        )

    return rx.cond(
        post.card_action == CARD_ACTION_SCHEDULE,
        rx.button(
            icon(),
            post.card_action_label,
            variant="soft",
            size="2",
            width="100%",
            min_height=T.TAP,
            on_click=assign(post.post_id),
        ),
        rx.cond(
            # «Programada»: already on the calendar — «Ver en Tu semana» opens it there.
            post.card_action == CARD_ACTION_PLANNER,
            rx.button(
                icon(),
                post.card_action_label,
                variant="soft",
                color_scheme="gray",
                size="2",
                width="100%",
                min_height=T.TAP,
                on_click=assign(post.post_id),
            ),
            rx.cond(
                post.card_action == CARD_ACTION_WAIT,
                rx.vstack(
                    rx.button(
                        icon(),
                        post.card_action_label,
                        variant="soft",
                        color_scheme="gray",
                        size="2",
                        width="100%",
                        min_height=T.TAP,
                        disabled=True,
                    ),
                    # «Por aprobar» does not refresh on its own: say how long it takes
                    # and that the owner can leave (UX review, PR #274).
                    rx.text(
                        "Tarda unos minutos. Puedes salir: cuando esté lista aquí podrás "
                        "elegir el día y la hora.",
                        size="1",
                        color=T.TEXT_MUTED,
                    ),
                    spacing="1",
                    width="100%",
                ),
                rx.cond(
                    post.card_action == CARD_ACTION_REVIEW,
                    button_link(
                        icon(),
                        post.card_action_label,
                        href=post.detail_href,
                        variant="soft",
                        size="2",
                        width="100%",
                        min_height=T.TAP,
                    ),
                    button_link(
                        icon(),
                        post.card_action_label,
                        href=post.detail_href,
                        variant="soft",
                        color_scheme="gray",
                        size="2",
                        width="100%",
                        min_height=T.TAP,
                    ),
                ),
            ),
        ),
    )


STORY_BADGE = "Historia"


def _story_share(post) -> rx.Component:
    """«Abrir en Instagram» on an approved historia, on Android only (founder 2026-11-16):
    the phone's share panel hands the file to Instagram's story composer, where the
    owner adds the music. An iPhone or a computer never sees it — «Descargar» stays on
    the historia's own page, as before."""
    return rx.cond(
        (post.story_share_url != "") & GalleryState.story_share_here,
        story_share_block(
            post.story_share_url,
            story_share_button_id(post.post_id),
            GalleryState.handle_story_share,
        ),
    )


def _gallery_card(post, *, approved: bool = False) -> rx.Component:
    """One publication of «Por aprobar», picture first: its state in words on the media
    (a ready one is solid, one that is not ready has a dashed frame), whether it is
    already proven («Ya probada» / «Por probar», with the visible help in the body), and
    ONE main button for what the owner has to do with it (m-24842981), then the soft gray
    secondaries, then «Descartar», last, while it can still be thrown out; the picture
    opens it."""
    busy = GalleryState.busy_post_id == post.post_id
    # m-25418624: «Aprobados» says every reason; «Por aprobar» not «not approved»
    note = post.readiness_note if approved else post.card_note
    can_discard = (
        post.can_review
        | ((post.gallery_state == "schedulable") & ~post.in_calendar)
        | post.can_discard_failed  # m-25406906: approved, its video final failed
    )
    actions = rx.box(
        # founder 2026-10-24: the vista previa expired — a new piece from the same request
        rx.cond(
            post.preview_expired,
            rx.vstack(
                rx.button(
                    rx.icon("refresh-cw", size=15),
                    RECREATE_LABEL,
                    variant="soft",
                    size="2",
                    width="100%",
                    min_height=T.TAP,
                    disabled=busy,
                    on_click=GalleryState.recreate_post(post.post_id),
                ),
                # founder 2026-10-24: what it uses, before it is pressed
                rx.cond(
                    post.recreate_note != "",
                    rx.text(post.recreate_note, size="2", color=T.TEXT_MUTED),
                ),
                spacing="1",
                width="100%",
            ),
            rx.cond(
                post.final_lost,
                create_another_button(),
                _card_main_button(post, approved=approved),
            ),
        ),
        # founder 2026-11-16 (UX review): right under the main button
        _story_share(post),
        # On a ready card the main button opens Tu semana, and on a «preparing» card it
        # is disabled, so opening the publication gets its own quiet link — it never
        # depends on knowing the picture is tappable (the picture is hidden from
        # keyboard and screen readers).
        rx.cond(
            (post.card_action == CARD_ACTION_SCHEDULE) | (post.card_action == CARD_ACTION_WAIT),
            button_link(
                rx.icon("eye", size=15),
                "Ver publicación",
                href=post.detail_href,
                variant="soft",
                color_scheme="gray",
                size="2",
                width="100%",
                min_height=T.TAP,
            ),
        ),
        card_promotion_link(post, full_width=True),
        rx.cond(
            can_discard,
            rx.button(
                rx.icon("circle-x", size=15),
                "Descartar",
                variant="soft",
                color_scheme="gray",
                size="2",
                width="100%",
                min_height=T.TAP,
                disabled=busy,
                on_click=GalleryState.ask_reject_post(post.post_id, post.title),
            ),
        ),
        class_name="q-gcard-actions",
    )
    return rx.box(
        rx.link(
            media_fill(grid_src(post.grid_url, post.thumbnail_url), post.video_url, post.kind),
            rx.box(class_name="q-gcard-shade"),
            rx.box(_gallery_state_badge(post), class_name="q-gcard-tl"),
            # «Ya probada» / «Por probar» only where it helps decide whether to repeat it
            # (ready and already-out cards: `planner_vm.HISTORY_CARD_STATES`).
            rx.cond(
                (post.temperature != "") & (post.history_word != ""),
                rx.box(
                    temperature_icon(post.temperature == TEMPERATURE_COLD, 15),
                    rx.text(post.history_word, as_="span"),
                    class_name="q-temp q-temp--big q-temp--" + post.temperature,
                ),
            ),
            rx.box(kind_chip(post.kind, post.kind_label, glass=True), class_name="q-gcard-bl"),
            href=post.detail_href,
            # The main button is the accessible way in; the picture is a touch shortcut,
            # so it stays out of the tab order and the screen reader (no double stop).
            tab_index=-1,
            aria_hidden="true",
            class_name="q-gcard-media q-link-inherit",
        ),
        rx.box(
            rx.text(post.title, class_name="q-gcard-title", style=T.CLAMP_2),
            # m-25120706: why a «Publicación del mes» is here — «Te la preparamos para …»
            rx.cond(
                post.occasion_label != "",
                rx.box(
                    tone_badge(post.occasion_label, "info", icon="calendar-heart"),
                    class_name="q-gcard-occasion",
                ),
            ),
            # founder 2026-11-16: a historia says so, glyph and word (never colour alone)
            rx.cond(post.is_story, destination_badge("story", STORY_BADGE)),
            rx.cond(
                post.content_kind_label != "",
                rx.badge(post.content_kind_label, color_scheme="gray", variant="surface"),
            ),
            campaign_badge(post.campaign_name, post.campaign_color),  # QUA-143
            # m-24828907: «Se elimina en N días» / «Contenido eliminado»
            rx.cond(
                post.retention_label != "",
                rx.cond(
                    post.retention_tone == "warn",
                    tone_badge(post.retention_label, "warn", icon="clock"),
                    tone_badge(post.retention_label, "neutral", icon="archive-x"),
                ),
            ),
            rx.flex(
                rx.text(post.card_media_label, size="1", color=T.TEXT_MUTED),
                rx.cond(
                    post.in_calendar & (post.card_state != "scheduled"),
                    rx.box(
                        rx.icon("calendar-check", size=11), "En calendario", class_name="q-gmeta"
                    ),
                ),
                wrap="wrap",
                gap="0.4rem",
                align="center",
            ),
            # founder 2026-10-24: «Apruébala antes del jueves 30 de octubre para tener el
            # video final.» while the vista previa waits for approval
            rx.cond(
                post.expiry_note != "",
                rx.hstack(
                    rx.icon("clock", size=13, flex_shrink="0"),
                    rx.text(post.expiry_note, size="2"),
                    class_name="q-gcard-note",
                    align="start",
                    spacing="1",
                ),
            ),
            # m-24842981: what «Ya probada» / «Por probar» means, in sight (never `title=`)
            rx.cond(
                post.history_help != "",
                rx.text(post.history_help, size="1", color=T.TEXT_MUTED),
            ),
            rx.cond(
                note != "",
                rx.hstack(
                    rx.icon("triangle-alert", size=13, flex_shrink="0"),
                    rx.text(note, size="1"),
                    class_name="q-gcard-note",
                    align="start",
                    spacing="1",
                ),
            ),
            # m-25112921: a Clip with avatars — how they go, «Intentar de nuevo» / «Quitar»
            # (nothing for any other card)
            clip_wait_box(post.post_id),
            class_name="q-gcard-body",
        ),
        actions,
        # The hot/cold glow only where its word («Por probar» / «Ya probada») is shown.
        class_name="q-gcard q-gcard--"
        + post.gallery_state
        + " q-chip-temp"
        + rx.cond(post.history_word != "", " q-chip-temp--" + post.temperature, ""),
    )


def _pending_card(post) -> rx.Component:
    """`rx.foreach`'s one-argument render function for «Por aprobar»'s cards."""
    return _gallery_card(post)


#: m-25019224 (UX review): discarding an own upload only takes it off «Aprobados».
DISCARD_OWN_TEXT = "deja de aparecer en Aprobados. Lo que ya salió sigue en tu Instagram."


#: m-25019224: the heading of an own upload's text on its page.
OWN_MEDIA_TEXT_TITLE = "Texto que salió"


def _gallery_reject_dialog() -> rx.Component:
    return discard_dialog(
        open_=GalleryState.reject_post_id != "",
        description=rx.cond(
            GalleryState.reject_post_failed_final,
            "«"
            + GalleryState.reject_post_title
            + "» "
            + DISCARD_FAILED_FINAL_TEXT
            + rx.cond(GalleryState.reject_post_gives_back, DISCARD_PARTS_SECONDS_TEXT, ""),
            rx.cond(
                GalleryState.reject_post_own,
                # m-25019224: an own upload — nothing is deleted from Instagram
                "«" + GalleryState.reject_post_title + "» " + DISCARD_OWN_TEXT,
                "«" + GalleryState.reject_post_title + "» se descarta y no se genera "
                "nada nuevo. No se podrá aprobar ni publicar.",
            ),
        ),
        on_confirm=GalleryState.confirm_reject_post,
        on_open_change=GalleryState.set_reject_post_open,
    )


def _state_chip(value: str, label: str) -> rx.Component:
    """A state filter: the word and its count. «Todas» first, with no number: the tab
    already says the total (m-25418624)."""
    return choice_chip(
        label,
        selected=GalleryState.state_filter == value,
        count=None if value == GALLERY_FILTER_ALL else GalleryState.state_counts[value],
        on_click=GalleryState.set_state_filter(value),
    )


_KIND_SELECT_ID = "drafts-kind-filter"


def _gallery_toolbar() -> rx.Component:
    return rx.flex(
        # m-24986801 (UX review): the same visible «Tipo» label as «Aprobados»
        filter_select(
            "Tipo",
            rx.select.item("Todos los tipos", value=GALLERY_FILTER_ALL),
            rx.foreach(
                GalleryState.content_kind_options,
                lambda option: rx.select.item(option.label, value=option.value),
            ),
            select_id=_KIND_SELECT_ID,
            value=GalleryState.content_kind_filter,
            on_change=GalleryState.set_content_kind_filter,
        ),
        rx.cond(
            GalleryState.show_state_chips,
            filter_row(
                _state_chip(GALLERY_FILTER_ALL, "Todas"),
                # A state with nothing in it is noise on a phone: shown only when it has
                # publications or is the one selected (UX review, m-24842981).
                *[
                    rx.cond(
                        (GalleryState.state_counts[value] > 0)
                        | (GalleryState.state_filter == value),
                        _state_chip(value, label),
                    )
                    for value, label in PENDING_STATE_FILTERS
                ],
                label="Estado",
                width="auto",  # beside «Tipo», not on its own line
            ),
        ),
        rx.cond(GalleryState.is_filtered, clear_filters_button(GalleryState.clear_filters)),
        rx.spacer(),
        # soft: the cards' «Revisar» is the screen's one solid button
        button_link(
            rx.icon("sparkles", size=15),
            "Crear publicación",
            href="/create",
            variant="soft",
            size="2",
            # hidden on a phone: the bottom bar already has «Crear»
            class_name="q-gfilter q-list-create",
        ),
        wrap="wrap",
        gap="0.75rem",
        align="center",
        width="100%",
    )


def _gallery_empty() -> rx.Component:
    return rx.cond(
        GalleryState.is_filtered & (GalleryState.pending_count > 0),
        empty_state(
            "filter",
            "Nada con esos filtros",
            "Prueba otro tipo u otro estado, o quita los filtros.",
            action=rx.button(
                "Quitar filtros",
                variant="soft",
                size="2",
                min_height=T.TAP,
                on_click=GalleryState.clear_filters,
            ),
            card=True,
        ),
        # m-24986801 (N8): nothing waits — say so; «Aprobados» is in the menu (§12.5: one action)
        empty_state(
            "circle-check",
            "¡Al día! Nada espera tu aprobación",
            "Cuando crees una publicación, llega aquí para que la revises.",
            action=button_link(
                rx.icon("sparkles", size=16),
                "Crear publicación",
                href="/create",
                size="3",
                min_height=T.TAP,
            ),
            card=True,
        ),
    )


def list_tabs(posts_label: rx.Var[str], stickers_label: rx.Var[str]) -> rx.Component:
    """«Publicaciones (3)» | «Stickers y videos (5)» (m-24986801): the same two lists on
    «Por aprobar» and «Aprobados», the number in the words, `?ver=` in the address."""
    return rx.segmented_control.root(
        rx.segmented_control.item(posts_label, value=VIEW_POSTS),
        rx.segmented_control.item(stickers_label, value=VIEW_STICKERS),
        value=GalleryState.view,
        on_change=GalleryState.set_view,
        size="2",
        aria_label="Qué ver",
        max_width="100%",
        class_name="q-list-tabs",
    )


def list_panel(view: str, *children: rx.Component) -> rx.Component:
    """One list's body. Both stay mounted (each reads its own data and keeps the other
    tab's number); the one not chosen is hidden — `display: none`, so out of the
    accessibility tree too."""
    return rx.vstack(
        *children,
        display=rx.cond(GalleryState.view == view, "flex", "none"),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _discarded_fold() -> rx.Component:
    """Discarded publications, folded at the foot of «Por aprobar» (founder decision D2):
    out of the way, and still there to create again."""
    return rx.cond(
        GalleryState.discarded_count > 0,
        rx.el.details(
            fold_summary("Descartadas (" + GalleryState.discarded_count.to_string() + ")"),
            rx.box(
                rx.foreach(GalleryState.discarded, _pending_card),
                class_name="q-gallery q-gallery--cards",
            ),
            width="100%",
            class_name="q-fold",
        ),
    )


def load_error(retry_label: str = "Reintentar") -> rx.Component:
    """The list failed to load (or to reload): say so, with a way to try again —
    never an empty state that claims there is nothing (shared by both lists)."""
    return rx.cond(
        GalleryState.error != "",
        rx.vstack(
            callout(GalleryState.error, "error"),
            rx.button(
                rx.icon("refresh-cw", size=15),
                retry_label,
                variant="soft",
                size="2",
                min_height=T.TAP,
                on_click=GalleryState.reload,
            ),
            spacing="2",
            width="100%",
        ),
    )


def _pending_posts() -> rx.Component:
    return list_panel(
        VIEW_POSTS,
        load_error(),
        # With nothing pending, filters are noise and «Crear publicación» is in the empty state.
        rx.cond(GalleryState.pending_count > 0, _gallery_toolbar()),
        rx.cond(
            GalleryState.loading,
            rx.box(
                *[skeleton_rows(1, height="20rem", radius=T.RADIUS_CARD) for _ in range(6)],
                class_name="q-gallery q-gallery--cards",
            ),
            rx.vstack(
                rx.cond(
                    GalleryState.visible_count > 0,
                    rx.vstack(
                        # m-25418624: the tab says the total; this only what a filter leaves
                        rx.cond(
                            GalleryState.visible_count < GalleryState.pending_count,
                            rx.text(GalleryState.pending_count_line, size="1", color=T.TEXT_MUTED),
                        ),
                        rx.box(
                            rx.foreach(GalleryState.visible, _pending_card),
                            class_name="q-gallery q-gallery--cards",
                        ),
                        spacing="2",
                        width="100%",
                        align_items="start",
                    ),
                    # A failed load says so above: never «¡Al día!» over it.
                    rx.cond(GalleryState.error != "", rx.fragment(), _gallery_empty()),
                ),
                _discarded_fold(),
                spacing="3",
                width="100%",
                align_items="start",
            ),
        ),
    )


def drafts_index() -> rx.Component:
    """«Por aprobar» (m-24986801, docs/ux-aprobados-y-menus.md §2): only what waits for
    the owner's decision, in two lists — publications (Por revisar · Creándose, the
    discarded folded at the foot) and the season's stickers and videos. What they
    approve leaves the list for «Aprobados»."""
    from .seasonal_state import SeasonalState  # noqa: PLC0415
    from .seasonal_ui import drafts_section  # noqa: PLC0415

    return _screen(
        "Por aprobar",
        "Lo que espera tu visto bueno: nada sale sin que tú lo apruebes.",
        _padded(
            list_tabs(GalleryState.posts_tab_label, SeasonalState.pending_tab_label),
            _pending_posts(),
            clip_wait_watcher(),  # m-25112921: the Clips waiting for their avatars
            list_panel(VIEW_STICKERS, drafts_section()),
            _gallery_reject_dialog(),
        ),
    )


# ---------------------------------------------------------------------------
# /drafts/[draft_id] — HITL #2 (§6.5)


def _variant_selector(variant: CopyVariantVM) -> rx.Component:
    selected = CreativeState.selected_variant_id == variant.variant_id
    return rx.button(
        # the chosen one has its check, so it never differs by colour alone
        rx.cond(
            variant.passed,
            rx.cond(selected, rx.icon("check", size=14)),
            rx.icon("triangle-alert", size=14),
        ),
        variant.label,
        # never filled (§10.20-3): soft accent when chosen; a failed one keeps its error
        # tone and is outlined when chosen
        variant=rx.cond(selected & ~variant.passed.bool(), "surface", "soft"),
        color_scheme=rx.cond(
            variant.passed,
            rx.cond(selected, T.tone_scale("accent"), "gray"),
            T.tone_scale("error"),
        ),
        on_click=CreativeState.select_variant(variant.variant_id),
        disabled=CreativeState.version_loading | CreativeState.edit_mode,
        aria_pressed=rx.cond(selected, "true", "false"),
        min_height="44px",
        size="2",
    )


def _blocking_item(message: rx.Var[str]) -> rx.Component:
    return rx.hstack(
        rx.icon("shield-x", size=14, color=T.tone_color("error", 9)),
        rx.text(message, size="2", color=T.tone_color("error", 11)),
        align="center",
    )


def _drafting_panel() -> rx.Component:
    """Real staged progress (§6.4), not a blind spinner; the poll gives up at 5 min."""
    return _card(
        rx.hstack(
            loading_spinner("md"),
            rx.heading(
                rx.cond(
                    CreativeState.draft.queue.label != "",
                    CreativeState.draft.queue.label,
                    rx.cond(
                        CreativeState.draft.long_design,
                        LONG_DESIGN_TITLE,
                        "Creando tu publicación…",
                    ),
                ),
                size="4",
                as_="h2",
            ),
            rx.spacer(),
            rx.cond(
                ~CreativeState.draft.recovering,
                rx.text(CreativeState.poll_elapsed_label, size="1", color=T.TEXT_MUTED),
            ),
            width="100%",
            align="center",
        ),
        # m-25419940: while the video is recovered, no stages or clock: only the notice
        rx.cond(
            CreativeState.draft.recovering,
            rx.text(PREVIEW_RECOVERING_TEXT, role="status", size="1", color=T.TEXT_MUTED),
            rx.fragment(
                rx.hstack(
                    *[tone_badge(stage, "info", size="2") for stage in GENERATION_STAGES],
                    spacing="2",
                ),
                rx.text(
                    rx.cond(
                        CreativeState.draft.long_design,
                        LONG_DESIGN_TEXT,
                        rx.cond(
                            CreativeState.poll_timed_out,
                            # it no longer reads: nothing updates on its own
                            "Texto → imagen → revisión.",
                            "Texto → imagen → revisión. La pantalla se actualiza sola.",
                        ),
                    ),
                    size="1",
                    color=T.TEXT_MUTED,
                ),
            ),
        ),
    )


def _cancelled_title() -> rx.Var[str]:
    return rx.cond(CreativeState.draft.queue.video, "Video cancelado", "Publicación cancelada")


def _failed_panel() -> rx.Component:
    return rx.cond(
        CreativeState.draft.queue.cancelled,
        _card(
            rx.heading(_cancelled_title(), size="4", as_="h2"),
            # a new publication starts clean, as the approved card's (UX review 2026-11-03)
            rx.button(
                "Crear otra publicación",
                variant="soft",
                min_height="44px",
                on_click=CreativeState.go_create_another,
            ),
        ),
        _generation_failed_panel(),
    )


def _generation_failed_panel() -> rx.Component:
    """FAILED: the reason translated + the concrete action (§6.5), never a bare code."""
    failure = CreativeState.draft.failure
    return _card(
        rx.hstack(
            rx.icon("triangle-alert", size=18, color=T.tone_color("error", 9)),
            rx.heading(
                rx.cond(
                    CreativeState.draft.queue.cancelled,
                    _cancelled_title(),
                    "No pudimos crear tu publicación",
                ),
                size="4",
                as_="h2",
            ),
            width="100%",
            align="center",
        ),
        rx.cond(
            failure,
            rx.vstack(
                # one message, not two: the precise reason when there is one
                rx.text(
                    rx.cond(
                        CreativeState.draft.failure_detail != "",
                        CreativeState.draft.failure_detail,
                        failure.label,
                    ),
                    size="2",
                ),
                rx.cond(
                    CreativeState.draft.can_finish_gallery,
                    # m-24820842: the slides already made stay; only the rest is made
                    finish_gallery_button(
                        CreativeState.finish_gallery_current,
                        CreativeState.draft.missing_slides,
                    ),
                    rx.cond(
                        failure.action_route != "",
                        button_link(
                            failure.action_label,
                            variant="soft",
                            size="2",
                            min_height="44px",
                            href=failure.action_route,
                        ),
                        rx.cond(
                            failure.action_label != "",
                            rx.text(failure.action_label, size="2", weight="medium"),
                        ),
                    ),
                ),
                spacing="3",
                align_items="start",
            ),
        ),
    )


def finish_gallery_button(on_click: object, missing: rx.Var[int]) -> rx.Component:
    """«Crear las que faltan» (m-24820842): a failed gallery makes only the slides it
    is missing — the ones already made are kept. UX review 2026-11-03: the label agrees
    with the number, and what it costs is said under it — only when creations apply
    (review 2026-11-04: an unlimited plan or the quota off read nothing about them)."""
    note = CreativeState.finish_gallery_note
    return rx.vstack(
        rx.button(
            rx.icon("images", size=16),
            rx.cond(missing == 1, FINISH_GALLERY_ONE, FINISH_GALLERY_MANY),
            on_click=on_click,
            loading=CreativeState.finishing_gallery,
            size="3",
            min_height="44px",
        ),
        rx.cond(note != "", rx.text(note, size="1", color=T.TEXT_MUTED)),
        spacing="2",
        width="100%",
        align_items="start",
    )


#: The button of a failed gallery that kept some slides (m-24820842).
FINISH_GALLERY_LABEL = FINISH_GALLERY_MANY


def _media_item(item: rx.Var[MediaVM]) -> rx.Component:
    # R2-only media comes through the backend's `/r2media/<token>` (`r2_media.py`);
    # everything else is resolved the one way every POST picture is (`viewable_src`).
    local = viewable_src(item.key)
    src = rx.cond(item.url != "", BACKEND_BASE + item.url, local)
    download_href = rx.cond(item.url != "", BACKEND_BASE + item.url + "?download=1", local)
    file_name = rx.cond(item.media_type == "video", "qualify-video.mp4", "qualify-imagen.jpg")
    # Fluid up to 16rem: a fixed 240×427 box overflowed narrow screens and left a black
    # letterbox; the 9:16 ratio keeps a vertical video's shape at any width.
    return rx.vstack(
        # Filling the column, never a small floating thumbnail: a video vertical 9:16, an image
        # whole, in its own shape — the owner approves what they see (m-25388171).
        rx.cond(
            item.media_type == "video",
            rx.video(
                src=src,
                controls=True,
                width="100%",
                height="auto",
                # a carousel's video slide keeps its feed shape (see content_generator)
                class_name=rx.cond(
                    item.is_slide, "q-rv-media q-rv-media--slide", "q-rv-media q-rv-media--video"
                ),
            ),
            rx.image(src=src, alt="", class_name="q-rv-media q-rv-media--image"),
        ),
        # The file under its preview: what it is and its format on the left, «Descargar»
        # on the right — a bar of its own, not a loose icon.
        rx.hstack(
            rx.center(
                rx.cond(
                    item.media_type == "video",
                    rx.icon("film", size=15),
                    rx.icon("image", size=15),
                ),
                class_name="q-rv-glyph",
            ),
            rx.vstack(
                rx.text(item.label, size="2", weight="bold"),
                rx.cond(
                    (item.media_type == "video") | (item.format_label != ""),
                    rx.text(
                        rx.cond(item.media_type == "video", "Vertical 9:16", item.format_label),
                        size="1",
                        color=T.TEXT_MUTED,
                    ),
                ),
                spacing="0",
                min_width="0",
            ),
            rx.spacer(),
            # § request 2026-10-21: the ONE «Descargar» — the whole piece (its files and
            # its words), the file alone only when the .zip link could not be minted
            piece_download_button(
                CreativeState.draft.download_path,
                CreativeState.draft.download_name,
                file_url=download_href.to(str),
                file_name=file_name,
            ),
            align="center",
            spacing="2",
            width="100%",
            class_name="q-rv-mediabar",
        ),
        spacing="3",
        align="center",
        width="100%",
    )


# The media column fills its grid track (see `_review_panel`); on phones the track is the
# full width, so it is capped and centred there.
_MEDIA_COLUMN_WIDTH = "100%"


def _retention_notice() -> rx.Component:
    """m-24828907: «Descarga esta pieza: se elimina el …» with its countdown and the
    piece's «Descargar», while it is within 15 days of its deletion."""
    draft = CreativeState.draft
    return rx.cond(
        draft.retention_notice != "",
        rx.hstack(
            rx.box(callout(draft.retention_notice, "warn", icon="clock"), flex="1"),
            piece_download_button(draft.download_path, draft.download_name),
            align="center",
            spacing="3",
            width="100%",
        ),
    )


def _cancelled_final_next() -> rx.Component:
    """m-25406905: an approved video whose queued final was cancelled: the queue's words are
    the notice (`_video_draft_notice` is hidden), and the way on goes under them, as in the
    final review panel. `final_expired` is only set on an approved piece's video."""
    draft = CreativeState.draft
    return rx.cond(
        draft.queue.cancelled
        & ~draft.queue.kept_previous
        & draft.video_draft.final_expired
        & ~draft.video_draft.can_retry
        & ~CreativeState.show_approved_next,
        create_another_button(),
    )


def _video_draft_notice() -> rx.Component:
    """m-24820142: a Seedance 2.5 piece's video is a 480p draft until its approval makes
    the 1080p final — the badge says which, the note what happens, and a failed final
    offers to try again."""
    video = CreativeState.draft.video_draft

    def toned(tone: str) -> rx.Component:
        # the pill and the callout take their tone as a plain string
        return rx.flex(
            signal_pill(video.badge, tone),
            # one announced region: the notice and which part did not come out
            rx.box(
                callout(video.note, tone, live=False),
                rx.cond(
                    video.failed_parts != "",
                    rx.text(video.failed_parts, size="2", color=T.TEXT_MUTED),
                ),
                id=VIDEO_NOTICE_ID,
                tab_index=-1,
                role="alert" if tone == "error" else "status",
                flex="1",
                width="100%",
            ),
            direction=rx.breakpoints(initial="column", sm="row"),
            align=rx.breakpoints(initial="start", sm="center"),
            spacing="3",
            # a phone: the whole row, so the button goes below instead of squeezing it
            flex=rx.breakpoints(initial="1 1 100%", sm="1"),
        )

    return rx.cond(
        (video.state != "")
        & (~CreativeState.draft.queue.cancelled | CreativeState.draft.queue.kept_previous),
        rx.vstack(
            rx.hstack(
                rx.match(
                    video.tone, ("error", toned("error")), ("warn", toned("warn")), toned("info")
                ),
                rx.cond(
                    video.can_retry,
                    rx.button(
                        rx.icon("refresh-cw", size=15),
                        "Intentar de nuevo",
                        id=VIDEO_RETRY_ID,
                        variant="soft",
                        size="2",
                        min_height=T.TAP,
                        loading=CreativeState.retrying_final,
                        on_click=CreativeState.retry_final_render,
                    ),
                ),
                rx.cond(
                    video.can_review_final,
                    button_link(
                        "Revisar video",
                        variant="soft",
                        size="2",
                        min_height=T.TAP,
                        href="/planner?revisar=videos&pieza=" + CreativeState.draft.draft_id,
                    ),
                ),
                # founder 2026-10-24: an expired vista previa is made again as a new piece
                rx.cond(
                    video.state == VIDEO_EXPIRED,
                    rx.button(
                        rx.icon("refresh-cw", size=15),
                        RECREATE_LABEL,
                        variant="soft",
                        size="2",
                        min_height=T.TAP,
                        on_click=CreativeState.recreate_expired,
                    ),
                ),
                align="center",
                spacing="3",
                width="100%",
                wrap="wrap",
            ),
            # founder 2026-12-24: an expired Clip was given back and cannot be made
            # again, so the way on is a new one; the approved card already offers it
            rx.cond(
                video.final_expired & ~video.can_retry & ~CreativeState.show_approved_next,
                create_another_button(),
            ),
            # «Apruébala antes del jueves 30 de octubre para tener el video final.»
            # founder 2026-10-24: what «Crearla otra vez» uses, before it is pressed
            rx.cond(
                (video.state == VIDEO_EXPIRED) & (CreativeState.recreate_note != ""),
                rx.text(CreativeState.recreate_note, size="2", color=T.TEXT_MUTED),
            ),
            # hidden while approving is blocked for want of videos: a deadline next to a
            # button that cannot be pressed reads as a contradiction (UX review)
            rx.cond(
                (video.expiry_note != "") & ~CreativeState.approve_videos_short,
                rx.text(video.expiry_note, size="2", weight="medium"),
            ),
            spacing="2",
            width="100%",
        ),
    )


def _purged_media() -> rx.Component:
    """m-24828907: the files left R2 after 3 months; the row, copy and history stay."""
    return rx.center(
        rx.vstack(
            rx.icon("archive-x", size=26, color=T.TEXT_FAINT),
            tone_badge(CreativeState.draft.purged_label, "neutral"),
            rx.text(PURGED_TEXT, size="1", color=T.TEXT_MUTED, text_align="center"),
            spacing="2",
            align="center",
        ),
        width=_MEDIA_COLUMN_WIDTH,
        max_width=rx.breakpoints(initial="16rem", md="none"),
        margin_x=rx.breakpoints(initial="auto", md="0"),
        class_name="q-rv-media-empty",
    )


def _media_column() -> rx.Component:
    draft = CreativeState.draft
    return rx.cond(
        draft.media_purged,
        _purged_media(),
        _media_column_files(),
    )


def _media_column_files() -> rx.Component:
    draft = CreativeState.draft
    return rx.cond(
        draft.media.length() > 0,
        rx.vstack(
            rx.cond(
                # § request 2026-10-08: a carousel's slides as a real carousel
                CreativeState.draft_is_carousel,
                media_carousel(
                    draft.media,
                    CreativeState.draft_slide,
                    on_prev=CreativeState.draft_slide_step(-1),
                    on_next=CreativeState.draft_slide_step(1),
                    on_pick=CreativeState.draft_slide_pick,
                    on_tick=CreativeState.draft_slide_auto,
                    render_item=_media_item,
                ),
                rx.foreach(draft.media, _media_item),
            ),
            spacing="3",
            width=_MEDIA_COLUMN_WIDTH,
            max_width=rx.breakpoints(initial="22rem", md="none"),
            margin_x=rx.breakpoints(initial="auto", md="0"),
        ),
        rx.center(
            rx.vstack(
                rx.cond(
                    draft.kind == "creator_script",
                    rx.icon("clapperboard", size=26, color=T.TEXT_FAINT),
                    rx.icon("image-off", size=26, color=T.TEXT_FAINT),
                ),
                rx.text(
                    rx.cond(
                        draft.kind == "creator_script",
                        "Guion para grabar: el video lo hace tu creador.",
                        "Publicación solo de texto: adjunta tu foto al publicar.",
                    ),
                    size="1",
                    color=T.TEXT_MUTED,
                    text_align="center",
                ),
                # a piece with no file still downloads its words (m-24828908)
                piece_download_button(draft.download_path, draft.download_name),
                spacing="2",
                align="center",
            ),
            width=_MEDIA_COLUMN_WIDTH,
            max_width=rx.breakpoints(initial="16rem", md="none"),
            margin_x=rx.breakpoints(initial="auto", md="0"),
            class_name="q-rv-media-empty",
        ),
    )


def _edit_actions() -> rx.Component:
    """One action bar, always at the foot of the copy, in both modes: «Editar texto»
    while reading; «Cancelar» and «Guardar cambios» while editing (saving re-runs the
    brand rules). Same size, same shape, every button with its glyph."""
    from .clip_made_edit_view import editing_open, redo_open, saving_here  # noqa: PLC0415
    from .clip_parts_wait_vm import TEXT_WAITS_FOR_PARTS  # noqa: PLC0415

    draft = CreativeState.draft
    return rx.cond(
        CreativeState.edit_mode,
        rx.box(
            rx.flex(
                rx.text(
                    rx.cond(
                        draft.status == "approved",
                        "Al guardar, la publicación vuelve a revisión: apruébala de nuevo "
                        "para que se pueda publicar.",
                        "Al guardar se revisan las reglas de tu marca.",
                    ),
                    size="1",
                    color=T.TEXT_MUTED,
                    flex="1",
                    min_width="12rem",
                ),
                rx.flex(
                    rx.button(
                        rx.icon("x", size=15, class_name="q-rv-save-icon"),
                        "Cancelar",
                        variant="soft",
                        color_scheme="gray",
                        on_click=CreativeState.cancel_edit,
                        disabled=CreativeState.edit_saving,
                        size="2",
                        min_height=T.TAP,
                    ),
                    rx.button(
                        rx.icon("check", size=15, class_name="q-rv-save-icon"),
                        "Guardar cambios",
                        on_click=CreativeState.save_edit,
                        loading=CreativeState.edit_saving,
                        disabled=CreativeState.edit_conflict,
                        size="2",
                        min_height=T.TAP,
                    ),
                    gap="0.75rem",
                    class_name="q-rv-save-actions",
                ),
                align="center",
                justify="between",
                gap="0.75rem",
                wrap="wrap",
                width="100%",
            ),
            rx.cond(
                CreativeState.edit_conflict,
                rx.vstack(
                    rx.text(
                        "Tus cambios siguen aquí. Al volver a cargar se descartarán los cambios "
                        "sin guardar.",
                        size="1",
                        color=T.TEXT_MUTED,
                    ),
                    rx.button(
                        "Volver a cargar",
                        on_click=CreativeState.reload_conflicted_edit,
                        variant="outline",
                        min_height="44px",
                    ),
                    spacing="2",
                    width="100%",
                    align_items="start",
                ),
            ),
            class_name="q-rv-savebar q-rv-savebar--editing q-rv-editbar",
        ),
        rx.cond(
            draft.can_edit,
            rx.box(
                rx.flex(
                    rx.text(
                        "Edita la primera frase, el texto, las etiquetas, la invitación a "
                        "comprar o escribir y el guion.",
                        size="1",
                        color=T.TEXT_MUTED,
                        flex="1",
                        min_width="12rem",
                    ),
                    rx.button(
                        rx.icon("pencil", size=15),
                        "Editar texto",
                        variant="soft",
                        on_click=CreativeState.start_edit,
                        # m-25367033: saving a trim reads the piece again and would lose
                        # what he typed
                        # m-25026640: nor with «Rehacer esta parte» open
                        # nor with the form of an image's words open: one edit at a time
                        disabled=editing_open()
                        | saving_here()
                        | redo_open()
                        | (CreativeState.image_text_position >= 0),
                        size="2",
                        class_name="q-tap-phone",
                    ),
                    rx.cond(redo_open(), rx.text(TEXT_WAITS_FOR_PARTS, size="2")),
                    align="center",
                    justify="between",
                    gap="0.75rem",
                    wrap="wrap",
                    width="100%",
                ),
                class_name="q-rv-savebar",
            ),
        ),
    )


WARNING_CHANGED = (
    "Cambiaste una advertencia para tus clientes. Revisa que la imagen diga lo que deben saber."
)


def _image_text_field(field: rx.Var) -> rx.Component:
    value = CreativeState.image_text_values[field.name]
    # what is already printed is not the owner's to fix until they touch it: saving keeps it
    too_long = (value != field.value) & (value.length() > field.max_chars)
    control = form_field(
        field.label,
        # no `max_length`: the browser would cut what is typed or pasted without a word
        rx.input(
            value=value,
            on_change=CreativeState.set_image_text(field.name),
            placeholder=field.placeholder,
            aria_label=field.label,
            aria_invalid=rx.cond(too_long, "true", "false"),
            size="3",
            width="100%",
            min_height=T.TAP,
        ),
        counter=value.length().to_string() + "/" + field.max_chars.to_string(),
        error=rx.cond(too_long, TOO_LONG, ""),
    )
    return rx.box(
        control,
        # always there, so a screen reader hears the notice when it appears, and only then
        rx.box(
            rx.cond(
                CreativeState.image_text_warning_field == field.name,
                rx.box(callout(WARNING_CHANGED, "warn", size="1", live=False), margin_top="0.5rem"),
            ),
            aria_live="polite",
        ),
        width="100%",
    )


def _image_text_form() -> rx.Component:
    form = CreativeState.image_text_form
    return rx.vstack(
        rx.cond(
            form.price_note != "",
            rx.text(form.price_note, size="1", color=T.TEXT_MUTED),
        ),
        rx.cond(
            form.facts_note != "",
            rx.text(form.facts_note, size="1", color=T.TEXT_MUTED),
        ),
        rx.cond(
            form.one_of,
            rx.text(
                "En este diseño cabe el subtítulo o la invitación a comprar, no los dos.",
                size="1",
                weight="medium",
            ),
        ),
        rx.foreach(form.fields, _image_text_field),
        rx.text(
            rx.cond(
                CreativeState.draft.status == "approved",
                "Al guardar, vuelve a «Por aprobar» para que la revises.",
                "La foto se queda igual. Cambiar el texto no usa creaciones.",
            ),
            size="1",
            color=T.TEXT_MUTED,
        ),
        rx.cond(
            CreativeState.image_text_error != "",
            _error_callout(CreativeState.image_text_error),
        ),
        rx.flex(
            rx.button(
                "Cancelar",
                variant="soft",
                color_scheme="gray",
                on_click=CreativeState.cancel_image_text,
                disabled=CreativeState.image_text_saving,
                min_height=T.TAP,
            ),
            rx.button(
                "Guardar texto",
                on_click=CreativeState.save_image_text,
                loading=CreativeState.image_text_saving,
                min_height=T.TAP,
            ),
            gap="0.75rem",
            justify="end",
            width="100%",
            # m-25394059: or a phone loses the first tap, with a field focused, to the bar
            class_name="q-rv-editbar",
        ),
        spacing="3",
        width="100%",
    )


def _image_text_editor() -> rx.Component:
    """m-25017288: the words on the image, right under it. Offered only for the images that
    can be made again over their own photo."""
    draft = CreativeState.draft
    return rx.cond(
        draft.image_texts.length() > 0,
        rx.box(
            rx.cond(
                CreativeState.image_text_position >= 0,
                _image_text_form(),
                rx.vstack(
                    rx.foreach(
                        draft.image_texts,
                        lambda slide: rx.button(
                            rx.icon("type", size=15),
                            slide.button_label,
                            variant="soft",
                            on_click=CreativeState.start_image_text(slide.position),
                            disabled=CreativeState.edit_mode,
                            min_height=T.TAP,
                            width="100%",
                        ),
                    ),
                    rx.cond(
                        CreativeState.edit_mode,
                        rx.text(
                            "Termina de editar el texto de la publicación primero",
                            size="1",
                            color=T.TEXT_MUTED,
                        ),
                    ),
                    spacing="2",
                    width="100%",
                ),
            ),
            margin_top="0.75rem",
            width="100%",
        ),
    )


def _field_head(
    icon: str,
    title: str,
    hint: str,
    counter: rx.Var | None = None,
    *,
    glyph_title: str | None = None,
) -> rx.Component:
    # m-24820837: provenance head keeps its hover hint on the glyph; other heads pass
    # nothing and render exactly as before.
    glyph_kwargs: dict[str, str] = {"class_name": "q-rv-glyph"}
    if glyph_title is not None:
        glyph_kwargs["title"] = glyph_title
        glyph_kwargs["cursor"] = "help"
    return rx.hstack(
        rx.center(rx.icon(icon, size=14), **glyph_kwargs),
        rx.vstack(
            rx.text(title, class_name="q-rv-title"),
            rx.text(hint, class_name="q-rv-hint"),
            spacing="0",
            min_width="0",
        ),
        rx.spacer(),
        *([rx.text(counter, class_name="q-rv-count q-nums")] if counter is not None else []),
        align="center",
        spacing="2",
        width="100%",
    )


def _read_text(value: rx.Var[str], empty: str, *, multiline: bool = False) -> rx.Component:
    """A saved field, shown as text — a disabled input reads as broken, not as saved."""
    return rx.cond(
        value != "",
        rx.text(
            value,
            class_name="q-rv-read" + (" q-rv-read--multi" if multiline else ""),
        ),
        rx.text(empty, class_name="q-rv-read q-rv-read--empty"),
    )


def _rv_section(*children: rx.Component, section_id: str | None = None) -> rx.Component:
    return rx.box(
        *children, class_name="q-rv-section", **({"id": section_id} if section_id else {})
    )


def _removable_chip(label: rx.Var[str], on_remove, *, prefix: str = "") -> rx.Component:
    return rx.box(
        rx.text(prefix + label, as_="span"),
        rx.cond(
            CreativeState.edit_mode,
            rx.el.button(
                rx.icon("x", size=11),
                type="button",
                class_name="q-rv-chip-x",
                aria_label="Quitar " + prefix + label,
                on_click=on_remove,
            ),
        ),
        class_name="q-rv-chip",
    )


def _add_chip(
    label: rx.Var[str], on_add, *, prefix: str = "", title=None, best=None
) -> rx.Component:
    """A suggestion to add with one tap. `best` (a bool Var) adds a star AND the word
    «Mejor» after the label, and says so to screen readers: one of the ideas the AI
    ranks highest (m-25026376) — never an icon alone."""
    if best is None:
        mark: list[rx.Component] = []
        aria = "Agregar " + prefix + label
    else:
        mark = [
            rx.cond(
                best,
                rx.hstack(
                    rx.icon("star", size=11, aria_hidden="true"),
                    rx.text(BEST_IDEA_MARK, as_="span", size="1", weight="medium"),
                    spacing="1",
                    align="center",
                ),
            )
        ]
        aria = rx.cond(
            best,
            "Agregar " + prefix + label + ", una de las mejores",
            "Agregar " + prefix + label,
        )
    return rx.el.button(
        rx.icon("plus", size=11),
        rx.text(prefix + label, as_="span"),
        *mark,
        type="button",
        class_name="q-rv-chip q-rv-chip--suggest",
        title=title,
        aria_label=aria,
        on_click=on_add,
    )


def _add_row(
    value, on_change, on_add, placeholder: str, icon: str, input_id: str | None = None
) -> rx.Component:
    """A field to type one more item and the button that adds it — the same pair for
    hashtags and calls to action. ``input_id`` lets a panel card focus the field."""
    return rx.hstack(
        rx.input(
            rx.input.slot(rx.icon(icon, size=13)),
            value=value,
            on_change=on_change,
            placeholder=placeholder,
            size="2",
            flex="1",
            **({"id": input_id} if input_id else {}),
        ),
        rx.button(
            rx.icon("plus", size=15),
            "Agregar",
            size="2",
            variant="soft",
            on_click=on_add,
            disabled=value == "",
        ),
        width="100%",
        spacing="2",
    )


def _idea_why(idea) -> rx.Component:
    """m-25032581 (UX review): the idea's reason, reachable by touch and keyboard — a
    `title` alone never shows on a phone. A small «i» button next to the chip opens a
    popover (Radix: Enter/Space opens, Esc closes, focus returns); the chip's own tap
    still only adds the etiqueta. Nothing to open when the model gave no reason."""
    return rx.cond(
        idea.reason != "",
        rx.popover.root(
            rx.popover.trigger(
                rx.el.button(
                    rx.icon("info", size=14, aria_hidden="true"),
                    type="button",
                    class_name="q-rv-chip-why",
                    aria_label="Por qué te sugerimos #" + idea.tag,
                ),
            ),
            rx.popover.content(
                rx.vstack(
                    rx.text("#" + idea.tag, size="2", weight="bold"),
                    rx.text(idea.reason, size="2"),
                    rx.cond(
                        idea.seen_label != "",
                        rx.text(idea.seen_label, size="1", color=T.TEXT_MUTED),
                    ),
                    rx.cond(
                        idea.best,
                        rx.hstack(
                            rx.icon("star", size=12, aria_hidden="true"),
                            rx.text(BEST_IDEA_MARK + ": " + BEST_IDEA_HINT.lower(), size="1"),
                            spacing="1",
                            align="center",
                        ),
                    ),
                    spacing="1",
                    max_width="16rem",
                ),
                side="bottom",
                align="start",
            ),
        ),
    )


def _idea_chip(idea) -> rx.Component:
    return rx.el.span(
        _add_chip(
            idea.tag,
            CreativeState.add_hashtag(idea.tag),
            prefix="#",
            title=rx.cond(idea.best, BEST_IDEA_HINT + " · ", "")
            + idea.reason
            + rx.cond(idea.seen_label != "", " · " + idea.seen_label, ""),
            best=idea.best,
        ),
        _idea_why(idea),
        class_name="q-rv-idea",
    )


def _idea_group(icon: str, title: str, ideas) -> rx.Component:
    return rx.cond(
        ideas.length() > 0,
        rx.vstack(
            rx.hstack(
                rx.icon(icon, size=12),
                rx.text(title, size="1", weight="bold"),
                align="center",
                spacing="1",
                class_name="q-rv-group-head",
            ),
            rx.flex(rx.foreach(ideas, _idea_chip), wrap="wrap", gap="0.4rem"),
            spacing="1",
            width="100%",
        ),
    )


CAPTION_FIELD_ID = "q-rv-publication-text"
HASHTAG_INPUT_ID = "q-rv-hashtag-input"
HASHTAG_SECTION_ID = "q-rv-hashtags"

#: What «Etiquetas para tu texto» says before there are ideas (the «Mejor» sentence means
#: nothing until then) and, with ideas, what «Mejor» is.
BEST_IDEAS_SHORT = "Las marcadas «Mejor» son las que más te sirven."
_HASHTAG_IDEAS_INTRO = (
    "Leemos tu texto y te proponemos etiquetas populares, de tu tipo de negocio y de tu zona."
)


def _text_words() -> rx.Component:
    """«Palabras de tu texto»: tags from the caption's own words — local, no AI, so it stays
    in the work (§11.12-h)."""
    return rx.cond(
        CreativeState.hashtag_suggestions.length() > 0,
        rx.vstack(
            rx.hstack(
                rx.icon("text-search", size=12),
                rx.text("Palabras de tu texto", size="1", weight="bold"),
                align="center",
                spacing="1",
                class_name="q-rv-group-head",
            ),
            rx.flex(
                rx.foreach(
                    CreativeState.hashtag_suggestions,
                    lambda tag: _add_chip(tag, CreativeState.add_hashtag(tag), prefix="#"),
                ),
                wrap="wrap",
                gap="0.4rem",
            ),
            spacing="1",
            width="100%",
        ),
    )


def _hashtag_ideas_card(*body: rx.Component, **buttons) -> rx.Component:
    return suggestion_card(
        "Etiquetas para tu texto",
        rx.vstack(
            *body,
            rx.cond(
                CreativeState.ai_hashtags_note != "",
                rx.text(CreativeState.ai_hashtags_note, size="1", color=T.TEXT_MUTED),
            ),
            spacing="2",
            width="100%",
        ),
        **buttons,
    )


def _hashtag_ideas() -> rx.Component:
    return rx.vstack(
        rx.text(CreativeState.hashtag_count_label, size="1", weight="bold"),
        rx.text(BEST_IDEAS_SHORT, size="1", color=T.TEXT_MUTED),
        _idea_group("flame", HASHTAG_KIND_LABELS["popular"], CreativeState.ai_popular),
        _idea_group("target", HASHTAG_KIND_LABELS["nicho"], CreativeState.ai_niche),
        _idea_group("map-pin", HASHTAG_KIND_LABELS["marca"], CreativeState.ai_brand),
        rx.cond(
            CreativeState.ai_pending_count == 0,
            rx.text("Ya agregaste todas las sugeridas.", size="1", color=T.TEXT_MUTED),
        ),
        spacing="3",
        width="100%",
    )


def draft_assistant() -> rx.Component:
    """«Qualify te sugiere» on «Revisar publicación» (§11.12-h): «Etiquetas para tu texto» —
    hashtags for the whole caption (popular, niche, local/brand) grounded in tags seen on real
    posts. The ideas arrive in the panel, so «Sugerir etiquetas» never folds the phone's sheet;
    «Agregar las N mejores» does, and the focus goes to the tag field."""
    has_ideas = CreativeState.ai_hashtags.length() > 0
    other = {"on_other": CreativeState.suggest_hashtags_ai, "other_label": "Sugerir otra vez"}
    return assistant_panel(
        rx.cond(
            CreativeState.ai_hashtags_loading,
            suggestion_card(
                "Etiquetas para tu texto",
                rx.hstack(
                    loading_spinner("sm"),
                    rx.text("Buscando etiquetas para tu texto…", size="2", color=T.TEXT_MUTED),
                    spacing="2",
                    align="center",
                    role="status",
                ),
            ),
            rx.cond(
                has_ideas,
                rx.cond(
                    CreativeState.ai_best_pending_count > 0,
                    _hashtag_ideas_card(
                        _hashtag_ideas(),
                        use_label=CreativeState.ai_best_button_label,
                        # `fills` only focuses: the field is also brought into view
                        on_use=[
                            CreativeState.add_all_ai_hashtags,
                            _scroll_field_into_view(HASHTAG_SECTION_ID),
                        ],
                        fills=HASHTAG_INPUT_ID,
                        **other,
                    ),
                    _hashtag_ideas_card(_hashtag_ideas(), **other),
                ),
                _hashtag_ideas_card(
                    rx.text(_HASHTAG_IDEAS_INTRO),
                    use_label="Sugerir etiquetas",
                    on_use=CreativeState.suggest_hashtags_ai,
                ),
            ),
        ),
        count="1",
    )


#: m-25434909: `/drafts/[draft_id]` as the browser has it, written as `detail_for` is
#: (32 hex digits), or "-" for no id at all (junk, the prerender).
_ROUTE_PIECE: rx.Var[str] = rx.Var(
    _js_expr=(
        '((String(draftRoute["draft_id"] ?? "").toLowerCase()'
        '.replace(/urn:|uuid:|[{}-]/g, "").match(/^[0-9a-f]{32}$/) ?? ["-"])[0])'
    ),
    _var_data=VarData(
        imports={"react-router": ImportVar(tag="useParams")},
        hooks={"const draftRoute = useParams();": None},
    ),
).to(str)


def _detail_behind() -> rx.Var[bool]:
    """What the page's vars hold was not read for the address on the browser."""
    return CreativeState.detail_for != _ROUTE_PIECE


def _detail_reading() -> rx.Var[bool]:
    """The page has nothing of its own address to draw yet."""
    return CreativeState.detail_loading | _detail_behind()


def _assist_shown() -> rx.Var[bool]:
    """Panel and toggle only while the owner edits a generated piece; elsewhere there is no
    help to give (§11.12-h), nor over «Editar video» (m-25389196)."""
    from .clip_made_editor_view import editor_open  # noqa: PLC0415

    return (
        CreativeState.edit_mode
        & ~editor_open()
        & CreativeState.draft
        & ~_detail_reading()
        & ~CreativeState.draft.is_own_media
        & ~_is_parts_parent()
        # no editor on screen while it is made, or when it failed with nothing to review
        & ~CreativeState.draft.is_drafting
        & ~(CreativeState.draft.is_failed & (CreativeState.draft.versions.length() == 0))
    )


def _hashtags_field() -> rx.Component:
    return _rv_section(
        _field_head(
            "hash",
            "Etiquetas",
            "Ayudan a que te encuentre gente que aún no te sigue.",
            CreativeState.hashtag_count_label,
        ),
        rx.cond(
            CreativeState.edit_hashtag_chips.length() > 0,
            rx.flex(
                rx.foreach(
                    CreativeState.edit_hashtag_chips,
                    lambda tag: _removable_chip(tag, CreativeState.remove_hashtag(tag), prefix="#"),
                ),
                wrap="wrap",
                gap="0.4rem",
            ),
            rx.text("Sin etiquetas todavía.", class_name="q-rv-read q-rv-read--empty"),
        ),
        # m-25026376: past five, one line that informs — approving and publishing stay open.
        rx.cond(
            CreativeState.hashtags_over_notice != "",
            callout(CreativeState.hashtags_over_notice, "info", size="1"),
        ),
        rx.cond(
            CreativeState.edit_mode,
            rx.vstack(
                _add_row(
                    CreativeState.edit_hashtag_query,
                    CreativeState.set_edit_hashtag_query,
                    CreativeState.add_typed_hashtag,
                    "Escribe una etiqueta, por ejemplo: shawarma",
                    "hash",
                    HASHTAG_INPUT_ID,
                ),
                _text_words(),
                rx.text(
                    "¿No sabes cuáles poner? Te las proponemos en «Qualify te sugiere».",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                spacing="3",
                width="100%",
            ),
        ),
        section_id=HASHTAG_SECTION_ID,
    )


def _cta_field() -> rx.Component:
    return _rv_section(
        _field_head(
            "megaphone",
            "Invitación a comprar o escribir",
            "Lo que le pides a tu público que haga después de verlo. Puedes poner varios.",
        ),
        rx.cond(
            CreativeState.cta_chips.length() > 0,
            rx.flex(
                rx.foreach(
                    CreativeState.cta_chips,
                    lambda cta: _removable_chip(cta, CreativeState.remove_cta(cta)),
                ),
                wrap="wrap",
                gap="0.4rem",
            ),
            rx.text(
                "Sin invitación a comprar o escribir.", class_name="q-rv-read q-rv-read--empty"
            ),
        ),
        rx.cond(
            CreativeState.edit_mode,
            rx.vstack(
                _add_row(
                    CreativeState.edit_cta_query,
                    CreativeState.set_edit_cta_query,
                    CreativeState.add_typed_cta,
                    "Ej.: Reserva tu mesa por WhatsApp",
                    "megaphone",
                ),
                rx.cond(
                    CreativeState.cta_suggestions.length() > 0,
                    rx.flex(
                        rx.foreach(
                            CreativeState.cta_suggestions,
                            lambda cta: _add_chip(cta, CreativeState.add_cta(cta)),
                        ),
                        wrap="wrap",
                        gap="0.4rem",
                    ),
                ),
                spacing="3",
                width="100%",
            ),
        ),
    )


def _blocking_list(messages) -> rx.Component:
    return rx.cond(
        messages.length() > 0,
        rx.vstack(
            rx.foreach(messages, _blocking_item),
            spacing="1",
            align_items="start",
            width="100%",
            class_name="q-rv-blocking",
        ),
    )


def _ad_destination_fields() -> rx.Component:
    return _rv_section(
        _field_head(
            "mouse-pointer-click",
            "Botón y enlace del anuncio",
            "Guárdalos para no escribirlos al promocionar.",
        ),
        rx.cond(
            CreativeState.edit_mode,
            rx.vstack(
                rx.el.label("Botón del anuncio", html_for="piece-ad-button"),
                rx.select.root(
                    rx.select.trigger(id="piece-ad-button", min_height="44px", width="100%"),
                    rx.select.content(
                        *[
                            rx.select.item(label, value=str(value))
                            for value, label in AD_CTA_LABELS.items()
                        ]
                    ),
                    value=CreativeState.edit_ads_cta_type,
                    on_change=CreativeState.set_edit_ads_cta_type,
                    disabled=CreativeState.edit_saving,
                    width="100%",
                    size="3",
                ),
                rx.el.label("Enlace del anuncio", html_for="piece-ad-destination-url"),
                rx.debounce_input(
                    rx.input(
                        id="piece-ad-destination-url",
                        type="url",
                        on_change=CreativeState.set_edit_ads_destination_url,
                        placeholder="https://tunegocio.com",
                        max_length=2048,
                        disabled=CreativeState.edit_saving,
                        min_height="44px",
                        width="100%",
                    ),
                    value=CreativeState.edit_ads_destination_url,
                    debounce_timeout=0,
                    force_notify_on_blur=True,
                ),
                rx.text(
                    "El enlace debe empezar por https://. Puede ser tu web, catálogo o WhatsApp.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                rx.cond(
                    CreativeState.draft.brand_ads_destination_url != "",
                    rx.vstack(
                        rx.text(
                            "Enlace de tu marca: ",
                            CreativeState.draft.brand_ads_destination_url,
                            size="1",
                            overflow_wrap="anywhere",
                        ),
                        rx.button(
                            "Usar enlace de mi marca",
                            on_click=CreativeState.use_brand_ad_url,
                            disabled=CreativeState.edit_saving,
                            variant="outline",
                            min_height="44px",
                        ),
                        width="100%",
                        spacing="2",
                        align_items="start",
                    ),
                ),
                width="100%",
                spacing="2",
            ),
            rx.vstack(
                _read_text(CreativeState.edit_ads_cta_label, "Sin botón."),
                rx.text(
                    rx.cond(
                        CreativeState.edit_ads_destination_url != "",
                        CreativeState.edit_ads_destination_url,
                        "Todavía no hay un enlace guardado.",
                    ),
                    id="piece-ad-destination-saved",
                    class_name=rx.cond(
                        CreativeState.edit_ads_destination_url != "",
                        "q-rv-read",
                        "q-rv-read q-rv-read--empty",
                    ),
                    min_width="0",
                    max_width="100%",
                    overflow_wrap="anywhere",
                    white_space="normal",
                ),
                width="100%",
                spacing="2",
            ),
        ),
        rx.cond(
            CreativeState.edit_ads_cta_type != "LEARN_MORE",
            callout(
                "Por ahora, Promocionar solo admite «Más información».",
                "info",
            ),
        ),
    )


def _own_media_text() -> rx.Component:
    """m-25019224 (UX review): an own upload shows only the text that went out with it —
    no hook, labels or call to action sections (it was never split into them), no
    variants, no brand-rule check (Qualify never checked it)."""
    return rx.vstack(
        _rv_section(
            _field_head(
                "align-left",
                OWN_MEDIA_TEXT_TITLE,
                "Lo que acompañó tu foto o video en Instagram.",
            ),
            _read_text(CreativeState.edit_caption, "Salió sin texto.", multiline=True),
        ),
        spacing="3",
        width="100%",
        align_items="start",
    )


def _caption_ai() -> rx.Component:
    """m-25367364: «Mejorar con IA» under a Clip's caption. One card a variant; the
    suggestions' cap is the Clip's."""
    return clip_text_ai(
        ClipTextAiState,
        target=clip_text_ai_vm.CAPTION,
        editor_key=CreativeState.draft.draft_id,
        element=CreativeState.selected_variant_id,
        text=CreativeState.edit_caption,
        field_id=CAPTION_FIELD_ID,
        saved=CreativeState.selected_variant.caption,
        about=CreativeState.draft.clip_about,
        draft_id=CreativeState.draft.draft_id,
        product_id=CreativeState.draft.clip_product_id,
    )


def _variant_editor() -> rx.Component:
    return rx.cond(CreativeState.draft.is_own_media, _own_media_text(), _generated_editor())


def _generated_editor() -> rx.Component:
    variant = CreativeState.selected_variant
    editing = CreativeState.edit_mode
    return rx.vstack(
        rx.hstack(
            rx.hstack(
                rx.text(
                    rx.cond(CreativeState.draft.versions.length() > 0, "Versiones", "Textos"),
                    size="2",
                    weight="medium",
                ),
                rx.cond(CreativeState.draft.versions.length() > 0, _version_selector()),
                rx.cond(
                    (CreativeState.draft.versions.length() == 0)
                    | (CreativeState.draft.variants.length() > 1),
                    rx.foreach(CreativeState.draft.variants, _variant_selector),
                ),
                spacing="2",
                wrap="wrap",
            ),
            rx.spacer(),
            rx.cond(
                variant,
                rx.cond(
                    variant.was_edited,
                    tone_badge("Editada por ti", "info", icon="pencil", size="2"),
                ),
            ),
            align="center",
            width="100%",
            wrap="wrap",
            gap="0.5rem",
        ),
        rx.cond(
            variant,
            rx.vstack(
                _rv_section(
                    _field_head(
                        "zap",
                        "Primera frase",
                        "Lo que hace que se detengan a mirar.",
                        CreativeState.hook_count_label,
                    ),
                    rx.cond(
                        editing,
                        rx.input(
                            value=CreativeState.edit_hook,
                            on_change=CreativeState.set_edit_hook,
                            max_length=60,
                            width="100%",
                            size="3",
                            placeholder="Ej.: ¿Ya probaste el sabor del mes?",
                        ),
                        _read_text(CreativeState.edit_hook, "Sin primera frase."),
                    ),
                ),
                _rv_section(
                    _field_head(
                        "align-left",
                        "Texto de la publicación",
                        "El texto que acompaña la publicación en Instagram.",
                        CreativeState.caption_count_label,
                    ),
                    rx.cond(
                        editing,
                        rx.text_area(
                            id=CAPTION_FIELD_ID,
                            value=CreativeState.edit_caption,
                            on_change=CreativeState.set_edit_caption,
                            on_blur=CreativeState.load_catalog_hashtags,
                            width="100%",
                            rows="6",
                            size="2",
                        ),
                        _read_text(CreativeState.edit_caption, "Sin texto.", multiline=True),
                    ),
                    rx.cond(editing & CreativeState.draft.clip_text_ai, _caption_ai()),
                    # The brand rules the caption breaks, right where it is fixed.
                    rx.cond(
                        CreativeState.caption_blocking.length() > 0,
                        rx.vstack(
                            _blocking_list(CreativeState.caption_blocking),
                            rx.hstack(
                                rx.text(
                                    "Esta palabra no va con tu marca.",
                                    size="1",
                                    color=T.TEXT_MUTED,
                                ),
                                rx.link("Cambiar esta regla", href="/brand/kit", size="1"),
                                spacing="1",
                            ),
                            spacing="1",
                            width="100%",
                        ),
                    ),
                ),
                _hashtags_field(),
                _cta_field(),
                rx.cond(CreativeState.draft.has_ad_destination, _ad_destination_fields()),
                rx.cond(
                    CreativeState.draft.has_script,
                    _rv_section(
                        _field_head(
                            "mic",
                            "Guion",
                            "Lo que se dice en el video, palabra por palabra. Sin límite de largo.",
                        ),
                        rx.cond(
                            editing,
                            rx.text_area(
                                value=CreativeState.edit_script,
                                on_change=CreativeState.set_edit_script,
                                width="100%",
                                rows="10",
                                size="2",
                                resize="vertical",
                            ),
                            _read_text(CreativeState.edit_script, "Sin guion.", multiline=True),
                        ),
                        rx.cond(
                            variant.shots.length() > 0,
                            rx.vstack(
                                rx.text("Tomas", class_name="q-rv-title"),
                                rx.foreach(
                                    variant.shots,
                                    lambda line: rx.hstack(
                                        rx.icon("video", size=12, color=T.TEXT_MUTED),
                                        rx.text(line, size="2"),
                                        align="start",
                                        spacing="2",
                                    ),
                                ),
                                spacing="1",
                                align_items="start",
                                width="100%",
                            ),
                        ),
                    ),
                ),
                rx.cond(
                    variant.has_ads,
                    _rv_section(
                        _field_head("megaphone", "Anuncio", "Texto para la versión pagada."),
                        rx.text(variant.ads_headline, size="2", weight="bold"),
                        rx.text(variant.ads_description, size="2"),
                    ),
                ),
                _blocking_list(CreativeState.other_blocking),
                _edit_actions(),
                # m-24820837: a replicated piece names the reel it was made from; the
                # line opens the original when the brief kept its URL (read from the
                # brief, not from the discovery card, so it stays after the reel is
                # gone). Placed below «Editar texto» so the origin reads as provenance
                # of the piece, not as a header pill.
                rx.cond(
                    CreativeState.draft.source_reel_note != "",
                    _source_reel_section(CreativeState.draft),
                ),
                spacing="3",
                width="100%",
            ),
        ),
        spacing="4",
        width="100%",
        align_items="start",
        class_name=rx.cond(
            CreativeState.draft.has_ad_destination & CreativeState.edit_mode,
            "q-ad-destination-editor",
            "",
        ),
    )


def _source_reel_section(draft: rx.Component) -> rx.Component:
    """m-24820837: the provenance line naming the reel a replica was made from. Same
    card/section look as the other review fields (hook, caption, hashtags, ...), but the
    body is muted provenance, not a saved field to act on. The note opens the original
    reel in a new tab when the brief kept its URL; without a URL it stays plain text.
    The film glyph keeps the fuller provenance hover hint."""
    # Provenance, not a saved field: `q-rv-provenance` (muted, no accent border) instead
    # of `q-rv-read`, which marks content the operator can edit; the link keeps the
    # accent + underline so it still reads as a link.
    note = rx.text(
        draft.source_reel_note,
        class_name=rx.cond(
            draft.source_reel_url != "",
            "q-rv-provenance q-rv-provenance--link",
            "q-rv-provenance",
        ),
    )
    return _rv_section(
        _field_head(
            "film",
            "Reel de referencia",
            "El reel en el que nos basamos para armar este video.",
            glyph_title=SOURCE_REEL_HINT,
        ),
        rx.cond(
            draft.source_reel_url != "",
            rx.link(note, href=draft.source_reel_url, is_external=True),
            note,
        ),
    )


def _review_panel() -> rx.Component:
    from .clip_made_editor_view import edit_video_entry  # noqa: PLC0415

    draft = CreativeState.draft
    return _card(
        rx.hstack(
            rx.spacer(),
            # Three facts in the operator's words; what each means is its hover
            # (request 2026-10-22: «reglas duras», «Perfil v1 · claude-…» read as noise).
            rx.cond(
                draft.fidelity_summary != "",
                rx.box(
                    rx.icon("shield-check", size=14),
                    rx.text(draft.fidelity_summary, as_="span"),
                    class_name="q-rv-pill q-rv-pill--ok",
                    title=HARD_RULES_HINT,
                    cursor="help",
                ),
            ),
            rx.cond(
                draft.requires_ai_disclosure,
                rx.box(
                    rx.icon("sparkles", size=14),
                    rx.text("Imagen hecha con IA", as_="span"),
                    class_name="q-rv-pill",
                    title=AI_LABEL_HINT,
                    cursor="help",
                ),
            ),
            # CREAR-5 (decision 8): the owner never reads money here — what a new version
            # uses is said in creations where it is asked for; the team reads the dollars
            # in `qualify_api.creative.creations_report`.
            align="center",
            width="100%",
            wrap="wrap",
            gap="0.5rem",
        ),
        # A grid by the room the work really has (a container query, not the window: the
        # «Qualify te sugiere» column narrows it): wide enough, the media gets its own track
        # and a real gutter; narrower, it stacks, media first. See `.q-rv-review`.
        rx.box(
            rx.box(
                rx.box(
                    _media_column(),
                    edit_video_entry(),
                    _image_text_editor(),
                    # founder 2026-11-26: a historia's «Abrir en Instagram» (Android) or how
                    # to finish it from «Descargar» (iPhone), right under its picture
                    story_page_phone_actions(draft.draft_id),
                    # m-25019220: a view-only upload is Instagram's copy — said by its picture
                    rx.cond(
                        draft.view_only_note != "",
                        rx.box(callout(draft.view_only_note, "info"), margin_top="0.75rem"),
                    ),
                    class_name="q-rv-stage",
                ),
                rx.box(_variant_editor(), min_width="0", width="100%"),
                class_name="q-rv-review-grid",
            ),
            class_name="q-rv-review",
        ),
        rx.cond(
            draft.blocking_reason,
            _error_callout(draft.blocking_reason),
        ),
    )


def _reject_dialog() -> rx.Component:
    """A discard is asked once more: a mis-click must not throw a draft away."""
    regenerate = CreativeState.reject_confirm == "regenerate"
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(
                rx.cond(regenerate, "¿Pedir otra versión?", "¿Descartar esta publicación?")
            ),
            rx.alert_dialog.description(
                rx.cond(
                    regenerate,
                    rx.cond(
                        # its files left with the retention: there is nothing to go back to
                        CreativeState.draft.media_purged,
                        "Haremos otra versión con lo mismo que pediste.",
                        "Haremos otra versión con lo mismo que pediste. La actual queda guardada "
                        "para que puedas volver a ella.",
                    ),
                    "La publicación se descarta y no se genera nada nuevo. No se podrá "
                    "aprobar ni publicar.",
                ),
                size="2",
            ),
            # CREAR-5: what the new version uses and what would be left, before it is asked
            rx.cond(
                regenerate & (CreativeState.regen_creations_text != ""),
                rx.cond(
                    CreativeState.regen_creations_short,
                    callout(CreativeState.regen_creations_text, "warn", margin_top="0.75rem"),
                    callout(CreativeState.regen_creations_text, "info", margin_top="0.75rem"),
                ),
            ),
            rx.flex(
                rx.alert_dialog.cancel(
                    rx.button(
                        rx.icon("arrow-left", size=15),
                        "Volver",
                        variant="soft",
                        color_scheme="gray",
                        size="2",
                    ),
                ),
                rx.alert_dialog.action(
                    rx.cond(
                        regenerate,
                        rx.button(
                            rx.icon("refresh-cw", size=15),
                            "Sí, pedir otra versión",
                            size="2",
                            min_height="44px",
                            on_click=CreativeState.confirm_reject,
                            # without enough creations nothing is asked (CREAR-5)
                            disabled=CreativeState.regen_creations_short,
                            **T.tone_scheme("warn"),
                        ),
                        rx.button(
                            rx.icon("circle-x", size=15),
                            "Sí, descartar",
                            size="2",
                            on_click=CreativeState.confirm_reject,
                            **T.tone_scheme("error"),
                        ),
                    ),
                ),
                justify="end",
                gap="0.75rem",
                margin_top="1.25rem",
            ),
            max_width="28rem",
        ),
        open=CreativeState.reject_confirm != "",
        on_open_change=CreativeState.set_reject_confirm_open,
    )


#: m-24842978: the card that replaces the decision bar right after approving. Nothing
#: here says or suggests the publication is already out.
APPROVED_TITLE = "Aprobada. Todavía no se publica."
APPROVED_BODY = "Elige el día y la hora en que sale."
#: …when it cannot be given a day and time yet («aprobada pero no lista»): the reason
#: (`approved_note`, the evaluator's words) follows, and no way to a dead end is offered.
APPROVED_NOT_READY_BODY = "Revisa lo que falta antes de elegir cuándo sale."
APPROVED_SCHEDULE = "Elegir día y hora"
APPROVED_PUBLISH_NOW = "Publicar ahora"
APPROVED_CREATE_ANOTHER = "Crear otra publicación"
#: m-24921091: a piece made for TikTok (`tiktok_video`) never gets a day and time here — the
#: owner finishes it in TikTok — so the card points to the TikTok card instead of saying
#: something is missing.
APPROVED_TIKTOK_TITLE = "Aprobada. Envíala a TikTok para terminarla allá."
APPROVED_TIKTOK_GO = "Ir a enviar a TikTok"
#: m-24945954: …while its video final is not ready yet — nothing to go and press below.
APPROVED_TIKTOK_WAIT_TITLE = "Aprobada. Podrás enviarla a TikTok cuando tu video final esté listo."


def create_another_button() -> rx.Component:
    """«Crear otra publicación»: back to the start of the generator; nothing is copied."""
    return rx.button(
        rx.icon("sparkles", size=16),
        APPROVED_CREATE_ANOTHER,
        variant="soft",
        size="3",
        min_height=T.TAP,
        on_click=CreativeState.go_create_another,
    )


def _approved_next() -> rx.Component:
    """After approving (m-24842978, N3): say plainly that it is not out yet and take the
    owner straight to choosing when it goes out — Tu semana opens on this publication.
    If it cannot go out yet, say what is missing instead of offering that way — its
    1080p final still being made or failed included (m-24820142). A piece made for TikTok
    (m-24921091) points to the TikTok card instead: nothing is missing, it goes there."""
    from .tiktok_state import TikTokDraftState  # noqa: PLC0415

    tiktok = TikTokDraftState.tiktok_only & TikTokDraftState.show_card
    return rx.cond(tiktok, _approved_tiktok_next(), _approved_schedule_next())


def _approved_tiktok_next() -> rx.Component:
    """«Aprobada. Envíala a TikTok para terminarla allá.» and a soft way down to the TikTok
    card (`#tiktok-borrador`), whose send is the one solid button. While the video final
    is not ready (m-24945954) it says so, and offers no way down to a card with no send:
    that card, right below, says when it can go."""
    from .tiktok_state import TikTokDraftState  # noqa: PLC0415

    waiting = TikTokDraftState.final_wait.waiting
    return _card(
        rx.hstack(
            rx.center(rx.icon("circle-check", size=16), class_name="q-rv-glyph"),
            rx.text(
                rx.cond(waiting, APPROVED_TIKTOK_WAIT_TITLE, APPROVED_TIKTOK_TITLE),
                class_name="q-rv-title",
            ),
            align="center",
            spacing="2",
        ),
        rx.flex(
            rx.cond(
                waiting,
                rx.fragment(),
                button_link(
                    rx.icon("arrow-down", size=16),
                    APPROVED_TIKTOK_GO,
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    href="#tiktok-borrador",
                ),
            ),
            create_another_button(),
            gap="0.75rem",
            wrap="wrap",
            width="100%",
        ),
        id=APPROVED_NEXT_ID,
        tab_index=-1,
    )


def _approved_schedule_next() -> rx.Component:
    ready = CreativeState.approved_can_schedule
    # while a text is being edited, its «Guardar» is the filled button (the trim hides this card)
    editing = CreativeState.edit_mode | (CreativeState.image_text_position >= 0)
    return _card(
        rx.hstack(
            rx.center(rx.icon("circle-check", size=16), class_name="q-rv-glyph"),
            rx.vstack(
                rx.text(APPROVED_TITLE, class_name="q-rv-title"),
                rx.text(
                    rx.cond(ready, APPROVED_BODY, APPROVED_NOT_READY_BODY),
                    class_name="q-rv-hint",
                ),
                spacing="0",
            ),
            align="center",
            spacing="2",
        ),
        rx.cond(~ready, readiness_note(CreativeState.approved_hold_note)),
        rx.flex(
            rx.cond(
                ready,
                rx.button(
                    rx.icon("calendar-clock", size=16),
                    APPROVED_SCHEDULE,
                    variant=rx.cond(editing, "soft", "solid"),
                    size="3",
                    min_height=T.TAP,
                    on_click=CreativeState.go_schedule,
                ),
            ),
            # m-24842985: the soft way to «Ahora» — Tu semana opens with it chosen and
            # still asks for «Programar».
            rx.cond(
                ready,
                rx.button(
                    rx.icon("zap", size=16),
                    APPROVED_PUBLISH_NOW,
                    variant="soft",
                    size="3",
                    min_height=T.TAP,
                    on_click=CreativeState.go_publish_now,
                ),
            ),
            create_another_button(),
            gap="0.75rem",
            wrap="wrap",
            width="100%",
        ),
        id=APPROVED_NEXT_ID,
        tab_index=-1,
    )


def _contact_sheet() -> rx.Component:
    """«Revisa tu video antes de aprobarlo» (EF-18, m-25026598): only while the piece
    still waits for a decision and shows a video; nothing at all without a sheet."""
    from .clip_made_editor_view import edited_here  # noqa: PLC0415

    draft = CreativeState.draft
    deciding = draft.can_reject | draft.can_regenerate | draft.can_approve
    return rx.cond(
        deciding & ~CreativeState.show_approved_next & (CreativeState.review_video_key != ""),
        contact_sheet_panel(
            draft.draft_id,
            CreativeState.review_video_key,
            heading="h2",
            framed=True,
            # «Editar texto» edits the publication's copy, not the words on the video:
            # the way is «Pedir otra versión», while the draft offers it
            fix=rx.cond(
                edited_here(),
                contact_sheet_vm.FIX_EDIT,
                rx.cond(draft.can_regenerate, contact_sheet_vm.FIX_CLIP, ""),
            ),
        ),
    )


#: Why «Pedir otra versión» and «Descartar» rest while an earlier version is on screen.
PREVIOUS_VERSION_NOTE = (
    "Estás viendo una versión anterior. Para pedir otra o descartar, vuelve a la más reciente."
)
DECIDE_NOTE_ID = "q-decide-note"
#: Why «Aprobar» is off, one short line in the decision foot; only from facts the state has.
APPROVE_OFF_NO_SECONDS = "Este mes no te alcanzan los segundos de video."
APPROVE_OFF_IMAGE_TEXT = "Guarda o cancela el texto de la imagen."
APPROVE_OFF_RULES = "No cumple las reglas de tu marca: edita el texto."
#: Over a saved version, whose text cannot be edited.
APPROVE_OFF_RULES_SAVED = "No cumple las reglas de tu marca."
#: With «Aprobar» on over a saved version, the foot says which one it approves.
PREVIOUS_VERSION_ONLY_LINE = "Es una versión anterior."
PREVIOUS_VERSION_PREFIX = "Versión anterior. "


def _decision_open() -> rx.Var[bool]:
    """The draft has something to decide."""
    draft = CreativeState.draft
    return draft.can_reject | draft.can_regenerate | draft.can_approve


def _decision_bar() -> rx.Component:
    """The review decision (HITL #2) as it reads in the body: what approving does; its
    buttons are the foot's (`_decision_foot`). It only exists while the draft waits for a
    decision; right after approving it gives way to `_approved_next`."""
    return rx.cond(
        CreativeState.show_approved_next,
        _approved_next(),
        _decision_bar_or_nothing(),
    )


def _decision_bar_or_nothing() -> rx.Component:
    draft = CreativeState.draft
    return rx.cond(
        _decision_open(),
        _card(
            rx.hstack(
                rx.center(rx.icon("gavel", size=16), class_name="q-rv-glyph"),
                rx.vstack(
                    rx.text(
                        rx.cond(
                            draft.can_approve,
                            "Qué pasa al aprobar",
                            "¿Qué hacemos con esta publicación?",
                        ),
                        class_name="q-rv-title",
                    ),
                    rx.cond(
                        draft.can_approve,
                        rx.fragment(),
                        rx.text(
                            "Tú decides qué sale con el nombre de tu marca.",
                            class_name="q-rv-hint",
                        ),
                    ),
                    spacing="0",
                ),
                align="center",
                spacing="2",
            ),
            rx.cond(
                draft.can_approve,
                rx.text(
                    rx.cond(
                        CreativeState.approve_ai_parts,
                        APPROVE_AI_PARTS_NOTE,
                        rx.cond(
                            draft.video_draft.state == VIDEO_DRAFT,
                            "Te quedas con esta versión y preparamos el video en alta calidad. "
                            "Tarda unos minutos. Cuando esté listo eliges el día y la hora en "
                            "que sale.",
                            "Te quedas con esta versión. Después eliges el día y la hora "
                            "en que sale.",
                        ),
                    ),
                    size="2",
                    color=T.TEXT_MUTED,
                ),
            ),
            # founder 2026-10-24: what approving uses of the month's videos — or why it
            # cannot be approved yet
            rx.cond(
                CreativeState.approve_videos_text != "",
                rx.cond(
                    CreativeState.approve_videos_short,
                    callout(CreativeState.approve_videos_text, "warn"),
                    callout(CreativeState.approve_videos_text, "info"),
                ),
            ),
            rx.cond(
                (CreativeState.approve_videos_text != "") & CreativeState.approve_trimmed,
                rx.text(APPROVE_TRIMMED_NOTE, size="1", color=T.TEXT_MUTED),
            ),
            rx.cond(
                CreativeState.selected_approval_label != "",
                rx.text(CreativeState.selected_approval_label, size="2"),
            ),
            rx.cond(
                draft.viewing_previous_version,
                rx.text(PREVIOUS_VERSION_NOTE, size="2", color=T.TEXT_MUTED, id=DECIDE_NOTE_ID),
            ),
            rx.cond(
                CreativeState.edit_mode,
                rx.text(
                    "Guarda o cancela la edición antes de aprobar.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
            ),
            _reject_dialog(),
        ),
        # Nothing to decide (already approved/staged/published): no bar at all — the
        # status badge at the top already says where the draft stands.
        rx.fragment(),
    )


def _foot_line() -> rx.Var[str]:
    """The decision foot's one line: why «Aprobar» is off ("" when no known fact explains
    it) or, when it is on, what approving will use."""
    line = CreativeState.approve_videos_line
    return rx.cond(
        CreativeState.can_approve_now,
        rx.cond(
            CreativeState.draft.viewing_previous_version,
            rx.cond(line != "", PREVIOUS_VERSION_PREFIX + line, PREVIOUS_VERSION_ONLY_LINE),
            line,
        ),
        rx.cond(
            CreativeState.approve_videos_short,
            APPROVE_OFF_NO_SECONDS,
            rx.cond(
                CreativeState.image_text_position >= 0,
                APPROVE_OFF_IMAGE_TEXT,
                rx.cond(
                    (CreativeState.edit_blocking.length() > 0) & ~CreativeState.version_loading,
                    rx.cond(
                        CreativeState.draft.viewing_previous_version,
                        APPROVE_OFF_RULES_SAVED,
                        APPROVE_OFF_RULES,
                    ),
                    "",
                ),
            ),
        ),
    )


def _decision_buttons() -> rx.Component:
    """«Aprobar» with «Pedir otra versión» and «Descartar» (which ask first)."""
    draft = CreativeState.draft
    described = rx.cond(draft.viewing_previous_version, DECIDE_NOTE_ID, "")

    def quiet(label: str, enabled: rx.Var[bool], regenerate: bool) -> rx.Component:
        return rx.button(
            label,
            variant="soft",
            color_scheme="gray",
            size="2",
            disabled=~enabled,
            aria_describedby=described,
            on_click=CreativeState.ask_reject(regenerate),
        )

    return decision_foot(
        rx.button(
            rx.icon("circle-check", size=15),
            CreativeState.approve_label,
            size="3",
            class_name="q-step-primary",
            disabled=~CreativeState.can_approve_now,
            aria_describedby=REASON_ID_PAGE,
            on_click=CreativeState.approve_selected,
        ),
        quiet(REGENERATE_LABEL, draft.can_regenerate, True),
        quiet("Descartar", draft.can_reject, False),
        reason=_foot_line(),
    )


def _decision_foot() -> rx.Component:
    """The decision's buttons, always in view: mounted while a single piece waits for a
    decision and nothing is being edited (§11.12-h: the edit bar wins). Not after a failed
    read: what the page holds of this piece may be out of date."""
    from .clip_made_edit_view import editing_open, redo_open  # noqa: PLC0415

    draft = CreativeState.draft
    read_failed = (CreativeState.detail_error != "") & ~CreativeState.poll_timed_out
    return rx.cond(
        ~_detail_reading() & ~read_failed,
        rx.cond(
            CreativeState.draft & ~_is_parts_parent(),
            rx.cond(
                _decision_open()
                & ~draft.is_drafting
                & ~draft.is_failed
                & ~CreativeState.show_approved_next
                & ~CreativeState.edit_mode
                & ~(editing_open() | redo_open()),
                _decision_buttons(),
            ),
        ),
    )


def _campaign_option(option) -> rx.Component:
    return rx.select.item(option.name, value=option.id)


def _campaign_recolor() -> rx.Component:
    """Change the colour of the POST's campaign — for every POST and event of it."""
    s = CampaignState
    return rx.popover.root(
        rx.popover.trigger(
            rx.button(
                rx.icon("palette", size=13),
                "Color",
                variant="ghost",
                color_scheme="gray",
                size="1",
                disabled=s.busy,
                aria_label="Cambiar el color de la campaña",
            )
        ),
        rx.popover.content(
            rx.vstack(
                rx.text("Color de la campaña", size="2", weight="bold"),
                color_swatches(
                    s.current_color, s.recolor, COLOR_LABELS, label="Color de la campaña"
                ),
                rx.text(
                    "Cambia el color en todas las publicaciones de esta campaña.",
                    size="1",
                    color=T.TEXT_MUTED,
                ),
                spacing="2",
                max_width="16rem",
            ),
            side="bottom",
            align="start",
        ),
    )


def _campaign_field() -> rx.Component:
    """QUA-143: the POST's campaign — the one place it is created and assigned. Pick one
    of the brand's campaigns, create one by name right here, or leave the POST
    independent. It never changes the POST's revision, status or approval, so it is
    available in every state, an approved and scheduled POST included."""
    s = CampaignState
    picker = rx.select.root(
        rx.select.trigger(
            placeholder="Sin campaña",
            aria_label="Campaña de la publicación",
            # a long name ends in «…» inside the card (Radix never shrinks its trigger)
            max_width="100%",
            min_width="0",
            min_height=T.TAP,
        ),
        rx.select.content(
            rx.select.item("Sin campaña (publicación independiente)", value=NO_CAMPAIGN),
            rx.cond(
                s.options.length() > 0,
                rx.select.separator(),
            ),
            rx.foreach(s.options, _campaign_option),
            class_name="q-campaign-options",
        ),
        value=s.current_id,
        on_change=s.choose,
        disabled=s.busy | s.loading,
        size="2",
    )
    create_form = rx.hstack(
        rx.input(
            value=s.new_name,
            on_change=s.set_new_name,
            on_key_down=s.create_on_enter,
            placeholder="Nombre de la campaña",
            max_length=60,
            auto_focus=True,
            size="2",
            width="16rem",
            aria_label="Nombre de la nueva campaña",
        ),
        color_swatches(
            s.new_color, s.set_new_color, COLOR_LABELS, label="Color de la nueva campaña"
        ),
        rx.button("Crear", on_click=s.create, loading=s.busy, variant="soft", size="2"),
        rx.button(
            "Cancelar", on_click=s.cancel_create, variant="ghost", color_scheme="gray", size="2"
        ),
        align="center",
        spacing="2",
        wrap="wrap",
    )
    return _card(
        rx.hstack(
            rx.center(rx.icon("flag", size=15), class_name="q-section-glyph"),
            rx.vstack(
                rx.text("Campaña", size="2", weight="bold"),
                rx.cond(
                    s.current_name != "",
                    rx.hstack(
                        campaign_badge(s.current_name, s.current_color),
                        _campaign_recolor(),
                        align="center",
                        spacing="2",
                        max_width="100%",
                    ),
                    rx.text(
                        "Publicación independiente: no pertenece a ninguna campaña.",
                        size="1",
                        color=T.TEXT_MUTED,
                    ),
                ),
                spacing="1",
                min_width="0",
            ),
            rx.spacer(),
            rx.cond(
                s.creating,
                create_form,
                rx.hstack(
                    picker,
                    rx.button(
                        rx.icon("plus", size=14),
                        "Nueva campaña",
                        on_click=s.start_create,
                        variant="soft",
                        size="2",
                        class_name="q-tap-phone",
                        disabled=s.busy | s.loading,
                    ),
                    align="center",
                    spacing="2",
                    wrap="wrap",
                    max_width="100%",
                    min_width="0",
                ),
            ),
            align="center",
            width="100%",
            wrap="wrap",
            gap="0.75rem",
        ),
        rx.cond(s.error != "", _error_callout(s.error)),
    )


def _history_line() -> rx.Component:
    """m-24842981: «Ya probada» / «Por probar» on the publication's own page, with its
    help in sight: «Ya salió 3 veces en tus redes: puedes repetirla.»
    Only once the publication is approved (the state fills it then, `_history_texts`) —
    before that it does not help any decision; nothing either if the count is unknown."""
    return rx.cond(
        (CreativeState.draft_history_help != "")
        # m-25019220: a view-only upload is not «Por probar» — its line is by the picture
        & (CreativeState.draft.view_only_note == "")
        & ~CreativeState.draft.is_drafting
        & ~CreativeState.draft.is_failed,
        rx.hstack(
            rx.cond(
                CreativeState.draft_history_word == "Ya probada",
                tone_badge(
                    CreativeState.draft_history_word,
                    "info",
                    icon=TEMPERATURE_ICONS[TEMPERATURE_COLD],
                ),
                tone_badge(
                    CreativeState.draft_history_word,
                    "neutral",
                    icon=TEMPERATURE_ICONS[TEMPERATURE_HOT],
                ),
            ),
            rx.text(CreativeState.draft_history_help, size="2", color=T.TEXT_MUTED),
            align="center",
            spacing="2",
            wrap="wrap",
            width="100%",
        ),
    )


def _version_selector() -> rx.Component:
    """One visible button per saved version, beside the copy variants. The chosen one is
    soft accent with its check, never filled (§10.20-3); the others soft gray. ONE button
    whose props change, and `aria-disabled` (not `disabled`) while the version loads, so
    choosing never drops the keyboard focus; `view_version` ignores a press meanwhile."""
    draft = CreativeState.draft

    def button(version) -> rx.Component:
        chosen = draft.viewed_version_id == version.version_id
        return rx.button(
            rx.cond(chosen, rx.icon("check", size=14, aria_hidden="true")),
            rx.vstack(
                rx.text(version.label),
                rx.text(version.created_label, size="1"),
                rx.cond(~version.available, rx.text("No se pudo generar", size="1")),
                spacing="0",
                align_items="start",
            ),
            variant="soft",
            color_scheme=rx.cond(chosen, T.tone_scale("accent"), "gray"),
            on_click=CreativeState.view_version(version.version_id),
            disabled=~version.available | CreativeState.edit_mode,
            aria_disabled=rx.cond(CreativeState.version_loading, "true", "false"),
            aria_pressed=rx.cond(chosen, "true", "false"),
            title=rx.cond(version.available, version.created_label, "No se pudo generar"),
            size="2",
            min_height="44px",
            height="auto",
            padding_y="0.5rem",
        )

    return rx.flex(
        rx.foreach(draft.versions, button),
        gap="0.5rem",
        wrap="wrap",
        width="100%",
    )


#: m-25016656: the kind of a video by parts' parent draft (ADR 44). Its parts never reach
#: the lists (VE-08), so a `/drafts/<id>` of this kind is always the parent.
PARTS_PARENT_KIND = "shot_video"
PARTS_DRAFTING_TITLE = "Preparando tu video por partes…"
PARTS_DRAFTING_TEXT = (
    "Primero escribimos lo que dice cada parte. Después se crean una por una y las ves "
    "aparecer aquí. Puedes salir: el video te espera en Por aprobar."
)
POST_TEXT_TITLE = "Texto de la publicación"
COPY_TEXT_LABEL = "Copiar texto"
COPIED_TEXT = "Texto copiado"


def _is_parts_parent() -> rx.Var[bool]:
    return CreativeState.draft.kind == PARTS_PARENT_KIND


def _parts_parent_stale() -> rx.Var[bool]:
    """The open draft is a video by parts and reading it again failed: `load_draft` keeps
    that same piece's `draft` (another one's is dropped, m-25434909) and says why in
    `detail_error`. Nothing of that video is shown
    then — not its parts (they would poll for a video this URL is not), not its wait
    and queue (whose «Cancelar» would act on it), not its badges. `detail_error` is
    only ever set by those reads and by the drafting poll's timeout; the timeout is the
    one that raises `poll_timed_out` (and `load_draft` lowers it before reading), so a
    parent whose wait just ran long keeps its wait."""
    return _is_parts_parent() & (CreativeState.detail_error != "") & ~CreativeState.poll_timed_out


def _parts_drafting_panel() -> rx.Component:
    """The parent of a video by parts while its own text is written: its parts do not
    exist yet, so neither the parts' panel nor «Tu video completo» are mounted — the
    one poll running is `CreativeState`'s; the parts' poll starts when this gives way."""
    # the house's loader is the bar, never a spinner (§ request 2026-10-02); the time
    # waited sits on its own line under it, so nothing is squeezed at 375 px
    return _card(
        progress_panel(
            rx.cond(
                CreativeState.draft.queue.label != "",
                CreativeState.draft.queue.label,
                PARTS_DRAFTING_TITLE,
            ),
            PARTS_DRAFTING_TEXT,
            creep_seconds=60,
        ),
        rx.cond(
            CreativeState.poll_elapsed_label != "",
            rx.text(
                CreativeState.poll_elapsed_label,
                size="1",
                color=T.TEXT_MUTED,
                width="100%",
                text_align="center",
            ),
        ),
    )


def _has_post_text() -> rx.Var[bool]:
    """A variant on screen with words to copy: an empty text draws no card at all."""
    variant = CreativeState.selected_variant
    return variant & (variant.rendered_caption != "")


def _parts_post_text() -> rx.Component:
    """The parent's post text, read only, with «Copiar texto» — what the generator
    shows under «Tu video completo» (`content_generator._post_text`)."""
    variant = CreativeState.selected_variant
    return rx.cond(
        _has_post_text(),
        _card(
            rx.heading(POST_TEXT_TITLE, size="3", as_="h3"),
            rx.text(variant.rendered_caption, size="2", white_space="pre-wrap"),
            rx.button(
                rx.icon("copy", size=14),
                COPY_TEXT_LABEL,
                variant="soft",
                size="2",
                min_height="44px",
                # the owner hears it went through, as «Guion copiado» in the generator
                on_click=[
                    rx.set_clipboard(variant.rendered_caption),
                    rx.toast.success(COPIED_TEXT),
                ],
            ),
        ),
    )


def _parts_parent_waiting() -> rx.Component:
    """The parent while its own text is written (`drafting`): the wait only — no parts'
    panel and no «Tu video completo», so their poll never runs beside this one."""
    from .queue_notice import queue_notice  # noqa: PLC0415

    draft = CreativeState.draft
    return rx.vstack(
        queue_notice(draft.queue, draft.draft_id),
        _parts_drafting_panel(),
        spacing="4",
        width="100%",
    )


def _parts_parent_failed() -> rx.Component:
    """A failed (or cancelled) parent says what to do; parts it already had (rare) show
    under it — the panel draws nothing when there are none. Never the review panel."""
    from .part_progress_panel import part_progress_panel  # noqa: PLC0415

    return rx.vstack(
        _failed_panel(),
        part_progress_panel(CreativeState.draft.draft_id),
        spacing="4",
        width="100%",
    )


def _inspiration_card(parent_id: rx.Var[str] | str) -> rx.Component:
    """m-24921083 (Deivid, 2026-11-13): «Video de inspiración» — the reel the video by
    parts is inspired by, as a card like «Texto de la publicación» and «Campaña»: its
    account («@thegoldenbalance», when known) and «Ir al video ↗» (another tab, https
    only). No card without the reel's address, or while «Tu video completo» holds
    another video's read. Laid out as «Campaña»: its glyph, the title with the account
    under it, and the button beside them — below them when the row does not fit
    (Deivid, 2026-11-13: «al lado y si no cabe pues abajo»)."""
    from . import part_review_vm as review_vm  # noqa: PLC0415
    from .final_video_card_state import FinalVideoState as F  # noqa: PLC0415

    return rx.cond(
        (F.inspiration_url != "") & (F.parent_id == parent_id),
        _card(
            # the head of «Campaña» (`_campaign_field`): glyph and title on the left, a
            # spacer, the control flush right — below them when the row does not fit
            rx.hstack(
                rx.center(
                    rx.icon("clapperboard", size=15),
                    class_name="q-section-glyph",
                    aria_hidden="true",
                ),
                rx.vstack(
                    rx.heading(review_vm.INSPIRATION_TITLE, size="2", weight="bold", as_="h3"),
                    rx.cond(
                        F.inspiration_account != "",
                        rx.text(F.inspiration_account, size="2", weight="medium"),
                    ),
                    spacing="1",
                    min_width="0",
                ),
                rx.spacer(),
                rx.button(
                    rx.el.a(
                        review_vm.INSPIRATION_BUTTON,
                        href=F.inspiration_url,
                        target="_blank",
                        rel="noopener noreferrer",
                    ),
                    as_child=True,
                    variant="soft",
                    size="2",
                    min_height="44px",
                ),
                align="center",
                width="100%",
                wrap="wrap",
                gap="0.75rem",
            ),
        ),
    )


def _parts_notice_due() -> rx.Var[bool]:
    """m-25434911: a parts video's final being made, ready for the owner to confirm (until
    confirmed) or failed, while the video is approved: changing a part takes it back to
    review and its join keeps the old state. One that will never come has its own note."""
    draft = CreativeState.draft
    video = draft.video_draft
    return (
        (draft.status == "approved")
        & (
            video.can_retry
            | video.rendering
            # not `can_review_final`: a confirmed video keeps that button
            | (video.state == VIDEO_FINAL_READY)
        )
        & (CreativeState.no_final_note == "")
    )


def _parts_parent_made() -> rx.Component:
    """The parent once its text came out: «Tu video completo» (the ONLY place it is
    approved), its parts' status line and the parts waiting for a decision, its text,
    the campaign and, once approved, the history line and «Tu oferta»."""
    # lazy: `final_video_card` imports this module (as `content_generator` does)
    from .final_video_card import COLUMNS, final_video_card  # noqa: PLC0415
    from .offer_mark_ui import offer_mark_control  # noqa: PLC0415
    from .part_progress_panel import part_progress_panel  # noqa: PLC0415

    draft = CreativeState.draft
    return rx.vstack(
        rx.cond(draft.failure_detail != "", callout(draft.failure_detail, "warn")),
        # m-25016656 (Deivid, «Sí, opción A»): the whole video on top, then the parts'
        # one status line and the parts that wait for a decision (the generator keeps
        # the panel above the card: `content_generator._parts_video_result`)
        # m-25419928: the card below says nothing of a final that will never come
        rx.cond(
            CreativeState.no_final_note != "",
            rx.vstack(
                callout(CreativeState.no_final_note, "warn"),
                create_another_button(),
                spacing="2",
                width="100%",
            ),
        ),
        # m-25434911: the card says nothing of the final once approved: the wait,
        # «Revisar video» and «Intentar de nuevo» go here
        rx.cond(_parts_notice_due(), _video_draft_notice()),
        final_video_card(draft.draft_id, layout=COLUMNS),
        # founder 2026-11-26: the same phone actions as a single piece, under the video
        story_page_phone_actions(draft.draft_id),
        part_progress_panel(draft.draft_id, with_card=True),
        _parts_post_text(),
        # m-24921083 (Deivid, 2026-11-13): the reel it is inspired by, above «Campaña»
        _inspiration_card(draft.draft_id),
        _campaign_field(),
        _history_line(),
        offer_mark_control(
            draft.draft_id,
            (draft.status == "approved")
            | (draft.status == "staged")
            | (draft.status == "published"),
        ),
        # m-25040496: the owner marks a piece he uses as an Instagram historia
        story_mark_control(draft.draft_id, draft.status),
        spacing="4",
        width="100%",
    )


def _parts_parent_detail() -> rx.Component:
    """m-25016656: a video by parts opened again from «Por aprobar» or «Aprobados» shows
    what the generator shows right after creating it. Never the single piece's review
    panel, decision bar, retention or 480p notices, «otra versión», promotion link or
    TikTok card: the parent has no file of its own. A read that failed (another
    business's id, a junk id) shows nothing of the previous video."""
    from .queue_notice import queue_notice  # noqa: PLC0415

    draft = CreativeState.draft
    # a failed read first: it hides even the wait of a parent that was drafting
    return rx.cond(
        _parts_parent_stale(),
        rx.fragment(),
        rx.cond(
            draft.is_drafting,
            _parts_parent_waiting(),
            rx.vstack(
                queue_notice(draft.queue, draft.draft_id),
                rx.foreach(draft.warnings, lambda warning: callout(warning, "warn")),
                rx.cond(draft.is_failed, _parts_parent_failed(), _parts_parent_made()),
                spacing="4",
                width="100%",
            ),
        ),
    )


def _detail_error() -> rx.Component:
    """Why the piece was not read, with its way out when there is one (m-25434909)."""
    return rx.cond(
        CreativeState.detail_way_out != "",
        retry_callout(
            CreativeState.detail_error,
            CreativeState.retry_draft,
            session_lost=CreativeState.detail_way_out == "login",
        ),
        _error_callout(CreativeState.detail_error),
    )


def draft_detail_index() -> rx.Component:
    """«Revisar publicación» (`/drafts/<id>`): a single piece's review, or — for a video
    by parts' parent (m-25016656) — its parts and «Tu video completo», as right after
    creating it."""
    from .clip_made_edit_state import DETAIL_TITLE_ID  # noqa: PLC0415
    from .clip_made_editor_view import editor_open, editor_page  # noqa: PLC0415

    detail = rx.fragment(
        page_header(
            "Revisar publicación",
            "Tú decides qué sale con el nombre de tu marca.",
            rx.cond(_assist_shown(), assistant_toggle(count="1")),
            kicker=ficha_back_link(),
            title_id=DETAIL_TITLE_ID,
        ),
        _padded(
            rx.hstack(
                rx.cond(
                    ~_detail_reading(),
                    rx.cond(
                        CreativeState.draft & ~_parts_parent_stale(),
                        rx.badge(
                            CreativeState.draft.kind_label,
                            color_scheme="gray",
                            variant="surface",
                            size="2",
                        ),
                    ),
                ),
                rx.spacer(),
                rx.cond(
                    _detail_reading(),
                    rx.fragment(),
                    rx.cond(
                        CreativeState.draft & ~_parts_parent_stale(),
                        _detail_status(),
                    ),
                ),
                width="100%",
                align="center",
            ),
            rx.cond(
                (CreativeState.detail_error != "")
                & ~_detail_behind()
                & ~CreativeState.late_notice_hidden,
                _detail_error(),
            ),
            rx.cond(
                (CreativeState.action_error != "") & ~_detail_behind(),
                # m-25381945: a failed action moves the focus here; `role="alert"` stays
                # for when the focus is left in a field
                callout(CreativeState.action_error, "error", id=ACTION_ERROR_ID, tab_index=-1),
            ),
            rx.cond(
                # no piece and no error: the server has not answered, or `load_draft` not begun
                _detail_reading() | (~CreativeState.draft & (CreativeState.detail_error == "")),
                skeleton_rows(1, height="18rem", radius=T.RADIUS_CARD),
                rx.cond(
                    CreativeState.draft,
                    rx.cond(
                        _is_parts_parent(),
                        _parts_parent_detail(),
                        _single_piece_detail(),
                    ),
                    rx.fragment(),
                ),
            ),
            # m-25419928: the watch of a final lasts while the page says it is on screen;
            # m-25419940: so does the watch of a paid preview being recovered
            rx.cond(
                CreativeState.draft.video_draft.rendering | CreativeState.draft.recovering,
                rx.moment(
                    interval=REEL_WAIT_HEARTBEAT_MS,
                    on_change=lambda _tick: CreativeState.final_wait_heartbeat,
                    display="none",
                ),
            ),
        ),
        # after the body, so on a desktop it sticks to the panel's bottom edge
        _decision_foot(),
    )
    return app_shell(
        # m-25389196: «Editar video» takes the whole panel while it is open
        rx.cond(editor_open(), editor_page(), detail),
        assistant=rx.cond(_assist_shown(), draft_assistant()),
    )


def _detail_status() -> rx.Component:
    """The state pill at the top of a piece's detail."""
    from .clip_parts_wait_view import clip_parts_badge  # noqa: PLC0415

    draft = CreativeState.draft
    status = status_badge(
        draft.status,
        rx.cond(draft.queue.label != "", draft.queue.label, draft.status_label),
        draft.status_tone,
    )
    # m-25026640: a Clip that lists its AI parts says whether they wait for the owner
    making = status_badge(draft.status, draft.status_label, draft.status_tone)
    # m-25112921: waiting for avatars it is not «En fila»; a failed one needs the owner
    attention = tone_badge(clip_avatar_vm.ATTENTION, "warn", icon="triangle-alert", size="2")
    clip = rx.cond(
        draft.is_drafting & avatar_needs_owner(draft.draft_id),
        attention,
        clip_parts_badge(
            rx.cond(draft.is_drafting & avatar_waiting(draft.draft_id), making, status), making
        ),
    )
    return rx.cond(draft.kind == "clip", clip, status)


def _clip_being_made() -> rx.Component:
    """A Clip being made: its AI parts' list (m-25026640); without parts listed, its
    avatars' box if it has them (m-25112921), else the usual wait. While an avatar is
    awaited its box also goes over the parts' list."""
    from .clip_made_editor_view import saved_wait  # noqa: PLC0415
    from .clip_parts_wait_view import clip_parts_wait_section  # noqa: PLC0415

    return clip_parts_wait_section(
        saved_wait(
            clip_wait_or(
                CreativeState.draft.draft_id,
                CreativeState.draft.clip_mixed,
                _drafting_panel(),
                _card,
            )
        ),
        above=rx.cond(
            avatar_waiting(CreativeState.draft.draft_id),
            _card(clip_wait_box(CreativeState.draft.draft_id)),
        ),
    )


def _single_piece_detail() -> rx.Component:
    """Every kind but a video by parts' parent: the piece's own review, as before."""
    from .clip_made_edit_view import (  # noqa: PLC0415
        editing_open,
        made_copy_notice,
        made_trim_section,
        redo_open,
    )
    from .clip_made_editor_view import saved_wait_over  # noqa: PLC0415
    from .offer_mark_ui import offer_mark_control  # noqa: PLC0415
    from .queue_notice import queue_notice  # noqa: PLC0415
    from .tiktok_ui import tiktok_draft_card  # noqa: PLC0415

    return rx.vstack(
        # m-25367033: a video just made from an approved one's trim
        made_copy_notice(),
        saved_wait_over(),
        # m-25398007: once approved, the old-data warning is the first thing seen
        approved_notice(),
        _retention_notice(),
        rx.cond(
            # m-25112921: «en fila» would be false beside the avatars' box
            CreativeState.draft.is_drafting & avatar_waiting(CreativeState.draft.draft_id),
            rx.fragment(),
            queue_notice(CreativeState.draft.queue, CreativeState.draft.draft_id),
        ),
        _cancelled_final_next(),
        _video_draft_notice(),
        rx.cond(
            CreativeState.draft.other_version_pending != "",
            callout(CreativeState.draft.other_version_pending, "info"),
        ),
        _history_line(),
        clip_wait_one_watcher(
            CreativeState.draft.draft_id,
            CreativeState.draft.clip_avatars & CreativeState.draft.is_drafting,
        ),
        rx.cond(
            # m-25188222: one ad button — a historia's own offer takes its place
            PromotionState.entry_available & ~story_ad_offered(CreativeState.draft.draft_id),
            promotion_link(
                CreativeState.draft.draft_id,
                label=rx.cond(
                    PromotionState.entry_unpublished, "Anunciar sin publicar", "Promocionar"
                ),
            ),
        ),
        # m-25188222: a historia's «Promocionar como anuncio», as on its card
        story_page_ad_offer(CreativeState.draft.draft_id),
        rx.foreach(
            CreativeState.draft.warnings,
            lambda warning: callout(warning, "warn"),
        ),
        rx.foreach(CreativeState.draft.notes, lambda text: callout(text, "info")),
        rx.cond(
            CreativeState.draft.is_drafting,
            # m-25026640: a Clip waiting for its AI parts lists them instead
            rx.cond(
                CreativeState.draft.kind == "clip",
                _clip_being_made(),
                _drafting_panel(),
            ),
            rx.cond(
                CreativeState.draft.is_failed,
                rx.vstack(
                    _failed_panel(),
                    rx.cond(CreativeState.draft.versions.length() > 0, _review_panel()),
                    spacing="4",
                    width="100%",
                ),
                rx.vstack(
                    # a regeneration that did not come out keeps the
                    # previous version and says so (m-24828909)
                    rx.cond(
                        CreativeState.draft.failure_detail != "",
                        callout(CreativeState.draft.failure_detail, "warn"),
                    ),
                    _review_panel(),
                    # EF-18 (m-25026598): the video's frames with its texts and
                    # effects, right before the decision; informative, never blocking
                    _contact_sheet(),
                    # m-25042561: it shows old data; it only warns
                    review_notice(),
                    # m-25367033: «Recortar partes» of a made Clip; while it is open the
                    # decision waits (approving would lose what he chose)
                    made_trim_section(),
                    # m-25026640: the same while a part's «Rehacer esta parte» is open
                    rx.cond(editing_open() | redo_open(), rx.fragment(), _decision_bar()),
                    spacing="4",
                    width="100%",
                ),
            ),
        ),
        # in every state, after the decision
        _campaign_field(),
        rx.cond(
            ~CreativeState.draft.is_drafting & ~CreativeState.draft.is_failed,
            rx.vstack(
                # m-24945889: the business's offer for its WhatsApp chats («Tu oferta»)
                offer_mark_control(
                    CreativeState.draft.draft_id,
                    (CreativeState.draft.status == "approved")
                    | (CreativeState.draft.status == "staged")
                    | (CreativeState.draft.status == "published"),
                ),
                # m-25040496: «Es una historia», in any approval state
                story_mark_control(CreativeState.draft.draft_id, CreativeState.draft.status),
                # m-24921091: an approved video can also go to the owner's TikTok (never
                # published from here).
                tiktok_draft_card(),
                spacing="4",
                width="100%",
            ),
        ),
        spacing="4",
        width="100%",
    )
