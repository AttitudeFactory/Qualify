"""Every format an owner's new image can have finds a recipe of the brand's style (m-25382506)."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from typing import Any

import pytest
from qualify_creative.brand_system import slots as slots_module
from qualify_creative.brand_system.content_fit import content_problems
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.slots import (
    IDEA_RECIPES,
    RECIPE_ABOUT,
    SLOT_ABOUT,
    SlotKind,
    read_recipes,
)

from qualify_api.creative.image_pipeline.layer import (
    BUSINESS_INFO,
    FREE_IDEA,
    PRODUCT_PROMOTION,
    BusinessFacts,
)
from qualify_api.creative.image_pipeline.style_layer import (
    StyleLayerRequest,
    content_of,
    drawable_document,
    fitting,
    offers,
)

from .test_style_layer import PRODUCT, PROPOSAL, _hero, _request, _response, _run, _style

FAMILIES = ["side", "center", "title_top"]
STORIES = ["full_photo", "half_photo", "framed_photo"]
LONGEST = "$9.999.999.999,99"


def _with_library(family: str = "side", story: str = "full_photo", version: int = 3) -> Any:
    doc = copy.deepcopy(PROPOSAL)
    doc["recipes"] |= {"product_hero": f"product_hero.{family}", "story": f"story.{story}"}
    return _style(doc=doc, library_version=version)


def _piece(style: Any, fmt: str, price: str, *, product: bool, photo: bool = True) -> Any:
    base = {
        "format": fmt,
        "price_line": price,
        "piece_type": PRODUCT_PROMOTION if product else FREE_IDEA,
    }
    if not product:
        base["products"] = ()
    media: dict[str, Any] = {"product": {"photo": "asset://foto"} if product else None}
    return _request(base, style=style, photo="asset://foto" if photo else None, **media)


def _offers(request: StyleLayerRequest) -> tuple[list[str], dict[str, str]]:
    system = BrandVisualSystem.model_validate(drawable_document(request.style))
    found, refused = offers(request, system)
    return [o.recipe for o in found], refused


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("story", STORIES)
@pytest.mark.parametrize(
    ("fmt", "product", "photo", "prices", "recipe"),
    [
        ("1:1", True, True, ("", "$22.000", LONGEST), "product_square"),
        ("9:16", True, True, ("", "$22.000", LONGEST), "product_story"),
        ("4:5", False, True, ("",), "idea_photo"),
        ("1:1", False, True, ("",), "idea_photo_square"),
        ("4:5", False, False, ("",), "idea"),
        ("1:1", False, False, ("",), "idea_square"),
    ],
)
def test_every_combination_finds_its_recipe(
    family: str,
    story: str,
    fmt: str,
    product: bool,
    photo: bool,
    prices: tuple[str, ...],
    recipe: str,
) -> None:
    style = _with_library(family, story)
    for price in prices:
        request = _piece(style, fmt, price, product=product, photo=photo)
        found, refused = _offers(request)
        # an idea may also be told with the business's hours, as before
        assert [r for r in found if r != "hours"] == [recipe], refused
        system = BrandVisualSystem.model_validate(drawable_document(style))
        offer = next(o for o in offers(request, system)[0] if o.recipe == recipe)
        content = {"product": {}}
        for path, value in offer.server.items():
            if path == "product.price":
                content["product"]["price"] = value
        assert not content_problems(drawable_document(style), recipe, content)
        assert ("product.price" in offer.server) == bool(price)


def test_a_product_piece_in_4_5_still_has_its_two_layouts() -> None:
    found, _ = _offers(_piece(_with_library(), "4:5", "$22.000", product=True))
    assert found == ["product_alt", "product_hero"]


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("story", STORIES)
@pytest.mark.parametrize("name", ["Silla Nogal", "Helado de yogur griego con mora 12 oz"])
def test_a_product_has_a_recipe_that_says_its_whole_name(
    family: str, story: str, name: str
) -> None:
    """With the rules of the name and the real letters: what is offered before any paid call."""
    style = _with_library(family, story)
    document = drawable_document(style)
    system = BrandVisualSystem.model_validate(document)
    for fmt, recipe in (("4:5", "product_alt"), ("9:16", "product_story")):
        for price in ("", "$22.000", LONGEST):
            request = _piece(style, fmt, price, product=True)
            product = replace(PRODUCT, name=name, has_price=bool(price))
            request = replace(request, base=replace(request.base, products=(product,)))
            found, refused = fitting(document, offers(request, system)[0])
            assert recipe in [o.recipe for o in found], (fmt, price, refused)
            assert all(o.titles[0].replace("|", " ") == name for o in found)


def test_the_writer_is_told_what_each_recipe_and_slot_is_for() -> None:
    """Without it the first paid round said the same thing in every slot."""
    for fmt, product in (("9:16", True), ("4:5", False), ("1:1", False)):
        for photo in (True, False):
            if product and not photo:
                continue
            request = _piece(_with_library(), fmt, "", product=product, photo=photo)
            system = BrandVisualSystem.model_validate(drawable_document(request.style))
            found, _ = offers(request, system)
            result, client = _run(request, _response(None), _response(None))
            asked = json.dumps(client.requests[0]["messages"], ensure_ascii=False)
            for slots in (o.slots for o in found):
                if slots.about:
                    assert f"- {slots.recipe}: {slots.about}" in asked
                for slot in slots.written:
                    about = slot.about.replace('"', '\\"')
                    assert about[1:] in asked, slot.path
            assert result.prompt_version == "capa-estilo-v12"


def test_a_product_is_never_told_as_an_idea_nor_cut_by_a_full_photo() -> None:
    for fmt in ("4:5", "1:1", "9:16"):
        _, refused = _offers(_piece(_with_library(), fmt, "", product=True))
        assert all(refused[name] for name in IDEA_RECIPES)
    assert refused["story"] == "another recipe shows the product itself"
    # a style saved before has only that one for a story: it keeps it
    assert _offers(_piece(_with_library(version=2), "9:16", "", product=True))[0] == ["story"]


def test_a_combo_with_one_photo_twice_is_not_offered() -> None:
    style = _with_library()
    document = drawable_document(style)
    blocks = [
        {
            "type": "text_stack",
            "box": [0, 0, 1, 0.3],
            "items": [{"type": "headline", "slot": "t.title"}],
        },
        {"type": "product", "box": [0, 0.3, 0.5, 0.4], "slot": "combo.main"},
        {"type": "product", "box": [0.5, 0.3, 0.5, 0.4], "slot": "combo.side"},
    ]
    document["recipes"] = {"combo": {"format": "4:5", "blocks": blocks}}
    system = BrandVisualSystem.model_validate(document)
    request = _piece(style, "4:5", "", product=True)
    same = replace(request, extra={"combo.side": {"photo": "asset://foto"}})
    assert offers(same, system)[1] == {"combo": "it would show the same photo twice"}
    other = replace(request, extra={"combo.side": {"photo": "asset://otra"}})
    assert [o.recipe for o in offers(other, system)[0]] == ["combo"]


@pytest.mark.parametrize(
    "hours",
    [
        "Lun a vie 8 a. m. a 6 p. m.; sáb 9 a. m. a 1:30 p. m.",
        "Lun a vie 8:00 a 12:00 y 14:00 a 18:00; sáb 9:00 a 13:00",
    ],
)
def test_split_hours_go_to_the_generic_layer_before_anything_is_paid(hours: str) -> None:
    """No hours recipe has room for them: nobody is asked to write around a missing datum."""
    about = {"piece_type": BUSINESS_INFO, "products": (), "price_line": ""}
    for family, story in zip(FAMILIES, STORIES, strict=True):
        for fmt in ("4:5", "1:1", "9:16"):
            base = {**about, "format": fmt, "facts": BusinessFacts(hours=hours)}
            result, client = _run(_request(base, style=_with_library(family, story)))
            assert result.recipe is None and result.offered == ()
            assert client.requests == [] and result.spent_usd == 0
            assert "no recipe for this piece" in (result.fallback_reason or "")


@pytest.mark.parametrize(("fmt", "recipe"), [("1:1", "product_square"), ("9:16", "product_story")])
def test_a_product_the_model_left_without_a_title_says_its_name(fmt: str, recipe: str) -> None:
    """The template draws no missing title, so a piece without one must never reach it."""
    request = _piece(_with_library(), fmt, "$22.000", product=True)
    untitled = _response({"receta": recipe})
    result, client = _run(request, untitled, untitled)
    assert (result.recipe, result.safe_title, len(client.requests)) == (recipe, True, 2)
    assert result.content["product"]["title"] == "Silla Nogal"


@pytest.mark.parametrize(("fmt", "recipe"), [("4:5", "idea"), ("1:1", "idea_square")])
def test_an_idea_the_model_left_without_a_title_is_not_drawn(fmt: str, recipe: str) -> None:
    request = _piece(_with_library(), fmt, "", product=False, photo=False)
    untitled = _response({"receta": recipe, "idea__text": "Una silla cómoda para leer."})
    result, client = _run(request, untitled, untitled)
    assert recipe in result.offered and len(client.requests) == 2
    assert result.recipe is None and result.content == {}
    assert "the title is not valid" in (result.fallback_reason or "")


def test_a_name_too_long_for_the_new_formats_is_not_paid() -> None:
    name = "Champú de avena 500 ml para perros de pelo largo"
    products = (replace(PRODUCT, name=name),)
    for fmt in ("4:5", "1:1"):
        request = _piece(_with_library(), fmt, "$22.000", product=True)
        result, client = _run(replace(request, base=replace(request.base, products=products)))
        assert result.recipe is None and client.requests == [] and result.spent_usd == 0


@pytest.mark.parametrize("face", ["Unbounded", "Dela Gothic One", "Bungee", "Pacifico"])
def test_the_longest_texts_the_writer_may_send_fit_their_recipe(face: str) -> None:
    """Its lengths and the measure in the letters of the style agree, in the widest and the
    tallest faces: else a piece already paid would be refused before it is drawn."""

    def words(most: int) -> str:
        text = "Una silla cómoda para leer con calma en casa cada tarde mientras cae la lluvia y"
        return " ".join([text] * 2)[: most + 1].rsplit(" ", 1)[0]

    seen = set()
    for family in FAMILIES:
        doc = copy.deepcopy(PROPOSAL)
        doc["recipes"] |= {"product_hero": f"product_hero.{family}"}
        weight = 900 if face == "Unbounded" else 400
        doc["typography"]["display"] = {"family": face, "weight": weight}
        style = _style(doc=doc, library_version=3)
        document = drawable_document(style)
        system = BrandVisualSystem.model_validate(document)
        for fmt in ("4:5", "1:1", "9:16"):
            for product, photo in ((True, True), (False, True), (False, False)):
                request = _piece(style, fmt, "$22.000" if product else "", product=product)
                request = replace(request, photo="asset://foto" if photo else None)
                for offer in fitting(document, offers(request, system)[0])[0]:
                    texts = {
                        s.path: f"{words(s.maximum)}|{words(s.maximum)}"
                        if s.kind is SlotKind.HEADLINE
                        else words(s.maximum)
                        for s in offer.slots.of(SlotKind.HEADLINE, SlotKind.BODY)
                    }
                    content = content_of({**offer.server, **texts})
                    assert not content_problems(document, offer.recipe, content)
                    seen.add(offer.recipe)
    assert IDEA_RECIPES | {"product_square", "product_story", "product_hero"} <= seen


def test_each_slot_of_an_idea_asks_for_something_else() -> None:
    for family, story in zip(FAMILIES, STORIES, strict=True):
        document = drawable_document(_with_library(family, story))
        recipes = read_recipes(BrandVisualSystem.model_validate(document))
        for name in IDEA_RECIPES:
            slots = recipes[name]
            assert not slots.unknown and not slots.fixed_texts
            written = [s for s in slots.written if s.kind is not SlotKind.RIBBON]
            asked = [s.about for s in written]
            assert all(asked) and len(set(asked)) == len(asked)
            assert all(s.maximum >= 24 or s.kind is SlotKind.HEADLINE for s in written)
            assert slots.about == RECIPE_ABOUT[name]
    assert {p for p in SLOT_ABOUT if p.startswith("idea.")} == {
        f"idea.{n}"
        # the library has no label on an idea since m-25042555; a style of before may
        for n in ("kicker", "title", "text", "note")
    }


def test_the_layout_of_a_piece_nobody_chose_is_recorded_with_it() -> None:
    piece = _hero(receta="product_square", product__kicker="")
    request = _piece(_with_library("center"), "1:1", "$22.000", product=True)
    piece.pop("ticker"), piece.pop("product__kicker")
    result, _ = _run(request, _response(piece))
    assert (result.recipe, result.recipe_variant_id) == ("product_square", "product_square.center")


@pytest.mark.parametrize(("fmt", "recipe"), [("4:5", "idea"), ("1:1", "idea_square")])
@pytest.mark.parametrize("photo", [True, False])
def test_an_idea_has_room_for_a_whole_tip_at_its_full_size(
    fmt: str, recipe: str, photo: bool
) -> None:
    """The longest tip, whole, under a title of two lines, by the measure of the real letters."""
    tip = (
        "Cámbiale el agua a tu perro varias veces al día y sácalo temprano, no al mediodía. " * 2
    )[: slots_module.TIP_MAX]
    recipe = recipe.replace("idea", "idea_photo") if photo else recipe
    for family, story in zip(FAMILIES, STORIES, strict=True):
        request = _piece(_with_library(family, story), fmt, "", product=False, photo=photo)
        document = drawable_document(request.style)
        system = BrandVisualSystem.model_validate(document)
        [offer] = [o for o in offers(request, system)[0] if o.recipe == recipe]
        room = {s.path: s for s in offer.slots.written}
        assert room["idea.text"].maximum == slots_module.TIP_MAX
        assert room["idea.text"].ideal < 80  # only a tip is worth so many words
        content = {**offer.server, "idea.title": "Las llantas|de tu moto", "idea.text": tip}
        assert content_problems(document, recipe, content_of(content)) == []


def test_a_story_has_room_for_a_whole_tip_where_the_template_draws_it() -> None:
    """In the box of a text without a price, at the size its letters are drawn at: a condensed
    face is enlarged (m-25192166)."""
    tip = (
        "Cámbiale el agua a tu perro varias veces al día y sácalo temprano, no al mediodía. " * 2
    )[: slots_module.TIP_MAX]
    for family, story in zip(FAMILIES, STORIES, strict=True):
        for body in ("Archivo", "Nunito", "Barlow Condensed"):
            document = json.loads(json.dumps(drawable_document(_with_library(family, story))))
            document["typography"]["body"].update(family=body, weight=500, src=None)

            def slot(doc: dict[str, Any]) -> Any:
                slots = slots_module.read_recipe(BrandVisualSystem.model_validate(doc), "story")
                return next(s for s in slots.written if s.path == "story.text")

            def room(doc: dict[str, Any]) -> int:
                return slot(doc).maximum

            assert room(document) == slots_module.TIP_MAX, (family, story, body)
            assert 60 < slot(document).ideal < 80  # as in an idea: never «comfortable 0»
            content = {"story": {"title": "Las llantas|de tu moto", "text": tip}}
            assert content_problems(document, "story", content) == []

            [block] = [
                b
                for b in document["recipes"]["story"]["blocks"]
                if any(i.get("slot") == "story.text" for i in b.get("items") or ())
            ]
            x, y, width, height = block["box"]
            block["box"] = [x, y, width, height / 2]  # nothing is drawn there without a price
            assert room(document) == slots_module.TIP_MAX
            block["no_price_box"] = [x, y, width, height / 2]
            assert room(document) < slots_module.TIP_MAX


def test_the_room_of_a_tip_counts_the_size_its_face_is_drawn_at() -> None:
    document = json.loads(json.dumps(drawable_document(_with_library(FAMILIES[0], STORIES[0]))))
    document["typography"]["body"].update(family="Barlow Condensed", weight=500, src=None)
    [(item, block)] = [
        (item, block)
        for block in BrandVisualSystem.model_validate(document).recipes["story"].blocks
        for item in block.items or ()
        if item.slot == "story.text"
    ]
    block = block.model_copy(update={"no_price_box": [0.1, 0.2, 0.35, 0.2]})

    def room() -> int:
        system = BrandVisualSystem.model_validate(document)
        return slots_module.tip_room(system, item, block, "9:16")

    enlarged = room()
    del document["legibility"]["min_body_px"]
    assert 0 < enlarged < room() < slots_module.TIP_MAX


def test_only_the_tip_of_a_style_that_shrinks_its_titles_has_more_room(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def rooms(style: Any) -> dict[tuple[str, str], tuple[int, int]]:
        system = BrandVisualSystem.model_validate(drawable_document(style))
        return {
            (recipe, s.path): (s.ideal, s.maximum)
            for recipe, slots in slots_module.read_recipes(system).items()
            for s in slots.slots
        }

    versions = (1, 2, 3)
    now = {v: rooms(_with_library(version=v)) for v in versions}
    monkeypatch.setattr(slots_module, "TIP_SLOTS", frozenset())
    before = {v: rooms(_with_library(version=v)) for v in versions}
    assert now[1] == before[1] and now[2] == before[2]
    changed = {path for (r, path), room in now[3].items() if room != before[3][r, path]}
    assert changed == {"idea.text", "story.text"}
