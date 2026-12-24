"""Today's texts of a piece that was to have the brand's style and does not (m-25042550). Today's
writer never sees what the two models read in the owner's words, and took a title from the scene:
«Helado sin azúcar», of «Un helado sin azúcar en una copa, junto a la ventana».

**The rule is one:** a text of the image does not deny («sin», «no») what only a sentence that is
not clearly for the customer denies (`taken_from_the_scene`). One that is, a warning, the words
that an order asks to write and the product's name let it be said. It cannot see a claim that
denies nothing («helado artesanal»).

**What follows:** one more call of today's writer, never two, that takes the piece no further than
`STYLE_BUDGET_USD`; if it fails, says it again or there is no money for it, the text is left out
and a title is one of the program's (`program_title`). What the writer says later, when the drawing
is refused, passes by the same rule with no other call. Without a style nothing here is reached.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pydantic import ValidationError
from qualify_creative.layer_spec import LayerSpec, title_limit
from qualify_creative.layer_spec.text_rules import NEGATIONS, tokens
from qualify_creative.schemas import ContentBrief, CopyPayload

from qualify_api.claude_tools import DollarMeter
from qualify_api.creative.image_pipeline.layer import LayerRequest, piece_price_problems
from qualify_api.creative.image_pipeline.layer_run import (
    FALLEN_STEP,
    QUEUE_SIGNALS,
    LayerOutcome,
    charge_back,
    rewrite_layers,
)
from qualify_api.creative.image_pipeline.program_title import PROGRAM_TITLE_SUFFIX, program_titles
from qualify_api.creative.image_pipeline.style_check import stated_words
from qualify_api.creative.image_pipeline.style_layer import (
    DECIDED,
    OwnerWords,
    _read_again,
    shares_no_word,
)
from qualify_api.creative.image_pipeline.style_message import secret_in
from qualify_api.creative.image_pipeline.style_missed import words_of
from qualify_api.creative.image_pipeline.style_run import (
    STYLE_BUDGET_USD,
    StyleOutcome,
    StylePlan,
    StyleSpend,
)
from qualify_api.creative.media import LayerWrite

if TYPE_CHECKING:
    from qualify_api.creative.media import MediaProducer

logger = logging.getLogger(__name__)

_SLOTS = ("title", "subtitle", "call_phrase")
#: where what a «sin» or a «no» denies ends: «sin azúcar en una copa» says nothing of the copa
_ENDS = frozenset(
    "en para con por junto a al hasta desde sobre bajo entre ante tras pero sino porque si cuando "
    "mientras aunque".split()
)


def denied_words(text: str) -> frozenset[str]:
    """The stems of what a text denies: «Un helado sin azúcar en copa» -> azúcar."""
    out: set[str] = set()
    reach: list[str] | None = None
    for word in [*tokens(text), "."]:
        if word in NEGATIONS or word in _ENDS or not word[0].isalnum():
            out |= stated_words(" ".join(reach or ()))
            reach = [] if word in NEGATIONS else None
        elif reach is not None:
            reach.append(word)
    return frozenset(out)


def _denied(texts: Iterable[str]) -> frozenset[str]:
    return frozenset().union(*map(denied_words, texts))


def taken_from_the_scene(
    words: OwnerWords, labels: Sequence[Mapping[str, Any]], names: Iterable[str] = ()
) -> frozenset[str]:
    """What only the sentences of the owner's that are not clearly for the customer deny, as the
    two models read them: a scene, a note, an order, or one that they do not agree on. `names`:
    the product's and the business's. Nothing of an answer that either model did not label."""
    named, out = _denied(names), set()
    for reading in (_read_again(words, one) for one in labels):
        if reading.unread:
            continue
        told: list[str] = []
        ours: list[str] = []
        for group in reading.groups:
            told += [said for agreed, _rest in group.apart.values() for said in agreed]
            told += () if group.scene else group.says
            if group.readable or group.warns:
                told += group.parts
            elif group.typed:
                ours += (*group.parts, *group.ours)
        out |= _denied(ours) - _denied(told)
    return frozenset(out - named)


def without_the_secret(
    brief: ContentBrief, copy: CopyPayload, styled: StyleOutcome | None, spend: StyleSpend
) -> tuple[ContentBrief, CopyPayload]:
    """What today's writer reads of a piece that lost the style: nothing of the owner's sentence
    when the judge said that it is private or an order to us (`style_message`)."""
    if styled is None or styled.fallback is None:
        return brief, copy
    decided = [(one.get("labels") or {}).get(DECIDED) for one in spend.answers.values()]
    secret = next(filter(None, map(secret_in, decided)), "")
    if not secret:
        return brief, copy
    media = brief.media.model_copy(update={"scene_prompt": ""})
    texts = {key: shares_no_word(getattr(copy, key), secret) for key in ("hook", "cta")}
    brief = brief.model_copy(update={"topic": "", "media": media})
    return brief, copy.model_copy(update=texts)


def without_the_scene(
    producer: MediaProducer,
    outcome: LayerOutcome,
    *,
    tenant_id: UUID,
    brief: ContentBrief,
    plan: StylePlan | None,
    styled: StyleOutcome | None,
    spend: StyleSpend,
    owner_photo: bool = False,
) -> LayerOutcome:
    """Today's layers of a piece that lost the style, with nothing taken from the scene. The same
    ones when it was never to have one, or when no model read its words."""
    if styled is not None and styled.fallback is not None:
        # `style_missed` tells what is not on the image, with what the two models read
        spare = {position: (one, []) for position, (one, _days) in outcome.spare.items()}
        outcome = replace(outcome, days={}, owner_words="", spare=spare)
    request = outcome.request
    labels = [found for answer in spend.answers.values() if (found := answer.get("labels"))]
    if styled is None or styled.fallback is None or request is None or not labels:
        return outcome
    words = words_of(producer, tenant_id, brief, plan, owner_photo)
    names = [request.brand_name, *(product.name for product in request.products)]
    taken = taken_from_the_scene(words, labels, names)
    if not taken:
        return outcome
    layers = dict(outcome.layers)
    wrong = {p: found for p, one in layers.items() if (found := _wrong(one, taken))}
    if wrong:
        layers |= _written_again(producer, outcome, wrong)
    settled = {p: _settled(one, taken, request) for p, one in layers.items()}
    return replace(
        outcome,
        layers={p: one for p, one in settled.items() if one is not None},
        settle=lambda one: _settled(one, taken, request),
    )


def _wrong(layer: LayerWrite, taken: frozenset[str]) -> dict[str, str]:
    """The texts of a layer, by slot, that deny what only the scene does."""
    texts = {slot: str(layer.spec.get(slot) or "") for slot in _SLOTS}
    return {slot: text for slot, text in texts.items() if denied_words(text) & taken}


def _written_again(
    producer: MediaProducer, outcome: LayerOutcome, wrong: Mapping[int, Mapping[str, str]]
) -> dict[int, LayerWrite]:
    """The one more call. {} when it failed or did not fit; a layer that moves the price is not
    taken, since nobody would ask for it again."""
    assert outcome.request is not None and outcome.budget is not None
    notes = {
        position: "; ".join(
            f"{slot}: «{text}» denies something that the owner wrote only to describe the photo, "
            "not for the customer: write it again without saying that"
            for slot, text in texts.items()
        )
        for position, texts in wrong.items()
    }
    budget = DollarMeter(STYLE_BUDGET_USD, spent_usd=outcome.budget.spent_usd)
    try:
        fresh = rewrite_layers(producer, outcome, notes, step=FALLEN_STEP, budget=budget)
    except QUEUE_SIGNALS:
        raise
    except Exception as exc:  # noqa: BLE001 - the piece goes on with the program's title
        logger.warning("today's texts were not written again: %s", type(exc).__name__)
        return {}
    finally:  # what it took is of the piece, answered or not
        charge_back(outcome.budget, {"spent_usd": budget.spent_usd})
    after = {**outcome.layers, **fresh}
    priced = {p for p, one in after.items() if one.spec.get("price_ref")}
    moved = piece_price_problems(outcome.request, priced, set(after))
    return {} if moved else fresh


def _settled(layer: LayerWrite, taken: frozenset[str], request: LayerRequest) -> LayerWrite | None:
    """A layer without the texts that deny what only the scene does, and with a title of the
    program's in the place of its own; None when none can be drawn."""
    wrong = _wrong(layer, taken)
    if not wrong:
        return layer
    fields = {**layer.spec, **dict.fromkeys(wrong)}
    if "title" not in wrong:
        return _drawable(layer, fields, request)
    fields["accent_word"] = None
    beside = [str(fields.get(slot) or "") for slot in _SLOTS]
    product = request.products[0].name if len(request.products) == 1 else ""
    for title in program_titles(product, request.brand_name, beside):
        if one := _drawable(layer, {**fields, "title": title}, request):
            return replace(one, prompt_version=one.prompt_version + PROGRAM_TITLE_SUFFIX)
    return None


def _drawable(
    layer: LayerWrite, fields: Mapping[str, Any], request: LayerRequest
) -> LayerWrite | None:
    limit = title_limit(layer.layout_id, request.format, request.title_font)
    if limit and len(str(fields.get("title") or "")) > limit[0]:
        return None  # the brand's title face takes fewer
    try:
        spec = LayerSpec.model_validate(fields)
    except ValidationError:
        return None
    return replace(layer, spec=spec.model_dump(mode="json"), spec_sha256=spec.spec_sha256())


__all__ = ["denied_words", "taken_from_the_scene", "without_the_scene", "without_the_secret"]
