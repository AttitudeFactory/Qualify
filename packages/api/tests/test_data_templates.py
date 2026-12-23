"""m-25042561: the data templates' words and layouts, and the CLI's refusals. Offline."""

from __future__ import annotations

from uuid import uuid4

import pytest
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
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
    assert {k: v for k, v in document.items() if k != "recipes"} == {
        k: v for k, v in brand.items() if k != "recipes"
    }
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


def test_the_content_holds_the_fixed_title_and_the_saved_address_only() -> None:
    assert templates.location_content(ADDRESS, None) == {
        "location": {"title": "Dónde estamos", "address": ADDRESS}
    }
    with_logo = templates.location_content(ADDRESS, "asset://abc")
    assert with_logo["brand"] == {"logo": "asset://abc"}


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
