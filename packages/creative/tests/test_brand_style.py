"""m-25042544 (ADR 52 §2.2-§2.5): the brand style schemas, the versioned recipe library and font
list, the validator, the deterministic compile and the render gate. Synthetic data only. Offline."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any, get_args

import pytest

from qualify_creative.brand_system import build_library
from qualify_creative.brand_system.compile import compile_to_v0, recipe_variants
from qualify_creative.brand_system.library import (
    HERE,
    LIBRARY_VERSION,
    REQUIRED_GLYPHS,
    Companion,
    Variant,
    load_fonts,
    load_library,
)
from qualify_creative.brand_system.model_v1 import BackgroundVariant, ProposalV1
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem, Legibility
from qualify_creative.brand_system.render_gate import PieceReport, check_render
from qualify_creative.brand_system.schema import SCHEMAS, render_schema
from qualify_creative.brand_system.validator import (
    BrandContext,
    validate_ported_v0,
    validate_v1,
)

#: sha256 of every published version. A published file never changes: add vN+1 and its hash.
PUBLISHED = {
    "recipe_library.v1.json": "85d23448e6d4793e233a51b051f6f8fde7f53f641821b2d740b761e3994dc022",
    "recipe_library.v2.json": "5eb6b120d58432b65fafb497c31cc6e75e542e21ea7d1504df5a9eb4148c9c7a",
    "recipe_library.v3.json": "ebe139227a8503a60673ac6db0ec4609e38a18e0efe64abb3d4aab6c873025ba",
    "fonts.v1.json": "57019a4d6045ec901ce6f49b11bd0a888628c4ac36166707957da9c8cf8cc650",
}

FIXTURES = Path(__file__).parent / "fixtures"
BRAND = BrandContext(
    business_name="Panadería La Espiga Dorada",
    product_names=["Pan de queso", "Torta tres leches"],
    places=["Villa Ejemplo", "Avenida Central"],
    has_second_price=False,
    image_ids={"pattern-1"},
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


@pytest.mark.parametrize("version", [1, 2])
def test_the_library_is_what_the_builder_writes(version: int, tmp_path: Path) -> None:
    committed = (HERE / f"recipe_library.v{version}.json").read_text("utf-8")
    assert build_library.build(version) == committed
    assert build_library.write(version, tmp_path).read_text("utf-8") == committed
    (tmp_path / f"recipe_library.v{version}.json").write_text("{}", "utf-8")
    with pytest.raises(FileExistsError):
        build_library.write(version, tmp_path)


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


def test_an_outlined_title_needs_what_small_text_needs() -> None:
    # 3.66:1 on the navy tones: enough for a filled title, not for a contour
    grey = _with("colors.pop", "#787878", _with("components.headline.second_color", "pop"))
    filled = _with("components.headline.variant", "two_tone_stacked", grey)
    assert not any("headline" in p for p in _problems(filled))
    outline = _with("components.headline.variant", "outline_second", grey)
    assert any(p.startswith("contrast: headline outline: pop on ") for p in _problems(outline))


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


@pytest.mark.parametrize("copy_text", ["¿Lo ves?", "Te ves feliz"])
def test_the_verb_ves_is_not_a_currency(copy_text: str) -> None:
    for path in ("tone.tags.product_hero", "tone.ticker.0"):
        assert _problems(_with(path, copy_text)) == []


def test_ves_next_to_a_figure_is_still_a_price() -> None:
    for path in ("tone.tags.product_hero", "tone.ticker.0"):
        assert any(p.startswith("price:") for p in _problems(_with(path, "5 ves")))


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


@pytest.mark.parametrize("slot", ["product.price", "product.price_ref", "product.price.secondary"])
def test_only_a_price_item_reads_a_price_slot(slot: str) -> None:
    doc = _ported()
    items = [i for b in doc["recipes"]["product_hero"]["blocks"] for i in b.get("items", [])]
    next(i for i in items if i["type"] == "body")["slot"] = slot
    assert any("only a price item" in p for p in validate_ported_v0(doc, BRAND)[1])
    doc = _ported()
    doc["recipes"]["story"]["blocks"][0]["slot"] = slot
    assert any("only a price item" in p for p in validate_ported_v0(doc, BRAND)[1])


def test_the_second_currency_has_its_own_slot_and_its_contrast_pair() -> None:
    doc = _ported()
    doc["colors"].update(surface="#0b1f3b", on_surface="#ffffff")
    doc["components"]["stamp"]["variant"] = "none"
    assert validate_ported_v0(doc, BRAND)[1] == []
    items = [i for b in doc["recipes"]["product_hero"]["blocks"] for i in b.get("items", [])]
    next(i for i in items if i["type"] == "price")["slot"] = "product.price_ref"
    problems = validate_ported_v0(doc, BRAND)[1]
    assert problems and all(p.startswith("contrast: second price") for p in problems)


@pytest.mark.parametrize(
    "text",
    [
        "Solo cinco mil pesos",
        "Solo 8 mil",
        "12000 pesos",
        "5 dólares",
        "Diez bolívares",
        "S/ 10",
        "Envío GRATIS",
        "A mil",
        "Un millón",
    ],
)
def test_no_price_in_words_either(text: str) -> None:
    for path in ("tone.ticker.0", "tone.tags.product_hero"):
        assert any(p.startswith("price:") for p in _problems(_with(path, text)))
    doc = _ported()
    doc["components"]["ticker"]["separator"] = "✦"
    block = next(b for b in doc["recipes"]["product_hero"]["blocks"] if b["type"] == "text_stack")
    block["items"][0]["text"] = text
    assert any(p.startswith("price:") for p in validate_ported_v0(doc, BRAND)[1])


def test_a_long_plain_number_is_refused_in_ported_text_and_plain_words_pass() -> None:
    doc = _ported()
    block = next(b for b in doc["recipes"]["product_hero"]["blocks"] if b["type"] == "text_stack")
    block["items"][0]["text"] = "Lleva 12000"
    assert any(p.startswith("price:") for p in validate_ported_v0(doc, BRAND)[1])
    assert _problems(_with("tone.ticker.0", "Mil sabores para ti")) == []


@pytest.mark.parametrize(
    ("piece", "variant_id"),
    [
        ("product_hero", "product_hero.side"),
        ("product_alt", "product_hero.title_top"),
    ],
)
def test_a_style_without_tags_is_valid(piece: str, variant_id: str) -> None:
    raw = _with(f"recipes.{piece}", variant_id, _with("tone.tags", {}))
    assert _problems(raw) == validate_v1(raw, BRAND, library_version=2)[1] == []
    raw["components"]["tag"] = {"variant": "plain", "fill": "background", "ink": "ink"}
    assert any(p.startswith("contrast: tag:") for p in _problems(raw))  # painted with its `fill`


# ------------------------------------------------------------------ text over photos
@pytest.mark.parametrize("variant", ["plain", "outline", "underline"])
def test_every_story_recipe_keeps_text_readable_over_its_photo(variant: str) -> None:
    for recipe in load_library().variants:
        if recipe.piece == "story":
            raw = _with("recipes.story", recipe.id, _with("components.tag.variant", variant))
            assert _problems(raw) == [], recipe.id


@pytest.mark.parametrize(
    "veil",
    [
        [],
        [
            {"color": "background", "alpha": 0, "at": 42},
            {"color": "background", "alpha": 0.82, "at": 58},
        ],
    ],
)
def test_text_over_a_thin_veil_is_rejected(veil: list[dict]) -> None:
    doc = _ported()
    doc["recipes"]["story"]["blocks"][0]["veil"] = veil
    problems = validate_ported_v0(doc, BRAND)[1]
    assert any("text over a photo" in p for p in problems), problems


def test_text_over_a_veil_is_checked_against_the_veil_colour() -> None:
    doc = _ported()
    doc["recipes"]["story"]["blocks"][0]["veil"] = [{"color": "ink", "alpha": 0.9, "at": 0}]
    problems = validate_ported_v0(doc, BRAND)[1]
    assert any("ink on the veil of recipes.story = 1.00" in p for p in problems), problems


def test_a_brand_font_must_be_an_asset_that_covers_spanish() -> None:
    doc = _with("typography.display.src", "asset://font-1", _ported())
    full = replace(BRAND, font_glyphs={"font-1": REQUIRED_GLYPHS})
    assert validate_ported_v0(doc, full)[1] == []
    for brand in (BRAND, replace(BRAND, font_glyphs={"font-1": "abc"})):
        assert any(p.startswith("font: display") for p in validate_ported_v0(doc, brand)[1])
    assert validate_ported_v0(_with("typography.display.src", "f.woff2", _ported()), full)[1]


def test_an_asset_id_only_serves_its_own_kind() -> None:
    brand = replace(BRAND, font_glyphs={"font-1": REQUIRED_GLYPHS})
    as_pattern = _with("background", {"variant": "pattern", "image": "asset://font-1"})
    assert any(p.startswith("asset:") for p in _problems(as_pattern, brand))
    as_font = _with("typography.display.src", "asset://pattern-1", _ported())
    assert any(p.startswith("asset:") for p in validate_ported_v0(as_font, brand)[1])
    in_words = _with("name", "asset://pattern-1")
    assert any(p.startswith("asset:") for p in _problems(in_words, brand))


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


def _golden(library_version: int) -> dict[str, Any]:
    """The sample through every branch of ``compile_to_v0``."""

    def compiled(background: dict[str, Any]) -> dict[str, Any]:
        proposal = ProposalV1.model_validate(_with("background", background))
        return compile_to_v0(
            proposal,
            library_version=library_version,
            brand="Negocio de ejemplo",
            model="model-x",
            prompt_version="prompt-1",
            created_at="2026-01-01T00:00:00+00:00",
        )

    variants = [{"variant": v} for v in get_args(BackgroundVariant)]
    variants.append({"variant": "pattern", "image": "asset://pattern-1"})
    return {
        "document": compiled({"variant": "rays_rings"}),
        "backgrounds": [compiled(choice)["background"] for choice in variants],
    }


@pytest.mark.parametrize("library_version", [1, 2, 3])
def test_a_compiled_sample_never_changes_for_a_library_version(library_version: int) -> None:
    """Hard-coded values of ``compile_to_v0`` are part of what a stored version looks like:
    a change needs a new library version and a new snapshot, never an edit of this one."""
    path = FIXTURES / f"brand_style_compiled.library_v{library_version}.json"
    assert _golden(library_version) == json.loads(path.read_text("utf-8"))


def test_compiling_does_not_touch_the_library() -> None:
    before = load_library().model_dump_json()
    _compile(ProposalV1.model_validate(_proposal()))
    assert load_library().model_dump_json() == before


# ------------------------------------------------------------------ library v2 (m-25382003)
@pytest.mark.parametrize("version", [2, 3])
def test_a_version_keeps_every_id_of_v1_so_a_written_proposal_stays_valid(version: int) -> None:
    v1, new = load_library(1), load_library(version)
    assert LIBRARY_VERSION == 3
    assert [(v.id, v.piece, v.format, v.requires) for v in v1.variants] == [
        (v.id, v.piece, v.format, v.requires) for v in new.variants
    ]


def test_only_a_library_with_rules_writes_them_and_a_ported_style_has_none() -> None:
    proposal = ProposalV1.model_validate(_proposal())
    meta = {"brand": "B", "model": "m", "prompt_version": "p", "created_at": "x"}
    assert "legibility" not in compile_to_v0(proposal, library_version=1, **meta)
    new = BrandVisualSystem.model_validate(compile_to_v0(proposal, library_version=2, **meta))
    assert new.legibility == Legibility(
        min_text_px=30,
        logo_backing=True,
        contain_cutout=True,
        contain_logo=True,
        balance_title=True,
        flat_dark_text=True,
        outline_min_px=120,
        outline_min_contrast=7,
    )
    assert BrandVisualSystem.model_validate(_ported()).legibility is None


def _apart(a: list[float], b: list[float]) -> bool:
    return a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]


JUDGED = [
    pytest.param(layout, id=f"v{version}-{layout.id}")
    for version in (2, 3)
    for layout in (*load_library(version).variants, *load_library(version).companions)
]


@pytest.mark.parametrize("variant", JUDGED)
def test_a_layout_declares_no_text_on_the_logo_nor_on_the_product(
    variant: Variant | Companion,
) -> None:
    blocks = variant.recipe["blocks"]
    texts = [b["box"] for b in blocks if b["type"] in ("text_stack", "ticker")]
    keep = [b["box"] for b in blocks if b["type"] in ("logo", "product")]
    keep += [b["box"] for b in blocks if b["type"] == "photo" and not b.get("text_over")]
    for text in texts:
        for box in keep:
            assert _apart(text, box), (variant.id, text, box)


@pytest.mark.parametrize("version", [2, 3])
def test_stories_declare_logo_and_texts_inside_the_safe_zone(version: int) -> None:
    library = load_library(version)
    assert library.layout is not None
    top, bottom = (y / 1920 for y in library.layout.story_safe_y)
    for variant in (*library.variants, *library.companions):
        if variant.format == "9:16":
            for block in variant.recipe["blocks"]:
                if block["type"] in ("logo", "text_stack", "ticker"):
                    _, y, w, h = block["box"]
                    h = w * 1080 / 1920 if block["type"] == "logo" else h
                    assert y >= top and y + h <= bottom, (variant.id, block["type"])


# ------------------------------------------------------------------ library v3 (m-25382506)
FORMATS = {
    "product_square": "1:1",
    "product_story": "9:16",
    "idea": "4:5",
    "idea_square": "1:1",
    "idea_photo": "4:5",
    "idea_photo_square": "1:1",
}


def _compiled(version: int, **recipes: str) -> tuple[BrandVisualSystem, dict[str, str]]:
    raw = _proposal()
    raw["recipes"] |= recipes
    proposal = ProposalV1.model_validate(raw)
    meta = {"brand": "B", "model": "m", "prompt_version": "p", "created_at": "x"}
    document = compile_to_v0(proposal, library_version=version, **meta)
    return BrandVisualSystem.model_validate(document), recipe_variants(proposal, version)


@pytest.mark.parametrize("family", ["side", "center", "title_top"])
@pytest.mark.parametrize("story", ["full_photo", "half_photo", "framed_photo"])
def test_every_v3_style_draws_the_formats_nobody_chose(family: str, story: str) -> None:
    chosen = {"product_hero": f"product_hero.{family}", "story": f"story.{story}"}
    system, variants = _compiled(3, **chosen)
    assert {name: system.recipes[name].format for name in FORMATS} == FORMATS
    for name in FORMATS:
        assert variants[name] == f"{name}.{story if name.startswith('idea_photo') else family}"
    assert set(variants) == set(system.recipes)


@pytest.mark.parametrize("version", [1, 2])
def test_a_style_saved_with_an_older_library_gets_no_new_piece(version: int) -> None:
    system, variants = _compiled(version)
    assert set(system.recipes) == set(variants) == set(_proposal()["recipes"])
    assert "whole_photo" not in (load_library(version).legibility or Legibility()).model_fields_set


def test_v3_draws_a_photo_whole_and_no_product_carries_the_same_label_as_every_other() -> None:
    library = load_library(3)
    assert library.legibility is not None and library.legibility.whole_photo
    for layout in (*library.variants, *library.companions):
        assert "{{tag}}" not in json.dumps(layout.recipe), layout.id


def test_a_v3_story_has_its_words_on_top_and_its_photo_down_to_the_end() -> None:
    """No half circle left with nothing on it, no colour over the photo, no empty end."""
    library = load_library(3)
    stories = [x for x in (*library.variants, *library.companions) if x.format == "9:16"]
    assert len(stories) == 6
    for story in stories:
        blocks = story.recipe["blocks"]
        assert not [b for b in blocks if b["type"] == "sun"], story.id
        (photo,) = (b for b in blocks if b["type"] in ("photo", "product"))
        top, bottom = photo["box"][1], photo["box"][1] + photo["box"][3]
        assert bottom >= 0.9, story.id
        assert all(b["box"][1] + b["box"][3] <= top for b in blocks if b["type"] == "text_stack")
        clear = [v["at"] / 100 for v in photo.get("veil") or [] if v["alpha"] == 0]
        assert not clear or min(at for at in clear if at > top) - top <= 0.06, story.id


def test_a_v3_product_with_only_its_title_takes_the_room_of_the_rest() -> None:
    """No price and no description left a small photo beside half an empty image (m-25382506)."""
    library = load_library(3)
    pieces = ("product_hero", "product_square", "product_story")
    for layout in (*library.variants, *library.companions):
        family = layout.id.partition(".")[2]
        if layout.piece not in pieces or family == "center":  # its photo is already above
            continue
        blocks = layout.recipe["blocks"]
        (product,) = (b for b in blocks if b["type"] == "product")
        x, y, w, h = product["alone_box"]
        assert w * h >= 1.4 * product["box"][2] * product["box"][3], layout.id
        assert x + w / 2 == pytest.approx(0.5), layout.id
        (title,) = (b for b in blocks if any(i["type"] == "headline" for i in b.get("items") or []))
        keep = [b["box"] for b in blocks if b["type"] in ("ticker", "logo")]
        keep += [title["box"], title["wide_logo_box"]]
        assert all(_apart(product["alone_box"], box) for box in keep), layout.id
        prices = [i for b in blocks for i in b.get("items") or [] if i["type"] == "price"]
        assert layout.id == "product_hero.side" or prices[0]["grow_to"] >= 1.5 * prices[0]["size"]


def test_a_v3_photo_takes_the_room_of_a_missing_price_or_description() -> None:
    """In 4:5 a 3:4 photo is about half as wide as the canvas (m-25382506)."""
    library = load_library(3)
    for layout in (*library.variants, *library.companions):
        if layout.piece not in ("product_hero", "product_square"):
            continue
        height = {"4:5": 1350, "1:1": 1080}[layout.format]
        blocks = layout.recipe["blocks"]
        (product,) = (b for b in blocks if b["type"] == "product")
        for case in ("no_price_box", "no_text_box", "alone_box"):
            at = {id(b): b.get(case) or b["box"] for b in blocks}
            _, _, w, h = box = at[id(product)]
            wide = min(w, h * height / 1080 * 3 / 4)
            if layout.format == "4:5":
                least = {"side": 0.45, "center": 0.5, "title_top": 0.48}[
                    layout.id.partition(".")[2]
                ]
                assert wide >= least, (layout.id, case)
            assert h > 1.1 * product["box"][3], (layout.id, case)
            missing = {"no_price_box": "price", "no_text_box": "body"}.get(case)
            for block in blocks:
                left = [i for i in block.get("items") or [] if i["type"] != missing]
                if case == "alone_box":
                    left = [i for i in left if i["type"] not in ("price", "body")]
                if left or block["type"] in ("logo", "ticker"):
                    assert _apart(box, at[id(block)]), (layout.id, case, block["type"])


def test_a_v3_photo_taller_than_its_frame_keeps_its_top() -> None:
    library = load_library(3)
    photos = [
        block
        for layout in (*library.variants, *library.companions)
        for block in layout.recipe.get("blocks", [])
        if block["type"] == "photo"
    ]
    assert len(photos) >= 9 and all(block["focus"] == [0.5, 0.2] for block in photos)


def test_only_v3_changes_how_a_title_and_a_price_are_drawn() -> None:
    new = {"title_lines", "min_title_px", "clean_title_shadow"}
    assert load_library(3).legibility.model_dump(include=new) == {
        "title_lines": 4,
        "min_title_px": 44,
        "clean_title_shadow": True,
    }
    for version in (1, 2):
        library = load_library(version)
        assert not new & (library.legibility or Legibility()).model_fields_set
        drawn = json.dumps([v.recipe for v in library.variants])
        assert "grow_to" not in drawn and "alone_box" not in drawn


def test_only_v3_asks_how_large_a_text_reads_and_settles_a_drawn_piece() -> None:
    """m-25042555, before the first style was saved with v3: older ones keep every pixel."""
    new = {
        "min_body_px": 38,
        "min_code_px": 34,
        "digit_air": 0.03,
        "clean_ground": True,
        "quiet_dots": True,
    }
    assert load_library(3).legibility.model_dump(include=set(new)) == new
    for version in (1, 2):
        library = load_library(version)
        assert not set(new) & (library.legibility or Legibility()).model_fields_set
        drawn = json.dumps([v.recipe for v in library.variants])
        assert '"rise"' not in drawn and '"fill"' not in drawn


def test_no_v3_layout_asks_for_a_description_under_the_least_one() -> None:
    library = load_library(3)
    sizes = {
        (layout.id, item.get("size"))
        for layout in (*library.variants, *library.companions)
        for block in layout.recipe.get("blocks", [])
        for item in block.get("items") or []
        if item["type"] == "body" and item.get("slot") == "product.description"
    }
    assert len(sizes) >= 9 and all(size >= library.legibility.min_body_px for _, size in sizes)


def test_a_companion_takes_the_longest_price_since_there_is_no_other_layout_to_go_to() -> None:
    for layout in load_library(3).companions:
        items = [i for b in layout.recipe["blocks"] for i in b.get("items") or []]
        prices = [i for i in items if i["type"] == "price"]
        assert len(prices) == layout.piece.startswith("product")
        assert all((i["max_chars"], i["max_ref_chars"]) == (16, 14) for i in prices)


def test_the_new_pieces_ask_the_validator_for_no_colour_v2_did_not_ask_for() -> None:
    """A style that was accepted is not refused for a piece nobody chose."""
    for path, value in (("colors.ink", "#33506f"), ("colors.accent", "#2b4a70")):
        old, new = (
            validate_v1(_with(path, value), BRAND, library_version=version)[1] for version in (2, 3)
        )
        # «contrast: note: ink on background = 1.98 < 4.5»: the pair, whatever text and piece
        pairs = [
            {re.sub(r"recipes\.\w+", "a photo", p.split(": ")[-1]) for p in problems}
            for problems in (old, new)
        ]
        assert pairs[1] and pairs[1] <= pairs[0]


# ------------------------------------------------------------------ render gate
SENT = {"product_hero": True, "story": False}


def _layout(*texts: dict[str, Any], **changes: Any) -> dict[str, Any]:
    clean = {"item": "headline", "box": (75, 300, 700, 200), "px": 90.0}
    zero = {"on_logo": 0.0, "on_product": 0.0, "crossed": 0.0, "cut": 0.0}
    return {
        "logo": (850, 280, 150, 150),
        "product": (500, 600, 500, 500),
        "cutout": None,
        "photo": None,
        "smallest_text_px": 36.0,
        "texts": [{**zero, **clean, **t} for t in (texts or ({},))],
        "overlaps": [],
        "ornaments": [],
        **changes,
    }


def _report(
    piece: str, price: bool = False, scale: float = 1.0, layout: dict | None = None
) -> PieceReport:
    return PieceReport(
        piece=piece,
        price_drawn=price,
        smallest_text_scale=scale,
        format="9:16" if piece == "story" else "4:5",
        layout=layout or _layout(),
    )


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


@pytest.mark.parametrize(
    ("layout", "reason"),
    [
        (_layout({"on_logo": 0.02}), "the headline covers 2.0% of the logo"),
        (_layout({"item": "ticker", "on_logo": 0.02}), "the ticker covers 2.0% of the logo"),
        (
            _layout({"on_product": 0.05, "crossed": 0.14}),
            "the headline crosses the product (5.0% of it, 14.0% of the text)",
        ),
        # a little label can sit whole on the product and cover almost none of it
        (
            _layout({"item": "tag", "on_product": 0.002, "crossed": 1.0}),
            "the tag crosses the product (0.2% of it, 100.0% of the text)",
        ),
        (
            _layout({"item": "stamp", "on_product": 0.12, "crossed": 0.8}),
            "the stamp covers 12.0% of the product",
        ),
        (_layout(smallest_text_px=22.0), "a text of 22 px < 30"),
        (_layout({"px": 41.6}), "a title of 41.6 px < 44"),
        (
            _layout(reading=[{"item": "text", "px": 30.1}, {"item": "code", "px": 34.0}]),
            "a description that reads as 30.1 px < 38",
        ),
        (
            _layout(reading=[{"item": "text", "px": 38.0}, {"item": "code", "px": 21.5}]),
            "a currency that reads as 21.5 px < 34",
        ),
        (_layout({"item": "body"}), "how large the description reads was not measured"),
        (_layout(logo=(850, 200, 150, 150)), "the logo leaves the safe zone of a story"),
        (
            _layout({"box": (75, 1400, 700, 200)}),
            "the headline leaves the safe zone of a story",
        ),
        (
            _layout(photo={"box": (0, 0, 1080, 1920), "clear": 0.26}),
            "only 26% of the photo is in sight < 45%",
        ),
        (
            _layout({"contrast": 2.4}),
            "the headline has contrast 2.40 < 3.0 over the photo",
        ),
        (
            _layout(overlaps=[{"text": "tag", "over": "headline line 1", "px": 9.5}]),
            "the tag and the headline line 1 meet by 9.5 px",
        ),
        (
            _layout(ornaments=[{"box": (400, 900, 60, 60), "touches": ["price"]}]),
            "an ornament touches the price",
        ),
        (
            _layout({"item": "price", "cut": 0.004}),
            "0.4% of the letters of the price are cut",
        ),
        (
            _layout(cutout={"box": (500, 600, 500, 500), "hidden": 0.02}),
            "2.0% of the product is not seen",
        ),
        (_layout({"outline": {"px": 62.0, "contrast": 11.0}}), "an outline of 62 px < 120"),
        (
            _layout({"outline": {"px": 130.0, "contrast": 5.8}}),
            "an outline has contrast 5.80 < 7",
        ),
        (
            _layout({"item": "note", "contrast": 3.4}),
            "the note has contrast 3.40 < 4.5 over the photo",
        ),
    ],
)
def test_a_text_drawn_where_it_must_not_be_is_discarded(layout: dict, reason: str) -> None:
    assert check_render([_report("story", layout=layout)], {"story": False}) == [
        f"render: story: {reason}"
    ]


def test_the_gate_accepts_a_touch_a_stamp_on_the_rim_and_a_legible_photo() -> None:
    fine = _layout(
        {"on_logo": 0.005, "on_product": 0.003, "crossed": 0.005},
        {"item": "stamp", "on_product": 0.08, "crossed": 0.9},
        {"contrast": 3.0},
        {"item": "note", "contrast": 4.5},
        {"outline": {"px": 120.0, "contrast": 7.0}},
        photo={"box": (0, 0, 1080, 1382), "clear": 0.45},
        cutout={"box": (500, 600, 500, 500), "hidden": 0.01},
    )
    assert check_render([_report("story", layout=fine)], {"story": False}) == []


def test_the_safe_zone_is_only_for_stories() -> None:
    high = _layout({"box": (75, 60, 700, 200)}, logo=(850, 40, 150, 150))
    report = _report("product_hero", price=True, layout=high)
    assert check_render([report], {"product_hero": True}) == []


def test_a_layout_nobody_measured_is_not_a_pass() -> None:
    bare = PieceReport(piece="story", price_drawn=False, smallest_text_scale=1)
    assert check_render([bare], {"story": False}) == [
        "render: story: the drawn layout was not measured"
    ]


def test_a_ported_style_and_library_v1_are_not_judged_by_the_new_limits() -> None:
    small = [{"item": "text", "px": 20.0}]
    drawn = _layout({"on_logo": 0.3}, {"item": "body"}, smallest_text_px=22.0, reading=small)
    crossed = _report("story", layout=drawn)
    bare = PieceReport(piece="story", price_drawn=False, smallest_text_scale=0.85)
    for version in (None, 1):
        assert check_render([crossed], {"story": False}, library_version=version) == []
        assert check_render([bare], {"story": False}, library_version=version) == []
    shrunk = PieceReport(piece="story", price_drawn=False, smallest_text_scale=0.8)
    assert check_render([shrunk], {"story": False}, library_version=None)


def test_a_landscape_photo_has_its_own_room_beside_no_text() -> None:
    """Beside its texts a 3:2 photo was 572 px wide and the foot of the piece empty (m-25042555)."""
    library = load_library(3)
    (side,) = (v for v in library.variants if v.id == "product_hero.side")
    blocks = side.recipe["blocks"]
    at = {id(b): b.get("wide_photo_box") or b["box"] for b in blocks}
    (product,) = (b for b in blocks if b["type"] == "product")
    _, _, w, h = box = at[id(product)]
    assert min(w * 1080, h * 1350 * 3 / 2) > 1.05 * 572
    title = next(b for b in blocks if b["type"] == "text_stack")
    for block in blocks:
        if block["type"] in ("text_stack", "logo", "ticker"):
            assert _apart(box, at[id(block)]), block["type"]
            assert block["type"] != "ticker" or _apart(at[id(title)], at[id(block)])


@pytest.mark.parametrize("version", [1, 2])
def test_an_older_library_keeps_every_pixel_of_its_logo_price_and_photo(version: int) -> None:
    text = load_library(version).model_dump_json(exclude_unset=True)
    for field in ("logo_ink", "clean_price", "clean_frame", "wide_photo_box"):
        assert field not in text
    assert load_library(3).legibility and load_library(3).legibility.logo_ink
