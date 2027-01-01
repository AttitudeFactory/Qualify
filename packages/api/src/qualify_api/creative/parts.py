"""A video by parts (ADR 44, VE-08 m-24921065): its plan from a reel's analysis, its parts
as child drafts, and «Crear otra versión» of one part.

- `plan_from_analysis` is pure given `extend_on` (with `extend_on=None` it reads the
  «Sigue a la anterior» switch, `QUALIFY_PARTS_EXTEND`): the analysed cuts (`ReelAnalysis`,
  VE-04c) become 1 to `PARTS_MAX` parts of 1-10 s — the mode by who is seen (F6), short
  cuts joined (P2), a cut longer than 10 s split with `extend` (design §3), a source that
  is not 9:16 always made new (N5) — with what the owner should read about each part
  (`PartNotice`).
- `PartsService.create_parts` makes the children of a parent not made yet — every one, or
  those of `part_indexes` (m-24921081: the first, one, the ones left) — at once: briefs
  and drafts, their vistas previas charged all or nothing (`charge_many`, D7) and one
  `preview` job each, in ONE `tenant_unit_of_work` — a shortfall leaves no child and no
  charge. A child
  asks Claude nothing: its text is one of its parent's (`ContentService._inherited_copy`).
- `PartsService.regenerate_part` writes a new brief for that one part (description and
  photos; the mode stays) and regenerates it through `reject(regenerate=True)`: 1 vista
  previa at `revision + 1`, the siblings untouched, the earlier versions keep their own
  brief (`piece_versions.brief_id`).
- `check_parent_text_cap` keeps the parent's texts — the first one at creation
  (m-24921081) and each new one (Claude, paid by the platform, 0 creations) — to
  `PARENT_TEXT_DAILY_CAP` per business per day.
- `mark_parent_dirty` tells the parent's `join` run (VE-10a) that a part changed.

Seconds of video (D29, VE-21) are charged when the owner approves the whole video
(VE-10b), never here: creating parts uses only vistas previas.
"""

from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID, uuid4

from qualify_creative.adapters.byteplus_ark import billed_video_seconds
from qualify_creative.creations import CreationWeights, load_weights, weight_for
from qualify_creative.enums import ContentFormat, ContentKind
from qualify_creative.scene_plan import unroled_image_role
from qualify_creative.schemas import (
    CLIP_IMAGE_ROLES,
    CLIP_MAX_IMAGES,
    CLIP_MODE_OF_PART,
    PART_DESCRIPTION_MAX,
    PART_GENERATION_MIN_SECONDS,
    PARTS_MAX,
    ContentBrief,
    MediaInputs,
    PartNotice,
    PartRef,
    SourceSegment,
    VideoPartPlan,
)
from qualify_shared.db.session import tenant_unit_of_work
from sqlalchemy import text
from sqlalchemy.orm import Session

from qualify_api.creative.creations import PreviewCharge, summed_price
from qualify_api.creative.draft_mode import draft_state
from qualify_api.creative.fsm import (
    APPROVED,
    DRAFTING,
    FAILED,
    GENERATED,
    PUBLISHED,
    REJECTED,
    STAGED,
    DraftTrigger,
    apply_transition,
)
from qualify_api.creative.local_cap import check_local_daily_cap
from qualify_api.creative.media import PartWindowRefused
from qualify_api.creative.part_extend import (
    EXTEND_SOURCE_MIN_S,
    extend_available,
    extend_visible_cut_on,
    own_tail_seconds,
    release_next_extend,
    visible_cut,
)
from qualify_api.creative.part_join import PART_FINAL
from qualify_api.creative.pieces import top_level_piece
from qualify_api.creative.queue_dispatch import queue_enabled
from qualify_api.creative.service import (
    ContentService,
    DraftRecord,
    PostgresContentRepository,
    UnknownDraft,
)
from qualify_api.creative.video_pipeline.local import is_local_recipe
from qualify_api.creative.video_pipeline.mode_choice import (
    ModeContext,
    ModePart,
    choose_part_mode,
    edit_allowed,
    people_unclear,
)
from qualify_api.referentes.reel_analysis_types import (
    OBSERVED,
    ReelAnalysis,
    ShotAnalysis,
)

# ---------------------------------------------------------------------------
# What the owner reads (qualify-copy-es). `PartNotice` codes → their words (UI-3).

NOTICE_TEXTS: Mapping[str, str] = {
    "people_unclear": (
        "No pudimos ver bien si en esta parte aparece alguien. "
        "La crearemos de cero con las fotos de tu producto."
    ),
    "describe_it": (
        "No pudimos ver qué pasa en esta parte. Cuéntanos en una frase qué quieres que muestre."
    ),
}

#: Decided 2026-11-05: a business asks for a new text of its videos by parts at most this
#: many times a day — each is a Claude call the platform pays and costs 0 creations.
PARENT_TEXT_DAILY_CAP = 20
PARENT_TEXT_CAP_TEXT = (
    f"Hoy ya pediste {PARENT_TEXT_DAILY_CAP} textos nuevos para tu negocio. "
    f"Mañana puedes pedir otros {PARENT_TEXT_DAILY_CAP}."
)
PARTS_NEED_TEXT_TEXT = "Espera a que esté listo el texto de tu video para crear sus partes."
PARTS_UNAVAILABLE_TEXT = "Por ahora no podemos crear las partes de tu video. Inténtalo más tarde."
PARTS_EXTEND_UNAVAILABLE_TEXT = (
    "Por ahora no podemos crear una parte que siga a la anterior. "
    "Ábrela y elige otra forma antes de crear el video."
)
PARTS_LOCAL_UNAVAILABLE_TEXT = (
    "Todavía no podemos armar esta parte solo con tu grabación y sus efectos. "
    "Elige otra forma de hacerla y luego crea el video."
)
PARTS_OVER_BUDGET_TEXT = (
    "No pudimos crear las partes: tu negocio llegó a su límite de este mes. "
    "Escríbenos y lo revisamos contigo."
)


def part_label(index: int, total: int) -> str:
    """«Parte 2 de 4» — where a part sits in its video."""
    return f"Parte {index} de {total}"


def describe_part_text(index: int) -> str:
    return f"Antes de crear la parte {index}, cuéntanos qué quieres que muestre."


class PartsUnavailable(Exception):
    """The parts cannot be made now (the generation queue is off: the parent would never
    be joined again). Nothing was written."""

    def __init__(self, text: str = PARTS_UNAVAILABLE_TEXT) -> None:
        super().__init__(text)
        self.text = text


class PartsExtendUnavailable(PartsUnavailable):
    """«Sigue a la anterior» is switched off (`part_extend.extend_available`): no active
    extend may start new work."""

    reason = "extend_unavailable"

    def __init__(self) -> None:
        super().__init__(PARTS_EXTEND_UNAVAILABLE_TEXT)


#: m-25129410: the owner's line wherever a new video by parts is refused.
PARTS_VIDEO_RETIRED_TEXT = "Este tipo de video cambió. Haz uno nuevo en «Crear»."


class PartsVideoRetired(PartsUnavailable):
    """m-25129410: no NEW video by parts (`SHOT_VIDEO` parent) is made — the Clip's
    editor replaces it (`video_by_parts_retired`). Existing ones are not affected.
    Nothing was written."""

    reason = "video_by_parts_retired"

    def __init__(self) -> None:
        super().__init__(PARTS_VIDEO_RETIRED_TEXT)


def video_by_parts_retired() -> bool:
    """m-25129410: whether new videos by parts are retired — the ONE place that decides,
    for the server and the screens. Both switches on: `QUALIFY_CLIP_EDITOR` (read as the
    screen reads it, `clip_editor_switch_on`) and `QUALIFY_CLIP_AI_PARTS`. With
    either off the list of parts is still the only way to make one. Read now."""
    from qualify_api.creative.video_pipeline.ai_parts import (  # noqa: PLC0415
        clip_ai_parts_on,
        clip_editor_switch_on,
    )

    return clip_editor_switch_on(os.environ.get("QUALIFY_CLIP_EDITOR")) and clip_ai_parts_on()


def refuse_new_video_by_parts() -> None:
    """`PartsVideoRetired` when `video_by_parts_retired`: before a new parent is written."""
    if video_by_parts_retired():
        raise PartsVideoRetired()


class PartsLocalUnavailable(PartsUnavailable):
    """EF-02: a «Tu video, con efectos» part (`local`) could not be produced. Not raised
    since EF-06 makes `local` parts (`video_pipeline.local`); kept so a stored refusal
    (`local_unavailable`) and its callers still read."""

    reason = "local_unavailable"

    def __init__(self) -> None:
        super().__init__(PARTS_LOCAL_UNAVAILABLE_TEXT)


class PartsSourceInvalid(PartsUnavailable):
    """A claimed split cannot be proved from this tenant's original analysis."""

    reason = "extend_invalid"

    def __init__(self) -> None:
        super().__init__(
            "No pudimos comprobar cómo se dividió el video original. Vuelve a elegir sus partes."
        )


class ParentTextMissing(Exception):
    """The parent has no text that passed yet — its parts would have none to carry."""

    def __init__(self) -> None:
        super().__init__(PARTS_NEED_TEXT_TEXT)
        self.text = PARTS_NEED_TEXT_TEXT


class PartNeedsDescription(Exception):
    """A part the analysis could not see (`describe_it`) still has no description."""

    def __init__(self, index: int) -> None:
        self.text = describe_part_text(index)
        super().__init__(self.text)
        self.index = index


class PartRemoved(Exception):
    """m-24985192: a part the owner removed («Quitar parte») asked for by number: it is
    never made again. Nothing written."""

    reason = "removed"

    def __init__(self, index: int) -> None:
        super().__init__(f"part {index} was removed from its video")
        self.index = index


class PartNeedsPrevious(Exception):
    """m-24921081: a «Sigue a la anterior» part asked for alone while the part it
    continues is not created (nor asked for with it). Nothing written."""

    reason = "needs_previous"

    def __init__(self, index: int) -> None:
        super().__init__(f"part {index} continues part {index - 1}, which is not created")
        self.index = index


class PartsOverBudget(Exception):
    """The team's dollar cap of the brand cannot pay the parts together (N9): checked
    once on their estimated total, before anything exists."""

    def __init__(self, *, estimated_usd: Decimal, remaining_usd: Decimal) -> None:
        super().__init__(PARTS_OVER_BUDGET_TEXT)
        self.text = PARTS_OVER_BUDGET_TEXT
        self.estimated_usd = estimated_usd
        self.remaining_usd = remaining_usd


class ParentTextCapReached(Exception):
    """Criterion 7: today's new texts of this business's videos by parts are spent."""

    def __init__(self, used: int) -> None:
        super().__init__(PARENT_TEXT_CAP_TEXT)
        self.text = PARENT_TEXT_CAP_TEXT
        self.used = used


class ExtendOutOfOrder(ValueError):
    """m-24984421: an `extend` part that is first in the plan, or with cuts and not
    right after the part whose last cut it continues — an order problem, never a cut
    length one (that is `ExtendTooShort`)."""


class ExtendTooShort(ValueError):
    """Criterion 8: an `extend` part that shares the previous part's last cut is only for
    a cut of the analysis longer than 10 s (one generation cannot hold it)."""


# ---------------------------------------------------------------------------
# The plan from an analysis (pure)

#: A part of a video holds at most this many seconds (D5's per-video ceiling).
PART_MAX_SECONDS = 10
#: 9:16 within this relative tolerance (720×1280, 1080×1920, 1080×1918…).
_VERTICAL_TOLERANCE = 0.02

#: Words that assume a person's gender or age (VE-04c's prompt already forbids them, the
#: model may still slip): «un hombre» → «una persona». Never who someone is.
_PERSON_WORDS = (
    "hombre",
    "mujer",
    "chico",
    "chica",
    "muchacho",
    "muchacha",
    "niño",
    "niña",
    "señor",
    "señora",
    "joven",
    "anciano",
    "anciana",
    "abuelo",
    "abuela",
    "adolescente",
    "caballero",
    "dama",
)
_PERSON_PLURALS = (
    "hombres",
    "mujeres",
    "chicos",
    "chicas",
    "muchachos",
    "muchachas",
    "niños",
    "niñas",
    "señores",
    "señoras",
    "jóvenes",
    "ancianos",
    "ancianas",
    "abuelos",
    "abuelas",
    "adolescentes",
    "caballeros",
    "damas",
)
_ARTICLE = r"(?:(?P<art>un|una|el|la|los|las|unos|unas|dos|tres|cuatro|varios|varias)\s+)?"
_AGE_ADJECTIVES = r"(?:\s+(?:joven|jóvenes|mayor|mayores|adulto|adulta|adultos|adultas))?"
_SINGULAR = re.compile(
    rf"\b{_ARTICLE}(?P<noun>{'|'.join(_PERSON_WORDS)}){_AGE_ADJECTIVES}\b", re.IGNORECASE
)
_PLURAL = re.compile(
    rf"\b{_ARTICLE}(?P<noun>{'|'.join(_PERSON_PLURALS)}){_AGE_ADJECTIVES}\b", re.IGNORECASE
)
_PLURAL_ARTICLES = {"los": "las", "unos": "unas", "varios": "varias"}
#: Words after which a person word is still a NOUN («con jóvenes», «para niños»); after
#: any other word it qualifies the word before it («unas manos jóvenes», «un vaso chico»).
_NOUN_INTRODUCERS = frozenset(
    "a al ante como con de del e entre hacia ni o para por que sin sobre u y".split()
)
_WORD_BEFORE = re.compile(r"(\w+)\s+$")
#: Plural nouns a plural age or gender word QUALIFIES («unas manos jóvenes», «sus caras
#: adolescentes»). After any other word a bare plural is a noun, often a subject after its
#: verb («Llegan niños corriendo»), and becomes «personas».
_PLURAL_HOSTS = frozenset(
    "manos personas caras rostros pieles voces amigos amigas clientes parejas grupos "
    "figuras siluetas".split()
)


def _qualifies_previous_word(match: re.Match[str], *, plural: bool) -> bool:
    """An adjective, so dropped, not a person to rename: no article, and right after a
    word that does not introduce a noun (singular: a bare singular person noun after a
    word is never a subject in Spanish — «un vaso chico», «una persona joven»), or, for a
    plural, right after a noun it can qualify (`_PLURAL_HOSTS`)."""
    if match.group("art"):
        return False
    before = _WORD_BEFORE.search(match.string[: match.start()])
    if before is None:
        return False
    word = before.group(1).lower()
    if plural:
        return word in _PLURAL_HOSTS
    return word not in _NOUN_INTRODUCERS


def neutral_people(text_: str) -> str:
    """The description without a person's assumed gender or age: «un hombre joven
    muerde…» → «una persona muerde…», «dos mujeres» → «dos personas». Used as an
    adjective after another word, the age or gender word is dropped instead: «unas manos
    jóvenes» → «unas manos», never «unas manos personas»."""

    def cased(match: re.Match[str], words: str) -> str:
        # «Los niños…» opens a sentence as «Las personas…», not «las personas…»
        return words[:1].upper() + words[1:] if match.group(0)[:1].isupper() else words

    def singular(match: re.Match[str]) -> str:
        if _qualifies_previous_word(match, plural=False):
            return ""
        article = (match.group("art") or "").lower()
        if article in ("el", "la"):
            return cased(match, "la persona")
        return cased(match, "una persona")

    def plural(match: re.Match[str]) -> str:
        if _qualifies_previous_word(match, plural=True):
            return ""
        article = (match.group("art") or "").lower()
        article = _PLURAL_ARTICLES.get(article, article)
        return cased(match, f"{article} personas" if article else "personas")

    out = _SINGULAR.sub(singular, _PLURAL.sub(plural, text_))
    if out == text_:
        return out
    # a dropped adjective leaves a double space or a space before punctuation
    return re.sub(r"\s+([,.;:!?)])", r"\1", re.sub(r"[ \t]{2,}", " ", out)).strip()


def _observed_value(families: Mapping[str, Any], name: str) -> str:
    family = families.get(name) or {}
    if not isinstance(family, Mapping) or family.get("status") != OBSERVED:
        return ""
    value = family.get("value")
    return value.strip() if isinstance(value, str) else ""


def _with_products(value: str, products: Sequence[str]) -> str:
    """The analysis never knows the brand: its «el producto» becomes the owner's own
    product when the piece is about one."""
    name = next((p.strip() for p in products if p and p.strip()), "")
    if not name:
        return value
    value = re.sub(r"\bdel producto\b", f"de {name}", value, flags=re.IGNORECASE)
    value = re.sub(r"\bal producto\b", f"a {name}", value, flags=re.IGNORECASE)
    return re.sub(r"\b(?:el|un) producto\b", name, value, flags=re.IGNORECASE)


# m-24992913: the reel's own product («sliders de pescado») named in a cut's description
# becomes the owner's product. The noun comes from the analysis's `product` family (no new
# model call): of the cut the reel's hook happens in, else of the first cut that names one.
# Never each cut's own product: in a recipe reel those are the ingredients («Huevo y agua
# en harina» → «Manos cascan super smash» would be wrong). It is replaced only in a cut
# whose own `product` value names it too, so a word the noun shares with something else
# («deliciosa», a person) never moves.

#: Words that open a product value without being its noun (articles, numbers, quantities).
_PRODUCT_OPENERS = frozenset(
    "un una unos unas el la los las lo dos tres cuatro cinco varios varias algunos algunas "
    "muchos muchas mucho mucha otro otra otros otras su sus".split()
)
#: Containers and details: «Vaso de batido» is about the «batido», «Bolsillo de la
#: chaqueta» about the «chaqueta»; alone, they name no product of the reel.
_PRODUCT_HOLDERS = frozenset(
    "vaso vasos taza tazas plato platos bol boles cuenco cuencos bolsa bolsas caja cajas "
    "bandeja bandejas frasco frascos bote botes olla ollas estuche estuches envase envases "
    "empaque empaques recipiente recipientes jarra jarras bolsillo bolsillos puño puños "
    "cierre cierres capucha capuchas forro forros pieza piezas trozo trozos rodaja rodajas "
    "porción porciones bocado bocados detalle detalles lista listas".split()
)
#: Never a product noun of the reel (generic words; «producto» is `_with_products`').
_NOT_PRODUCT_NOUNS = (
    frozenset(
        "producto productos marca marcas logo logos objeto objetos cosa cosas ninguno ninguna "
        "ningún nada sin con mano manos persona personas texto textos gente cliente clientes "
        "cocinero cocinera cocineros cocineras chef chefs modelo modelos".split()
    )
    | frozenset(_PERSON_WORDS)
    | frozenset(_PERSON_PLURALS)
)
#: Adjectives a `product` value may open with («Deliciosa hamburguesa doble»): skipped.
_PRODUCT_ADJECTIVES = frozenset(
    "delicioso deliciosa deliciosos deliciosas rico rica ricos ricas gran grande grandes "
    "nuevo nueva nuevos nuevas mejor mejores clásico clásica clásicos clásicas casero casera "
    "caseros caseras típico típica típicos típicas fresco fresca frescos frescas famoso "
    "famosa famosos famosas exquisito exquisita exquisitos exquisitas sabroso sabrosa "
    "sabrosos sabrosas jugoso jugosa jugosos jugosas crujiente crujientes enorme enormes "
    "pequeño pequeña pequeños pequeñas auténtico auténtica auténticos auténticas "
    "tradicional tradicionales primer primera primeros primeras último última doble triple "
    "mini super súper".split()
)
#: «Mujer con vestido rojo»: the product is what comes after the person and «con».
_PERSON_WITH = frozenset("con que lleva viste usa sostiene".split())
#: Words that end a product noun phrase («Sliders de pescado rebozado CON salsa»).
_PHRASE_STOPS = frozenset("con y e o u en a al para sin sobre junto entre".split())
_ARTICLES_AFTER_DE = frozenset("el la los las".split())
#: Determiners and prepositions before the reel's noun, dropped with it: the owner's
#: product is a name and goes bare («los sliders» → «super smash», «del slider» → «de super
#: smash»), the way `_with_products` already treats «el producto».
_NOUN_LEAD = (
    r"(?P<lead>\b(?:(?P<de>del|de\s+(?:los|las|la|el|unos|unas|un|una|sus|su))"
    r"|(?P<a>al|a\s+(?:los|las|la|el|unos|unas|un|una|sus|su))"
    r"|un|una|unos|unas|el|la|los|las|sus|su|tus|tu|este|esta|estos|estas|ese|esa|esos|"
    r"esas|aquel|aquella|dos|tres|cuatro|varios|varias)\s+)?"
)


@dataclass(frozen=True)
class ReelProductNoun:
    """The noun the reel's analysis gives its own product («sliders»), and the words of
    that `product` value («de pescado rebozado») a description may add right after it."""

    noun: str
    phrase_words: frozenset[str]


def _value_words(value: str) -> list[str]:
    # the value's first item: «Sliders de pescado, salsa» → «Sliders de pescado»
    first = re.split(r"[,;:()/]", value, maxsplit=1)[0]
    return [w.casefold() for w in re.findall(r"[^\W\d_]+", first)]


def product_noun(value: str) -> ReelProductNoun | None:
    """The product noun of a `product` value: its first noun after any article or number,
    a container's content («Vaso de batido» → «batido»), past opening adjectives
    («Deliciosa hamburguesa» → «hamburguesa») and a person who has it («Mujer con vestido»
    → «vestido»). None for a list of three or more things (ingredients: «Pan, queso,
    pescado frito, salsa», also with «;») or a generic word or a person."""
    if value.count(",") + value.count(";") >= 2:
        return None
    words = _value_words(value)
    at = 0

    def skip_openers(at: int) -> int:
        while at < len(words) and (
            words[at] in _PRODUCT_OPENERS or words[at] in _PRODUCT_ADJECTIVES
        ):
            at += 1
        return at

    at = skip_openers(at)
    if (
        at + 1 < len(words)
        and (words[at] in _PERSON_WORDS or words[at] in _PERSON_PLURALS or words[at] == "persona")
        and words[at + 1] in _PERSON_WITH
    ):
        at = skip_openers(at + 2)
    while at < len(words) and words[at] in _PRODUCT_HOLDERS:
        rest = words[at + 1 :]
        if not rest or rest[0] not in ("de", "del"):
            return None
        at = skip_openers(at + 2)
    if at >= len(words):
        return None
    noun = words[at]
    if len(noun) < 3 or noun in _NOT_PRODUCT_NOUNS or noun in _PHRASE_STOPS:
        return None
    phrase: set[str] = set()
    for word in words[at + 1 :]:
        if word in _PHRASE_STOPS:
            break
        phrase.add(word)
    phrase -= {"de", "del"} | _ARTICLES_AFTER_DE
    return ReelProductNoun(noun=noun, phrase_words=frozenset(phrase))


def reel_product_noun(analysis: ReelAnalysis) -> ReelProductNoun | None:
    """The reel's own product: the `product` noun of the cut its hook happens in
    (`reel_sheet.hook.shot`), else of the first cut whose `product` names one."""
    shots = sorted(analysis.shots, key=lambda s: s.shot_index)
    hook = analysis.reel_sheet.get("hook") if isinstance(analysis.reel_sheet, Mapping) else None
    hook_shot = hook.get("shot") if isinstance(hook, Mapping) else None
    if isinstance(hook_shot, int) and not isinstance(hook_shot, bool):
        shots = [s for s in shots if s.shot_index == hook_shot] + shots
    for shot in shots:
        found = product_noun(_observed_value(shot.families, "product"))
        if found is not None:
            return found
    return None


def _noun_forms(noun: str) -> list[str]:
    """Singular and plural of the noun, the way Spanish (and the loanwords the analysis
    uses) make them: «slider» ↔ «sliders», «hamburguesa» ↔ «hamburguesas», «pan» ↔
    «panes»."""
    bases = {noun}
    if noun.endswith("es") and len(noun) > 4:
        bases.add(noun[:-2])
    if noun.endswith("s") and len(noun) > 3:
        bases.add(noun[:-1])
    forms = set(bases)
    for base in bases:
        forms.update((base + "s", base + "es"))
    return sorted(forms, key=len, reverse=True)


def _names_reel_product(value: str, reel: ReelProductNoun | None) -> bool:
    """The cut's own `product` value names the reel's product noun too (any number)."""
    if reel is None or not value:
        return False
    forms = set(_noun_forms(reel.noun))
    return any(word.casefold() in forms for word in re.findall(r"[^\W\d_]+", value))


def _with_reel_product(value: str, reel: ReelProductNoun | None, products: Sequence[str]) -> str:
    """The reel's own product noun, with its article and the words of its `product` value
    that follow it («los sliders de pescado»), becomes the owner's product name, whole
    words only; nothing else of the text moves."""
    name = next((p.strip() for p in products if p and p.strip()), "")
    if not name or reel is None:
        return value
    nouns = "|".join(re.escape(form) for form in _noun_forms(reel.noun))
    words = "|".join(re.escape(w) for w in sorted(reel.phrase_words, key=len, reverse=True))
    tail = rf"(?:\s+(?:(?:de|del)\s+(?:(?:el|la|los|las)\s+)?)?(?:{words})\b)*" if words else ""
    pattern = re.compile(rf"{_NOUN_LEAD}\b(?:{nouns})\b{tail}", re.IGNORECASE)

    def named(match: re.Match[str]) -> str:
        if match.group("de"):
            lead = match.group("de")[:1]  # «De los…» keeps its capital
            return f"{lead}e {name}"
        if match.group("a"):
            return f"{match.group('a')[:1]} {name}"
        return name

    return pattern.sub(named, value)


def _sentence(value: str) -> str:
    value = value.strip().rstrip(".")
    if not value:
        return ""
    return value[0].upper() + value[1:] + "."


def _description_key(text_: str) -> str:
    """How two cut descriptions are compared: case, spaces and the final period ignored."""
    return " ".join(text_.split()).rstrip(".").strip().casefold()


def join_unique(texts: Iterable[str]) -> str:
    """The texts (one per cut) joined by a space, each one that repeats an earlier one
    (case, spaces and final period aside) left out whole; the first one's own text and
    order kept. Texts are never cut apart, so no word is ever lost."""
    seen: set[str] = set()
    kept: list[str] = []
    for value in texts:
        key = _description_key(value)
        if key and key not in seen:
            seen.add(key)
            kept.append(value.strip())
    return " ".join(kept)


def shot_description(
    shot: ShotAnalysis,
    products: Sequence[str] = (),
    reel_product: ReelProductNoun | None = None,
) -> str:
    """What the cut shows, from its sheet: the subject (what is seen and what happens),
    never who someone is. Empty when the analysis could not see it. In a cut whose own
    `product` family names the reel's product (`reel_product`) too, it becomes the
    owner's (m-24992913); any other cut keeps its text."""
    subject = _observed_value(shot.families, "subject")
    if not subject:
        return ""
    value = _with_products(subject, products)
    if _names_reel_product(_observed_value(shot.families, "product"), reel_product):
        value = _with_reel_product(value, reel_product, products)
    return _sentence(neutral_people(value))


def clip_description(text_: str, limit: int = PART_DESCRIPTION_MAX) -> str:
    """The description within `limit` characters, never cut inside a word: up to its last
    whole sentence that fits when that keeps over half of it, else its last whole word."""
    text_ = text_.strip()
    if len(text_) <= limit:
        return text_
    head = text_[: limit + 1]
    end = head.rfind(". ")
    if end > limit // 2:
        return head[: end + 1]
    space = head.rfind(" ")
    return head[:space].rstrip(" ,;:") if space > 0 else text_[:limit]


def _talks(shot: ShotAnalysis) -> bool:
    """Someone seems to talk to the camera: speech falls in the cut and a face is seen."""
    return bool(shot.spoken_text.strip()) and shot.visible_faces == OBSERVED


def is_vertical(width: int, height: int) -> bool:
    if width <= 0 or height <= 0:
        return False
    return abs(width / height - 9 / 16) <= (9 / 16) * _VERTICAL_TOLERANCE


def _seconds(duration: float) -> int:
    return max(1, min(PART_MAX_SECONDS, round(duration)))


def _group_seconds(group: Sequence[ShotAnalysis]) -> float:
    return sum(max(shot.seconds, 0.0) for shot in group)


def _parts_needed(group: Sequence[ShotAnalysis]) -> int:
    seconds = _group_seconds(group)
    return max(1, math.ceil(seconds / PART_MAX_SECONDS)) if len(group) == 1 else 1


def _consecutive(a: Sequence[ShotAnalysis], b: Sequence[ShotAnalysis]) -> bool:
    return b[0].shot_index == a[-1].shot_index + 1


def _can_join(a: Sequence[ShotAnalysis], b: Sequence[ShotAnalysis]) -> bool:
    return _consecutive(a, b) and _group_seconds(a) + _group_seconds(b) <= PART_MAX_SECONDS


def _same_mode(a: Sequence[ShotAnalysis], b: Sequence[ShotAnalysis], editable: bool) -> bool:
    """P2: a cut where someone is (or may be) seen never joins an «Igual al original»
    part — joining across that line would make it new and lose the original's look."""
    if not editable:
        return True
    return all(edit_allowed(s) for s in a) == all(edit_allowed(s) for s in b)


def _groups(shots: Sequence[ShotAnalysis], editable: bool) -> list[list[ShotAnalysis]]:
    """Consecutive cuts joined while the part is shorter than Seedance's 4 s and the sum
    stays within 10 s (P2), never across the edit/new line; a cut over 10 s stays alone
    (it is split later). Past `PARTS_MAX` parts, the shortest neighbours that fit are
    joined — of the same mode first, then any."""
    groups: list[list[ShotAnalysis]] = []
    for shot in shots:
        last = groups[-1] if groups else None
        if (
            last is not None
            and _group_seconds(last) < PART_GENERATION_MIN_SECONDS
            and _can_join(last, [shot])
            and _same_mode(last, [shot], editable)
        ):
            last.append(shot)
        else:
            groups.append([shot])
    # a short last part leans on the one before it when it fits
    if (
        len(groups) > 1
        and _group_seconds(groups[-1]) < PART_GENERATION_MIN_SECONDS
        and _can_join(groups[-2], groups[-1])
        and _same_mode(groups[-2], groups[-1], editable)
    ):
        groups[-2].extend(groups.pop())
    while sum(_parts_needed(g) for g in groups) > PARTS_MAX:
        pairs = [
            (
                not _same_mode(groups[i], groups[i + 1], editable),
                _group_seconds(groups[i]) + _group_seconds(groups[i + 1]),
                i,
            )
            for i in range(len(groups) - 1)
            if _can_join(groups[i], groups[i + 1])
        ]
        if not pairs:
            break
        *_, at = min(pairs)
        groups[at].extend(groups.pop(at + 1))
    return groups


def _split(seconds: float) -> list[int]:
    """A cut over 10 s as consecutive parts of at most 10 s, as even as whole seconds go."""
    total = round(seconds)
    count = max(2, math.ceil(total / PART_MAX_SECONDS))
    base, extra = divmod(total, count)
    return [base + (1 if i < extra else 0) for i in range(count)]


def plan_from_analysis(
    analysis: ReelAnalysis, *, products: Sequence[str] = (), extend_on: bool | None = None
) -> tuple[VideoPartPlan, ...]:
    """The parts a reel's analysis proposes, in order (no I/O but the switch, no model call).

    - mode by people (F6): `edit` («Igual al original») only for cuts where no person and
      no face was seen, the source is 9:16 (N5) and can be edited; anything else
      `reference` (new, inspired by the original). People the analysis could not tell
      about → `people_unclear`, never `edit`;
    - consecutive cuts shorter than 4 s are joined up to 10 s (P2), and, past
      `PARTS_MAX` parts, the shortest neighbours that fit; past that, the first six;
    - a cut longer than 10 s becomes parts of at most 10 s, every one after the first born
      `extend` (`original_mode`, «Sigue a la anterior») on that same cut;
    - every part's `mode` is the mode rule's (EF-09, `video_pipeline.mode_choice`), with its
      `mode_rule_version` and `mode_reason`: the same as above, except a split tail while
      «Sigue a la anterior» is off (`extend_on`; None reads
      `part_extend.extend_available()`), which is made `reference` (`extend_unavailable`)
      and stays identifiable by `original_mode="extend"`;
    - `talks_to_camera` = speech in the cut and a face seen; a part whose cuts show
      nothing the analysis could see → `describe_it`, no description;
    - descriptions never assume age or gender (`neutral_people`).
    - a part's description says once what its cuts repeat (`join_unique`);
    - the reel's own product («sliders de pescado») becomes the owner's (`products`) in
      the cuts that show a product (`reel_product_noun`, m-24992913).
    """
    plan = [part for _, parts in proposed_groups(analysis, products, extend_on) for part in parts]
    return tuple(plan[:PARTS_MAX])


def _editable(analysis: ReelAnalysis) -> bool:
    """The reel's cuts may be made «Igual al original» at all (source kept, 9:16)."""
    return (
        analysis.edit_eligible
        and analysis.source_available
        and is_vertical(analysis.width, analysis.height)
    )


def _mode_context(analysis: ReelAnalysis, extend_on: bool | None) -> ModeContext:
    return ModeContext(
        source="reel",
        source_available=analysis.source_available,
        edit_eligible=analysis.edit_eligible,
        vertical=is_vertical(analysis.width, analysis.height),
        extend_on=extend_available() if extend_on is None else extend_on,
    )


def _parts_for_group(
    group: Sequence[ShotAnalysis],
    *,
    analysis_id: UUID,
    context: ModeContext,
    products: Sequence[str] = (),
    reel_product: ReelProductNoun | None = None,
) -> tuple[VideoPartPlan, ...]:
    """The parts one group of consecutive cuts (`_groups`) becomes, in order: one part,
    or — a single cut over 10 s — its head and every split tail («Sigue a la anterior»,
    `original_mode="extend"`). The one rule `plan_from_analysis` and `left_out.span_entry`
    (m-25143223) both build a part with, so a part that comes back into the video is the
    part the plan would have proposed. Pure."""
    unclear = any(people_unclear(shot) for shot in group)
    description = join_unique(shot_description(s, products, reel_product) for s in group)
    notices: list[PartNotice] = []
    if unclear:
        notices.append("people_unclear")
    if not description:
        notices.append("describe_it")
    common: dict[str, Any] = {
        "analysis_id": analysis_id,
        "shot_indexes": tuple(s.shot_index for s in group),
        "description": clip_description(description),
        "talks_to_camera": any(_talks(s) for s in group),
        "notices": tuple(notices),
    }
    lengths = (
        _split(group[0].seconds)
        if len(group) == 1 and group[0].seconds > PART_MAX_SECONDS
        else [_seconds(_group_seconds(group))]
    )
    parts: list[VideoPartPlan] = []
    for at, seconds in enumerate(lengths):
        # the grouping decides where a part is born `extend`; the rule decides its mode
        choice = choose_part_mode(ModePart(shots=tuple(group), split_tail=at > 0), context)
        parts.append(
            VideoPartPlan(
                mode=choice.mode,
                original_mode="extend" if at > 0 else choice.mode,
                seconds=seconds,
                mode_rule_version=choice.rule_version,
                mode_reason=choice.reason_code,
                mode_changed_by_owner=False,
                **common,
            )
        )
    return tuple(parts)


def proposed_groups(
    analysis: ReelAnalysis, products: Sequence[str] = (), extend_on: bool | None = None
) -> list[tuple[tuple[ShotAnalysis, ...], tuple[VideoPartPlan, ...]]]:
    """Every group of cuts the reel's analysis makes, in reel order, with the parts each
    becomes (`_parts_for_group`) — BEFORE the cap of `PARTS_MAX`: `plan_from_analysis` is
    their parts' first six; `left_out.left_out_spans` (m-25143223) reads the rest. Pure
    but the «Sigue a la anterior» switch when `extend_on` is None."""
    shots = sorted(analysis.shots, key=lambda s: s.shot_index)
    if not shots:
        return []
    reel_product = reel_product_noun(analysis)
    context = _mode_context(analysis, extend_on)
    return [
        (
            tuple(group),
            _parts_for_group(
                group,
                analysis_id=analysis.id,
                context=context,
                products=products,
                reel_product=reel_product,
            ),
        )
        for group in _groups(shots, _editable(analysis))
    ]


def check_extend_parts(parts: Sequence[VideoPartPlan], analysis: ReelAnalysis | None) -> None:
    """Criterion 8 (VE-06's schema cannot see cut lengths): an `extend` part that starts
    on the previous part's last cut is accepted only when that cut of the analysis lasts
    more than 10 s. An `extend` without cuts (no reel) continues freely — but never as
    the first part (m-24984421: an edited plan can put it there), and one WITH cuts
    starts on the last cut of the part right before it (a reorder must not tear it from
    the part it continues)."""
    previous: VideoPartPlan | None = None
    for part in parts:
        if part.mode == "extend" and previous is None:
            raise ExtendOutOfOrder("the first part cannot continue a previous one")
        if (
            part.mode == "extend"
            and part.shot_indexes
            and (
                previous is None
                or not previous.shot_indexes
                or previous.analysis_id != part.analysis_id
                or part.shot_indexes[0] != previous.shot_indexes[-1]
            )
        ):
            raise ExtendOutOfOrder("an extend part starts on the last cut of the part before it")
        shares = (
            part.mode == "extend"
            and part.shot_indexes
            and previous is not None
            and previous.shot_indexes
            and part.shot_indexes[0] == previous.shot_indexes[-1]
        )
        if shares:
            if analysis is None or analysis.id != part.analysis_id:
                raise ExtendTooShort("an extend part on a reel's cut needs that reel's analysis")
            shot = next((s for s in analysis.shots if s.shot_index == part.shot_indexes[0]), None)
            if shot is None or shot.seconds <= PART_MAX_SECONDS:
                raise ExtendTooShort(
                    "«Sigue a la anterior» shares a cut only when that cut lasts over 10 s"
                )
        previous = part


def check_split_parts(parts: Sequence[VideoPartPlan], analysis: ReelAnalysis | None) -> None:
    """Prove converted split tails against real cut lengths, without media or vendors."""
    markers = [p for p in parts if p.original_mode == "extend"]
    if not markers:
        return
    if analysis is None or any(p.analysis_id != analysis.id for p in markers):
        raise PartsSourceInvalid()
    seconds = {shot.shot_index: shot.seconds for shot in analysis.shots}
    for marker in markers:
        if (
            len(marker.shot_indexes) != 1
            or seconds.get(marker.shot_indexes[0], 0) <= PART_MAX_SECONDS
        ):
            raise PartsSourceInvalid()
        if marker.mode == "edit" and not marker.clip_video_keys:
            raise PartsSourceInvalid()
    uses = Counter(
        cut for part in parts if part.analysis_id == analysis.id for cut in part.shot_indexes
    )
    if any(cut not in seconds or count > len(_split(seconds[cut])) for cut, count in uses.items()):
        raise PartsSourceInvalid()


def check_split_parts_for_tenant(*, tenant_id: UUID, parts: Sequence[VideoPartPlan]) -> None:
    """Fresh-parent boundary: tenant-scoped existing analysis, before costs or queue writes."""
    markers = [p for p in parts if p.original_mode == "extend"]
    if not markers:
        return
    from qualify_api.referentes.reel_analysis import get_analysis  # noqa: PLC0415

    analysis_id = markers[0].analysis_id
    if analysis_id is None:
        raise PartsSourceInvalid()
    check_split_parts(parts, get_analysis(tenant_id, analysis_id))


#: A neighbour cut sharing less than this with a window does not count as «in» it (the
#: cut times are the detector's, a frame apart).
_WINDOW_SLACK_S = 0.05


def _window_clean(shots: Sequence[ShotAnalysis], own: set[int], start: int, end: int) -> bool:
    """No cut of someone else's (a person or a face seen, or unknown) inside the window."""
    for shot in shots:
        inside = min(shot.end_s, end) - max(shot.start_s, start)
        if shot.shot_index not in own and inside > _WINDOW_SLACK_S and not edit_allowed(shot):
            return False
    return True


def part_window(
    part: VideoPartPlan | PartRef,
    shots: Sequence[ShotAnalysis],
    *,
    source_seconds: float | None,
) -> tuple[int, int, float]:
    """VE-09: the window of the original an «Igual al original» part edits, `(start_s,
    end_s, offset_s)` — whole seconds (`source_window` cuts whole seconds), as long as
    the part's `generation_seconds` (what the child asks Seedance for, so the edit's
    ±0.5 s check holds) and within the source. It starts on the part's first cut and,
    when its cuts are shorter, takes the rest from the next cut; if that one shows
    someone (or might), from the cut before; if both do, it is refused
    (`not_edit_eligible`: never put a person of the original in an edit, F6).
    `offset_s` is where the part's own cuts start inside the window, SIGNED (the join
    trims there): positive = the window opens that many seconds before the part's
    first cut (a cut at 3.2 s in a window from 3 s → 0.2); negative = the window opens
    after it, so the part's first `-offset_s` seconds are not in it. Pure."""
    own = set(part.shot_indexes)
    covered = sorted((s for s in shots if s.shot_index in own), key=lambda s: s.shot_index)
    if not covered or len(covered) != len(own):
        raise PartWindowRefused("window_unavailable")
    if not all(edit_allowed(shot) for shot in covered):
        raise PartWindowRefused("not_edit_eligible")
    length = part.generation_seconds
    source_end = source_seconds if source_seconds is not None else max(s.end_s for s in shots)
    limit = math.floor(source_end + 1e-3)
    if limit < length:
        raise PartWindowRefused("window_unavailable")
    first, last = covered[0].start_s, covered[-1].end_s
    # whole seconds that keep the part's first cut whole (the lead before it is checked
    # like any neighbour), or that end where its last cut ends
    forward = min(max(0, math.floor(first + _WINDOW_SLACK_S)), limit - length)
    backward = max(0, min(math.ceil(last - _WINDOW_SLACK_S), limit) - length)
    for start in dict.fromkeys((forward, backward)):
        if _window_clean(shots, own, start, start + length):
            return start, start + length, round(first - start, 3)
    raise PartWindowRefused("not_edit_eligible")


# ---------------------------------------------------------------------------
# Children: create, regenerate, read


@dataclass(frozen=True)
class PartChanges:
    """What «Crear otra versión» of a part may change (provisional decision 2026-11-05):
    its description and its photos — never its mode. None keeps what it had."""

    description: str | None = None
    photo_keys: tuple[str, ...] | None = None


@dataclass(frozen=True)
class PartSummary:
    """One part as the parent's screen shows it: «Parte 2 de 4», its state and the
    description its current version was made from."""

    index: int
    total: int
    draft_id: UUID | None  # None while the part is only planned
    status: str  # the child's status, or «planned»
    mode: str
    seconds: int
    description: str
    notices: tuple[str, ...]
    #: m-24985192: its number on screen, counting only the parts kept (a removed part
    #: leaves no gap); 0 = `index`
    number: int = 0

    @property
    def label(self) -> str:
        return part_label(self.number or self.index, self.total)


PLANNED = "planned"


class PartsRepository(Protocol):
    """What parts need of the content repository besides the `ContentRepository` seam."""

    def parts_of(self, *, tenant_id: UUID, parent_id: UUID) -> tuple[DraftRecord, ...]: ...

    def replace_brief(
        self, *, tenant_id: UUID, draft_id: UUID, user_id: UUID, brief: ContentBrief
    ) -> UUID: ...


def removed_part_indexes(repository: Any, *, tenant_id: UUID, parent_id: UUID) -> frozenset[int]:
    """m-24985192: the places in the plan of the parts the owner removed («Quitar
    parte»). A repository that cannot tell (test doubles without it) has none."""
    reader: Callable[..., frozenset[int]] | None = getattr(repository, "removed_part_indexes", None)
    if reader is None:
        return frozenset()
    return frozenset(reader(tenant_id=tenant_id, parent_id=parent_id))


def check_parent_text_cap(repository: Any, *, tenant_id: UUID) -> None:
    """Criterion 7: refuse a new parent text once today's are spent. A repository that
    cannot count (test doubles without it) is not capped."""
    counter: Callable[..., int] | None = getattr(repository, "parent_texts_regenerated_today", None)
    if counter is None:
        return
    used = counter(tenant_id=tenant_id)
    if used >= PARENT_TEXT_DAILY_CAP:
        raise ParentTextCapReached(used)


def mark_parent_dirty(session: Session, child_id: UUID) -> None:
    """A part was made, failed or got another version back: the parent's `join` run (at
    the parent's current revision) must join again — the creative worker's
    `PipelinePreparation` runs it (VE-10a, `part_join.run_join`). In the caller's
    transaction. VE-10a: OPENS the run when there is none yet (the first part to settle
    does), so the parent never waits in `drafting` for its parts (risk N1); a run
    already there is dirtied. Two parts settling together only bump the same row: the
    run's lease (`PipelineStore.acquire`) gives one join.

    m-25112920: only a video by parts joins — an avatar block settling under its Clip
    opens no join (the Clip takes the block when the owner places it, `clip_avatar`).
    m-25119867: but a Clip still WAITING for the blocks of its first «Crear» (`drafting`,
    a plan) gets its `generation` run opened or dirtied, so it is made as soon as its
    last block is. m-25129406: so does a Clip still waiting for its «parte con IA»
    children (`media.ai_parts`, emptied once it is assembled)."""
    session.execute(
        text("""
        INSERT INTO creative_pipeline_runs AS r
            (tenant_id, draft_id, revision, phase, pipeline_version)
        SELECT p.tenant_id, p.id, p.revision, 'join', p.pipeline_version
        FROM content_drafts c
        JOIN content_drafts p ON p.tenant_id = c.tenant_id AND p.id = c.parent_draft_id
        JOIN content_briefs pb ON pb.id = p.brief_id AND pb.kind = 'shot_video'
        WHERE c.id = :child
        ON CONFLICT (tenant_id, draft_id, revision, phase)
        DO UPDATE SET dirty_version = r.dirty_version + 1
        """),
        {"child": child_id},
    )
    # m-25119867: an avatar block chosen at its Clip's first «Crear» settled — the Clip,
    # still waiting for its blocks (`clip_avatar.ClipBlocksWait`), tries again: its
    # `generation` run is opened or dirtied (it is also retried on its own every 30 s)
    session.execute(
        text("""
        INSERT INTO creative_pipeline_runs AS r
            (tenant_id, draft_id, revision, phase, pipeline_version)
        SELECT p.tenant_id, p.id, p.revision, 'generation', p.pipeline_version
        FROM content_drafts c
        JOIN content_drafts p ON p.tenant_id = c.tenant_id AND p.id = c.parent_draft_id
        JOIN content_briefs pb ON pb.id = p.brief_id AND pb.kind = 'clip'
        WHERE c.id = :child AND p.status = 'drafting'
          AND (jsonb_array_length(COALESCE(pb.media->'clip_avatar_plan', '[]'::jsonb)) > 0
               -- m-25129406: a Clip still waiting for its «parte con IA» children
               OR jsonb_array_length(COALESCE(pb.media->'ai_parts', '[]'::jsonb)) > 0)
        ON CONFLICT (tenant_id, draft_id, revision, phase)
        DO UPDATE SET dirty_version = r.dirty_version + 1
        """),
        {"child": child_id},
    )
    # VE-13: the «Sigue a la anterior» part right after it, waiting for it, tries again
    release_next_extend(session, child_id)


def open_parent_join(session: Session, parent_id: UUID) -> None:
    """VE-10a: a video by parts got a new version of its own (another text, a restored
    version): its parts did not change, but the joined preview lives on the parent's
    ACTIVE version — open (or dirty) the `join` run at its new revision so the worker
    joins them again for it. Only for a parent that already has parts.

    m-25434896: a parent back at the gate whose join row is not a preview any more (it was
    approved: restored after being discarded) forgets what it was built from, so the same
    parts are joined into a preview again instead of being taken as already joined."""
    session.execute(
        text("""
        UPDATE image_assets a SET params = jsonb_set(jsonb_set(jsonb_set(a.params,
                '{draft,fingerprint}', 'null'), '{draft,approved_fingerprint}', 'null'),
                '{draft,created_at}', 'null'), updated_at = now()
        FROM content_drafts p
        WHERE a.draft_id = p.id AND p.id = :parent AND p.status = :generated
          AND a.version_id IS NOT DISTINCT FROM p.active_version_id
          AND a.params->'draft'->>'finish' = 'join'
          AND a.params->'draft'->>'status' <> 'join_preview'
        """),
        {"parent": parent_id, "generated": GENERATED},
    )
    session.execute(
        text(f"""
        INSERT INTO creative_pipeline_runs AS r
            (tenant_id, draft_id, revision, phase, pipeline_version)
        SELECT p.tenant_id, p.id, p.revision, 'join', p.pipeline_version
        FROM content_drafts p JOIN content_briefs b ON b.id = p.brief_id
        WHERE p.id = :parent AND {top_level_piece("p")} AND b.kind = 'shot_video'
          AND EXISTS (SELECT 1 FROM content_drafts c WHERE c.parent_draft_id = p.id)
        ON CONFLICT (tenant_id, draft_id, revision, phase)
        DO UPDATE SET dirty_version = r.dirty_version + 1
        """),
        {"parent": parent_id},
    )


def open_parent_join_final(session: Session, draft_id: UUID) -> None:
    """VE-10b: a part's final was kept (`part_final`), or the whole video was approved
    with every part's final already kept: open (or dirty) the parent's `join_final` run
    at its current revision — the creative worker joins the raw finals once ALL of them
    are there (`part_final.join_final`). `draft_id` is a part or the parent itself. In
    the caller's transaction; idempotent (the same row is only dirtied)."""
    session.execute(
        text(f"""
        INSERT INTO creative_pipeline_runs AS r
            (tenant_id, draft_id, revision, phase, pipeline_version)
        SELECT p.tenant_id, p.id, p.revision, 'join_final', p.pipeline_version
        FROM content_drafts d
        JOIN content_drafts p ON p.tenant_id = d.tenant_id
            AND p.id = COALESCE(d.parent_draft_id, d.id) AND {top_level_piece("p")}
        WHERE d.id = :d
        ON CONFLICT (tenant_id, draft_id, revision, phase)
        DO UPDATE SET dirty_version = r.dirty_version + 1
        """),
        {"d": draft_id},
    )


#: The parent is being published right now: no part changes until it ends.
PART_PUBLISHING_TEXT = (
    "Tu video se está publicando ahora. Cuando termine, podrás cambiar sus partes."
)
#: m-25434896: said by the card of a discarded video by parts, and by every refusal.
DISCARDED_PARENT_TEXT = (
    "Descartaste esta publicación. Para tener otro video, crea otra publicación."
)
#: The parent is on the calendar, staged or published: its parts can no longer change.
PART_SCHEDULED_TEXT = "Este video ya está programado. Sácalo del calendario para cambiar una parte."
#: The part's 1080p is being made by the vendor right now (paid, in flight).
PART_FINAL_IN_FLIGHT_TEXT = (
    "La versión final de esta parte se está preparando ahora. Cuando termine, podrás cambiarla."
)
#: m-25406928 (founder's texts): the same for a piece of its own, a video or any other post.
VIDEO_FINAL_IN_FLIGHT_TEXT = (
    "Tu video final se está preparando ahora. Cuando termine, podrás cambiarlo."
)
POST_FINAL_IN_FLIGHT_TEXT = (
    "El video final de tu publicación se está preparando ahora. Cuando termine, podrás cambiarla."
)
#: m-24921069 (founder's text, 2026-11-09): the video's files were purged (ADR 39).
PURGED_PARENT_TEXT = (
    "Los archivos de este video ya se borraron, así que ya no puedes cambiar sus partes. "
    "Crea un video nuevo para empezar otra vez."
)


class PartChangeRefused(ValueError):
    """A part of this video by parts cannot change now (the text says why and what to
    do). Nothing written."""


class PartsDiscarded(PartChangeRefused):
    """m-25434896: parts asked for a discarded video. The owner's own tap reads the text;
    the worker's hook ends quietly."""


class PartVideoScheduled(PartChangeRefused):
    """The refusal of a video that is on the calendar: taking it out is the way on."""


def refuse_if_parent_purged(session: Session, parent_id: UUID) -> None:
    """m-24921069: no part is made, made again or restored under a video whose files the
    retention purge removed («Contenido eliminado», `media_purged_at`): it would be a
    part with no video, swept by the next purge without any warning
    (`PURGED_PARENT_TEXT`). Call it with the parent's row locked (the purge marks under
    that lock too). Nothing written."""
    purged = session.execute(
        text("SELECT media_purged_at IS NOT NULL FROM content_drafts WHERE id = :p"),
        {"p": parent_id},
    ).scalar()
    if purged:
        raise PartChangeRefused(PURGED_PARENT_TEXT)


def lock_parent_for_part_change(session: Session, parent_id: UUID) -> str:
    """Lock the parent the way `versions.restore` locks a piece (its calendar events in
    id order, then its row) and refuse when a part may not change: a publication in
    progress, a scheduled event, or a staged/published parent — and (m-24921069) a parent
    whose files the retention purge removed. The parent's status."""
    events = (
        session.execute(
            text("SELECT status FROM calendar_events WHERE post_id = :p ORDER BY id FOR UPDATE"),
            {"p": parent_id},
        )
        .scalars()
        .all()
    )
    status = session.execute(
        text("SELECT status FROM content_drafts WHERE id = :p FOR UPDATE"), {"p": parent_id}
    ).scalar()
    refuse_if_parent_purged(session, parent_id)
    # m-25434896: a discarded video by parts is only to watch, until it is restored
    if (
        status == REJECTED
        and session.execute(
            text("""
        SELECT 1 FROM content_drafts p JOIN content_briefs b ON b.id = p.brief_id
        WHERE p.id = :p AND b.kind = 'shot_video'
        """),
            {"p": parent_id},
        ).first()
    ):
        raise PartChangeRefused(DISCARDED_PARENT_TEXT)
    if "publishing" in events:
        raise PartChangeRefused(PART_PUBLISHING_TEXT)
    if "scheduled" in events:
        raise PartVideoScheduled(PART_SCHEDULED_TEXT)
    if status in (STAGED, PUBLISHED):
        raise PartChangeRefused(PART_SCHEDULED_TEXT)
    return str(status)


def retire_unmade_final(session: Session, child_id: UUID, reason: str) -> tuple[UUID, ...]:
    """An APPROVED part is about to change (another version, a restored one): its final
    that was ordered but not made will never be the video's. In the caller's transaction
    — the order of `queue_visibility._cancel_queued` (its runs, its jobs, then its row):
    refused while the vendor makes it (`claimed`/`submitted`: paid, in flight); else its
    queued night jobs are cancelled, its `final:` runs fenced off, its blocks marked
    failed, and its seconds given back on the charge that paid them (each block's
    `charge_revision`, D9). A final already kept (`part_final`) was delivered: untouched.
    The retired assets."""
    from qualify_api.creative.creations import refund_final_in_session  # noqa: PLC0415

    revision = session.execute(
        text("SELECT revision FROM content_drafts WHERE id = :c"), {"c": child_id}
    ).scalar()
    session.execute(
        text("""
        SELECT phase FROM creative_pipeline_runs
        WHERE draft_id = :c AND revision = :r AND phase LIKE 'final:%' FOR UPDATE
    """),
        {"c": child_id, "r": revision},
    )
    jobs = session.execute(
        text("""
        SELECT id, status, vendor_task_id FROM creative_jobs
        WHERE draft_id = :c AND revision = :r AND kind = 'final' FOR UPDATE
    """),
        {"c": child_id, "r": revision},
    ).all()
    status = session.execute(
        text("SELECT status FROM content_drafts WHERE id = :c FOR UPDATE"), {"c": child_id}
    ).scalar()
    if status != APPROVED:
        return ()
    rendering = session.execute(
        text("""
        SELECT 1 FROM image_assets a JOIN content_drafts d ON d.id = a.draft_id
        WHERE a.draft_id = :c AND a.params->'draft'->>'status' = 'rendering'
          AND (a.version_id IS NULL OR a.version_id = d.active_version_id)
        LIMIT 1
    """),
        {"c": child_id},
    ).scalar()
    if rendering or any(
        job.status in ("claimed", "submitted")
        or (job.vendor_task_id and job.status not in ("succeeded", "failed", "cancelled"))
        for job in jobs
    ):
        # in flight — the queue's executor took it, or (inline/thread mode, no job) its
        # block says `rendering`: paid or about to be, never retired under it
        raise PartChangeRefused(PART_FINAL_IN_FLIGHT_TEXT)
    now = datetime.now(UTC)
    from qualify_api.creative.final_retries import FINAL_WITHDRAWN  # noqa: PLC0415
    from qualify_api.creative.queue_visibility import sent_step_sql  # noqa: PLC0415

    # one the vendor was never asked for is withdrawn: it uses up no try (m-25460119)
    session.execute(
        text(f"""
        UPDATE creative_jobs j SET status = 'cancelled', finished_at = :now,
            last_error = CASE WHEN j.vendor_task_id IS NULL AND NOT EXISTS (
                SELECT 1 FROM creative_pipeline_runs r
                WHERE r.draft_id = j.draft_id AND r.revision = j.revision
                  AND r.phase LIKE 'final:%' AND {sent_step_sql("r")}
            ) THEN :why ELSE j.last_error END
        WHERE j.draft_id = :c AND j.revision = :r AND j.kind = 'final' AND j.status = 'queued'
    """),
        {"c": child_id, "r": revision, "now": now, "why": FINAL_WITHDRAWN},
    )
    session.execute(
        text("""
        UPDATE creative_pipeline_runs
        SET prepared_version = dirty_version, lease_token = NULL, lease_until = NULL
        WHERE draft_id = :c AND revision = :r AND phase LIKE 'final:%'
    """),
        {"c": child_id, "r": revision},
    )
    rows = session.execute(
        text("""
        SELECT a.id, a.params->'draft' AS block FROM image_assets a
        JOIN content_drafts d ON d.id = a.draft_id
        WHERE a.draft_id = :c AND a.params ? 'draft'
          AND (a.version_id IS NULL OR a.version_id = d.active_version_id)
        FOR UPDATE OF a
    """),
        {"c": child_id},
    ).all()
    retired: dict[int, list[UUID]] = {}
    for row in rows:
        block = dict(row.block or {})
        if block.get("status") == PART_FINAL:
            continue
        paid_at = block.get("charge_revision")
        retired.setdefault(int(paid_at) if isinstance(paid_at, int) else int(revision), []).append(
            row.id
        )
        if block.get("status") != "failed":
            session.execute(
                text("""
                UPDATE image_assets SET params = jsonb_set(jsonb_set(params, '{draft,status}',
                    '"failed"'), '{draft,failure_reason}', to_jsonb(CAST(:why AS text)))
                WHERE id = :a
            """),
                {"a": row.id, "why": reason},
            )
    for paid_at, ids in retired.items():
        refund_final_in_session(
            session, draft_id=child_id, revision=paid_at, reason=reason, asset_ids=ids, now=now
        )
    return tuple(i for ids in retired.values() for i in ids)


def lock_finals(session: Session, draft_id: UUID) -> None:
    """The piece's final runs, then its final jobs, locked BEFORE its row — the order of
    `queue_visibility._cancel_queued` and of the worker's assembly. A worker claims with
    `SKIP LOCKED`: from here it takes none of them, or it already took it and
    `withdraw_queued_finals` reads it as claimed."""
    session.execute(
        text("""
        SELECT phase FROM creative_pipeline_runs
        WHERE draft_id = :d AND phase LIKE 'final:%' ORDER BY revision, phase FOR UPDATE
    """),
        {"d": draft_id},
    )
    session.execute(
        text("""
        SELECT id FROM creative_jobs WHERE draft_id = :d AND kind = 'final'
        ORDER BY id FOR UPDATE
    """),
        {"d": draft_id},
    )


def _unmade_finals(
    session: Session, draft_id: UUID, *, lock: bool
) -> tuple[list[Any], list[Any], bool]:
    """The piece's 1080p finals still in the queue, which the vendor was never asked for;
    those that failed and still owe their seconds (`final_failure_due`); and whether an
    APPROVED piece has another one the vendor was asked for: taken (`claimed`, `submitted`, or
    being finished), or back in the queue after a submission nobody knows the end of
    (`queue_visibility.sent_step_sql`)."""
    from qualify_api.creative.draft_mode import (  # noqa: PLC0415
        DRAFT_FINAL_SCHEDULED,
        DRAFT_RENDERING,
        final_failure_due,
        final_stale,
    )
    from qualify_api.creative.queue_visibility import sent_step_sql  # noqa: PLC0415

    rows = session.execute(
        text(f"""
        SELECT a.id, a.params->'draft' AS block, d.status AS piece, j.id AS job,
               j.status AS job_status, j.revision, j.final_attempt, j.vendor_task_id,
               EXISTS (SELECT 1 FROM creative_pipeline_runs r
                   WHERE r.draft_id = a.draft_id AND r.revision = j.revision
                     AND r.phase = 'final:' || a.id::text ||
                         CASE WHEN j.final_attempt = 0 THEN '' ELSE '@' || j.final_attempt END
                     AND {sent_step_sql("r")}) AS sent
        FROM image_assets a JOIN content_drafts d ON d.id = a.draft_id
        LEFT JOIN LATERAL (
            SELECT * FROM creative_jobs c
            WHERE c.draft_id = a.draft_id AND c.kind = 'final' AND c.position = a.position
            ORDER BY c.revision DESC, c.final_attempt DESC LIMIT 1
        ) j ON true
        WHERE a.draft_id = :d AND a.params->'draft'->>'status' IN (:scheduled, :rendering)
          AND (a.version_id IS NULL OR a.version_id = d.active_version_id)
        ORDER BY a.position {"FOR UPDATE OF a" if lock else ""}
    """),
        {"d": draft_id, "scheduled": DRAFT_FINAL_SCHEDULED, "rendering": DRAFT_RENDERING},
    ).all()
    owed = [r for r in rows if final_failure_due(r.block) is not None]
    rows = [r for r in rows if r not in owed]
    queued = [r for r in rows if r.job_status == "queued" and not r.vendor_task_id and not r.sent]
    taken = any(
        row.job_status in ("queued", "claimed", "submitted")
        or (
            row.block.get("status") == DRAFT_RENDERING
            and not final_stale(row.block)
            # a job that ended with no vendor task never asked for it, unless in doubt
            and (row.job is None or row.vendor_task_id or row.sent)
        )
        for row in rows
        if row.piece == APPROVED and row not in queued
    )
    return queued, owed, taken


def cancel_unsent_finals(session: Session, draft_id: UUID) -> int:
    """m-25434896: the video this draft belongs to will never be completed, so its finals
    the vendor was never asked for (`_unmade_finals`, as `withdraw_queued_finals`) are not
    asked: the job is cancelled with `VIDEO_INCOMPLETE` in `last_error` — never the owner's
    «cancelled», which ends a video for good: approving again orders these anew
    (`final_retries`) — its run fenced and its video left `failed`. Their seconds are given
    back by the caller, which holds the video's locks. How many."""
    from qualify_api.creative.creations import VIDEO_INCOMPLETE  # noqa: PLC0415
    from qualify_api.creative.draft_mode import DRAFT_FAILED, FINAL_UNSENT  # noqa: PLC0415
    from qualify_api.creative.final_retries import final_phase  # noqa: PLC0415
    from qualify_api.creative.final_review import FINAL_FAILED_TEXT  # noqa: PLC0415

    lock_finals(session, draft_id)  # the job's lock: a claim skips it from here
    queued, _, _ = _unmade_finals(session, draft_id, lock=True)
    now = datetime.now(UTC)
    for row in queued:
        session.execute(
            text("""
            UPDATE creative_jobs SET status = 'cancelled', finished_at = :now,
                last_error = :why WHERE id = :j
            """),
            {"j": row.job, "now": now, "why": VIDEO_INCOMPLETE},
        )
        session.execute(
            text("""
            UPDATE creative_pipeline_runs
            SET prepared_version = dirty_version, lease_token = NULL, lease_until = NULL
            WHERE draft_id = :d AND revision = :r AND phase = :p
            """),
            {"d": draft_id, "r": row.revision, "p": final_phase(row.id, row.final_attempt)},
        )
        session.execute(
            text("""
            UPDATE image_assets SET params = jsonb_set(params, '{draft}',
                (params->'draft') || CAST(:changes AS jsonb)) WHERE id = :a
            """),
            {
                "a": row.id,
                "changes": json.dumps(
                    {
                        "status": DRAFT_FAILED,
                        "error": FINAL_FAILED_TEXT,
                        "rendering_at": None,
                        FINAL_UNSENT: True,
                    }
                ),
            },
        )
    return len(queued)


def _paid_at(row: Any) -> int:
    """The revision whose charge paid a final not made."""
    paid_at = row.block.get("charge_revision")
    return paid_at if isinstance(paid_at, int) else int(row.revision)


def finals_to_give_back(session: Session, draft_id: UUID) -> tuple[tuple[int, UUID], ...]:
    """(revision that paid it, video) of each final another version would withdraw now
    (`withdraw_queued_finals`); none when that change would be refused. Reads only."""
    queued, owed, taken = _unmade_finals(session, draft_id, lock=False)
    return () if taken else tuple((_paid_at(row), row.id) for row in (*queued, *owed))


def _withdraw_unsent(
    session: Session, draft_id: UUID, row: Any, reason: str, now: datetime
) -> None:
    """One final the vendor was never asked for, taken back (`withdraw_queued_finals`): its
    job cancelled, its run fenced off, its video a draft waiting for approval again and its
    seconds given back on the charge that paid them. `row`: `id` (the asset), `job`,
    `revision`, `final_attempt`, `block`."""
    from qualify_api.creative.creations import refund_final_in_session  # noqa: PLC0415
    from qualify_api.creative.draft_mode import DRAFT_READY  # noqa: PLC0415
    from qualify_api.creative.final_retries import FINAL_WITHDRAWN, final_phase  # noqa: PLC0415

    session.execute(
        text("""
        UPDATE creative_jobs SET status = 'cancelled', finished_at = :now, last_error = :why
        WHERE id = :j
        """),
        {"j": row.job, "now": now, "why": FINAL_WITHDRAWN},
    )
    session.execute(
        text("""
        UPDATE creative_pipeline_runs
        SET prepared_version = dirty_version, lease_token = NULL, lease_until = NULL
        WHERE draft_id = :d AND revision = :r AND phase = :p
    """),
        {"d": draft_id, "r": row.revision, "p": final_phase(row.id, row.final_attempt)},
    )
    session.execute(
        text("""
        UPDATE image_assets SET params = jsonb_set(params, '{draft}',
            (params->'draft') || CAST(:changes AS jsonb)) WHERE id = :a
    """),
        {
            "a": row.id,
            "changes": json.dumps({"status": DRAFT_READY, "charge_revision": None}),
        },
    )
    refund_final_in_session(
        session,
        draft_id=draft_id,
        revision=_paid_at(row),
        reason=reason,
        asset_ids=(row.id,),
        now=now,
    )


def withdraw_children_finals(session: Session, child_ids: Sequence[UUID], reason: str) -> int:
    """m-25460119: `withdraw_queued_finals` for drafts of a video that will not use them
    (a part taken out, a publication discarded), one by one after the video's own lock: its
    final runs, its jobs, its row. One on its way, in doubt or made is left as it is. The
    seconds of video that came back, read from the ledger."""
    back = 0
    for child_id in child_ids:
        lock_finals(session, child_id)
        session.execute(
            text("SELECT id FROM content_drafts WHERE id = :d FOR NO KEY UPDATE"), {"d": child_id}
        )
        # read once it is locked: what a worker gives back meanwhile is not this notice's
        before = _seconds_returned(session, child_id)
        withdraw_queued_finals(session, child_id, reason, refuse_in_flight=False)
        back += _seconds_returned(session, child_id) - before
    return back


def _seconds_returned(session: Session, draft_id: UUID) -> int:
    """The seconds the charges of this draft have given back."""
    from qualify_api.creative.creations import refunded_seconds  # noqa: PLC0415

    rows = session.execute(
        text("""
        SELECT video_seconds, videos, cardinality(final_refunded_assets) AS back
        FROM creation_charges WHERE draft_id = :d AND status = 'charged'
        """),
        {"d": draft_id},
    ).all()
    return sum(refunded_seconds(r.video_seconds, r.videos, r.back or 0) for r in rows)


def withdraw_unused_final(session: Session, job_id: UUID, claim_token: int) -> bool:
    """m-25460119: the worker's last check before asking the vendor for a child's final:
    its publication was discarded, or its Clip (not while it is being assembled) no longer
    plays it. Then the final is withdrawn as if never sent — nothing asked, its seconds
    given back once, no try used — and True. In the caller's transaction: the video's row,
    the child's final runs and jobs, its row."""
    from qualify_api.creative.pieces import unplayed_parts_sql  # noqa: PLC0415

    child = session.execute(
        text("""
        SELECT c.id, c.parent_draft_id AS parent FROM creative_jobs j
        JOIN content_drafts c ON c.id = j.draft_id
        WHERE j.id = :j AND c.parent_draft_id IS NOT NULL
        """),
        {"j": job_id},
    ).first()
    if child is None:
        return False
    session.execute(
        text("SELECT id FROM content_drafts WHERE id = :p FOR NO KEY UPDATE"), {"p": child.parent}
    )
    unused = session.execute(
        text(f"""
        SELECT 1 FROM content_drafts p WHERE p.id = :p AND (p.status = '{REJECTED}'
            OR p.status IN ('{GENERATED}', '{APPROVED}')
               AND :c IN ({unplayed_parts_sql("uc.id = :c")}))
        """),
        {"p": child.parent, "c": child.id},
    ).first()
    if unused is None:
        return False
    lock_finals(session, child.id)
    session.execute(
        text("SELECT id FROM content_drafts WHERE id = :d FOR NO KEY UPDATE"), {"d": child.id}
    )
    row = session.execute(
        text("""
        SELECT a.id, a.params->'draft' AS block, j.id AS job, j.revision, j.final_attempt
        FROM creative_jobs j
        JOIN content_drafts d ON d.id = j.draft_id
        JOIN image_assets a ON a.draft_id = j.draft_id AND a.position = j.position
          AND a.params ? 'draft'
          AND (a.version_id IS NULL OR a.version_id = d.active_version_id)
        WHERE j.id = :j AND j.status = 'claimed' AND j.claim_token = :t
          AND j.vendor_task_id IS NULL
        FOR UPDATE OF a
        """),
        {"j": job_id, "t": claim_token},
    ).first()
    if row is None:
        return False
    _withdraw_unsent(session, child.id, row, "not_in_video", datetime.now(UTC))
    return True


def withdraw_queued_finals(
    session: Session, draft_id: UUID, reason: str, *, refuse_in_flight: bool
) -> tuple[UUID, ...]:
    """A piece of its own is about to leave its approved revision (another version, a saved
    one, a new text): the worker would refuse its 1080p finals still in the queue, so their
    jobs are cancelled, their runs fenced off, their seconds given back on the charge that
    paid them, and their videos are drafts waiting for approval again (m-25406928). In the
    caller's transaction, after `lock_finals` and before the change. The parts of a video
    by parts have `retire_unmade_final`.

    Only a final the vendor was never asked for (`_unmade_finals`). One already taken, or
    that may have been asked for, is paid: `PartChangeRefused` with
    `refuse_in_flight` (an APPROVED piece), else left exactly as it is. The videos
    withdrawn.

    One that failed and still owes its seconds is settled here when the piece leaves its
    version (`refuse_in_flight`): its run would no longer be looked at. On a new text or a
    discard its run still settles it."""
    from qualify_api.creative.creations import refund_final_in_session  # noqa: PLC0415
    from qualify_api.creative.draft_mode import (  # noqa: PLC0415
        DRAFT_FAILED,
        final_failure_due,
    )
    from qualify_api.creative.models import ContentDraft  # noqa: PLC0415
    from qualify_api.creative.queue_visibility import is_video_piece  # noqa: PLC0415

    queued, owed, taken = _unmade_finals(session, draft_id, lock=True)
    if refuse_in_flight and taken:
        video = is_video_piece(session, session.get(ContentDraft, draft_id))
        raise PartChangeRefused(VIDEO_FINAL_IN_FLIGHT_TEXT if video else POST_FINAL_IN_FLIGHT_TEXT)
    now = datetime.now(UTC)
    for row in queued:
        _withdraw_unsent(session, draft_id, row, reason, now)
    for row in owed if refuse_in_flight else ():
        failed = {"status": DRAFT_FAILED, "error": final_failure_due(row.block).get("error")}
        session.execute(
            text("""
            UPDATE image_assets SET params = jsonb_set(params, '{draft}',
                (params->'draft') || CAST(:changes AS jsonb)) WHERE id = :a
        """),
            {"a": row.id, "changes": json.dumps(failed)},
        )
        refund_final_in_session(
            session,
            draft_id=draft_id,
            revision=_paid_at(row),
            reason="final_failed",
            asset_ids=(row.id,),
            now=now,
        )
    return tuple(row.id for row in queued)


@contextmanager
def part_changing(
    session: Session, tenant_id: UUID, parent_id: UUID, child_id: UUID, reason: str
) -> Iterator[None]:
    """Around a change of one part (another version made or restored), in the caller's
    transaction: the parent's fence (`lock_parent_for_part_change`), the part's unmade
    final retired (`retire_unmade_final`), and — once the change is written — an
    APPROVED parent back to the gate (`DraftTrigger.PART_CHANGED`): its new joined
    preview is approved again, charging only the parts made again. The join that stays
    meanwhile forgets that approval and its date (m-25434911, `approved_join`)."""
    status = lock_parent_for_part_change(session, parent_id)
    back = apply_transition(status, DraftTrigger.PART_CHANGED) if status == APPROVED else None
    retire_unmade_final(session, child_id, reason)
    yield
    if back is not None:
        session.execute(
            text("UPDATE content_drafts SET status = :s WHERE id = :p AND tenant_id = :t"),
            {"s": back, "p": parent_id, "t": tenant_id},
        )
        session.execute(
            text("""
            UPDATE image_assets SET params = jsonb_set(
                jsonb_set(params, '{draft,approved_fingerprint}', 'null'),
                '{draft,created_at}', 'null')
            WHERE draft_id = :p AND tenant_id = :t AND params->'draft'->>'finish' = 'join'
            """),
            {"p": parent_id, "t": tenant_id},
        )


def parent_picture(session: Session, parent_id: UUID) -> None:
    """VE-10a: the picture of a video by parts is the poster of its joined preview
    (`params.thumbnail_key`, else the joined video) — of its ACTIVE version's join, else
    of its latest one, so a new text never leaves it without a picture while its parts
    are joined again. Untouched when it has no join (any other piece: a no-op)."""
    session.execute(
        text("""
        UPDATE content_drafts p SET preview_key = j.picture
        FROM (
            SELECT COALESCE(a.params->>'thumbnail_key', a.object_key) AS picture
            FROM image_assets a JOIN content_drafts d ON d.id = a.draft_id
            WHERE a.draft_id = :parent AND a.params->'draft'->>'finish' = 'join'
            ORDER BY (a.version_id IS NOT DISTINCT FROM d.active_version_id) DESC,
                     a.updated_at DESC
            LIMIT 1
        ) j
        WHERE p.id = :parent AND j.picture IS NOT NULL
        """),
        {"parent": parent_id},
    )


#: What each part mode takes of its parent's images (m-24984421). The BytePlus adapter
#: sends any image as a `reference_image` in all three task types (the role travels in
#: the prompt, which names product, place and style for both the clip and the reel
#: edit), so every mode takes all three — an «Igual al original» part too (Deivid's
#: decision, 2026-11-09). Kept as a table so one mode can be narrowed in one line.
PART_MODE_IMAGE_ROLES: Mapping[str, frozenset[str]] = {
    "reference": frozenset(CLIP_IMAGE_ROLES),
    "extend": frozenset(CLIP_IMAGE_ROLES),
    "edit": frozenset(CLIP_IMAGE_ROLES),
    # EF-02: «Tu video, con efectos» sends nothing to Seedance — it takes no photo
    "local": frozenset(),
}


def parent_images(media: MediaInputs, unroled: str = "product") -> tuple[tuple[str, str], ...]:
    """The parent's images as `(key, role)`, in the owner's order: its `clip_image_keys`
    with `clip_image_roles` (no roles = every one `unroled`: the product, or — m-24985141,
    a parent without a product at compiler 5 — a style reference, `unroled_image_role`),
    else — a parent from before m-24984421 — its `product_keys` as products."""
    if media.clip_image_keys:
        keys = media.clip_image_keys
        roles = media.clip_image_roles
        if len(roles) != len(keys):
            roles = (unroled,) * len(keys)
        return tuple(zip(keys, roles, strict=True))
    return tuple((key, "product") for key in media.product_keys)


def part_images(
    media: MediaInputs, mode: str, unroled: str = "product"
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The images a part in `mode` takes from its parent, `(keys, roles)`: the roles its
    mode admits (`PART_MODE_IMAGE_ROLES`), each key once, at most `CLIP_MAX_IMAGES`."""
    admitted = PART_MODE_IMAGE_ROLES[mode]
    pairs = [(key, role) for key, role in parent_images(media, unroled) if role in admitted]
    unique = list(dict(pairs).items())[:CLIP_MAX_IMAGES]
    return tuple(k for k, _ in unique), tuple(r for _, r in unique)


def part_brief_with(parent: ContentBrief, old: ContentBrief, changes: PartChanges) -> ContentBrief:
    """A part's brief with `changes` applied — its description and its photos, never its
    mode: what «Crear otra versión» writes, and (m-24921082) «Cambiar» of a part that did
    not come out. A photo keeps the role the part (else its parent) gave it; a new one is
    the product — or, without a product at compiler 5, a style reference
    (`unroled_image_role`, m-24985141). Pure."""
    part = old.media.part
    if part is None:
        raise ValueError("not the brief of a part")
    description = part.description if changes.description is None else changes.description
    description = description.strip()[:PART_DESCRIPTION_MAX]
    notices = tuple(n for n in part.notices if not (n == "describe_it" and description))
    media_update: dict[str, Any] = {
        "part": part.model_copy(update={"description": description, "notices": notices})
    }
    if changes.photo_keys is not None:
        photos = tuple(dict.fromkeys(changes.photo_keys))[:CLIP_MAX_IMAGES]
        unroled = unroled_image_role(parent)
        had = {
            **dict(parent_images(parent.media, unroled)),
            **dict(zip(old.media.clip_image_keys, old.media.clip_image_roles, strict=False)),
        }
        media_update["clip_image_keys"] = photos
        media_update["clip_image_roles"] = tuple(had.get(key, unroled) for key in photos)
    return ContentBrief.model_validate(
        {**old.model_dump(), "media": {**old.media.model_dump(), **media_update}}
    )


def _child_brief(
    parent: ContentBrief,
    plan: VideoPartPlan,
    index: int,
    window: str | None,
    *,
    extend_own: SourceSegment | None = None,
) -> ContentBrief:
    """A part's own brief: a `CLIP` of the part's generation length in the part's mode,
    with the parent's product photos as its references (its words come from the
    parent's text, not from Claude). No logo, no brand resource and no subtitles: a
    part is one shot of a video joined later, which carries them once (VE-09).

    An `edit` part edits a window of the original reel. VE-09: the creative worker cuts
    it into the part's own folder when the part is made (`source_window` needs the
    part's draft id), so none is needed here; a `window` cut beforehand is kept (it is
    a key of the piece like any other, checked by `_key_problems` before any read)."""
    media = parent.media
    # m-24985141: a photo without a role is the product, or — no product chosen, compiler
    # 5 — a style reference (`unroled_image_role`); a brief before compiler 5 is unchanged
    unroled = unroled_image_role(parent)
    photos, roles = part_images(media, plan.mode, unroled)
    if plan.clip_image_keys is not None:
        photos = plan.clip_image_keys
        roles = plan.clip_image_roles or (unroled,) * len(photos)
    # m-25129406: an «extend» part of a Clip right after the owner's own video continues it
    part = PartRef(index=index, extend_own=extend_own, **plan.model_dump())
    video_keys = plan.clip_video_keys
    if plan.mode == "edit" and not video_keys and window:
        video_keys = (window,)
    child_media = media.model_dump()
    child_media.update(
        parts=(),
        parts_removed=(),
        parts_provenance=None,  # the plan's (VE-14), the parent's alone
        parts_request=None,  # the owner's ask (m-24921081), the parent's alone
        video_recipe=None,  # ED-15: the whole video's recipe, the parent's alone
        owner_rebuild=None,  # m-25388633: the Clip's own change, never a part's
        copied_from=None,  # m-25388360: a new part is a copy of nothing
        part=part,
        duration_seconds=part.generation_seconds,
        clip_reference_mode=CLIP_MODE_OF_PART[plan.mode],
        # EF-02: the child carries its part's recipe, never the parent's whole-video text
        # (`video_pipeline.recipe_of` reads a child's from `part`); the effects pipeline
        # version is the server's to stamp
        effects=plan.effects,
        text_layers=plan.text_layers,
        segments=plan.segments,
        mode_rule_version=plan.mode_rule_version,
        mode_reason=plan.mode_reason,
        mode_changed_by_owner=plan.mode_changed_by_owner,
        effects_pipeline_version=0,
        clip_image_keys=photos,
        clip_image_roles=roles,
        clip_video_keys=video_keys,
        clip_first_frame_key=None,
        clip_last_frame_key=None,
        clip_audio_keys=plan.clip_audio_keys,
        clip_subtitles=False,
        brand_logo_key=None,
        clip_logo=None,
        brand_logo_reference_keys=(),
        brand_logo_placement=None,
        brand_logo_in_scene=True,
        brand_element_keys=(),
    )
    return ContentBrief.model_validate(
        {
            **parent.model_dump(),
            "kind": ContentKind.CLIP,
            "format": ContentFormat.REELS_9_16,
            "variants_requested": 1,
            "media": child_media,
        }
    )


#: m-24984421: how many times `create_parts` starts again on a plan saved meanwhile.
_PLAN_MOVED_RETRIES = 3


class _PlanMoved(Exception):
    """The parent's plan changed between `create_parts`' first read and its lock."""


class PartsPlanBusy(Exception):
    """m-24984421: the parent's plan was saved again on each of `create_parts`'
    `_PLAN_MOVED_RETRIES` attempts. Nothing was written and asking again is safe. No
    client text yet: the screen chooses its words (`reason` = "plan_busy")."""

    reason = "plan_busy"


@dataclass(frozen=True)
class PartBefore:
    """The part an «extend» part continues, as the dollar cap's estimate needs it."""

    part: VideoPartPlan | PartRef
    #: its file already exists (or may): what will be cut of it cannot be told without
    #: reading it, so it is priced whole
    made: bool = False


def extend_input_seconds(brief: ContentBrief, before: PartBefore | None) -> float:
    """The input video seconds an «extend» part's brief will be billed for, told before
    anything is made (no file is read), never fewer than what is sent:

    - after the owner's own video: the whole seconds of its stretch (`own_tail_seconds`);
    - after another part: what that part's file lasts (`generation_seconds`), or, with the
      visible cut on and the part still to be made, what of it is shown (`visible_cut`);
    - the part before unknown: the most a part lasts.

    BytePlus's minimum with video input is included (`billed_video_seconds`)."""
    part = brief.media.part
    assert part is not None
    own = part.extend_own
    if own is not None:
        seconds = float(own_tail_seconds(max(own.end_s - own.start_s, EXTEND_SOURCE_MIN_S)))
    elif before is None:
        seconds = float(PART_MAX_SECONDS)
    else:
        previous = before.part
        length = previous.generation_seconds
        seconds = float(length)
        # an «edit» part's place in its window is only known once cut: sent whole
        if extend_visible_cut_on() and not before.made and previous.mode != "edit":
            made_as = {**previous.model_dump(mode="json"), "generation_seconds": length}
            window = visible_cut({"part": made_as}, seconds)
            if window is not None:
                seconds = window[1] - window[0]
    out = brief.media.duration_seconds
    return billed_video_seconds(out, seconds) - out


class PartsService:
    """The parts of a video by parts, over the content service's own collaborators."""

    def __init__(
        self,
        content: ContentService,
        *,
        weights: CreationWeights | None = None,
        require_queue: Callable[[], bool] = queue_enabled,
    ) -> None:
        self._content = content
        self._weights = weights or load_weights()
        self._queue_enabled = require_queue

    @property
    def _repo(self) -> Any:
        return self._content.repository

    def _unit(self, tenant_id: UUID) -> AbstractContextManager[Any]:
        """One transaction across every repository, ledger and outbox call (Postgres);
        the in-memory doubles have no transaction to share."""
        if isinstance(self._repo, PostgresContentRepository):
            return tenant_unit_of_work(tenant_id)
        return nullcontext()

    def _parent(self, tenant_id: UUID, parent_id: UUID) -> tuple[DraftRecord, ContentBrief]:
        parent = self._repo.get_draft(tenant_id=tenant_id, draft_id=parent_id)
        if parent is None or parent.parent_draft_id is not None:
            raise UnknownDraft(str(parent_id))  # another business's reads the same (RLS)
        brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=parent.brief_id)
        if brief is None or not brief.kind.is_parts_parent:
            raise UnknownDraft(str(parent_id))
        return parent, brief

    def _has_text(self, tenant_id: UUID, parent: DraftRecord) -> bool:
        if parent.status in (DRAFTING, FAILED):
            return False
        variants = self._repo.variants_for(tenant_id=tenant_id, draft_id=parent.id)
        return any((v.fidelity or {}).get("passed") for v in variants)

    def estimated_usd(
        self,
        briefs: Sequence[ContentBrief],
        *,
        before: Mapping[int, PartBefore] | None = None,
    ) -> Decimal:
        """N9: what the parts may cost the team together (preview + final at p95).
        `before`: by the index of an «extend» part, the part it continues when that one is
        not among `briefs` (where it is the one at the index right before)."""
        made_here = {
            part.index: PartBefore(part)
            for part in (brief.media.part for brief in briefs)
            if part is not None
        }
        total = Decimal(0)
        for brief in briefs:
            media = brief.media
            if media.clip_reference_mode == "local":
                continue  # EF-06: made here, from the owner's own video — USD 0
            videos, input_seconds = len(media.clip_video_keys), None
            if media.part is not None and media.part.mode == "extend":
                # its video is only there once made: what it will be is told from the plan
                index = media.part.index
                previous = (before or {}).get(index) or made_here.get(index - 1)
                videos, input_seconds = 1, extend_input_seconds(brief, previous)
            total += self._weights.generated_video_usd(
                media.duration_seconds,
                reference_videos=videos,
                input_video_seconds=input_seconds,
                audio=media.clip_audio,
            )
        return total

    def _parts_before(
        self,
        tenant_id: UUID,
        existing: Sequence[DraftRecord],
        children: Sequence[ContentBrief],
    ) -> dict[int, PartBefore]:
        """For the «extend» parts of `children` that continue a part already created: that
        part, read from its own brief (`estimated_usd`)."""
        records = {record.part_index: record for record in existing}
        found: dict[int, PartBefore] = {}
        for child in children:
            part = child.media.part
            if part is None or part.mode != "extend":
                continue
            record = records.get(part.index - 1)
            if record is None:
                continue
            brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
            if brief is not None and brief.media.part is not None:
                found[part.index] = PartBefore(brief.media.part, made=record.status != DRAFTING)
        return found

    def create_parts(
        self,
        *,
        tenant_id: UUID,
        parent_id: UUID,
        user_id: UUID,
        analysis: ReelAnalysis | None = None,
        windows: Mapping[int, str] | None = None,
        part_indexes: Sequence[int] | None = None,
    ) -> list[UUID]:
        """Create the parts of the parent's plan that do not exist yet — every one, or
        those of `part_indexes` (m-24921081: «Probar solo la parte 1» is `(1,)`, «Crear
        esta parte» `(n,)`) — all of them or none: the ids of the parts asked for (every
        part of the plan when `part_indexes` is None), in plan order.

        Refused (nothing written) without the generation queue (`PartsUnavailable`), while
        the parent has no text (`ParentTextMissing`), with a part asked for still to
        describe (`PartNeedsDescription`), an `extend` on a cut of 10 s or less
        (`ExtendTooShort`) or out of order (`ExtendOutOfOrder`), an `extend` asked for
        while the part it continues is neither created nor asked for (`PartNeedsPrevious`),
        when the dollar cap cannot pay their estimate (`PartsOverBudget`, checked once),
        when the month cannot pay their vistas previas (`NotEnoughCreations`), and under a
        video whose files were purged (`PartChangeRefused`, m-24921069). An index outside
        the plan is `UnknownDraft`.
        Idempotent: a part that exists is returned, never made (nor charged) twice.

        m-24984421: the plan is read again under the parent's lock; one saved meanwhile
        (`parts_plan.save_parts_plan`, same lock) restarts the whole preparation, so the
        children always follow the plan the parent keeps (`planned` of the join). Saved
        again on every attempt: `PartsPlanBusy`, nothing written."""
        for _ in range(_PLAN_MOVED_RETRIES):
            try:
                return self._create_parts_once(
                    tenant_id=tenant_id,
                    parent_id=parent_id,
                    user_id=user_id,
                    analysis=analysis,
                    windows=windows,
                    part_indexes=part_indexes,
                )
            except _PlanMoved:
                continue
        raise PartsPlanBusy("the parts plan kept changing while the parts were made")

    def _create_parts_once(
        self,
        *,
        tenant_id: UUID,
        parent_id: UUID,
        user_id: UUID,
        analysis: ReelAnalysis | None,
        windows: Mapping[int, str] | None,
        part_indexes: Sequence[int] | None = None,
    ) -> list[UUID]:
        if not self._queue_enabled():
            raise PartsUnavailable()
        parent, brief = self._parent(tenant_id, parent_id)
        plan = brief.media.parts
        # Validate persisted and programmatically assembled plans before any child,
        # preview charge or queue write, including paths that never used the edit API.
        for part in plan:
            VideoPartPlan.model_validate(part.model_dump())
        # m-24985192: a part the owner removed is never made again — «Crear las que
        # faltan» is the plan minus the parts made minus the parts removed
        removed = removed_part_indexes(self._repo, tenant_id=tenant_id, parent_id=parent_id)
        asked = (
            [index for index in range(1, len(plan) + 1) if index not in removed]
            if part_indexes is None
            else sorted(set(part_indexes))
        )
        if not asked or any(not 1 <= index <= len(plan) for index in asked):
            raise UnknownDraft(f"{parent_id}#{asked}")
        taken_out = [index for index in asked if index in removed]
        if taken_out:
            raise PartRemoved(taken_out[0])
        existing = self._repo.parts_of(tenant_id=tenant_id, parent_id=parent_id)
        made_before = {child.part_index: child.id for child in existing}
        wanted = [index for index in asked if index not in made_before]
        if not wanted:
            return [made_before[index] for index in asked]
        # VE-13: while «Sigue a la anterior» is switched off (`QUALIFY_PARTS_EXTEND`, until
        # a paid draft test proves it), an active `extend` still to be made blocks new
        # work (never silently made `reference`); one whose child exists already does not.
        if not extend_available() and any(
            part.mode == "extend" and index not in removed and index not in made_before
            for index, part in enumerate(plan, 1)
        ):
            raise PartsExtendUnavailable()
        # EF-06: a `local` part («Tu video, con efectos») is made by the creative worker
        # from its stretches at cost 0 (`video_pipeline.local`), like any other part's
        # child — its recipe checked by `prepare_new_generation` before any row
        source_entries = (*plan, *brief.media.parts_removed)
        if analysis is None:
            check_split_parts_for_tenant(tenant_id=tenant_id, parts=source_entries)
        else:
            check_split_parts(source_entries, analysis)
        if not self._has_text(tenant_id, parent):
            raise ParentTextMissing()
        for index in wanted:
            part = plan[index - 1]
            if "describe_it" in part.notices and not part.description.strip():
                raise PartNeedsDescription(index)
        check_extend_parts(plan, analysis)
        for index in wanted:
            # «Sigue a la anterior» continues the part before it: never made alone
            follows = index - 1
            if (
                plan[index - 1].mode == "extend"
                and follows not in removed
                and follows not in made_before
                and follows not in wanted
            ):
                raise PartNeedsPrevious(index)
        children: list[ContentBrief] = []
        voice_version, pipeline_version = 0, ""
        for index in wanted:
            part = plan[index - 1]
            if part.mode == "extend" and index - 1 in removed:
                # m-24985192: the part it continued was removed — made «Nueva, inspirada
                # en el original», as `PartRecovery.remove_part` does to a made one
                part = part.model_copy(update={"mode": "reference"})
            child = _child_brief(brief, part, index, (windows or {}).get(index))
            child, voice_version, pipeline_version = self._content.prepare_new_generation(
                tenant_id=tenant_id, brand_id=parent.brand_id, brief=child
            )
            children.append(child)
        budget = self._repo.budget_state(tenant_id=tenant_id, brand_id=parent.brand_id)
        if budget is not None and budget.hard_stop:
            estimate = self.estimated_usd(
                children, before=self._parts_before(tenant_id, existing, children)
            )
            if estimate > budget.remaining_usd:
                raise PartsOverBudget(estimated_usd=estimate, remaining_usd=budget.remaining_usd)
        ids = [uuid4() for _ in children]
        creations = self._content.creations
        charges = [
            PreviewCharge(draft_id=child_id, revision=1, price=weight_for(child))
            for child_id, child in zip(ids, children, strict=True)
        ]
        dispatcher = self._content.dispatcher
        with self._unit(tenant_id) as session:
            if session is not None:
                # two concurrent asks: the parent's row lock serializes them, and the
                # second one finds the first one's parts (never a duplicate part_index)
                status = session.execute(
                    text("SELECT status FROM content_drafts WHERE id = :p FOR UPDATE"),
                    {"p": parent_id},
                ).scalar()
                refuse_if_parent_purged(session, parent_id)  # m-24921069
                if status == REJECTED:  # m-25434896: before any preview is charged
                    raise PartsDiscarded(DISCARDED_PARENT_TEXT)
            made = {
                child.part_index: child.id
                for child in self._repo.parts_of(tenant_id=tenant_id, parent_id=parent_id)
            }
            if all(index in made for index in asked):
                return [made[index] for index in asked]  # a concurrent ask made them
            if set(made) != set(made_before):
                raise _PlanMoved()  # parts made meanwhile: prepare again from them
            # m-24984421: the owner may have saved another plan between the first read
            # and the lock — never make children of a plan the parent no longer keeps.
            # This read sees a save committed before we got the lock because
            # `tenant_session`/`tenant_unit_of_work` run at READ COMMITTED (the Postgres
            # default; `qualify_shared.db` never changes it — `SHOW transaction_isolation`
            # measured 2026-11-09): each statement takes a new snapshot, and
            # `save_parts_plan` holds this same row lock until it commits.
            _, locked = self._parent(tenant_id, parent_id)
            if locked.media.parts != plan:
                raise _PlanMoved()
            # EF-15: every `local` part is one local build today — all of them fit in
            # the day's cap or none is made (before any row, charge or job)
            check_local_daily_cap(
                self._repo,
                tenant_id=tenant_id,
                asking=sum(1 for child in children if is_local_recipe(child)),
            )
            if creations is not None:
                # before any row: all of them or none (the ledger checks again under the
                # brand's lock when it charges)
                short = creations.balance(tenant_id=tenant_id, brand_id=parent.brand_id).shortfall(
                    summed_price(charges)
                )
                if short is not None:
                    raise short
            for index, child_id, child in zip(wanted, ids, children, strict=True):
                self._repo.insert_brief_and_draft(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    brief=child,
                    voice_profile_version=voice_version,
                    pipeline_version=pipeline_version,
                    draft_id=child_id,
                    parent_draft_id=parent_id,
                    part_index=index,
                )
            if creations is not None:
                creations.charge_many(
                    tenant_id=tenant_id, brand_id=parent.brand_id, charges=charges
                )
            if dispatcher is not None:
                for child_id in ids:
                    dispatcher.dispatch_generation(tenant_id=tenant_id, draft_id=child_id)
        made_now = {**made_before, **dict(zip(wanted, ids, strict=True))}
        return [made_now[index] for index in asked]

    def regenerate_part(
        self,
        *,
        tenant_id: UUID,
        parent_id: UUID,
        part_index: int,
        changes: PartChanges,
        user_id: UUID,
    ) -> UUID:
        """«Crear otra versión» of ONE part: a new brief with the new description and
        photos (the mode stays), then `reject(regenerate=True)` — 1 vista previa at the
        part's `revision + 1`. The siblings are not touched; the versions made before
        keep their own brief. Returns the part's draft id.

        VE-10b: a part of an APPROVED whole video sends the parent back to the gate
        (`DraftTrigger.PART_CHANGED`) in the same transaction: its new joined preview is
        approved again, which charges only the parts made again (the others' seconds
        were charged at their own revision). A staged or published parent refuses it
        (`InvalidTransition`), with nothing written."""
        parent, parent_brief = self._parent(tenant_id, parent_id)
        child = next(
            (
                c
                for c in self._repo.parts_of(tenant_id=tenant_id, parent_id=parent_id)
                if c.part_index == part_index
            ),
            None,
        )
        if child is None:
            raise UnknownDraft(f"{parent_id}#{part_index}")
        old = self._repo.get_brief(tenant_id=tenant_id, brief_id=child.brief_id)
        if old is None or old.media.part is None:
            raise UnknownDraft(str(child.id))
        new = part_brief_with(parent_brief, old, changes)
        if is_local_recipe(new):
            # EF-15: refused before the new brief is written (`reject` checks again under
            # the fence, where the count is serialized)
            check_local_daily_cap(self._repo, tenant_id=tenant_id)
        with self._unit(tenant_id) as session:
            if session is not None:
                fence: AbstractContextManager[Any] = part_changing(
                    session, tenant_id, parent_id, child.id, "part_redone"
                )
            else:
                fence = self._changing_in_memory(tenant_id, parent, child)
            with fence:
                self._change_part(tenant_id, child, new, part_index, user_id)
        return child.id

    def _change_part(
        self, tenant_id: UUID, child: DraftRecord, new: ContentBrief, part_index: int, user_id: UUID
    ) -> None:
        self._repo.replace_brief(tenant_id=tenant_id, draft_id=child.id, user_id=user_id, brief=new)
        # a refusal (no vista previa left, a piece mid-generation) rolls the new brief back
        # with it: the part keeps the brief it had
        self._content.reject(
            tenant_id=tenant_id,
            draft_id=child.id,
            reason=f"Pediste otra versión de la parte {part_index}",
            user_id=user_id,
            regenerate=True,
        )

    @contextmanager
    def _changing_in_memory(
        self, tenant_id: UUID, parent: DraftRecord, child: DraftRecord
    ) -> Iterator[None]:
        """`part_changing` for the in-memory doubles (no transaction, no queue)."""
        if parent.status in (STAGED, PUBLISHED):
            raise PartChangeRefused(PART_SCHEDULED_TEXT)
        back = (
            apply_transition(parent.status, DraftTrigger.PART_CHANGED)
            if parent.status == APPROVED
            else None
        )
        if child.status == APPROVED:
            unmade = tuple(
                asset.id
                for asset in self._repo.draft_videos_for(tenant_id=tenant_id, draft_id=child.id)
                if (draft_state(asset.params) or {}).get("status") != PART_FINAL
            )
            if unmade:
                self._content._refund_final_part(tenant_id, child.id, "part_redone", unmade)
        yield
        if back is not None:
            self._repo.update_status(
                tenant_id=tenant_id, draft_id=parent.id, new_status=back, failure_reason=None
            )

    def parts(self, *, tenant_id: UUID, parent_id: UUID) -> tuple[PartSummary, ...]:
        """«Parte N de M» for the parent's screen: every planned part with its child's
        state (planned before `create_parts`)."""
        _, brief = self._parent(tenant_id, parent_id)
        plan = brief.media.parts
        children = {
            c.part_index: c for c in self._repo.parts_of(tenant_id=tenant_id, parent_id=parent_id)
        }
        removed = removed_part_indexes(self._repo, tenant_id=tenant_id, parent_id=parent_id)
        kept = [(index, entry) for index, entry in enumerate(plan, start=1) if index not in removed]
        out: list[PartSummary] = []
        for number, (index, entry) in enumerate(kept, start=1):
            child = children.get(index)
            shown: Any = entry
            if child is not None:
                child_brief = self._repo.get_brief(tenant_id=tenant_id, brief_id=child.brief_id)
                if child_brief is not None and child_brief.media.part is not None:
                    shown = child_brief.media.part
            out.append(
                PartSummary(
                    index=index,
                    total=len(kept),
                    draft_id=None if child is None else child.id,
                    status=PLANNED if child is None else child.status,
                    mode=shown.mode,
                    seconds=shown.seconds,
                    description=shown.description,
                    notices=tuple(shown.notices),
                    number=number,
                )
            )
        return tuple(out)


__all__ = [
    "NOTICE_TEXTS",
    "PART_MODE_IMAGE_ROLES",
    "PARENT_TEXT_CAP_TEXT",
    "PARENT_TEXT_DAILY_CAP",
    "PART_MAX_SECONDS",
    "PLANNED",
    "ExtendOutOfOrder",
    "ExtendTooShort",
    "ParentTextCapReached",
    "ParentTextMissing",
    "PartChanges",
    "PartNeedsDescription",
    "PartNeedsPrevious",
    "PartRemoved",
    "PartSummary",
    "PartsOverBudget",
    "PartsPlanBusy",
    "PartsRepository",
    "PartsService",
    "PartsUnavailable",
    "PARTS_VIDEO_RETIRED_TEXT",
    "PartsExtendUnavailable",
    "PartsVideoRetired",
    "refuse_new_video_by_parts",
    "video_by_parts_retired",
    "PartsLocalUnavailable",
    "PartsSourceInvalid",
    "check_split_parts",
    "check_split_parts_for_tenant",
    "check_extend_parts",
    "check_parent_text_cap",
    "is_vertical",
    "mark_parent_dirty",
    "open_parent_join_final",
    "PART_FINAL_IN_FLIGHT_TEXT",
    "POST_FINAL_IN_FLIGHT_TEXT",
    "VIDEO_FINAL_IN_FLIGHT_TEXT",
    "PART_PUBLISHING_TEXT",
    "DISCARDED_PARENT_TEXT",
    "PART_SCHEDULED_TEXT",
    "PURGED_PARENT_TEXT",
    "PartChangeRefused",
    "PartsDiscarded",
    "lock_parent_for_part_change",
    "refuse_if_parent_purged",
    "removed_part_indexes",
    "part_changing",
    "finals_to_give_back",
    "lock_finals",
    "retire_unmade_final",
    "withdraw_queued_finals",
    "neutral_people",
    "parent_images",
    "part_images",
    "part_brief_with",
    "part_label",
    "part_window",
    "join_unique",
    "plan_from_analysis",
    "shot_description",
    "clip_description",
    "product_noun",
    "reel_product_noun",
    "ReelProductNoun",
]
