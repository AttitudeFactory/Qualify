"""Claude reviews the referentes a search found, as a TOOL — stateless, nothing learned.

`review_accounts` sends one brand's profile and a shortlist of accounts (what each one
says about itself: bio, category, a few captions, the hashtags it uses) and gets the
answer as one `revisar_cuentas` tool call. Per account:

- `encaja` — whether the account is a real peer of THIS brand (same product or service,
  same business format, same audience), i.e. worth showing as referente / competencia.
  The discovery drops what does not fit; an account the operator added by hand is never
  dropped, the verdict only warns.
- `tipo` — what the account IS: `marca` (a business, store, product), `creador` (a person
  making content: influencer, reviewer, expert), `medio` (news, magazine, a page that
  reposts others' content) or `otro`. A property of the account, shown as a flag on the
  card.
- `razon` — one short sentence, shown to the operator: a model's decision is shown with
  its reason and stored with its provenance (`CallStats`).
- `rubro` — the account's rubro as a key of the Brand Kit's rubro catalog
  (`discovery_seed.NICHE_LABELS`), `otro` when none fits; and `pais` — the account's
  country (ISO alpha-2), only when its own texts make it clear, else "". Added by RF-04
  (m-25119461, prompt version 2; the rubro rules in version 3) to the SAME call, no
  extra one. The caller stores the
  RUBRO on the global `creators` row with provenance (`creators.region_rubro`) for the
  Nicho filter. Version 3's `pais` was never stored: REFERENTES-RUBRO-001 measured it at
  0.82 precision against a 0.95 bar (the model wrote the brand's country, the
  language's, or what it already knew), so Deivid decided on 2026-11-25 that the
  country comes from free sources.
- `pais_evidencia` (RF-12, m-25119986, prompt version 4) — the exact words of THAT
  account's texts that prove its `pais`. `verify_country` drops the country when those
  words are not in the account's own texts (the handle does not count: a handle
  abbreviation is not evidence), or when the evidence is only flags of another country.
  REFERENTES-PAIS-001 (`docs/modelos-generativos/referentes-pais-001.md`) measured the
  verified country at 1.00 / 0.97 precision on test, so the caller stores it as a region
  source (`ai`, above the search's country `sightings`, Deivid 2026-11-30;
  `creators.region_rubro`).

A judgement about one brand's accounts, returned to the caller and never written back
anywhere as a rule: nothing accumulates per rubro, and the prompt carries principles,
not per-rubro lists. An account the model was not asked about is ignored; one it skipped
is simply absent from the answer (the caller treats it as unreviewed).

API facts pinned from the `claude-api` skill (2026-09) — see `qualify_api.claude_tools`.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from qualify_shared import observability

from ..claude_tools import (
    Attribution,
    CallStats,
    ClaudeToolError,
    ClientFactory,
    Meter,
    ModelConfig,
    create_turn,
    default_client,
    forced_or_auto,
    strict_tool,
    tool_uses,
)
from ..privacy import mask_phones
from .discovery_seed import NICHE_LABELS

#: Chosen by `packages/api/evals/referentes_ai` (Haiku 4.5 vs Sonnet 5) — see that
#: directory's README for the numbers behind it. Haiku let 25 of 212 traps through and
#: once answered only 25 of 55 accounts; Sonnet let none through at either effort, and
#: `low` kept 0.92 of the good referentes (vs 0.96 at `medium`, whose extra drops were
#: arguable) at ~30% less cost and latency per phase. The model is now Sonnet 5.6, run at
#: `low` on 2026-12-22 (CLAUDE-56-001): no trap let through, two repetitions.
REVIEW_MODEL = "claude-sonnet-5-6"
REVIEW_EFFORT: str | None = "low"

REVIEW_TOOL = "revisar_cuentas"

#: The prompt's version — provenance of what the review writes (the ledger's
#: `prompt_version`, `creators.rubro_version`). 2 = RF-04 (m-25119461): `rubro` and
#: `pais` per account. 3 = Deivid's rubro rules (2026-11-25): the rubro is what the account
#: IS; teaching is education; sport and general news media are entertainment, a one-topic
#: medium goes to its topic; no evidence is otro. 4 = RF-12 (m-25119986): `pais` only
#: with written evidence of THAT account, the forbidden sources named, and
#: `pais_evidencia` checked in code (`verify_country`). Bump on any change to
#: `REVIEW_SYSTEM` or the tool.
REVIEW_PROMPT_VERSION = "referentes-review-4"

#: Accounts per call: a phase's shortlist fits in one (`creator_discovery.REVIEW_PER_NETWORK`
#: × 2 networks), plus room for a few manual ones.
REVIEW_BATCH = 30

KINDS = ("marca", "creador", "medio", "otro")

#: The rubros the model may answer: the Brand Kit's catalog keys plus `otro`.
RUBRO_OTHER = "otro"
RUBROS: tuple[str, ...] = (*NICHE_LABELS, RUBRO_OTHER)

#: What the model reads per account — enough to judge, bounded so a batch stays small.
MAX_CAPTIONS = 3
CAPTION_CHARS = 220
BIO_CHARS = 300
MAX_HASHTAGS = 12
NOTE_CHARS = 300

#: The error every review raises — the shared one.
ReviewAIError = ClaudeToolError


@dataclass(frozen=True)
class BrandBrief:
    """What the review reads about the brand the referentes are for. Every field but the
    handle is optional: the review works on whatever the wizard knows."""

    handle: str
    bio: str = ""
    category: str = ""
    #: The operator's own words for the rubro (`DiscoverySeed.terms`).
    rubro: Sequence[str] = ()
    #: Taxonomy labels of the seed's niches ("Comida y bebida").
    niches: Sequence[str] = ()
    #: The hashtags the search ran with (the brand's own plus the chosen ones).
    hashtags: Sequence[str] = ()
    city: str = ""
    country: str = ""
    positioning: str = ""
    audience: str = ""
    #: From the Brand Kit and the catalog (§ request 2026-10-15, «Descubrir reels»): what
    #: the brand sells, by name, and examples of what it publishes — the brand's own
    #: definition of its content, sharper than the rubro in the operator's words.
    products: Sequence[str] = ()
    publishes: Sequence[str] = ()


@dataclass(frozen=True)
class AccountToReview:
    """One account as the model sees it. `id` is the caller's key, echoed back."""

    id: str
    network: str
    handle: str
    name: str = ""
    bio: str = ""
    category: str = ""
    followers: int | None = None
    captions: Sequence[str] = ()
    hashtags: Sequence[str] = ()
    #: Added by the operator by hand (not found by the search) — the model is told, so
    #: its reason is written as advice, and the caller never drops it.
    manual: bool = False
    #: What the operator wrote about a manual account ("pastelería de mi barrio, no
    #: tiene redes") — the only evidence for an account with no profile to read.
    note: str = ""


@dataclass(frozen=True)
class AccountReview:
    id: str
    kind: str
    fits: bool
    reason: str
    #: A `RUBROS` key, or "" when the model gave none (an answer from before version 2).
    rubro: str = ""
    #: ISO 3166-1 alpha-2, or "" when the account's texts do not make it clear — only
    #: after `verify_country` found its evidence in the account's own texts. Stored as the
    #: region source `ai`, ranked in `creators.region_rubro.REGION_SOURCES` (RF-12).
    country: str = ""
    #: The words that prove `country`, as the model quoted them ("" with no country).
    country_evidence: str = ""
    #: What the model answered before the check — the eval counts what the code dropped.
    claimed_country: str = ""


# --------------------------------------------------------------------------------------
# prompt and tool
# --------------------------------------------------------------------------------------

REVIEW_SYSTEM = """\
Eres el analista de referentes de una plataforma de marketing para marcas y creadores \
del mercado hispanohablante. Una búsqueda en TikTok e Instagram encontró cuentas para UNA \
marca; tú revisas cada cuenta con lo que ella misma dice (nombre, bio, categoría, \
publicaciones, hashtags) y entregas el resultado con la herramienta revisar_cuentas, un \
resultado por cuenta; el id es el número entre corchetes con el que llegó la cuenta \
(solo el número: "1", "2"…).

encaja — true si la cuenta sirve a esta marca como referente o competencia: un par real.
1. Mismo producto o servicio, o contenido sobre ese mismo producto o servicio (un creador \
que reseña restaurantes le sirve a un restaurante; uno que enseña programación le sirve a \
una academia de programación).
2. Mismo modelo de negocio y formato. Un tema general agrupa negocios distintos que no \
comparten audiencia ni compiten: formal frente a callejero, un servicio para personas \
frente al mismo servicio para mascotas, venta frente a alquiler, hacer frente a enseñar \
frente a vender. Si la cuenta es una variante distinta de la de la marca, no encaja \
aunque comparta el tema.
3. Mismo público cuando el perfil de la marca lo deja claro (premium o económico, \
profesional o aficionado, adultos o niños).
No encaja: la cuenta es de otro rubro y solo coincidió por una palabra, un hashtag de \
lugar o un hashtag genérico; es entretenimiento, humor o memes sin relación con el rubro; \
es un noticiero, una revista o una página de noticias; o es la propia marca.
Si la cuenta casi no trae datos (sin bio ni publicaciones) y nada indica otro rubro, \
encaja: la falta de datos no es motivo para descartar. Si los datos muestran otro rubro, \
no encaja.

tipo — qué ES la cuenta, independiente de si encaja:
- marca: un negocio, tienda, restaurante, empresa, producto o servicio que vende.
- creador: una persona que hace contenido (influencer, reseñador, experto, profesional \
que muestra su trabajo con su propio nombre).
- medio: noticias, revista, o una página que publica contenido de otros (recopilaciones, \
guías de lugares, "los mejores de…").
- otro: nada de lo anterior o no se puede saber.
Un profesional independiente que se promociona con su nombre (un chef, un barbero, un \
entrenador) es creador; su negocio con nombre comercial es marca.

razon — una frase corta en español, para el operador: qué hace la cuenta y por qué encaja \
o no con esta marca. Sin repetir el nombre de la cuenta.

Las cuentas marcadas "agregada a mano" las eligió el operador: revísalas igual, con la \
misma exigencia; si no encaja, dilo con respeto en la razón (el operador decide).

rubro — el rubro de la CUENTA (no el de la marca), independiente de si encaja, con una \
de estas claves: {rubros}; u otro si ninguna aplica. Reglas:
1. El rubro es lo que la cuenta ES (su negocio o el tema de la cuenta), no lo que dice \
una publicación suelta.
2. Quien enseña programación o una técnica (cursos, tutoriales, clases, masterclass) es \
education, aunque el tema sea tecnología.
3. El deporte (fútbol, NBA, cualquier deporte como espectáculo) es entertainment.
4. Un medio de noticias general es entertainment; un medio de un solo tema va al rubro de \
ese tema.
5. Si los datos de la cuenta no dejan ver su rubro, otro.

pais — el país donde está la cuenta (su negocio o la persona), como código ISO de dos \
letras en mayúsculas (CO, VE, UY, MX, ES…). Solo con evidencia ESCRITA en los textos de \
ESA cuenta (nombre, bio, categoría, publicaciones, hashtags): una ciudad, un estado o \
región, el nombre del país o su gentilicio, una dirección, la bandera, el prefijo \
telefónico (+57, +58, +598) o la moneda del país (COP, Bs, pesos uruguayos). Reglas:
1. Prohibido deducirlo del idioma, el acento o las palabras típicas; de lo que ya sabes \
de la cuenta o de la persona; del usuario o sus abreviaturas (@algo.ve, sc); del país de \
la marca o de otras cuentas del lote; de marcas o patrocinadores.
2. El lugar de un viaje no es el país de la cuenta: si la cuenta dice que viaja, recorre \
el mundo, está de visita o habla de un destino, ese lugar no cuenta.
3. Si la evidencia apunta a dos países (sedes en dos países, «LA / Sídney») o el lugar \
existe en varios países sin otra pista (Valencia, San Cristóbal), "".
4. Ante la duda, "": es mejor dejarlo vacío que inventarlo.

pais_evidencia — si diste un país, las palabras exactas de los textos de esa cuenta que \
lo prueban, copiadas tal cual (por ejemplo "Táriba - Táchira", "#caracas", "🇻🇪", "+58"); \
si son varias, sepáralas con " | ". Si pais es "", "". El sistema descarta el país si \
esas palabras no están en los textos de la cuenta.
""".format(rubros=", ".join(f"{key} ({label.lower()})" for key, label in NICHE_LABELS.items()))


def _review_tool() -> dict:
    return strict_tool(
        REVIEW_TOOL,
        "Entrega la revisión de todas las cuentas recibidas.",
        {
            "resultados": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "tipo": {"type": "string", "enum": list(KINDS)},
                        "encaja": {"type": "boolean"},
                        "razon": {"type": "string"},
                        "rubro": {"type": "string", "enum": list(RUBROS)},
                        "pais": {"type": "string"},
                        "pais_evidencia": {"type": "string"},
                    },
                    "required": [
                        "id",
                        "tipo",
                        "encaja",
                        "razon",
                        "rubro",
                        "pais",
                        "pais_evidencia",
                    ],
                    "additionalProperties": False,
                },
            }
        },
    )


def _clip(text: str, limit: int) -> str:
    """One line, capped — its phone numbers masked first (m-24854323), so a cut never
    leaves part of one."""
    flat = " ".join(mask_phones(str(text or "")).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _brand_block(brand: BrandBrief, *, hashtags_label: str = "Hashtags de la búsqueda") -> str:
    lines = [f"Marca: @{brand.handle.lstrip('@')}"]
    if brand.category:
        lines.append(f"Categoría: {brand.category}")
    if brand.bio:
        lines.append(f"Bio: {_clip(brand.bio, BIO_CHARS)}")
    if brand.rubro:
        lines.append(f"Rubro, en palabras del operador: {', '.join(brand.rubro)}")
    if brand.niches:
        lines.append(f"Nicho: {', '.join(brand.niches)}")
    if brand.positioning:
        lines.append(f"Posicionamiento: {_clip(brand.positioning, BIO_CHARS)}")
    if brand.audience:
        lines.append(f"Público: {_clip(brand.audience, BIO_CHARS)}")
    place = ", ".join(p for p in (brand.city, brand.country) if p)
    if place:
        lines.append(f"Ubicación: {place}")
    if brand.hashtags:
        lines.append(f"{hashtags_label}: " + " ".join(f"#{t}" for t in brand.hashtags))
    if brand.products:
        lines.append("Productos que vende: " + "; ".join(_clip(p, 60) for p in brand.products[:12]))
    if brand.publishes:
        lines.append("Ejemplos de lo que publica:")
        lines.extend(f"  - {_clip(p, 160)}" for p in brand.publishes[:5])
    return "\n".join(lines)


def _account_block(number: int, account: AccountToReview) -> str:
    head = f"[{number}] {account.network} @{account.handle.lstrip('@')}"
    if account.manual:
        head += " — agregada a mano"
    lines = [head]
    if account.name:
        lines.append(f"  nombre: {_clip(account.name, 80)}")
    if account.category:
        lines.append(f"  categoría: {_clip(account.category, 80)}")
    if account.followers is not None:
        lines.append(f"  seguidores: {account.followers}")
    if account.bio:
        lines.append(f"  bio: {_clip(account.bio, BIO_CHARS)}")
    for caption in list(account.captions)[:MAX_CAPTIONS]:
        if caption.strip():
            lines.append(f"  publicación: {_clip(caption, CAPTION_CHARS)}")
    if account.hashtags:
        tags = list(dict.fromkeys(account.hashtags))[:MAX_HASHTAGS]
        lines.append("  hashtags: " + " ".join(f"#{t}" for t in tags))
    if account.note:
        lines.append(f"  nota del operador: {_clip(account.note, NOTE_CHARS)}")
    if len(lines) == 1:
        lines.append("  (sin datos del perfil)")
    return "\n".join(lines)


def _review_message(brand: BrandBrief, accounts: Sequence[AccountToReview]) -> str:
    blocks = "\n\n".join(_account_block(n, a) for n, a in enumerate(accounts, 1))
    return (
        f"{_brand_block(brand)}\n\n"
        f"Cuentas a revisar ({len(accounts)}):\n\n{blocks}\n\n"
        "Revisa todas y entrega el resultado con revisar_cuentas."
    )


#: The function the consumption ledger books these calls to (m-24955649).
FEATURE = "referentes-revision"


@observability.traced("revisar referentes", tags=("brand_kit",))
def review_accounts(
    brand: BrandBrief,
    accounts: Sequence[AccountToReview],
    *,
    attribution: Attribution,
    api_key: str,
    config: ModelConfig = ModelConfig(REVIEW_MODEL, REVIEW_EFFORT),
    client_factory: ClientFactory | None = None,
) -> tuple[list[AccountReview], CallStats]:
    """Review up to `REVIEW_BATCH` accounts for one brand in one call; the answer is the
    `revisar_cuentas` tool call. Answers for ids that were not asked about, repeated ids
    and malformed items are dropped."""
    if not accounts:
        return [], CallStats(config.model_id, None, 0, 0)
    if len(accounts) > REVIEW_BATCH:
        raise ValueError(f"at most {REVIEW_BATCH} accounts per call, got {len(accounts)}")
    client = (client_factory or default_client)(api_key)
    meter = Meter(config)
    response = create_turn(
        client,
        config,
        meter,
        system=REVIEW_SYSTEM,
        messages=[{"role": "user", "content": _review_message(brand, accounts)}],
        tools=[_review_tool()],
        tool_choice=forced_or_auto(config, REVIEW_TOOL),
        # ~90 output tokens per account (+ ~12 for rubro and pais, version 2; + ~15 for
        # pais_evidencia, version 4); with thinking on, the ceiling the SDK allows without
        # streaming covers the reasoning.
        max_tokens=16000 if config.thinks else max(2048, 160 * len(accounts)),
        attribution=attribution.versioned(REVIEW_PROMPT_VERSION),
    )
    calls = [b for b in tool_uses(response) if b.name == REVIEW_TOOL]
    if not calls:
        raise ReviewAIError(f"{config.model_id} did not call {REVIEW_TOOL}")
    meter.tool_calls = 1
    # The model answers with the number each account was shown under: a caller's id
    # (`otro:pasteleria-dona-rosa`) came back mangled — measured 2026-09-25, the prefix
    # dropped. The caller's own id is still accepted verbatim.
    by_number = {str(n): a.id for n, a in enumerate(accounts, 1)}
    by_id = {a.id: a for a in accounts}
    wanted = set(by_id)
    out: list[AccountReview] = []
    seen: set[str] = set()
    for item in (calls[0].input or {}).get("resultados") or []:
        if not isinstance(item, dict):
            continue
        raw_id = str(item.get("id", "")).strip().strip("[]").strip()
        account_id = by_number.get(raw_id, raw_id)
        kind = item.get("tipo")
        fits = item.get("encaja")
        if account_id not in wanted or account_id in seen:
            continue
        if kind not in KINDS or not isinstance(fits, bool):
            continue
        seen.add(account_id)
        claimed = normalize_country(item.get("pais"))
        evidence = _clip(str(item.get("pais_evidencia") or ""), EVIDENCE_CHARS) if claimed else ""
        country = verify_country(claimed, evidence, by_id[account_id])
        out.append(
            AccountReview(
                id=account_id,
                kind=str(kind),
                fits=fits,
                reason=_clip(str(item.get("razon") or ""), 240),
                rubro=_rubro(item.get("rubro")),
                country=country,
                country_evidence=evidence if country else "",
                claimed_country=claimed,
            )
        )
    return out, meter.stats()


def _rubro(value: object) -> str:
    """A catalog key the model answered, or "" for anything else (a key the catalog
    does not have is dropped, never stored)."""
    key = str(value or "").strip().lower()
    return key if key in RUBROS else ""


def normalize_country(value: object) -> str:
    """Two ASCII letters, upper case — or "" (an empty, long or non-letter answer)."""
    code = str(value or "").strip().upper()
    return code if len(code) == 2 and code.isascii() and code.isalpha() else ""


#: Longest `pais_evidencia` kept; separator between its fragments.
EVIDENCE_CHARS = 160
EVIDENCE_SEPARATOR = "|"

_REGIONAL_A = 0x1F1E6  # REGIONAL INDICATOR SYMBOL LETTER A


def _fold(text: str) -> str:
    """Case-, accent- and spacing-insensitive form for the evidence match. Flags and
    other symbols survive (only combining marks are dropped)."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    bare = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(bare.split())


def _flags(text: str) -> list[str]:
    """The country codes of the flag emoji in `text` (pairs of regional indicators)."""
    letters = [ch for ch in text if _REGIONAL_A <= ord(ch) <= _REGIONAL_A + 25]
    return [
        "".join(chr(ord(ch) - _REGIONAL_A + ord("A")) for ch in letters[i : i + 2])
        for i in range(0, len(letters) - 1, 2)
    ]


def account_texts(account: AccountToReview) -> str:
    """What the account itself says, as the model read it (same clipping as
    `_account_block`): name, category, bio, captions, hashtags. NOT the handle (a handle
    abbreviation is not evidence, RF-12) and NOT the operator's note (the business's own
    words, never the account's)."""
    parts = [_clip(account.name, 80), _clip(account.category, 80), _clip(account.bio, BIO_CHARS)]
    parts += [_clip(c, CAPTION_CHARS) for c in list(account.captions)[:MAX_CAPTIONS]]
    tags = list(dict.fromkeys(account.hashtags))[:MAX_HASHTAGS]
    parts += [f"#{t}" for t in tags]
    return "\n".join(p for p in parts if p)


def verify_country(country: str, evidence: str, account: AccountToReview) -> str:
    """`country` when its written evidence holds, else "" (RF-12, `referentes-review-4`).

    It holds when every fragment of `evidence` (split on `|`) appears in the account's
    own texts (`account_texts`, case/accent/spacing-insensitive, a leading `#` ignored),
    and the evidence is not only flags of OTHER countries. The model's knowledge, the
    language, the handle or the brand's country leave no quotable words in the
    account's texts, so a country inferred from them is dropped here."""
    code = normalize_country(country)
    fragments = [f.strip() for f in str(evidence or "").split(EVIDENCE_SEPARATOR)]
    fragments = [f for f in fragments if f]
    if not code or not fragments:
        return ""
    haystack = _fold(account_texts(account))
    for fragment in fragments:
        needle = _fold(fragment).lstrip("#").strip()
        # two letters ("ve", "sc") match inside any word: too short to prove anything
        too_short = len(needle.replace(" ", "")) < 3 and not _flags(needle)
        if too_short or not _contains(haystack, needle):
            return ""
    flags = _flags(evidence)
    only_flags = bool(flags) and not any(ch.isalnum() for ch in evidence)
    # only flags: they must all be this country's (two flags are two countries, rule 3)
    if only_flags and set(flags) != {code}:
        return ""
    return code


def _contains(haystack: str, needle: str) -> bool:
    """`needle` in `haystack` as whole words where it starts or ends with a letter or digit
    («Cali» is not in «California», «Chile» not in «chiles»); flags, `+58` and the like
    keep a plain match."""
    head = r"(?<!\w)" if needle[0].isalnum() else ""
    tail = r"(?!\w)" if needle[-1].isalnum() else ""
    return re.search(head + re.escape(needle) + tail, haystack) is not None


def review_input_ref(account: AccountToReview) -> str:
    """A short digest of what the model read about one account — the `source_ref` of
    what the review infers about it (the same texts give the same ref)."""
    digest = hashlib.sha256(_account_block(0, account).encode("utf-8")).hexdigest()
    return f"review-input:{digest[:16]}"
