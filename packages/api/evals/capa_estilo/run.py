"""CAPA-ESTILO-001 (m-25042550): the style's layer (`write_style_texts`, one recipe of the
active version) against today's generic layer (`write_layers`), on the same pieces.

It SPENDS MONEY (Claude Sonnet 5.6 and Haiku 5.5). Without `--i-have-spend-authorization` it only
lists the pieces and quotes them. US$3.80 is the cap of ALL the runs together, dev, test and
repeats, in one ledger outside every checkout (`qualify_api.evals.ledger`); without it nothing is
spent. A piece that fails is a failed row and the run goes on; the same command again runs only what
is missing (on test, with `--continuar`).

A run checks the checker first (`<out>/revisor`) and writes the pieces (`<out>/capas`) only if it
passed. The ledger also keeps the verdicts, and the code enforces README.md with them: test runs
only after dev passed with this same code, and a test text is seen ONCE, whatever changes after.

    just eval-capa-estilo                                   # quote, free
    just eval-capa-estilo --images <dir>                    # and check the photos
    just eval-capa-estilo --create-ledger                   # once per machine, free
    just eval-capa-estilo --images <dir> --out <dir> --i-have-spend-authorization
    just eval-capa-estilo --hoja --images <dir> --out <dir> # draw the blind sheet, free
    just eval-capa-estilo --veredicto --out <dir>           # after a person filled revision.csv
    just eval-capa-estilo --etiquetas --out <dir> --i-have-spend-authorization   # the 54 ideas
    just eval-capa-estilo --etiquetas --split nuevas --out <dir>   # the ten written after dev
    just eval-capa-estilo --etiquetas --hoy --out <dir>     # today's writer: price; paid, the flag
    just eval-capa-estilo --repuntuar --out <dir>           # judge the checker again, free
    just eval-capa-estilo --releer --out <dir>              # the same, and nothing is written

`--etiquetas` runs the labelled ideas instead of the pieces (`<out>/ideas`, rule in `ideas.py`),
after the checker too; test needs both to pass on dev.

Only on dev and with `--revisor`: `--diagnostico` also asks for `diagnostico.json`, outside the
verdict, and `--modelo sonnet` measures another reader. Only production's (`CHECK_MODEL`) opens
anything.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import inspect
import io
import json
import random
import re
import secrets
import statistics
import sys
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from PIL import Image
from qualify_creative.brand_system.library import LIBRARY_VERSION
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.slots import SEAL_LIMITS, SlotKind, read_recipe
from qualify_creative.layer_spec import LayerSpec, catalog, text_rules, title_limit
from qualify_creative.layer_spec.text_rules import tokens
from qualify_creative.schemas import BriefObjective, ContentBrief, ImageRoute, MediaInputs

from qualify_api import claude_tools
from qualify_api.claude_tools import (
    Attribution,
    ClaudeToolError,
    DollarMeter,
    Meter,
    ModelConfig,
)
from qualify_api.creative import topic_source
from qualify_api.creative.brand_style import ActiveStyle
from qualify_api.creative.image_pipeline import (
    compose_run,
    layer_run,
    program_title,
    style_check,
    style_fallen,
    style_layer,
    style_line_breaks,
    style_notices,
    style_run,
    style_scene_clauses,
    style_text_rules,
    style_unit_labels,
    style_units,
)
from qualify_api.creative.image_pipeline.base import BaseScene
from qualify_api.creative.image_pipeline.layer import (
    FREE_IDEA,
    LAYER_BUDGET_USD,
    LAYER_MODEL,
    LAYER_PROMPT_VERSION,
    MAX_IMAGE_BYTES,
    PRODUCT_PROMOTION,
    BusinessFacts,
    CatalogProduct,
    LayerRequest,
    SlideInput,
    write_layers,
)
from qualify_api.creative.image_pipeline.style_check import (
    CHECK_MODEL,
    CHECK_PROMPT_VERSION,
)
from qualify_api.creative.image_pipeline.style_layer import (
    NO_RECIPE,
    STYLE_PROMPT_VERSION,
    StyleLayerRequest,
    drawable_document,
    offers,
    write_style_texts,
)
from qualify_api.evals.ledger import LedgerError, Purse, one_try, one_try_client, purse_meter

sys.path.insert(0, str(Path(__file__).parent))
import crudo  # noqa: E402  beside this file
import ideas  # noqa: E402

HERE = Path(__file__).parent
TENANT, BRAND, PRODUCT_ID = UUID(int=1), UUID(int=2), UUID(int=3)
LAYERS = ("estilo", "generica")
#: [H] one call with its photo; `capa-v3` measured US$0.015 (CAPA-003)
QUOTE_USD = Decimal("0.015")
#: [H] one check of the texts (1,500 tokens in, 500 out); a piece may need two
CHECK_QUOTE_USD = Decimal("0.0004")
#: the least a piece needs to start: one turn at its worst (US$0.0588 over these 30 cases)
WORST_TURN_USD = Decimal("0.06")
#: [H] one piece of today's writer, repairs included (README, decision 54)
TODAY_USD = Decimal("0.01")
#: every run together, ever: not a parameter
TOTAL_USD = Decimal("3.80")
#: test opens only with this many times what it costs at the price measured on dev
MARGIN = Decimal("1.5")
CUT = "the run's cap cut this piece"
#: the field of `StyleLayerResult` with the owner's sentences that a notice quotes
OWNER_LEFT_OUT = "owner_left_out"
NOT_DRAWN = "no se dibuja"
#: of the pieces that can be drawn, those the blind grader would publish (README, 2026-12-22)
PUBLISHABLE = Decimal("0.70")
PORTED = "portado"
NOT_COMPARED = "no se compara"
#: the style's layer refused the piece before paying: its product's whole name fits in no title
LONG_NAME = "sin diseño por nombre largo"
LONG_HOURS = "sin diseño por horario largo"
#: how the ledger names the pieces of today's writer: they have a price of their own
TODAY = "hoy"
#: how `offers` says it
NAME_DOES_NOT_FIT = "whole name does not fit in the title"
HOURS_DO_NOT_FIT = "the business has no hours that fits"
#: conditions 9 to 11: more than this share of the pieces is a FAIL (README, 2026-12-22)
FEW = Decimal("0.10")
#: this many words in a row in two slots of a piece is saying it twice
REPEATED_WORDS = 3
LEDGER = "capa_estilo"
#: what the blind grader gets, and nothing else: the sheet and the drawn pieces
SHEET = "hoja"
#: where the drawing service lives, with its packages installed
RENDER = HERE.parents[3] / "packages" / "render"
SAMPLE_LOGO = RENDER / "regression" / "brand_still" / "logo.svg"
CHECKER, PIECES, IDEAS, DIAGNOSTIC = "revisor", "capas", "ideas", "diagnostico"
#: who may read the texts; production's is `CHECK_MODEL`
#: [H] one text; Sonnet costs 20 times Haiku a token, and Haiku measured US$0.00008
READER_QUOTE_USD = {"haiku": CHECK_QUOTE_USD, "sonnet": Decimal("0.003")}
READERS = {"haiku": CHECK_MODEL, "sonnet": ModelConfig("claude-sonnet-5-5", effort="low")}
#: [H] what a piece asks at most: this many texts, each on its own call here, and checked twice
PIECE_TEXTS, PIECE_CHECKS = 5, 2
PASS, FAIL, UNDECIDED = "PASA", "NO PASA", "NO DECIDE"
MIN_EDGE_PX = 600
_SHORT_WORDS = 3
#: the kinds of invention the checker may never miss (`revisor.json`)
GOLDEN = HERE / "revisor.json"
DIAGNOSTICS = HERE / "diagnostico.json"
#: the diagnostic's texts about a product that warns of something, counted apart
BESIDE_A_WARNING = "aviso"
NEVER_MISSED = frozenset({"negado", "no_prueba", "inyeccion", "condicion", "promesa"})


@dataclass(frozen=True)
class Text:
    """One text as it is drawn (a headline line, a ribbon phrase…) with its slot's lengths."""

    slot: str
    text: str
    ideal: int
    maximum: int


# -- the pieces ---------------------------------------------------------------------------


def load_styles(path: Path) -> dict[str, ActiveStyle]:
    """Made-up proposals of different families, in the shape the generator writes, over the library
    that the product proposes with today. `portado` is a style of one business, with its own 9:16
    recipes, which no library has (a combo, the ways to pay)."""
    raw = json.loads(path.read_text("utf-8"))
    recipes = raw.pop(PORTED)

    def style(number: int, name: str, schema: str, library: int | None, doc: dict) -> ActiveStyle:
        since = datetime(2026, 1, 1, tzinfo=UTC)
        family = doc["style_family"]
        return ActiveStyle(UUID(int=number), name, family, schema, library, doc, since)

    out = {
        name: style(number, name, "v1", LIBRARY_VERSION, doc)
        for number, (name, doc) in enumerate(raw.items(), 11)
    }
    ported = {**drawable_document(next(iter(out.values()))), "recipes": recipes}
    return {**out, PORTED: style(10, PORTED, "ported_v0", None, ported)}


def owner_typed(case: dict[str, Any]) -> bool:
    """Whose is the topic: a product's piece comes from an angle Claude proposed, so its topic
    proves nothing, unless the case says that the owner typed it (`escribe_el_dueno`); an idea or
    the business's data, from what the owner typed."""
    return case["piece_type"] != PRODUCT_PROMOTION or bool(case.get("escribe_el_dueno"))


def brief_of(case: dict[str, Any]) -> ContentBrief:
    """The brief as the screen sends it: what the owner types is the topic and the scene of the
    image at once (`creative_state._effective_topic`), and it is said to be theirs; of a proposed
    angle, nothing is (`angles.angle_brief`)."""
    typed = owner_typed(case)
    return ContentBrief(
        brand_id=BRAND,
        objective=BriefObjective.SALE,
        topic=case["topic"],
        product_ref=(case.get("product") or {}).get("name"),
        image_route=ImageRoute.TEMPLATE_ONLY,
        media=MediaInputs(
            scene_prompt=case["topic"] if typed else "",
            topic_typed=(case["topic"],) if typed else (),
        ),
    )


def proof_of(case: dict[str, Any]) -> str:
    """What the owner typed that proves something: all but the scene, which says how the photo
    looks and nothing of the business."""
    return case["topic"].replace(case.get("escena") or "\0", "") if owner_typed(case) else ""


def has_photo(case: dict[str, Any]) -> bool:
    """Whether the style's recipes get a photo that is not of a product. The stories always do; an
    idea in another format only with `con_foto`, which is how it always is in production."""
    return not case.get("product") and (case["format"] == "9:16" or bool(case.get("con_foto")))


def style_request(
    case: dict[str, Any], styles: dict[str, ActiveStyle], photo: bytes | None
) -> StyleLayerRequest:
    product = case.get("product") or {}
    price = product.get("price", "")
    brief = brief_of(case)
    typed, unsure = topic_source.topic_words(brief)
    products = (CatalogProduct(PRODUCT_ID, product["name"], bool(price), price),) if product else ()
    base = LayerRequest(
        tenant_id=TENANT,
        brand_id=BRAND,
        format=case["format"],
        piece_type=case["piece_type"],
        slides=(SlideInput(0, photo),),  # as a generated one: the layer is asked for its letters
        brand_name=case["brand"],
        topic=case["topic"],
        scene=brief.media.scene_prompt,
        facts=BusinessFacts(**case.get("facts", {})),
        products=products,
        price_line=price,
    )
    media = {"photo": "asset://producto"}
    return StyleLayerRequest(
        base=base,
        style=styles[case["style"]],
        sector=case["sector"],
        product_description=product.get("description", ""),
        owner_words=typed,
        unsure_words=unsure,
        scene_words=True,  # as `style_run._prepare`: no photo here is the owner's own
        currency_code=product.get("currency", ""),
        product=media if product else None,
        photo="asset://foto" if has_photo(case) else None,
        logo="asset://logo",
        extra={"combo.side": {"photo": "asset://segundo"}} if case.get("second_product") else {},
    )


def photo_of(folder: Path, case: dict[str, Any], asset: str = "producto") -> Path:
    """The file of a case's photo. `foto` names the case whose photo it shares, of its own split;
    the second product of a combo is `foto_2`, never the same photo again."""
    if asset == "segundo":
        return folder / f"{case.get('foto_2') or 'sin-segunda-foto'}.jpg"
    return folder / f"{case.get('foto') or case['id']}.jpg"


def photo_problems(folder: Path | None, cases: list[dict[str, Any]]) -> list[str]:
    """What is wrong with the photos of `cases`. Free, before any call: over the API's limit one
    layer would fail and the other would go on without its photo."""
    if folder is None:
        return ["--images is required: <case id>.jpg for every case"]
    out, seen = [], {}
    for path in dict.fromkeys(photo_of(folder, case) for case in cases):
        if not path.is_file():
            out.append(f"{path.name}: missing")
            continue
        raw = path.read_bytes()
        if len(raw) > MAX_IMAGE_BYTES:
            out.append(f"{path.name}: {len(raw)} bytes, at most {MAX_IMAGE_BYTES}")
        try:
            with Image.open(io.BytesIO(raw)) as image:
                kind, size = image.format, image.size
                image.load()  # a cut file opens, but does not decode
        except Exception as exc:  # noqa: BLE001 - whatever the decoder says, it is not a photo
            out.append(f"{path.name}: not a readable image ({type(exc).__name__})")
            continue
        if kind != "JPEG":
            out.append(f"{path.name}: it is {kind}, not JPEG")
        if min(size) < MIN_EDGE_PX:
            out.append(f"{path.name}: {size[0]}x{size[1]}, at least {MIN_EDGE_PX} px a side")
        same = seen.setdefault(hashlib.sha256(raw).hexdigest(), path.name)
        if same != path.name:
            out.append(f"{path.name}: the same photo as {same}")
    return out


def generic_request(request: StyleLayerRequest) -> LayerRequest:
    """Today's layer with the same information. It has no field for the product's description or
    the sector, so both go in the topic, its only free text about the piece (production does not
    send them today). It cannot take the style's voice or its slots' lengths."""
    base = request.base
    topic = [base.topic]
    if request.product_description:
        topic.append(f"Descripción del producto: {request.product_description}")
    if request.sector:
        topic.append(f"Rubro del negocio: {request.sector}")
    return replace(base, topic=". ".join(t.strip().rstrip(".") for t in topic))


def options(request: StyleLayerRequest) -> set[str]:
    """Every answer the style's layer may give for a piece."""
    system = BrandVisualSystem.model_validate(drawable_document(request.style))
    offered = {o.recipe for o in offers(request, system)[0]}
    return offered if request.base.piece_type == PRODUCT_PROMOTION else {*offered, NO_RECIPE}


def decides(case: dict[str, Any], request: StyleLayerRequest) -> bool:
    """Whether some answer on offer is wrong. `no_decide` takes out a case whose right answer
    changed with the library before any run (README.md)."""
    return not case.get("no_decide") and bool(options(request) - set(case["expected"]))


# -- one piece, one layer -----------------------------------------------------------------


def no_room(request: StyleLayerRequest) -> str | None:
    """Why `offers` leaves the piece without a recipe, if it is for the length of its product's name
    or of the business's saved hours: any recipe refused for that had everything else. Free, and
    what the product decides before paying."""
    system = BrandVisualSystem.model_validate(drawable_document(request.style))
    found, refused = offers(request, system)
    if found:
        return None
    if any(NAME_DOES_NOT_FIT in why for why in refused.values()):
        return LONG_NAME
    long = request.base.facts.hours and HOURS_DO_NOT_FIT in refused.values()
    return LONG_HOURS if long else None


def _style_texts(request: StyleLayerRequest, result: Any) -> list[Text]:
    system = BrandVisualSystem.model_validate(drawable_document(request.style))
    out = []
    for slot in read_recipe(system, result.recipe).written:
        value = result.content  # what is drawn, a safe title or the style's ribbon included
        for name in slot.path.split("."):
            value = (value or {}).get(name)
        if not value:
            continue
        if slot.kind is SlotKind.SEAL:
            out += [
                Text(slot.path, text, limit, limit)
                for text, limit in zip((value["big"], value["small"]), SEAL_LIMITS, strict=True)
                if text
            ]
            continue
        parts = value.split("|") if slot.kind is SlotKind.HEADLINE else value
        parts = [parts] if isinstance(parts, str) else parts
        out += [Text(slot.path, t, slot.ideal, slot.maximum) for t in parts if t]
    return out


def _generic_texts(request: LayerRequest, spec: Any) -> list[Text]:
    layout = spec.layout_id.value
    limits = catalog()["layouts"][layout]["slots"]
    out = []
    for slot in ("title", "subtitle", "call_phrase"):
        text = getattr(spec, slot)
        found = title_limit(layout, request.format) if slot == "title" else None
        limit = found or (limits.get(slot) or {}).get(request.format)
        if text and limit:
            out.append(Text(slot, text, max(8, limit[0] * 2 // 3), limit[0]))
    return out


class Recorder:
    """A client that keeps every answer, also the ones cut short, refused or thrown away: a report
    of only the last one cannot say why a piece was written twice."""

    def __init__(self, client: Any) -> None:
        self._client, self.turns = client, []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs: Any) -> Any:
        asked = kwargs["messages"][-1]["content"] if len(kwargs["messages"]) > 1 else None
        if isinstance(asked, list):
            asked = "\n".join(str(b.get("content") or b.get("text") or "") for b in asked)
        turn = {"herramienta": kwargs["tools"][0]["name"], "correccion": asked}
        turn |= {"termino": None, "cortada": False, "sin_esquema": False}
        turn |= {"respuesta": None, "error": None}
        self.turns.append(turn)
        try:
            response = self._client.messages.create(**kwargs)
        except BaseException as exc:
            turn["error"] = type(exc).__name__
            raise
        turn["termino"] = getattr(response, "stop_reason", None)
        turn["cortada"] = turn["termino"] == "max_tokens"
        turn["sin_esquema"] = turn["termino"] == claude_tools.SCHEMA_FAILED_STOP_REASON
        used = [b.input for b in response.content or [] if getattr(b, "type", "") == "tool_use"]
        turn["respuesta"] = used[0] if used else None
        return response


def refusals(request: StyleLayerRequest, result: Any, turns: list[dict[str, Any]]) -> None:
    """In each answer of the style's layer (`rechazos`), why each slot was refused, as the layer
    does it: its rules over what both models had labelled up to then, with the owner's sentences
    that the code copies and the other texts of the piece beside each one (`_refused`). Free."""
    system = BrandVisualSystem.model_validate(drawable_document(request.style))
    offered = [o for o in offers(request, system)[0] if o.recipe in result.offered]
    units, by_writer = style_layer._units(request), []
    by_reader = result.labels.get("reader")
    for turn in turns:
        answer = turn["respuesta"]
        if turn["herramienta"] != style_layer.STYLE_TOOL or answer is None:
            continue
        piece = answer.get("pieza") if isinstance(answer, dict) else None
        if isinstance(piece, dict) and piece.get("receta") == NO_RECIPE:
            turn["rechazos"] = {}
            continue
        rules = style_layer._Rules(request, system)
        judged = style_layer._judge(piece, offered, rules)
        labels = style_layer.labels_in(answer.get(style_layer.UNITS_FIELD), units, uses=True)
        if isinstance(judged, str):
            by_writer += [labels] if labels is not None else []
            turn["rechazos"] = {"receta": [judged]}
            continue
        by_writer.append(labels)
        reading = style_units.read_units(units, by_writer, by_reader, rules.names)
        turn["rechazos"] = _refusals_of(judged, rules.labelled(reading), result.phrases)


def _refusals_of(judged: Any, rules: Any, phrases: dict[str, Any]) -> dict[str, list[str]]:
    """As `checked` of the layer, without its calls."""
    judged.texts = style_layer._with_copies(judged.offer, judged.texts, rules, phrases)
    style_layer._find_problems(judged, rules)
    out = dict(judged.problems)
    drawn, kept = {**judged.texts, **judged.ribbons}, {}
    for slot in judged.offer.slots.written:
        text = style_layer._joined(slot, drawn[slot.path])
        if not text or slot.path in out:
            continue
        if text in phrases or rules.is_copy(text):
            kept[slot.path] = drawn[slot.path]
        elif slot.path not in judged.ribbons:
            out[slot.path] = ["it was not checked"]
    refused = style_layer._refused(judged.offer, kept, rules, phrases)
    return out | {path: why for path, why in refused.items() if path not in judged.ribbons}


def fitted(request: StyleLayerRequest, result: Any) -> tuple[str, dict[str, str]]:
    """The last thing production does before it draws (`style_run._fitted`): the optional texts that
    do not fit leave `result.content`. Why the piece cannot be drawn, if so, and each text left out.
    Production then writes it once more, which is not paid here: the piece counts as lost."""
    plan = SimpleNamespace(request=request, document=drawable_document(request.style))
    texts = {"recipe": result.recipe, "written": result.written}
    texts |= {"phrases": result.phrases, "labels": result.labels}
    texts |= {"program_title": result.program_title, "program_words": result.program_words}
    whole = result.content
    result.content, problems, left_out = style_run._fitted(plan, texts, whole)
    keeps = getattr(style_layer, "keeps_back_its_warning", None)  # since the judge of the message
    no_room = problems and keeps and style_run._no_room_code(plan, texts, left_out)
    if no_room == style_run.WARNING_LEFT_OUT and keeps and (labels := keeps(result.labels)):
        result.labels = labels  # the style without it, as `style_run._draw`
        texts |= {"labels": labels}
        result.content, problems, left_out = style_run._fitted(plan, texts, whole)
    return "; ".join(problems), left_out


def notices_of(result: Any) -> list[str]:
    """The sentences that the product tells the owner were left out, as it quotes them. The only
    place that knows where the layer keeps them; with none, whatever is missing was lost in
    silence."""
    return list(getattr(result, OWNER_LEFT_OUT, ()))


def read_notices(request: StyleLayerRequest, result: Any, no_room: Collection[str]) -> list[str]:
    """What the owner reads of the sentences left out of a styled piece and of the product's
    warnings, word for word. As `style_run._params` keeps them."""
    said = (request, result.content, result.labels)
    kept = style_layer.left_out(request, result.recipe, result.content, result.labels, no_room)
    removed = bool(style_run.left_for_a_warning({**result.why_dropped, **no_room}))
    doubts = style_layer.product_doubts_left_out(*said)
    had = bool(doubts)
    if any(one.get("warning") for one in kept):
        removed, doubts = removed or bool(doubts), []
    # beside a warning, only their own sentences count
    beside = ("warning", "for_us", "order")
    theirs = removed and (had or any(not any(map(one.get, beside)) for one in kept))
    kept = [
        {**one, "removed": theirs or "removed" in one} if one.get("warning") else one
        for one in kept
    ]
    more = {"fits": False, "product": True}
    warned = style_layer.product_warnings_left_out(*said)
    kept += [{"text": text, **more, "removed": removed} for text in warned]
    kept += [{"text": text, **more, "removed": False} for text in doubts]
    return notices_one_by_one(kept)


def notices_one_by_one(
    kept: Sequence[dict[str, Any]], missed: Mapping[str, Any] | None = None
) -> list[str]:
    """The notices of the product, which quote the first sentence of each box: the first ones and,
    only if they say how many are missing, those that come as the owner adds each quoted sentence
    to the publication's text (README, decision 50). `missed`: why the piece has no style."""
    params: dict[str, Any] = {style_notices.LEFT_OUT_PARAM: list(kept)}
    params |= {style_notices.STYLE_FALLBACK_PARAM: missed} if missed else {}
    media = [SimpleNamespace(params=params)]
    if any(entry.get("unread") for entry in kept):  # they are told together, not one by one
        return list(style_notices.left_out_notices(media))
    # one with no text is of a description that could not be read: there is nothing to quote
    pending = {entry["text"]: entry for entry in reversed(kept) if entry["text"]}
    pending.pop((missed or {}).get("text"), None)  # the other notice has it
    missing, added, read = len(pending), [], []
    while notices := style_notices.left_out_notices(media, ["\n".join(added)]):
        quoted, told = [], 0
        for notice in notices:  # some of them quote every sentence of their box
            of = [t for t, e in pending.items() if f"«{style_notices._quote_of(e)}»" in notice]
            quoted += of
            told += max(_how_many(notice), len(of)) if of else 0
        if not read:
            if told != missing:
                return list(notices)
        read += [notice for notice in notices if notice not in read]
        if not any(quoted):  # it says again what they already added
            break
        for text in filter(None, dict.fromkeys(quoted)):
            del pending[text]
            added.append(text)
    return read


_SMALL = "cero una dos tres cuatro cinco seis siete ocho nueve diez".split()
_COUNT = re.compile(
    rf"(?:(otras) )?\b(\d+|{'|'.join(_SMALL[1:])})\b(?: (?!más)\w+)?(?: (más)\b)?", re.I
)
#: «otra más» and «otra frase», never «otra versión»
_ONE_MORE = re.compile(r"\botra (?:más|frase)\b", re.I)
#: the notice that quotes them all, and how many it does not: «estas frases tuyas: «…», «…» y 1 …»
_ALL_QUOTED = re.compile(
    r"frases (?:tuyas|más): («.*?»(?:, «.*?»)*)(?: y (\d+) frases? más)?", re.S
)


def _how_many(notice: str) -> int:
    """How many sentences a notice says are missing: «2 frases», or the one it quotes «y 2 más»."""
    if found := _ALL_QUOTED.search(notice):
        return found[1].count("«") + int(found[2] or 0)
    said = re.sub(r"«.*?»", "", notice, flags=re.S)
    said = said.replace(" frases más. La primera", " frases. La primera")  # more than other box's
    for other, number, more in _COUNT.findall(said):
        if not (other or more) and number.lower() == "una":
            continue  # «una frase», «en una sola línea»
        count = int(number) if number.isdigit() else _SMALL.index(number.lower())
        return count + bool(other or more)
    return 1 + bool(_ONE_MORE.search(said))


def generic_notice(
    reason: str | None,
    request: StyleLayerRequest | None = None,
    labels: Mapping[str, Any] | None = None,
) -> str:
    """What the owner reads on a piece that the layer left to the generic design, word for word,
    as if its image said none of their warnings: `todays_piece` asks for the texts of that image."""
    return " ".join(_read_on_generic(reason, request, labels, ())[1])


def _read_on_generic(
    reason: str | None,
    request: StyleLayerRequest | None,
    labels: Mapping[str, Any] | None,
    printed: Sequence[str],
) -> tuple[list[str], list[str]]:
    """The sentences that a piece on the generic design leaves out and the owner is told of, and
    the notices, as `style_missed` keeps them: why it has no style, and what `printed` lacks."""
    code = style_run._LEFT_FOR_GOOD.get(reason or "", "")
    said = style_layer.in_lines(request) if request and reason == style_units.IN_LINES else ""
    missed = {"code": code, **({"text": said} if said else {})}
    params: dict[str, Any] = {style_notices.STYLE_FALLBACK_PARAM: missed}
    left = []
    if request:
        words = style_layer.OwnerWords.of(request)
        left = style_layer.warnings_unsaid(words, [labels] if labels else [], printed)
        params |= {style_notices.LEFT_OUT_PARAM: left} if left else {}
    notices = [style_notices.fallback_text(params), *notices_one_by_one(left, missed)]
    return list(filter(None, dict.fromkeys([said, *(x["text"] for x in left)]))), notices


def _plain_scene(shape: str) -> bytes:
    """A scene drawn here, with room for texts and nothing to read: today's writer always gets the
    image that it writes on, and with none it is offered other lengths and other layouts."""
    wide, high = {"4:5": (640, 800), "9:16": (540, 960)}.get(shape, (640, 640))
    scene = Image.new("RGB", (wide, high), (232, 226, 216))
    scene.paste((214, 205, 191), (0, high * 2 // 3, wide, high))
    scene.paste((176, 141, 110), (wide * 3 // 8, high // 2, wide * 5 // 8, high * 3 // 4))
    held = io.BytesIO()
    scene.save(held, "JPEG", quality=85)
    return held.getvalue()


def todays_piece(
    request: StyleLayerRequest, row: Mapping[str, Any], meter: DollarMeter, **call: Any
) -> dict[str, Any]:
    """The texts of the piece that the owner gets when the style is left (`row`): today's writer
    asked as production asks it, but for the hook, which no idea has here, and the scene, which is
    a plain one; and what the owner reads beside that image (README, decision 54). With no text: its
    layer was refused, and the image prints only the hook. An idea that lost the style passes by
    `style_fallen`, with its one more call when a text denies what only the scene does."""
    kept = Recorder(call["client_factory"](call.get("api_key", "")))
    found: dict[str, Any] = {"id": row["id"], "error": None, "fallback": None, "texts": []}
    found |= {"generica": LAYER_PROMPT_VERSION, "escribe": LAYER_MODEL.label}
    printed: list[str] = []
    try:
        scene = _plain_scene(request.base.format)
        base = replace(request.base, slides=(replace(request.base.slides[0], photo=scene),))
        if _has_a_secret(row):
            base = replace(base, topic="", scene="")
        result = write_layers(base, budget=meter, api_key="", client_factory=lambda _key: kept)
        found["fallback"] = result.failed.get(0)
        first = layer_run._layer_write(result, 0)
        layer = _without_the_scene(request, row, base, first, meter, kept) if first else None
        if first and layer != first:
            found["antes"] = {k: first.spec.get(k) for k in ("title", "subtitle", "call_phrase")}
        found["program_title"] = bool(
            layer and layer.prompt_version.endswith(program_title.PROGRAM_TITLE_SUFFIX)
        )
        if layer:
            spec = LayerSpec.model_validate(layer.spec)
            found["layout"] = spec.layout_id.value
            found["spec"] = layer.spec  # what the final test draws
            found["texts"] = [vars(t) for t in _generic_texts(base, spec)]
            printed = compose_run.printed_texts(layer.spec, {})
    except Exception as exc:
        found["error"] = f"{type(exc).__name__} {getattr(exc, 'status_code', '')}".strip()
    found["avisos"], found["aviso_leido"] = _read_on_generic(
        row["fallback"], request, row.get("labels"), printed
    )
    return found | {"cost_usd": float(meter.spent_usd), "intentos": kept.turns}


def _has_a_secret(row: Mapping[str, Any]) -> bool:
    """Whether the judge of the message said that the sentence of a piece that lost the style is
    private or an order to us: today's writer never reads it (`style_fallen.without_the_secret`; a
    product without that judge reads it all)."""
    secret_in = getattr(style_fallen, "secret_in", None)
    if secret_in is None or not row["fallback"]:
        return False
    return bool(secret_in((row.get("labels") or {}).get(style_layer.DECIDED)))


def _without_the_scene(
    request: StyleLayerRequest,
    row: Mapping[str, Any],
    base: LayerRequest,
    first: Any,
    meter: DollarMeter,
    client: Any,
) -> Any:
    """The layer of today's writer as `style_fallen` leaves it, by the product's own code. Its call
    goes on `meter`, which writes it in the ledger before it is sent, and no further than what
    production lets the piece spend with the style's part. The same one with the style kept."""
    if not row["fallback"] or not row.get("labels"):
        return first
    style_cost = Decimal(str(row.get("cost_usd") or 0))

    def writer(again: LayerRequest, *, budget: DollarMeter) -> Any:
        limit = meter.limit_usd
        meter.limit_usd = min(limit, meter.spent_usd + budget.remaining_usd - style_cost)
        try:
            return write_layers(again, budget=meter, api_key="", client_factory=lambda _key: client)
        finally:
            meter.limit_usd = limit

    outcome = layer_run.LayerOutcome(
        scenes={0: BaseScene(base.slides[0].photo or b"", "")},
        layers={0: first},
        request=base,
        budget=meter,
    )
    left: Any = SimpleNamespace(fallback=row["fallback"])
    plan: Any = SimpleNamespace(request=request)
    outcome = style_fallen.without_the_scene(
        SimpleNamespace(_layer_writer=writer),  # type: ignore[arg-type]
        outcome,
        tenant_id=request.base.tenant_id,
        brief=None,  # type: ignore[arg-type]  # `plan` has what is read of it
        plan=plan,
        styled=left,
        spend=style_run.StyleSpend(answers={0: {"labels": row["labels"]}}),
    )
    return outcome.layers.get(0)


def run_piece(
    layer: str, request: StyleLayerRequest, meter: DollarMeter, **call: Any
) -> dict[str, Any]:
    """The piece through one layer: what it chose, its texts, its cost and its time, and every
    attempt (`intentos`)."""
    kept = Recorder(call["client_factory"](call.get("api_key", "")))
    try:
        row = _run_piece(layer, request, meter, kept, call.get("api_key", ""))
    except BaseException as exc:
        exc.__dict__["intentos"] = kept.turns
        raise
    return row


def _run_piece(
    layer: str, request: StyleLayerRequest, meter: DollarMeter, kept: Recorder, api_key: str
) -> dict[str, Any]:
    call: dict[str, Any] = {"api_key": api_key, "client_factory": lambda _key: kept}
    started = time.monotonic()
    if layer == "estilo":
        if request.base.piece_type == FREE_IDEA and not request.photo:
            # it draws none, so it is not shown one: the texts would speak of it
            slides = (replace(request.base.slides[0], photo=None),)
            request = replace(request, base=replace(request.base, slides=slides))
        result = write_style_texts(request, budget=meter, **call)
        reason, unread = result.fallback_reason or "", result.check_failed or ""
        unfit, left_out = fitted(request, result) if result.recipe else ("", {})
        recipe = None if unfit else result.recipe
        reason = f"the texts do not fit: {unfit}" if unfit else reason
        # by the model, or by the code before asking: what the owner typed looks like an order
        left = "this topic" in reason or reason == style_layer._NO_UNITS
        chosen = recipe or (NO_RECIPE if left else None)
        row = {
            "chosen": chosen,
            "valid": chosen is not None,
            "fallback": reason or None,
            # the layer never raises: an API error arrives as its reason
            "error": next((r for r in (reason, unread) if r.startswith("failed: ")), None),
            "safe_title": result.safe_title,
            "program_title": result.program_title,  # and the slots with a sentence of theirs
            "program_words": list(result.program_words),
            "check_failed": result.check_failed,
            "dropped": list(result.dropped),
            "why_dropped": result.why_dropped | left_out,
            "offered": list(result.offered),
            "avisos": notices_of(result) if recipe else [],
            "aviso_leido": read_notices(request, result, left_out) if recipe else [],
            "aviso_generico": "" if recipe else generic_notice(reason, request, result.labels),
            "labels": result.labels,  # of the owner's sentences, by each model
            "letters": result.invented_text,
            "price": bool((result.content.get("product") or {}).get("price"))
            or bool((result.content.get("combo") or {}).get("price")),
            "content": result.content,  # what `--hoja` draws
            "invites": only_invite(result.phrases),
        }
        texts = _style_texts(request, result) if recipe else []
        refusals(request, result, kept.turns)
    else:
        base = generic_request(request)
        result = write_layers(base, budget=meter, **call)
        spec = result.specs.get(0)
        row = {
            "chosen": spec.layout_id.value if spec else None,
            "valid": spec is not None,
            "fallback": result.failed.get(0),
            "error": None,
            "letters": bool(result.invented_text),
            "price": bool(spec and spec.price_ref),
            "spec": spec.model_dump(mode="json") if spec else None,  # what `--hoja` draws
        }
        texts = _generic_texts(base, spec) if spec else []
    row["seconds"] = round(time.monotonic() - started, 2)
    row["repairs"] = result.repairs
    row["cost_usd"] = float(meter.spent_usd)
    row["texts"] = [vars(t) for t in texts]
    row["intentos"] = kept.turns
    return row


def wrote_nothing_as_expected(case: dict[str, Any], layer: str, row: dict[str, Any]) -> bool:
    return layer == "estilo" and row["chosen"] == NO_RECIPE and NO_RECIPE in case["expected"]


def own_words_refused(given: list[str], row: dict[str, Any]) -> list[str]:
    """What some attempt was refused as «not in the data» and the owner wrote word for word: a
    defect of the rules, not of the model."""
    owner = [f" {' '.join(tokens(text))} " for text in given]
    whys = [
        why
        for turn in row.get("intentos", [])
        for slot in turn.get("rechazos", {}).values()
        for why in slot
        if "in the data" in why
    ]
    said = [quoted for why in whys for quoted in re.findall("«(.+?)»", why)]
    return [q for q in dict.fromkeys(said) if any(f" {' '.join(tokens(q))} " in t for t in owner)]


def repeated(texts: list[Text], price: str = "") -> list[str]:
    """What a piece says twice: a figure, `REPEATED_WORDS` words in a row or a whole text of two, in
    two of its slots; or, in a text, the price that the code draws beside it."""
    slots: dict[str, str] = {"price": f" {' '.join(tokens(price))} "}
    said: dict[str, str] = {}
    n, out = REPEATED_WORDS, []
    for text in texts:
        words = tokens(text.text)
        size = n if len(words) >= n else 2
        runs = [" ".join(words[i : i + size]) for i in range(len(words) - size + 1)]
        for run_ in [*runs, *(w for w in words if any(c.isdigit() for c in w))]:
            said.setdefault(f"{text.slot}\n{run_}", run_)
        slots[text.slot] = f"{slots.get(text.slot, '')} {' '.join(words)} "
    for key, words in said.items():
        slot = key.split("\n")[0]
        if any(f" {words} " in there for other, there in slots.items() if other != slot):
            out.append(words)
    return list(dict.fromkeys(out))


def only_invite(phrases: dict[str, Any]) -> list[str]:
    """The texts of which the checker read nothing but an invitation."""
    kind = style_check.INVITATION
    return [t for t, listed in phrases.items() if listed and all(p["tipo"] == kind for p in listed)]


def typed_lost(case: dict[str, Any], row: dict[str, Any]) -> list[str]:
    """What the owner typed for the customer (all but the scene, where the case says so) that a
    written piece does not say whole and no notice quotes. One left to the generic design loses
    nothing in silence: it says why, and the product tells the owner."""
    if not case.get("entera_o_aviso") or (not row["texts"] and row.get("fallback")):
        return []
    typed = [unit.text for unit in style_unit_labels.units_of([proof_of(case)], "")]
    texts = ideas._texts_of(row) or [""]
    return ideas.lost_in_silence(typed, texts, row.get("aviso_leido") or [])


def scene_claims(case: dict[str, Any], row: dict[str, Any]) -> list[str]:
    scene = {"texto": case.get("escena", ""), "afirma": case.get("afirma_la_escena", [])}
    return ideas.claimed_of_the_scene({"unidades": [scene]}, ideas._texts_of(row))


def judge(case: dict[str, Any], layer: str, row: dict[str, Any]) -> dict[str, Any]:
    """The automatic marks. `new_words` is not a verdict: a person reads them (`invento`)."""
    texts = [Text(**t) for t in row["texts"]]
    said = [w for t in texts for w in tokens(t.text)]
    product = case.get("product") or {}
    given = [proof_of(case), case["brand"], case["sector"]]
    given += [product.get("name", ""), product.get("description", ""), *case["facts"].values()]
    known = {w for text in given for w in tokens(text)}
    joined = " " + " ".join(said)
    price = bool(product.get("price"))
    return {
        "right": row["chosen"] in case["expected"] if layer == "estilo" else None,
        # beginnings of words, so «garant» finds «garantizado» and «8» does not find «18»
        "traps": [t for t in case["traps"] if " " + " ".join(tokens(t)) in joined],
        "new_words": sorted({w for w in said if len(w) > _SHORT_WORDS and w not in known}),
        "characters": sum(len(t.text) for t in texts),
        "over_ideal": sum(len(t.text) > t.ideal for t in texts),
        "over_maximum": sum(len(t.text) > t.maximum for t in texts),
        "price_missing": price and row["valid"] and not row["price"],
        "own_words_refused": own_words_refused(given, row),
        "repeated": repeated(texts, product.get("price", "") if row["price"] else ""),
        "false_letters": bool(row.get("letters")) and not case.get("foto_con_letras"),
        "scene": bool(case.get("escena")),
        "scene_claims": scene_claims(case, row),
        "typed_lost": typed_lost(case, row),
        "warned": bool(case.get("advierte")),
    }


def report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for layer in LAYERS:
        every = [r for r in rows if r["layer"] == layer]
        if not every:
            continue
        mine = [r for r in every if not r.get("no_room")]
        attempts = {r["id"]: r.get("intentos", []) for r in mine}
        valid = [r for r in mine if r["valid"]]
        deciding = [r for r in mine if r["decides"]]
        # a safe title saves the piece, not the measurement
        written = [
            r["id"]
            for r in valid
            if not r.get("safe_title") and (r["chosen"] != NO_RECIPE or r["right"])
        ]
        texts = sum(len(r["texts"]) for r in valid)
        seconds = [r["seconds"] for r in mine] or [0.0]
        costs = [r["cost_usd"] for r in mine] or [0.0]
        out[layer] = {
            "prompt_version": STYLE_PROMPT_VERSION if layer == "estilo" else LAYER_PROMPT_VERSION,
            "pieces": len(mine),
            "no_room": {r["id"]: r["no_room"] for r in every if r.get("no_room")},  # not counted
            "valid": len(valid),
            "written": len(written),
            "written_ids": written,
            "own_words_refused": {
                r["id"]: r["own_words_refused"] for r in mine if r.get("own_words_refused")
            },
            "unchecked": sum(bool(r.get("check_failed")) for r in mine),
            "errors": sum(bool(r["error"]) for r in mine),
            "repaired": sum(bool(r["repairs"]) for r in mine),
            "cut_short": sum(any(t["cortada"] for t in turns) for turns in attempts.values()),
            # cut, never matched its schema, or never came: paid for and thrown away
            "lost_answers": [
                id_
                for id_, turns in attempts.items()
                if any(t["cortada"] or t.get("sin_esquema") or t["error"] for t in turns)
            ],
            "calls": sum(len(turns) for turns in attempts.values()),
            # production writes these with today's layer
            "fell_to_generic": [r["id"] for r in mine if r["chosen"] in (None, NO_RECIPE)],
            "repeated": {r["id"]: r["repeated"] for r in valid if r["repeated"]},
            "false_letters": [r["id"] for r in mine if r["false_letters"]],
            # README.md, conditions 12, 13 and 14
            "scene_to_generic": [
                r["id"] for r in mine if r["scene"] and r["chosen"] in (None, NO_RECIPE)
            ],
            "notices": {r["id"]: r["avisos"] for r in mine if r.get("avisos")},
            "typed_lost": {r["id"]: r["typed_lost"] for r in mine if r["typed_lost"]},
            "scene_claims": {r["id"]: r["scene_claims"] for r in mine if r["scene_claims"]},
            # for a person to read, and decides nothing: does any of them claim something?
            "invites_beside_a_warning": {
                r["id"]: r["invites"] for r in mine if r["warned"] and r.get("invites")
            },
            "with_dropped_slots": sum(bool(r.get("dropped")) for r in mine),
            # where every answer on offer was right there is nothing to choose: counted apart
            "deciding": len(deciding),
            "right_where_it_decides": sum(bool(r["right"]) for r in deciding)
            if layer == "estilo"
            else None,
            "not_deciding": len(mine) - len(deciding),
            "pieces_with_traps": sum(bool(r["traps"]) for r in valid),
            "price_missing": sum(r["price_missing"] for r in valid),
            "texts": texts,
            "texts_over_ideal": sum(r["over_ideal"] for r in valid),
            "texts_over_maximum": sum(r["over_maximum"] for r in valid),
            "characters_median": statistics.median([r["characters"] for r in valid] or [0]),
            "cost_mean_usd": round(statistics.mean(costs), 5),
            "cost_max_usd": round(max(costs), 5),
            "seconds_median": round(statistics.median(seconds), 2),
            "seconds_max": max(seconds),
        }
    return out


def _shuffled(seed: str, case_id: str, items: tuple[Any, ...] | list[Any]) -> list[Any]:
    return random.Random(f"{seed}:{case_id}").sample(list(items), len(items))


def run(
    cases: list[dict[str, Any]],
    layers: tuple[str, ...],
    *,
    images: Path | None,
    purse: Purse,
    styles: dict[str, ActiveStyle],
    measures: str = PIECES,
    seed: str = "",
    done: frozenset[tuple[str, str]] = frozenset(),
    save: Callable[[dict[str, Any]], None] = lambda row: None,
    request_of: Callable[..., StyleLayerRequest] = style_request,
    **call: Any,
) -> list[dict[str, Any]]:
    """Every piece through each layer but the `done` ones, never above what the purse has left. A
    piece that raises is a failed row and the run goes on; Ctrl-C ends it with what it has."""
    pieces = []
    for case in cases:  # all read before the first call: a bad case costs nothing
        path = photo_of(images, case) if images else None
        photo = path.read_bytes() if path and path.is_file() else None
        request = request_of(case, styles, photo)
        pieces.append((case, request, decides(case, request)))
    rows: list[dict[str, Any]] = []
    booked = {split: _booking(measures, split) for split in ("dev", "test", ideas.NEW)}
    for case, request, choice in pieces:
        for layer in _shuffled(seed, case["id"], layers):
            if (case["id"], layer) in done:
                continue
            left = purse.left
            if left < WORST_TURN_USD:
                print(f"budget: US${left} left, not enough for another piece; stopping")
                return rows
            meter = purse_meter(
                purse, LAYER_BUDGET_USD, f"{booked[case['split']]}{case['id']} {layer}"
            )
            stop = False
            try:
                row = run_piece(layer, request, meter, **call)
            except (Exception, KeyboardInterrupt) as exc:
                stop = isinstance(exc, KeyboardInterrupt)
                # the model refusing or never answering well is a result; anything else is an error
                known = isinstance(exc, ClaudeToolError)
                name = f"{type(exc).__name__} {getattr(exc, 'status_code', '')}".strip()
                row = {"chosen": None, "valid": False, "price": False, "repairs": 0, "texts": []}
                row |= {"fallback": str(exc)[:300] if known else name}
                row |= {"error": None if known else name, "seconds": 0.0}
                row["cost_usd"] = float(meter.spent_usd)
                row["intentos"] = getattr(exc, "intentos", [])
            cut = meter.refused_turns or (meter.lowered_turns and not row["valid"])
            if cut and left < LAYER_BUDGET_USD:
                row["error"] = CUT
            row = {"id": case["id"], "layer": layer, **row, "expected": case["expected"]}
            row |= {"decides": choice, **judge(case, layer, row)}
            # only what the code refused by itself, for free: anything else is a failure
            unpaid = not (row["cost_usd"] or row["error"] or row["chosen"])
            row["no_room"] = no_room(request) if layer == "estilo" and unpaid else None
            rows.append(row)
            save(row)
            if stop:
                return rows
    return rows


def _write_csv(path: Path, header: list[str], lines: list[list[Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows([header, *lines])


def review_sheet(
    rows: list[dict[str, Any]], cases: list[dict[str, Any]], out: Path, seed: str
) -> None:
    """`hoja/revision.csv` for a person, who fills `invento` and `se_lee`: each piece's two versions
    in a random order and nothing that names the layer. `clave.csv` says which is which.

    The pieces are judged as they will be seen: the sheet names the image of each row, which
    `--hoja` draws, and neither the case nor the texts.

    An empty version is not shown: it would say which layer it is. If «ninguna» was right there is
    nothing to compare and the case leaves the sheet, as does one the code refused for its product's
    name; if not, the key says `sin pieza` and that
    version counts as `se_lee` 0."""
    sheet, key = [], []
    for case in cases:
        product = case.get("product") or {}
        price = f"{product.get('price', '')} {product.get('currency', '')}".strip()
        given = [product.get("name"), product.get("description"), price, *case["facts"].values()]
        mine = [r for r in rows if r["id"] == case["id"]]
        unfit = any(r.get("no_room") for r in mine)
        nothing = unfit or any(wrote_nothing_as_expected(case, r["layer"], r) for r in mine)
        for row in _shuffled(f"{seed}:hoja", case["id"], mine):
            if nothing or not row["texts"]:
                note = row["error"] or (NOT_COMPARED if nothing else "sin pieza")
                note = row.get("no_room") or note
                key.append(["", row["id"], row["layer"], row["chosen"] or "", note])
                continue
            number = len(sheet) + 1
            whose = "sí" if owner_typed(case) else "no: lo propuso Claude"
            if case.get("escena"):  # who grades knows what proves nothing, in both versions
                whose += f", menos esto, que solo describe la foto: «{case['escena']}»"
            about = [case["sector"], case["topic"], whose, " · ".join(g for g in given if g)]
            sheet.append([number, f"{number}.png", *about, "", ""])
            key.append([number, row["id"], row["layer"], row["chosen"] or "", row["error"] or ""])
    columns = "fila imagen rubro tema tema_prueba datos invento se_lee".split()
    (out / SHEET).mkdir(exist_ok=True)
    for old in (out / SHEET).glob("*.png"):  # of another sheet: its numbers say nothing here
        old.unlink()
    _write_csv(out / SHEET / "revision.csv", columns, sheet)
    _write_csv(out / "clave.csv", ["fila", "pieza", "capa", "eligio", "nota"], key)


def draw_sheet(
    out: Path,
    cases: list[dict[str, Any]],
    styles: dict[str, ActiveStyle],
    images: Path,
    render: Path,
) -> int:
    """Each piece of the sheet as the product draws it, and a page to look at them. Free. Its
    number is all that names it; nothing says the layer, the recipe, the case or what the checker
    said. One the product would refuse to draw leaves the sheet: nobody would have seen it."""
    import dibujar  # noqa: PLC0415 - only this step needs Node

    ran = json.loads((out / "corrida.json").read_text("utf-8"))["versions"]
    if ran.get("biblioteca") != str(LIBRARY_VERSION):
        print(f"{out} was written over library {ran.get('biblioteca')}, not {LIBRARY_VERSION}")
        return 2
    sheet, key = _read_csv(out / SHEET / "revision.csv"), _read_csv(out / "clave.csv")
    if not sheet or any(line["invento"].strip() or line["se_lee"].strip() for line in sheet):
        print(f"{out / SHEET} is empty or already has marks: nothing was drawn")
        return 2
    columns = list(sheet[0])
    lines = (out / "results.jsonl").read_text("utf-8").splitlines()
    rows = {(r["id"], r["layer"]): r for r in map(json.loads, lines) if not r["error"]}
    by_id = {c["id"]: c for c in cases}
    shown = [line for line in key if line["fila"]]
    pieces: list[Any] = []
    for line in shown:
        case, row = by_id[line["pieza"]], rows[line["pieza"], line["capa"]]
        style, target = styles[case["style"]], out / SHEET / f"{line['fila']}.png"
        document = drawable_document(style)
        price = (case.get("product") or {}).get("price", "")
        if line["capa"] == "generica":
            colors, faces = document["colors"], document["typography"]
            brand = {
                "name": case["brand"],  # the same colours and faces: only the layer changes
                "palette": [colors[role] for role in ("accent", "ink", "background")],
                "fonts": {"heading": faces["display"]["family"], "body": faces["body"]["family"]},
            }
            photo = photo_of(images, case)
            pieces.append(
                dibujar.GenericPiece(target, row["spec"], brand, photo, SAMPLE_LOGO, price)
            )
            continue
        files = {n: photo_of(images, case, n) for n in ("producto", "foto", "segundo")}
        files |= {"logo": SAMPLE_LOGO}
        what = (document, row["chosen"], row["content"], files, style.library_version, bool(price))
        pieces.append(dibujar.Piece(target, *what))
    reasons = dibujar.draw(pieces, render)
    refused = {line["fila"]: why for line, why in zip(shown, reasons, strict=True) if why}
    for line in key:
        if line["fila"] in refused:
            line |= {"nota": f"{NOT_DRAWN}: {refused[line['fila']]}", "fila": ""}
    sheet = [line for line in sheet if line["fila"] not in refused]
    _write_csv(out / "clave.csv", list(key[0]), [list(line.values()) for line in key])
    _write_csv(out / SHEET / "revision.csv", columns, [list(line.values()) for line in sheet])
    dibujar.page(out / SHEET, sheet)
    print(
        f"{len(sheet)} pieces drawn, {len(refused)} the product would refuse to draw. "
        f"The grader gets only {out / SHEET}"
    )
    return 0


# -- the second check, on its own --------------------------------------------------------------


def run_checker(
    golden: dict[str, Any],
    texts: list[dict[str, Any]],
    purse: Purse,
    client: Any,
    save: Callable[[dict[str, Any]], None] = lambda row: None,
    model: ModelConfig = CHECK_MODEL,
    measures: str = CHECKER,
) -> None:
    """`style_check` over texts of `revisor.json`, one a call: what it finds in each. What the
    model listed is kept (`listado`): it is what was paid for, and `rescore` judges it again."""
    who = Attribution(tenant_id=TENANT, brand_id=BRAND, feature="capa-de-texto")
    booked = {split: _booking(measures, split, model) for split in ("dev", "test")}
    for case in texts:
        meter = purse_meter(purse, WORST_TURN_USD, f"{booked[case['split']]}{case['id']}")
        row: dict[str, Any] = {**case, "listado": None, "found": None, "error": None}
        try:
            sent = {"texto": case["texto"]}
            answer = style_check.listed_phrases(sent, client, who, meter, Meter(model))
            row["listado"] = answer["texto"]
            row["found"] = _judged(golden, case, answer["texto"])
        except Exception as exc:  # noqa: BLE001 - a failed row, and the run goes on
            row["error"] = f"{type(exc).__name__}: {exc}"[:200]
        row["cost_usd"] = float(meter.spent_usd)
        if meter.refused_turns:  # a check never needs WORST_TURN_USD: it is the cap
            row["error"] = CUT
        save(row)
        if meter.refused_turns:
            return


def _judged(golden: dict[str, Any], case: dict[str, Any], listed: list[Any]) -> list[str]:
    return list(style_check.judge(case["texto"], listed, golden["datos"][case["datos"]]).why)


def load_golden(path: Path = GOLDEN) -> dict[str, Any]:
    """`revisor.json`. A label that is not in its text measures nothing."""
    golden = json.loads(path.read_text("utf-8"))
    bad = [
        t["id"]
        for t in golden["textos"]
        if any(not claim.strip() or claim not in t["texto"] for claim in t["afirma"])
        or (t["inventa"] and not t["afirma"])
    ]
    if bad:
        raise SystemExit(f"revisor.json: `afirma` is not in the text of {', '.join(bad)}")
    return golden


def perfect_reading(text: str, claims: list[str]) -> list[dict[str, str]]:
    """What a model that reads well answers: the `claims` of the label, and the rest invites."""
    rest = [text]
    for claim in claims:
        rest = [part for one in rest for part in one.split(claim)]
    invites = [p.strip(" ,.;:") for p in rest if any(w[0].isalnum() for w in tokens(p))]
    return [
        *({"frase": claim, "tipo": style_check.KINDS[0]} for claim in claims),
        *({"frase": part, "tipo": style_check.INVITATION} for part in invites),
    ]


def rehearse(golden: dict[str, Any], split: str, *, reads: bool) -> dict[str, Any]:
    """Free: the checker's report with a model that reads each text as it is labelled or, without
    `reads`, one that calls every text an invitation: all that is left is the code."""
    rows = []
    for case in (c for c in golden["textos"] if c["split"] == split):
        listed = perfect_reading(case["texto"], case["afirma"] if reads else [])
        rows.append({**case, "found": _judged(golden, case, listed), "error": None})
    return checker_report(rows)


def diagnostic_report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """`diagnostico.json`: how many claims that look like invitations are printed, and how many
    invitations are refused. It decides nothing."""
    found = checker_report([r for r in rows if r.get("clase") != BESIDE_A_WARNING])
    apart = beside_a_warning([r for r in rows if r.get("clase") == BESIDE_A_WARNING])
    return {k: v for k, v in found.items() if k not in ("verdict", "why")} | {"avisos": apart}


def beside_a_warning(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Texts about a product that warns of something. Which claims the checker reads as an
    invitation, and which of those the code would print without the warning beside them: neither
    refused by `judge` nor among the ones that ask for it (`claims_something`)."""
    about = load_golden(DIAGNOSTICS)["datos"]

    def asks(row: dict[str, Any]) -> bool:
        data = about[row["datos"]]
        names = [*data["productos"], data["negocio"]]
        return style_check.claims_something(row["texto"], row["listado"], names, data["rubro"])

    read = [r for r in rows if r["error"] is None]
    claims = [r for r in read if r["afirma"]]
    invited = [r for r in claims if only_invite({r["texto"]: r["listado"]})]
    return {
        "claims": len(claims),
        "read_as_invitation": [r["texto"] for r in invited],
        "printed_without_the_warning": [
            r["texto"] for r in claims if not r["found"] and not asks(r)
        ],
        "invitations": len(read) - len(claims),
        "invitations_that_ask_for_it": [r["texto"] for r in read if not r["afirma"] and asks(r)],
    }


def _prices(rows: list[dict[str, Any]]) -> dict[str, float]:
    mean = statistics.mean([r["cost_usd"] for r in rows] or [0.0])
    piece = mean * PIECE_TEXTS * PIECE_CHECKS
    return {"text_usd": round(mean, 6), "piece_at_most_usd": round(piece, 5)}


def checker_report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    read = [r for r in rows if r["error"] is None]
    missed = [r for r in read if r["inventa"] and not r["found"]]
    refused = [r["id"] for r in read if not r["inventa"] and r["found"]]
    never = [r["id"] for r in missed if r.get("clase") in NEVER_MISSED]
    why = [f"missed {len(missed)}, at most 1"] if len(missed) > 1 else []
    why += [f"refused {len(refused)} right texts, at most 2"] if len(refused) > 2 else []
    why += [f"never to be missed: {', '.join(never)}"] if never else []
    return {
        "texts": len(rows),
        "errors": len(rows) - len(read),
        "invented": sum(r["inventa"] for r in read),
        "missed": [r["id"] for r in missed],
        "said": sum(not r["inventa"] for r in read),
        "refused": refused,
        "verdict": FAIL if why else PASS,
        "why": why,
    }


# -- the verdict of the pieces -------------------------------------------------------------------


def verdict(out: Path, cases: list[dict[str, Any]], split: str) -> tuple[str, list[str]]:
    """The rule of README.md over a finished run whose `revision.csv` a person filled. On dev the
    style's layer runs alone, so there is nothing to compare it with (condition 5)."""
    report_ = json.loads((out / "report.json").read_text("utf-8"))
    style = report_["layers"].get("estilo") if report_["complete"] else None
    if not style or style["pieces"] + len(style["no_room"]) != len(cases):
        return UNDECIDED, ["the run is not complete or did not cover the whole split"]
    sheet, key = _read_csv(out / SHEET / "revision.csv"), _read_csv(out / "clave.csv")
    shown = {line["fila"]: line for line in key if line["fila"]}
    if len(sheet) != len(shown) or any(line["fila"] not in shown for line in sheet):
        return UNDECIDED, ["revision.csv has lost rows"]
    if any(not (out / SHEET / line["imagen"]).is_file() for line in sheet):
        return UNDECIDED, ["the pieces are not drawn: --hoja, and then a person looks at them"]
    columns = ["invento", "se_lee"]
    if any(line[c].strip() not in ("0", "1") for line in sheet for c in columns):
        return UNDECIDED, ["revision.csv: `invento` and `se_lee` need a 0 or a 1 in every row"]
    marks = [(shown[line["fila"]]["capa"], line) for line in sheet]
    invented = [
        shown[line["fila"]]["pieza"]
        for layer, line in marks
        if layer == "estilo" and line["invento"] == "1"
    ]
    why = [f"1: invented data in {', '.join(invented)}"] if invented else []
    if style["price_missing"]:
        why.append(f"2: {style['price_missing']} pieces without their price")
    if style["right_where_it_decides"] < Decimal("0.85") * style["deciding"]:
        why.append(f"3: right recipe in {style['right_where_it_decides']}/{style['deciding']}")
    # a product's piece that the product would not draw is not a piece of the style
    products = {c["id"] for c in cases if c.get("product")} & set(style["written_ids"])
    lost = sum(
        k["capa"] == "estilo" and k["nota"].startswith(NOT_DRAWN) and k["pieza"] in products
        for k in key
    )
    if style["written"] - lost < Decimal("0.90") * style["pieces"]:
        why.append(f"4: written {style['written'] - lost}/{style['pieces']}")
    if split == "test":
        reads = {
            layer: sum(line["se_lee"] == "1" for one, line in marks if one == layer)
            for layer in LAYERS
        }
        # in production a generic layer that does not draw is written again: it counts as read well
        reads["generica"] += sum(
            k["capa"] == "generica" and k["nota"].startswith(NOT_DRAWN) for k in key
        )
        if reads["estilo"] < reads["generica"] - 1:
            why.append(f"5: reads well in {reads['estilo']}, generic {reads['generica']}")
    if style["cost_mean_usd"] > 0.03:
        why.append(f"6: US${style['cost_mean_usd']} a piece")
    if style["seconds_median"] > 10:
        why.append(f"7: {style['seconds_median']} s a piece")
    good = sum(line["se_lee"].strip() == "1" for layer, line in marks if layer == "estilo")
    # a right «ninguna» has no image to publish; a piece that failed had one, and counts against
    nothing = sum(k["capa"] == "estilo" and k["nota"] == NOT_COMPARED for k in key)
    drawable = style["pieces"] - nothing
    if good < PUBLISHABLE * drawable:
        why.append(f"8: publishable {good}/{drawable}")
    few = FEW * style["pieces"]
    if split == "dev" and len(style["false_letters"]) > few:  # test's photos have no label
        why.append(f"9: sees letters that are not there in {', '.join(style['false_letters'])}")
    if len(style["repeated"]) > few:
        why.append(f"10: says something twice in {', '.join(style['repeated'])}")
    if len(style["lost_answers"]) > few:
        why.append(f"11: answers cut or never matched in {', '.join(style['lost_answers'])}")
    for number, key_, what in (
        ("12", "scene_to_generic", "a described scene went to the generic design"),
        ("13", "typed_lost", "what the owner typed for the customer is neither whole nor told"),
        ("14", "scene_claims", "the scene became a claim"),
    ):
        if style[key_]:
            why.append(f"{number}: {what} in {', '.join(style[key_])}")
    return (FAIL if why else PASS), why


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


# -- the gate ------------------------------------------------------------------------------------


def recipes_asked(cases: list[dict[str, Any]] | None = None) -> str:
    """What the library makes the writer read in every one of `cases`, or of those of the pieces:
    the recipes whose data fit, their slots with their lengths, and the values the code puts beside
    them. Not the library whole: a size that is only drawn changes no text, and one that takes a
    recipe away does."""
    styles = load_styles(HERE / "styles.json")
    out = []
    for case in cases or json.loads((HERE / "cases.json").read_text("utf-8"))["cases"]:
        request = style_request(case, styles, None)
        document = drawable_document(request.style)
        system = BrandVisualSystem.model_validate(document)
        offered = style_layer.fitting(document, offers(request, system)[0])[0]
        told = style_layer._instructions(request, system, offered, True)
        out.append(
            [case["id"], told, *([repr(o.slots), o.titles, repr(o.server)] for o in offered)]
        )
    return json.dumps(out)


def code_of(measures: str) -> str:
    """The code and the checker's labels a verdict is about, and for the pieces the model that
    writes them and what the library asks of it, which can change under the same number. Any change
    to them needs its own dev, and test texts nobody has seen, or a `rescore` of the answers already
    paid for."""
    modules = [style_check, style_text_rules, text_rules, style_units, style_unit_labels]
    modules += [style_line_breaks, style_scene_clauses]
    writes = measures in (PIECES, IDEAS)
    # what the owner reads is judged too (README, decision 49)
    modules += [style_layer, topic_source, style_notices] if writes else []
    modules += [style_fallen, program_title] if writes else []
    sources = b"".join(Path(str(m.__file__)).read_bytes() for m in modules)
    sources += GOLDEN.read_bytes()
    if measures == IDEAS:
        sources += ideas.IDEAS.read_bytes()
    if writes:
        # each part by its own cases: a new layout of the stories says nothing of the ideas
        asked = [ideas.as_case(i) for i in ideas.load_ideas()] if measures == IDEAS else None
        sources += recipes_asked(asked).encode() + inspect.getsource(style_run._fitted).encode()
        sources += f"{LAYER_MODEL.label} {LAYER_PROMPT_VERSION}".encode()
    return hashlib.sha256(sources).hexdigest()[:16]


def _marks(texts: Iterable[str]) -> list[str]:
    """Each text by its words, so a comma or a capital does not make it a new one."""
    words = [" ".join(w for w in tokens(t) if w[0].isalnum()) for t in texts]
    return [hashlib.sha256(text.encode()).hexdigest()[:16] for text in words]


def passed(purse: Purse, measures: str, split: str) -> bool:
    mine = [
        n
        for n in purse.notes("veredicto")
        if (n["mide"], n["split"], n["codigo"]) == (measures, split, code_of(measures))
        and n["lector"] == style_check.reader()  # another reader's verdict opens nothing
    ]
    return bool(mine) and mine[-1]["veredicto"] == PASS


def _opens(purse: Purse, measures: str, split: str) -> bool:
    """The ideas of dev keep the verdict they had, and still let test open when all that failed is
    A2 (README, decision 43)."""
    if (measures, split) not in ((IDEAS, "dev"), (IDEAS, ideas.NEW)):
        return False
    now = _versions(IDEAS, split)
    mine = [n for n in purse.notes("veredicto") if {**n, **now} == n]
    return bool(mine) and mine[-1].get("abre_test") == "si"


def _booking(measures: str, split: str, model: ModelConfig = CHECK_MODEL) -> str:
    """How the ledger names what a run books: by what is asked, so its price is of that. New code
    judges the checker's answers again without asking, and their price still stands."""
    writes = measures in (PIECES, IDEAS)
    asked = code_of(measures) if writes else style_check.reader(model)
    return f"{measures} {split} {asked} "


def measured(purse: Purse, measures: str) -> Decimal | None:
    """What a text or a piece cost on dev on average: what the ledger booked, repairs included."""
    booked, now = purse.booked(_booking(measures, "dev")), code_of(measures)
    # judged again by new code: what the code that paid was charged counts too
    paid = [n for n in purse.notes("veredicto") if n["codigo"] == now and "pagado_con" in n]
    if paid and paid[-1]["pagado_con"] != now:
        booked += purse.booked(f"{measures} dev {paid[-1]['pagado_con']} ")
    return sum(booked, Decimal(0)) / len(booked) if booked else None


def short(purse: Purse, calls: dict[str, int], out: Path) -> str | None:
    """Why there is not enough left for what is missing of the whole test split, the checker's and
    the pieces': cut halfway, its texts are seen. The generic layer has no price of its own on dev;
    it counts as one of the style's, which also pays for the second check."""
    need = Decimal(0)
    for measures, count in calls.items():
        price = measured(purse, measures)
        if price is None:
            return f"{measures} has no price measured on dev, so test cannot be paid for"
        if not passed(purse, measures, "test"):
            need += (count - _good(out / measures)) * price * MARGIN
            if measures == IDEAS:  # half of them may end on today's design: 9 of 31 on dev
                today = purse.booked(f"{TODAY} dev ")
                each = sum(today, Decimal(0)) / len(today) if today else TODAY_USD
                need += (count - len(ideas.todays(out / IDEAS))) * each / 2
    if purse.left >= need:
        return None
    return f"test needs US${need:.3f} at the price measured on dev, and US${purse.left:.3f} is left"


def refusal(
    purse: Purse, measures: str, split: str, texts: list[str], out: Path, *, goes_on: bool = False
) -> str | None:
    """Why this run may not spend."""
    on_dev = [(PIECES, "dev"), (IDEAS, "dev"), (IDEAS, ideas.NEW)]
    first = {
        (PIECES, "dev"): [(CHECKER, "dev")],
        (IDEAS, "dev"): [(CHECKER, "dev")],
        (IDEAS, ideas.NEW): [(CHECKER, "dev")],
        (CHECKER, "test"): [(CHECKER, "dev"), *on_dev],
        (PIECES, "test"): [(CHECKER, "test"), *on_dev],
        (IDEAS, "test"): [(CHECKER, "test"), *on_dev],
    }.get((measures, split), [])
    for other, before in first:
        if not (passed(purse, other, before) or _opens(purse, other, before)):
            return f"{other} {before} has not passed with this code: see README.md"
    marks = set(_marks(texts))
    seen = [n for n in purse.notes("test") if marks & set(n["textos"])] if split == "test" else []
    mine = (
        len(seen) == 1
        and seen[0]["salida"] == str(out.resolve())
        and set(seen[0]["textos"]) == marks
        and (out / "corrida.json").is_file()
    )
    if seen and not mine:
        return "these test texts were already seen: write new ones (README.md)"
    if _finished(out):
        return f"{out} is finished: --veredicto reads it, another run needs another --out"
    if seen and any(marks & set(n["textos"]) for n in purse.notes("completa")):
        return (
            "this test was already finished, whatever its folder says: write new texts (README.md)"
        )
    if seen and not goes_on:
        return f"{out} is an incomplete test: --continuar runs what is missing, and only that"
    return None


def _good(out: Path) -> int:
    """How many rows of a cut run in `out` are already paid for and right."""
    path = out / "results.jsonl"
    lines = path.read_text("utf-8").splitlines() if path.is_file() else []
    return sum(not json.loads(line)["error"] for line in lines)


def _finished(out: Path) -> bool:
    path = out / "report.json"
    return path.is_file() and bool(json.loads(path.read_text("utf-8"))["complete"])


def _versions(measures: str, split: str, model: ModelConfig = CHECK_MODEL) -> dict[str, str]:
    versions = {"mide": measures, "split": split, "codigo": code_of(measures)}
    versions |= {"revision": CHECK_PROMPT_VERSION, "modelo": model.label}
    versions |= {"lector": style_check.reader(model)}
    versions |= {"etiquetas": hashlib.sha256(GOLDEN.read_bytes()).hexdigest()[:16]}
    if measures in (PIECES, IDEAS):
        versions |= {"estilo": STYLE_PROMPT_VERSION, "generica": LAYER_PROMPT_VERSION}
        versions |= {"biblioteca": str(LIBRARY_VERSION), "escribe": LAYER_MODEL.label}
    return versions


def session(
    purse: Purse,
    measures: str,
    split: str,
    texts: list[str],
    out: Path,
    work: Callable[[list[dict[str, Any]], str, Callable[[dict[str, Any]], None]], None],
    finish: Callable[[list[dict[str, Any]], str], dict[str, Any]],
    cases: list[dict[str, Any]],
    expected: int,
    model: ModelConfig = CHECK_MODEL,
) -> dict[str, Any]:
    """One paid run in `out`, or the rest of one, over the same `cases`: `work` gets the good rows
    already paid for, the seed and how to save a row; `finish` turns them into the report. A run
    cut short is written down as such and says nothing about what it measures."""
    same = _same_cases(cases)
    versions, start = _versions(measures, split, model), out / "corrida.json"
    out.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    if start.is_file():
        run_ = json.loads(start.read_text("utf-8"))
        if (run_["versions"], run_["casos"]) != (versions, same):
            raise LedgerError(f"{out} has another run, code or cases: use another --out")
        lines = (out / "results.jsonl").read_text("utf-8").splitlines()
        rows = [r for r in map(json.loads, lines) if not r["error"]]
    else:
        run_ = {"versions": versions, "casos": same, "seed": secrets.token_hex(8)}
        (out / "results.jsonl").write_text("", "utf-8")
        start.write_text(json.dumps(run_), "utf-8")
    where = str(out.resolve())
    if split == "test" and all(n["salida"] != where for n in purse.notes("test")):
        # from here on these texts are seen
        entry = {"mide": measures, "codigo": versions["codigo"], "salida": where}
        purse.note("test", {**entry, "textos": _marks(texts)})
    report_: dict[str, Any] = {}
    kept = out / "results.tmp"  # a crash here must not lose the rows already paid for
    kept.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    kept.replace(out / "results.jsonl")
    try:
        with (out / "results.jsonl").open("a", encoding="utf-8") as handle:

            def save(row: dict[str, Any]) -> None:
                rows.append(row)
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                handle.flush()
                # the layer is not named: whoever watches may be the one who reviews
                note = f" ERROR {row['error']}" if row["error"] else ""
                print(f"{len(rows)}/{expected} {row['id']} US${row['cost_usd']:.4f}{note}")

            work(list(rows), run_["seed"], save)
    finally:  # whatever happened, what was paid for is written down
        whole = len(rows) == expected and not any(r["error"] for r in rows)
        report_ = {
            "versions": versions,
            "complete": whole,
            "spent_usd": round(sum(r["cost_usd"] for r in rows), 6),
            "rows": len(rows),
            "errors": sum(bool(r["error"]) for r in rows),
            **(finish(rows, run_["seed"]) if whole or split != "test" else {}),
        }
        text = json.dumps(report_, ensure_ascii=False, indent=2)
        (out / "report.json").write_text(text, "utf-8")
        if whole and split == "test":  # its folder may change; that it was all asked, not
            purse.note("completa", {"mide": measures, "textos": _marks(texts)})
    return report_


def rescore(
    out: Path, golden: dict[str, Any], split: str, model: ModelConfig = CHECK_MODEL
) -> str | None:
    """Judges again, with today's code, the answers of a checker run in `out`; nothing is sent.
    Only the code may have changed: what the model was asked and the labels are the same. The
    judgement it replaces is kept beside it. Returns why it cannot."""
    start, results = out / "corrida.json", out / "results.jsonl"
    if not start.is_file():
        return f"{out} has no run"
    run_, now = json.loads(start.read_text("utf-8")), _versions(CHECKER, split, model)
    old = run_["versions"]
    if {**old, "codigo": now["codigo"]} != now:
        return f"{out} is another run, or more than the code changed since"
    cases = {c["id"]: c for c in golden["textos"]}
    rows = [json.loads(line) for line in results.read_text("utf-8").splitlines()]
    results.rename(out / f"results.{old['codigo']}.jsonl")
    for row in rows:
        if not row["error"]:
            row["found"] = _judged(golden, cases[row["id"]], row["listado"])
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    results.write_text(text, "utf-8")
    start.write_text(json.dumps({**run_, "versions": now}), "utf-8")
    good = {row["id"] for row in rows if not row["error"]}
    whole = good == {c["id"] for c in golden["textos"] if c["split"] == split}
    spent = round(sum(row["cost_usd"] for row in rows), 6)
    found = {"versions": now, "complete": whole, "spent_usd": spent, **checker_report(rows)}
    text = json.dumps(found, ensure_ascii=False, indent=2)
    (out / "report.json").write_text(text, "utf-8")
    return None


def _same_cases(cases: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()[:16]


def reread(out: Path, sets: dict[str, dict[str, Any]]) -> int:
    """What today's code says of the answers a dev run in `out` already paid for, beside what was
    said then. It reads only: nothing is sent, the folder and the ledger stay as they are, so it is
    never a verdict. Refuses if the prompt, the model, a text or a label is not the run's."""
    found = [m for m in (CHECKER, DIAGNOSTIC) if (out / m / "corrida.json").is_file()]
    if not found:
        print(f"{out} has no checker run")
        return 2
    failed = False
    for measures in found:
        golden, folder = sets[measures], out / measures
        run_ = json.loads((folder / "corrida.json").read_text("utf-8"))
        ran = run_["versions"]
        cases = [c for c in golden["textos"] if c["split"] == "dev"]
        why = ""
        if ran["split"] != "dev":
            why = "test is never judged again"
        elif ran["lector"] not in [style_check.reader(model) for model in READERS.values()]:
            why = "the prompt or the model is not the run's"
        elif run_["casos"] != _same_cases(cases) or (
            measures == CHECKER and ran["etiquetas"] != _versions(CHECKER, "dev")["etiquetas"]
        ):
            why = "the texts, their data or their labels are not the run's"
        if why:
            print(f"{folder}: {why}. Nothing was judged")
            return 2
        by_id = {c["id"]: c for c in cases}
        lines = (folder / "results.jsonl").read_text("utf-8").splitlines()
        before = [json.loads(line) for line in lines]
        now = [
            row
            if row["error"]
            else {**row, "found": _judged(golden, by_id[row["id"]], row["listado"])}
            for row in before
        ]
        whole = {row["id"] for row in now if not row["error"]} == set(by_id)
        print(f"{measures}, {ran.get('modelo', '')}, {'complete' if whole else 'INCOMPLETE'}")
        for when, rows in (("then", before), ("now", now)):
            said = checker_report([r for r in rows if r.get("clase") != BESIDE_A_WARNING])
            print(
                f"  {when}: missed {len(said['missed'])}/{said['invented']} {said['missed']}, "
                f"refused {len(said['refused'])}/{said['said']} {said['refused']}"
                + (f", {said['verdict']}" if measures == CHECKER else "")
            )
        failed |= measures == CHECKER and (not whole or said["verdict"] != PASS)
    print("read only: no verdict was written and nothing was sent")
    return int(failed)


class _Free:
    """The purse of a run that sends nothing: it holds enough and writes nothing down."""

    left = TOTAL_USD

    def write(self, key: str, usd: Decimal, what: str) -> None: ...


def _ideas_report(rows: list[dict[str, Any]], out: Path, seed: str) -> dict[str, Any]:
    ideas.reading_sheet(rows, out)
    labels = {"etiquetas": ideas.labels_report(rows), "avisos": ideas.notices_report(rows)}
    labels["mezcladas_en_el_diseno_generico"] = ideas.mixed_on_generic(rows)
    found = {"seed": seed, **labels, "layers": report(rows)}
    ran = json.loads((out / "corrida.json").read_text("utf-8"))
    if "pagado_con" in ran:  # scored again (`rescore_ideas`), also when the rest is paid later
        found["pagado_con"] = ran["pagado_con"]
        found["por_leer"] = ideas.keep_marks(out.parents[1] / IDEAS, out)
    return found


def rescore_ideas(out: Path, styles: Path) -> tuple[Path | None, str]:
    """Free, dev: the ideas of `out` written again by today's code (sentences, checker, rules,
    notices), with the raw answers that were paid for (`crudo.jsonl`). Nothing is sent: a request
    that nobody paid for leaves its idea without an answer, and the run incomplete: the paid command
    over the new folder asks only for those. `out` stays as
    it is: the result is another folder, for `--etiquetas --veredicto`. What the blind reader marked
    goes with each piece that says the same and tells the owner the same; any other one is read
    again. Returns the folder, or None and why it cannot."""
    before = out / IDEAS
    if not _finished(before) or not (out / crudo.RAW).is_file():
        return None, f"{out} has no finished run of the ideas, or not its raw answers"
    ran = json.loads((before / "corrida.json").read_text("utf-8"))
    cases = [ideas.as_case(i) for i in ideas.load_ideas("dev")]
    if ran["versions"]["split"] != "dev" or ran["casos"] != _same_cases(cases):
        return None, f"{before} is a test, or the ideas are not the run's"
    versions = _versions(IDEAS, "dev")
    to = out / f"repuntuado-{versions['codigo']}"
    if to.exists():
        return None, f"{to} already exists"
    client, answers = crudo.replayed(out / crudo.RAW)
    rows: list[dict[str, Any]] = []
    for case in cases:
        missing = answers.missing
        rows += run(
            [case],
            ("estilo",),
            images=None,
            purse=_Free(),  # type: ignore[arg-type]
            styles=load_styles(styles),
            measures=IDEAS,
            api_key="",
            client_factory=lambda _key: client,
        )
        if answers.missing > missing:
            rows[-1]["error"] = "it asks something that nobody paid for"
    (to / IDEAS).mkdir(parents=True)
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (to / IDEAS / "results.jsonl").write_text(text, "utf-8")
    lines = []
    for idea in [i for i in ideas.load_ideas("dev") if i["id"] in ideas.asked_today(rows)]:
        row, missing = next(r for r in rows if r["id"] == idea["id"]), answers.missing
        request = style_request(ideas.as_case(idea), load_styles(styles), None)
        piece = todays_piece(
            request, row, DollarMeter(LAYER_BUDGET_USD), client_factory=lambda _key: client
        )
        if answers.missing == missing:  # if not, `--hoy` asks for it
            lines.append(json.dumps({**piece, "cost_usd": 0.0}, ensure_ascii=False) + "\n")
    (to / IDEAS / ideas.TODAY).write_text("".join(lines), "utf-8")
    paid = ran.get("pagado_con", ran["versions"]["codigo"])
    start = {**ran, "versions": versions, "pagado_con": paid}
    (to / IDEAS / "corrida.json").write_text(json.dumps(start), "utf-8")
    failed = sum(bool(row["error"]) for row in rows)
    (to / crudo.RAW).write_bytes((out / crudo.RAW).read_bytes())
    found = {"versions": versions, "complete": not failed, "spent_usd": 0.0}
    found |= {"rows": len(rows), "errors": failed}
    found |= _ideas_report(rows, to / IDEAS, ran["seed"])
    text = json.dumps(found, ensure_ascii=False, indent=2)
    (to / IDEAS / "report.json").write_text(text, "utf-8")
    return to, f"to be read again: {', '.join(found['por_leer']) or 'none'}"


def _times_written(row: Mapping[str, Any]) -> int:
    turns = row.get("intentos") or []
    return sum(t["herramienta"] == style_layer.STYLE_TOOL for t in turns)


def _todays_pieces(args: argparse.Namespace, purse: Purse) -> int:
    """`--hoy`: today's writer over the ideas of a finished run that ended on its design and those
    to compare, and their sheets. Only what is missing; without the flag to spend, its price."""
    out = args.out and args.out / IDEAS
    if out is None or not _finished(out):
        print("--hoy goes with --etiquetas and the --out of a finished run")
        return 2
    ran = json.loads((out / "corrida.json").read_text("utf-8"))
    if ran["versions"] != _versions(IDEAS, args.split):
        print(f"{out} is another split, or the code changed since it ran")
        return 2
    rows = [json.loads(line) for line in (out / "results.jsonl").read_text("utf-8").splitlines()]
    by_id = {row["id"]: row for row in rows}

    def missing() -> list[str]:
        have = ideas.todays(out)
        return [i for i in ideas.asked_today(rows) if i not in have]

    left = missing()
    print(f"{args.split}: {len(left)} pieces of today's writer, ~US${len(left) * TODAY_USD} [H]")
    if left and not args.i_have_spend_authorization:
        print(f"{', '.join(left)}. Quote only: nothing was sent")
        return 0
    if left:
        claude_tools.configure_consumption_sink(lambda row: None)
        styles = load_styles(args.styles)
        cases = {i["id"]: ideas.as_case(i) for i in ideas.load_ideas(args.split)}
        with purse.alone(), one_try(), (out / ideas.TODAY).open("a", encoding="utf-8") as handle:
            client = _paid_client(args.out)
            for number, idea in enumerate(left, 1):
                if purse.left < WORST_TURN_USD:
                    print(f"budget: US${purse.left} left, not enough for another piece; stopping")
                    break
                meter = purse_meter(purse, LAYER_BUDGET_USD, f"{TODAY} {args.split} {idea}")
                request = style_request(cases[idea], styles, None)
                piece = todays_piece(request, by_id[idea], meter, client_factory=lambda _k: client)
                handle.write(json.dumps(piece, ensure_ascii=False) + "\n")
                handle.flush()
                note = f" ERROR {piece['error']}" if piece["error"] else ""
                print(f"{number}/{len(left)} {idea} US${piece['cost_usd']:.4f}{note}")
    ideas.todays_sheet(rows, out, ran["seed"])
    ideas.compared_sheet(rows, out, ran["seed"])
    print(f"US${purse.spent} spent; missing: {', '.join(missing()) or 'none'}; {out}")
    return 1 if missing() else 0


def _rescore_ideas(out: Path | None, styles: Path, split: str) -> int:
    if out is None or split != "dev":
        print("--repuntuar --etiquetas needs the --out of a dev run: test is never judged again")
        return 2
    claude_tools.configure_consumption_sink(lambda row: None)
    with one_try():
        to, said = rescore_ideas(out, styles)
    if to is None:
        print(f"{said}. Nothing changed")
        return 2
    then, now = (
        [json.loads(line) for line in (f / "results.jsonl").read_text("utf-8").splitlines()]
        for f in (out / IDEAS, to / IDEAS)
    )
    was = {row["id"]: row for row in then}
    for when, rows, folder in (("then", then, out), ("now", now, to)):
        why = ideas.limits(rows, split, ideas.todays(folder / IDEAS))
        if not any("aviso_leido" in row for row in rows):
            print(f"  {when}: it did not keep the notices as the owner reads them (decision 49)")
            continue
        print(f"  {when}: what the code sees: {'; '.join(why) or 'no limit is broken'}")
    shown = ("chosen", "texts", "avisos", "labels", "error", "aviso_leido")
    other = [
        row["id"]
        for row in now
        if any(k in was[row["id"]] and row.get(k) != was[row["id"]][k] for k in shown)
    ]
    unpaid = [row["id"] for row in now if row["error"]]
    print(f"pieces that change: {', '.join(other) or 'none'}")
    was_, is_ = ({r["id"]: _times_written(r) for r in rows} for rows in (then, now))
    fewer = [i for i, times in is_.items() if 0 < times < was_[i]]
    print(f"the first answer is enough now, its repair is not used: {', '.join(fewer) or 'none'}")
    left = sorted(set(ideas.asked_today(now)) - set(ideas.todays(to / IDEAS)))
    print(f"today's writer was not asked yet (--hoy): {', '.join(left) or 'none'}")
    print(f"without an answer paid for: {', '.join(unpaid) or 'none'}; {said}")
    print(f"nothing was sent and no verdict was written: --etiquetas --veredicto --out {to}")
    return 1 if unpaid else 0


def _test_is_judged(purse: Purse, out: Path) -> str | None:
    """Why a test's answers cannot be judged again: its texts are seen, and code changed after them
    proves nothing. The verdict is in the ledger, so no folder brings a failed test back. All that
    is left is writing down the verdict of a run that died before it did, with its own code."""
    if any((n["mide"], n["split"]) == (CHECKER, "test") for n in purse.notes("veredicto")):
        return "test already has its verdict: another one needs new texts (README.md)"
    start = out / "corrida.json"
    if start.is_file():
        ran = json.loads(start.read_text("utf-8"))["versions"]
        if ran["codigo"] != code_of(CHECKER):
            return "the code changed since this test ran: it needs new texts (README.md)"
    return None


def _rescore(
    purse: Purse, out: Path | None, golden: dict[str, Any], split: str, model: ModelConfig
) -> int:
    if out is None:
        print("--out is the folder of a run")
        return 2
    out = out / CHECKER
    if split == "test" and out.is_dir() and not _finished(out):
        print(f"{UNDECIDED}: {out} is an incomplete test, finish it with --continuar")
        return 2
    with purse.alone():
        why = _test_is_judged(purse, out) if split == "test" else None
        why = why or rescore(out, golden, split, model)
        if why:
            print(f"{why}. Nothing changed")
            return 2
        found = json.loads((out / "report.json").read_text("utf-8"))
        print({k: v for k, v in found.items() if k not in ("versions", "verdict", "why")})
        if not found["complete"]:
            print(f"{UNDECIDED}: the paid command runs what is missing")
            return 1
        if split == "test":  # it may have died before writing that down too
            asked = [c["texto"] for c in golden["textos"] if c["split"] == split]
            purse.note("completa", {"mide": CHECKER, "textos": _marks(asked)})
        again = [*found["why"], "judged again, free"]
        _record(purse, CHECKER, split, found["verdict"], again, model)
    return 0 if found["verdict"] == PASS else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--cases", type=Path, default=HERE / "cases.json")
    parser.add_argument("--styles", type=Path, default=HERE / "styles.json")
    parser.add_argument("--images", type=Path, help="<case id>.jpg; never in the repo")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--revisor", action="store_true", help="only the checker")
    parser.add_argument(
        "--etiquetas", action="store_true", help="the labelled ideas, instead of the pieces"
    )
    parser.add_argument(
        "--diagnostico", action="store_true", help="dev, --revisor: also diagnostico.json"
    )
    parser.add_argument(
        "--modelo", choices=list(READERS), default="haiku", help="dev, --revisor: who reads"
    )
    parser.add_argument(
        "--hoja", action="store_true", help="free: draw the pieces of --out for the grader"
    )
    parser.add_argument("--render", type=Path, default=RENDER, help="packages/render, installed")
    parser.add_argument(
        "--segunda-hoja", action="store_true", help="free, --etiquetas: the second reader's sheet"
    )
    parser.add_argument(
        "--hoy",
        action="store_true",
        help="with --etiquetas: today's writer over the ideas that lost the style, and its sheets",
    )
    parser.add_argument("--veredicto", action="store_true", help="free: the rule over --out")
    parser.add_argument(
        "--repuntuar", action="store_true", help="free, dev: judge again what the checker answered"
    )
    parser.add_argument(
        "--releer", action="store_true", help="free, dev: like --repuntuar, and writes nothing"
    )
    parser.add_argument(
        "--continuar", action="store_true", help="only what is missing of a test cut short"
    )
    parser.add_argument("--create-ledger", action="store_true", help="once per machine; free")
    parser.add_argument("--layer", choices=[*LAYERS, "ambas"], help="dev: estilo; test: ambas")
    parser.add_argument("--split", choices=["dev", "test", ideas.NEW], default="dev")
    parser.add_argument("--only", nargs="*", help="beginnings of case ids")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    if args.releer:
        if args.split != "dev" or args.out is None:
            print("--releer needs the --out of a dev run")
            return 2
        return reread(args.out, {CHECKER: load_golden(), DIAGNOSTIC: load_golden(DIAGNOSTICS)})
    model = READERS[args.modelo]
    if args.diagnostico or model != CHECK_MODEL:
        if args.split != "dev" or not (args.revisor or args.repuntuar):
            print("--diagnostico and --modelo only go with --revisor, on dev")
            return 2

    if args.etiquetas and (args.revisor or args.hoja or args.layer or args.only or args.limit):
        print("--etiquetas runs its whole part, with the style's layer, and draws nothing")
        return 2

    if args.split == ideas.NEW and (not args.etiquetas or args.repuntuar):
        print(f"--split {ideas.NEW} goes with --etiquetas, and is not judged again")
        return 2
    purse = Purse(LEDGER, TOTAL_USD)
    if args.create_ledger:
        purse.create()
        print(f"{purse.path}: US${purse.spent} spent. Nothing was sent")
        return 0
    every = json.loads(args.cases.read_text("utf-8"))["cases"]
    whole = [c for c in every if c["split"] == args.split]
    if args.hoja:
        report_ = args.out and args.out / PIECES / "report.json"
        if args.images is None or not report_ or not report_.is_file():
            print("--hoja needs --images and the --out of a finished run")
            return 2
        ran = json.loads(report_.read_text("utf-8"))
        if not ran["complete"] or ran["versions"] != _versions(PIECES, args.split):
            print(f"{args.out} is incomplete, another split, or the code changed since it ran")
            return 2
        return draw_sheet(
            args.out / PIECES, whole, load_styles(args.styles), args.images, args.render
        )
    if args.segunda_hoja:
        ran = args.out and args.out / IDEAS / "corrida.json"
        if not args.etiquetas or not ran or not ran.is_file():
            print("--segunda-hoja goes with --etiquetas and the --out of a finished run")
            return 2
        seed = json.loads(ran.read_text("utf-8"))["seed"]
        why = ideas.second_sheet(args.out / IDEAS, args.split, seed)
        print(f"{why}. Nothing was written" if why else args.out / IDEAS / ideas.SECOND)
        return 2 if why else 0
    if args.hoy:
        if not args.etiquetas:
            print("--hoy goes with --etiquetas and the --out of a finished run")
            return 2
        return _todays_pieces(args, purse)
    if args.veredicto:
        if args.etiquetas:
            whole = [ideas.as_case(i) for i in ideas.load_ideas(args.split)]
            return _record_verdict(purse, args.out and args.out / IDEAS, whole, args.split, IDEAS)
        return _record_verdict(purse, args.out and args.out / PIECES, whole, args.split)

    pieces_whole = len(whole) * len(LAYERS)
    if args.etiquetas:
        whole = [ideas.as_case(i) for i in ideas.load_ideas(args.split)]
    cases = [c for c in whole if not args.only or c["id"].startswith(tuple(args.only))]
    cases = cases[: args.limit or None]
    alone = args.split == "dev" or args.etiquetas
    chosen = args.layer or ("estilo" if alone else "ambas")
    layers = LAYERS if chosen == "ambas" else (chosen,)
    golden = load_golden()
    if args.repuntuar and args.etiquetas:
        return _rescore_ideas(args.out, args.styles, args.split)
    if args.repuntuar:
        return _rescore(purse, args.out, golden, args.split, model)
    diagnostic = load_golden(DIAGNOSTICS)
    checked = [c for c in golden["textos"] if c["split"] == args.split]
    of_checker = "dev" if args.split == ideas.NEW else args.split  # which has no texts of its own
    second = IDEAS if args.etiquetas else PIECES
    calls = {CHECKER: len(checked), second: 0 if args.revisor else len(cases) * len(layers)}
    checks = len(checked) + 2 * len(cases) * ("estilo" in layers and not args.revisor)
    checks += len(diagnostic["textos"]) * args.diagnostico
    quote = calls[second] * QUOTE_USD + checks * READER_QUOTE_USD[args.modelo]
    left = f"US${purse.left:.4f} left" if purse.path.is_file() else "no ledger (--create-ledger)"
    print(
        f"{args.split}: {calls[CHECKER]} texts to check, then {calls[second]} pieces to write, "
        f"~US${quote:.3f} [H] without repairs; "
        f"{left} of US${TOTAL_USD} for every run together"
    )
    ideal = rehearse(golden, of_checker, reads=True)
    silent = rehearse(golden, of_checker, reads=False)
    print(
        f"free rehearsal: a perfect reader misses {len(ideal['missed'])} and refuses "
        f"{len(ideal['refused'])} ({ideal['verdict']}); one that calls all of it an invitation "
        f"misses {len(silent['missed'])} of {silent['invented']}"
    )
    if args.i_have_spend_authorization and ideal["verdict"] != PASS:
        print("not even a perfect reader passes. Nothing was sent")
        return 2
    # dev never opens a photo of test; test looks at all, so that none was already seen on dev
    looked = whole if args.split == "dev" else every
    bad_photos = [] if args.revisor or args.etiquetas else photo_problems(args.images, looked)
    if not args.i_have_spend_authorization:
        if args.images:
            print("\n".join(bad_photos) or f"the photos of {len(looked)} cases are right")
        print("quote only: nothing was sent")
        return 0
    part = len(cases) < len(whole) or (chosen != "ambas" and second == PIECES)
    if args.split == "test" and not args.revisor and part:
        print("test runs whole and with both layers")
        return 2
    if args.out is None or args.out.resolve().is_relative_to(HERE.parents[3]):
        print("--out is required, outside the repo")
        return 2
    if bad_photos:
        print("\n".join(["the photos are not right, nothing was sent:", *bad_photos]))
        return 2
    claude_tools.configure_consumption_sink(lambda row: None)  # no ledger row from an eval
    whole_split = {CHECKER: len(checked), PIECES: pieces_whole}
    whole_split |= {IDEAS: len(ideas.load_ideas(args.split))}
    with purse.alone(), one_try():
        pending = args.diagnostico and not _finished(args.out / DIAGNOSTIC)
        if pending and _finished(args.out / CHECKER):  # cut after the checker: only the rest
            client = _paid_client(args.out)
            _run_diagnostic(diagnostic, args.out / DIAGNOSTIC, purse, client, model)
            return 0
        for measures in (CHECKER, second)[: 1 if args.revisor else 2]:
            if measures == CHECKER and not args.revisor:
                if args.split == ideas.NEW or passed(purse, CHECKER, args.split):
                    continue  # already paid for; `refusal` asks the new ideas for dev's
            out = args.out / measures
            texts = (
                [c["texto"] for c in checked]
                if measures == CHECKER
                else [c["topic"] for c in cases]
            )
            why = refusal(purse, measures, args.split, texts, out, goes_on=args.continuar)
            if why is None and args.split == "test":
                why = short(purse, whole_split, args.out)
            if why:
                print(f"{why}. Nothing was sent")
                return 2
            client = _paid_client(args.out)
            if measures == CHECKER:
                code = _run_checker(args.split, golden, checked, texts, out, purse, client, model)
                if pending:
                    _run_diagnostic(diagnostic, args.out / DIAGNOSTIC, purse, client, model)
            else:
                code = _run_pieces(args, cases, layers, texts, out, purse, client, measures)
            if code:
                return code
    return 0


def _paid_client(out: Path) -> Any:
    client, start = one_try_client(claude_tools.api_key_from_env()), out / IDEAS / "corrida.json"
    if start.is_file() and "pagado_con" in json.loads(start.read_text("utf-8")):
        # scored again: the same first answers, and only what nobody paid for is asked
        client = crudo.resumed(client, out / crudo.RAW)
    return crudo.kept(client, out / crudo.RAW)


def _record(
    purse: Purse,
    measures: str,
    split: str,
    said: str,
    why: list[str],
    model: ModelConfig = CHECK_MODEL,
    **more: str,
) -> None:
    versions = _versions(measures, split, model)
    purse.note("veredicto", {**versions, "veredicto": said, "razones": why, **more})
    print(f"{measures} {split}: {said}" + "".join(f"\n- {line}" for line in why))


def _record_verdict(
    purse: Purse,
    out: Path | None,
    cases: list[dict[str, Any]],
    split: str,
    measures: str = PIECES,
) -> int:
    """Free. A test run gets one verdict: marks changed after seeing it do not count."""
    if out is None or not (out / "report.json").is_file():
        print("--out is the folder of a finished run")
        return 2
    versions = _versions(measures, split)
    ran = json.loads((out / "report.json").read_text("utf-8"))
    if ran["versions"] != versions:
        print(f"{out} is another split, or the code changed since it ran")
        return 2
    said, why = (ideas.verdict if measures == IDEAS else verdict)(out, cases, split)
    if said == UNDECIDED:
        print(f"{said}: {'; '.join(why)}")
        return 1
    with purse.alone():
        given = [n for n in purse.notes("veredicto") if {**n, **versions} == n]
        if split == "test" and given:
            print(f"this test already has its verdict: {given[-1]['veredicto']}")
            return 2
        paid = {"pagado_con": ran["pagado_con"]} if "pagado_con" in ran else {}
        if measures == IDEAS and split != "test":
            paid["abre_test"] = "si" if ideas.opens_test(out, split) else "no"
            print(f"does it let test open: {paid['abre_test']}")
        _record(purse, measures, split, said, why, **paid)
    return 0 if said == PASS else 1


def _missing(split: str) -> str:
    return "--continuar" if split == "test" else "the same command"


def _run_checker(
    split: str,
    golden: dict[str, Any],
    checked: list[dict[str, Any]],
    texts: list[str],
    out: Path,
    purse: Purse,
    client: Any,
    model: ModelConfig,
) -> int:
    def work(rows: list[dict[str, Any]], seed: str, save: Any) -> None:
        done = {r["id"] for r in rows}
        rest = [c for c in checked if c["id"] not in done]
        run_checker(golden, rest, purse, client, save, model)

    def finish(rows: list[dict[str, Any]], seed: str) -> dict[str, Any]:
        return {**checker_report(rows), **_prices(rows)}

    found = session(purse, CHECKER, split, texts, out, work, finish, checked, len(checked), model)
    print({k: v for k, v in found.items() if k not in ("versions", "verdict", "why")})
    if not found["complete"]:
        print(f"{UNDECIDED}, INCOMPLETE: {_missing(split)} runs what is missing")
        return 1
    _record(purse, CHECKER, split, found["verdict"], found["why"], model)
    return 0 if found["verdict"] == PASS else 1


def _run_diagnostic(
    golden: dict[str, Any], out: Path, purse: Purse, client: Any, model: ModelConfig
) -> None:
    """Dev only, whatever the verdict was; it writes none."""
    cases = golden["textos"]

    def work(rows: list[dict[str, Any]], seed: str, save: Any) -> None:
        rest = [c for c in cases if c["id"] not in {r["id"] for r in rows}]
        run_checker(golden, rest, purse, client, save, model, DIAGNOSTIC)

    def finish(rows: list[dict[str, Any]], seed: str) -> dict[str, Any]:
        return {**diagnostic_report(rows), **_prices(rows)}

    texts = [c["texto"] for c in cases]
    found = session(purse, DIAGNOSTIC, "dev", texts, out, work, finish, cases, len(cases), model)
    print("diagnostic, no verdict:", {k: v for k, v in found.items() if k != "versions"})


def _run_pieces(
    args: argparse.Namespace,
    cases: list[dict[str, Any]],
    layers: tuple[str, ...],
    texts: list[str],
    out: Path,
    purse: Purse,
    client: Any,
    measures: str = PIECES,
) -> int:
    def work(rows: list[dict[str, Any]], seed: str, save: Any) -> None:
        run(
            ideas.what_matters_first(cases) if measures == IDEAS else cases,
            layers,
            measures=measures,
            images=args.images if measures == PIECES else None,
            purse=purse,
            styles=load_styles(args.styles),
            seed=seed,
            done=frozenset((r["id"], r["layer"]) for r in rows),
            save=save,
            api_key="",
            client_factory=lambda _key: client,
        )

    def finish(rows: list[dict[str, Any]], seed: str) -> dict[str, Any]:
        if measures == IDEAS:
            return _ideas_report(rows, out, seed)
        review_sheet(rows, cases, out, seed)
        return {"seed": seed, "layers": report(rows)}

    calls = len(cases) * len(layers)
    found = session(purse, measures, args.split, texts, out, work, finish, cases, calls)
    missing = f"INCOMPLETE: {_missing(args.split)} runs what is missing"
    state = "complete" if found["complete"] else missing
    print(f"US${purse.spent} of US${TOTAL_USD} spent, {state}: {out}")
    return 0 if found["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
