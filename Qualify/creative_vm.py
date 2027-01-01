"""View-models for the Brand Content Engine screens (design §6) — frozen dataclasses.

Same custody rules as `connections_vm.py`: every Reflex var serializes to the client, so
the states only ever hold these whitelisted dataclasses — never an ORM row, never a
service record, and never anything credential-bearing (there is no field here that could
carry an API key, so there is no route from the platform key to the browser).

This module is pure on purpose: stdlib + `qualify_creative` (schemas/enums, itself pure)
only — no Reflex, no `qualify_api`, no database — so `test_creative_vm.py` runs with a
plain interpreter. Builders here do *display* work (labels, ordering, formatting), not
business logic: readiness verdicts, FSM edges and hard rules are computed server-side by
the backend and arrive as facts.

User-facing strings are Spanish (the operator is Spanish-speaking); code stays English.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple, Protocol

from qualify_creative.ad_destination import AD_CTA_LABELS, AdCTA
from qualify_creative.creations import GivenBack
from qualify_creative.enums import AwarenessLevel, ContentType, DraftStatus, ImageRoute
from qualify_creative.queue_errors import (
    CANCELLED_TEXT,
    FINAL_EXPIRED_TEXT,
    FINAL_LEFT_BEHIND_MARK,
    FINAL_UNDERWAY_MARK,
    UNCERTAIN_PUBLICATION_TEXT,
    UNCERTAIN_REASON,
    UNCERTAIN_VIDEO_TEXT,
    uncertain_error,
)
from qualify_creative.schemas import (
    BUSINESS_PERKS_MAX,
    HASHTAG_HARD_LIMIT,
    CopyPayload,
    ImagePolicy,
    normalize_business_perks,
)

from .ask_more_vm import balance_with_extras

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Draft status display

#: DraftStatus value -> operator-facing label. Every enum member has an entry — the
#: fallback below exists for forward compatibility, not for laziness.
STATUS_LABELS: dict[str, str] = {
    DraftStatus.DRAFTING.value: "Generando",
    DraftStatus.GENERATED.value: "Listo para revisar",
    DraftStatus.APPROVED.value: "Aprobado",
    DraftStatus.REJECTED.value: "Rechazado",
    DraftStatus.STAGED.value: "Preparado en Meta",
    DraftStatus.PUBLISHED.value: "Publicado",
    DraftStatus.FAILED.value: "No salió",
}

#: DraftStatus value -> Radix color scheme for the badge. Never color alone in the UI —
#: the label above always ships with it.
STATUS_TONES: dict[str, str] = {
    DraftStatus.DRAFTING.value: "blue",
    DraftStatus.GENERATED.value: "amber",
    DraftStatus.APPROVED.value: "grass",
    DraftStatus.REJECTED.value: "gray",
    DraftStatus.STAGED.value: "iris",
    DraftStatus.PUBLISHED.value: "grass",
    DraftStatus.FAILED.value: "tomato",
}

_UNKNOWN_TONE = "gray"


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


def status_tone(status: str) -> str:
    return STATUS_TONES.get(status, _UNKNOWN_TONE)


# ---------------------------------------------------------------------------
# Failure reasons (design §6.5: translated + a CONCRETE action, never a bare code)


@dataclass(frozen=True)
class FailureVM:
    """A typed failure translated for the operator, with the concrete next step."""

    reason: str  # FailureReason value, stable key
    label: str  # what happened, in Spanish
    action_label: str  # what to DO about it
    action_route: str  # screen that fixes it ("" when the fix is not a screen)


#: FailureReason value -> (label, action, route). A FAILED draft is terminal in the FSM,
#: so "retry" always means a new brief — hence /create, not a regenerate edge.
FAILURE_INFO: dict[str, tuple[str, str, str]] = {
    # CREAR-5 (decision 8): the owner never reads money — the team's dollar cap is a
    # safety net. What it says came back is only what the ledger shows (m-25419930): the
    # creations and vistas previas of a refunded charge (`_limit_note`)
    "budget_exceeded": (
        "No pudimos crear esta publicación: tu negocio llegó a su límite de este mes.",
        "Escríbenos y lo revisamos contigo",
        "",
    ),
    # m-25419930: the ask lost the race for the last of the month, nothing was charged.
    # Generic on purpose: what fell short may be creations, videos or vistas previas.
    # Its action is a link to the screen, not the button that sends the request
    "not_enough_creations": (
        "Lo que te quedaba este mes no alcanzó para crear esta publicación. No te "
        "descontamos nada. Pide más en Configuración, en «Tu plan», o créala cuando se "
        "renueve tu plan.",
        "Ir a pedir más",
        "/settings#tu-plan",
    ),
    "credential_invalid": (
        "No pudimos crear tu publicación por un problema de nuestro lado. "
        "Escríbenos a contacto@attitudefactory.co y lo revisamos contigo.",
        "",
        "",
    ),
    UNCERTAIN_REASON: (
        UNCERTAIN_PUBLICATION_TEXT,
        "Escríbenos para revisarlo",
        "",
    ),
    # «Esta no se te cobró» is true because a draft reads `failed` only once its refund is saved
    # in the same transaction, a Clip's scene vistas previas included since m-25389799
    # (`creative/undelivered.py`; a waiting Clip: `_fail_waiting_clip`). While the refund cannot
    # be saved it stays in progress and charged, with no failure shown (m-25414407). Limits: what
    # an earlier version delivered stays charged, and a draft that failed before m-25414407 may
    # have kept its charge. It does not repeat the failed panel's heading («No pudimos crear tu
    # publicación») nor say how to retry, because a gallery shows «Crear las que faltan» instead.
    "provider_error": (
        "Algo falló mientras creábamos tu publicación. Esta no se te cobró. "
        "Puedes intentarlo otra vez.",
        "Crear otra publicación",
        "/create",
    ),
    "fidelity_rejected": (
        "Ningún texto generado cumplió las reglas de tu marca (palabras prohibidas, "
        "promesas que no se pueden hacer, largo, emojis o etiquetas), así que la "
        "publicación no se guardó. Reintenta: cada intento escribe textos nuevos.",
        "Reintenta, o revisa las reglas en Tu marca",
        "/brand/kit",
    ),
    "route_blocked_by_policy": (
        "Con esa opción de imagen no pudimos crear tu publicación. Elige otra y créala otra vez.",
        "Crear otra publicación",
        "/create",
    ),
    "refusal": (
        "No pudimos crear esta publicación con ese tema. Cámbialo un poco y créala otra vez.",
        "Crear otra publicación",
        "/create",
    ),
    "media_expired": (
        "La imagen venció antes de publicarse. Créala otra vez cuando quieras.",
        "Crear otra publicación",
        "/create",
    ),
    "timeout": (
        "Tu publicación tardó demasiado y no alcanzó a salir. Créala otra vez cuando quieras.",
        "Crear otra publicación",
        "/create",
    ),
    # Template render (plan-mvp-plantillas-remotion.md; packages/render/CONTRACT.md §4.2)
    "render_error": (
        "No pudimos armar tu publicación con la plantilla. Créala otra vez cuando quieras.",
        "Crear otra publicación",
        "/create",
    ),
    "invalid_parameters": (
        "El texto o las fotos no sirvieron para esta publicación. "
        "Acorta el texto o cambia las fotos y créala otra vez.",
        "Crear otra publicación",
        "/create",
    ),
    # The text layer's compositor (m-25040499): one honest reason, the piece is refunded
    # (`_refund_if_not_delivered`); there is no free retry yet, so the button opens a new
    # order. A catalog price label never overflows its box (≤ 21 characters fit the
    # narrowest one), so the price code says the same — the owner has nothing to shorten.
    "price_does_not_fit": (
        "No pudimos terminar tu publicación. Esta no se te cobró. Créala otra vez cuando quieras.",
        "Crear otra publicación",
        "/create",
    ),
    "compose_unavailable": (
        "No pudimos terminar tu publicación. Esta no se te cobró. Créala otra vez cuando quieras.",
        "Crear otra publicación",
        "/create",
    ),
    "dependency_failed": (
        "No pudimos leer una foto, un video o una tipografía de tu marca.",
        "Revisa los archivos del producto y de tu marca y reintenta",
        "/brand/kit",
    ),
    "cancelled": (
        "La publicación se canceló antes de terminar. Créala otra vez cuando quieras.",
        "Crear otra publicación",
        "/create",
    ),
    # Video por partes (VE-09): a part that could not be made as planned; its vista
    # previa was given back. The full sentence is the draft's failure_detail; the action
    # is empty — UI-7 adds the real buttons ([Hacerla nueva] [Quitar parte]).
    "refused_face": ("Aparece una persona en esta parte", "", ""),
    "source_purged": ("El original de esta parte ya no está", "", ""),
    "not_edit_eligible": ("Esta parte no puede quedar igual", "", ""),
    "analysis_not_ready": ("Todavía estamos mirando el reel", "", ""),
    "window_unavailable": ("No pudimos tomar este momento del reel", "", ""),
    "part_failed": ("No pudimos crear esta parte", "", ""),
    # m-25112921 (contract §1.4): a Clip whose avatar failed and waited 72 h for the owner.
    # The full sentence is the draft's `failure_detail`; the video is made again from the
    # editor, never «Crearla otra vez» (`avatar_clip_from_editor`).
    "avatar_block_failed": (
        "Tu video no se armó porque uno de tus avatares no se pudo crear y no elegiste qué "
        "hacer en 3 días. No se cobró nada de los avatares.",
        "Crear el video de nuevo",
        "/create",
    ),
    # m-25188613: a «Sigue a la anterior» part after an own video it cannot continue
    "extend_own_video_short": ("El tramo que usas dura menos de 2 segundos", "", ""),
    "extend_own_video_past_end": ("El video que subiste termina antes del tramo", "", ""),
    # m-25128784 (ADR 50 §12, R7): the saved character needs a new drawing. No route to
    # «tus personajes» yet (lane B): until it exists the action makes the video again
    "character_needs_redraw": (
        "Tu personaje necesita un dibujo nuevo",
        "Elige un dibujo nuevo y crea tu video otra vez",
        "/create",
    ),
}


#: m-25419940 (approved words): a paid video that could not be brought, recovered by
#: itself — on «Crear», on the piece and its cards — and the same one given up for good,
#: said only when the creation is on record as given back.
PREVIEW_RECOVERING_CREATE_TEXT = (
    "Tu video sigue en camino. No tienes que hacer nada: cuando esté listo, aparecerá en "
    "Por aprobar."
)
PREVIEW_RECOVERING_TEXT = "Este video sigue en camino. No tienes que hacer nada."
PREVIEW_LOST_TEXT = (
    "No pudimos recuperar tu video y te devolvimos la creación. Créalo otra vez cuando quieras."
)

#: UX review 2026-11-03 #4: a refusal whose fix is in «Tu marca» (a brand image saved
#: under two categories — `qualify_api.creative.brand_references`) carries the way there.
BRAND_FIX_LABEL = "Ir a Tu marca"

#: Names of the review that the notices of «Crear» point to: the button that asks for
#: another version, and the list where a publication waits.
REGENERATE_LABEL = "Pedir otra versión"
TO_APPROVE_TITLE = "Por aprobar"
BRAND_FIX_ROUTE = "/brand/kit"
#: The words such a refusal tells the owner — the backend gives no typed reason for it
#: yet (it arrives as `invalid_parameters` with this detail, or as the form's error).
_BRAND_FIX_MARKER = "Arréglalo en Tu marca"


def needs_brand_fix(text: str) -> bool:
    """Whether a refusal sends the owner to «Tu marca» to fix it."""
    return _BRAND_FIX_MARKER in (text or "")


#: The words of a failure the owner cannot fix (`media.UNAVAILABLE_TEXT`,
#: `CLIP_NO_PUBLIC_URL`, `AVATAR_NO_PUBLIC_URL`; pinned to them by a test).
_OUR_SIDE_MARKER = "por un problema de nuestro lado. Escríbenos"

#: The words of `local.LOCAL_SOURCE_FAILED_TEXT` / `LOCAL_PART_FAILED_TEXT` (pinned to
#: them by a test). The local video's price guard stored them as `budget_exceeded` before
#: m-25419930: no monthly limit stopped that video.
_LOCAL_FAILED_MARKER = "con las fotos y videos que elegiste. Prueba con otras"


def _limit_note(given_back: GivenBack | None) -> str:
    """m-25419930: what follows the `budget_exceeded` label: only what the ledger shows
    came back; None adds nothing."""
    if given_back is None:
        return ""
    creations, previews = given_back.creations, given_back.previews
    if creations and previews:
        seen = "tu vista previa" if previews == 1 else "vistas previas"
        return f" Te devolvimos tus creaciones y {seen}."
    if creations:
        return " Te devolvimos tus creaciones."
    if previews:
        seen = "tu vista previa" if previews == 1 else "tus vistas previas"
        return f" Te devolvimos {seen}."
    return " No te descontamos creaciones."


def failure_vm(
    reason: str | None,
    detail: str = "",
    *,
    given_back: GivenBack | None = None,
    preview_refunded: bool = False,
) -> FailureVM | None:
    """Translate a typed failure reason; None in, None out. An unknown reason (a newer
    backend) reads as `provider_error` (the code goes to the log, never to the screen)
    rather than hiding that the draft failed. A `detail` whose fix is in «Tu marca» gets
    that way as its action (`needs_brand_fix`), and one the owner cannot fix offers no
    action: the detail already asks her to write to us. `given_back` is the ledger's
    answer for a piece the monthly limit stopped. `preview_refunded`: its paid video never
    came and its creation is on record as given back (`PREVIEW_LOST_TEXT`)."""
    if not reason:
        return None
    if reason == "budget_exceeded" and _LOCAL_FAILED_MARKER in detail:
        reason = "provider_error"
    if reason not in FAILURE_INFO:
        logger.warning("unknown failure reason: %s", reason)
    label, action, route = FAILURE_INFO.get(reason, FAILURE_INFO["provider_error"])
    if reason == "budget_exceeded":
        label += _limit_note(given_back)
    if preview_refunded:
        label = PREVIEW_LOST_TEXT
    if needs_brand_fix(detail):
        action, route = BRAND_FIX_LABEL, BRAND_FIX_ROUTE
    elif _OUR_SIDE_MARKER in detail:
        action, route = "", ""
    return FailureVM(reason=reason, label=label, action_label=action, action_route=route)


# ---------------------------------------------------------------------------
# Readiness (design §6.1: never a disabled button without a link to the fix)


@dataclass(frozen=True)
class GapVM:
    """One missing piece of the brand substrate, linked to the screen that fixes it."""

    key: str
    label: str
    fix_route: str
    fix_label: str


#: Readiness gap name -> Spanish label. Every gap is fixed in the kit inside the
#: session (/brand/kit, m-24842979). Order of appearance is the backend's (highest
#: impact first).
GAP_LABELS: dict[str, tuple[str, str]] = {
    "positioning": ("¿Qué te hace distinto?", "/brand/kit"),
    "audience": ("¿Quién te compra?", "/brand/kit"),
    "tone_axes": ("Cómo suena tu marca", "/brand/kit"),
    "do_examples": ("Ejemplos de cómo sí hablas", "/brand/kit"),
    "dont_examples": ("Ejemplos de cómo no hablas", "/brand/kit"),
    "cta_patterns": ("Cómo invitas a comprar", "/brand/kit"),
    "palette_rgb": ("Colores", "/brand/kit"),
    "logo_asset_key": ("Logo", "/brand/kit"),
    "active_voice_profile": ("Tu voz", "/brand/kit"),
}

_FIX_LABELS: dict[str, str] = {
    "/brand/kit": "Completar mi marca",
}


def gap_vm(key: str) -> GapVM:
    label, route = GAP_LABELS.get(key, (key, "/brand/kit"))
    return GapVM(key=key, label=label, fix_route=route, fix_label=_FIX_LABELS[route])


@dataclass(frozen=True)
class ReadinessVM:
    """Display projection of the server-computed `BrandReadiness`. The verdicts
    (`can_distill`/`can_generate`) arrive computed — the UI never re-derives them."""

    has_kit: bool
    completeness_pct: int  # 0..100, for the meter
    has_active_voice: bool
    can_distill: bool
    can_generate: bool
    gaps: tuple[GapVM, ...] = ()


def build_readiness_vm(
    *,
    has_kit: bool,
    kit_completeness: float,
    has_active_voice: bool,
    can_distill: bool,
    can_generate: bool,
    missing: Sequence[str],
) -> ReadinessVM:
    return ReadinessVM(
        has_kit=has_kit,
        completeness_pct=int(round(kit_completeness * 100)),
        has_active_voice=has_active_voice,
        can_distill=can_distill,
        can_generate=can_generate,
        gaps=tuple(gap_vm(key) for key in missing),
    )


# ---------------------------------------------------------------------------
# Voice profile (HITL #0, design §6.3: every field next to its evidence)

#: ToneAxes field -> (left label, right label). Sliders show words, numbers underneath.
TONE_AXIS_LABELS: dict[str, tuple[str, str]] = {
    "formal_casual": ("formal", "coloquial"),
    "sober_enthusiastic": ("sobrio", "entusiasta"),
    "technical_plain": ("técnico", "llano"),
    "brief_elaborate": ("breve", "elaborado"),
}

_SOURCE_KIND_LABELS: dict[str, str] = {
    "manual_kit": "tu marca",
    "owned_media": "tus publicaciones",
    "public_web": "sitio web",
}


@dataclass(frozen=True)
class ToneRowVM:
    axis: str
    label: str  # "formal ↔ coloquial"
    value: int  # distilled
    kit_value: int  # what the kit declares (same as value in S1)
    differs: bool


@dataclass(frozen=True)
class SourceVM:
    kind_label: str
    ref: str
    excerpt: str


@dataclass(frozen=True)
class VoiceProposalVM:
    version: int
    status: str  # VoiceProfileStatus value
    status_label: str
    tone_rows: tuple[ToneRowVM, ...]
    lexicon: tuple[str, ...]
    avoid_lexicon: tuple[str, ...]
    signature_moves: tuple[str, ...]
    sources: tuple[SourceVM, ...]
    can_approve: bool  # only a PROPOSED profile can be approved


_VOICE_STATUS_LABELS = {
    "proposed": "Propuesto",
    "active": "Activo",
    "superseded": "Reemplazado",
}


def build_voice_proposal_vm(
    *,
    version: int,
    status: str,
    tone_axes: Mapping[str, int],
    kit_tone_axes: Mapping[str, int] | None,
    lexicon: Sequence[str],
    avoid_lexicon: Sequence[str],
    signature_moves: Sequence[str],
    sources: Sequence[Mapping[str, str]],
) -> VoiceProposalVM:
    """Project one voice profile row for the HITL #0 screen. `kit_tone_axes` is the
    comparison column ("del kit"); when absent the distilled value doubles for it and
    nothing is flagged as differing."""
    rows: list[ToneRowVM] = []
    for axis, (left, right) in TONE_AXIS_LABELS.items():
        value = int(tone_axes.get(axis, 0))
        kit_value = int(kit_tone_axes.get(axis, value)) if kit_tone_axes else value
        rows.append(
            ToneRowVM(
                axis=axis,
                label=f"{left} ↔ {right}",
                value=value,
                kit_value=kit_value,
                differs=value != kit_value,
            )
        )
    return VoiceProposalVM(
        version=version,
        status=status,
        status_label=_VOICE_STATUS_LABELS.get(status, status),
        tone_rows=tuple(rows),
        lexicon=tuple(lexicon),
        avoid_lexicon=tuple(avoid_lexicon),
        signature_moves=tuple(signature_moves),
        sources=tuple(
            SourceVM(
                kind_label=_SOURCE_KIND_LABELS.get(str(s.get("kind", "")), str(s.get("kind", ""))),
                ref=str(s.get("ref", "")),
                excerpt=str(s.get("excerpt", "")),
            )
            for s in sources
        ),
        can_approve=status == "proposed",
    )


# ---------------------------------------------------------------------------
# Brand kit form (display shape for the /brand editor — parsing back happens in the
# provider, next to the service that persists it)


@dataclass(frozen=True)
class KitFormVM:
    """The stored kit flattened into editable form values (multiline fields join with
    newlines, the palette with commas)."""

    positioning: str = ""
    audience: str = ""
    regional_variant: str = "es-CO"
    tone_formal_casual: int = 50
    tone_sober_enthusiastic: int = 50
    tone_technical_plain: int = 50
    tone_brief_elaborate: int = 50
    do_examples: str = ""
    dont_examples: str = ""
    banned_words: str = ""
    forbidden_claims: str = ""
    cta_patterns: str = ""
    palette_rgb: str = ""
    #: The brand's type faces by family name (§ 2026-10-05): headlines and body copy.
    font_heading: str = ""
    font_body: str = ""
    has_logo: bool = False
    has_template: bool = False
    ads_destination_url: str = ""
    #: «Lo que ofrece tu negocio» (`BrandKit.business_perks`), one per line.
    business_perks: str = ""


# ---------------------------------------------------------------------------
# Who a piece talks to (0166 / m-25026509): the idea cards' tag and the clip's
# «¿A quién le habla este video?», in the owner's words — never the marketing term.

#: The angle's (or the clip's) `AwarenessLevel` as the owner reads it.
AUDIENCE_LABELS: dict[AwarenessLevel, str] = {
    AwarenessLevel.UNAWARE: "Para quien aún no piensa en ti",
    AwarenessLevel.PROBLEM_AWARE: "Para quien ya busca algo así",
    AwarenessLevel.SOLUTION_AWARE: "Para quien está comparando opciones",
    AwarenessLevel.PRODUCT_AWARE: "Para quien te conoce pero no se decide",
    AwarenessLevel.MOST_AWARE: "Para quien está listo para comprar",
}
AUDIENCE_QUESTION = "¿A quién le habla este video?"
AUDIENCE_HINT = "Así el video le habla a ese cliente. Si no sabes, déjalo en «Sin preferencia»."
AUDIENCE_NONE_LABEL = "Sin preferencia"
#: The select's value for «Sin preferencia» (a Radix select item cannot be ""); the
#: state keeps "" for it.
AUDIENCE_NONE = "none"
#: Step 5's row label (shown only when the owner chose someone).
AUDIENCE_SUMMARY_LABEL = "A quién le habla"
#: Said instead of the catalog's «Precio» row when the video is for someone who does not
#: know the business yet: the brief carries no price then (`ContentBrief`).
AUDIENCE_NO_PRICE = (
    "Este video no dirá el precio porque es para quien aún no piensa en ti. Elige otra "
    "opción si quieres mostrarlo."
)
#: Step 5's «Datos clave» when that answer hid the catalog's price and nothing else is
#: there — never «Ninguno», which reads as if the price was lost.
AUDIENCE_SUMMARY_NO_PRICE = "Sin precio: el video es para quien aún no piensa en ti"
#: The closed line in «Qué decir» once the parts card asked it: «A quién le habla: …».
AUDIENCE_CHANGE_LABEL = "Cambiar"


def audience_label(level: AwarenessLevel | None) -> str:
    """The tag for a level; "" (no tag) when there is none."""
    return AUDIENCE_LABELS.get(level, "") if level is not None else ""


def audience_options() -> tuple[tuple[str, str], ...]:
    """«¿A quién le habla este video?»'s choices as (select value, label): «Sin
    preferencia» first, then the five readers in funnel order."""
    return ((AUDIENCE_NONE, AUDIENCE_NONE_LABEL),) + tuple(
        (level.value, label) for level, label in AUDIENCE_LABELS.items()
    )


def audience_value(raw: object) -> str:
    """What the state keeps: a level's value, or "" for «Sin preferencia» (and for
    anything that is not a level)."""
    text = str(raw or "").strip()
    return text if text in {level.value for level in AwarenessLevel} else ""


def audience_hides_price(value: str) -> bool:
    """«Para quien aún no piensa en ti»: the video does not mention the price."""
    return value == AwarenessLevel.UNAWARE.value


def perks_count_label(count: int) -> str:
    """How many perks the owner wrote against what the kit keeps: «3 de 12»."""
    return f"{count} de {BUSINESS_PERKS_MAX}"


def perks_for_save(text: str) -> tuple[str, ...]:
    """The editor's newline-joined perks as the kit stores them
    (`normalize_business_perks`): what the owner sees is what is saved, since the editor
    already holds each one to the kit's limits."""
    return normalize_business_perks(text)


# ---------------------------------------------------------------------------
# The image accordion (design §6.4 / D11: the ORDER is the recommendation)


@dataclass(frozen=True)
class RouteOptionVM:
    """One submodule of the image accordion. Blocked routes stay VISIBLE and disabled
    with their reason — hiding them invites the question, a reason answers it."""

    key: str  # ImageRoute value
    rank: int  # ImageRoute.rank — the accordion order
    title: str
    description: str
    cost_label: str
    badge: str  # "RECOMENDADO" | "requiere etiqueta" | "NO RECOMENDADA" | ""
    badge_tone: str
    enabled: bool
    disabled_reason: str  # "" when enabled
    warning: str  # the ⚠ §6.4 text; only GENERATE carries it
    requires_disclosure: bool
    needs_upload: bool  # route operates on a photo the operator supplies


#: The §6.4 warning, verbatim in spirit: shown BEFORE choosing, not after generating.
GENERATE_WARNING = (
    "⚠ La imagen no será tu producto. En comida y bebida esto destruye confianza "
    "y Meta obliga a etiquetarlo. Úsalo solo para publicaciones SIN producto "
    "(horarios, promos, fondos)."
)

_ONE_CREATION = "Usa 1 creación"

_ROUTE_COPY: dict[ImageRoute, tuple[str, str, str]] = {
    # route -> (title, description, what it uses of the month). CREAR-5 decision 8: never
    # money — every image route is one image, 1 creation (`pesos-creaciones-v2`).
    ImageRoute.TEMPLATE_ONLY: (
        "Solo tu plantilla",
        "Tarjeta de marca sin fotografía: horarios, menú, promos de texto. Sin IA.",
        _ONE_CREATION,
    ),
    ImageRoute.FROM_UPLOAD: (
        "Tu foto, con tu marca",
        "Sube la foto y la ponemos en tu marco. Sin retoque de IA.",
        _ONE_CREATION,
    ),
    ImageRoute.RESTYLE_ENHANCE: (
        "Tu foto, mejorada",
        "Corregimos luz y color sobre TU foto real. No requiere etiqueta de IA en anuncios.",
        _ONE_CREATION,
    ),
    ImageRoute.RESTYLE_SCENE: (
        "Tu producto, en otro fondo",
        "Lleva tu producto real a un contexto nuevo. Meta obliga a marcarlo como IA en anuncios.",
        _ONE_CREATION,
    ),
    ImageRoute.GENERATE: (
        "Generar desde cero",
        "La imagen se inventa por completo a partir de lo que pidas.",
        _ONE_CREATION,
    ),
}

_NOT_DEFENSIBLE_FOR_TYPE = (
    "Esta publicación muestra algo que el cliente va a recibir: inventar su imagen no es "
    "defendible."
)


def build_route_options(
    *, policy: ImagePolicy, content_type: ContentType
) -> tuple[RouteOptionVM, ...]:
    """The accordion, in `ImageRoute.rank` order — GENERATE is last by construction.

    A route is disabled when the brand's `ImagePolicy` blocks it (reason from
    `ImagePolicy.reason_for`) or, for GENERATE, when the content type depicts a
    sellable item (`ContentType.allows_generate`). The recommended badge follows
    `ContentType.default_image_route`; the disclosure badges are compliance facts from
    the enum, shown BEFORE choosing.
    """
    default_route = content_type.default_image_route
    options: list[RouteOptionVM] = []
    for route in sorted(ImageRoute, key=lambda r: r.rank):
        title, description, cost = _ROUTE_COPY[route]
        enabled = policy.allows(route)
        disabled_reason = "" if enabled else policy.reason_for(route)
        if route is ImageRoute.GENERATE and enabled and not content_type.allows_generate:
            enabled = False
            disabled_reason = _NOT_DEFENSIBLE_FOR_TYPE
        if route is ImageRoute.GENERATE:
            badge, badge_tone = "NO RECOMENDADA", "tomato"
        elif route is default_route:
            badge, badge_tone = "RECOMENDADO", "grass"
        elif route.requires_ai_disclosure:
            badge, badge_tone = "requiere etiqueta", "amber"
        else:
            badge, badge_tone = "", "gray"
        options.append(
            RouteOptionVM(
                key=route.value,
                rank=route.rank,
                title=title,
                description=description,
                cost_label=cost,
                badge=badge,
                badge_tone=badge_tone,
                enabled=enabled,
                disabled_reason=disabled_reason,
                warning=GENERATE_WARNING if route is ImageRoute.GENERATE else "",
                requires_disclosure=route.requires_ai_disclosure,
                needs_upload=route.needs_source_media,
            )
        )
    return tuple(options)


# ---------------------------------------------------------------------------
# Cost line (design §6.5: the cost is shown ALWAYS — hiding it produces the
# regeneration loop)


#: What «las reglas de tu marca» are, on the pill's hover: the layer-1 checks of
#: `qualify_creative.brand.fidelity` in the operator's words.
HARD_RULES_HINT = (
    "Lo que tu marca no permite: palabras prohibidas, promesas que no se pueden "
    "hacer, largo del texto, emojis y etiquetas fuera de tu política."
)
#: Why a piece carries the AI mark, on its pill's hover.
AI_LABEL_HINT = (
    "La imagen se generó con IA. Instagram y TikTok piden avisarlo al publicar; el "
    "aviso va con la publicación, no hay que colocarlo a mano."
)
#: m-24820837: what the source-reel glyph says on its hover: why the video names a reel.
SOURCE_REEL_HINT = (
    "Este video se hizo siguiendo la estructura de ese reel. El origen queda guardado "
    "aunque el reel original ya no aparezca en Descubrir."
)


def format_cost_label(
    total_usd: Decimal | None, voice_version: int | None, model_ids: Sequence[str]
) -> str:
    """ "$0.04 · Perfil v1 · claude-opus-5-6" — or "Gratis" when nothing was spent.

    Cents when representable; four decimals when the spend is real but under a cent
    (rounding $0.004 to $0.00 would claim it was free).
    """
    if total_usd is None or total_usd == 0:
        cost = "Gratis"
    else:
        cents = total_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cost = f"${cents}" if cents != 0 else f"${total_usd.quantize(Decimal('0.0001'))}"
    parts = [cost]
    if voice_version is not None:
        parts.append(f"Perfil v{voice_version}")
    if model_ids:
        parts.append(" + ".join(dict.fromkeys(model_ids)))
    return " · ".join(parts)


# ---------------------------------------------------------------------------
# Variants and drafts (HITL #2)


@dataclass(frozen=True)
class CopyVariantVM:
    """One copy variant, edited copy already merged over the model's when present."""

    variant_id: str
    ordinal: int
    label: str  # "Texto 1"
    hook: str
    caption: str
    hashtags_text: str  # "#a #b" — display form
    cta: str
    ads_primary_text: str
    ads_headline: str
    ads_description: str
    has_ads: bool
    passed: bool  # layer-1 verdict of the SHOWN copy
    failure_labels: tuple[str, ...]  # hard failures, "regla: detalle"
    was_edited: bool
    rendered_caption: str  # the paste-ready organic string
    #: The libreto (video kinds): the spoken text, and a real creator's shot list as
    #: display lines ("1 · 5 s — visual: line").
    script: str = ""
    shots: tuple[str, ...] = ()
    #: What "Copiar guion" puts on the clipboard: the script, then its shots
    #: (§ request 2026-10-06 — the creator records from both).
    script_clipboard: str = ""
    #: A creator's script shows the post it goes out with (§ request 2026-10-08): its
    #: caption and CTA — not the hook, already the script's first line.
    description: str = ""
    ads_cta_type: str = "LEARN_MORE"
    ads_cta_label: str = "Más información"
    ads_destination_url: str = ""


def _shot_lines(payload: CopyPayload) -> tuple[str, ...]:
    return tuple(
        f"{n} · {shot.seconds} s — {shot.visual}" + (f": «{shot.line}»" if shot.line else "")
        for n, shot in enumerate(payload.shots, 1)
    )


def script_clipboard(script: str, shots: tuple[str, ...]) -> str:
    """The script and, under a "Tomas:" line, one shot per line — plain text that pastes
    the same into a notes app, a doc or a chat."""
    if not shots:
        return script
    return "\n".join((script.rstrip(), "", "Tomas:", *shots))


# The brand rules (layer 1, `qualify_creative.brand.fidelity`) report in English with the
# rule id first — right for logs, unreadable for the operator ("caption_length: caption is
# 19 characters, below the brand minimum of 80"). Each known shape is said in Spanish,
# with what to do; an unknown one still shows, prefixed, rather than disappearing.
_FAILURE_PATTERNS: tuple[tuple[str, re.Pattern[str], Callable[[re.Match[str]], str]], ...] = (
    (
        "caption_length",
        re.compile(r"caption is (\d+) characters, below the brand minimum of (\d+)"),
        lambda m: (
            f"El texto de la publicación tiene {m[1]} caracteres y tu marca pide al menos "
            f"{m[2]}: "
            f"agrega {int(m[2]) - int(m[1])} más."
        ),
    ),
    (
        "caption_length",
        re.compile(r"caption is (\d+) characters, above the brand maximum of (\d+)"),
        lambda m: (
            f"El texto de la publicación tiene {m[1]} caracteres y tu marca permite como "
            f"máximo {m[2]}: "
            f"quita {int(m[1]) - int(m[2])}."
        ),
    ),
    (
        "banned_word",
        re.compile(r"banned word '(.+)' appears in the copy"),
        lambda m: f"El texto usa «{m[1]}», una palabra que tu marca tiene prohibida.",
    ),
    (
        "forbidden_claim",
        re.compile(r"forbidden claim '(.+)' appears in the copy"),
        lambda m: f"El texto dice «{m[1]}», una afirmación que tu marca no permite.",
    ),
    (
        "emoji_policy",
        re.compile(r"emoji policy is 'none' but the copy contains (\d+) emoji"),
        lambda m: f"Tu marca no usa emojis y el texto tiene {m[1]}.",
    ),
    (
        "emoji_policy",
        re.compile(r"at most (\d+)\) but the copy contains (\d+) emoji"),
        lambda m: f"Tu marca usa como máximo {m[1]} emojis y el texto tiene {m[2]}.",
    ),
    (
        "hashtag_policy",
        re.compile(r"(\d+) hashtags, below the brand minimum of (\d+)"),
        lambda m: f"Hay {m[1]} etiquetas y tu marca pide al menos {m[2]}.",
    ),
    (
        "hashtag_policy",
        re.compile(r"(\d+) hashtags, above the brand maximum of (\d+)"),
        lambda m: f"Hay {m[1]} etiquetas y tu marca permite como máximo {m[2]}.",
    ),
    (
        "hashtag_policy",
        re.compile(r"hashtag '#(.+)' is on the brand's never list"),
        lambda m: f"La etiqueta #{m[1]} está entre las que tu marca nunca usa.",
    ),
    (
        "hashtag_policy",
        re.compile(r"required hashtag '#(.+)' is missing from the copy"),
        lambda m: f"Falta la etiqueta #{m[1]}, que tu marca usa siempre.",
    ),
)


#: «Crear las que faltan» — the label agrees with the number (UX review 2026-11-03).
FINISH_GALLERY_ONE = "Crear la que falta"
FINISH_GALLERY_MANY = "Crear las que faltan"


def finish_gallery_cost_note(weight: int, previews: int = 0) -> str:
    """What «Crear las que faltan» costs, as `ContentService.finish_gallery` charges it
    (founder's rule, 2026-11-04): the same as the original gallery, which its failure
    gave back, and given back again if it fails again. `weight` (creations) and
    `previews` (one vista previa per animated slide) come from the same quote the
    backend charges (`regeneration_creations`). Nothing to say (both 0: an unlimited
    plan, the quota off, a price the table does not know) → ""."""
    parts: list[str] = []
    if weight > 0:
        parts.append("1 creación" if weight == 1 else f"{weight} creaciones")
    if previews > 0:
        parts.append("1 vista previa" if previews == 1 else f"{previews} vistas previas")
    if not parts:
        return ""
    if parts == ["1 creación"] or parts == ["1 vista previa"]:
        return (
            f"Usa {parts[0]}, la misma que te devolvimos cuando falló. "
            "Si vuelve a fallar, te la devolvemos."
        )
    return (
        f"Usa {' y '.join(parts)}, las mismas que te devolvimos cuando falló. "
        "Si vuelve a fallar, te las devolvemos."
    )


def gallery_missing_slides(gallery_slides: int, kept_slides: int) -> int:
    """How many slides a failed gallery still lacks: `DraftDetail.gallery_slides -
    kept_slides` — 0 when the backend does not say (the label stays plural)."""
    if gallery_slides <= 0 or kept_slides <= 0:
        return 0
    return max(gallery_slides - kept_slides, 0)


def finish_gallery_label(missing: int) -> str:
    return FINISH_GALLERY_ONE if missing == 1 else FINISH_GALLERY_MANY


def failure_label(rule: str, detail: str) -> str:
    """One brand-rule failure in the operator's words (Spanish, with what to do)."""
    for known_rule, pattern, render in _FAILURE_PATTERNS:
        if rule == known_rule:
            match = pattern.search(detail)
            if match:
                return render(match)
    if rule == "route_blocked":
        return detail  # the brand's own policy reason, already written for people
    return f"Regla de marca ({rule}): {detail}"


def build_variant_vm(
    *,
    variant_id: str,
    ordinal: int,
    copy: Mapping[str, object],
    edited_copy: Mapping[str, object] | None,
    fidelity: Mapping[str, object] | None,
) -> CopyVariantVM:
    """Project one variant. The shown copy is `edited_copy` when the human touched it
    (the service only stores edits that PASSED layer 1, so an edited variant shows as
    passing); otherwise the model's copy with its stored fidelity verdict."""
    shown = edited_copy if edited_copy is not None else copy
    payload = CopyPayload.model_validate(shown)
    if edited_copy is not None:
        passed = True
        failures: tuple[str, ...] = ()
    else:
        verdict = fidelity or {}
        passed = bool(verdict.get("passed", True))
        failures = tuple(
            failure_label(str(f.get("rule", "")), str(f.get("detail", "")))
            for f in verdict.get("hard_failures", ())
            if isinstance(f, Mapping)
        )
    shots = _shot_lines(payload)
    return CopyVariantVM(
        variant_id=variant_id,
        ordinal=ordinal,
        label=f"Texto {ordinal + 1}",
        hook=payload.hook,
        caption=payload.caption,
        hashtags_text=" ".join(f"#{tag.lstrip('#')}" for tag in payload.hashtags),
        cta=payload.cta,
        ads_primary_text=payload.ads_primary_text or "",
        ads_headline=payload.ads_headline or "",
        ads_description=payload.ads_description or "",
        has_ads=payload.ads_headline is not None or payload.ads_primary_text is not None,
        passed=passed,
        failure_labels=failures,
        was_edited=edited_copy is not None,
        rendered_caption=payload.rendered_caption(),
        script=payload.script,
        shots=shots,
        script_clipboard=script_clipboard(payload.script, shots),
        description="\n\n".join(block for block in (payload.caption, payload.cta) if block),
        ads_cta_type=(payload.ads_cta_type or AdCTA.LEARN_MORE).value,
        ads_cta_label=AD_CTA_LABELS[payload.ads_cta_type or AdCTA.LEARN_MORE],
        ads_destination_url=payload.ads_destination_url or "",
    )


@dataclass(frozen=True)
class DraftSummaryVM:
    draft_id: str
    topic: str
    status: str
    status_label: str
    status_tone: str
    created_label: str  # PRE-FORMATTED server-side, never a raw datetime var
    failure_label: str  # "" unless FAILED


def build_draft_summary_vm(
    *,
    draft_id: str,
    topic: str,
    status: str,
    created_label: str,
    failure_reason: str | None,
    failure_detail: str = "",
    given_back: GivenBack | None = None,
    preview_refunded: bool = False,
) -> DraftSummaryVM:
    failure = failure_vm(
        failure_reason, failure_detail, given_back=given_back, preview_refunded=preview_refunded
    )
    return DraftSummaryVM(
        draft_id=draft_id,
        topic=topic,
        status=status,
        status_label="Cancelado" if failure_reason == "cancelled" else status_label(status),
        status_tone="gray" if failure_reason == "cancelled" else status_tone(status),
        created_label=created_label,
        failure_label=failure.label if failure is not None else "",
    )


@dataclass(frozen=True)
class MediaVM:
    """One generated media item. Since 2026-10-06 a generated file lives in R2 only, so
    the page shows it through `url` (`/r2media/<token>`); `key` resolves with
    `rx.get_upload_url` only for a piece generated before that, still on disk."""

    key: str
    media_type: str  # "image" | "video"
    position: int
    label: str  # "Imagen", "Diapositiva 2 de 4", "Video"
    poster_key: str = ""
    #: One slide of a carousel — images and videos alike (§ 2026-10-09): what makes the
    #: piece show as a carousel instead of its files one under the other.
    is_slide: bool = False
    #: Backend path for media that lives only in R2 (`r2_media.issue_view_path`); "" →
    #: the page resolves `key` in the local upload store as before.
    url: str = ""
    #: The same for the video's poster frame (`poster_key`).
    poster_url: str = ""
    #: The shape an image really has, "" when it is unknown or the label already says it.
    format_label: str = ""


#: Output ports of a template run (CONTRACT §1) → what the planner calls them. The
#: planner's vocabulary is its own ticket's; the review screen says it in the owner's
#: words (`REVIEW_PORT_LABELS`, m-24842979).
PORT_LABELS: dict[str, str] = {
    "reel": "Reel 9:16",
    "feed": "Feed 4:5",
    "story": "Historia 9:16",
}
REVIEW_PORT_LABELS: dict[str, str] = {
    "reel": "Reel (video corto) 9:16",
    "feed": "Publicación 4:5",
    "story": "Historia 9:16",
}


#: Width / height of each shape an image is made in, and its name.
_IMAGE_SHAPES = (
    (4 / 5, "Publicación 4:5"),
    (1.0, "Publicación cuadrada 1:1"),
    (9 / 16, "Historia 9:16"),
)


def image_format_label(width: int | None, height: int | None) -> str:
    """The name of an image's shape, by its own size; "" for any other shape."""
    if not width or not height:
        return ""
    shape = width / height
    return next((name for ratio, name in _IMAGE_SHAPES if abs(shape / ratio - 1) < 0.02), "")


def build_media_vms(
    items: Sequence[tuple[str, str, int, Mapping[str, object] | None]],
    *,
    formats: Mapping[int, str] | None = None,
) -> tuple[MediaVM, ...]:
    """(key, media_type, position, params) rows → display items, in order. A carousel
    kind's slides (`params.slide`, § 2026-10-09) are numbered whatever their type; an ad
    image's carousel is its images."""
    ordered = sorted(items, key=lambda item: item[2])
    images = [item for item in ordered if item[1] == "image"]
    out: list[MediaVM] = []
    for key, media_type, position, params in ordered:
        port = str((params or {}).get("port") or "")
        poster = str((params or {}).get("thumbnail_key") or "")
        if (params or {}).get("slide") is not None:
            label = f"Diapositiva {position + 1} de {len(ordered)}"
            out.append(MediaVM(key, media_type, position, label, poster, is_slide=True))
        elif port:
            # A template run's outputs are named by their port (one run → Reel + feed +
            # story), not numbered as slides.
            out.append(
                MediaVM(key, media_type, position, REVIEW_PORT_LABELS.get(port, port.title()))
            )
        elif media_type == "video":
            out.append(MediaVM(key, media_type, position, "Video", poster))
        elif len(images) > 1:
            label = f"Diapositiva {position + 1} de {len(images)}"
            out.append(MediaVM(key, media_type, position, label, is_slide=True))
        else:
            out.append(MediaVM(key, media_type, position, "Imagen"))
    if not formats:
        return tuple(out)
    return tuple(
        item
        if item.media_type == "video" or formats.get(item.position, "") == item.label
        else replace(item, format_label=formats.get(item.position, ""))
        for item in out
    )


#: The generator's content kinds as /create offers them (`ContentKind`), in order.
#: (key, title, blurb, icon)
KIND_OPTIONS: tuple[tuple[str, str, str, str], ...] = (
    (
        "creator_script",
        "Guion para grabar",
        "Te damos lo que hay que decir y cada toma; lo graba alguien de tu equipo o un creador.",
        "clapperboard",
    ),
    (
        "avatar_video",
        "Video con avatar humano",
        "Un presentador generado lee el guion. Fondo y producto opcionales.",
        "user-round",
    ),
    (
        "animated_avatar_video",
        "Video con avatar animado",
        "Un personaje animado, creado por IA o desde tu imagen. Fondo y producto opcionales.",
        "smile",
    ),
    (
        "static_flyer",
        "Imagen publicitaria",
        "Un anuncio con tu producto, tu local o ambos. Una imagen o un carrusel.",
        "image",
    ),
    (
        "template",
        "Con plantilla",
        "Tus fotos reales en una plantilla de tu nicho: reel, publicación e historia de una vez.",
        "layout-template",
    ),
    (
        "carousel",
        "Carrusel",
        "Tres fotos o videos en una sola publicación: escenas generadas, una animada o "
        "publicaciones que ya hiciste.",
        "gallery-horizontal-end",
    ),
    (
        "clip",
        "Clip",
        "Un video generado sin presentador, desde fotogramas o referencias.",
        "film",
    ),
)
#: Kinds a piece can be that «¿Qué creamos?» does not offer (`ContentKind.is_offered`): a
#: video by parts (ADR 44) is reached from a Clip or a reel; an own-media piece is what the
#: owner published from «Publicar» (m-25019217). Both still need their name (pill, download).
#: `ContentKind.OWN_MEDIA` (m-25019217).
OWN_MEDIA_KIND = "own_media"
#: `ReuseType.PROMOCIONAL` — published once, never offered again.
_ONE_SHOT_REUSE = "promocional"
#: m-25019220: what a view-only upload says on its card and next to its picture.
VIEW_ONLY_NOTE = "Solo para ver: no encontramos tu foto original, guardamos la de Instagram."


def is_view_only_upload(kind: str | None, reuse_type: str | None) -> bool:
    """THE definition of a view-only own upload (m-25019220): a past «Publicar»
    publication whose original file was not recovered, so the backfill kept Instagram's
    lower-quality copy and recorded it as one-shot (`promocional`) — it can be seen and
    downloaded, never scheduled again. A recovered one is `recurrente` (reusable)."""
    return kind == OWN_MEDIA_KIND and reuse_type == _ONE_SHOT_REUSE


_UNLISTED_KIND_LABELS: dict[str, str] = {
    "shot_video": "Video por partes",
    "own_media": "Subida por ti",
    # m-25128784: a character's scene lives under its Clip, never offered on its own
    "character_scene": "Escena con personaje",
}
KIND_LABELS: dict[str, str] = {
    **{key: title for key, title, _, _ in KIND_OPTIONS},
    **_UNLISTED_KIND_LABELS,
}
#: «¿Qué quieres crear?» since 2026-10-06 — (key, title, blurb, icon). Carrusel joined on
#: 2026-10-09.
#: Imagen publicitaria left the picker the same day ("quita la variante de imagen
#: publicitaria") and came back on 2026-10-07, generated by Seedream ("crea de nuevo la
#: generación de imágenes publicitarias") — the fourth category.
CATEGORY_OPTIONS: tuple[tuple[str, str, str, str], ...] = (
    (
        "script",
        "Guion para grabar",
        "Te damos lo que hay que decir y cada toma; lo graba alguien de tu equipo o un creador.",
        "clapperboard",
    ),
    # § request 2026-10-14: «Avatar» — a presenter, human or animated, tells it (the
    # key stays "video": the category every avatar kind was filed under)
    (
        "video",
        "Avatar",
        "Un video generado completo, presentado por un avatar humano o un personaje animado.",
        "user-round",
    ),
    # § request 2026-10-14: a generated video with no presenter — from its frames, or
    # from references (images, videos, audio), the catalog's or uploaded
    (
        "clip",
        "Clip",
        "Un video corto sin presentador, a partir de una foto (o de una foto de inicio y "
        "otra de final) o de tus fotos, videos y audios de referencia.",
        "film",
    ),
    # § request 2026-10-09: "poner la opción de carrusel al momento del tipo del post"
    (
        "carousel",
        "Carrusel",
        "Tres fotos o videos en una sola publicación: escenas generadas, un video animado "
        "como máximo o publicaciones que ya hiciste.",
        "gallery-horizontal-end",
    ),
    (
        "image",
        "Imagen",
        "Una escena generada con IA, con tu producto o tu local si subes sus fotos, tu "
        "texto y tu logo. Una imagen o un carrusel.",
        "image",
    ),
    (
        "template",
        "Plantilla",
        "Tus fotos reales en un diseño listo para tu rubro: una imagen para publicación o "
        "historia.",
        "layout-template",
    ),
    # «Ad» (the template's video) left the panel on 2026-10-14
)
#: The categories that make an image, which is what the brand's style draws (m-25042557).
STYLED_CATEGORIES: tuple[str, ...] = ("image", "carousel", "template")
#: Within Avatar, its types — (key, title, blurb, icon): the two avatar kinds.
VIDEO_TYPE_OPTIONS: tuple[tuple[str, str, str, str], ...] = (
    (
        "avatar_video",
        "Avatar humano",
        "Un presentador humano generado con IA lee tu guion a cámara.",
        "user-round",
    ),
    (
        "animated_avatar_video",
        "Avatar animado",
        "Un personaje animado, creado por IA o desde tu imagen, cuenta tu mensaje.",
        "smile",
    ),
)
#: What a video piece is called: the clip types, and «Ad»'s Reel — the template kind
#: that rendered a video (`build_draft_vm` names a draft by it too).
VIDEO_TYPE_LABELS: dict[str, str] = {
    **{key: title for key, title, _, _ in VIDEO_TYPE_OPTIONS},
    "ad_video": "Video publicitario",
}


#: m-24852154: what the owner reads while a piece's video waits in line longer than
#: usual. True since the video is resumed by id and lands in Por aprobar on its own.
WAITING_VENDOR_TEXT = (
    "Tu video está en fila porque hay muchos preparándose. No tienes que esperar aquí: "
    "cuando esté listo, aparecerá en Por aprobar."
)


#: What the owner reads while Claude designs the whole image: longer than the other images.
LONG_DESIGN_TITLE = "Estamos diseñando tu publicación…"
LONG_DESIGN_TEXT = (
    "Tarda unos 3 minutos. Puedes salir de esta pantalla: cuando esté lista, la verás en "
    "«Por aprobar»."
)
#: ...and once it takes longer than that
LATE_DESIGN_TEXT = (
    "Está tardando más de lo normal, pero sigue en preparación. Cuando esté lista, aparecerá "
    "en Por aprobar."
)


@dataclass(frozen=True)
class QueueVM:
    queued: bool = False
    can_cancel: bool = False
    cancelled: bool = False
    note: str = ""
    label: str = ""
    #: A cancelled change left the version the piece had (m-25400724).
    kept_previous: bool = False
    #: What «Cancelar» says, and the line under it, before it is pressed.
    button: str = "Cancelar"
    button_line: str = ""
    #: Whether the words about the piece say «video».
    video: bool = True


#: The kinds whose queue words say «video». Mirrors `_VIDEO_KINDS` of
#: `qualify_api.creative.queue_visibility` (pinned equal by a test).
QUEUE_VIDEO_KINDS: frozenset[str] = frozenset(
    {"clip", "avatar_video", "animated_avatar_video", "shot_video"}
)


#: `CANCEL_NOT_AVAILABLE` for a piece that is not a video (m-25419929).
PIECE_CANCEL_NOT_AVAILABLE = "Tu publicación ya se está preparando. Ya no se puede cancelar."


#: What a cancelled final says on screen (m-25419929). The stored `CANCELLED_TEXT` also
#: claims a creation came back, and a final gives seconds back.
FINAL_CANCELLED_NOTE = "Cancelamos tu video."


def _given_back(previews: int, creations: int) -> str:
    """What really came back, named (m-25406928); "" for nothing."""
    if not (previews or creations):
        return ""
    if previews == 1 and creations == 1:
        said = "la vista previa y la creación"
    elif previews and creations:
        said = (
            f"{previews} {'vista previa' if previews == 1 else 'vistas previas'} y "
            f"{creations} {'creación' if creations == 1 else 'creaciones'}"
        )
    elif previews:
        said = "la vista previa" if previews == 1 else f"{previews} vistas previas"
    else:
        said = "la creación" if creations == 1 else f"{creations} creaciones"
    return said


def _cancelled_note(
    kept_previous: bool,
    refunded_previews: int | None,
    refunded_creations: int,
    video: bool,
    was_approved: bool,
) -> str:
    """What a cancel did, by what it really gave back (m-25400724)."""
    if kept_previous:
        subject = "Tu video" if video else "Tu publicación"
        given = _given_back(refunded_previews or 0, refunded_creations)
        end = f" y te devolvimos {given}" if given else ""
        note = f"Cancelamos el cambio. {subject} sigue como estaba{end}."
        if not was_approved:
            return note
        if video:
            return f"{note} Apruébalo de nuevo para poder programarlo."
        return f"{note} Apruébala de nuevo para poder programarla."
    note = "Cancelamos tu video." if video else "Cancelamos tu publicación."
    # not read from the rows: nothing is said to have come back
    given = _given_back(refunded_previews or 0, refunded_creations)
    return f"{note} Te devolvimos {given}." if given else note


def queue_vm(
    *,
    queued: bool = False,
    can_cancel: bool = False,
    cancelled: bool = False,
    estimated_minutes: int | None = None,
    kept_previous: bool = False,
    refunded_previews: int | None = None,
    refunded_creations: int = 0,
    video: bool = True,
    cancels_change: bool = False,
    first_video: bool = False,
    was_approved: bool = False,
) -> QueueVM:
    note = ""
    if cancelled:
        note = _cancelled_note(
            kept_previous, refunded_previews, refunded_creations, video, was_approved
        )
    elif queued and estimated_minutes is not None and estimated_minutes >= 1:
        end = "1 minuto" if estimated_minutes == 1 else f"unos {estimated_minutes} minutos"
        ready = "Tu video está en fila. Estará listo"
        if not video:
            ready = "Tu publicación está en fila. Estará lista"
        note = f"{ready} en {end}."
    button, button_line = "Cancelar", ""
    if cancels_change:
        subject = "Tu video" if video else "Tu publicación"
        button, button_line = "Cancelar el cambio", f"{subject} vuelve a como estaba."
        if was_approved:
            again = "aprobarlo" if video else "aprobarla"
            button_line = f"{subject} vuelve a como estaba, pero tendrás que {again} de nuevo."
    elif first_video:
        button = "Cancelar este video"
    label = "En fila" if queued and note else ""
    return QueueVM(
        queued, can_cancel, cancelled, note, label, kept_previous, button, button_line, video
    )


@dataclass(frozen=True)
class PieceVersionVM:
    version_id: str
    label: str
    created_label: str
    available: bool
    current: bool


@dataclass(frozen=True)
class ImageTextFieldVM:
    """One text of an image, by the name its design gives it."""

    name: str
    label: str
    value: str
    max_chars: int
    placeholder: str = ""


@dataclass(frozen=True)
class ImageTextSlideVM:
    """m-25017288: one image whose words the owner can change. `layer_id` is what the change
    is made over; `fields` are only the texts its design carries."""

    position: int
    button_label: str
    layer_id: str
    fields: tuple[ImageTextFieldVM, ...] = ()
    #: the fixed line about the printed price, "" = none printed
    price_note: str = ""
    #: the same about the business's address, payment methods and phone
    facts_note: str = ""
    #: the design takes the subtitle or the call phrase, not both
    one_of: bool = False
    #: the warnings it was drawn with, each with the field it was in
    warnings: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class DraftVM:
    """The §6.6 contract, plus the display facts the detail screen renders."""

    draft_id: str
    status: str
    status_label: str
    status_tone: str
    variants: tuple[CopyVariantVM, ...] = ()
    image_url: str | None = None
    fidelity_summary: str = ""
    cost_label: str = ""
    #: The spend alone («$0.06», «Gratis»): what the pill shows. `cost_label` keeps the
    #: profile and models for its hover (request 2026-10-22: an operator does not read
    #: «Perfil v1 · claude-opus-5-6 + seedream-5-0-lite-260128»).
    cost_short: str = ""
    can_approve: bool = False
    # FSM facts for the review buttons: only a GENERATED draft can be rejected; a
    # GENERATED or already-REJECTED one can go back to generation.
    can_reject: bool = False
    can_regenerate: bool = False
    blocking_reason: str | None = None
    failure: FailureVM | None = None
    requires_ai_disclosure: bool = False
    created_label: str = ""
    is_drafting: bool = False
    is_failed: bool = False
    kind: str = "static_flyer"
    kind_label: str = ""
    media: tuple[MediaVM, ...] = ()
    has_video: bool = False
    has_script: bool = False
    #: Why it failed, in the operator's words — never a vendor, model or cost.
    failure_detail: str = ""
    #: m-24852154: still generating because its video waits in line longer than usual;
    #: it lands in Por aprobar on its own (the screen says so, `WAITING_VENDOR_TEXT`).
    waiting_vendor: bool = False
    #: still generating, and its design takes about three minutes (`LONG_DESIGN_TEXT`)
    long_design: bool = False
    #: m-25419940: still generating while its paid video is recovered by itself
    recovering: bool = False
    #: m-25419928: `DraftDetail.final_retry` of the tap this was read by ("" = none).
    final_retry: str = ""
    #: What the composition had to leave out (ticket 24803289: a catalog price that
    #: could not be printed whole), in the operator's words.
    warnings: tuple[str, ...] = ()
    #: m-25192166: the product's warning and then what the owner typed that nothing of the
    #: publication says, each in its own box after the warnings
    notes: tuple[str, ...] = ()
    #: The copy may be edited (the FSM's `edit` edge exists from this status) — never on
    #: an own-media piece (m-25019217).
    can_edit: bool = False
    #: m-25019217: the owner's photo or video published from «Publicar» — never
    #: generated, so nothing that makes, remakes or edits a piece is offered on it.
    is_own_media: bool = False
    #: m-25019220: a view-only upload's line next to its picture (`VIEW_ONLY_NOTE`), "".
    view_only_note: str = ""
    #: «Descargar todo» (m-24828908): the backend path of the piece's `.zip` and its file
    #: name — "" while there is nothing to download (a draft still generating).
    download_path: str = ""
    download_name: str = ""
    #: m-24828907: «Descarga esta pieza: se elimina el …» (tone `warn`) while the piece is
    #: within 15 days of its deletion; "" otherwise.
    retention_notice: str = ""
    #: m-24820842: a failed gallery kept the slides it finished — «Crear las que faltan»
    #: makes only the rest (the failure detail says how many are saved).
    can_finish_gallery: bool = False
    #: …and how many it still lacks (0 = unknown): «Crear la que falta» for one.
    missing_slides: int = 0
    #: The piece's files were deleted after 3 months: the screen says «Contenido
    #: eliminado» instead of the media, and offers no download.
    media_purged: bool = False
    purged_label: str = ""
    #: m-24820837: a replica names the reel it was made from — «Hecha a partir de un reel
    #: de @cuenta en Instagram», linked to the original ("" when the piece is not a
    #: replica, or has no URL to open).
    source_reel_note: str = ""
    source_reel_url: str = ""
    #: m-24820142: the piece's Seedance 2.5 videos as one draft state — "" (no draft
    #: video), `draft`, `rendering`, `final`, `failed` or `expired` — and what the
    #: screen says about it.
    video_draft: VideoDraftVM = field(default_factory=lambda: NO_VIDEO_DRAFT)
    versions: tuple[PieceVersionVM, ...] = ()
    active_version_id: str = ""
    viewed_version_id: str = ""
    viewing_previous_version: bool = False
    can_restore_version: bool = False
    other_version_pending: str = ""
    queue: QueueVM = field(default_factory=QueueVM)
    has_ad_destination: bool = False
    revision: int = 1
    brand_ads_destination_url: str = ""
    #: m-25017288: the images whose words can be changed now, () = none offered.
    image_texts: tuple[ImageTextSlideVM, ...] = ()
    #: m-25017288: the composed images on screen; approving sends it back.
    images_seen: str = ""
    #: m-25112921: a Clip with avatar blocks (its plan, or the one it was just made from),
    #: and one that also carries AI parts still to be made. False with both avatar
    #: switches off (not read).
    clip_avatars: bool = False
    clip_mixed: bool = False
    #: m-25367364: «Mejorar con IA» is offered under this piece's caption (a Clip that may be
    #: edited, with `QUALIFY_CLIP_TEXT_AI` on), with what the owner said the video is about
    #: and its Catálogo product ("" = none known). Not read with the switch off.
    clip_text_ai: bool = False
    clip_about: str = ""
    clip_product_id: str = ""


# -- Seedance 2.5 draft mode (m-24820142) --------------------------------------------------

#: `draft_mode` states (strings, so the view-model never imports the backend; a test
#: that may import both keeps them equal: `test_creative_vm`).
VIDEO_DRAFT = "draft"
VIDEO_RENDERING = "rendering"
VIDEO_FINAL_SCHEDULED = "final_scheduled"
VIDEO_FINAL_READY = "final_ready"
VIDEO_FINAL = "final"
VIDEO_FAILED = "failed"
VIDEO_EXPIRED = "expired"
#: How the server's words for a lost paid final start (`draft_mode.says_lost`).
LOST_WORDS_START = "No pudimos recuperar "
#: `draft_mode.FINAL_RECOVERING_TEXT` (founder's words): on its way, nothing to tap.
FINAL_RECOVERING_TEXT = "Tu video final sigue en camino. No tienes que hacer nada."
APPROVE_VERSION_LABEL = "Aprobar esta versión"


@dataclass(frozen=True)
class VideoDraftVM:
    state: str
    #: «Vista previa» — the badge over the video. Never money (founder decision 8,
    #: m-24851824): the owner counts creations; the dollar cost is the team's.
    badge: str
    #: `signal_pill` tone of the badge.
    tone: str
    #: What happens or happened, in the operator's words.
    note: str
    #: The final failed (or was left half-made), its draft still lives and the piece is
    #: approved — `ContentService.retry_final` orders finals of an approved piece only.
    can_retry: bool = False
    #: A final is being made (this one, or another video of the piece while this
    #: state shows one that failed): the screen polls until none is left.
    rendering: bool = False
    can_review_final: bool = False
    #: «Apruébala antes del jueves 30 de octubre para tener el video final.» — while
    #: the vista previa waits for approval (founder, 2026-10-24); "" otherwise.
    expiry_note: str = ""
    #: When that vista previa expires (Unix seconds; 0 = none) — «Por aprobar» sorted
    #: by expiry when opened from Inicio's «videos vencen pronto».
    expires_at: float = 0.0
    #: An approved Clip with AI children waiting for (or failed at) its final
    #: (`clip_final_video_vm`): `note` is the server's own words, said everywhere. Also any
    #: video no retry can finish (`creative_provider.closed_final_video`).
    clip_final: bool = False
    #: «No salió: parte con IA 2.» under that failure ("" = nothing to name).
    failed_parts: str = ""
    #: That Clip's final can no longer be made (expired, in doubt or cancelled), or an
    #: approved video's was cancelled: nothing to wait for any more.
    final_expired: bool = False
    #: m-25419928: a final on its way that no tap moves: `note` says so, no retry.
    recovering: bool = False
    #: The server's words say this video will never have its final: a paid one was lost
    #: (m-25419928) or the video was closed and its seconds given back (m-25434896).
    no_final: bool = False

    @property
    def expired(self) -> bool:
        """The vista previa can no longer give its video final: «Crearla otra vez»."""
        return self.state == VIDEO_EXPIRED


#: A piece without Seedance 2.5 draft videos.
NO_VIDEO_DRAFT = VideoDraftVM("", "", "neutral", "")

#: `final_poll_step` verdicts: keep polling; the finals landed; a final failed and
#: nothing is left rendering; stop without a word (the piece was regenerated).
FINAL_POLL_CONTINUE = "continue"
FINAL_POLL_DONE = "done"
FINAL_POLL_FAILED = "failed"
FINAL_POLL_STOP = "stop"


class ClipFinal(Protocol):
    """What this module reads of `clip_final.ClipFinalView` (never imported: pure)."""

    state: str
    owner_text: str
    can_retry: bool


def clip_final_video_vm(view: ClipFinal) -> VideoDraftVM | None:
    """An approved Clip's final (`ContentService.clip_final_view`) as the piece's video
    state, in the server's words. None once it is `ready`: the same path as any other
    video («Revisar video»). A final that expired is never `VIDEO_EXPIRED`: «Crearla otra
    vez» belongs to an expired vista previa, not to this."""
    if view.state == "ready":
        return None
    if view.state == "waiting":
        return VideoDraftVM(
            VIDEO_RENDERING,
            FINAL_PREPARING_LABEL,
            "info",
            view.owner_text,
            rendering=True,
            clip_final=True,
            recovering=view.owner_text == FINAL_RECOVERING_TEXT,
        )
    return VideoDraftVM(
        VIDEO_FAILED,
        "Falta el video final",
        "error" if view.can_retry else "warn",
        view.owner_text,
        can_retry=view.can_retry,
        clip_final=True,
        final_expired=view.state == "expired",
        no_final=view.owner_text.startswith(LOST_WORDS_START),
    )


#: The video notice above a piece, and its «Intentar de nuevo»: where the focus goes.
VIDEO_NOTICE_ID = "q-final-video-notice"
VIDEO_RETRY_ID = "q-final-video-retry"


def failed_parts_line(numbers: Sequence[int]) -> str:
    """Which AI parts did not come out, by the number the owner knows them by
    («Parte con IA n»); "" without any."""
    found = [str(n) for n in sorted(set(numbers))]
    if not found:
        return ""
    if len(found) == 1:
        return f"No salió: parte con IA {found[0]}."
    return f"No salieron: partes con IA {', '.join(found[:-1])} y {found[-1]}."


def final_poll_step(video: VideoDraftVM) -> str:
    """What the 1080p final poll does after one refresh of the piece (m-24820142): it
    keeps going while ANY video still renders, reports a failure only once nothing is
    left rendering, and goes quiet when the piece no longer waits for a final (it was
    regenerated: back to a draft, or no draft video at all)."""
    if video.rendering:
        return FINAL_POLL_CONTINUE
    if video.state in {VIDEO_FINAL, VIDEO_FINAL_READY}:
        return FINAL_POLL_DONE
    if video.state in (VIDEO_FAILED, VIDEO_EXPIRED):
        return FINAL_POLL_FAILED
    return FINAL_POLL_STOP


#: m-24842978: what approving a publication with no final to wait for says — it is not
#: out yet — on the publication's own page and in the gallery alike: the way to choose
#: when it goes out when it can go out, or that something is missing first.
APPROVED_TOAST = "Publicación aprobada. Ahora elige cuándo sale."
APPROVED_NOT_READY_TOAST = "Publicación aprobada. Revisa lo que falta antes de elegir cuándo sale."
APPROVED_TOAST_ACTION = "Elegir día y hora"
#: m-24842981 (review 2026-10-24, finding 8): a screen that is not the publication's own
#: page, after approving one whose final is being made or could not be ordered, offers
#: the way there (`/drafts/<id>`) — the toast alone left the owner nowhere to tap (N3).
APPROVED_OPEN_ACTION = "Ver publicación"
#: The default `approved` text of `approval_notice` (kept under its earlier name).
POST_APPROVED_TEXT = APPROVED_TOAST


class ApprovalNotice(NamedTuple):
    """The toast after approving, as `rx.toast` kind and text, and whether to offer
    «Elegir día y hora» with it (`offer_schedule`) or, on a screen that is not the
    publication's own page, «Ver publicación» (`offer_open`: its final is being made or
    could not be ordered, m-24842981)."""

    kind: str
    text: str
    offer_schedule: bool
    offer_open: bool = False


def approval_notice(
    video: VideoDraftVM,
    *,
    ready: bool = True,
    approved: str = APPROVED_TOAST,
    not_ready: str = APPROVED_NOT_READY_TOAST,
    elsewhere: str = "",
) -> ApprovalNotice:
    """The notice after approving a piece (m-24820142, m-24842978), from the piece
    itself — not from whether a final poll had to start, since one may already run for
    it. A 1080p final being made, or one that could not be ordered (the piece offers
    «Reintentar»), comes first: the publication cannot be given a day and time until
    its final exists (the Planificador refuses a draft, `MEDIA_DRAFT_PENDING`), so no
    way to schedule is offered then. Otherwise it is approved but not out yet: `ready`
    (the gallery's `schedule_readiness`) says whether it can be scheduled now
    (`approved`, with «Elegir día y hora») or something is missing first (`not_ready`).
    Every screen that approves uses it — the piece's page, the gallery's quick approval,
    Variaciones. A screen that is not the piece's own page says where to open it
    (`elsewhere`: «Ábrela», «Ábrela en Por aprobar»)."""
    if video.state == VIDEO_FINAL_SCHEDULED:
        from .final_review_vm import FINAL_APPROVED_NOTE, FINAL_KEEP_NOTE

        return ApprovalNotice(
            "info", FINAL_KEEP_NOTE if elsewhere else FINAL_APPROVED_NOTE, ready, bool(elsewhere)
        )
    if video.state == VIDEO_FINAL_READY:
        from .final_review_vm import FINAL_READY_NOTE

        return ApprovalNotice("info", FINAL_READY_NOTE, ready, bool(elsewhere))
    if video.recovering:
        return ApprovalNotice("info", video.note, ready, bool(elsewhere))
    if video.clip_final:
        # in the piece's own tone; elsewhere its label, since the server's words point at
        # what only the piece's page has («aquí», «Intentar de nuevo»)
        kind = {"error": "error", "warn": "warning"}.get(video.tone, "info")
        if elsewhere:
            return ApprovalNotice(kind, video.badge, False, True)
        return ApprovalNotice(kind, video.note, ready)
    if video.rendering:
        return ApprovalNotice(
            "info",
            "Tu video final estará listo en unos minutos. "
            "Te lo mostramos aquí para que lo confirmes.",
            ready,
            bool(elsewhere),
        )
    if video.can_retry:
        return ApprovalNotice("error", FINAL_FAILED_NOTE, ready, bool(elsewhere))
    if ready:
        return ApprovalNotice("success", approved, True)
    return ApprovalNotice("success", not_ready, False)


#: A final being made, in words: the piece's badge and the «Por aprobar» card's state
#: and (disabled) main button say the same (m-24842981, review 2026-10-24 finding 8).
FINAL_PREPARING_LABEL = "Preparando el video final"


#: The final's own note while it is not there yet, in the «Aprobada. Todavía no se
#: publica.» card: why no day and time can be chosen yet.
FINAL_RENDERING_NOTE = (
    "Tu video final estará listo en unos minutos. Te lo mostramos aquí para que lo confirmes."
)
FINAL_FAILED_NOTE = (
    "No pudimos preparar el video final. Inténtalo de nuevo; no se descuentan segundos de tu mes."
)


#: The toast when the final lands while the piece is on screen: it is still not out —
#: choose when it goes out, or first see what is missing (m-24842978).
FINAL_READY_TEXT = "Tu video final está listo. Míralo y confírmalo para que salga."
FINAL_READY_NOT_READY = "Tu video ya está listo. Revisa lo que falta antes de elegir cuándo sale."


def follow_focus_script(element_id: str) -> str:
    """The focus on `element_id`, asked for before the screen may have redrawn it: each
    frame for ~2 s (as `ai_block_vm.focus_description_script`) it goes to the element, and
    again to the one that replaces it, unless the owner moved it somewhere else."""
    return (
        "(function () { var tries = 0, last = null; (function go() {"
        f" var el = document.getElementById('{element_id}');"
        " if (el && el !== last && (last === null || document.activeElement === document.body))"
        " { el.focus({preventScroll: true}); last = el; }"
        " if (++tries < 120) window.requestAnimationFrame(go); })(); })()"
    )


#: m-25419928 (founder's text): a tap the server cannot act on for now.
RETRY_BLOCKED_TEXT = "Ahora no podemos preparar tu video final. Inténtalo más tarde."


def retry_response(video: VideoDraftVM, outcome: str) -> tuple[str, str] | None:
    """m-25419928: the (toast kind, words) that answer a tap on «Intentar de nuevo», from
    what the server did (`DraftDetail.final_retry`) and the video as it reads afterwards;
    None when there is nothing to say."""
    if outcome == "blocked" and video.can_retry:
        return "warning", RETRY_BLOCKED_TEXT
    if outcome == "uncertain":
        return "warning", UNCERTAIN_VIDEO_TEXT
    if outcome == "inflight" and not video.rendering:
        return "info", FINAL_RECOVERING_TEXT
    if not video.note:
        return None
    if video.rendering:
        return "info", video.note
    return {"error": "error", "ok": "success"}.get(video.tone, "warning"), video.note


def final_pending_note(video: VideoDraftVM) -> str:
    """Why an approved publication cannot be given a day and time because of its own
    video (m-24820142): its 1080p final is being made, or could not be ordered. Empty
    when its video does not hold it back."""
    if video.clip_final or video.recovering:
        return video.note
    if video.state == VIDEO_FINAL_SCHEDULED:
        return "Tu video final estará listo mañana temprano."
    if video.state == VIDEO_FINAL_READY:
        return "Tu video final está listo. Míralo y confírmalo para que salga."
    if video.rendering:
        return FINAL_RENDERING_NOTE
    if video.can_retry:
        return FINAL_FAILED_NOTE
    return ""


#: A failed final on a piece no longer approved (edited after its approval): approving
#: it again orders the final, so that is what the screen says instead of «Reintentar».
FINAL_NEEDS_APPROVAL_TEXT = (
    "El video final no está listo. Cuando vuelvas a aprobar la publicación, lo preparamos "
    "en alta calidad."
)


#: m-25418467 (founder's texts): the owner changed the words of a piece whose final was
#: already asked for, and has to approve it again.
FINAL_UNDERWAY_NOTE = (
    "Tu video final sigue en marcha. Aprueba la publicación de nuevo para que pueda salir."
)
FINAL_LEFT_BEHIND_NOTE = "Falta el video final. Lo preparamos cuando vuelvas a aprobar."


def video_draft_vm(
    state: str,
    cost_usd: str | None,
    error: str = "",
    *,
    still_rendering: bool = False,
    approved: bool = False,
    recovering: bool = False,
) -> VideoDraftVM:
    """The draft facts `draft_mode.draft_summary` returned, as the screen shows them.
    `still_rendering` (`draft_mode.draft_rendering`): some video of the piece has its
    final being made right now, whatever state the summary shows first. `approved`: the
    piece is approved — only then can a failed final be ordered again (`can_retry`);
    otherwise approving it again is what orders it. `cost_usd` is never shown: the
    owner never sees money (founder decision 8, m-24851824) — the spend stays recorded
    for the team, not on this screen. `recovering`: a final of the piece is on its way and
    no tap moves it (`draft_mode.FINAL_RECOVERING`)."""
    del cost_usd
    # m-25418467: the piece was approved between the screen's two reads; a mark is never text
    if approved and error in (FINAL_LEFT_BEHIND_MARK, FINAL_UNDERWAY_MARK):
        error = ""
    if not state:
        return NO_VIDEO_DRAFT
    if state == VIDEO_DRAFT:
        return VideoDraftVM(
            state,
            "Vista previa",
            "info",
            "Es una vista previa en calidad baja, para que decidas rápido. Al aprobarla "
            "preparamos el mismo video en alta calidad.",
        )
    if state == VIDEO_FINAL_SCHEDULED:
        note = "Tu video final estará listo mañana temprano."
        if error == FINAL_UNDERWAY_MARK and not approved:
            note = FINAL_UNDERWAY_NOTE
        return VideoDraftVM(state, "Video final mañana", "neutral", note)
    if state == VIDEO_FINAL_READY:
        return VideoDraftVM(
            state,
            "Revisa el video",
            "warn",
            "Tu video final está listo. Míralo y confírmalo para que salga.",
            can_review_final=True,
        )
    if state == VIDEO_RENDERING and recovering and approved:
        return VideoDraftVM(
            state,
            FINAL_PREPARING_LABEL,
            "info",
            FINAL_RECOVERING_TEXT,
            rendering=True,
            recovering=True,
        )
    if state == VIDEO_RENDERING:
        note = FINAL_RENDERING_NOTE
        if error == FINAL_UNDERWAY_MARK and not approved:
            note = FINAL_UNDERWAY_NOTE
        return VideoDraftVM(state, FINAL_PREPARING_LABEL, "info", note, rendering=True)
    if state in (VIDEO_FAILED, VIDEO_EXPIRED) and error == FINAL_EXPIRED_TEXT:
        return VideoDraftVM(
            VIDEO_EXPIRED,
            "La vista previa venció",
            "warn",
            FINAL_EXPIRED_TEXT,
            rendering=still_rendering,
        )
    if state == VIDEO_FAILED and error == CANCELLED_TEXT:
        # m-25406905: approved, nothing to retry: the page offers another publication
        return VideoDraftVM(
            state,
            "Cancelado",
            "gray",
            FINAL_CANCELLED_NOTE,
            can_retry=False,
            final_expired=approved,
        )
    if state == VIDEO_FAILED and uncertain_error(error):
        return VideoDraftVM(
            state,
            "En revisión",
            "warn",
            UNCERTAIN_VIDEO_TEXT,
            can_retry=False,
            rendering=still_rendering,
        )
    if state == VIDEO_FAILED and not approved:
        return VideoDraftVM(
            state,
            "Falta el video final",
            "warn",
            FINAL_LEFT_BEHIND_NOTE
            if error == FINAL_LEFT_BEHIND_MARK
            else FINAL_NEEDS_APPROVAL_TEXT,
            rendering=still_rendering,
        )
    if state == VIDEO_FAILED:
        return VideoDraftVM(
            state,
            "Falta el video final",
            "error",
            error or "No pudimos generar el video final.",
            can_retry=True,
            rendering=still_rendering,
        )
    if state == VIDEO_EXPIRED:
        return VideoDraftVM(
            state,
            "La vista previa venció",
            "warn",
            "Las vistas previas duran 7 días. Crea la publicación otra vez para tener una nueva.",
            rendering=still_rendering,
        )
    return VideoDraftVM(state, "Video confirmado", "ok", "Video confirmado.", can_review_final=True)


# -- piece retention (m-24828907) ----------------------------------------------------------

#: `creative.retention.RetentionState` values the screens react to (kept as strings so
#: the view-model never imports the backend).
RETENTION_WARNING = "warning"
RETENTION_PURGED = "purged"

PURGED_TITLE = "Contenido eliminado"
PURGED_TEXT = (
    "Los archivos de esta publicación se eliminaron a los 3 meses para ahorrar espacio. "
    "El texto y su historial se conservan."
)


def short_date(iso: str | None) -> str:
    """`2027-01-10T12:00:00+00:00` → `10/01/2027`; "" when absent or unreadable."""
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", iso or "")
    return f"{match.group(3)}/{match.group(2)}/{match.group(1)}" if match else ""


def retention_notice(state: str, deadline_iso: str | None, days_left: int | None) -> str:
    """The warning the ticket asks for, with its countdown — only in the warning window."""
    if state != RETENTION_WARNING:
        return ""
    when = short_date(deadline_iso)
    if days_left is None or not when:
        return ""
    if days_left <= 0:
        countdown = "hoy"
    elif days_left == 1:
        countdown = "mañana"
    else:
        countdown = f"en {days_left} días"
    return f"Descarga esta publicación: se elimina el {when} ({countdown})."


def purged_label(purged_iso: str | None) -> str:
    when = short_date(purged_iso)
    return f"{PURGED_TITLE} el {when}" if when else PURGED_TITLE


#: m-25042561: a publication drawn from saved data is named by its template.
_DATA_TEMPLATE_LABELS: dict[str, str] = {
    "location": "Ubicación",
    "hours": "Horarios",
    "payments": "Formas de pago",
    "contact": "Contacto",
    "menu": "Menú",
    "products": "Productos",
}


def data_template_label(template: str) -> str:
    """The one name of a data publication, on every screen; "" for any other piece."""
    return _DATA_TEMPLATE_LABELS.get(template, "")


def draft_kind_label(kind: str, *, has_video: bool, data_template: str = "") -> str:
    """What the piece is called: a template that rendered its Reel is the Video
    publicitario (§ 2026-10-06), a data publication by its template, every other kind its
    own name."""
    if label := data_template_label(data_template):
        return label
    if kind == "template" and has_video:
        return VIDEO_TYPE_LABELS["ad_video"]
    return KIND_LABELS.get(kind, "")


# Mirrors `qualify_api.creative.fsm.EDITABLE_STATUSES` (pinned equal by a test): editing is
# legal in review, after approval (it sends the draft back to review) and after a rejection.
EDITABLE_DRAFT_STATUSES: frozenset[str] = frozenset(
    {DraftStatus.GENERATED.value, DraftStatus.APPROVED.value, DraftStatus.REJECTED.value}
)


#: m-24820837: the networks a reel replica can come from, as the operator reads them.
_SOURCE_REEL_NETWORKS = {"instagram": "Instagram", "tiktok": "TikTok", "facebook": "Facebook"}


def source_reel_note(source_reel: Mapping[str, object] | None) -> str:
    """The line naming the reel a replica was made from — «Hecha a partir de un reel de
    @cuenta en Instagram». The handle arrives with its `@` from discovery. "" when the
    piece replicates no reel."""
    if not source_reel:
        return ""
    handle = str(source_reel.get("handle") or "").strip()
    network = _SOURCE_REEL_NETWORKS.get(str(source_reel.get("platform") or "").strip().lower())
    if handle and network:
        return f"Hecha a partir de un reel de {handle} en {network}"
    if handle:
        return f"Hecha a partir de un reel de {handle}"
    if network:
        return f"Hecha a partir de un reel en {network}"
    return "Hecha a partir de un reel"


def build_draft_vm(
    *,
    draft_id: str,
    status: str,
    failure_reason: str | None,
    variants: Sequence[CopyVariantVM],
    image_url: str | None,
    total_cost_usd: Decimal | None,
    voice_profile_version: int | None,
    model_ids: Sequence[str],
    requires_ai_disclosure: bool,
    created_label: str,
    kind: str = "static_flyer",
    media: Sequence[MediaVM] = (),
    failure_detail: str | None = None,
    warnings: Sequence[str] = (),
    notes: tuple[str, ...] = (),
    waiting_vendor: bool = False,
    long_design: bool = False,
    recovering: bool = False,
    preview_refunded: bool = False,
    source_reel: Mapping[str, object] | None = None,
    reuse_type: str | None = None,
    data_template: bool = False,
    data_template_name: str = "",
    given_back: GivenBack | None = None,
) -> DraftVM:
    """Assemble the detail view-model. `can_approve` is the FSM fact (only a GENERATED
    draft has the approve edge); which VARIANT may be approved is per-variant `passed` —
    the state combines both with the operator's selection."""
    passing = sum(1 for v in variants if v.passed)
    source_note = source_reel_note(source_reel)
    source_url = str((source_reel or {}).get("url") or "").strip() if source_note else ""
    # said as an operator reads it (request 2026-10-22: «reglas duras» meant nothing);
    # what the rules are is the pill's hover (`HARD_RULES_HINT`)
    if not variants:
        fidelity_summary = ""
    elif passing == len(variants):
        fidelity_summary = "Cumple las reglas de tu marca"
    else:
        fidelity_summary = f"{passing} de {len(variants)} textos cumplen las reglas de tu marca"
    own_media = kind == OWN_MEDIA_KIND
    if own_media:  # m-25019224: Qualify never checked the owner's own text
        fidelity_summary = ""
    can_approve = status == DraftStatus.GENERATED.value and not own_media
    blocking_reason: str | None = None
    if can_approve and variants and passing == 0:
        can_approve = False
        blocking_reason = "Ningún texto cumple las reglas de tu marca; no se puede aprobar."
    return DraftVM(
        draft_id=draft_id,
        status=status,
        status_label="Cancelado" if failure_reason == "cancelled" else status_label(status),
        status_tone="gray" if failure_reason == "cancelled" else status_tone(status),
        variants=tuple(variants),
        image_url=image_url,
        fidelity_summary=fidelity_summary,
        cost_label=format_cost_label(total_cost_usd, voice_profile_version, model_ids),
        cost_short=format_cost_label(total_cost_usd, None, ()),
        can_approve=can_approve,
        # an approved piece is rejected from Piezas, where the calendar is known
        can_reject=status == DraftStatus.GENERATED.value and not own_media,
        # m-25019224 (code review): never offered on an own upload, whatever its status
        can_regenerate=status in (DraftStatus.GENERATED.value, DraftStatus.REJECTED.value)
        and not own_media
        # m-25042561: it prints what the business saved; no model writes it again
        and not data_template,
        blocking_reason=blocking_reason,
        failure=failure_vm(
            failure_reason,
            failure_detail or "",
            given_back=given_back,
            preview_refunded=preview_refunded,
        ),
        requires_ai_disclosure=requires_ai_disclosure,
        created_label=created_label,
        is_drafting=status == DraftStatus.DRAFTING.value,
        is_failed=status == DraftStatus.FAILED.value,
        kind=kind,
        kind_label=draft_kind_label(
            kind,
            has_video=any(item.media_type == "video" for item in media),
            data_template=data_template_name,
        ),
        media=tuple(media),
        has_video=any(item.media_type == "video" for item in media),
        has_script=kind in ("creator_script", "avatar_video", "animated_avatar_video"),
        # the screen says the detail over the label: a lost video has one message
        failure_detail="" if preview_refunded else failure_detail or "",
        warnings=tuple(warnings),
        notes=notes,
        # m-25019217: the owner's own upload is what went out, word for word — editing
        # it would send it back to «Por aprobar», where it never belongs.
        can_edit=status in EDITABLE_DRAFT_STATUSES and not own_media,
        is_own_media=own_media,
        view_only_note=VIEW_ONLY_NOTE if is_view_only_upload(kind, reuse_type) else "",
        waiting_vendor=waiting_vendor and status == DraftStatus.DRAFTING.value,
        long_design=long_design and status == DraftStatus.DRAFTING.value,
        recovering=recovering and status == DraftStatus.DRAFTING.value,
        source_reel_note=source_note,
        source_reel_url=source_url,
    )


# ---------------------------------------------------------------------------
# The brief form vocabulary (4 objective buttons, content-type select)

OBJECTIVE_LABELS: dict[str, str] = {
    "awareness": "Reconocimiento",
    "consideration": "Consideración",
    "lead": "Captar contacto",
    "sale": "Vender",
}

INTENT_LABELS: dict[str, str] = {
    "organic": "Orgánico",
    "ads": "Anuncio",
    "both": "Ambos",
}

CONTENT_TYPE_LABELS: dict[str, str] = {
    "product": "Producto",
    "new_product": "Producto nuevo",
    "menu": "Menú",
    "price": "Precio",
    "promotion": "Promoción",
    "combo": "Combo",
    "hours_location": "Horarios y ubicación",
    "behind_scenes": "Detrás de cámaras",
    "team_story": "Historia del equipo",
    "testimonial": "Testimonio",
    "faq": "Preguntas frecuentes",
    "loyalty": "Fidelización",
    "opening_countdown": "Cuenta regresiva de apertura",
    "seasonal": "Temporada",
    "sold_out": "Agotado",
    "poll": "Encuesta",
    "catering": "Catering",
    "subscription": "Suscripción",
}


@dataclass(frozen=True)
class SelectOptionVM:
    value: str
    label: str


def content_type_options() -> tuple[SelectOptionVM, ...]:
    """Every ContentType, labeled; declaration order (the enum groups them by intent)."""
    return tuple(
        SelectOptionVM(value=ct.value, label=CONTENT_TYPE_LABELS.get(ct.value, ct.value))
        for ct in ContentType
    )


@dataclass(frozen=True)
class BriefFormVM:
    """What the /create screen submits — plain strings, parsed by the provider next to
    the service that consumes them."""

    objective: str = "consideration"
    content_type: str = "product"
    topic: str = ""
    product_ref: str = ""
    intent: str = "organic"
    image_route: str = ""
    source_media_key: str = ""
    must_mention: str = ""
    must_avoid: str = ""
    variants_requested: int = 3


# ---------------------------------------------------------------------------
# The recipe step of the template kind (plan-mvp-plantillas-remotion.md §2.1 #4, MP-10):
# the router's three options as the cards the operator picks from.

#: `Engine` value → (badge label, tone). Remotion is the product's own engine (accent);
#: the talking presenter is a vendor (info); UGC is a quote with no renderer yet (neutral).
ENGINE_BADGES: dict[str, tuple[str, str]] = {
    "remotion": ("Remotion", "accent"),
    "omnihuman": ("Avatar", "info"),
    "ugc": ("Para grabar", "neutral"),
}
#: Output port → the word the card prints, same vocabulary as `PORT_LABELS` but short:
#: "Reel · Feed · Historia" has to fit one line of a card.
OUTPUT_WORDS: dict[str, str] = {"reel": "Reel", "feed": "Feed", "story": "Historia"}
UGC_QUOTE_ONLY = "solo cotiza"


@dataclass(frozen=True)
class RecipeOptionVM:
    """One of the three cards of «¿Cómo la hacemos?». `key` is what the state stores
    as the selection (the engine value — the router returns one option per engine)."""

    key: str  # Engine value
    engine_label: str  # "Remotion" | "Avatar" | "UGC"
    engine_tone: str
    label: str  # the manifest's name, or the engine's own label
    template_id: str  # "" for a non-template option
    template_version: int  # 0 when none
    cost_label: str  # "USD 0.00" | "USD 0.50 a 2.00"
    eta_label: str  # "~40 s", "" when unknown
    outputs_label: str  # "Reel · Feed · Historia"
    suggested: bool
    available: bool
    reason: str  # why it cannot be chosen ("" when it can)
    selectable: bool  # available AND an engine the generator can run from this step
    rule: int  # the router rule that suggested it, 0 when not suggested


def eta_label(eta_sec: float | None) -> str:
    """Render time the operator can read: seconds under a minute and a half, minutes
    (rounded up) after — a template takes "~40 s", a quote has no time at all."""
    if eta_sec is None:
        return ""
    seconds = int(round(eta_sec))
    if seconds <= 90:
        return f"~{max(seconds, 1)} s"
    minutes = -(-seconds // 60)
    return f"~{minutes} min"


def outputs_label(outputs: Sequence[str]) -> str:
    return " · ".join(OUTPUT_WORDS.get(port, port.title()) for port in outputs)


def build_recipe_options(options: Sequence[object]) -> tuple[RecipeOptionVM, ...]:
    """`suggest_recipes`' options (`qualify_creative.render.RecipeOption`, duck-typed so
    this module stays import-light) → the cards, in the router's order. UGC is never
    selectable from the generator: it quotes, it does not render yet (plan §5, Vie 9)."""
    out: list[RecipeOptionVM] = []
    for option in options:
        engine = str(getattr(option, "engine"))
        label, tone = ENGINE_BADGES.get(engine, (engine.title(), "neutral"))
        available = bool(getattr(option, "available"))
        reason = str(getattr(option, "reason") or "")
        selectable = available and engine != "ugc"
        if engine == "ugc" and not reason:
            reason = UGC_QUOTE_ONLY
        rule = getattr(option, "rule")
        out.append(
            RecipeOptionVM(
                key=engine,
                engine_label=label,
                engine_tone=tone,
                label=str(getattr(option, "label")),
                template_id=str(getattr(option, "template_id") or ""),
                template_version=int(getattr(option, "template_version") or 0),
                cost_label=str(getattr(option, "cost_label")),
                eta_label=eta_label(getattr(option, "eta_sec")),
                outputs_label=outputs_label(tuple(getattr(option, "outputs") or ())),
                suggested=bool(getattr(option, "suggested")),
                available=available,
                reason=reason,
                selectable=selectable,
                rule=int(rule) if rule is not None else 0,
            )
        )
    return tuple(out)


__all__ = [
    "CONTENT_TYPE_LABELS",
    "FAILURE_INFO",
    "GAP_LABELS",
    "GENERATE_WARNING",
    "INTENT_LABELS",
    "OBJECTIVE_LABELS",
    "STATUS_LABELS",
    "STATUS_TONES",
    "TONE_AXIS_LABELS",
    "BriefFormVM",
    "CopyVariantVM",
    "DraftSummaryVM",
    "DraftVM",
    "FailureVM",
    "GapVM",
    "KitFormVM",
    "ReadinessVM",
    "RecipeOptionVM",
    "RouteOptionVM",
    "SelectOptionVM",
    "SourceVM",
    "ToneRowVM",
    "VoiceProposalVM",
    "build_draft_summary_vm",
    "clip_final_video_vm",
    "failed_parts_line",
    "build_draft_vm",
    "build_readiness_vm",
    "AUDIENCE_LABELS",
    "audience_hides_price",
    "audience_label",
    "audience_options",
    "audience_value",
    "perks_count_label",
    "perks_for_save",
    "build_recipe_options",
    "build_route_options",
    "build_variant_vm",
    "build_voice_proposal_vm",
    "content_type_options",
    "failure_vm",
    "creations_left_label",
    "creations_use_notice",
    "format_cost_label",
    "not_enough_creations_text",
    "pieces_use_notice",
    "presenter_fallback_text",
    "renewal_day_label",
    "videos_short_text",
    "previews_short_text",
    "previews_left_label",
    "APPROVE_AI_PARTS_NOTE",
    "APPROVE_TRIMMED_NOTE",
    "approval_videos_line",
    "approval_videos_notice",
    "draft_expiry_text",
    "RECREATE_LABEL",
    "recreate_use_text",
    "PREVIEWS_SHOWN_AT",
    "VIDEO_TOO_LONG",
    "gap_vm",
    "status_label",
    "status_tone",
]


# ---------------------------------------------------------------------------------------
# Draft review (QUA-118 v2 polish): hashtags suggested from the caption, CTA ideas.

# Words that never make a useful hashtag on their own (Spanish + a few English fillers).
_HASHTAG_STOPWORDS: frozenset[str] = frozenset(
    """
    para como esta este esto estos estas pero porque sobre entre desde hasta donde cuando
    todo toda todos todas tiene tienen hacer hace hacemos puede pueden nuestro nuestra
    nuestros nuestras vuestro tuyo suyo cada otro otra otros otras mismo misma muy mucho
    mucha muchos muchas poco poca algo nada solo sólo tambien también ahora aqui aquí alli
    allí ellos ellas usted ustedes somos eres será sera fue fueron estar estamos están estan
    tener tengo tienes había habia haber hoy ayer mañana manana siempre nunca contenido
    unicamente únicamente prueba técnica tecnica publicacion publicación desde with that this
    your from have will just more about into
    """.split()
)
HASHTAG_LIMIT = HASHTAG_HARD_LIMIT  # what Meta's API accepts per post
#: m-25026376 (founder, 2026-11-13): five well-chosen tags. The Instagram app keeps posts
#: to five, but the API takes up to 30 — so more than five only warns, never blocks.
HASHTAG_RECOMMENDED = 5
CAPTION_LIMIT = 2200
HOOK_LIMIT = 60

#: Calls to action people recognise — what the operator can drop in with one click.
CTA_SUGGESTIONS: tuple[str, ...] = (
    "Escríbenos por mensaje directo",
    "Reserva en el link de la bio",
    "Guarda esta publicación para después",
    "Comenta tu favorito",
    "Compártelo con alguien",
    "Visítanos hoy",
)


def _fold(text: str) -> str:
    """Lowercase without accents: «Promoción» → «promocion» (hashtags are typed so)."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def hashtag_list(text: str) -> list[str]:
    """ "#promo, #2x1 sabor" → ["promo", "2x1", "sabor"]: what the field holds, as tags
    without «#», each once, in order."""
    seen: list[str] = []
    for raw in re.split(r"[\s,;]+", text or ""):
        tag = _fold(raw.strip().lstrip("#"))
        tag = re.sub(r"[^a-z0-9_ñ]", "", tag)
        if tag and tag not in seen:
            seen.append(tag)
    return seen


def format_hashtags(tags: list[str]) -> str:
    return " ".join(f"#{tag}" for tag in tags)


def caption_hashtag_suggestions(
    caption: str, current: str, extra: tuple[str, ...] | list[str] = (), limit: int = 10
) -> list[str]:
    """Hashtags suggested from what the caption says: the brand's catalog matches first
    (`extra`, real tags people use), then the caption's own #tags, then its strongest
    words (repeated ones first, then in order of appearance). Never one already chosen."""
    chosen = set(hashtag_list(current))
    found: list[str] = []

    def take(tag: str) -> None:
        tag = re.sub(r"[^a-z0-9_ñ]", "", _fold(tag.lstrip("#")))
        if len(tag) >= 3 and tag not in chosen and tag not in found:
            found.append(tag)

    for tag in extra:
        take(tag)
    for tag in re.findall(r"#(\w+)", caption or ""):
        take(tag)
    words = [
        w
        for w in re.findall(r"[a-záéíóúüñ]+", (caption or "").lower())
        if len(w) >= 4 and _fold(w) not in _HASHTAG_STOPWORDS and w not in _HASHTAG_STOPWORDS
    ]
    order = {w: i for i, w in reversed(list(enumerate(words)))}
    counts: dict[str, int] = {}
    for w in words:
        counts[w] = counts.get(w, 0) + 1
    for w in sorted(counts, key=lambda w: (-counts[w], order[w])):
        take(w)
    return found[:limit]


def caption_keywords(caption: str, limit: int = 5) -> list[str]:
    """The caption's strongest words — what the hashtag catalog is asked about."""
    return [t for t in caption_hashtag_suggestions(caption, "", limit=limit * 2) if t][:limit]


# Several calls to action in the one `cta` field, separated so they read as a list.
CTA_SEPARATOR = " · "


def cta_list(text: str) -> list[str]:
    """ "Escríbenos por DM · Guarda este post" → both, each once, in order."""
    items: list[str] = []
    for part in re.split(r"\s*(?:·|\n|\|)\s*", text or ""):
        part = part.strip()
        if part and part not in items:
            items.append(part)
    return items


def format_ctas(items: list[str]) -> str:
    return CTA_SEPARATOR.join(items)


# -- «Datos clave»: the catalog product's price (founder request 2026-11-04) ------------

#: The label of the fact the chosen catalog product's price fills in.
PRICE_FACT_LABEL = "Precio"
#: The grey hint under that row.
PRICE_FACT_HINT = (
    "Viene de la Galería. Si lo cambias, allí también cambia al crear la publicación. "
    "En «Imagen» y «Carrusel» lo ponemos sobre la imagen; revísalo antes de aprobar."
)
#: Another tab (or the Catálogo screen) changed the price while the piece was made.
PRICE_CHANGED_ELSEWHERE = (
    "El precio en la Galería cambió mientras se creaba la publicación; no lo tocamos."
)


def price_synced_text(label: str) -> str:
    """The confirmation once the catalog took the price edited in «Datos clave»."""
    return f"Actualizamos el precio en la Galería a {label}."


def price_change_note(before: str, after: str) -> str:
    """Under the catalog row while its value differs from the catalog's: what creating
    the publication will do to the catalog, and the way out for a one-off promotion."""
    return (
        f"Al crear la publicación, el precio en la Galería pasará de {before} a {after}. "
        "¿Es solo una promoción? Escríbela en otro dato."
    )


def price_unreadable_text(before: str, typed: str) -> str:
    """The edited value is not a price the catalog can take: the catalog keeps `before`."""
    return f"En la Galería sigue {before}: «{typed.strip()}» no lo pudimos leer como precio."


def price_write_failed_text(before: str) -> str:
    """The catalog refused the write (or could not be reached)."""
    return (
        f"No pudimos cambiar el precio en la Galería; sigue en {before}. Cámbialo allí si quieres."
    )


def price_kept_text(before: str) -> str:
    """An edit that will not reach the catalog after all (the piece failed or was left,
    or the product changed before it was made)."""
    return f"No cambiamos el precio en la Galería; sigue en {before}."


#: Currency words and symbols an owner may write around a price → the currencies they
#: can mean. One that does not fit the product's currency makes the price unreadable.
_PRICE_MARKS: tuple[tuple[str, frozenset[str]], ...] = (
    ("us$", frozenset({"USD"})),
    ("bs.", frozenset({"VES"})),
    ("bs", frozenset({"VES"})),
    ("$", frozenset({"USD", "COP", "UYU"})),
    ("€", frozenset({"EUR"})),
)
_PRICE_WORDS: dict[str, frozenset[str]] = {
    "pesos": frozenset({"COP", "UYU"}),
    "peso": frozenset({"COP", "UYU"}),
    "cop": frozenset({"COP"}),
    "uyu": frozenset({"UYU"}),
    "usd": frozenset({"USD"}),
    "dólares": frozenset({"USD"}),
    "dolares": frozenset({"USD"}),
    "dólar": frozenset({"USD"}),
    "dolar": frozenset({"USD"}),
    "bolívares": frozenset({"VES"}),
    "bolivares": frozenset({"VES"}),
    "bs": frozenset({"VES"}),
    "bs.": frozenset({"VES"}),
    "ves": frozenset({"VES"}),
    "eur": frozenset({"EUR"}),
    "euros": frozenset({"EUR"}),
}
#: Where «.» groups thousands and «,» is the decimal mark.
_COMMA_DECIMAL = frozenset({"COP", "UYU", "VES"})
_DOT_DECIMAL_RE = re.compile(r"^\d+\.\d{1,2}$")
_COMMA_GROUP_RE = re.compile(r"^\d{1,3}(,\d{3})+$")
#: «1.999», «20.000», «1,999»: in USD a thousands group or three decimals — refused.
_ONE_GROUP_RE = re.compile(r"^\d{1,3}[.,]\d{3}$")


def parse_owner_price(text: str, currency: str) -> Decimal | None:
    """The amount an owner typed in «Datos clave», in the product's own `currency` —
    or `None` when it is not unambiguously one: «$20.000», «20000», «$20,50»,
    «Bs. 90», «20.000 pesos». Where «.» groups thousands (COP/UYU/VES) a «20.50» or a
    «20,000» is refused rather than guessed; for USD both conventions are read, but a
    lone three-digit group («1.999», «20.000») is ambiguous there and refused. The
    number itself is read by the catalog editor's own parser (`parse_price_input`)."""
    from .catalog_vm import parse_price_input

    code = (currency or "").strip().upper()
    clean = " ".join((text or "").split()).casefold()
    if not code or not clean:
        return None
    for mark, codes in _PRICE_MARKS:
        if clean.startswith(mark):
            if code not in codes:
                return None
            clean = clean[len(mark) :].strip()
            break
    head, _, last = clean.rpartition(" ")
    if head and last in _PRICE_WORDS:
        if code not in _PRICE_WORDS[last]:
            return None
        clean = head.strip()
    number = clean.replace(" ", "")
    if code in _COMMA_DECIMAL:
        if _DOT_DECIMAL_RE.match(number) or _COMMA_GROUP_RE.match(number):
            return None
        if "," in number and "." in number and number.rfind(".") > number.rfind(","):
            return None  # «1,234.56»: the decimal mark of another currency
    elif code == "USD" and _ONE_GROUP_RE.match(number):
        return None
    try:
        amount = parse_price_input(number)
    except ValueError:
        return None
    if amount is None or amount <= 0:
        return None  # «0», «-5»: no price the catalog can take
    return amount


def catalog_price_edit(
    rows: Sequence[Mapping[str, str]], *, product_id: str, catalog_label: str
) -> str | None:
    """The value of `product_id`'s catalog price row when the owner changed it from the
    catalog's `catalog_label` — what goes back to the catalog once the piece is made —
    or `None` (no such row, or unchanged)."""
    if not product_id:
        return None
    for row in rows:
        if row.get("product", "") == product_id:
            value = str(row.get("value", "")).strip()
            if value and value != (catalog_label or "").strip():
                return value
            return None
    return None


def is_price_fact(row: Mapping[str, str]) -> bool:
    """A row whose name says «precio» (any case, spaces around ignored)."""
    return str(row.get("key", "")).strip().casefold() == PRICE_FACT_LABEL.casefold()


def is_catalog_price_fact(row: Mapping[str, str]) -> bool:
    """The row the chosen catalog product's price filled in (`product` marker). It
    belongs to the product: it cannot be removed and its name stays «Precio» — only the
    value is the owner's to change."""
    return bool(row.get("product", ""))


def prefill_price_fact(
    rows: Sequence[Mapping[str, str]],
    *,
    product_id: str,
    price_label: str,
    limit: int,
) -> list[dict[str, str]]:
    """«Datos clave» after the catalog product changes: the previous product's price row
    goes — edited or not, its value must never reach another product's piece — and this
    product's price (`price_label`, the catalog's own formatting) comes first as
    «Precio», unless the product has none, the owner typed a price of their own, or the
    rows are full. `product_id` empty (no product, or a stock image) only drops it.

    An owner «Precio» row left without a value says nothing: it makes way for the
    catalog's price instead of blocking it, so there is only ever one «Precio»."""
    kept = [dict(row) for row in rows if not is_catalog_price_fact(row)]
    label = (price_label or "").strip()
    if not product_id or not label:
        return kept
    without_empty_price = [
        row for row in kept if not (is_price_fact(row) and not str(row.get("value", "")).strip())
    ]
    if any(is_price_fact(row) for row in without_empty_price):
        return kept
    if len(without_empty_price) >= limit:
        return kept
    return [
        {"key": PRICE_FACT_LABEL, "value": label, "product": product_id},
        *without_empty_price,
    ]


def refresh_price_fact(
    rows: Sequence[Mapping[str, str]],
    *,
    product_id: str,
    old_label: str,
    new_label: str,
    limit: int,
) -> list[dict[str, str]]:
    """«Datos clave» after the catalog is read again with a product still chosen: the
    product left the catalog or lost its price (`new_label` empty) → its row goes; the
    catalog's price changed → the row takes the new one (the catalog is the truth, over
    an edit made against the old price); unchanged → the owner's edit stays. A price
    the product did not have before is pre-filled as on choosing it."""
    new = (new_label or "").strip()
    old = (old_label or "").strip()
    if not product_id or not new:
        return [dict(row) for row in rows if not is_catalog_price_fact(row)]
    out = [dict(row) for row in rows]
    catalog = [row for row in out if row.get("product", "") == product_id]
    if not catalog:
        return prefill_price_fact(out, product_id=product_id, price_label=new, limit=limit)
    if new != old:
        for row in catalog:
            row["value"] = new
    return out


def has_catalog_price(rows: Sequence[Mapping[str, str]]) -> bool:
    """Whether a catalog product's price row is among the rows."""
    return any(is_catalog_price_fact(row) for row in rows)


#: «Más opciones» of step 2 while it is closed, without a catalog price.
RULES_HINT = "El precio o una promoción, y qué decir o evitar. Puedes crear sin tocarlos."


def rules_hint(rows: Sequence[Mapping[str, str]]) -> str:
    """The hint under step 2's folded «Más opciones»: once the chosen product's price
    is in «Datos clave», say so — the owner would otherwise not know it is there."""
    for row in rows:
        if is_catalog_price_fact(row):
            price = str(row.get("value", "")).strip()
            if price:
                return f"Ya pusimos el precio de tu producto ({price}). Ábrelo para cambiarlo."
    return RULES_HINT


#: Under an owner row named «Precio» while the catalog's price is already there.
DUPLICATE_PRICE_NOTE = "Ya tienes el precio de tu producto arriba. Cámbialo ahí."


#: `amount` + currency → the catalog's own formatting of a price. The view models stay
#: free of `qualify_api` (the state passes `qualify_api.catalog.read.price_label`).
PriceFormatter = Callable[[Decimal, str], str]


def catalog_row_note(value: str, before: str, currency: str, label_of: PriceFormatter) -> str:
    """The note under the catalog price row: where it comes from while it says the
    catalog's price; once edited, what creating the publication will do to the catalog
    — or, already while typing, that the catalog cannot take it."""
    typed = (value or "").strip()
    before = (before or "").strip()
    if not typed or not before or typed == before:
        return PRICE_FACT_HINT
    amount = parse_owner_price(typed, currency)
    if amount is None:
        return price_unreadable_text(before, typed)
    after = label_of(amount, currency)
    if after == before:
        return PRICE_FACT_HINT
    return price_change_note(before, after)


def highlight_notes(
    rows: Sequence[Mapping[str, str]],
    catalog: Mapping[str, tuple[str, str]] | None = None,
    label_of: PriceFormatter | None = None,
) -> list[str]:
    """The muted note under each «Datos clave» row, aligned with the rows ("" = none):
    the catalog price row says where it comes from (or, edited, what happens to the
    catalog — `catalog_row_note`; `catalog` maps a product id to its `(price_label,
    currency)`); an owner row named exactly «Precio» beside it says the brief keeps
    the catalog's (one price only)."""
    known = catalog or {}
    has_catalog = has_catalog_price(rows)
    notes: list[str] = []
    for row in rows:
        if is_catalog_price_fact(row):
            before, currency = known.get(row.get("product", ""), ("", ""))
            if label_of is None:
                notes.append(PRICE_FACT_HINT)
            else:
                notes.append(catalog_row_note(row.get("value", ""), before, currency, label_of))
        elif has_catalog and is_price_fact(row):
            notes.append(DUPLICATE_PRICE_NOTE)
        else:
            notes.append("")
    return notes


# CREAR-6 (m-24842980): «Debe mencionar» / «Debe evitar» are typed one phrase at a time
# and shown as chips; the brief still carries them as one comma-separated text (the
# contract `context_ai`/the copy pipeline already read), so the owner never types a comma.
PHRASE_SEPARATOR = ", "
PHRASE_LIMIT = 12
#: What the help says once `PHRASE_LIMIT` is reached (UX review).
PHRASE_LIMIT_HINT = "Ya tienes 12 frases, el máximo. Quita una para agregar otra."


def phrase_list(text: str) -> list[str]:
    """ "envío gratis, reserva por WhatsApp" → both, each once (case-insensitive), in
    order; empty pieces dropped."""
    items: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"\s*[,;\n]\s*", text or ""):
        part = " ".join(part.split())
        if part and _fold(part) not in seen:
            seen.add(_fold(part))
            items.append(part)
    return items


def format_phrases(items: list[str]) -> str:
    return PHRASE_SEPARATOR.join(items)


def add_phrase(current: str, new: str, limit: int = PHRASE_LIMIT) -> str:
    """`current` with what was typed in `new` appended (a pasted list is split), never a
    repeat and never past `limit`."""
    items = phrase_list(current)
    folded = {_fold(item) for item in items}
    for item in phrase_list(new):
        if len(items) >= limit:
            break
        if _fold(item) not in folded:
            folded.add(_fold(item))
            items.append(item)
    return format_phrases(items)


def remove_phrase(current: str, phrase: str) -> str:
    return format_phrases([item for item in phrase_list(current) if item != phrase])


HASHTAG_KIND_LABELS: dict[str, str] = {
    "popular": "Populares",
    "nicho": "De tu tipo de negocio",  # m-25032581: the words the card's intro uses
    "marca": "De tu zona y tu marca",  # m-25032581: the words the card's intro uses
}


@dataclass(frozen=True)
class HashtagIdeaVM:
    """One AI-suggested hashtag for the caption (`qualify_api.hashtags.caption`)."""

    tag: str
    kind: str  # popular / nicho / marca
    reason: str
    seen_label: str = ""  # "visto 1.2k veces" when the catalog has seen it on real posts
    best: bool = False  # among the first HASHTAG_RECOMMENDED eligible ones of the AI's order
    #: m-25032581: the pick is a tag watched on the rubro's videos (not a catalog one) …
    watched: bool = False
    #: … and the publication's text names it (`caption.named_in_text`). Not rendered.
    in_text: bool = False


def best_eligible(idea: HashtagIdeaVM) -> bool:
    """m-25032581 (UX review): a watched tag earns «Mejor» only when the text names it —
    measured: `carne` and `pollo` reached the top five of a «¿Cómo llegar?» text. Any
    other pick is eligible as before."""
    return not idea.watched or idea.in_text


def mark_best_ideas(
    ideas: list[HashtagIdeaVM], limit: int = HASHTAG_RECOMMENDED
) -> list[HashtagIdeaVM]:
    """m-25026376: `suggest_for_caption` returns its picks best first, so the best are
    the first `limit` ELIGIBLE ones of that order (`best_eligible`) — marked, never
    reordered nor dropped: a watched tag the text does not name stays a plain idea."""
    marked: list[HashtagIdeaVM] = []
    left = limit
    for idea in ideas:
        best = left > 0 and best_eligible(idea)
        left -= best
        marked.append(replace(idea, best=best))
    return marked


def best_ideas_to_add(ideas: list[HashtagIdeaVM], chosen: list[str]) -> list[str]:
    """What «Agregar las N mejores» really adds: the marked ideas not chosen yet, only up
    to the recommended five counting what the piece already carries (3 chosen → 2 more),
    and never past the hard cap. Nothing when there is no room."""
    taken = set(chosen)
    room = max(0, min(HASHTAG_RECOMMENDED, HASHTAG_LIMIT) - len(chosen))
    return [i.tag for i in ideas if i.best and i.tag not in taken][:room]


def best_ideas_button_label(count: int) -> str:
    """«Agregar las 3 mejores»: the number is what the button will really add."""
    if count <= 0:
        return ""
    if count == 1:
        return "Agregar la mejor"
    return f"Agregar las {count} mejores"


#: The tooltip of a marked idea, and the visible word next to its star (UX: never
#: an icon alone).
BEST_IDEA_HINT = "Una de las que más te sirven"
BEST_IDEA_MARK = "Mejor"


def hashtag_count_label(count: int, recommended: int = HASHTAG_RECOMMENDED) -> str:
    """«6 de 5 recomendadas»: the number on screen is the advice, not the hard cap of 30
    (still enforced by `add_hashtag`)."""
    return f"{count} de {recommended} recomendadas"


def hashtags_over_notice(
    count: int,
    *,
    editing: bool = True,
    can_edit: bool = True,
    recommended: int = HASHTAG_RECOMMENDED,
) -> str:
    """One line when a publication carries more than the recommended tags. It informs
    only: the owner can still approve and publish (the API takes up to 30). The gesture
    named is the real one: the chips' × while editing, «Editar texto» otherwise. A piece
    that can no longer be edited (scheduled, published) gets nothing: there is nothing
    left to do about it."""
    if count <= recommended or not (editing or can_edit):
        return ""
    how = "toca la × para quitar" if editing else "toca «Editar texto» y quita"
    return (
        f"Tienes {count} etiquetas. Con {recommended} bien elegidas basta: {how} las que "
        "sobren. Igual puedes aprobar y publicar."
    )


def seen_label(count: int) -> str:
    if count <= 0:
        return ""
    shown = f"{count / 1000:.1f}k".replace(".0k", "k") if count >= 1000 else str(count)
    return f"visto {shown} {'vez' if count == 1 else 'veces'} en publicaciones reales"


# ---------------------------------------------------------------------------------------
# «Creaciones del mes» (CREAR-5, m-24848531): what the owner reads instead of money.

#: What a presenter the weights table does not price says (an own script too long).
PRESENTER_TOO_LONG = (
    "Tu guion es muy largo para un video con presentador: acórtalo a unos 30 segundos."
)
#: A generated video longer than the table offers (founder, 2026-10-24: up to 10 s).
VIDEO_TOO_LONG = "Este video puede durar 5 o 10 segundos. Cámbialo en Duración."


#: The «vistas previas» are only mentioned when this few are left (founder, 2026-10-24).
PREVIEWS_SHOWN_AT = 5


def previews_left_label(previews_left: int, preview_quota: int) -> str:
    """«Te quedan {p} vistas previas este mes.» — only when few are left ("" otherwise)."""
    if preview_quota <= 0 or previews_left > PREVIEWS_SHOWN_AT:
        return ""
    if previews_left == 1:
        return "Te queda 1 vista previa este mes."
    return f"Te quedan {previews_left} vistas previas este mes."


def creations_left_label(
    left: int,
    quota: int,
    videos_left: int = 0,
    video_quota: int = 0,
    previews_left: int = 0,
    preview_quota: int = 0,
    *,
    extras: tuple[int, str, int, str, int, str] | None = None,
) -> str:
    """The month's balance, never money. With a video quota it is the founder's
    sentence (2026-10-24) with the video in SECONDS (ADR 44 F1 = (b), m-24921139: the
    `video*` arguments are seconds): «Te quedan {n} de 30 creaciones y {s} de 40 segundos
    de video este mes.»,
    plus the vistas previas when few are left; without one, «Te quedan 18 de 30 este
    mes». With live 90-day extras (m-24852129, `extras` = (creations left, their expiry,
    videos, expiry, vistas previas, expiry)) the total and the extras apart, one
    sentence per counter: «Te quedan 5 de 6 videos este mes (2 extra, vencen el 22 de
    enero).»"""
    verb = "Te queda" if left == 1 else "Te quedan"
    if extras is not None and (extras[0] > 0 or extras[2] > 0 or extras[4] > 0):
        return balance_with_extras(
            left=left,
            quota=quota,
            videos_left=videos_left,
            video_quota=video_quota,
            previews_left=previews_left,
            preview_quota=preview_quota,
            extra_left=extras[0],
            extra_expires=extras[1],
            extra_videos_left=extras[2],
            extra_videos_expires=extras[3],
            extra_previews_left=extras[4],
            extra_previews_expires=extras[5],
            previews_note=previews_left_label(previews_left, preview_quota),
        )
    if video_quota > 0:
        text = (
            f"{verb} {left} de {quota} creaciones y {videos_left} de {video_quota} "
            "segundos de video este mes."
        )
        previews = previews_left_label(previews_left, preview_quota)
        return f"{text} {previews}" if previews else text
    return f"{verb} {left} de {quota} este mes"


def previews_short_text(
    previews: int, previews_left: int, preview_quota: int, *, renews: str = ""
) -> str:
    """No vista previa left for this piece (founder, 2026-10-24): «Ya usaste tus 20
    vistas previas de este mes. Vuelven el 1 de noviembre.» — or, for a carousel with
    more animated slides than vistas previas left, how many to take out."""
    day = renews or "próximo mes"
    if previews_left <= 0:
        return f"Ya usaste tus {preview_quota} vistas previas de este mes. Vuelven el {day}."
    left = "te queda 1" if previews_left == 1 else f"te quedan {previews_left}"
    drop = previews - previews_left
    remove = "Quita 1 video animado" if drop == 1 else f"Quita {drop} videos animados"
    return (
        f"Esta publicación usa {previews} vistas previas y este mes {left}. "
        f"{remove} o espera al {day}, cuando vuelven tus {preview_quota}."
    )


def seconds_label(seconds: int) -> str:
    """«1 segundo» / «18 segundos» — the month's video is counted in seconds (ADR 44
    F1 = (b), m-24921139), never in videos."""
    return "1 segundo" if seconds == 1 else f"{seconds} segundos"


def videos_short_text(videos: int, videos_left: int, video_quota: int, *, renews: str = "") -> str:
    """Approving cannot pay this piece's video — all or nothing (founder, 2026-10-24),
    in SECONDS (ADR 44 F1 = (b): `videos`, `videos_left` and `video_quota` are seconds):
    «Ya usaste tus 40 segundos de video de este mes. Vuelven el 1 de noviembre.» — or,
    when some are left but not enough, how many it uses."""
    day = renews or "próximo mes"
    # the brand's own month (plan + packs); never a guessed constant — unknown (0) says
    # «tus segundos» without a number rather than a wrong one
    yours = f"tus {seconds_label(video_quota)}" if video_quota > 0 else "tus segundos"
    if videos_left <= 0:
        return f"Ya usaste {yours} de video de este mes. Vuelven el {day}."
    left = ("te queda " if videos_left == 1 else "te quedan ") + seconds_label(videos_left)
    return (
        f"Esta publicación usa {seconds_label(videos)} de video y este mes {left}. "
        f"{yours.capitalize()} vuelven el {day}."
    )


def video_seconds_use_notice(seconds: int, seconds_left: int, seconds_quota: int) -> str:
    """Before creating a generated video (VE-21 U1, m-24921139): how many of the brand's
    month of video seconds it will use once approved — the brand's own plan and packs,
    never a constant: «Este video usa 5 de tus 40 segundos de video del mes cuando lo
    apruebes. Te quedarían 35 segundos.» "" without seconds or a quota."""
    if seconds <= 0 or seconds_quota <= 0:
        return ""
    if seconds_left <= 0:
        return (
            f"Este video usa {seconds_label(seconds)} de video cuando lo apruebes, y ya "
            f"usaste tus {seconds_label(seconds_quota)} de este mes."
        )
    if seconds > seconds_left:
        left = ("te queda " if seconds_left == 1 else "te quedan ") + seconds_label(seconds_left)
        return (
            f"Este video usa {seconds_label(seconds)} de video cuando lo apruebes, y este "
            f"mes {left}."
        )
    after = seconds_left - seconds
    remain = "Te quedaría" if after == 1 else "Te quedarían"
    return (
        f"Este video usa {seconds} de tus {seconds_label(seconds_quota)} de video del mes "
        f"cuando lo apruebes. {remain} {seconds_label(after)}."
    )


#: Next to that line, when an AI part of the Clip plays less than its whole file.
APPROVE_TRIMMED_NOTE = "Cuentan los segundos completos de cada parte, aunque la hayas recortado."


#: The approval card of a Clip with AI parts (founder, 2026-12-24): their finals take
#: minutes or wait for the night.
APPROVE_AI_PARTS_NOTE = (
    "Te quedas con esta versión y preparamos el video en alta calidad. Puede estar en unos "
    "minutos o mañana temprano. Antes de que salga, lo miras y lo confirmas."
)


def approval_videos_notice(videos: int, videos_left: int, video_quota: int) -> str:
    """Before approving (founder, 2026-10-24), in SECONDS (ADR 44 F1 = (b)): «Al aprobar
    usas 10 de tus 40 segundos de video del mes. Te quedarían 30 segundos.» — «Te
    quedaría 1 segundo.» in the singular."""
    after = max(videos_left - videos, 0)
    remain = "Te quedaría" if after == 1 else "Te quedarían"
    used = f"{videos} de tus {seconds_label(video_quota)}"
    return f"Al aprobar usas {used} de video del mes. {remain} {seconds_label(after)}."


def approval_videos_line(videos: int, videos_left: int, video_quota: int) -> str:
    """The decision foot's short form of `approval_videos_notice`: «Usa 10 de tus 40
    segundos de video.»; "" with nothing to use, no quota or not enough left."""
    if videos <= 0 or video_quota <= 0 or videos > videos_left:
        return ""
    return f"Usa {videos} de tus {seconds_label(video_quota)} de video."


_WEEKDAYS_LONG = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def draft_expiry_text(expires: datetime | None) -> str:
    """«Apruébala antes del jueves 30 de octubre para tener el video final.» — the day
    the vista previa stops being able to give the video final, in the business's zone
    ("" when unknown)."""
    if expires is None:
        return ""
    return (
        f"Apruébala antes del {_WEEKDAYS_LONG[expires.weekday()]} {expires.day} de "
        f"{_MONTHS_LONG[expires.month - 1]} para tener el video final."
    )


#: The expired piece's way out (founder, 2026-10-24): a new piece from the same request.
RECREATE_LABEL = "Crearla otra vez"

#: m-24971284: «Crear» while the piece is being created — beside the kit's ring.
CREATING_LABEL = "Creando tu publicación…"


def recreate_use_text(weight: int, previews: int, previews_left: int, preview_quota: int) -> str:
    """The line under «Crearla otra vez», before it is pressed (founder, 2026-10-24):
    «Usa 1 de tus vistas previas. Te quedan {p}.» — or, with several vistas previas or
    creations too, «Usa 2 vistas previas y 1 creación. Te quedan 10 vistas previas.»
    "" without a quota."""
    if preview_quota <= 0 or previews <= 0:
        return ""
    if previews == 1 and weight <= 0:
        left = "Te queda 1." if previews_left == 1 else f"Te quedan {previews_left}."
        return f"Usa 1 de tus vistas previas. {left}"
    uses = "1 vista previa" if previews == 1 else f"{previews} vistas previas"
    if weight > 0:
        uses += " y 1 creación" if weight == 1 else f" y {weight} creaciones"
    left = (
        "Te queda 1 vista previa."
        if previews_left == 1
        else f"Te quedan {previews_left} vistas previas."
    )
    return f"Usa {uses}. {left}"


_MONTHS_LONG = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

#: What the owner can still do when the month is short (UX review 2026-10-23, N8).
SHORT_ADVICE_SIMPLER = "Elige algo más sencillo, como una imagen, o espera"
SHORT_ADVICE_FEWER_IDEAS = "Descarta algunas ideas o espera"


def renewal_day_label(day: date | None) -> str:
    """«1 de noviembre» — the day the month's creations renew ("" when unknown)."""
    if day is None:
        return ""
    return f"{day.day} de {_MONTHS_LONG[day.month - 1]}"


def not_enough_creations_text(
    missing: int, *, quota: int = 0, renews: str = "", advice: str = ""
) -> str:
    """«Te faltan 2 creaciones este mes.» — nothing is created, never half of it — plus
    what to do now (UX review 2026-10-23): `advice` (what else the owner can make) and
    the day the `quota` renews. Without a quota only the first sentence is said."""
    if missing == 1:
        short = "Te falta 1 creación este mes."
    else:
        short = f"Te faltan {missing} creaciones este mes."
    if quota <= 0:
        return short
    when = renews or "próximo mes"
    if advice:
        return f"{short} {advice} al {when}, cuando se renuevan tus {quota}."
    return f"{short} El {when} se renuevan tus {quota}."


def creations_use_notice(
    weight: int,
    left: int,
    quota: int,
    *,
    presenter: bool = False,
    video: bool = False,
    subject: str = "",
) -> str:
    """What one request uses of the creations, said before it is created. The
    presenter's sentence is the founder's (2026-10-23): «Este video con presentador usa
    25 de tus creaciones. Te quedarían {n} este mes.» A generated video's videos are
    said before APPROVING (`approval_videos_notice`), not here."""
    after = max(left - weight, 0)
    if presenter:
        return (
            f"Este video con presentador usa {weight} de tus creaciones. "
            f"Te quedarían {after} este mes."
        )
    what = subject or ("Este video" if video else "Esta publicación")
    return f"{what} usa {weight} de tus creaciones. Te quedarían {after} de {quota}."


def presenter_fallback_text(seconds: int, weight: int) -> str:
    """The shorter presenter a short month still pays for (CREAR-5: 15 s, 13)."""
    return f"Te alcanza para el video de {seconds} segundos, que usa {weight} de tus creaciones."


def pieces_use_notice(
    pieces: int, left: int, quota: int, weight: int = 1, *, renews: str = ""
) -> str:
    """«Variaciones»: what generating the kept ideas uses, or what is missing — the batch
    is all or nothing (CREAR-5)."""
    needed = pieces * weight
    if needed > left:
        return not_enough_creations_text(
            needed - left,
            quota=quota,
            renews=renews,
            advice=SHORT_ADVICE_FEWER_IDEAS if left > 0 else "",
        )
    after = left - needed
    if pieces == 1:
        return f"Esta publicación usa {needed} de tus creaciones. Te quedarían {after} de {quota}."
    return (
        f"Estas {pieces} publicaciones usan {needed} de tus creaciones. "
        f"Te quedarían {after} de {quota}."
    )
