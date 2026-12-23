"""What does not fit in a recipe is known before anything is paid (m-25382003)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from qualify_creative.brand_system.content_fit import _placed, content_problems, fitting_recipes
from qualify_creative.brand_system.library import (
    HERE,
    REQUIRED_GLYPHS,
    load_fonts,
    load_library,
)

FIXTURE = Path(__file__).parent / "fixtures" / "brand_style_compiled.library_v2.json"
PRODUCT = [v for v in load_library(2).variants if v.piece == "product_hero"]
#: The longest amount of the catalog: numeric(12, 2).
LONGEST = "9.999.999.999,99"


def _document(variant_id: str, stamp: str = "circle_ring") -> dict[str, Any]:
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))["document"]
    recipe = next(v.recipe for v in PRODUCT if v.id == variant_id)
    document["recipes"] = {"product_hero": recipe}
    document["components"]["stamp"]["variant"] = stamp
    return document


def _content(amount: str, ref: str | None = None, **stamp: str) -> dict[str, Any]:
    price = {"amount": amount, "symbol": "$", "code": "COP"}
    return {"product": {"price": price, "price_ref": ref, "stamp": stamp or None}}


@pytest.mark.parametrize("variant", PRODUCT, ids=lambda v: v.id)
def test_every_product_recipe_says_how_long_its_price_and_stamp_may_be(variant) -> None:
    items = [i for b in variant.recipe["blocks"] for i in b.get("items") or []]
    (price,) = [i for i in items if i["type"] == "price"]
    (stamp,) = [b for b in variant.recipe["blocks"] if b["type"] == "stamp"]
    assert price["max_chars"] >= len("1.250.000") and price["max_ref_chars"] >= len("US$ 312,50")
    assert stamp["max_chars"][1] >= len("artesanal")


@pytest.mark.parametrize("variant_id", [v.id for v in PRODUCT])
def test_the_everyday_price_and_stamp_fit_everywhere(variant_id: str) -> None:
    content = _content("1.250.000", "US$ 312,50", big="300 ml", small="artesanal")
    assert content_problems(_document(variant_id), "product_hero", content) == []


def test_the_longest_catalog_price_is_refused_only_where_it_does_not_fit() -> None:
    refused = {
        v.id
        for v in PRODUCT
        if content_problems(_document(v.id), "product_hero", _content(LONGEST))
    }
    assert refused == {"product_hero.side"}
    assert content_problems(_document("product_hero.side"), "product_hero", _content(LONGEST)) == [
        "product_hero: product.price has 16 characters > 9"
    ]


def test_the_second_price_and_both_lines_of_the_stamp_count() -> None:
    content = _content("48.000", "US$ 1.312,50", big="1.000 ml", small="edición limitada")
    problems = content_problems(_document("product_hero.side"), "product_hero", content)
    assert problems == [
        "product_hero: product.stamp.big has 8 characters > 6",
        "product_hero: product.stamp.small has 16 characters > 10",
        "product_hero: product.price_ref has 12 characters > 10",
    ]
    no_stamp = _document("product_hero.side", stamp="none")
    assert len(content_problems(no_stamp, "product_hero", content)) == 1


def test_what_is_not_drawn_has_no_length() -> None:
    document = _document("product_hero.side")
    assert content_problems(document, "product_hero", {}) == []
    alone = {"product": {"price": None, "price_ref": "US$ 1.312.000,50"}}
    assert content_problems(document, "product_hero", alone) == []


def test_a_style_without_limits_says_nothing() -> None:
    recipe = next(v.recipe for v in load_library(1).variants if v.id == "product_hero.side")
    document = _document("product_hero.side")
    document["recipes"] = {"product_hero": recipe}
    content = _content(LONGEST, big="demasiado largo", small="demasiado largo")
    assert content_problems(document, "product_hero", content) == []


#: Invented, as long as real product names get.
LONG = "Combo familiar de arepas rellenas para seis personas"
LONGER = "Torta de chocolate con arequipe, fresas y crema batida para veinte"


def _in(family: str, weight: int, piece: str = "product_hero") -> dict[str, Any]:
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))["document"]
    for face in document["typography"].values():
        face.update(family=family, weight=weight)
    return {**document, "recipes": {k: v for k, v in document["recipes"].items() if k == piece}}


def _names(title: str) -> dict[str, Any]:
    return {"product": {"title": title}}


def test_a_long_name_is_refused_only_in_the_faces_too_wide_for_it() -> None:
    assert len(LONGER) == 66
    fits = fitting_recipes(_in("Oswald", 700), "product_hero", _names(LONGER))
    assert fits == {v.id: [] for v in PRODUCT}
    wide = fitting_recipes(_in("Syne", 800), "product_hero", _names(LONGER))
    assert all(wide.values())


def test_the_recipe_that_does_fit_is_named() -> None:
    name = "Combo familiar de arepas rellenas para siete personas"
    fits = fitting_recipes(_in("Syne", 800), "product_hero", _names(name))
    assert [k for k, problems in fits.items() if not problems] == ["product_hero.center"]


def test_when_none_fits_each_reason_says_how_many_characters_do() -> None:
    document = _in("Syne", 800)
    for recipe, problems in fitting_recipes(document, "product_hero", _names(LONGER)).items():
        most = int(problems[0].rsplit(" ", 1)[1])
        assert problems == [f"product_hero: product.title has 66 characters > {most}"]
        assert 40 <= most < 66
        assert fitting_recipes(document, "product_hero", _names(LONGER[:most]))[recipe] == []


def test_a_tag_and_a_handle_are_measured_too() -> None:
    document = _in("Syne", 800, "story")
    long = {"title": "Flan", "kicker": "Superextraordinariamente recién horneado"}
    fits = fitting_recipes(_in("Syne", 800), "product_hero", {"product": long})
    assert {r for r, why in fits.items() if "product.kicker" in "".join(why)} == {
        "product_hero.side",
        "product_hero.title_top",
    }, fits
    story = {"place": "@" + "m" * 30}
    fits = fitting_recipes(document, "story", {"story": story})
    assert all("story.place" in "".join(problems) for problems in fits.values()), fits
    usual = {"title": LONG, "place": "@panaderia.inventada"}
    assert not any(fitting_recipes(document, "story", {"story": usual}).values())


def test_a_handle_that_the_gate_accepts_is_not_a_false_alarm() -> None:
    document = _in("Syne", 800, "story")
    for face in document["typography"].values():
        face["uppercase"] = True
    handle = {"story": {"place": "@panaderia.inventada.del.v"}}
    assert len(handle["story"]["place"]) == 26
    assert not any(fitting_recipes(document, "story", handle).values())


@pytest.mark.parametrize("family", ["Syne", "Unbounded", "Dela Gothic One"])
def test_opening_hours_are_measured_in_their_banner(family: str) -> None:
    weight = {"Syne": 800, "Unbounded": 900, "Dela Gothic One": 400}[family]
    usual = ["24 horas", "11:30 AM <<a>> 10:30 PM", "Cerrado los domingos"]
    long = "Lunes a jueves 11:30 AM <<a>> 10:30 PM y domingos 9 AM <<a>> 11 PM"
    for piece, slot in (("hours", "range"), ("story", "hours")):
        document = _in(family, weight, piece)
        for text in usual:
            assert not any(fitting_recipes(document, piece, {piece: {slot: text}}).values())
        for problems in fitting_recipes(document, piece, {piece: {slot: long}}).values():
            shown = len(long) - 8  # the marks of the small words are not letters
            assert problems and problems[0].startswith(
                f"{piece}: {piece}.{slot} has {shown} characters > "
            )


def test_a_description_is_left_to_the_render_gate() -> None:
    wordy = {"product": {"title": "Pan", "description": "Hecho en casa " * 40}}
    assert not any(fitting_recipes(_in("Syne", 800), "product_hero", wordy).values())


def test_a_font_of_the_business_is_not_guessed() -> None:
    document = _in("Letra propia", 400)
    for face in document["typography"].values():
        face["src"] = "asset://letra.woff2"
    assert not any(fitting_recipes(document, "product_hero", _names(LONGER)).values())


def test_the_letters_of_every_family_and_weight_are_measured() -> None:
    data = json.loads((HERE / "font_widths.v1.json").read_text(encoding="utf-8"))
    families = load_fonts().families
    assert set(data["faces"]) == {f"{n} {w}" for n, f in families.items() for w in f.weights}
    assert set(REQUIRED_GLYPHS) <= set(data["letters"])


def test_a_closing_line_longer_than_its_box_is_known_before_drawing() -> None:
    document = _in("Archivo", 600) | {"recipes": {}}
    short, wordy = "Cuéntanos cómo lo guardas tú", "Cuéntanos en los comentarios cómo lo guardas"
    for piece in ("idea", "idea_square"):
        fits = fitting_recipes(document, piece, {"idea": {"title": "Pan", "note": short}})
        assert len(fits) == 3 and not any(fits.values())
        long = fitting_recipes(document, piece, {"idea": {"title": "Pan", "note": wordy}})
        assert all(long.values())


# ------------------------------------------------------------------ library v3: titles that wrap
V3 = json.loads(
    (FIXTURE.parent / "brand_style_compiled.library_v3.json").read_text(encoding="utf-8")
)["document"]
#: 30, 45 and 59 characters.
NAMES = (
    "Torta de chocolate con moras 1",
    "Torta de chocolate con arequipe y nueces 2 kg",
    "Torta de chocolate con arequipe y nueces para doce personas",
)


def _v3(family: str, weight: int) -> dict[str, Any]:
    document = json.loads(json.dumps(V3))
    for face in document["typography"].values():
        face.update(family=family, weight=weight, uppercase=False, letter_spacing_em=0)
    return document


def test_a_long_name_takes_more_lines_before_it_is_refused() -> None:
    assert [len(name) for name in NAMES] == [30, 45, 59]
    for family, weight in (("Poppins", 800), ("Oswald", 700), ("Archivo Black", 400)):
        for piece in ("product_hero", "product_square", "product_story"):
            for name in NAMES:
                assert not content_problems(_v3(family, weight), piece, _names(name)), (piece, name)


def test_the_title_and_what_is_under_it_are_measured_together() -> None:
    document = _v3("Dela Gothic One", 400)
    full = _content(LONGEST, "US$ 312.500,50", big="1", small="kg")["product"]
    full |= {"title": NAMES[2], "description": "Con crema de la casa y " * 4}
    square = {"product_square": "product_square.center"}
    document["recipes"] = {
        k: next(c.recipe for c in load_library(3).companions if c.id == v)
        for k, v in square.items()
    }
    (problem,) = content_problems(document, "product_square", {"product": full})
    assert problem.startswith("product_square: product.title has 59 characters > ")
    alone = {"product": {"title": NAMES[1]}}
    assert content_problems(document, "product_square", alone) == []


def test_a_word_wider_than_its_box_is_refused_whatever_the_lines() -> None:
    problems = content_problems(_v3("Unbounded", 900), "product_hero", _names("A" * 40))
    assert problems and "product.title has 40 characters" in problems[0]


def _sets(items: list[str]) -> list[set[str]]:
    return [{x for i, x in enumerate(items) if n >> i & 1} for n in range(2 ** len(items))]


@pytest.mark.parametrize(
    "layout",
    [v for v in (*load_library(3).variants, *load_library(3).companions) if "product" in v.piece],
    ids=lambda v: v.id,
)
def test_an_everyday_product_fits_whatever_it_lacks(layout) -> None:
    """Every set of slots a real piece may lack, each with the boxes it moves (m-25382506)."""
    document = _v3("Poppins", 800) | {"recipes": {layout.piece: layout.recipe}}
    full = _content("45.000", "US$ 11,50", big="300", small="ml")["product"]
    full |= {"title": NAMES[0], "kicker": "Bien fría", "description": "Con crema de la casa"}
    for lacks in _sets(["kicker", "description", "price", "price_ref", "stamp"]):
        product = {k: v for k, v in full.items() if k not in lacks}
        assert content_problems(document, layout.piece, {"product": product}) == [], lacks


def test_a_seal_out_of_the_safe_zone_of_a_story_is_known_before_drawing() -> None:
    """With only a title and a seal, both stories drew it under the reply bar of Instagram."""
    content = {"product": {"title": NAMES[0], "stamp": {"big": "300", "small": "ml"}}}
    for layout in load_library(3).companions:
        if layout.piece != "product_story":
            continue
        recipe = json.loads(json.dumps(layout.recipe))
        document = _v3("Poppins", 800) | {"recipes": {"product_story": recipe}}
        assert content_problems(document, "product_story", content) == []
        (seal,) = (b for b in recipe["blocks"] if b["type"] == "stamp")
        seal["alone_box"] = [0.05, 0.79, 0.19, 0.107]
        assert content_problems(document, "product_story", content) == [
            "product_story: product.stamp leaves the safe zone of a story"
        ]
        priced = {"product": content["product"] | {"price": {"amount": "45.000"}}}
        assert content_problems(document, "product_story", priced) == []


def test_a_long_price_without_a_description_keeps_the_whole_width() -> None:
    """In the column beside the photo three faces did not draw sixteen characters (m-25382506)."""
    layout = next(c for c in load_library(3).companions if c.id == "product_square.side")
    where = {}
    for amount, ref in (("9.999.999", None), (LONGEST, None), ("45.000", "US$ 312.500,50")):
        blocks = _placed(layout.recipe["blocks"], _content(amount, ref))
        (price,) = (b for b in blocks for i in b.get("items") or [] if i["type"] == "price")
        where[amount] = price["box"][2]
    assert where == {"9.999.999": 0.375, LONGEST: 0.88, "45.000": 0.88}


def _old_style(split: str = "first_word", **face: Any) -> dict[str, Any]:
    """A style with no least sizes: library v1 and the ported ones."""
    document = _in("Anton", 400)
    document.pop("legibility")
    recipe = next(v.recipe for v in load_library(1).variants if v.id == "product_hero.side")
    document["recipes"] = {"product_hero": recipe}
    document["components"]["headline"]["split"] = split
    document["typography"]["display"].update(face)
    return document


def _titled(title: str) -> dict[str, Any]:
    return {"product": {"title": title}}


def test_an_old_style_measures_the_width_of_its_title() -> None:
    """The template shrinks each line to 40 % of its size and the gate refuses what is wider."""

    def problems(title: str, split: str = "first_word") -> list[str]:
        return content_problems(_old_style(split), "product_hero", _titled(title))

    assert problems("Torta de chocolate") == []
    (problem,) = problems(LONGER)
    assert problem.startswith(f"product_hero: product.title has {len(LONGER)} characters > ")
    # its own two lines are measured as they are; without them, as the style splits it
    assert problems("Torta de chocolate|con arequipe y fresas") == []
    assert problems("Torta de chocolate con arequipe y fresas")
    assert problems("Arepa rellena de queso criollo") == []
    assert problems("Arepa rellena de queso criollo", "none")
    # 1 % over by the sum of its letters, which draw closer together: never refused in vain
    assert problems("Comedor|mesa redonda tapizada lino") == []


def test_an_old_style_with_its_own_font_file_is_not_measured() -> None:
    document = _old_style(src="t/x/font.woff2")
    assert content_problems(document, "product_hero", _titled(LONGER)) == []


@pytest.mark.parametrize("name", ["full_photo", "half_photo", "framed_photo"])
def test_a_story_makes_room_for_a_tip_only_when_there_is_one(name: str) -> None:
    """m-25042550: the owner's tip is copied whole; a story without one stays as it was."""
    for version in (1, 2):
        assert "story.text" not in json.dumps([v.recipe for v in load_library(version).variants])
    recipe = next(v.recipe for v in load_library(3).variants if v.id == f"story.{name}")
    (stack,) = [b for b in recipe["blocks"] if b.get("items")]
    slots = [item["slot"] for item in stack["items"]]
    assert slots[slots.index("story.title") + 1] == "story.text"
    said = {"title": "Riego", "place": "@vivero"}

    def box(story: dict[str, str]) -> list[float]:
        (placed,) = [b for b in _placed(recipe["blocks"], {"story": story}) if b.get("items")]
        return placed["box"]

    assert box(said) == stack["box"]
    # with a tip or without it, the last line never sits against the ribbon
    for top, height in ((b[1], b[3]) for b in (stack["box"], stack["no_price_box"])):
        for ribbon in (b for b in recipe["blocks"] if b["type"] == "ticker"):
            assert (ribbon["box"][1] - top - height) * 1920 >= 44
    assert box({**said, "text": "Riega por la mañana."}) == stack["no_price_box"] != stack["box"]
