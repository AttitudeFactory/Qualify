"""«Cambiar textos» on an image drawn with the brand's style (ADR 52 §2.7, m-25192166 part 3).
`text_edit` holds the piece, writes the layer and moves the slide as for any other image; this
module only knows what a STYLED one is made of.

- **The piece's own design, never today's.** The style version, its library, the recipe, the
  cutout, the photo and the logo are the ones its layer pins, read by the keys it stored and
  checked byte by byte. Another style in use now, another logo, or `QUALIFY_BRAND_STYLE` off
  change nothing here.
- **The fields are the recipe's written slots** (`read_recipe`), one per line the image draws.
  Price, hours, address, payment methods and phone are the owner's data: they have no field and
  stay as printed.
- **Checked before anything is held or drawn**, cheapest first: a title there must be, lengths and
  the rules of a free text, a product's name left without its end (`cut_name`), the fit in the
  design (`content_problems`), and last the text checker (`style_check`, Haiku, one call that is
  never repeated by itself, for the texts that changed and nobody asked about before:
  `style_checked_texts`). What it cannot prove with the owner's saved data
  goes back to the owner with the phrase quoted; without its answer nothing changes.
- **No image model and no creation.** The owner's words are never rewritten (founder D1).
"""

from __future__ import annotations

import copy
import hashlib
import logging
import re
from bisect import bisect_left
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_creative.brand_system.content_fit import content_problems
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.render_gate import check_render
from qualify_creative.brand_system.slots import (
    RIBBON_PHRASES,
    SEAL_LIMITS,
    RecipeSlots,
    Slot,
    SlotKind,
    read_recipe,
)
from qualify_creative.layer_spec.schema import _forbidden_title, free_text_problems
from qualify_creative.layer_spec.text_rules import price_problem, tokens
from qualify_creative.photo.normalize import to_meta_jpeg
from qualify_creative.render.brand_still import (
    AssetReader,
    BrandStillRequest,
    ComposedBrandStill,
    asset_ids,
    canonical_json,
    compose_brand_still,
    engine_revision,
    owner_notes,
)
from qualify_creative.schemas import BrandKit, ContentBrief
from qualify_shared.objects.gate import ObjectNotFound

from qualify_api.claude_tools import (
    Attribution,
    DollarMeter,
    Meter,
    api_key_from_env,
    default_client,
)
from qualify_api.creative.brand_style import StyleAssetGone, StyleVersion
from qualify_api.creative.image_pipeline import layer_run, style_checked_texts, text_edit
from qualify_api.creative.image_pipeline.base import _image_type
from qualify_api.creative.image_pipeline.compose_run import RenderUnavailable, _kind
from qualify_api.creative.image_pipeline.layer import LayerRequest, SlideInput
from qualify_api.creative.image_pipeline.program_title import PROGRAM_TITLE_PARAM
from qualify_api.creative.image_pipeline.style_check import (
    CHECK_MODEL,
    CHECK_PROMPT_VERSION,
    clean_name,
    cut_name,
    judge,
    listed_phrases,
)
from qualify_api.creative.image_pipeline.style_context import DbStyleContext
from qualify_api.creative.image_pipeline.style_layer import (
    _PRICES,
    NO_FIXED_TEXTS,
    StyleLayerRequest,
    _joined,
    _key,
    _Rules,
    drawable_document,
    still_missing,
    without_fixed_texts,
)
from qualify_api.creative.image_pipeline.style_notices import LEFT_OUT_PARAM
from qualify_api.creative.image_pipeline.style_text_rules import _LINK, _MARKUP, masked
from qualify_api.creative.layer_store import OWNER_EDIT
from qualify_api.creative.media import JPEG, LayerWrite, _MediaFailed, _Saver
from qualify_api.creative.topic_source import topic_words

if TYPE_CHECKING:
    from qualify_api.creative.image_pipeline.text_edit import TextSlot, _Slide
    from qualify_api.creative.media import MediaProducer

logger = logging.getLogger(__name__)

#: What one change may spend on its check [H]: a call costs about US$0.001.
CHECK_BUDGET_USD = Decimal("0.01")
#: The owner waits for the check: one short try, and only they ask for another.
CHECK_SECONDS = 15.0
#: How long the same words wait for that answer: the try, and room for the write.
_ASKING_SECONDS = CHECK_SECONDS + 10

#: What the owner reads (qualify-copy-es).
_NAMES = {
    SlotKind.LABEL: ("Frase corta",),
    SlotKind.HEADLINE: ("Título, línea 1", "Título, línea 2"),
    SlotKind.BODY: ("Texto",),
    SlotKind.SEAL: ("Sello, texto grande", "Sello, texto pequeño"),
    SlotKind.RIBBON: tuple(f"Cinta, frase {n + 1}" for n in range(RIBBON_PHRASES)),
}
_WHOLE_NAMES = {
    SlotKind.LABEL: "Frase corta",
    SlotKind.HEADLINE: "Título",
    SlotKind.BODY: "Texto",
    SlotKind.SEAL: "Sello",
    SlotKind.RIBBON: "Cinta",
}
NOT_CHECKED_TEXT = (
    "No pudimos revisar tu texto ahora. Tu publicación sigue como estaba. "
    "Inténtalo de nuevo en unos minutos."
)
BEING_CHECKED_TEXT = "Ya estamos revisando ese texto. Espera un momento y vuelve a guardar."
#: `style_checked_texts.DailyLimit`. «Aprobar» is off while the form is open: hence «Cancelar».
PUBLICATION_LIMIT_TEXT = (
    "Por hoy ya no podemos revisar más textos de esta publicación. Sigue como estaba: toca "
    "«Cancelar» para usarla así, o cambia el texto mañana."
)
BUSINESS_LIMIT_TEXT = (
    "Por hoy ya no podemos revisar más textos de tu negocio. Esta publicación sigue como estaba: "
    "toca «Cancelar» para usarla así, o cambia el texto mañana."
)
NOT_DRAWN_TEXT = (
    "No pudimos dibujar la imagen con ese texto. Tu publicación sigue como estaba. "
    "Prueba con otro texto."
)
MARKUP_TEXT = "no uses símbolos como * o |, enlaces ni cuentas con @."
NEEDS_TITLE_TEXT = "Título: este diseño lo necesita. Escribe al menos una palabra."
SEAL_ALONE_TEXT = "Sello: escribe también el texto grande, o deja los dos vacíos."
NO_EXCLAMATIONS_TEXT = "El estilo de tu marca no usa «¡…!». Quita esos signos."
ONE_EXCLAMATION_TEXT = "Usa «¡…!» una sola vez en la imagen."
_TOO_LONG = (
    "no cabe en la imagen. Unas letras ocupan más que otras, así que puede pasar aunque el "
    "contador lo permita. Usa menos letras."
)
_FILE_NAMES = {
    "photo": "la foto",
    "cutout": "la foto de tu producto",
    "logo": "el logo",
    "style": "una de las fotos del diseño",
}


def _gone_text(role: str) -> str:
    what = _FILE_NAMES.get(role, "la foto")
    return (
        f"Ya no tenemos {what} con que hicimos esta imagen, así que no podemos cambiar su "
        "texto. Crea una publicación nueva."
    )


# -- the piece's design --------------------------------------------------------------------


@dataclass(frozen=True)
class Design:
    """The style version the piece pins, ready to draw, and the slots of its recipe."""

    version: StyleVersion
    document: Mapping[str, Any]
    system: BrandVisualSystem
    slots: RecipeSlots

    @property
    def recipe(self) -> str:
        return self.slots.recipe


def _context(producer: Any) -> Any:
    return getattr(producer, "_style_context", None) or DbStyleContext()


def read_design(producer: Any, tenant_id: UUID, slide: _Slide) -> Design:
    assert slide.style_version_id is not None
    version = _context(producer).version(tenant_id, slide.brand_id, slide.style_version_id)
    document, recipe = drawable_document(version), str(slide.spec["layout_id"])
    if slide.spec.get(NO_FIXED_TEXTS):
        document = without_fixed_texts(document, recipe)
    system = BrandVisualSystem.model_validate(document)
    return Design(version, document, system, read_recipe(system, recipe))


def _at(content: Mapping[str, Any], path: str) -> Any:
    node: Any = content
    for name in path.split("."):
        node = node.get(name) if isinstance(node, Mapping) else None
    return node


def _parts(slot: Slot, value: Any) -> tuple[str, ...]:
    """A slot's value as the lines the owner reads, one per field."""
    if slot.kind is SlotKind.HEADLINE:
        first, _, second = str(value or "").partition("|")
        found = [first, second]
    elif slot.kind is SlotKind.SEAL:
        seal = value if isinstance(value, Mapping) else {"big": value}
        found = [seal.get("big"), seal.get("small")]
    elif slot.kind is SlotKind.RIBBON:
        phrases = list(value) if isinstance(value, list | tuple) else []
        found = phrases + [""] * (RIBBON_PHRASES - len(phrases))
    else:
        found = [value]
    return tuple(_clean(text) for text in found)


def _clean(text: Any) -> str:
    return " ".join(str(text or "").split())


def _value(slot: Slot, parts: Sequence[str]) -> Any:
    """The lines back in the shape the image draws; None when the slot was left empty."""
    if slot.kind is SlotKind.HEADLINE:
        return "|".join(line for line in parts if line) or None
    if slot.kind is SlotKind.SEAL:
        return {"big": parts[0], "small": parts[1]} if any(parts) else None
    if slot.kind is SlotKind.RIBBON:
        return [phrase for phrase in parts if phrase] or None
    return parts[0] or None


def _limits(design: Design, content: Mapping[str, Any], slot: Slot) -> tuple[int, ...]:
    """What each line of a slot takes; what the image already says can always be kept."""
    parts = _parts(slot, _at(content, slot.path))
    if slot.kind is SlotKind.SEAL:
        limits = SEAL_LIMITS
    elif slot.kind is SlotKind.HEADLINE:
        limits = (_line_room(design, content, slot),) * len(parts)
    else:
        limits = (slot.maximum,) * len(parts)
    return tuple(max(limit, len(text)) for limit, text in zip(limits, parts, strict=False))


#: Words as long as those of a title, to know how many letters of the style fit in a line.
_USUAL_WORDS = "silla de madera para la casa con mesa grande y banca " * 3
#: What is announced of that length: other words are wider. In 18 designs, about 90 to 100 % of the
#: titles of this length fit (200 each, 2026-12-22); the rest are refused when saving, for free.
_SURE_SHARE = 0.85


def _line_room(design: Design, content: Mapping[str, Any], slot: Slot) -> int:
    """The characters each line of the title takes in the letters of its style when all its lines
    are that long. `slot.maximum` is what the writer keeps to, an estimate by eye; it stays for a
    style whose letters are not measured (its own font file)."""
    lines = len(_NAMES[slot.kind])
    before = set(content_problems(design.document, design.recipe, content))

    def too_long(count: int) -> bool:
        trial = copy.deepcopy(dict(content))
        _put(trial, slot.path, _value(slot, [_USUAL_WORDS[:count].strip()] * lines))
        return bool(set(content_problems(design.document, design.recipe, trial)) - before)

    if not too_long(len(_USUAL_WORDS)):
        return slot.maximum
    return int(bisect_left(range(1, len(_USUAL_WORDS)), True, key=too_long) * _SURE_SHARE)


def _numbered(slots: Sequence[Slot]) -> dict[str, str]:
    """« 2» after the name of the second title, seal… of one design."""
    seen: dict[SlotKind, int] = {}
    out = {}
    for slot in slots:
        seen[slot.kind] = seen.get(slot.kind, 0) + 1
        out[slot.path] = f" ({seen[slot.kind]})" if seen[slot.kind] > 1 else ""
    return out


def _field(slot: Slot, part: int) -> str:
    return f"{slot.path}#{part}"


def fields(design: Design, spec: Mapping[str, Any]) -> tuple[TextSlot, ...]:
    """What the owner may write on this image, with the design's limits. What the image already
    says can always be kept."""
    written = design.slots.written
    content, numbers = spec["content"], _numbered(written)
    out = []
    for slot in written:
        parts, limits = _parts(slot, _at(content, slot.path)), _limits(design, content, slot)
        for i, (text, limit) in enumerate(zip(parts, limits, strict=False)):
            if not limit:
                continue
            names = _NAMES[slot.kind]
            name = names[i] if i < len(names) else f"{_WHOLE_NAMES[slot.kind]}, frase {i + 1}"
            out.append(
                text_edit.TextSlot(
                    name=_field(slot, i),
                    label=name + numbers[slot.path],
                    value=text,
                    max_chars=limit,
                    required=slot.kind is SlotKind.HEADLINE and i == 0,
                )
            )
    return tuple(out)


def prints_facts(design: Design, spec: Mapping[str, Any]) -> bool:
    """Whether the image shows hours, an address, payment methods or a phone."""
    return any(
        _at(spec["content"], slot.path)
        for slot in design.slots.of(
            SlotKind.HOURS,
            SlotKind.DAYS,
            SlotKind.LOCATION,
            SlotKind.PAYMENT,
            SlotKind.CONTACT,
        )
    )


def with_texts(
    design: Design, spec: Mapping[str, Any], texts: Mapping[str, str]
) -> tuple[dict[str, Any], dict[Slot, tuple[str, ...]]]:
    """The content with the owner's words, and the slots that changed with the lines typed."""
    content = copy.deepcopy(dict(spec["content"]))
    changed: dict[Slot, tuple[str, ...]] = {}
    for slot in design.slots.written:
        before = _parts(slot, _at(content, slot.path))
        after = tuple(_clean(texts.get(_field(slot, i), old)) for i, old in enumerate(before))
        if after == before:
            continue
        changed[slot] = after
        _put(content, slot.path, _value(slot, after))
    return content, changed


def _put(content: dict[str, Any], path: str, value: Any) -> None:
    *parents, last = path.split(".")
    node = content
    for name in parents:
        node = node.setdefault(name, {})
    if value is None:
        node.pop(last, None)
    else:
        node[last] = value


# -- may the owner's words go on the image? -------------------------------------------------


def _over_length(slot: Slot, name: str, parts: Sequence[str], limits: Sequence[int]) -> list[str]:
    """The lines longer than they may be. Asked before any rule: some of the rules take seconds
    over a very long text."""
    out = []
    for i, (text, limit) in enumerate(zip(parts, limits, strict=False)):
        if len(text) > limit:
            part = _NAMES[slot.kind][i] if i < len(_NAMES[slot.kind]) else name
            out.append(f"{part}: admite como máximo {limit} caracteres.")
    return out


def _own_problems(
    slot: Slot,
    name: str,
    parts: Sequence[str],
    products: Sequence[str],
) -> list[str]:
    """What is wrong with one changed text by itself, for free: its lines as they were typed."""
    if slot.kind is SlotKind.HEADLINE and not any(c.isalnum() for c in "".join(parts)):
        return [NEEDS_TITLE_TEXT]
    if slot.kind is SlotKind.SEAL and parts[1] and not parts[0]:
        return [SEAL_ALONE_TEXT]
    out = []
    whole = _joined(slot, value) if (value := _value(slot, parts)) else ""
    # line by line: a title is kept as «line|line», where a «|» of the owner's would not show
    if any(_MARKUP.search(text) or _LINK.search(text) for text in (*parts, whole)):
        out.append(f"{name}: {MARKUP_TEXT}")
    # «Combo 2 dólares» is that product's name and «6 cuotas» a count: neither is a price
    words = re.sub(r"\b\d{1,2} cuotas?\b", ".", " ".join(masked(whole, products)))
    named = price_problem(words) is None
    for problem in free_text_problems(whole) if whole else ():
        if problem in text_edit._FREE_TEXT_PROBLEMS and not (named and problem in _PRICES):
            out.append(f"{name}: {text_edit._FREE_TEXT_PROBLEMS[problem]}")
    if slot.kind is SlotKind.HEADLINE and _forbidden_title(whole):
        out.append(f"{name}: «{whole}» no dice nada; escribe un título propio.")
    return list(dict.fromkeys(out))


def _exclamations(design: Design, content: Mapping[str, Any]) -> int:
    return sum(
        _joined(slot, value).count("!")
        for slot in design.slots.written
        if (value := _at(content, slot.path))
    )


def _fit(
    design: Design, old: Mapping[str, Any], new: Mapping[str, Any], changed: Sequence[Slot]
) -> list[Slot]:
    """The changed texts the design cannot draw; what it already could not is not their doing."""
    before = set(content_problems(design.document, design.recipe, old))
    if not set(content_problems(design.document, design.recipe, new)) - before:
        return []
    found = []
    for slot in changed:
        alone = copy.deepcopy(dict(old))
        _put(alone, slot.path, _at(new, slot.path))
        if set(content_problems(design.document, design.recipe, alone)) - before:
            found.append(slot)
    return found or list(changed)


@dataclass(frozen=True)
class _Known:
    """What the owner saved about the piece."""

    #: as the text checker reads it
    evidence: dict[str, Any]
    #: how the products of the piece are called
    names: tuple[str, ...]
    #: every name that none of its texts may leave without its end
    whole: tuple[str, ...]
    sector: str
    #: one product's description is in the evidence
    described: bool


def _known(
    producer: Any,
    tenant_id: UUID,
    slide: _Slide,
    design: Design,
    brief: ContentBrief,
) -> _Known:
    """As `style_run._prepare` reads it for a new piece."""
    _writer, _claim, layer_context = layer_run._seams(producer)
    facts, found = layer_context(tenant_id, slide.brand_id, brief.product_ref)
    products, price = layer_run.resolve_piece_price(
        found,
        price_line=brief.media.price_line,
        product_ref=brief.product_ref,
        edited=brief.media.price_edited,
    )
    product_id = products[0].product_id if len(products) == 1 else None
    saved = _context(producer).facts(tenant_id, slide.brand_id, product_id)
    if price.shared:  # the description is that of one of several products
        saved = replace(saved, product_description="")
    typed, unsure = topic_words(brief)
    request = StyleLayerRequest(
        base=LayerRequest(
            tenant_id=tenant_id,
            brand_id=slide.brand_id,
            format=design.slots.format,
            piece_type=layer_run.piece_type(brief, gallery=False),
            slides=(SlideInput(0, None),),
            brand_name=producer._brand_name(tenant_id, slide.brand_id),
            topic=brief.topic,
            scene="",
            hook="",
            cta="",
            facts=facts,
            products=products,
            price_line=str(slide.params.get("catalog_price_label") or ""),
        ),
        style=design.version,
        sector=saved.sector,
        product_description=saved.product_description,
        owner_words=typed,
        unsure_words=unsure,
        currency_code=saved.currency_code,
    )
    rules = _Rules(request, design.system)
    alike = [name for p in found if (name := clean_name(p.name))] if price.shared else ()
    return _Known(
        evidence=rules.evidence,
        names=tuple(rules.names),
        whole=tuple(alike) or tuple(rules.names),
        sector=saved.sector,
        described=product_id is not None and not price.shared,
    )


def _client() -> Any:
    client = default_client(api_key_from_env())
    return client.with_options(timeout=CHECK_SECONDS, max_retries=0)


def _read_by_checker(
    producer: Any, tenant_id: UUID, draft_id: UUID, slide: _Slide, texts: Mapping[str, str]
) -> tuple[dict[str, style_checked_texts.Listed], dict[str, str]]:
    """What the checker reads in each text, and what it cost now: nothing for the texts of this
    image it already read. `TextEditRefused` when it did not answer, or may not be asked today."""
    if not texts:
        return {}, {}
    try:
        client = (getattr(producer, "_text_check_client", None) or _client)()
    except Exception as exc:  # noqa: BLE001 - no key: only what is already read can be judged
        logger.warning("text check unavailable: %s", type(exc).__name__)
        client = None
    try:
        claim = style_checked_texts.claim(
            tenant_id,
            slide.asset_id,
            texts,
            draft_id=draft_id,
            brand_id=slide.brand_id,
            seconds=_ASKING_SECONDS,
            can_ask=client is not None,
        )
    except style_checked_texts.NobodyToAsk as exc:
        raise text_edit.TextEditRefused(NOT_CHECKED_TEXT) from exc
    except style_checked_texts.BeingChecked as exc:
        raise text_edit.TextEditRefused(BEING_CHECKED_TEXT) from exc
    except style_checked_texts.DailyLimit as exc:
        said = BUSINESS_LIMIT_TEXT if exc.whole_business else PUBLICATION_LIMIT_TEXT
        raise text_edit.TextEditRefused(said) from exc
    known = claim.known
    asked = {slot: text for slot, text in texts.items() if slot not in known}
    spent, listed = Decimal(0), None
    try:
        if asked:
            who = Attribution(
                tenant_id=tenant_id,
                brand_id=slide.brand_id,
                feature=style_checked_texts.FEATURE,
                prompt_version=CHECK_PROMPT_VERSION,
                draft_id=draft_id,
                reserved_key=claim.reserved_key,
            )
            listed, spent = _ask(client, who, asked)
    finally:
        if asked:
            try:
                style_checked_texts.settle(tenant_id, slide.asset_id, asked, listed)
            except Exception:  # noqa: BLE001 - the same words would be paid again, no more
                logger.warning("a text check was not kept", exc_info=True)
    return known | (listed or {}), {
        "model_id": CHECK_MODEL.model_id,
        "prompt_version": CHECK_PROMPT_VERSION,
        "cost_usd": str(spent),
    }


def _ask(
    client: Any, attribution: Attribution, texts: Mapping[str, str]
) -> tuple[dict[str, style_checked_texts.Listed], Decimal]:
    """The paid call. `TextEditRefused` without a complete answer."""
    budget, meter = DollarMeter(CHECK_BUDGET_USD), Meter(CHECK_MODEL)
    try:
        listed = listed_phrases(texts, client, attribution, budget, meter)
    except Exception as exc:  # noqa: BLE001 - whatever it was, nothing was checked
        logger.warning("text check failed: %s", type(exc).__name__)
        raise text_edit.TextEditRefused(NOT_CHECKED_TEXT) from exc
    return listed, budget.spent_usd


def _quoted(text: str, claims: Sequence[str]) -> list[str]:
    """The sentences that say what is not proven, as the owner wrote them; the whole text when
    the checker's words are in none of them."""
    said = [" ".join(tokens(claim)) for claim in claims]
    sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", text) if s.strip()]
    found = [
        s
        for s in sentences
        if any(claim and f" {claim} " in f" {' '.join(tokens(s))} " for claim in said)
    ]
    return [s.rstrip(".") for s in found or [text]]


def _cut(name: str, product: str) -> str:
    return f"{name}: escribe completo el nombre «{product}» o no lo menciones."


def _unproven(name: str, text: str, claims: Sequence[str], *, described: bool) -> str:
    said = _quoted(text, claims)
    verb = "no están" if len(said) > 1 else "no está"
    quoted = " y ".join(f"«{phrase}»" for phrase in said)
    why = f"{name}: {quoted} {verb} en los datos de tu negocio. Escribe otra cosa"
    if not described:
        return f"{why}."
    # the checker looks for the owner's own words
    return (
        f"{why} o, si es cierto, agrégalo con esas mismas palabras a la descripción de tu "
        "producto en Galería y vuelve a guardar."
    )


@dataclass(frozen=True)
class Edit:
    """The owner's new layer, checked, and the slots it changes."""

    layer: LayerWrite
    changed: tuple[Slot, ...]
    design: Design
    #: which check read the texts and its cost; empty when they were only removed
    check: Mapping[str, str]


def new_edit(
    producer: MediaProducer,
    *,
    tenant_id: UUID,
    draft_id: UUID,
    slide: _Slide,
    design: Design,
    texts: Mapping[str, str],
    kit: BrandKit,
    brief: ContentBrief,
) -> Edit | None:
    """The change checked and ready to draw; None when no text is different."""
    content, changed = with_texts(design, slide.spec, texts)
    if not changed:
        return None
    numbers = _numbered(design.slots.written)
    names = {s.path: _WHOLE_NAMES[s.kind] + numbers[s.path] for s in changed}
    if too_long := [
        problem
        for slot, parts in changed.items()
        for problem in _over_length(
            slot, names[slot.path], parts, _limits(design, slide.spec["content"], slot)
        )
    ]:
        raise text_edit.TextEditRefused(" ".join(too_long))
    known = _known(producer, tenant_id, slide, design, brief)
    problems = [
        problem
        for slot, parts in changed.items()
        for problem in _own_problems(slot, names[slot.path], parts, known.names)
    ]
    most = 1 if design.system.tone.exclamations else 0
    said = _exclamations(design, content)
    if said > max(most, _exclamations(design, slide.spec["content"])):
        problems.append(ONE_EXCLAMATION_TEXT if most else NO_EXCLAMATIONS_TEXT)
    joined = {s: _joined(s, value) for s in design.slots.written if (value := _at(content, s.path))}
    # only in what changes: a sentence of theirs that the image already has holds nothing back
    problems += text_edit.forbidden_words([joined[s] for s in changed if s in joined], kit)
    problems += [
        _cut(names[slot.path], cut)
        for slot in changed
        if slot in joined and (cut := cut_name(joined[slot], known.whole, [known.sector]))
    ]
    if not problems:
        unfit = _fit(design, slide.spec["content"], content, tuple(changed))
        problems += [f"{names[slot.path]}: {_TOO_LONG}" for slot in unfit]
    if problems:
        raise text_edit.TextEditRefused(" ".join(problems))
    asked = {_key(s): (s, joined[s]) for s in changed if s in joined}
    listed, check = _read_by_checker(
        producer, tenant_id, draft_id, slide, {k: text for k, (_, text) in asked.items()}
    )
    for key, (slot, text) in asked.items():
        verdict = judge(text, listed[key], known.evidence)
        if verdict.accepted:
            continue
        claims = [c.text for c in verdict.claims if c.datum is None]
        problems.append(_unproven(names[slot.path], text, claims, described=known.described))
    if problems:
        raise text_edit.TextEditRefused(" ".join(problems))
    spec = {**slide.spec, "content": content}
    layer = LayerWrite(
        spec=spec,
        spec_sha256=hashlib.sha256(canonical_json(spec).encode()).hexdigest(),
        layout_id=design.recipe,
        layout_version=slide.layout_version,
        model_id=slide.model_id,
        prompt_version=slide.prompt_version,
        style_version_id=slide.style_version_id,
        recipe_variant_id=slide.recipe_variant_id,
        recipe_library_version=slide.recipe_library_version,
        cutout_id=slide.cutout_id,
    )
    return Edit(layer, tuple(changed), design, check)


# -- drawing it ------------------------------------------------------------------------------


def _read(producer: Any, key: str, role: str, sha256: str | None = None) -> bytes:
    try:
        data = producer._store.read(key)
    except (FileNotFoundError, ObjectNotFound) as exc:
        raise text_edit.TextEditRefused(_gone_text(role)) from exc
    except Exception as exc:  # noqa: BLE001 - it may well be there: the owner tries again
        logger.warning("a file of the image is unreadable: %s", type(exc).__name__)
        raise text_edit.TextEditRefused(text_edit.UNAVAILABLE_TEXT) from exc
    if sha256 is not None and hashlib.sha256(data).hexdigest() != sha256:
        raise text_edit.TextEditRefused(_gone_text(role))
    return data


def _files(
    producer: Any, tenant_id: UUID, slide: _Slide, design: Design
) -> dict[str, tuple[bytes, str]]:
    """Every file the image draws, by the reference its content or its design names it with."""
    found = {
        sha: _read(producer, str(file["key"]), str(file["role"]), sha)
        for sha, file in slide.spec["files"].items()
    }
    if ids := asset_ids(design.document):
        try:
            keys = _context(producer).files(tenant_id, slide.brand_id, ids)
        except StyleAssetGone as exc:
            raise text_edit.TextEditRefused(_gone_text("style")) from exc
        found |= {i: _read(producer, keys[i], "style") for i in ids}
    return {ref: (data, _image_type(data)[0]) for ref, data in found.items()}


def _composer(producer: Any) -> Callable[[BrandStillRequest, AssetReader], ComposedBrandStill]:
    """The render service with short waits: an owner is waiting on this one."""
    remotion = getattr(producer, "_remotion", None)

    def compose(request: BrandStillRequest, read_asset: AssetReader) -> ComposedBrandStill:
        if remotion is None:
            raise RenderUnavailable("no render service configured")
        return compose_brand_still(
            remotion.client.bounded(text_edit.RENDER_REQUEST_SECONDS),
            request,
            read_asset=read_asset,
            timeout_seconds=text_edit.RENDER_WAIT_SECONDS,
            renew_failed=True,  # «Inténtalo de nuevo» must be a new job
        )

    return getattr(producer, "_style_composer", None) or compose


def _require_drawn(slide: _Slide, edit: Edit, still: ComposedBrandStill) -> list[str]:
    """The image with the new words is good enough to replace the owner's, or `TextEditRefused`.
    Returns the characters the design's letters do not have, all of them there before."""
    notes = owner_notes(still.report)
    if new := [n for n in notes if n not in (slide.params.get("compose_owner_notes") or ())]:
        raise text_edit.TextEditRefused(" ".join(new))
    priced = bool(slide.params.get("catalog_price_label"))
    reasons = check_render(
        [still.piece_report],
        {edit.design.recipe: priced},
        library_version=slide.recipe_library_version,
    )
    if not reasons:
        return notes
    logger.info("changed text refused by the render gate: %s", "; ".join(reasons)[:500])
    if priced and not still.piece_report.price_drawn:
        raise text_edit.TextEditRefused(text_edit.PRICE_DOES_NOT_FIT_TEXT)
    if len(edit.changed) == 1:
        raise text_edit.TextEditRefused(f"{_WHOLE_NAMES[edit.changed[0].kind]}: {_TOO_LONG}")
    raise text_edit.TextEditRefused(text_edit.DOES_NOT_FIT_TEXT)


def compose_edit(
    producer: MediaProducer,
    *,
    tenant_id: UUID,
    draft_id: UUID,
    slide: _Slide,
    edit: Edit,
    layer_id: UUID,
) -> tuple[str, dict[str, Any]]:
    """The image drawn with the new words, stored: its key and the slide's new params."""
    design, layer = edit.design, edit.layer
    files = _files(producer, tenant_id, slide, design)
    request = BrandStillRequest(
        tenant_id=str(tenant_id),
        draft_id=str(draft_id),
        style_version_id=str(slide.style_version_id),
        recipe=design.recipe,
        document=design.document,
        content=layer.spec["content"],
    )
    try:
        still = _composer(producer)(request, lambda ref: files[ref])
    except Exception as exc:  # noqa: BLE001 - classified right here
        kind = _kind(exc)
        logger.warning("the image could not be drawn again (%s): %s", kind, type(exc).__name__)
        refused = NOT_DRAWN_TEXT if kind == "refused" else text_edit.UNAVAILABLE_TEXT
        raise text_edit.TextEditRefused(refused) from exc
    notes = _require_drawn(slide, edit, still)
    jpeg = to_meta_jpeg(still.png)
    name = f"brand_still/{slide.style_version_id}/{layer_id}/{still.job_id}/{design.recipe}.jpg"
    try:
        key = _Saver(producer._store, tenant_id, draft_id, slide.revision)(name, jpeg, JPEG)
    except _MediaFailed as exc:
        raise text_edit.TextEditRefused(text_edit.UNAVAILABLE_TEXT) from exc
    params = {
        **slide.params,
        "compose_job_id": still.job_id,
        "compose_attempt": int(still.provenance.get("attempt") or 0),
        "compose_engine_revision": int(
            still.provenance.get("engine_revision") or engine_revision()
        ),
        "compose_sha256": hashlib.sha256(jpeg).hexdigest(),
        "compose_report": still.piece_report.model_dump(mode="json"),
        "compose_owner_notes": notes,
        "layer_spec_sha256": layer.spec_sha256,
        "layer_source": OWNER_EDIT,
        "text_check": dict(edit.check),
    }
    # said of the texts the model wrote, not of these
    params.pop("layer_safe_title", None)
    params.pop(PROGRAM_TITLE_PARAM, None)
    params.pop("layer_check_failed", None)
    left = params.pop(LEFT_OUT_PARAM, None)
    if missing := still_missing(left, layer.spec["content"], slide.spec["content"]):
        params[LEFT_OUT_PARAM] = missing
    return key, params


__all__ = [
    "Design",
    "Edit",
    "compose_edit",
    "fields",
    "new_edit",
    "prints_facts",
    "read_design",
    "with_texts",
]
