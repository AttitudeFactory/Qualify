"""m-25042544 (ADR 52 §2.2-§2.5): the brand style schemas, the versioned recipe library and font
list, the validator, the deterministic compile and the render gate. Synthetic data only. Offline."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from qualify_creative.brand_system import build_library
from qualify_creative.brand_system.compile import compile_to_v0
from qualify_creative.brand_system.library import (
    HERE,
    REQUIRED_GLYPHS,
    load_fonts,
    load_library,
)
from qualify_creative.brand_system.model_v1 import ProposalV1
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.render_gate import PieceReport, check_render
from qualify_creative.brand_system.schema import SCHEMAS, render_schema
from qualify_creative.brand_system.validator import (
    BrandContext,
    validate_ported_v0,
    validate_v1,
)

#: sha256 of every published version. A published file never changes: add vN+1 and its hash.
PUBLISHED = {
    "recipe_library.v1.json": "eb08ea4a3b1368a8397a8b78b56ec36d7bb4ec6c0814fa1a60f2f3e35db07974",
    "fonts.v1.json": "57019a4d6045ec901ce6f49b11bd0a888628c4ac36166707957da9c8cf8cc650",
}

BRAND = BrandContext(
    business_name="Panadería La Espiga Dorada",
    product_names=["Pan de queso", "Torta tres leches"],
    places=["Villa Ejemplo", "Avenida Central"],
    has_second_price=False,
    asset_ids={"pattern-1"},
)


def _proposal() -> dict[str, Any]:
    return {
        "id": "sample-navy",
        "name": "Azul horno",
        "style_family": "clásico cálido",
        "rationale": "Un azul profundo que deja ver bien el pan y el precio.",
        "colors": {
            "background": "#0b1f3a",
            "background_alt": "#10294a",
            "surface": "#fff6e0",
            "on_surface": "#0b1f3a",
            "ink": "#ffffff",
            "accent": "#ffd200",
            "on_accent": "#1a1a1a",
            "shadow": "#000000",
            "pop": "#2b5c99",
        },
        "typography": {
            "display": {"family": "Unbounded", "weight": 800},
            "body": {"family": "Archivo", "weight": 600},
            "label": {"family": "Archivo", "weight": 800, "uppercase": True},
        },
        "background": {"variant": "rays"},
        "components": {
            "tag": {"variant": "tilted_block"},
            "headline": {"variant": "two_tone_stacked"},
            "price": {"variant": "flag"},
            "stamp": {"variant": "circle_ring", "ink": "on_surface"},
            "ticker": {"ink": "on_accent"},
            "product_frame": {"variant": "disc"},
        },
        "tone": {
            "voice": "Cercano y sencillo, como en el mostrador.",
            "tags": {"product_hero": "Recién hecho", "story": "Ven a probar"},
            "ticker": ["Hecho con cariño"],
        },
        "recipes": {
            "product_hero": "product_hero.side",
            "product_alt": "product_hero.center",
            "hours": "hours.icon_corner",
            "story": "story.full_photo",
        },
    }


def _with(path: str, value: object, base: dict[str, Any] | None = None) -> dict[str, Any]:
    doc = copy.deepcopy(base if base is not None else _proposal())
    *parents, leaf = path.split(".")
    node: Any = doc
    for key in parents:
        node = node[int(key)] if isinstance(node, list) else node[key]
    node[int(leaf) if isinstance(node, list) else leaf] = value
    return doc


def _problems(raw: dict[str, Any], brand: BrandContext = BRAND) -> list[str]:
    document, problems = validate_v1(raw, brand)
    assert (document is None) == bool(problems)
    return problems


def _compile(proposal: ProposalV1) -> dict[str, Any]:
    return compile_to_v0(
        proposal,
        library_version=1,
        brand="Negocio de ejemplo",
        model="model-x",
        prompt_version="prompt-1",
        created_at="2026-01-01T00:00:00+00:00",
    )


def _ported() -> dict[str, Any]:
    """A hand-ported document: the compiled sample, which any tweak can then break."""
    return _compile(ProposalV1.model_validate(_proposal()))


# ------------------------------------------------------------------ versions and schemas
def test_a_published_version_is_never_edited_in_place() -> None:
    files = [*HERE.glob("recipe_library.v*.json"), *HERE.glob("fonts.v*.json")]
    assert {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files} == PUBLISHED


def test_the_library_is_what_the_builder_writes(tmp_path: Path) -> None:
    committed = (HERE / "recipe_library.v1.json").read_text("utf-8")
    assert build_library.build(1) == committed
    assert build_library.write(1, tmp_path).read_text("utf-8") == committed
    (tmp_path / "recipe_library.v1.json").write_text("{}", "utf-8")
    with pytest.raises(FileExistsError):
        build_library.write(1, tmp_path)


@pytest.mark.parametrize("name", list(SCHEMAS))
def test_the_committed_schema_is_the_model(name: str) -> None:
    assert (HERE / name).read_text("utf-8") == render_schema(name)


def test_every_font_is_free_and_covers_spanish() -> None:
    for name, family in load_fonts().families.items():
        assert family.license in ("OFL-1.1", "Apache-2.0"), name
        assert set(REQUIRED_GLYPHS) <= set(family.glyphs), name


def test_every_product_recipe_prints_the_price_from_its_slot() -> None:
    for variant in load_library().variants:
        prices = [
            item
            for block in variant.recipe["blocks"]
            for item in block.get("items", [])
            if item["type"] == "price"
        ]
        if variant.piece == "product_hero":
            assert prices == [{**prices[0], "slot": "product.price"}], variant.id
            assert "text" not in prices[0]
        else:
            assert not prices, variant.id


# ------------------------------------------------------------------ validator v1
def test_a_good_proposal_passes_with_every_library_recipe() -> None:
    assert _problems(_proposal()) == []
    for variant in load_library().variants:
        piece = variant.piece
        assert _problems(_with(f"recipes.{piece}", variant.id)) == [], variant.id


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("typography.display.family", "Comic Sans MS"),
        ("typography.display.weight", 100),
        ("background.variant", "fireworks"),
        ("background.opacity", 0.9),
        ("shapes", {"radius_px": 200}),
        ("colors.ink", "white"),
        ("components.price.variant", "sticker"),
    ],
)
def test_ranges_and_closed_lists(path: str, value: object) -> None:
    assert _problems(_with(path, value))


@pytest.mark.parametrize(
    "variant_id",
    ["product_hero.nope", "story.full_photo", "hours.icon_corner"],
)
def test_the_recipe_exists_and_matches_the_piece_format(variant_id: str) -> None:
    problems = _problems(_with("recipes.product_hero", variant_id))
    assert problems[0].startswith("recipe: product_hero")


def test_hours_is_the_only_optional_piece() -> None:
    raw = _proposal()
    del raw["recipes"]["hours"]
    assert _problems(raw) == []
    del raw["recipes"]["story"]
    assert "recipes missing: story" in _problems(raw)[0]


def test_small_text_needs_4_5_and_titles_3() -> None:
    # One ink, between 3:1 and 4.5:1 on both navy tones: enough for a title, not for body text.
    problems = _problems(_with("colors.ink", "#787878"))
    assert any(p.startswith("contrast: body: ink on background ") for p in problems)
    assert not any(p.startswith("contrast: headline:") for p in problems)
    # The same colour pair (3.66:1) under a tag (small) and under the price (large).
    grey = _with("colors.accent", "#666666", _with("colors.on_accent", "#000000"))
    problems = _problems(grey)
    assert any(p.startswith("contrast: tag:") for p in problems)
    assert not any(p.startswith("contrast: price:") for p in problems)


def test_every_tone_of_the_background_counts() -> None:
    problems = _problems(_with("colors.background_alt", "#f4f4f4"))
    assert any("ink on background_alt" in p for p in problems)
    solid = _with("background.variant", "solid", _with("colors.background_alt", "#f4f4f4"))
    assert _problems(solid) == []


def test_only_the_pairs_the_recipes_draw_are_checked() -> None:
    # A stamp that cannot be read only matters when a chosen recipe has a stamp.
    unreadable = _with("components.stamp.ink", "surface")
    assert any("contrast: stamp" in p for p in _problems(unreadable))
    unreadable["recipes"]["product_hero"] = "product_hero.center"
    unreadable["recipes"]["product_alt"] = "product_hero.center"
    unreadable["components"]["stamp"]["variant"] = "none"
    assert _problems(unreadable) == []


@pytest.mark.parametrize("variant", ["flag", "badge", "circle", "ticket", "plain"])
def test_the_style_may_bring_its_own_price_component_or_a_text_line(variant: str) -> None:
    assert _problems(_with("components.price.variant", variant)) == []


@pytest.mark.parametrize("copy_text", ["Solo $5.000", "2x1 hoy", "Desde COP", "A 3 USD"])
def test_the_model_never_writes_a_price(copy_text: str) -> None:
    assert any(p.startswith("price:") for p in _problems(_with("tone.ticker.0", copy_text)))
    assert any(
        p.startswith("price:") for p in _problems(_with("tone.tags.product_hero", copy_text))
    )


def test_a_price_component_has_no_field_for_a_value_or_a_second_currency() -> None:
    for extra in ("amount", "secondary", "text"):
        assert _problems(_with(f"components.price.{extra}", "6,50"))


def test_the_second_price_pair_is_checked_only_when_the_brand_has_one() -> None:
    pale = _with("colors.surface", "#0b1f3b", _with("colors.on_surface", "#ffffff"))
    pale["components"]["stamp"] = {"variant": "none"}
    assert _problems(pale) == []
    problems = _problems(pale, replace(BRAND, has_second_price=True))
    assert any(p.startswith("contrast: second price") for p in problems)


@pytest.mark.parametrize(
    ("text", "what"),
    [
        ("La Espiga… dorada", None),
        ("Panaderia la espiga dorada", "the business name"),
        ("Nuestro PAN DE QUESO", "a product"),
        ("En Villa Ejemplo", "a place"),
        ("#VillaEjemplo", "a place"),
    ],
)
def test_the_words_of_the_style_carry_no_business_fact(text: str, what: str | None) -> None:
    for path in ("tone.tags.product_hero", "tone.ticker.0"):
        problems = _problems(_with(path, text[:26]))
        if what is None:
            assert problems == []
        else:
            assert [p for p in problems if p.endswith(f"contains {what}")], problems


def test_only_assets_of_this_brand() -> None:
    own = _with("background", {"variant": "pattern", "image": "asset://pattern-1"})
    assert _problems(own) == []
    foreign = _with("background", {"variant": "pattern", "image": "asset://other-brand"})
    assert any(p.startswith("asset:") for p in _problems(foreign))
    for external in ("https://example.com/p.png", "photos/p.png", "data:image/png;base64,AA=="):
        assert _problems(_with("background", {"variant": "pattern", "image": external}))
    linked = _with("rationale", "Inspirado en https://example.com/estilo de otra marca.")
    assert any("external reference" in p for p in _problems(linked))


# ------------------------------------------------------------------ validator ported_v0
def test_a_ported_document_keeps_its_own_geometry() -> None:
    doc = _ported()
    doc["recipes"]["product_hero"]["blocks"][0]["box"] = [0.0, 0.0, 0.5, 0.5]
    system, problems = validate_ported_v0(doc, BRAND)
    assert problems == [] and system is not None


def test_a_ported_document_writes_no_amount_and_no_fact() -> None:
    doc = _ported()
    block = next(b for b in doc["recipes"]["product_hero"]["blocks"] if b["type"] == "text_stack")
    block["items"][0]["text"] = "¡Lleva 300 gramos!"
    assert validate_ported_v0(doc, BRAND)[1] == []
    for text, start in (("A $12.000", "price:"), ("Pan de queso", "copy:")):
        block["items"][0]["text"] = text
        assert any(p.startswith(start) for p in validate_ported_v0(doc, BRAND)[1])


@pytest.mark.parametrize("change", [{"slot": None}, {"slot": "product.title"}, {"text": "8 mil"}])
def test_a_ported_price_only_comes_from_the_catalog_slot(change: dict[str, Any]) -> None:
    doc = _ported()
    items = [i for b in doc["recipes"]["product_hero"]["blocks"] for i in b.get("items", [])]
    next(i for i in items if i["type"] == "price").update(change)
    assert any("catalog price slot" in p for p in validate_ported_v0(doc, BRAND)[1])


def test_a_brand_font_must_be_an_asset_that_covers_spanish() -> None:
    doc = _with("typography.display.src", "asset://font-1", _ported())
    full = replace(BRAND, font_glyphs={"font-1": REQUIRED_GLYPHS})
    assert validate_ported_v0(doc, full)[1] == []
    for brand in (BRAND, replace(BRAND, font_glyphs={"font-1": "abc"})):
        assert any(p.startswith("font: display") for p in validate_ported_v0(doc, brand)[1])
    assert validate_ported_v0(_with("typography.display.src", "f.woff2", _ported()), full)[1]


# ------------------------------------------------------------------ compile
def test_compile_is_deterministic_whatever_the_key_order() -> None:
    def flipped(node: object) -> object:
        if isinstance(node, dict):
            return {k: flipped(node[k]) for k in reversed(list(node))}
        return [flipped(x) for x in node] if isinstance(node, list) else node

    first = _compile(ProposalV1.model_validate(_proposal()))
    again = _compile(ProposalV1.model_validate(flipped(_proposal())))
    assert json.dumps(first) == json.dumps(again)
    BrandVisualSystem.model_validate(first)
    assert "{{tag}}" not in json.dumps(first)


def test_compiling_does_not_touch_the_library() -> None:
    before = load_library().model_dump_json()
    _compile(ProposalV1.model_validate(_proposal()))
    assert load_library().model_dump_json() == before


# ------------------------------------------------------------------ render gate
SENT = {"product_hero": True, "story": False}


def _report(piece: str, price: bool = False, scale: float = 1.0) -> PieceReport:
    return PieceReport(piece=piece, price_drawn=price, smallest_text_scale=scale)


def test_a_clean_render_passes() -> None:
    reports = [_report("product_hero", price=True, scale=0.85), _report("story")]
    assert check_render(reports, SENT) == []


@pytest.mark.parametrize(
    ("reports", "reason"),
    [
        ([_report("product_hero"), _report("story")], "product_hero: the price was not drawn"),
        (
            [_report("product_hero", price=True), _report("story", scale=0.82)],
            "story: a text block shrank to 0.82 < 0.85",
        ),
        ([_report("product_hero", price=True)], "story: no report"),
    ],
)
def test_a_broken_render_is_discarded_with_the_reason(
    reports: list[PieceReport], reason: str
) -> None:
    assert check_render(reports, SENT) == [f"render: {reason}"]


def test_nothing_drawn_is_not_a_pass() -> None:
    assert check_render([], {})
