"""The pure parts of the brand style generator (m-25042555): the request, the reading of the
answer, the logo's shape and the price table v12."""

from __future__ import annotations

import io
import json

import numpy as np
import pytest
from PIL import Image

from qualify_creative import logo_shape as ls
from qualify_creative.brand_system import proposals as bp
from qualify_creative.brand_system.library import LIBRARY_VERSION, load_library
from qualify_creative.pricing import JsonPricingTable

WINE, CREAM = (122, 20, 40), (250, 240, 220)


def _png(pixels: np.ndarray, mode: str = "RGB", fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(pixels.astype(np.uint8), mode).save(buffer, format=fmt)
    return buffer.getvalue()


def _flat(width: int, height: int, colour: tuple[int, int, int] = WINE) -> np.ndarray:
    return np.zeros((height, width, 3)) + np.array(colour)


def _alpha(data: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGBA"))[..., 3]


# --- the logo -----------------------------------------------------------------------------


def test_a_profile_photo_is_cut_to_the_circle_the_network_shows() -> None:
    busy = np.random.default_rng(7).integers(0, 255, (300, 300, 3))
    logo = ls.prepare_logo(_png(busy), from_profile=True)
    alpha = _alpha(logo.data)
    assert logo.shape == bp.LOGO_CIRCLE
    assert alpha[0, 0] == alpha[-1, -1] == 0 and alpha[150, 150] == 255 and alpha[150, 2] == 255
    assert abs((alpha > 127).mean() - np.pi / 4) < 0.01


def test_an_uploaded_square_is_cut_only_when_nothing_is_lost() -> None:
    flat = _flat(300, 300)
    flat[100:200, 100:200] = CREAM
    assert ls.prepare_logo(_png(flat), from_profile=False).shape == bp.LOGO_CIRCLE
    flat[5:40, 5:80] = CREAM  # something written in a corner
    whole = ls.prepare_logo(_png(flat), from_profile=False)
    assert whole.shape == bp.LOGO_OPAQUE and _alpha(whole.data).min() == 255


def test_a_wide_logo_and_a_transparent_one_are_left_whole() -> None:
    assert ls.prepare_logo(_png(_flat(400, 150)), from_profile=True).shape == bp.LOGO_OPAQUE
    clear = np.dstack([_flat(300, 300), np.zeros((300, 300))])
    clear[100:200, 100:200, 3] = 255
    logo = ls.prepare_logo(_png(clear, "RGBA"), from_profile=True)
    assert logo.shape == bp.LOGO_TRANSPARENT and _alpha(logo.data)[0, 0] == 0


@pytest.mark.parametrize("data", [b"", b"<svg xmlns='http://www.w3.org/2000/svg'/>"])
def test_what_is_not_a_picture_is_refused(data: bytes) -> None:
    with pytest.raises(ls.ImageUnreadable):
        ls.prepare_logo(data, from_profile=False)
    with pytest.raises(ls.ImageUnreadable):
        ls.image_size(data)
    assert ls.image_type(data) is None


def test_a_white_logo_is_shown_over_dark() -> None:
    clear = np.dstack([_flat(200, 200, (255, 255, 255)), np.zeros((200, 200))])
    clear[60:140, 60:140, 3] = 255
    seen = np.asarray(Image.open(io.BytesIO(ls.small_jpeg(_png(clear, "RGBA"), 100))))
    assert seen[0, 0].max() < 80 and seen[50, 50].min() > 240


def test_small_jpeg_keeps_the_sides_asked_for() -> None:
    photo = _png(_flat(3000, 2000), fmt="JPEG")
    assert ls.image_size(ls.small_jpeg(photo, 1350)) == (1350, 900)
    assert ls.image_size(ls.small_jpeg(photo, 100)) == (100, 67)


# --- the answer ---------------------------------------------------------------------------


def _p(n: int) -> str:
    return json.dumps({"id": f"p-{n}", "name": f"P{n}", "note": "a } and a ] and , inside"})


def test_an_answer_gives_its_proposals_in_order_and_no_more_than_asked() -> None:
    raw = f'```json\n{{"proposals": [{", ".join(_p(n) for n in range(5))}]}}\n```'
    assert [p["id"] for p in bp.split_proposals(raw, wanted=4)] == ["p-0", "p-1", "p-2", "p-3"]


def test_a_broken_proposal_does_not_take_the_others() -> None:
    raw = f'{{"proposals": [{_p(0)}, {{"id": "p-1", "name": "x" "y"}}, {_p(2)}]}}'
    assert [p and p["id"] for p in bp.split_proposals(raw, wanted=4)] == ["p-0", None, "p-2"]


def test_a_cut_answer_gives_what_arrived_whole() -> None:
    raw = f'{{"proposals": [{_p(0)}, {_p(1)}, {_p(2)[:20]}'
    assert [p and p["id"] for p in bp.split_proposals(raw, wanted=4)] == ["p-0", "p-1", None]


@pytest.mark.parametrize("raw", ["", "No puedo ayudarte con eso.", '{"proposals": []}'])
def test_an_answer_without_proposals(raw: str) -> None:
    assert bp.split_proposals(raw, wanted=4) == []


# --- the request --------------------------------------------------------------------------


def _text(**changes: object) -> str:
    request = {"wanted": 4, "library_version": 1, "logo": bp.LOGO_CIRCLE, "cutout": False}
    return bp.proposals_text({"nombre": "Panadería El Trigal"}, **{**request, **changes})


def test_the_request_offers_only_what_can_be_drawn() -> None:
    plain, cut = _text(), _text(cutout=True)
    assert "cutout_glow" not in plain and "cutout_glow" in cut
    assert "hours.icon_corner" not in plain and "story.half_photo" in plain
    assert "pattern" not in plain.split("variantes de fondo")[1].split(")")[0]
    assert '"plain|on_badge"' in plain and '"plain|on_badge"' not in _text(logo=bp.LOGO_OPAQUE)
    assert "[p1, p2, p3, p4]" in plain and "[p1, p2]" in _text(wanted=2)


def test_the_request_takes_the_room_for_a_price_from_the_check_that_discards() -> None:
    asked = _text(library_version=LIBRARY_VERSION, price="10.000.000")
    for variant in load_library(LIBRARY_VERSION).variants:
        if variant.piece != "product_hero":
            continue
        prices = [i for b in variant.recipe["blocks"] for i in b.get("items") or []]
        most = next(i["max_chars"] for i in prices if i["type"] == "price")
        assert f"{variant.id}, hasta {most}" in asked
    assert "tiene 10. No uses product_hero.side en" in asked
    assert "Cabe en todas." in _text(library_version=LIBRARY_VERSION, price="5.000")
    assert "Caracteres de precio" not in _text(library_version=LIBRARY_VERSION)


def test_the_third_piece_is_the_story_of_a_product_and_its_room_is_the_one_of_the_library() -> None:
    asked = _text(library_version=LIBRARY_VERSION)
    rooms = bp.story_photos(LIBRARY_VERSION)
    assert rooms == {
        "product_hero.side": (864, 701),  # its box leaves the canvas on the right
        "product_hero.center": (907, 749),
        "product_hero.title_top": (907, 695),
    }
    assert all(f"{recipe}, {w}x{h}" in asked for recipe, (w, h) in rooms.items())
    assert "tags.story" in asked and '"product_story":' not in asked  # it is not chosen
    # without a price or a description the photo takes their place
    alone = bp.story_photos(LIBRARY_VERSION, alone=True)
    assert alone["product_hero.side"] == (950, 1075) and alone["product_hero.center"] == (907, 749)
    bare = _text(library_version=LIBRARY_VERSION, photo_alone=True)
    assert "product_hero.side, 950x1075" in bare and "864x701" not in bare
    # the recipe the proposal chooses is drawn too, with the photo filling its place
    assert "story.full_photo, 1080x989; story.half_photo, 1080x931" in asked


def test_a_tag_is_only_asked_for_where_a_recipe_draws_it() -> None:
    asked = _text(library_version=LIBRARY_VERSION)
    assert (
        "con product_hero.center en product_hero, no escribas `tags` de product_hero ni de story; "
        "con product_hero.center en product_alt, no escribas `tags` de product_alt."
    ) in asked
    for recipe in ("side", "title_top"):
        assert f"con product_hero.{recipe} en" not in asked


@pytest.mark.parametrize("version", [1, 2, 3])
def test_a_tag_is_drawn_only_over_the_name_of_a_product(version: int) -> None:
    """«Tu almuerzo para llevar» over «Un consejo para tu casa» misleads (m-25042555): an idea, a
    tip and a story led by a photo have no tag in any format. What is published stays."""
    library = load_library(version)
    layouts = (*library.variants, *library.companions)
    unnamed = [v for v in layouts if v.piece.startswith(("idea", "story"))]
    assert {bp.draws_tag(v.recipe) for v in unnamed} == {version < 3}
    if version == 3:
        assert {v.format for v in unnamed} == {"1:1", "4:5", "9:16"}
        ribbons = [b for v in unnamed for b in v.recipe["blocks"] if b["type"] == "ticker"]
        assert len(ribbons) == 5  # the ribbon describes the business: it stays


def test_the_request_says_what_was_already_shown() -> None:
    assert "ya vio" not in _text()
    assert "Clásico marino" in _text(seen=[{"nombre": "Clásico marino"}])


# --- the price ----------------------------------------------------------------------------


def test_v12_only_adds_the_cap_of_a_round() -> None:
    old, new = JsonPricingTable("v11")._entries, JsonPricingTable("v12")._entries
    added = dict(new["claude-opus-5-5"])
    assert str(added.pop("per_brand_style_round_max")) == "0.50"
    assert {**new, "claude-opus-5-5": added} == old


def test_the_request_says_how_each_part_is_painted_and_shares_out_the_recipes() -> None:
    assert bp.PROPOSALS_PROMPT_VERSION == "estilo-marca-v7"
    assert "se pinta con su `fill`, no con su `ink`" in bp.SYSTEM
    assert "≥ 4,5:1 con outline_second" in bp.SYSTEM
    assert "Es mejor no poner etiqueta" in bp.SYSTEM and "Pide la tuya" in bp.SYSTEM
    text = _text()
    assert "usa las 3 antes de repetir una" in text
    assert "una distinta en cada propuesta" in _text(wanted=3)


def test_a_family_whose_price_digits_touch_is_not_offered() -> None:
    offered = [line for line in _text().splitlines() if line.startswith("- ")]
    assert not any(line.startswith("- Anton:") for line in offered)
    assert any(line.startswith("- Bebas Neue:") for line in offered)
