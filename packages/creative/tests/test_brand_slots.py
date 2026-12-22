"""m-25042550: the slots of a recipe — who fills each one and how much text fits."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from qualify_creative.brand_system.library import load_library
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.slots import WRITTEN, SlotKind, read_recipe, read_recipes

_FIXTURE = Path(__file__).parent / "fixtures" / "brand_style_compiled.library_v1.json"
COMPILED = json.loads(_FIXTURE.read_text("utf-8"))["document"]


def _style(**recipes: Any) -> BrandVisualSystem:
    return BrandVisualSystem.model_validate({**COMPILED, "recipes": {**recipes}})


def _stack(*items: dict[str, Any], box: tuple[float, ...] = (0.1, 0.1, 0.8, 0.5)) -> dict[str, Any]:
    return {
        "format": "9:16",
        "blocks": [{"type": "text_stack", "box": list(box), "items": list(items)}],
    }


def _kinds(system: BrandVisualSystem, recipe: str) -> dict[str, SlotKind]:
    return {s.path: s.kind for s in read_recipe(system, recipe).slots}


def test_every_variant_of_the_library_is_understood_and_has_room() -> None:
    for variant in load_library(1).variants:
        piece = variant.id.split(".")[0]
        system = _style(**{piece: dict(variant.recipe)})
        slots = read_recipe(system, piece)
        assert slots.unknown == (), variant.id
        assert slots.of(SlotKind.HEADLINE), variant.id
        for slot in slots.slots:
            if slot.kind in WRITTEN:
                assert 0 < slot.ideal <= slot.maximum, (variant.id, slot)


def test_facts_belong_to_the_server_whatever_draws_them() -> None:
    kinds = _kinds(BrandVisualSystem.model_validate(COMPILED), "hours")
    assert kinds["hours.days"] is SlotKind.DAYS  # drawn by a tag
    assert kinds["hours.range"] is SlotKind.HOURS
    assert kinds["hours.address"] is SlotKind.LOCATION  # drawn by a paragraph
    assert kinds["hours.title"] is SlotKind.HEADLINE
    assert kinds["hours.ticker"] is SlotKind.RIBBON


def test_a_slot_nobody_knows_is_reported_not_guessed() -> None:
    system = _style(
        story=_stack(
            {"type": "headline", "slot": "story.title"},
            {"type": "body", "slot": "story.discount"},
            {"type": "tag", "text": "Ven a probar"},
        )
    )
    slots = read_recipe(system, "story")
    assert slots.unknown == ("story.discount",)
    assert slots.fixed_texts == ("Ven a probar",)


def test_less_room_means_shorter_texts() -> None:
    items = (
        {"type": "headline", "slot": "story.title", "size": 100},
        {"type": "body", "slot": "story.description", "size": 40},
    )
    wide = read_recipe(_style(story=_stack(*items)), "story")
    narrow = read_recipe(_style(story=_stack(*items, box=(0.1, 0.1, 0.4, 0.2))), "story")
    for roomy, tight in zip(wide.slots, narrow.slots, strict=True):
        assert tight.maximum < roomy.maximum


def test_a_paragraph_with_no_room_left_takes_no_text() -> None:
    items = (
        {"type": "headline", "slot": "story.title", "size": 200},
        {"type": "body", "slot": "story.description", "size": 60},
    )
    slots = read_recipe(_style(story=_stack(*items, box=(0.1, 0.1, 0.8, 0.2))), "story")
    assert slots.slots[1].maximum == 0


@pytest.mark.parametrize(
    ("component", "off", "kind"),
    [
        ("stamp", {"variant": "none"}, SlotKind.SEAL),
        ("ticker", {"enabled": False}, SlotKind.RIBBON),
    ],
)
def test_a_component_the_style_turned_off_asks_for_no_text(
    component: str, off: dict[str, Any], kind: SlotKind
) -> None:
    doc = json.loads(json.dumps(COMPILED))
    doc["components"][component].update(off)
    before = read_recipes(BrandVisualSystem.model_validate(COMPILED))
    after = read_recipes(BrandVisualSystem.model_validate(doc))
    assert any(r.of(kind) for r in before.values())
    assert not any(r.of(kind) for r in after.values())
