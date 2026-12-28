"""«Mejorar con IA» the words of a Clip (m-25367364, plan `plan-m-25367364-textos-ia`): Claude
Haiku 5.5 proposes THREE approaches of one text of the owner's video — what the avatar says
(`avatar_script`), the text over the picture (`on_screen`) or the publication's caption
(`caption`). The owner reads them, picks one, edits it or discards them all; a text the owner
did not see is never used (the screen is carril B, a later PR).

**What the server trusts.** Only ids from the editor: the brand, the product (optional), the
draft (a Clip), and the text's own stable key (`subject_key`). The product, the Brand Kit and
the draft's title are read here through `tenant_session` (RLS); the text the owner wrote and
what they say the video is about (`about`) come from the editor — they are the owner's own
words, the thing being improved. With the switch off (`QUALIFY_CLIP_TEXT_AI`) the request is
refused with `switched_off` before anything is read.

**The prompts** (`PROMPT_VERSIONS`): plain neutral Spanish, «tú», no English words, no
price, promotion or date that is not in what the owner gave (and those the owner wrote are
kept), every version names what the business offers and who offers it, no figure beyond the
owner's and the brand's own (the catalog price is never sent), and the brand's voice — positioning,
audience, the four tone axes, banned words and claims, and for the caption its length and
emoji policy. One strict tool per target with one property per approach plus `added_facts`;
a refusal or a listed fact is a failed suggestion. They speak to one person, invent no
smells, scenes or first-person tastes and turn the owner's English words into Spanish. A
figure in an answer that is neither in the owner's material nor in the brand's texts (name,
positioning, audience and product category) drops that approach (the amounts check of
`context_ai`). A figure only the brand states is accepted only when it is used as the brand
uses it: counting the same thing, as an hour in both, or inside the name of the business or
the category; never next to a currency or a percent, nor as «NxM». A currency symbol is only
accepted when the owner wrote one. A price the owner did not give is dropped even when the
brand's texts state it. The caption goes through the brand's `check_hard_rules`
(banned words and claims, length, emojis). The Brand Kit's palette and typefaces are
left out on purpose.

**The owner's data.** `clip_text_data` reads prices, deals, hours and dates with their
meaning; `missing_owner_data` (no model) and the figure checks compare those. The missing
data is read from the owner's text AND `about` together; a version that does not say one of
their data is NOT dropped: `ClipTextSuggestion.missing` lists them and the complete versions
go first.

**Length.** The avatar's script must fit the seconds the block lasts:
`script_seconds = ceil(chars / 15)`, at most 30 s (the prompt aims 10 % below and says it in
characters AND words, with an example). The on-screen text takes about 12 characters per
visible second, between 25 and 120 (the prompt never asks for more than 60). Only the
approaches that fit are returned — never cut in silence — and when none does it is
`text_suggestion_failed`, which COUNTS for the day (it was paid).

**Free for the owner, capped for us.** Each tap is ONE `creative_usage_events` row
(`unit = 'clip_text_suggestion'`, `suggestion_ledger`), RESERVED at US$0.02 before the call
(three approaches) and settled to what was billed, or voided when nothing was: a tap counts
once however many approaches it returns. At most 10 a text and 30 a business per day of the
business (`tenants.timezone`), shared by the three targets and apart from the character's,
and the brand's monthly dollar cap must hold the reservation. A repeated tap
(`uuid5(tenant:subject_key:request_key)` already there) is `suggestion_repeated` and the
model is NOT called. The call is also booked to the consumption ledger by `claude_tools`
(feature `textos-video-ia`).

Never retried: the client is built with `max_retries=0` and the service asks once. There is
no HTTP route here.
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, Any, Final, Protocol
from uuid import UUID, uuid5

from pydantic import ValidationError
from qualify_creative.brand.fidelity import (
    RULE_BANNED_WORD,
    RULE_CAPTION_LENGTH,
    RULE_EMOJI_POLICY,
    RULE_FORBIDDEN_CLAIM,
    check_hard_rules,
)
from qualify_creative.creations import CHARS_PER_SECOND
from qualify_creative.schemas import VIDEO_TEXT_MAX, CopyPayload, VideoTextLayer
from qualify_shared import observability

from qualify_api.claude_tools import (
    Attribution,
    BudgetExhausted,
    ClaudeToolError,
    ClientFactory,
    DollarMeter,
    Meter,
    MissingAPIKey,
    ModelConfig,
    api_key_from_env,
    create_turn,
    forced_or_auto,
    strict_tool,
    tool_uses,
)
from qualify_api.creative.character_line_ai import (
    CHARS_PER_WORD,
    LineProduct,
    PostgresLineReads,
    no_retry_client,
)
from qualify_api.creative.clip_avatar import (
    AVATAR_BLOCK_MAX_SECONDS,
    ClipAvatarRefused,
    script_seconds,
    switch_on,
)
from qualify_api.creative.clip_text_data import (
    _AMPM,
    _BS,
    _CURRENCIES,
    _DAYPART_PHRASES,
    _DISCOUNT_WORD,
    _HOUR_LEADS,
    _HOUR_MARKS,
    _NOT_COUNTED,
    _PERCENT,
    _TIME,
    _UNITS,
    _VES,
    _WEEKDAYS,
    OwnerDatum,
    OwnerDatumKind,
    _at,
    _clock,
    _content,
    _is_number,
    _Number,
    _numbers,
    _read_words,
    _tokenize,
    missing_owner_data,
    owner_words,  # noqa: F401 — the `textos_clip` eval reads it from here
    read_data,
    says,
)
from qualify_api.creative.context_ai import _amounts, _plain
from qualify_api.creative.suggestion_ledger import (
    CapReached,
    PostgresSuggestionLedger,
    Reserved,
)

if TYPE_CHECKING:
    from qualify_creative.schemas import BrandKit

logger = logging.getLogger("qualify_api.creative.clip_text_ai")

TEXT_MODEL: Final = ModelConfig("claude-haiku-5-5", effort="low")
#: The function the consumption ledger books these calls to (m-24955649).
FEATURE: Final = "textos-video-ia"
SWITCH: Final = "QUALIFY_CLIP_TEXT_AI"
#: Room for low-effort thinking plus a three-approach tool call (a caption is the longest).
MAX_TOKENS: Final = 4096
#: The run's dollar meter AND the reservation of one tap (three approaches, P2): a ~2K-token
#: prompt and the whole `MAX_TOKENS` at Haiku 5.5's card cost about US$0.004.
TEXT_MAX_USD: Final = Decimal("0.02")
SUBJECT_DAILY_SUGGESTIONS: Final = 10
BUSINESS_DAILY_SUGGESTIONS: Final = 30
#: `creative_usage_events.unit` of one tap, and of a reservation whose call billed nothing.
USAGE_UNIT: Final = "clip_text_suggestion"
RELEASED_UNIT: Final = "clip_text_suggestion_released"
REQUEST_KEY_MAX: Final = 100
_USAGE_NAMESPACE: Final = UUID("2d6a51c4-8b1e-4f0a-9c33-253673640001")
LOCK_SPACE: Final = "clip_text"
SUBJECT_LOCK_SPACE: Final = "clip_text_subject"

#: The avatar prompt aims this far below the seconds' characters, so a slightly long answer
#: still fits.
AVATAR_TARGET_RATIO: Final = 0.9
#: The on-screen text: about this many characters per visible second, never under 25 nor
#: over the schema's own 120.
ON_SCREEN_CHARS_PER_SECOND: Final = 12
ON_SCREEN_MIN_CHARS: Final = 25
ON_SCREEN_MAX_CHARS: Final = VIDEO_TEXT_MAX
#: The most the prompt asks of an on-screen text, however long it stays visible.
ON_SCREEN_AIM_CHARS: Final = 60
#: What the owner's `about` and `text` may carry into the prompt (bounds the input).
OWNER_TEXT_SENT_MAX: Final = 2000
#: The caption aims at this share of the brand's maximum.
CAPTION_TARGET_RATIO: Final = 0.9


class ClipTextTarget(StrEnum):
    AVATAR_SCRIPT = "avatar_script"
    ON_SCREEN = "on_screen"
    CAPTION = "caption"


PROMPT_VERSIONS: Final[Mapping[ClipTextTarget, str]] = {
    ClipTextTarget.AVATAR_SCRIPT: "clip-guion-v3",
    ClipTextTarget.ON_SCREEN: "clip-texto-pantalla-v3",
    ClipTextTarget.CAPTION: "clip-caption-v3",
}

#: The three approaches of one tap per target: the tool's property names (in the order the
#: cards show them) and what the model is told each one is.
APPROACHES: Final[Mapping[ClipTextTarget, tuple[tuple[str, str], ...]]] = {
    ClipTextTarget.AVATAR_SCRIPT: (
        ("directo", "DIRECTO: va al grano; lo esencial primero y lo que se invita a hacer claro."),
        ("cercano", "CERCANO: como le hablaría el dueño a un cliente de confianza; cálido."),
        (
            "con_gancho",
            "CON GANCHO: abre con una afirmación, una pregunta o un dato de los que se te dan "
            "que haga querer seguir viendo; no empieces con «¿Sabes…?».",
        ),
    ),
    ClipTextTarget.ON_SCREEN: (
        ("corto", "MÁS CORTO: pocas palabras, lo esencial."),
        ("llamado", "CON LLAMADO: termina invitando a hacer algo (pedir, visitar, escribir)."),
        (
            "curioso",
            "CURIOSO: despierta curiosidad sin prometer nada que los datos no digan y sin "
            "dejar preguntas sin respuesta.",
        ),
    ),
    ClipTextTarget.CAPTION: (
        ("directa", "MÁS DIRECTA: corta y al grano; lo esencial primero y la acción clara."),
        (
            "descriptiva",
            "MÁS DESCRIPTIVA: más detalles del producto o del lugar, solo los que dan los datos.",
        ),
        (
            "cercana",
            "MÁS CERCANA: como le hablaría el dueño a un cliente de confianza; cálida y con "
            "emoción, sin escenas que no contó.",
        ),
    ),
}
TOOL_NAMES: Final[Mapping[ClipTextTarget, str]] = {
    ClipTextTarget.AVATAR_SCRIPT: "propose_script",
    ClipTextTarget.ON_SCREEN: "propose_screen_text",
    ClipTextTarget.CAPTION: "propose_caption",
}

# -- codes the screen reads (never the text) ---------------------------------------------

SWITCHED_OFF: Final = "switched_off"
TEXT_NOTHING_TO_USE: Final = "text_nothing_to_use"
AVATAR_SECONDS: Final = "avatar_seconds"
PRODUCT_MISSING: Final = "product_missing"
DRAFT_MISSING: Final = "draft_missing"
TEXT_DAILY_CAP: Final = "text_daily_cap"
TEXT_BUSINESS_DAILY_CAP: Final = "text_business_daily_cap"
TEXT_BUDGET_CAP: Final = "text_budget_cap"
SUGGESTION_REPEATED: Final = "suggestion_repeated"
TEXT_SUGGESTION_FAILED: Final = "text_suggestion_failed"
TEXT_SUGGESTION_UNAVAILABLE: Final = "text_suggestion_unavailable"

# -- what the owner reads (Spanish, `qualify-copy-es`) ----------------------------------

REFUSAL_TEXT: Final[Mapping[str, str]] = {
    SWITCHED_OFF: ("Las sugerencias de textos aún no están listas. Mientras tanto, escríbelos tú."),
    TEXT_NOTHING_TO_USE: ("Cuéntanos en una frase de qué trata tu video y te proponemos el texto."),
    AVATAR_SECONDS: (
        f"El avatar puede hablar de 1 a {AVATAR_BLOCK_MAX_SECONDS} segundos. "
        "Cambia la duración y pide la sugerencia otra vez."
    ),
    PRODUCT_MISSING: (
        "No encontramos ese producto en tu catálogo. Elige otro o pide la sugerencia sin producto."
    ),
    DRAFT_MISSING: "No encontramos este video. Ábrelo de nuevo y vuelve a pedir la sugerencia.",
    TEXT_DAILY_CAP: (
        f"Ya usaste las {SUBJECT_DAILY_SUGGESTIONS} sugerencias de este texto hoy. "
        "Escríbelo tú o pide más mañana."
    ),
    TEXT_BUSINESS_DAILY_CAP: (
        f"Ya usaste tus {BUSINESS_DAILY_SUGGESTIONS} sugerencias de hoy. "
        "Escribe tú los textos; mañana tienes más."
    ),
    TEXT_BUDGET_CAP: (
        "Por ahora no podemos sugerir más textos. Escríbelos tú; tu video sigue igual."
    ),
    SUGGESTION_REPEATED: (
        "Ya estamos preparando esa sugerencia. Espera unos segundos; si no llega, pídela de nuevo."
    ),
    TEXT_SUGGESTION_FAILED: (
        "No nos salió una buena sugerencia esta vez. Pide otras o escríbelo tú."
    ),
    TEXT_SUGGESTION_UNAVAILABLE: (
        "Ahora no podemos sugerir textos. Inténtalo en unos minutos o escríbelo tú."
    ),
}

_CAP_CODES: Final[Mapping[str, str]] = {
    "repeated": SUGGESTION_REPEATED,
    "subject_cap": TEXT_DAILY_CAP,
    "business_cap": TEXT_BUSINESS_DAILY_CAP,
    "budget_cap": TEXT_BUDGET_CAP,
}


def left_today_text(left: int, *, subject: bool = False) -> str:
    """How many suggestions the owner still has today: `left` is the lower of both caps,
    `subject` whether the text's own cap is the one that binds (the business may still have
    suggestions for another text)."""
    where = " para este texto" if subject else ""
    if left <= 0:
        if subject:
            return "Ya no te quedan sugerencias para este texto hoy. Puedes pedirlas en otro."
        return "Ya no te quedan sugerencias hoy. Mañana tienes más."
    if left == 1:
        return f"Te queda 1 sugerencia{where} hoy."
    return f"Te quedan {left} sugerencias{where} hoy."


class ClipTextRefused(ClipAvatarRefused):
    """A suggestion refused or failed: a stable `code` for the screen and the owner's
    `owner_message` (never `str(exc)`, which is English)."""

    def __init__(self, code: str, raw: str = "") -> None:
        super().__init__(code, REFUSAL_TEXT[code], raw)


# -- the request and the answer -----------------------------------------------------------


@dataclass(frozen=True)
class ClipTextAsk:
    """What the editor asks. `text` is what the owner already wrote («Mejorar con IA»),
    empty to write one («Escribir con IA»); `about` what they say the video is about.
    `seconds`: for `avatar_script` how long the avatar speaks (1 to 30, required); for
    `on_screen` how long the text stays visible (None = no limit beyond 120 characters).
    `draft_id`: the Clip (required for the caption)."""

    target: ClipTextTarget
    text: str = ""
    about: str = ""
    product_id: UUID | None = None
    draft_id: UUID | None = None
    seconds: float | None = None
    language: str = "es"


@dataclass(frozen=True)
class ClipTextSuggestion:
    """The approaches that passed (1 to 3, those that keep all the owner's data first and
    otherwise in the order the cards show them), what the screen shows next to them and the
    provenance of the tap."""

    texts: tuple[str, ...]
    target: ClipTextTarget
    prompt_version: str
    model_id: str
    cost_usd: Decimal
    left_today: int
    #: Whether `left_today` is the text's own cap (else the business's).
    subject_cap_binds: bool = False
    #: Avatar only: how long the FIRST text takes aloud (`ceil(chars / 15)`).
    seconds_estimate: int | None = None
    #: The approach of each of `texts` (the complete ones go first, so not the cards' order).
    approaches: tuple[str, ...] = ()
    #: For each of `texts`, the owner's data it does not say (`missing_owner_data`).
    missing: tuple[tuple[OwnerDatum, ...], ...] = ()

    @property
    def left_today_text(self) -> str:
        return left_today_text(self.left_today, subject=self.subject_cap_binds)


class ClipTextReads(Protocol):
    def product(self, *, tenant_id: UUID, brand_id: UUID, product_id: UUID) -> LineProduct | None:
        """The ACTIVE Catálogo product of this brand, or None."""
        ...

    def draft_title(self, *, tenant_id: UUID, brand_id: UUID, draft_id: UUID) -> str | None:
        """The title of this brand's draft ("" when it has none), or None when there is no
        such draft."""
        ...

    def kit(self, *, tenant_id: UUID, brand_id: UUID) -> BrandKit | None: ...

    def brand_name(self, *, tenant_id: UUID, brand_id: UUID) -> str: ...


class ClipTextLedger(Protocol):
    def reserve(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        subject_key: UUID,
        event_id: UUID,
        bound_usd: Decimal,
        now: datetime,
        draft_id: UUID | None = None,
    ) -> Reserved:
        """Count, check and reserve in ONE step, or raise `CapReached`."""
        ...

    def settle(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        event_id: UUID,
        cost_usd: Decimal,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int,
        cache_creation_tokens: int,
        model_id: str,
    ) -> None: ...

    def release(self, *, tenant_id: UUID, brand_id: UUID, event_id: UUID) -> None: ...


def usage_event_id(tenant_id: UUID, subject_key: UUID, request_key: str) -> UUID:
    """One tap, one row: a repeated `request_key` of the same text is the same row."""
    return uuid5(_USAGE_NAMESPACE, f"{tenant_id}:{subject_key}:{request_key}")


def switch_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Whether suggestions may be asked. Read at call time (tests and a restart change it)."""
    return switch_on((os.environ if env is None else env).get(SWITCH))


# -- length ---------------------------------------------------------------------------------


def max_words(target_chars: int) -> int:
    """The word cap that goes with `target_chars` (at least 3)."""
    return max(3, target_chars // CHARS_PER_WORD)


def avatar_max_chars(seconds: int) -> int:
    """The most characters a script of `seconds` may have: `script_seconds` stays within."""
    return int(seconds * CHARS_PER_SECOND)


def on_screen_max_chars(seconds: float | None) -> int:
    """About 12 characters per visible second, between 25 and 120."""
    if seconds is None:
        return ON_SCREEN_MAX_CHARS
    return max(
        ON_SCREEN_MIN_CHARS, min(ON_SCREEN_MAX_CHARS, int(seconds * ON_SCREEN_CHARS_PER_SECOND))
    )


def aim_chars(max_chars: int, ratio: float = AVATAR_TARGET_RATIO) -> int:
    """What the prompt aims at: a share of the limit, so a slightly long answer still fits."""
    return max(10, int(max_chars * ratio))


#: Sentences of a known length, about no product in particular: the longest that fits the
#: target is shown as the size to aim for.
_LENGTH_EXAMPLES: Final = (
    "Pruébalo hoy y cuéntame qué tal.",
    "Si todavía no lo conoces, pasa a verlo y pregunta lo que quieras.",
    "Si todavía no conoces lo que hacemos, esta es tu invitación: pasa a verlo, pregunta lo "
    "que quieras y, cuando lo conozcas, cuéntanos qué te pareció, porque queremos saberlo.",
    "Hola, gracias por estar aquí. Si todavía no conoces lo que hacemos, esta es tu "
    "invitación: pasa a verlo con calma, pregunta todo lo que quieras saber y escoge lo que "
    "mejor te sirva. Y si ya nos conoces, cuéntanos cómo te fue, porque lo que nos dices nos "
    "ayuda a hacerlo mejor para ti.",
)


def length_example(target_chars: int) -> str:
    """The longest example sentence that fits `target_chars`."""
    fitting = [text for text in _LENGTH_EXAMPLES if len(text) <= target_chars]
    return max(fitting, key=len) if fitting else _LENGTH_EXAMPLES[0]


# -- the prompts ------------------------------------------------------------------------------

_COMMON_RULES: Final = (
    "- Español claro y neutro, cálido y natural. Háblale a una sola persona, de tú, en todo "
    "el texto, y concuerda género y número con lo que nombras. Si el dueño escribió «vengan» "
    "o «ustedes», pásalo a tú.\n"
    "- Sin jerga: evita palabras de un solo país (ponchar, parcero, chévere, chamo, bacán) y "
    "saludos que supongan si quien mira es hombre o mujer.\n"
    "- Escribe sin palabras en inglés. Si el dueño usó una palabra en inglés, cámbiala por su "
    "equivalente en español («delivery» → «a domicilio»). Los nombres del negocio y de los "
    "productos se dejan como están.\n"
    "- Propón TRES versiones distintas, una por enfoque, y respeta el largo máximo que se "
    "indica. Más corta está bien; más larga no sirve y se descarta.\n"
    "- Parte de lo que escribió el dueño y de los datos que se te dan. NO inventes hechos: "
    "ningún precio, promoción, descuento, fecha, horario, dirección, cifra, ingrediente, "
    "premio ni afirmación que no esté en esos datos. Las cifras que estén en los datos de la "
    "marca sí se pueden usar, siempre con el mismo sentido.\n"
    "- Si el dueño no escribió un precio, no digas ninguno.\n"
    "- No describas olores, sonidos, sabores, escenas del video ni pasos de preparación que "
    "el dueño no contó, y no pongas gustos ni opiniones en primera persona («mi favorita», "
    "«me encanta»). Si hay pocos datos, escribe menos.\n"
    "- Respeta la voz de la marca y sus palabras y afirmaciones prohibidas.\n"
    "- Si no hay texto del dueño, escríbelo a partir de lo que cuenta de su video.\n"
)

#: What «lo que escribió el dueño» is (`owner_words`).
_OWNERS_WORDS: Final = (
    "- Lo que escribió el dueño es su texto y, si no escribió ninguno, lo que cuenta de su video. "
)
#: The script and the caption keep it all and say who.
_KEEP_ALL: Final = (
    _OWNERS_WORDS
    + "Si ahí hay un precio, una promoción, una fecha o un horario, consérvalo igual en las "
    "tres versiones.\n"
    "- Cada versión nombra el producto, el servicio o lo que hace el negocio, y deja claro "
    "quién lo hace.\n"
)
#: An on-screen text is short: one order of what goes in.
_KEEP_ON_SCREEN: Final = (
    _OWNERS_WORDS + "Lo que entre de ahí va igual en las tres versiones, sin cambiar cifras, "
    "horas ni fechas, en este orden: primero el precio o la promoción, luego la fecha o el "
    "horario, luego el producto, y el negocio solo si cabe.\n"
)

SYSTEM_PROMPTS: Final[Mapping[ClipTextTarget, str]] = {
    ClipTextTarget.AVATAR_SCRIPT: (
        "Eres el guionista de un negocio pequeño. Te llega lo que el dueño quiere contar en "
        "un video corto y la voz de la marca. Escribe lo que dice en voz alta un avatar que "
        "habla a la cámara.\n\n"
        "Reglas sin excepción:\n"
        "- Es un texto para decir en voz alta: frases naturales, sin emojis, sin hashtags, "
        "sin arrobas y sin comillas. Escribe los números con letras: un precio, una "
        "promoción, una fecha o un horario del dueño conserva el mismo dato aunque lo "
        "escribas en letras.\n"
        "- Respeta el largo máximo en caracteres (contando espacios y signos) Y en "
        "palabras: el avatar tiene solo esos segundos para hablar. Antes de responder, "
        "cuenta las palabras de cada versión.\n" + _KEEP_ALL + _COMMON_RULES + "\n"
        "Responde ÚNICAMENTE llamando a la herramienta propose_script."
    ),
    ClipTextTarget.ON_SCREEN: (
        "Eres el redactor de los textos que aparecen sobre las imágenes de un video corto de "
        "un negocio pequeño. Te llega lo que el dueño quiere decir y la voz de la marca. "
        "Escribe el texto que se lee en pantalla.\n\n"
        "Reglas sin excepción:\n"
        "- Es un texto para leer de un vistazo: una sola frase, de 60 caracteres o menos "
        "siempre que se pueda, que se entienda sin sonido y diga qué se ofrece o qué hacer; "
        "no hagas una pregunta que quede sin respuesta. Sin emojis, sin hashtags y sin "
        "comillas.\n"
        "- Respeta el largo máximo en caracteres (contando espacios y signos): el texto "
        "está pocos segundos en pantalla.\n"
        "" + _KEEP_ON_SCREEN + _COMMON_RULES + "\n"
        "Responde ÚNICAMENTE llamando a la herramienta propose_screen_text."
    ),
    ClipTextTarget.CAPTION: (
        "Eres el redactor de las publicaciones de un negocio pequeño en redes sociales. Te "
        "llega lo que el dueño quiere contar de su video y la voz de la marca. Escribe el "
        "texto que acompaña la publicación del video.\n\n"
        "Reglas sin excepción:\n"
        "- Sin hashtags ni arrobas: el dueño los elige aparte. Sigue la política de emojis "
        "de la marca.\n"
        "- Respeta el rango de largo que se indica, en caracteres (contando espacios y "
        "signos). Con pocos datos, quédate cerca del mínimo, sin bajar de él.\n"
        + _KEEP_ALL
        + _COMMON_RULES
        + "\n"
        "Responde ÚNICAMENTE llamando a la herramienta propose_caption."
    ),
}


def _brand_lines(kit: BrandKit | None, brand_name: str, *, caption: bool) -> list[str]:
    lines = [f"Negocio: {brand_name}"] if brand_name else []
    if kit is None:
        return lines
    if kit.positioning.strip():
        lines.append(f"Qué ofrece la marca: {kit.positioning.strip()}")
    if kit.audience.strip():
        lines.append(f"A quién le habla: {kit.audience.strip()}")
    tone = kit.tone_axes
    lines.append(
        "Tono (0 a 100): "
        f"formal→casual {tone.formal_casual}, sobrio→entusiasta {tone.sober_enthusiastic}, "
        f"técnico→sencillo {tone.technical_plain}, breve→extenso {tone.brief_elaborate}"
    )
    if kit.banned_words:
        lines.append("Palabras prohibidas: " + ", ".join(kit.banned_words))
    if kit.forbidden_claims:
        lines.append("Afirmaciones prohibidas: " + "; ".join(kit.forbidden_claims))
    if caption:
        lines.append(f"Política de emojis: {kit.emoji_policy.value}")
    return lines


def caption_range(kit: BrandKit | None) -> tuple[int, int]:
    """The brand's caption length (min, max) — the Brand Kit's own targets."""
    if kit is None:
        from qualify_creative.schemas import LengthTargets  # noqa: PLC0415

        targets = LengthTargets()
    else:
        targets = kit.length_targets
    return targets.caption_min_chars, targets.caption_max_chars


def render_request(
    ask: ClipTextAsk,
    *,
    kit: BrandKit | None,
    brand_name: str,
    product: LineProduct | None,
    draft_title: str,
) -> str:
    """The user turn: the server's own reads and the owner's words, one fact per line. The
    price is NOT sent."""
    caption = ask.target is ClipTextTarget.CAPTION
    lines = ["MARCA", *_brand_lines(kit, brand_name, caption=caption), ""]
    about = ask.about.strip()[:OWNER_TEXT_SENT_MAX]
    text = ask.text.strip()[:OWNER_TEXT_SENT_MAX]
    lines.append("LO QUE EL DUEÑO CUENTA DE SU VIDEO")
    if draft_title.strip():
        lines.append(f"Título del video: {draft_title.strip()}")
    lines.append(f"De qué trata: {about}" if about else "De qué trata: (no lo dijo)")
    if text:
        lines += ["", "TEXTO QUE ESCRIBIÓ EL DUEÑO (mejóralo y conserva su intención)", text]
    if product is not None:
        lines += ["", "PRODUCTO", f"Nombre: {product.name}"]
        if product.category.strip():
            lines.append(f"Categoría: {product.category.strip()}")
        if product.description.strip():
            lines.append(f"Descripción: {product.description.strip()}")
    lines.append("")
    if ask.target is ClipTextTarget.AVATAR_SCRIPT:
        seconds = int(ask.seconds or 0)
        target = aim_chars(avatar_max_chars(seconds))
        example = length_example(target)
        lines += [
            f"El avatar habla {seconds} segundos.",
            f"Largo máximo de cada versión: {target} caracteres y {max_words(target)} palabras.",
            f"Ejemplo de un texto de largo correcto ({len(example)} caracteres): {example}",
        ]
    elif ask.target is ClipTextTarget.ON_SCREEN:
        limit = on_screen_max_chars(ask.seconds)
        target = min(ON_SCREEN_AIM_CHARS, aim_chars(limit, 0.9))
        lines.append(
            f"Largo máximo de cada versión: {target} caracteres y {max_words(target)} palabras."
        )
    else:
        low, high = caption_range(kit)
        target = aim_chars(high, CAPTION_TARGET_RATIO)
        lines.append(
            f"Largo de cada versión: entre {low} y {target} caracteres (nunca más de {high})."
        )
    lines += ["", "Enfoques:", *(f"- {key}: {words}" for key, words in APPROACHES[ask.target])]
    return "\n".join(lines)


def text_tool(target: ClipTextTarget) -> dict[str, Any]:
    properties: dict[str, Any] = {
        key: {"type": "string", "description": words} for key, words in APPROACHES[target]
    }
    properties["added_facts"] = {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            "Cada hecho (precio, promoción, fecha, dato, cifra) de las versiones que NO esté "
            "en los datos dados. Un dato que ya viene en los datos de la marca no es un hecho "
            "agregado. Vacío si no añadiste ninguno."
        ),
    }
    return strict_tool(
        TOOL_NAMES[target], "Propone tres versiones del texto, una por enfoque.", properties
    )


# -- the answer ----------------------------------------------------------------------------

_QUOTES: Final = "\"'«»“”‘’"
_BLANK_LINES = re.compile(r"\n{3,}")
#: What a spoken line never carries: a hashtag or a mention.
_SPOKEN_FORBIDDEN: Final = frozenset("#@")
_CURRENCY_SYMBOLS: Final = frozenset("$€")
#: The brand's hard rules a caption proposal answers to. The hashtag policy is the owner's
#: own choice after the text, so it is not one of them.
_CAPTION_RULES: Final = frozenset(
    {RULE_BANNED_WORD, RULE_FORBIDDEN_CLAIM, RULE_CAPTION_LENGTH, RULE_EMOJI_POLICY}
)


def _has_emoji(text: str) -> bool:
    return any(
        unicodedata.category(char) == "So" or 0x1F000 <= ord(char) <= 0x1FAFF for char in text
    )


def normalize_text(raw: str, target: ClipTextTarget) -> str:
    """One space between words (a caption keeps its line breaks, at most one blank line),
    without wrapping quotes."""
    if target is ClipTextTarget.CAPTION:
        lines = [" ".join(line.split()) for line in str(raw).strip().splitlines()]
        text = _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()
    else:
        text = " ".join(str(raw).split())
    while len(text) >= 2 and text[0] in _QUOTES and text[-1] in _QUOTES:
        text = text[1:-1].strip()
    return text


_TOKENS = re.compile(r"[a-z]+|\d+|[%$]")
_SIGN_AFTER: Final = frozenset(
    {"%", "pesos", "peso", "dolares", "dolar", "usd", "cop", "uyu", "ves", "bolivares",
     "euros", "horas", "hora", "gratis", "descuento", "x", "minutos", "min", "dias",
     "semanas", "meses", "anos", "clientes", "unidades", "porciones"}
)  # fmt: skip
#: Right before the number: «los primeros diez», «te regalamos dos», «llévate dos» (and
#: any «regal…»).
_SIGN_BEFORE: Final = frozenset({"primeros", "primeras", "gratis", "llevate", "$"})


def _word_figures(plain_text: str) -> list[tuple[int, bool]]:
    """The quantities written in words, as `(value, counts)`: «veintidós mil» is 22000,
    «cuarenta y cinco» 45; «por ciento» is the percent sign, so its number is the one in
    front. `counts` is whether the number sits next to a sign of a quantity or a price (a
    percent, pesos or $, «mil», «x», «por uno», «de descuento», hours, «a las», a weekday,
    «gratis»): «dos amigos» or «entre los dos» are not figures."""
    tokens = _TOKENS.findall(_PERCENT.sub(" % ", plain_text.replace("$", " $ ")))
    found: list[tuple[int, bool]] = []
    i = 0
    while i < len(tokens):
        if (tokens[i] not in _UNITS and tokens[i] != "mil") or (
            tokens[i] == "mil" and i and tokens[i - 1].isdigit()  # «22 mil»: `_amounts`'s
        ):
            i += 1
            continue
        j, value, numbered_mil = _read_words(tokens, i)
        before, after = tokens[max(0, i - 2) : i], tokens[j : j + 2]
        nxt = tokens[j + 1] if j + 1 < len(tokens) else ""
        prev2 = tokens[i - 2] if i >= 2 else ""
        counts = (
            numbered_mil
            or (after[:1] and after[0] in _SIGN_AFTER)
            or (
                value != 1  # «llévate una caja»: «una» is the article here
                and before[-1:]
                and (before[-1] in _SIGN_BEFORE or before[-1].startswith("regal"))
            )
            or (after[:2] == ["de", "descuento"])
            or (after[:1] == ["por"] and _is_number(nxt))
            or (before[-1:] == ["por"] and _is_number(prev2))
            or (before[-2:] == ["a", "las"])
            or (before[-1:] == ["las"] and prev2 in {"desde", "hasta"})
            or (before[-1:] == ["las"] and tokens[j : j + 3] in _DAYPART_PHRASES)
            or bool({*before[-1:], *after[:1]} & _WEEKDAYS)
        )
        found.append((value, bool(counts)))
        i = j
    return found


def _known_figures(material: str) -> set[int]:
    plain = _clock(_plain(material))
    return _amounts(plain) | {value for value, _ in _word_figures(plain)}


#: With `_DISCOUNT_WORD`, the words that announce a price or a deal (`_is_price_word`).
_PRICE_WORD = re.compile(
    r"ahorr\w*|combos?|cuestan?|lleva[ns]?|llevate|menus?|paga[ns]?|precios?|solo|vale[ns]?|"
    r"valor(?:es)?"
)
#: These two say nothing about a price next to what a product is made of («menú 100% vegetal»).
_NOT_A_DEAL_ON_COMPOSITION: Final = frozenset({"menu", "menus", "solo"})
#: Words between a discount word and the number it is about.
_JOINERS: Final = frozenset({"de", "del", "en", "y", "a", "la", "las"})
#: A number followed by one of these is a promise: the brand has to make it too.
_PROMISES: Final = frozenset({"gratis", "garantia"})
_SLASHED = re.compile(r"(?<![\w.,/$€])(\d+)\s*/\s*(\d+)(?![\w/%]|[.,]\d)")
_SHARE = re.compile(r"(?<![\w.,$€])(\d+)\s*%\s*(?:de\s+)?([a-z]+)")
#: What may not follow a name or an expression taken out of the text: it would be a price.
_NOT_PRICED = r"(?![a-z0-9]|[.,]\d|\s*(?:mil\b|%|\$|€|pesos?\b|dolar(?:es)?\b))"


def _read(text: str) -> str:
    """A text as the figure checks read it."""
    return _clock(_plain(_VES.sub(" bolivares ", text)))


def _scan(plain_text: str) -> tuple[list[str], list[_Number]]:
    """The tokens of a text and its numbers."""
    spelled = _PERCENT.sub(" % ", _AMPM.sub(r"\1m", _BS.sub("bs", plain_text)))
    tokens, _, years = _tokenize(spelled)
    return tokens, _numbers(tokens, years)


def _is_price_or_deal(tokens: list[str], number: _Number) -> bool:
    """Next to a currency or a percent, or part of «NxM» or «N por uno»."""
    before = _at(tokens, number.start - 1)
    after = _at(tokens, number.end)
    if after == "de":
        after = _at(tokens, number.end + 1)
    if before in _CURRENCIES or after in _CURRENCIES or after == "%":
        return True
    joins = ("x", "×", "por")
    return (after in joins and _is_number(_at(tokens, number.end + 1))) or (
        before in joins and _is_number(_at(tokens, number.start - 2))
    )


def _is_hour(tokens: list[str], number: _Number) -> bool:
    """A time («6:30»), «a/desde/hasta las N», «N a M», «N am», «N de la mañana»."""
    if number.time:
        return True
    if not 1 <= number.value <= 24:
        return False
    after = tokens[number.end : number.end + 3]
    if tokens[max(0, number.start - 2) : number.start] in _HOUR_LEADS:
        return True
    if after[:1] and after[0] in _HOUR_MARKS:
        return True
    if after in _DAYPART_PHRASES:
        return True

    def hour(index: int) -> bool:
        token = _at(tokens, index)
        digits = token.split(":")[0]
        value = int(digits) if digits.isdigit() else _UNITS.get(token, 0)
        return 1 <= value <= 24

    end = number.end + 1
    if _at(tokens, number.end) in ("a", "hasta"):
        if _at(tokens, end) in ("la", "las"):
            end += 1
        if hour(end):
            return True
    start = number.start - 1
    if _at(tokens, start) in ("la", "las"):
        start -= 1
    return _at(tokens, start) in ("a", "hasta") and hour(start - 1)


def _counted(tokens: list[str], number: _Number) -> tuple[str, str]:
    """What the number counts: the word after it («de» aside) and the one right after that,
    in case the first is an adjective. In «5 y 6 años» both count the years."""
    index = number.end
    following = _at(tokens, index + 1)
    larger = int(following) if following.isdigit() else _UNITS.get(following, 0)
    if _at(tokens, index) in ("y", "a") and larger > number.value:
        noun = index + 2 + (_at(tokens, index + 2) == "de")
        if _content(_at(tokens, noun)).endswith("s"):
            index += 2
    index += _at(tokens, index) == "de"
    first = _content(_at(tokens, index))
    return first, _content(_at(tokens, index + 1)) if first else ""


def _same_word(one: str, other: str) -> bool:
    """The same word, singular or plural."""

    def forms(word: str) -> set[str]:
        plural = {word + "s", word + "es"}
        if word.endswith("z"):
            plural.add(word[:-1] + "ces")
        return {word, *plural}

    return bool(one and other) and (one in forms(other) or other in forms(one))


def _daypart(tokens: list[str], number: _Number) -> str:
    """«am», «pm», «manana», «tarde» or «noche» of an hour, or "". In «de 6 a 8 pm» it is
    both numbers'."""
    end = number.end
    if _at(tokens, end) in ("a", "hasta"):
        other = end + 1 + (_at(tokens, end + 1) in ("la", "las"))
        if _is_number(_at(tokens, other)) or _at(tokens, other)[:1].isdigit():
            end = other + 1
    if _at(tokens, end) in ("am", "pm"):
        return tokens[end]
    return tokens[end + 2] if tokens[end : end + 3] in _DAYPART_PHRASES else ""


def _same_daypart(one: str, other: str) -> bool:
    """Whether two hours may be the same one: one that says no part of the day fits any."""
    if not one or not other or one == other:
        return True
    return {one, other} in ({"am", "manana"}, {"pm", "tarde"}, {"pm", "noche"})


def _promised(tokens: list[str], number: _Number) -> set[str]:
    """The `_PROMISES` that follow the number in its sentence, within three words."""
    after = tokens[number.end : number.end + 3]
    if "|" in after:
        after = after[: after.index("|")]
    return _PROMISES.intersection(after)


def _without_names(plain_text: str, names: Sequence[str]) -> str:
    """`plain_text` without the business's and the category's names, written the same: the
    figure inside one is part of the name. A one-word name counts only when it mixes letters
    and digits («Studio54»)."""
    for name in names:
        words = _plain(name).split()
        mixed = any(c.isalpha() for c in "".join(words)) and any(c.isdigit() for c in name)
        if len(words) > 1 or mixed:
            pattern = r"(?<![a-z0-9$€])" + r"\s+".join(map(re.escape, words))
            plain_text = re.sub(pattern + _NOT_PRICED, " n ", plain_text)
    return plain_text


def _is_price_word(word: str) -> bool:
    return bool(_DISCOUNT_WORD.match(word) or _PRICE_WORD.fullmatch(word))


def _unless_spoiled(found: re.Match[str], allowed: frozenset[str] = frozenset()) -> str:
    """Takes the expression out, unless a price or discount word is next to it."""
    before = re.search(r"([a-z]+)(?:\s+(?:de|en|y))?[\s,:]*$", found.string[: found.start()])
    after = re.match(r"[\s,:]*(?:(?:de|en|y)\s+)?([a-z]+)", found.string[found.end() :])
    near = {word[1] for word in (before, after) if word} - allowed
    return found[0] if any(map(_is_price_word, near)) else " n "


def _without_shared_phrases(plain_text: str, brand_texts: Sequence[str]) -> str:
    """`plain_text` without the expressions a text of the brand writes the same: «24/7» and
    a percentage of the same thing («100% algodon»), never of a discount."""
    plain_text = _PERCENT.sub("%", plain_text)
    for source in brand_texts:
        stated = _PERCENT.sub("%", _plain(source))
        patterns: list[tuple[str, frozenset[str]]] = [
            (rf"{one}\s*/\s*{other}", frozenset()) for one, other in _SLASHED.findall(stated)
        ]
        patterns += [
            (rf"{number}\s*%\s*(?:de\s+)?{word}", _NOT_A_DEAL_ON_COMPOSITION)
            for number, word in _SHARE.findall(stated)
            if word not in _NOT_COUNTED and not _DISCOUNT_WORD.match(word)
        ]
        for pattern, allowed in patterns:
            bounded = r"(?<![\w.,/$€])" + pattern + _NOT_PRICED
            plain_text = re.sub(bounded, partial(_unless_spoiled, allowed=allowed), plain_text)
    return plain_text


def _root(word: str) -> str:
    """`word` without its gender and number: «fundada» and «fundados» are one."""
    return re.sub(r"(?:os|as|es|o|a|s)$", "", word)


def _brand_uses(brand_texts: Sequence[str], value: int) -> list[tuple[list[str], _Number]]:
    """Where a text of the brand writes `value`, other than as a price or a deal."""
    uses: list[tuple[list[str], _Number]] = []
    for source in brand_texts:
        tokens, numbers = _scan(_read(source))
        uses += [
            (tokens, n) for n in numbers if n.value == value and not _is_price_or_deal(tokens, n)
        ]
    return uses


def _discounted(tokens: list[str], number: _Number) -> bool:
    """Whether a discount word is about the number: «oferta 15», «6 gratis»."""
    for step, index in ((-1, number.start - 1), (1, number.end)):
        while _at(tokens, index) in _JOINERS:
            index += step
        if _DISCOUNT_WORD.match(_at(tokens, index)):
            return True
    return False


def _like(tokens: list[str], number: _Number, uses: list[tuple[list[str], _Number]]) -> bool:
    """Whether this `number` of a text is used as one of the brand's `uses`."""
    if _is_price_or_deal(tokens, number) or _discounted(tokens, number):
        return False
    first, second = _counted(tokens, number)
    before = _at(tokens, number.start - 1)
    hour, part = _is_hour(tokens, number), _daypart(tokens, number)
    for source, other in uses:
        if not _promised(tokens, number) <= _promised(source, other):
            continue
        if not _same_daypart(part, _daypart(source, other)):
            continue
        if hour and number.minute == other.minute and _is_hour(source, other):
            return True
        if number.time or other.time:
            continue  # a time is only ever the same time
        if before == "desde" and number.year:
            if _at(source, other.start - 1) != "desde":
                continue
            if number.value % 50:  # «desde 1990» is a year; «desde 2000» may be a price
                return True
            word, theirs = _at(tokens, number.start - 2), _at(source, other.start - 2)
            if word.isalpha() and theirs.isalpha():
                if _same_word(word, theirs):
                    return True
            elif _at(tokens, number.end) in ("", "|"):
                return True
            continue
        one, two = _counted(source, other)
        if _same_word(first, one) or _same_word(first, two) or _same_word(second, one):
            return True
        if first.endswith("s") or second.endswith("s"):
            continue  # it counts something the brand does not
        previous = _at(source, other.start - 1)
        if before == "en" and number.year:
            word, theirs = _at(tokens, number.start - 2), _at(source, other.start - 2)
            if previous == "en" and _content(word) and not _is_price_word(word):
                if _root(word) == _root(theirs):
                    return True
        elif before != "desde" and _content(before) and not _is_price_word(before):
            if _same_word(before, previous):
                return True
    return False


def _used_like_brand(value: int, plain_text: str, brand_texts: Sequence[str]) -> bool:
    """Whether every time `plain_text` writes `value` as a figure it uses it as a text of the
    brand does: counting the same thing, both as an hour of the same part of the day, or
    after the same word («calle 10»; «desde» and «en» only before a year) with nothing
    counted against it. Never next to a currency or a percent, nor as «NxM», nor promising
    what the brand does not."""
    tokens, numbers = _scan(plain_text)
    words = [number for number in numbers if not number.in_digits]
    counts = [counted for _, counted in _word_figures(plain_text)]
    if len(counts) != len(words):  # the two readings disagree: judge every word
        counts = [True] * len(words)
    flagged = {number for number, counted in zip(words, counts, strict=True) if counted}
    mine = [n for n in numbers if n.value == value and (n.in_digits or n in flagged)]
    uses = _brand_uses(brand_texts, value)
    return bool(mine) and all(_like(tokens, number, uses) for number in mine)


def brand_texts(kit: BrandKit | None, brand_name: str, category: str = "") -> tuple[str, ...]:
    """The brand's own words the prompt carries: its name, positioning and audience, and
    the product's category."""
    stated = (kit.positioning, kit.audience) if kit is not None else ()
    return tuple(text for text in (brand_name, *stated, category) if text.strip())


def brand_numbers(texts: Sequence[str]) -> set[int]:
    """Every number written in `texts`, whatever it is used for; the minutes of a time too."""
    numbers = [number for text in texts for number in _scan(_read(text))[1]]
    return {n.value for n in numbers} | {n.minute for n in numbers if n.time}


def invented_figure(
    text: str,
    owner_material: str,
    *,
    brand_texts: Sequence[str] = (),
    names: Sequence[str] = (),
) -> str:
    """A figure (in digits or in words) or a currency of `text` that is not known, or "".
    A figure the owner gave is known, and a currency symbol only when the owner gave one.
    One that only `brand_texts` state is accepted only when `text` uses it as they do (see
    `_used_like_brand`) or inside one of `names`. Values are compared, not spellings: «2x1»
    and «dos por uno», «20%» and «veinte por ciento» are the same figures."""
    owned = read_data(owner_material)
    # a price or an hour the owner gave is theirs however it is written («7 mil» is «$7.000»,
    # «18:00» is «6 pm»): it is taken out before the figures are judged
    for datum in reversed(read_data(text)):
        if datum.kind in (OwnerDatumKind.PRICE, OwnerDatumKind.SCHEDULE) and says(datum, owned):
            text = f"{text[: datum.start]} n {text[datum.end :]}"
    if _CURRENCY_SYMBOLS.intersection(text) and not _CURRENCY_SYMBOLS.intersection(owner_material):
        return "currency"
    known = _known_figures(owner_material)
    plain_text = _without_names(_read(text), names)
    plain_text = _without_shared_phrases(plain_text, brand_texts)
    stated = brand_numbers(brand_texts)
    tokens, numbers = _scan(plain_text)
    # «6:00» is the «6» the owner gave
    times = (
        n
        for n in numbers
        if n.time and not (n.value in known and (not n.minute or n.minute in known))
    )
    for time in times:
        if not _like(tokens, time, _brand_uses(brand_texts, time.value)):
            return (
                f"{time.value} used unlike the brand" if time.value in stated else str(time.value)
            )
    whole = _TIME.sub(" n ", plain_text)  # a time is judged whole, not as two figures
    figures = [
        *sorted(_amounts(whole)),
        *(value for value, counts in _word_figures(whole) if counts),
    ]
    for value in figures:
        if value in known:
            continue
        if value not in stated:
            return str(value)
        if not _used_like_brand(value, plain_text, brand_texts):
            return f"{value} used unlike the brand"
    # a price left is not the owner's: the brand's, another currency or other decimals.
    # One they wrote without saying it was a price keeps its number
    priced = {int(f.key[0]) for f in owned if f.kind is OwnerDatumKind.PRICE}
    for datum in read_data(plain_text):
        if datum.kind is OwnerDatumKind.PRICE:
            value = datum.key[0]
            if value % 1 or int(value) not in known or int(value) in priced:
                return f"{int(value)} used unlike the brand"
    return ""


def check_text(
    text: str,
    ask: ClipTextAsk,
    *,
    kit: BrandKit | None,
    owner_material: str,
    brand_name: str = "",
    category: str = "",
) -> str | None:
    """Why `text` cannot be offered (an English reason, logged), or None."""
    if not text:
        return "empty"
    stated = brand_texts(kit, brand_name, category)
    names = (brand_name, category)
    if why := invented_figure(text, owner_material, brand_texts=stated, names=names):
        return f"invented figure {why}"
    if ask.target is ClipTextTarget.AVATAR_SCRIPT:
        if _SPOKEN_FORBIDDEN.intersection(text) or _has_emoji(text):
            return "hashtag, mention or emoji in a spoken text"
        seconds = int(ask.seconds or 0)
        if script_seconds(text) > seconds:
            return f"{len(text)} characters take {script_seconds(text)} s, over {seconds} s"
        return None
    if ask.target is ClipTextTarget.ON_SCREEN:
        if _has_emoji(text):
            return "emoji in an on-screen text"
        limit = on_screen_max_chars(ask.seconds)
        if len(text) > limit:
            return f"{len(text)} characters, over {limit}"
        try:
            VideoTextLayer(text=text)
        except ValidationError as exc:
            return ",".join(sorted({str(e.get("type")) for e in exc.errors()}))
        return None
    if _SPOKEN_FORBIDDEN.intersection(text):
        return "hashtag or mention in a caption"
    if kit is None:
        low, high = caption_range(None)
        return None if low <= len(text) <= high else f"{len(text)} characters, outside {low}-{high}"
    failures = check_hard_rules(CopyPayload(hook="", caption=text), kit)
    broken = sorted({f.rule for f in failures if f.rule in _CAPTION_RULES})
    return ",".join(broken) or None


def _maybe_billed(exc: BaseException) -> bool:
    """A dropped connection or a timeout may have reached the model and been billed."""
    names = {klass.__name__ for klass in type(exc).__mro__}
    return bool(names & {"APIConnectionError", "APITimeoutError", "TimeoutError"})


# -- the service ---------------------------------------------------------------------------


class ClipTextService:
    """`suggest` — see the module docstring."""

    def __init__(
        self,
        *,
        reads: ClipTextReads,
        ledger: ClipTextLedger,
        client_factory: ClientFactory = no_retry_client,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._reads = reads
        self._ledger = ledger
        self._client_factory = client_factory
        self._clock = clock
        self._env = env

    @observability.traced("sugerir textos del video", tags=("generador",))
    def suggest(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        user_id: UUID,
        subject_key: UUID,
        request_key: str,
        ask: ClipTextAsk,
    ) -> ClipTextSuggestion:
        if not switch_enabled(self._env):
            raise ClipTextRefused(SWITCHED_OFF, f"{SWITCH} is off")
        if ask.language != "es":
            raise ValueError(f"only Spanish texts are suggested, not {ask.language!r}")
        key = (request_key or "").strip()
        if not key or len(key) > REQUEST_KEY_MAX:
            raise ValueError("request_key must be 1 to 100 characters")
        target = ask.target
        if target is ClipTextTarget.AVATAR_SCRIPT and not _whole_seconds(ask.seconds):
            raise ClipTextRefused(AVATAR_SECONDS, f"seconds {ask.seconds!r}")
        if not (
            ask.text.strip() or ask.about.strip() or ask.product_id is not None or ask.draft_id
        ):
            raise ClipTextRefused(TEXT_NOTHING_TO_USE, "no text, about, product or draft")
        title = ""
        if ask.draft_id is not None or target is ClipTextTarget.CAPTION:
            found = (
                None
                if ask.draft_id is None
                else self._reads.draft_title(
                    tenant_id=tenant_id, brand_id=brand_id, draft_id=ask.draft_id
                )
            )
            if found is None:
                raise ClipTextRefused(DRAFT_MISSING, f"draft {ask.draft_id}")
            title = found
        product = None
        if ask.product_id is not None:
            product = self._reads.product(
                tenant_id=tenant_id, brand_id=brand_id, product_id=ask.product_id
            )
            if product is None:
                raise ClipTextRefused(PRODUCT_MISSING, f"product {ask.product_id}")
        if not (ask.text.strip() or ask.about.strip() or title.strip() or product):
            raise ClipTextRefused(TEXT_NOTHING_TO_USE, "nothing to write from")
        kit = self._reads.kit(tenant_id=tenant_id, brand_id=brand_id)
        brand_name = self._reads.brand_name(tenant_id=tenant_id, brand_id=brand_id)
        try:
            client = self._client_factory(api_key_from_env())
        except MissingAPIKey as exc:  # before any reservation: nothing to give back
            raise ClipTextRefused(TEXT_SUGGESTION_UNAVAILABLE, str(exc)) from exc
        event_id = usage_event_id(tenant_id, subject_key, key)
        try:
            reservation = self._ledger.reserve(
                tenant_id=tenant_id,
                brand_id=brand_id,
                subject_key=subject_key,
                event_id=event_id,
                bound_usd=TEXT_MAX_USD,
                now=self._clock(),
                draft_id=ask.draft_id,
            )
        except CapReached as cap:
            raise ClipTextRefused(_CAP_CODES[cap.kind], cap.raw) from cap
        prompt_version = PROMPT_VERSIONS[target]
        tool_name = TOOL_NAMES[target]
        meter = Meter(TEXT_MODEL)
        attribution = Attribution(
            tenant_id=tenant_id,
            brand_id=brand_id,
            feature=FEATURE,
            prompt_version=prompt_version,
        )
        try:
            response = create_turn(
                client,
                TEXT_MODEL,
                meter,
                system=SYSTEM_PROMPTS[target],
                messages=[
                    {
                        "role": "user",
                        "content": render_request(
                            ask, kit=kit, brand_name=brand_name, product=product, draft_title=title
                        ),
                    }
                ],
                tools=[text_tool(target)],
                tool_choice=forced_or_auto(TEXT_MODEL, tool_name),
                max_tokens=MAX_TOKENS,
                attribution=attribution,
                budget=DollarMeter(limit_usd=TEXT_MAX_USD),
            )
        except BudgetExhausted as exc:  # the meter refused the turn: nothing was sent
            self._give_back(tenant_id, brand_id, event_id)
            raise ClipTextRefused(TEXT_SUGGESTION_UNAVAILABLE, str(exc)) from exc
        except ClaudeToolError as exc:  # a refusal or a truncation: answered, so billed
            self._settle(tenant_id, brand_id, event_id, meter)
            raise ClipTextRefused(TEXT_SUGGESTION_FAILED, str(exc)) from exc
        except Exception as exc:
            if meter.turns or _maybe_billed(exc):
                # may have been billed: the reservation stays at its bound (an overcount)
                logger.warning(
                    "clip_text.maybe_billed tenant=%s subject=%s error=%s",
                    tenant_id,
                    subject_key,
                    type(exc).__name__,
                )
            else:
                self._give_back(tenant_id, brand_id, event_id)
            raise ClipTextRefused(TEXT_SUGGESTION_UNAVAILABLE, type(exc).__name__) from exc
        self._settle(tenant_id, brand_id, event_id, meter)
        stats = meter.stats()
        calls = [use for use in tool_uses(response) if use.name == tool_name]
        answer = calls[0].input if calls else None
        if not isinstance(answer, Mapping):  # not an object: no approach to read
            answer = {}
        added = [str(fact).strip() for fact in answer.get("added_facts") or () if str(fact).strip()]
        material = "\n".join(
            part
            for part in (
                ask.text,
                ask.about,
                title,
                product.name if product else "",
                product.description if product else "",
            )
            if part
        )
        kept: list[str] = []
        approaches: list[str] = []
        problems: list[str] = []
        if not calls:
            problems.append(f"no {tool_name} call")
        elif added:
            problems.append("added facts")
        else:
            original = normalize_text(ask.text, target)
            for key_name, _words in APPROACHES[target]:
                candidate = normalize_text(answer.get(key_name) or "", target)
                why = check_text(
                    candidate,
                    ask,
                    kit=kit,
                    owner_material=material,
                    brand_name=brand_name,
                    category=product.category if product else "",
                )
                if why is None and (candidate in kept or candidate == original):
                    why = "repeated"
                if why is None:
                    kept.append(candidate)
                    approaches.append(key_name)
                else:
                    problems.append(f"{key_name}: {why}")
        logger.info(
            "clip_text.suggested tenant=%s brand=%s user=%s subject=%s target=%s model=%s "
            "in=%s out=%s cost=%.6f kept=%s problems=%s prompt=%s",
            tenant_id,
            brand_id,
            user_id,
            subject_key,
            target.value,
            stats.model_revision or stats.model_id,
            stats.input_tokens,
            stats.output_tokens,
            stats.cost_usd,
            len(kept),
            "; ".join(problems) or None,
            prompt_version,
        )
        if not kept:
            raise ClipTextRefused(TEXT_SUGGESTION_FAILED, "; ".join(problems) or "no text")
        cards = sorted(
            (
                (text, name, missing_owner_data(ask.text, text, about=ask.about))
                for text, name in zip(kept, approaches, strict=True)
            ),
            key=lambda card: bool(card[2]),  # the complete ones first, otherwise as they came
        )
        kept = [text for text, _, _ in cards]
        return ClipTextSuggestion(
            texts=tuple(kept),
            approaches=tuple(name for _, name, _ in cards),
            missing=tuple(missing for _, _, missing in cards),
            target=target,
            prompt_version=prompt_version,
            model_id=stats.model_id,
            cost_usd=Decimal(str(stats.cost_usd)),
            left_today=reservation.left_today,
            subject_cap_binds=reservation.subject_cap_binds,
            seconds_estimate=script_seconds(kept[0])
            if target is ClipTextTarget.AVATAR_SCRIPT
            else None,
        )

    def _settle(self, tenant_id: UUID, brand_id: UUID, event_id: UUID, meter: Meter) -> None:
        stats = meter.stats()
        if not (stats.input_tokens or stats.output_tokens):
            return  # nothing measured: the reservation stays at its bound
        try:
            self._ledger.settle(
                tenant_id=tenant_id,
                brand_id=brand_id,
                event_id=event_id,
                cost_usd=Decimal(str(stats.cost_usd)).quantize(Decimal("0.000001")),
                input_tokens=stats.input_tokens,
                output_tokens=stats.output_tokens,
                cache_read_tokens=stats.cache_read_tokens,
                cache_creation_tokens=stats.cache_creation_tokens,
                model_id=stats.model_id,
            )
        except Exception as exc:  # noqa: BLE001 — the row stays at its bound (an overcount)
            logger.error("clip_text.settle_failed event=%s error=%s", event_id, type(exc).__name__)

    def _give_back(self, tenant_id: UUID, brand_id: UUID, event_id: UUID) -> None:
        try:
            self._ledger.release(tenant_id=tenant_id, brand_id=brand_id, event_id=event_id)
        except Exception as exc:  # noqa: BLE001 — an overcount, never an undercount
            logger.error("clip_text.release_failed event=%s error=%s", event_id, type(exc).__name__)


def _whole_seconds(seconds: float | None) -> bool:
    """An avatar's seconds: a whole number from 1 to 30 (a bool is not one)."""
    return (
        seconds is not None
        and not isinstance(seconds, bool)
        and float(seconds).is_integer()
        and 1 <= seconds <= AVATAR_BLOCK_MAX_SECONDS
    )


# -- production wiring ---------------------------------------------------------------------


class PostgresClipTextReads:
    """Every read through `tenant_session` (RLS): only this business's rows. The product,
    the Brand Kit and the brand's name are the character's own reads."""

    def __init__(self) -> None:
        self._lines = PostgresLineReads()

    def product(self, *, tenant_id: UUID, brand_id: UUID, product_id: UUID) -> LineProduct | None:
        return self._lines.product(tenant_id=tenant_id, brand_id=brand_id, product_id=product_id)

    def draft_title(self, *, tenant_id: UUID, brand_id: UUID, draft_id: UUID) -> str | None:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import select  # noqa: PLC0415

        from qualify_api.creative import models as orm  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            row = session.execute(
                select(orm.ContentDraft.title).where(
                    orm.ContentDraft.id == draft_id, orm.ContentDraft.brand_id == brand_id
                )
            ).first()
            return None if row is None else str(row[0] or "")

    def kit(self, *, tenant_id: UUID, brand_id: UUID) -> BrandKit | None:
        return self._lines.kit(tenant_id=tenant_id, brand_id=brand_id)

    def brand_name(self, *, tenant_id: UUID, brand_id: UUID) -> str:
        return self._lines.brand_name(tenant_id=tenant_id, brand_id=brand_id)


def postgres_clip_text_ledger() -> PostgresSuggestionLedger:
    return PostgresSuggestionLedger(
        unit=USAGE_UNIT,
        released_unit=RELEASED_UNIT,
        lock_space=LOCK_SPACE,
        subject_lock_space=SUBJECT_LOCK_SPACE,
        subject_cap=SUBJECT_DAILY_SUGGESTIONS,
        business_cap=BUSINESS_DAILY_SUGGESTIONS,
        model_id=TEXT_MODEL.model_id,
    )


def production_clip_text_service() -> ClipTextService:
    return ClipTextService(reads=PostgresClipTextReads(), ledger=postgres_clip_text_ledger())


__all__ = [
    "BUSINESS_DAILY_SUGGESTIONS",
    "FEATURE",
    "PROMPT_VERSIONS",
    "REFUSAL_TEXT",
    "SUBJECT_DAILY_SUGGESTIONS",
    "SWITCH",
    "TEXT_MAX_USD",
    "TEXT_MODEL",
    "ClipTextAsk",
    "ClipTextRefused",
    "ClipTextService",
    "ClipTextSuggestion",
    "ClipTextTarget",
    "OwnerDatum",
    "OwnerDatumKind",
    "left_today_text",
    "missing_owner_data",
    "production_clip_text_service",
    "switch_enabled",
]
