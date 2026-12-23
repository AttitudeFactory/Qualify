"""Stage `layer` of the image and carousel pipeline (ADR 49 §2 item 2, §2.3, §2.5;
m-25017283): Claude looks at the stored base photo(s) and writes the text layer — one
`LayerSpec` (`qualify_creative.layer_spec`) per image or slide.

**One call per piece** (ADR 49 §2.5): a single image is one call with its photo; a
carousel is ONE call with its N photos that returns the N layers, so the slides are
written together (one story: cover, body, closing — catalog §6) and the photo tokens are
paid once. Estimated [H] US$0.01-0.02 and 3-8 s per photo (m-25017292 measures).

**Model:** Claude Sonnet 5.6 at low effort (`LAYER_MODEL`): ADR 49 §2.5 prices the layer on
Sonnet, it reads images, and it is the house's current Sonnet (`context_ai`). It thinks,
so — the house rule of `claude_tools` — the tool is offered with `tool_choice: auto` and
the answer must call it (one nudge); no sampling parameters are sent.

**What Claude writes and what it never writes.** It reports what it sees FIRST
(`subject_box`, `logo_in_photo`, `base_has_invented_text`, catalog §1.2), then chooses a
layout from the closed catalog with its parameters and writes the free texts (title,
subtitle, invitation phrase). It never writes a datum: an info block is a KIND, its label
is fixed and its value is the business's saved datum filled here (`BusinessFacts`); a
price is a catalog product id, accepted only if that product has a price, and the
composition prints the catalog's price whole (founder 2026-11-14). Every free text passes
the catalog's rules (§1.8) in `LayerSpec`'s own validation.

**Repair.** A slide whose answer breaks a rule gets ONE repair turn naming exactly the
problems (like the copy adapter's length repair). Still broken: the invitation phrase,
then the subtitle, are dropped (catalog §1.7: the title is never dropped); still broken,
that slide has no layer (`LayerResult.failed`), never a guessed one.

**A day goes with its limit** (m-25397970): a text that names a day of the owner's without the hour
or the last day that they put to it (`day_limits`) is asked for again too. That turn may only
improve: a layer that nothing else was wrong with is drawn without those texts, its title for one of
the program's, unless the new one passes all that it passed; and if the compositor then refuses the
new one, it draws that (`LayerResult.spare`). The model may not write an hour, so an hour is on the
image only as the saved hours. `LayerResult.days_left_out`: what the owner is told.

**The base check folded in** (ADR 49 §8.2, founder decision 2): `base_has_invented_text`
is part of this same answer. `LayerResult.invented_text` lists the positions whose
Seedream base shows invented letters, buttons or a logo; the caller regenerates that base
ONCE — the cap is a unique key in the database (`piece_base_regenerations`, 0168), not an
`if` — and asks for that slide's layer again.

**Data:** the photos travel as base64 image blocks, never a public URL; `claude_tools`
replaces every image block with a marker before Langfuse sees the request (ADR 49 §2.5).
Every call is booked to the business in the consumption ledger (`Attribution`), and a
`DollarMeter` caps what one piece may spend on it (`LAYER_BUDGET_USD`).

**Off by default.** Nothing consumes a layer until the Remotion composition ships
(m-25017285): `layer_enabled()` reads `QUALIFY_IMAGE_LAYER` and is false unless it is
`on`. Off, the pipeline does not call this module at all.
"""

from __future__ import annotations

import base64
import logging
import math
import os
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from qualify_creative.layer_spec import (
    LAYOUT_VERSION,
    SPEC_VERSION,
    CarouselRole,
    InfoKind,
    LayerSpec,
    LayoutId,
    catalog,
    is_script_family,
    title_limit,
)
from qualify_creative.layer_spec.day_limits import LostLimit, lost_limits
from qualify_creative.layer_spec.text_rules import ContextSupport, claims_in
from qualify_shared import observability

from qualify_api.claude_tools import (
    Attribution,
    CallStats,
    ClaudeToolError,
    ClientFactory,
    Deadline,
    DollarMeter,
    Meter,
    ModelConfig,
    create_turn,
    default_client,
    forced_or_auto,
    strict_tool,
    tool_uses,
    worst_turn_usd,
)
from qualify_api.creative.image_pipeline.program_title import PROGRAM_TITLE, program_titles
from qualify_api.creative.image_pipeline.style_unit_labels import sentences_in

logger = logging.getLogger(__name__)

#: The switch (ADR 49, m-25017283): `on` turns the layer stage on; anything else, off.
LAYER_SWITCH_ENV = "QUALIFY_IMAGE_LAYER"
#: The pilot (founder, 2026-11-16: Bianki first): tenant UUIDs separated by commas that get
#: the layer stage while `QUALIFY_IMAGE_LAYER` is not `on` — the allowlist pattern of
#: `QUALIFY_HASHTAG_WEEKLY_TENANTS`. Empty or unset = nobody; an entry that is not a UUID is
#: skipped and logged by count (a typo never turns it on for anyone).
LAYER_TENANTS_ENV = "QUALIFY_IMAGE_LAYER_TENANTS"
LAYER_MODEL = ModelConfig("claude-sonnet-5-6", effort="low")
#: Prompt provenance (`piece_layers.prompt_version`, the ledger's prompt version).
#: v1: CAPA-001; v2: CAPA-002; v3: per-piece slot table (CAPA-003); v4: review wording
#: (no «nuevo horario» example, «escribe corto», blocks per photo); v5: a priced single
#: image is offered only the layouts that print a price (m-25042541) — v4, v5 not measured
LAYER_PROMPT_VERSION = "capa-v5"
#: The pipeline that writes `piece_layers` rows (`piece_layers.pipeline_version`).
LAYER_PIPELINE_VERSION = "image-pipeline-layer-v2"
LAYER_TOOL = "escribir_capa"
FEATURE = "capa-de-texto"
#: What one piece may spend on its layer calls, repair and regeneration included [H].
LAYER_BUDGET_USD = Decimal("0.25")
MAX_OUTPUT_TOKENS = 4000
#: One deadline for one `write_layers`: first call, nudge and repair, their retries and the
#: waits between them. It has to fit in the worker's 300 s stop grace (m-25382874).
LAYER_DEADLINE_SECONDS = 240.0
#: What one HTTP attempt gets at most; the slowest layer call on record took 30.7 s
#: (CAPA-002, 8 slides).
LAYER_ATTEMPT_SECONDS = 80.0
#: A nudge or a repair starts only with at least this much of the deadline left.
LAYER_MIN_TURN_SECONDS = 30.0
#: The API's per-image limit is 5 MB; a base above it is not sent (no re-encoding here).
MAX_IMAGE_BYTES = 4_500_000
#: Image tokens, from Anthropic's vision docs («Calculate image costs»,
#: https://platform.claude.com/docs/en/build-with-claude/vision): tokens ≈ width × height /
#: 750, after the API scales an image down so its long edge is at most 1,568 px and it is at
#: most ~1.15 megapixels. Seedream's base sizes (`media.SCENE_SIZES`): 1280×1600 (4:5),
#: 1280×1280 (1:1), 1080×1920 (9:16), 1248×1664 (3:4) all scale to ~1.15 MP, ~1,530 tokens
#: (`image_tokens`). An unreadable size takes the ceiling the same docs give (~1,600).
VISION_LONG_EDGE = 1568
VISION_MAX_PIXELS = 1_150_000
VISION_TOKEN_CEILING = 1600
#: Tool schema, system prompt framing and the per-message overhead the API adds.
FRAMING_TOKENS = 1500


def image_tokens(width: int | None, height: int | None) -> int:
    """≈ input tokens of one image of that size, per the documented rule above."""
    if not width or not height:
        return VISION_TOKEN_CEILING
    scale = min(
        1.0,
        VISION_LONG_EDGE / max(width, height),
        (VISION_MAX_PIXELS / (width * height)) ** 0.5,
    )
    pixels = int(width * scale) * int(height * scale)
    return min(VISION_TOKEN_CEILING, math.ceil(pixels / 750))


def layer_enabled(env: Mapping[str, str] | None = None, tenant_id: UUID | None = None) -> bool:
    """THE switch of the image layer (layer stage, compose, the render wait): on for every
    business with `QUALIFY_IMAGE_LAYER=on`; else only for `tenant_id` listed in
    `QUALIFY_IMAGE_LAYER_TENANTS` (the pilot). Neither: off — only the environment is read."""
    source = env if env is not None else os.environ
    if source.get(LAYER_SWITCH_ENV, "").strip().lower() == "on":
        return True
    if tenant_id is None:
        return False
    return tenant_id in layer_tenants(source)


def layer_tenants(env: Mapping[str, str] | None = None) -> frozenset[UUID]:
    """The pilot's businesses (`QUALIFY_IMAGE_LAYER_TENANTS`); entries that are not UUIDs
    are skipped and counted in the log, never their values."""
    raw = (env if env is not None else os.environ).get(LAYER_TENANTS_ENV, "")
    out: set[UUID] = set()
    invalid = 0
    for piece in raw.split(","):
        piece = piece.strip()
        if not piece:
            continue
        try:
            out.add(UUID(piece))
        except ValueError:
            invalid += 1
    if invalid:
        logger.warning(
            "image layer %s: ignored %d entries that are not UUIDs", LAYER_TENANTS_ENV, invalid
        )
    return frozenset(out)


class LayerError(ClaudeToolError):
    """The layer could not be written at all (refusal, no tool call, budget, no photo)."""


# -- inputs -------------------------------------------------------------------------------


@dataclass(frozen=True)
class BusinessFacts:
    """The business's SAVED data an info block may show (catalog §1.5): only what is here
    can become a block, and its value is exactly this text. None = not saved."""

    location: str | None = None
    hours: str | None = None
    payment: str | None = None
    products: str | None = None
    contact: str | None = None
    website: str | None = None  # no info kind offers it yet (m-25396352)

    def value(self, kind: InfoKind) -> str | None:
        text = getattr(self, kind.value)
        return " ".join(text.split()) if text and text.strip() else None

    def available(self, limit: int | None = None) -> list[InfoKind]:
        """The saved kinds; with `limit`, only those a block of that many characters holds."""
        return [
            kind
            for kind in InfoKind
            if (value := self.value(kind)) and (limit is None or len(value) <= limit)
        ]


@dataclass(frozen=True)
class CatalogProduct:
    """A catalog product the piece may reference by id (its price is printed only if it
    has one; the model never sees nor writes the amount)."""

    product_id: UUID
    name: str
    has_price: bool
    #: the price as the piece prints it (`catalog.read.price_label`: whole, in the business's
    #: currency) — for the compositor only, never sent to the model (m-25040499)
    price_text: str = ""


@dataclass(frozen=True)
class SlideInput:
    """One image of the piece: its position and its base photo (None: drawn without a
    photo, `brand_fill`). `owner_photo` — the owner's own photo, never «invented»."""

    position: int
    photo: bytes | None
    content_type: str = "image/jpeg"
    owner_photo: bool = False


#: The piece types of the catalog's coverage table (§3) this stage serves today.
PRODUCT_PROMOTION = "product_promotion"
FREE_IDEA = "free_idea"
#: «Información de tu negocio» (imagen): the piece IS the saved data (catalog §3)
BUSINESS_INFO = "business_info"
CAROUSEL = "carousel"

#: catalog §3: which layouts a piece type may take (carousel slides: by role, §6).
_COVERAGE: dict[str, tuple[str, ...]] = {
    PRODUCT_PROMOTION: ("plate", "band", "scrim"),
    FREE_IDEA: ("plate", "band", "scrim", "brand_fill", "info_card"),
    BUSINESS_INFO: ("info_card",),
}


@dataclass(frozen=True)
class LayerRequest:
    """Everything one layer call needs (no network objects)."""

    tenant_id: UUID
    brand_id: UUID
    format: str  # "4:5" | "1:1" | "9:16"
    piece_type: str  # PRODUCT_PROMOTION | FREE_IDEA | BUSINESS_INFO | CAROUSEL
    slides: tuple[SlideInput, ...]
    brand_name: str = ""
    topic: str = ""
    scene: str = ""
    hook: str = ""
    cta: str = ""
    tone: str = ""
    #: the brand kit's resolved title family (`BrandKit.typeface`: the heading face, else the
    #: body one — what the render must receive as `brand.fonts.heading`): a script face
    #: lowers the `plate` title limit (catalog `script_title`, 2026-11-15)
    title_font: str = ""
    facts: BusinessFacts = field(default_factory=BusinessFacts)
    products: tuple[CatalogProduct, ...] = ()
    #: A gallery's number of slides when only some are sent (its generated ones): the
    #: roles (cover, body, closing) follow the whole gallery. None: `len(slides)`.
    slide_count: int | None = None
    #: m-25040499: why the compositor could not draw the previous layer of these images (a
    #: price wider than its box, ADR 49 D5) — sent once, as a rewrite; "" on a first call
    rewrite_note: str = ""
    #: m-25040499: the price the piece prints — the CURRENT catalog label of the brief's
    #: product (`layer_run.resolve_piece_price`), "" when the piece shows no price. Set, the
    #: piece carries it exactly once, where `price_slots` says (catalog §4).
    price_line: str = ""
    #: m-25042541: the positions of the WHOLE piece that get a layer (a gallery's generated
    #: stills; a rewrite sends fewer in `slides`). (): every position.
    positions: tuple[int, ...] = ()
    #: m-25042550: one turn and no more, neither a nudge nor a repair (`style_fallen`)
    once: bool = False

    @property
    def is_carousel(self) -> bool:
        return self.piece_type == CAROUSEL

    @property
    def count(self) -> int:
        return self.slide_count or len(self.slides)


def price_required(request: LayerRequest) -> bool:
    """m-25040499: whether the piece MUST carry its price — the one condition the layer's
    validation and the compositor both use (a price line and a product priced today)."""
    return bool(request.price_line.strip()) and any(p.has_price for p in request.products)


def price_slots(request: LayerRequest) -> tuple[int, ...]:
    """The images that may carry the piece's price (catalog §4 and §6), () when it shows
    none: a single image carries it on itself; a carousel on ONE of its development slides
    (2 … N-1), never on the cover nor the closing; a carousel with no development slide
    (cover + closing) on its cover — §4 excludes only «portada de carrusel con varios
    productos», and the piece has one priced product. Only an image that gets a layer can
    carry it (`positions`): with no such development slide the cover does; with no such
    cover either, () — no image can print it (`layer_run` then drops the price)."""
    if not price_required(request):
        return ()
    if not request.is_carousel:
        return tuple(s.position for s in request.slides)
    drawable = request.positions or tuple(range(request.count))
    development = tuple(p for p in range(1, request.count - 1) if p in drawable)
    return development or ((0,) if 0 in drawable else ())


def piece_price_problems(
    request: LayerRequest, priced: Collection[int], present: Collection[int]
) -> dict[int, str]:
    """The piece-level price rule (once per product, in its slot): `priced` are the images
    whose layer points at the price, `present` the images that have a layer. A second
    price is a problem on the extra image; a missing one, on the first slot with a layer.
    The layer's validation and the compositor call this same function."""
    slots = price_slots(request)
    if not slots:
        return {}
    problems = {
        p: "the price goes on a development image, never on the cover nor the closing: "
        "leave price_product_id empty here"
        for p in priced
        if p not in slots
    }
    found = sorted(p for p in priced if p in slots)
    if len(found) > 1:
        problems.update(
            {
                p: f"the price is already on image {found[0]}: leave price_product_id empty"
                for p in found[1:]
            }
        )
        return problems
    if found:
        return problems
    candidates = [p for p in slots if p in present]
    if not candidates:
        return problems
    product = next(str(p.product_id) for p in request.products if p.has_price)
    where = "this image" if not request.is_carousel else "this development image"
    problems[candidates[0]] = (
        f"the piece's price goes on {where}: set price_product_id to {product} and "
        "pick a layout that takes a price (plate or band)"
    )
    return problems


@dataclass
class LayerResult:
    """The layers by position, the positions whose base shows invented text, the
    positions with no valid layer, and the run's cost/provenance."""

    specs: dict[int, LayerSpec]
    invented_text: list[int]
    failed: dict[int, str]
    stats: CallStats | None
    model_id: str = LAYER_MODEL.model_id
    prompt_version: str = LAYER_PROMPT_VERSION
    repairs: int = 0
    #: m-25397970: the positions whose title is the program's (`program_titles`), and the owner's
    #: sentences whose days a text named without their limit and are not on the image
    program_titled: list[int] = field(default_factory=list)
    days_left_out: dict[int, list[str]] = field(default_factory=dict)
    #: of a slide whose correction was only for its days: the first answer without those texts, to
    #: draw when the compositor refuses the corrected one, which it would have drawn
    spare: LayerResult | None = None


# -- the tool -----------------------------------------------------------------------------

_LAYOUTS = [layout.value for layout in LayoutId]
_ANCHORS = [
    "none",
    "top_left",
    "top_right",
    "bottom_left",
    "bottom_right",
    "top_center",
    "bottom_center",
    "top",
    "bottom",
]


def _slide_properties(info_kinds: Sequence[str], priced_ids: Sequence[str] = ()) -> dict[str, Any]:
    icon_ids = ["none", *catalog()["layouts"]["highlight_circle"]["icon_ids"]]
    return {
        "position": {"type": "integer", "description": "La posición de la imagen (0, 1…)."},
        "foto": {
            "type": "object",
            "description": "Lo que ves en la foto, ANTES de elegir el diseño.",
            "properties": {
                "subject_box": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "[x0, y0, x1, y1] en fracciones de 0 a 1, redondeadas a "
                    "0,05: el rectángulo del producto, la persona o el plato que no se tapa.",
                },
                "logo_in_photo": {"type": "boolean"},
                "base_has_invented_text": {"type": "boolean"},
            },
            "required": ["subject_box", "logo_in_photo", "base_has_invented_text"],
            "additionalProperties": False,
        },
        "layout_id": {"type": "string", "enum": _LAYOUTS},
        "anchor": {"type": "string", "enum": _ANCHORS},
        "container_color": {"type": "string", "enum": ["none", "surface", "accent"]},
        "accent_word": {
            "type": "integer",
            "description": "Índice (desde 0) de UNA palabra del título en color de acento, o -1.",
        },
        "title": {"type": "string"},
        "subtitle": {"type": "string", "description": "Vacío si no lleva."},
        "call_phrase": {"type": "string", "description": "Vacío si no lleva."},
        "info_blocks": {
            "type": "array",
            "items": {"type": "string", "enum": list(info_kinds) or ["none"]},
            "description": "Solo en info_card o brand_fill: tipos de la lista de datos "
            "guardados, en orden. En cualquier otro diseño, lista vacía."
            if info_kinds
            else "Esta pieza no lleva bloques de datos: lista vacía.",
        },
        "price_product_id": {
            "type": "string",
            # capa-v3: only the products WITH a stored price can be chosen at all
            "enum": ["", *priced_ids],
            "description": "El id de un producto con precio (solo en plate o band), o vacío."
            if priced_ids
            else "Ningún producto tiene precio guardado: vacío.",
        },
        "highlight_kind": {"type": "string", "enum": ["none", "icon", "word", "photo"]},
        "highlight_icon_id": {"type": "string", "enum": icon_ids},
        "highlight_word": {"type": "string"},
    }


def layer_tool(info_kinds: Sequence[str], priced_ids: Sequence[str] = ()) -> dict[str, Any]:
    slide = {
        "type": "object",
        "properties": _slide_properties(info_kinds, priced_ids),
        "additionalProperties": False,
    }
    slide["required"] = list(slide["properties"])
    return strict_tool(
        LAYER_TOOL,
        "Entrega la capa de texto de cada imagen: primero lo que ves en la foto, después el "
        "diseño del catálogo, sus parámetros y los textos.",
        {"slides": {"type": "array", "items": slide}},
    )


# -- the prompt ---------------------------------------------------------------------------

SYSTEM = """\
Escribes la capa de texto de las publicaciones de pequeños negocios (comida, tiendas, \
inmobiliarias, viajes) de Colombia, Venezuela y Uruguay. Ves la foto y eliges UN diseño de \
un catálogo cerrado; después escribes textos cortos. Un programa compone la imagen final: \
tú no decides colores, tamaños, tipografías ni posiciones en píxeles. Entregas todo con la \
herramienta escribir_capa, una sola vez, con un elemento por imagen.

Primero mira la foto y reporta:
- subject_box: el rectángulo [x0, y0, x1, y1] (fracciones de 0 a 1, redondeadas a 0,05) \
del producto, el plato o la persona: lo que el texto NO puede tapar. Si hay varios, la unión.
- logo_in_photo: true solo si la foto ya muestra el logo real del negocio.
- base_has_invented_text: true si la foto trae letras, palabras, números, botones, \
etiquetas o un logo que no son del producto real ni del logo entregado (letras sin \
sentido, carteles inventados). Si la foto es del dueño, siempre false.

Después elige el diseño (layout_id) según la foto:
- plate (texto en recuadro): hay una zona tranquila (pared lisa, cielo, mesa vacía, fondo \
desenfocado) en una esquina o un borde, de ~45 % del ancho y ~25 % del alto, que no toca \
el sujeto. anchor: top_left, top_right, bottom_left, bottom_right, top_center o \
bottom_center (donde está esa zona). No lo uses si el sujeto llena el cuadro o está en el \
centro sin esquina libre.
- scrim (texto sobre sombra): la mitad de abajo o de arriba es de poca importancia y el \
sujeto termina antes del 55 % del alto (anchor bottom: subject_box y1 <= 0,55; anchor top: \
y0 >= 0,45). Títulos cortos, sin precio. Sin container_color ni accent_word.
- band (franja de color): no hay zona tranquila, el sujeto llena el cuadro, el texto es \
largo o hace falta precio. anchor: top o bottom (el borde más lejos del sujeto). Es la \
opción segura.
- brand_fill (fondo de color, sin foto): un aviso o una frase sin producto que mostrar; \
el cierre de un carrusel.
- info_card (datos del negocio): la pieza es para mostrar datos guardados (dónde, horario, \
formas de pago, lo más pedido, pedidos). Si la publicación trata de esos datos (dónde \
estamos, el horario, cómo pagar, cómo pedir) y el negocio los guardó, elige info_card con \
esos bloques, aunque la foto permita otro diseño.
- photo_only (solo la foto): solo en una diapositiva de desarrollo de carrusel donde la \
foto cuenta todo.
- highlight_circle: solo portadas e íconos de historias destacadas.

Parámetros: container_color "surface" o "accent" (en plate, band, info_card y brand_fill; \
"none" en los demás); accent_word: el índice de una palabra del título que va en color de \
acento, o -1 (nunca en scrim ni photo_only); anchor "none" donde el diseño no lleva.

Cómo escribir:
- El título dice qué gana el cliente o qué es el producto («Tu shawarma, al momento»), \
nunca una etiqueta: prohibido como título completo «Ubicación», «Horario», «Métodos de \
pago», «Productos», «Promoción», «Información», «Menú».
- Trata al cliente de tú («Pídelo», «Te esperamos»); nunca vos ni usted.
- Español neutro, sin anglicismos ni modismos de un solo país; sin emojis, sin «#», sin \
palabras en MAYÚSCULAS sostenidas; a lo sumo un «¡…!» en toda la pieza.
- NINGÚN dato en el texto libre: ni precios, ni símbolos de moneda, ni teléfonos, ni horas, \
ni direcciones. Esos datos entran solo por info_blocks (eliges el tipo; el valor sale de \
lo que el negocio guardó) y por price_product_id (eliges el producto; el precio lo pone \
el catálogo).
- No escribas días, horarios, descuentos, «gratis», domicilios ni promociones (como 2x1) \
si no aparecen en «De qué trata la publicación». Si el negocio no los guardó, no existen.
- call_phrase es una invitación en forma de frase («Pídelo por WhatsApp», «Te esperamos \
hoy»), no la etiqueta de un botón. Vacío si no aporta.
- No repitas el nombre del negocio: el logo ya va en la pieza.
- La tabla de diseños de abajo dice, para esta pieza, qué textos lleva cada diseño, su \
largo ideal y su máximo, si lleva bloques de datos y si lleva precio. Lo que la tabla no \
da, va vacío. Escribe corto. El largo ideal es un tope cómodo y el máximo es el límite; \
si lo dices en menos palabras, mejor."""


def effective_request(request: LayerRequest) -> LayerRequest:
    """A «Información de tu negocio» piece with no saved data could never be valid
    (`info_card` needs at least one block, and none could be offered): it is written as
    «Otra idea» instead, and logged."""
    if request.piece_type == BUSINESS_INFO and not _offered_kinds(request):
        logger.info("business_info without saved data: written as free_idea")
        return replace(request, piece_type=FREE_IDEA)
    return request


def _printing_price(layouts: Sequence[str]) -> tuple[str, ...]:
    return tuple(layout for layout in layouts if catalog()["layouts"][layout]["price"])


def _coverage(request: LayerRequest) -> tuple[str, ...]:
    """A single image's layouts (catalog §3); with a price, only those that print it, so a
    priced piece never comes out without it (B5)."""
    allowed = _COVERAGE.get(request.piece_type, _COVERAGE[FREE_IDEA])
    return _printing_price(allowed) if price_required(request) else allowed


def _allowed_layouts(request: LayerRequest) -> list[str]:
    """The layouts this piece may take, in the catalog's order (carousel: every role's)."""
    if request.is_carousel:
        wanted = {layout for role in catalog()["carousel_roles"].values() for layout in role}
    else:
        wanted = set(_coverage(request))
    return [layout for layout in catalog()["layouts"] if layout in wanted]


def _offered_kinds(request: LayerRequest) -> list[InfoKind]:
    """The data blocks the piece may be offered: those whose value fits the smallest limit
    among its layouts (a longer one would fail the layer). Claim checks read every value."""
    limits = [
        layout["info_value"][request.format][0]
        for layout_id in _allowed_layouts(request)
        if request.format in (layout := catalog()["layouts"][layout_id]).get("info_value", {})
    ]
    return request.facts.available(min(limits, default=None))


def _ideal(limit: int) -> int:
    """The length to write to: two thirds of the slot's maximum."""
    return max(8, (limit * 2) // 3)


def _blocks_max(request: LayerRequest, layout_id: str, bounds: dict[str, int]) -> str:
    """The most data blocks that apply: an `info_card` drawn over a photo keeps a photo
    strip and takes fewer (`max_with_photo`, the schema's rule); mixed slides show both."""
    if layout_id != "info_card":
        return str(bounds["max"])
    photos = {slide.photo is not None for slide in request.slides}
    if photos == {True}:
        return str(bounds["max_with_photo"])
    if photos == {False}:
        return str(bounds["max"])
    return f"{bounds['max_with_photo']} con foto, {bounds['max']} sin foto"


def _limits_text(request: LayerRequest) -> str:
    """capa-v3: the per-piece slot table — for each layout this piece may take, which texts
    it has (ideal length and maximum), whether it takes data blocks and a price, and its own
    rule, so a field a layout does not take reads «vacío» (CAPA-002's repairs)."""
    fmt = request.format
    kinds = {k.value for k in _offered_kinds(request)}
    priced = any(p.has_price for p in request.products)
    lines = []
    for layout_id in _allowed_layouts(request):
        layout = catalog()["layouts"][layout_id]
        if fmt not in layout["formats"]:
            continue
        parts = []
        for slot in ("title", "subtitle", "call_phrase"):
            limit = (
                title_limit(layout_id, fmt, request.title_font)
                if slot == "title"
                else (layout["slots"].get(slot) or {}).get(fmt)
            )
            parts.append(
                f"{slot} ideal {_ideal(limit[0])}, máx. {limit[0]}" if limit else f"{slot} vacío"
            )
        offered = [k for k in layout.get("info_kinds") or [] if k in kinds]
        if layout.get("info_blocks") and offered:
            bounds = layout["info_blocks"][fmt]
            parts.append(
                f"info_blocks {bounds['min']}-{_blocks_max(request, layout_id, bounds)} "
                f"({', '.join(offered)})"
            )
        else:
            parts.append("info_blocks vacío")
        parts.append("precio sí" if layout["price"] and priced else "price_product_id vacío")
        if layout_id == "band" and fmt == "1:1":
            parts.append("en 1:1 subtitle O call_phrase, nunca los dos")
        lines.append(f"- {layout_id}: {'; '.join(parts)}")
    return "\n".join(lines)


def _coverage_text(request: LayerRequest) -> str:
    if request.is_carousel:
        roles = catalog()["carousel_roles"]
        return (
            "Es un carrusel de {n} imágenes, en orden. La 1 es la portada (título que da ganas "
            "de deslizar, sin datos: {cover}); las del medio son desarrollo (un producto, un paso "
            "o un dato por imagen, título corto: {body}); la última es el cierre (la invitación y "
            "cómo pedir: {closing}). Paleta y container_color iguales en todas."
        ).format(
            n=request.count,
            cover=", ".join(roles["cover"]),
            body=", ".join(roles["body"]),
            closing=", ".join(roles["closing"]),
        )
    allowed = _coverage(request)
    text = f"Es una sola imagen. Diseños posibles, del preferido al último: {', '.join(allowed)}."
    if request.piece_type == BUSINESS_INFO:
        text += " Es «Información de tu negocio»: info_card con los datos guardados."
    elif request.piece_type == FREE_IDEA and _offered_kinds(request):
        text += (
            " Si la publicación trata de los datos guardados del negocio, info_card; si es un "
            "aviso sin producto que mostrar, brand_fill."
        )
    return text


def _facts_text(request: LayerRequest) -> str:
    kinds = _offered_kinds(request)
    labels = catalog()["info_blocks"]
    data = (
        "\n".join(f"- {k.value}: «{labels[k.value]['label']}»" for k in kinds)
        if kinds
        else "- (el negocio no tiene datos guardados: no uses info_blocks)"
    )
    # capa-v3: a product without a stored price has no id here — it cannot be a price ref
    products = (
        "\n".join(
            f"- {p.product_id}: {p.name} (tiene precio)"
            if p.has_price
            else f"- {p.name} (sin precio guardado: no se puede poner precio)"
            for p in request.products
        )
        if request.products
        else "- (ninguno: price_product_id vacío)"
    )
    return f"Datos guardados del negocio que puedes mostrar:\n{data}\n\nProductos:\n{products}"


def _brief_text(request: LayerRequest) -> str:
    rows = [
        ("Negocio", request.brand_name),
        ("De qué trata la publicación", request.topic),
        ("Escena pedida", request.scene),
        ("Gancho del texto de la publicación", request.hook),
        ("Invitación del texto de la publicación", request.cta),
        ("Tono de la marca", request.tone),
    ]
    return "\n".join(f"- {name}: {value}" for name, value in rows if value and value.strip())


def _instructions(request: LayerRequest) -> str:
    positions = ", ".join(
        f"{s.position}{' (sin foto)' if s.photo is None else ''}"
        f"{' (foto del dueño)' if s.owner_photo else ''}"
        for s in request.slides
    )
    return (
        f"Formato: {request.format}. Imágenes, en el orden de arriba: {positions}.\n\n"
        f"{_coverage_text(request)}\n\nDiseños de esta pieza en {request.format}:\n"
        f"{_limits_text(request)}\n\n{_facts_text(request)}\n\n"
        f"La publicación:\n{_brief_text(request)}\n\n"
        + (f"Corrección:\n{request.rewrite_note}\n\n" if request.rewrite_note else "")
        + f"Entrega la capa con {LAYER_TOOL}."
    )


def _image_block(slide: SlideInput) -> dict[str, Any]:
    assert slide.photo is not None
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": slide.content_type,
            "data": base64.standard_b64encode(slide.photo).decode("ascii"),
        },
    }


# -- answer → LayerSpec -------------------------------------------------------------------


def _role(position: int, count: int) -> CarouselRole:
    if position == 0:
        return CarouselRole.COVER
    return CarouselRole.CLOSING if position == count - 1 else CarouselRole.BODY


def _text(value: object) -> str | None:
    text = " ".join(str(value or "").split())
    return text or None


#: What a free text may not promise unless the piece's context states it: the claim types and
#: their tables live in `qualify_creative.layer_spec.text_rules` (REGLAS-001, measured on
#: `packages/api/evals/capa_texto/reglas_set.json`).
_CLAIM_NAMES = {
    "day": "a day",
    "every_day": "every day",
    "hours": "opening hours",
    "closure": "a closure",
    "discount": "a discount",
    "free": "something free",
    "delivery": "delivery",
    "promotion": "a promotion",
    "novelty": "a novelty",
    "times": "a time or opening hours",
    "address": "an address",
}


def unsupported_claims(text: str, request: LayerRequest) -> list[str]:
    """What `text` promises — a day, every day, opening hours, a closure, a discount,
    something free, delivery, a promotion, a novelty, a time, an address — that the piece's
    context does not state with the same type (days: the same days): «De qué trata la
    publicación» (topic and scene), the approved hook and invitation, the saved business
    data. A product name is
    never a claim nor support for one: «Tu Combo Domingo» is no schedule, and a product named
    «Combo Domingo» does not let «Este domingo te esperamos» pass."""
    claims = claims_in(text, product_names=[p.name for p in request.products])
    if not claims.types:
        return []
    facts = request.facts
    support = ContextSupport.of(
        [
            request.topic,
            request.scene,
            request.hook,
            request.cta,
            *(facts.value(kind) or "" for kind in InfoKind if kind is not InfoKind.HOURS),
        ],
        saved_hours=facts.value(InfoKind.HOURS),
    )
    # quote the words that make the claim, not the whole text (the repair turn rewrites them)
    return [
        f"«{words}» ({_CLAIM_NAMES.get(kind, kind)}) is not in the brief or the saved data"
        for kind, words in support.unsupported(claims)
    ]


_SLOTS = ("title", "subtitle", "call_phrase")


def days_without_their_limit(
    raw: Mapping[str, Any], request: LayerRequest
) -> dict[str, list[LostLimit]]:
    """The texts of an answer, by slot, that name a day of the owner's and not the hour nor the
    last day that they wrote with it, when nothing else on the image says it (m-25397970)."""
    texts = {slot: text for slot in _SLOTS if (text := _text(raw.get(slot)))}
    shown = InfoKind.HOURS.value in (raw.get("info_blocks") or ())
    owner = sentences_in(request.topic)
    found = {
        slot: lost_limits(
            text,
            owner,
            beside=[other for name, other in texts.items() if name != slot],
            hours_shown=(request.facts.value(InfoKind.HOURS) or "") if shown else "",
            names=_names(request),
        )
        for slot, text in texts.items()
    }
    return {slot: lost for slot, lost in found.items() if lost}


def _names(request: LayerRequest) -> list[str]:
    """The names that may have a day in them, which is no day there: «Café Domingo»."""
    address = request.facts.value(InfoKind.LOCATION) or ""
    return [request.brand_name, address, *(product.name for product in request.products)]


def _day_problem(lost: LostLimit) -> str:
    what = f"it says «{lost.said}» without the limit in «{lost.sentence}»"
    if lost.dated:
        return f"{what}: say that last day as it is there, or name no day here"
    return f"{what}: an hour never goes in a free text, so name no day here"


def spec_from_answer(raw: dict[str, Any], request: LayerRequest, slide: SlideInput) -> LayerSpec:
    """One slide of the tool's answer → a validated `LayerSpec`. Raises `ValueError` (a
    `ValidationError` included) naming every broken rule."""
    layout = str(raw.get("layout_id") or "")
    problems: list[str] = []
    allowed = (
        catalog()["carousel_roles"][_role(slide.position, request.count).value]
        if request.is_carousel
        else _coverage(request)
    )
    if request.is_carousel and price_slots(request) == (slide.position,):
        allowed = _printing_price(allowed)  # the one slide that can carry the price (B5)
    if layout not in allowed:
        problems.append(f"{layout} is not one of {', '.join(allowed)} for this image")
    info_blocks = []
    for kind_value in raw.get("info_blocks") or []:
        if kind_value == "none":
            continue
        try:
            kind = InfoKind(kind_value)
        except ValueError:
            problems.append(f"unknown info block {kind_value}")
            continue
        value = request.facts.value(kind)
        if value is None:
            problems.append(f"the business has no saved {kind.value}")
            continue
        info_blocks.append(
            {
                "kind": kind.value,
                "label": catalog()["info_blocks"][kind.value]["label"],
                "value": value,
            }
        )
    price_ref = None
    product_id = str(raw.get("price_product_id") or "").strip()
    priced = [str(p.product_id) for p in request.products if p.has_price]
    if product_id:
        if product_id not in priced:
            problems.append(
                f"{product_id} is not the price of this piece"
                if request.price_line.strip()
                else f"{product_id} is not a catalog product with a price"
            )
        else:
            price_ref = {"product_id": product_id}
    if price_ref is not None and price_required(request):
        slots = price_slots(request)
        if slide.position not in slots:
            # catalog §4/§6: in a carousel the price goes on a development slide, once
            problems.append(
                "the price goes on a development image, never on the cover nor the closing: "
                "leave price_product_id empty here"
            )
            price_ref = None
    highlight = None
    kind = raw.get("highlight_kind")
    if kind and kind != "none":
        highlight = {
            "kind": kind,
            "icon_id": raw.get("highlight_icon_id")
            if raw.get("highlight_icon_id") not in (None, "", "none")
            else None,
            "word": _text(raw.get("highlight_word")),
        }
    photo = raw.get("foto") if slide.photo is not None else None
    try:  # a malformed answer goes to the repair turn, never drops the other layers
        if photo is not None and slide.owner_photo:
            photo = {**photo, "base_has_invented_text": False}
        if photo is not None:
            box = [round(float(v) * 20) / 20 for v in photo["subject_box"]]
            photo = {**photo, "subject_box": box}
        accent = raw.get("accent_word")
        accent = None if accent in (None, -1) else int(accent)
    except (TypeError, KeyError, ValueError, AttributeError) as exc:
        raise ValueError(f"malformed answer: {type(exc).__name__}: {exc}") from exc
    for slot in _SLOTS:
        text = _text(raw.get(slot))
        if text:
            problems.extend(f"{slot}: {p}" for p in unsupported_claims(text, request))
    title = _text(raw.get("title"))
    if title and is_script_family(request.title_font) and layout in catalog()["layouts"]:
        # 2026-11-15: a script title face fits fewer characters (the render refuses more);
        # the spec cannot see the brand's font, so the stage checks it here
        limit = title_limit(layout, request.format, request.title_font)
        if limit and len(title) > limit[0]:
            problems.append(
                f"title: {len(title)} characters, at most {limit[0]} with the brand's "
                f"script title font"
            )
    fields: dict[str, Any] = {
        "spec_version": SPEC_VERSION,
        "layout_id": layout,
        "layout_version": LAYOUT_VERSION,
        "format": request.format,
        "photo": photo,
        "anchor": None if raw.get("anchor") in (None, "", "none") else raw["anchor"],
        "container_color": None
        if raw.get("container_color") in (None, "", "none")
        else raw["container_color"],
        "accent_word": accent,
        "title": _text(raw.get("title")),
        "subtitle": _text(raw.get("subtitle")),
        "call_phrase": _text(raw.get("call_phrase")),
        "info_blocks": info_blocks,
        "price_ref": price_ref,
        "highlight_content": highlight,
        "photo_strip": layout == "info_card" and slide.photo is not None,
        "carousel": {
            "role": _role(slide.position, request.count).value,
            "index": slide.position,
            "count": request.count,
        }
        if request.is_carousel
        else None,
    }
    try:
        spec = LayerSpec.model_validate(fields)
    except ValidationError as exc:
        problems.extend(str(e["msg"]).removeprefix("Value error, ") for e in exc.errors())
        raise ValueError("; ".join(problems)) from exc
    if problems:
        raise ValueError("; ".join(problems))
    return spec


def _leaner(
    raw: Mapping[str, Any], request: LayerRequest, slide: SlideInput
) -> tuple[LayerSpec, bool] | None:
    """An answer with fewer texts, and whether its title is now one of the program's. First without
    those that name a day without its limit (`days_without_their_limit`); if it is still broken,
    without the invitation phrase and then the subtitle (catalog §1.7: the title is never dropped).
    None when even that fails."""
    attempt = dict(raw)
    titles = [str(raw.get("title") or "")]
    for slot in (None, "call_phrase", "subtitle"):
        attempt |= {slot: ""} if slot else {}
        while lost := days_without_their_limit(attempt, request):
            attempt |= dict.fromkeys(lost, "")
            if "title" in lost:
                titles = []
        for title in titles or _titles_as_short(str(raw["title"]), attempt, request):
            fields = {**attempt, "title": title, **({} if titles else {"accent_word": -1})}
            try:
                return spec_from_answer(fields, request, slide), not titles
            except ValueError:
                continue
    return None


def _titles_as_short(own: str, raw: Mapping[str, Any], request: LayerRequest) -> list[str]:
    """The program's titles for an answer that fit where its `own` did."""
    product = request.products[0].name if len(request.products) == 1 else ""
    beside = [str(raw.get(slot) or "") for slot in _SLOTS]

    def size(title: str) -> tuple[int, int]:
        return len(title), max(map(len, title.split()), default=0)

    most = [max(sizes) for sizes in zip(size(own), size(PROGRAM_TITLE), strict=True)]
    return [
        title
        for title in program_titles(product, request.brand_name, beside)
        if all(a <= b for a, b in zip(size(title), most, strict=True))
    ]


def _still_lost(spec: LayerSpec, lost: Iterable[LostLimit]) -> list[str]:
    """The owner's sentences whose limit the drawn layer does not say: after the repair it may."""
    texts = [text for slot in _SLOTS if (text := getattr(spec, slot))]
    shown = next((b.value for b in spec.info_blocks if b.kind is InfoKind.HOURS), "")
    return list(
        dict.fromkeys(
            one.sentence
            for one in lost
            if lost_limits(one.said, [one.sentence], beside=texts, hours_shown=shown)
        )
    )


def _corrected(
    raw: dict[str, Any], request: LayerRequest, slide: SlideInput, first: LayerSpec
) -> LayerSpec | None:
    """A slide whose correction was only for its days: None unless it passes all that the first
    answer passed, with the piece's price where it was, and says no day without its limit."""
    try:
        spec = spec_from_answer(raw, request, slide)
    except ValueError:
        return None
    if spec.price_ref != first.price_ref or days_without_their_limit(raw, request):
        return None
    return spec


# -- the call -----------------------------------------------------------------------------


def _answer_slides(response: Any) -> tuple[Any, list[dict[str, Any]]] | None:
    calls = [u for u in tool_uses(response) if u.name == LAYER_TOOL]
    if not calls:
        return None
    payload = calls[0].input or {}
    slides = payload.get("slides") if isinstance(payload, dict) else None
    return calls[0], [s for s in slides or [] if isinstance(s, dict)]


def _layer_client(api_key: str) -> Any:
    """The SDK's retries know nothing of a deadline: the interceptor does them instead."""
    return default_client(api_key).with_options(max_retries=0)


@observability.traced("capa de texto", tags=("creative", "image_pipeline"))
def write_layers(
    request: LayerRequest,
    *,
    api_key: str,
    config: ModelConfig = LAYER_MODEL,
    client_factory: ClientFactory | None = None,
    budget: DollarMeter | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> LayerResult:
    """One call for the piece's images → a `LayerSpec` per position (see the module
    docstring), all inside `LAYER_DEADLINE_SECONDS`. Raises `LayerError` when there is no
    answer at all, and the SDK's error when the first answer never arrives."""
    import anthropic  # noqa: PLC0415 — lazy: optional dependency

    request = effective_request(request)
    for slide in request.slides:
        if slide.photo is not None and len(slide.photo) > MAX_IMAGE_BYTES:
            raise LayerError(f"the photo of position {slide.position} is over 5 MB")
    deadline = Deadline(LAYER_DEADLINE_SECONDS, LAYER_ATTEMPT_SECONDS, clock=clock, sleep=sleep)
    client = (client_factory or _layer_client)(api_key)
    meter = Meter(config)
    if budget is None:  # the stage passes ONE meter for the whole piece (layer_run)
        budget = DollarMeter(LAYER_BUDGET_USD)
    attribution = Attribution(
        tenant_id=request.tenant_id,
        brand_id=request.brand_id,
        feature=FEATURE,
        prompt_version=LAYER_PROMPT_VERSION,
    )
    # capa-v3: a piece whose layouts take no data blocks is offered none; only products
    # with a stored price can be a price reference
    takes_blocks = any(
        catalog()["layouts"][layout].get("info_blocks") for layout in _allowed_layouts(request)
    )
    kinds = [k.value for k in _offered_kinds(request)] if takes_blocks else []
    priced = [str(p.product_id) for p in request.products if p.has_price]
    tool = layer_tool(kinds, priced)
    content: list[dict[str, Any]] = []
    for slide in request.slides:
        if slide.photo is not None:
            content.append({"type": "text", "text": f"Imagen {slide.position}:"})
            content.append(_image_block(slide))
    content.append({"type": "text", "text": _instructions(request)})
    messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
    from qualify_api.creative.image_pipeline.base import image_size  # noqa: PLC0415

    photo_tokens = sum(
        image_tokens(*(image_size(s.photo) or (None, None)))
        for s in request.slides
        if s.photo is not None
    )
    text_chars = len(SYSTEM) + len(_instructions(request)) + len(str(tool))
    # the request's input bound: photos by the vision rule, text at ~2 chars per token
    # (Spanish, conservative), and each later turn grows it by what it actually added
    bound = {"tokens": photo_tokens + text_chars // 2 + FRAMING_TOKENS}

    def grow(response: Any, user_text: str) -> None:
        """A nudge or repair turn re-sends the previous answer (its real output tokens,
        thinking included) and our short message."""
        usage = getattr(response, "usage", None)
        added = int(getattr(usage, "output_tokens", 0) or 0)
        bound["tokens"] += added + len(user_text) // 2 + 100

    def turn() -> Any:
        try:
            return create_turn(
                client,
                config,
                meter,
                system=SYSTEM,
                messages=messages,
                tools=[tool],
                tool_choice=forced_or_auto(config, LAYER_TOOL),
                max_tokens=MAX_OUTPUT_TOKENS,
                attribution=attribution,
                budget=budget,
                input_ceiling=bound["tokens"],
                deadline=deadline,
            )
        except ClaudeToolError as exc:
            raise LayerError(str(exc), stats=exc.stats or meter.stats()) from exc

    response = turn()
    answer = _answer_slides(response)
    if answer is None and not request.once and deadline.left() >= LAYER_MIN_TURN_SECONDS:
        nudge = f"Entrega la capa con {LAYER_TOOL}."
        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": nudge})
        grow(response, nudge)
        response = turn()
        answer = _answer_slides(response)
    if answer is None:
        raise LayerError(f"{config.model_id} did not call {LAYER_TOOL}", stats=meter.stats())
    meter.tool_calls += 1
    use, raws = answer
    by_position = {s.position: s for s in request.slides}
    raw_of: dict[int, dict[str, Any]] = {}
    for raw in raws:
        position = raw.get("position")
        if isinstance(position, int) and position in by_position and position not in raw_of:
            raw_of[position] = raw
    result = LayerResult(specs={}, invented_text=[], failed={}, stats=None)
    broken: dict[int, str] = {}
    named: dict[int, list[LostLimit]] = {}  # the days without their limit
    for position, slide in by_position.items():
        raw = raw_of.get(position)
        if raw is None:
            broken[position] = "no layer for this image"
            continue
        try:
            result.specs[position] = spec_from_answer(raw, request, slide)
        except ValueError as exc:
            broken[position] = str(exc)
    if not request.rewrite_note:  # a rewrite sees a few images: the compositor checks the piece
        priced_now = {p for p, spec in result.specs.items() if spec.price_ref is not None}
        for position, why in piece_price_problems(request, priced_now, set(raw_of)).items():
            result.specs.pop(position, None)
            broken[position] = f"{broken[position]}; {why}" if position in broken else why
    # what nothing else is wrong with comes out even if its correction does not, without those texts
    first = dict(result.specs)
    spare = LayerResult(specs={}, invented_text=[], failed={}, stats=None)
    only_days = not broken
    for position, raw in raw_of.items():
        if not (lost := days_without_their_limit(raw, request)):
            continue
        named[position] = [one for some in lost.values() for one in some]
        why = "; ".join(f"{s}: {_day_problem(one)}" for s, some in lost.items() for one in some)
        broken[position] = f"{broken[position]}; {why}" if position in broken else why
        if position in first and (leaner := _leaner(raw, request, by_position[position])):
            spare.specs[position], titled = leaner
            spare.program_titled += [position] if titled else []
    if broken:
        repaired = None
        turns = 1
        if only_days:  # a correction that the piece could do without never takes its rewrite's
            worst = worst_turn_usd(config.model_id, bound["tokens"], MAX_OUTPUT_TOKENS)
            turns = int(worst is not None and budget.remaining_usd >= 2 * worst)
        if turns and not request.once and deadline.left() >= LAYER_MIN_TURN_SECONDS:
            result.repairs = 1
            repair = (
                "Corrige SOLO estas imágenes y vuelve a entregar la capa completa con "
                f"{LAYER_TOOL}:\n"
                + "\n".join(f"- imagen {p}: {why}" for p, why in sorted(broken.items()))
            )
            grow(response, repair)
            messages.append({"role": "assistant", "content": response.content})
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": use.id,
                            "is_error": True,
                            "content": repair,
                        }
                    ],
                }
            )
            try:
                repaired = _answer_slides(turn())
            except (LayerError, anthropic.APIError) as exc:  # the first answer still counts
                logger.warning("layer repair failed: %s", exc)
        fixed = {
            r.get("position"): r
            for r in (repaired[1] if repaired else [])
            if isinstance(r.get("position"), int)
        }
        for position, why in broken.items():
            slide = by_position[position]
            raw = fixed.get(position)
            if position in spare.specs:
                again = _corrected(raw, request, slide, first[position]) if raw else None
                result.specs[position] = again or spare.specs[position]
                if again is None:
                    spare.specs.pop(position)
                    if position in spare.program_titled:
                        spare.program_titled.remove(position)
                        result.program_titled.append(position)
                continue
            raw = raw or raw_of.get(position)
            spec = None
            if raw is not None:
                lost = days_without_their_limit(raw, request)
                named[position] = [
                    *named.get(position, ()),
                    *(one for some in lost.values() for one in some),
                ]
                try:
                    spec = spec_from_answer(raw, request, slide)
                except ValueError as exc:
                    why = str(exc)
                if (spec is None or lost) and (leaner := _leaner(raw, request, slide)):
                    spec, titled = leaner
                    result.program_titled += [position] if titled else []
            if spec is None:
                result.failed[position] = why[:500]
            else:
                result.specs[position] = spec
    result.invented_text = sorted(
        position
        for position, spec in result.specs.items()
        if spec.photo is not None
        and spec.photo.base_has_invented_text
        and not by_position[position].owner_photo
    )
    for of in (result, spare):
        of.days_left_out = {
            position: left
            for position, spec in of.specs.items()
            if (left := _still_lost(spec, named.get(position, ())))
        }
    result.spare = spare if spare.specs else None
    result.stats = meter.stats()
    return result


__all__ = [
    "BUSINESS_INFO",
    "CAROUSEL",
    "FEATURE",
    "FREE_IDEA",
    "LAYER_MODEL",
    "LAYER_PIPELINE_VERSION",
    "LAYER_PROMPT_VERSION",
    "LAYER_SWITCH_ENV",
    "PRODUCT_PROMOTION",
    "BusinessFacts",
    "CatalogProduct",
    "LayerError",
    "LayerRequest",
    "LayerResult",
    "SlideInput",
    "layer_enabled",
    "layer_tool",
    "spec_from_answer",
    "write_layers",
]

#: For the caller's type hints: what builds a `LayerResult` from a request.
LayerWriter = Callable[..., LayerResult]  # (request, *, budget) -> result
