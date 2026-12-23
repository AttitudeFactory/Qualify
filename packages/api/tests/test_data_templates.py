"""m-25042561: the data templates' words and layouts, and the CLI's refusals. Offline."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.render_gate import PieceReport
from qualify_creative.brand_system.slots import SlotKind, read_recipe

from qualify_api.creative import data_template_cli
from qualify_api.creative import data_templates as templates
from qualify_api.creative.data_templates import REFUSALS, Template
from qualify_api.creative.image_pipeline.style_layer import drawable_document

from .test_style_layer import _style

ADDRESS = "Calle 10 # 5-20, Centro"


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_the_styled_document_keeps_the_look_and_only_the_template_s_recipe(fmt: str) -> None:
    brand = drawable_document(_style())
    document = templates.styled_document(brand, Template.LOCATION, fmt)
    own = {"recipes", "legibility"}
    assert {k: v for k, v in document.items() if k not in own} == {
        k: v for k, v in brand.items() if k not in own
    }
    assert document["legibility"]["contain_logo"] and document["legibility"]["min_text_px"]
    system = BrandVisualSystem.model_validate(document)
    recipe = read_recipe(system, "location")
    assert recipe.format == fmt and not recipe.unknown
    # only the address is a datum; no price, ticker, photo nor tag with fixed words
    assert {s.kind for s in recipe.slots} <= {
        SlotKind.HEADLINE,
        SlotKind.LOCATION,
        SlotKind.LOGO,
    }
    items = [i for block in system.recipes["location"].blocks for i in block.items or ()]
    assert not any(item.text for item in items)


def test_the_content_holds_the_fixed_title_and_saved_data_only() -> None:
    printed = templates.location_content(ADDRESS, None)["location"]
    assert set(printed) == {"title", "address"} and printed["title"] == "Dónde estamos"
    full = templates.location_content(ADDRESS, "asset://abc", "Panadería Sol")
    assert full["brand"] == {"logo": "asset://abc"}
    assert full["location"]["place"] == "Panadería Sol"


@pytest.mark.parametrize(
    ("address", "held"),
    [
        ("Carrera 45 # 123-67", "Carrera_45 #_123-67"),
        ("local 214, piso 2, etapa III", "local_214, piso_2, etapa_III"),
        ("Km 14 vía al mar, casa de campo, apto. B", "Km_14 vía al mar, casa de campo, apto._B"),
    ],
)
def test_a_short_word_or_number_never_parts_from_its_pair(address: str, held: str) -> None:
    joined = templates.no_break(address)
    read = joined.replace("\u2011", "-")
    assert read.replace("\u00a0", "_") == held
    assert read.replace("\u00a0", " ") == address


def test_a_house_number_does_not_break_at_its_dash() -> None:
    assert templates.no_break("Calle 10 # 5-20") == "Calle\u00a010 #\u00a05\u201120"


@pytest.mark.parametrize("library", [None, 1, 2, 3])
def test_every_generation_of_style_holds_the_logo_in_its_box(library: int | None) -> None:
    fixtures = Path(__file__).parents[2] / "creative" / "tests" / "fixtures"
    if library is None:
        style = drawable_document(_style())
    else:
        name = f"brand_style_compiled.library_v{library}.json"
        style = json.loads((fixtures / name).read_text(encoding="utf-8"))["document"]
    for fmt in templates.FORMATS:
        document = templates.styled_document(style, Template.LOCATION, fmt)
        assert document["legibility"]["contain_logo"] and document["legibility"]["min_text_px"]
        boxes = [b["box"] for b in document["recipes"]["location"]["blocks"]]
        for n, (x, y, w, h) in enumerate(boxes):  # no two blocks of the recipe share room
            for ox, oy, ow, oh in boxes[n + 1 :]:
                assert min(x + w, ox + ow) <= max(x, ox) or min(y + h, oy + oh) <= max(y, oy)


def _report(
    logo: tuple[int, int, int, int] | None,
    title_top: int,
    *,
    scale: float = 1.0,
    note_height: int = 40,
    bottom: int = 1200,
) -> PieceReport:
    def item(name: str, y: int, h: int) -> dict[str, object]:
        return {
            "item": name,
            "box": (100, y, 800, h),
            "px": 38,
            "on_logo": 0,
            "on_product": 0,
            "crossed": 0,
            "cut": 0,
        }

    layout = {
        "logo": logo,
        "product": None,
        "cutout": None,
        "photo": None,
        "smallest_text_px": 38,
        "texts": [item("headline", title_top, 200), item("note", bottom - 60, note_height)],
        "overlaps": [],
        "ornaments": [],
    }
    return PieceReport.model_validate(
        {"piece": "location", "price_drawn": False, "smallest_text_scale": scale, "layout": layout}
    )


def test_the_title_keeps_its_air_under_a_logo_of_any_height() -> None:
    tall = (400, 290, 90, 200)  # ends at 490
    assert templates.layout_problem(_report(tall, 490 + templates.LOGO_GAP), "9:16") is None
    assert templates.layout_problem(_report(tall, 500), "9:16") == "not_drawn"
    assert templates.layout_problem(_report(None, 280), "4:5") is None


def test_a_shrunk_text_and_the_story_s_safe_areas_are_refused() -> None:
    assert templates.layout_problem(_report(None, 500, scale=0.95), "4:5") == "too_long"
    assert templates.layout_problem(_report(None, 200), "9:16") == "not_drawn"
    assert templates.layout_problem(_report(None, 500, bottom=1600), "9:16") == "not_drawn"
    assert templates.name_wraps(_report(None, 500, note_height=100))
    assert not templates.name_wraps(_report(None, 500))


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_without_a_style_it_is_an_info_card_with_the_whole_address(fmt: str) -> None:
    spec = templates.info_card_spec(ADDRESS, fmt)
    assert spec.layout_id.value == "info_card" and spec.photo is None
    assert [(b.kind.value, b.value) for b in spec.info_blocks] == [("location", ADDRESS)]
    assert spec.title is None and spec.subtitle is None and spec.call_phrase is None
    assert templates.info_card_spec("x" * 60, fmt)
    with pytest.raises(ValueError):
        templates.info_card_spec("x" * 61, fmt)


def test_every_refusal_has_its_words_and_the_hash_follows_the_data() -> None:
    assert all(REFUSALS.values())
    one = templates.data_sha256(Template.LOCATION, {"address": ADDRESS})
    assert one != templates.data_sha256(Template.LOCATION, {"address": ADDRESS + "."})


def _args(*extra: str) -> list[str]:
    ids = ["--tenant", str(uuid4()), "--brand", str(uuid4()), "--user", str(uuid4())]
    return [*ids, "--template", "location", "--format", "4:5", *extra]


def test_the_cli_refuses_to_run_without_a_tenant() -> None:
    with pytest.raises(SystemExit):
        data_template_cli.main(_args()[2:])


def test_the_cli_says_what_it_writes_and_does_nothing_without_yes(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(data_template_cli, "make_template", lambda **_: pytest.fail("made"))
    assert data_template_cli.main(_args()) == 2
    said = capsys.readouterr().out
    assert "This writes a publication" in said and "Nothing was written" in said


@pytest.mark.parametrize("fmt", templates.FORMATS)
def test_anything_on_top_of_anything_or_off_the_canvas_is_refused(fmt: str) -> None:
    pin_y = {"4:5": 560, "9:16": 820}[fmt]
    assert templates.layout_problem(_report(None, 300), fmt) is None
    # the title over the name, over the pin, and a logo over the name
    assert templates.layout_problem(_report(None, 1000), fmt) == "not_drawn"
    assert templates.layout_problem(_report(None, pin_y), fmt) == "not_drawn"
    assert templates.layout_problem(_report((200, 1120, 100, 100), 300), fmt) == "not_drawn"
    off = _report(None, 300)
    assert off.layout is not None
    off.layout.texts[0].box = (-10, 300, 1200, 200)
    assert templates.layout_problem(off, fmt) == "too_long"


def test_an_address_of_only_signs_says_nothing_and_odd_characters_are_seen() -> None:
    assert not templates.readable("|| -") and templates.readable("Cll 5")
    assert templates.plain_characters("Peñón 5 – “B”")
    assert not templates.plain_characters("Calle \u2192 5")
