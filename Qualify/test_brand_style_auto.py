"""m-25042552, offline: which saves and approvals start the first round of styles. The rounds are
the real service over the memory repository of `packages/api/tests/test_brand_style_rounds.py`."""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative import brand_style_rounds as br
from qualify_api.creative.brand_style_samples import PhotoCut

from packages.api.tests import test_brand_style_rounds as offline

from . import brand_style_auto as auto

TENANT, BRAND = offline.TENANT, offline.BRAND
OLD = offline.LOGO_KEY
NEW = f"t/{TENANT}/uploads/new-logo.png"


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> offline.World:
    """A business whose main photo has its approved cutout."""
    made = offline.World()
    cut = PhotoCut(cutout_id="c-1", object_key=f"seasonal/{TENANT}/{BRAND}/recortes/c-1.webp")
    first, *rest = made.material.photos
    made.material = replace(made.material, photos=[first.model_copy(update={"cut": cut}), *rest])
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    monkeypatch.setattr(auto, "BrandStyleRounds", lambda: made.service)
    monkeypatch.setattr(auto.samples, "read_material", lambda _t, _b: made.material)
    monkeypatch.setattr(auto, "_finished", lambda _t, _b: True)
    return made


def _rounds(world: offline.World) -> list[br.StyleRound]:
    return list(world.repo.rounds.values())


def _save_logo(world: offline.World, logo: str, *, was: str = "") -> None:
    """A save of «Tu marca» that leaves `logo` where there was `was`."""
    world.material = replace(world.material, logo_key=was)
    before = auto.logo_before_save(TENANT, BRAND)
    world.material = replace(world.material, logo_key=logo)
    auto.after_logo_save(TENANT, BRAND, before)


def _fail(world: offline.World, round_id: UUID, reason: str) -> None:
    world.repo.settle(TENANT, round_id, status=br.FAILED, reason=reason, at=offline.NOW)


def test_the_logo_after_the_photo_starts_one_round(world: offline.World) -> None:
    _save_logo(world, OLD)
    _save_logo(world, OLD)  # tapped twice
    assert [r.trigger for r in _rounds(world)] == [br.TRIGGER_AUTOMATIC]
    assert len(world.repo.jobs) == 1


def test_a_save_that_leaves_the_logo_starts_nothing(world: offline.World) -> None:
    _save_logo(world, OLD, was=OLD)
    _save_logo(world, "", was=OLD)  # taken away
    assert _rounds(world) == []


def test_changing_the_logo_never_starts_another_round(world: offline.World) -> None:
    _save_logo(world, OLD)
    (first,) = _rounds(world)
    _fail(world, first.id, br.LOGO_UNREADABLE)
    _save_logo(world, NEW, was=OLD)
    assert len(_rounds(world)) == 1


def test_a_photo_nobody_looked_at_waits(world: offline.World) -> None:
    world.material = replace(
        world.material, photos=[p.model_copy(update={"cut": None}) for p in world.material.photos]
    )
    _save_logo(world, OLD)
    assert auto.after_cutout_approved(TENANT, BRAND) is False
    assert _rounds(world) == []


def test_the_cutout_after_the_logo_starts_one_round_and_says_it_once(
    world: offline.World,
) -> None:
    assert auto.after_cutout_approved(TENANT, BRAND) is True
    assert auto.after_cutout_approved(TENANT, BRAND) is False
    assert len(_rounds(world)) == 1


def test_a_round_that_showed_nothing_is_asked_for_again_by_a_cutout(world: offline.World) -> None:
    auto.after_cutout_approved(TENANT, BRAND)
    _fail(world, _rounds(world)[0].id, br.RENDER_DOWN)
    assert auto.after_cutout_approved(TENANT, BRAND) is True
    assert len(_rounds(world)) == 2


@pytest.mark.parametrize("why", ["styled", "alta", "no_logo"])
def test_nothing_starts(world: offline.World, monkeypatch: pytest.MonkeyPatch, why: str) -> None:
    if why == "styled":
        world.styled = True
    if why == "alta":
        monkeypatch.setattr(auto, "_finished", lambda _t, _b: False)
    if why == "no_logo":
        world.material = replace(world.material, logo_key="")
    else:
        _save_logo(world, OLD)
    assert auto.after_cutout_approved(TENANT, BRAND) is False
    assert _rounds(world) == []


def test_with_the_switch_off_nothing_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def read(*_args: Any) -> Any:
        raise AssertionError("read with the switch off")

    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    monkeypatch.setattr(auto, "BrandStyleRounds", read)
    monkeypatch.setattr(auto, "_finished", read)
    monkeypatch.setattr(auto.samples, "read_material", read)
    assert auto.logo_before_save(TENANT, BRAND) is None
    auto.after_logo_save(TENANT, BRAND, None)
    assert auto.after_cutout_approved(TENANT, BRAND) is False


@pytest.mark.parametrize("broken", ["_finished", "BrandStyleRounds"])
def test_a_failure_never_reaches_the_save_or_the_approval(
    world: offline.World, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    def boom(*_args: Any) -> Any:
        raise RuntimeError("down")

    monkeypatch.setattr(auto, broken, boom)
    _save_logo(world, NEW)
    if broken == "BrandStyleRounds":  # what was read before is known: the trigger itself fails
        auto.after_logo_save(TENANT, BRAND, "")
    assert auto.after_cutout_approved(TENANT, BRAND) is False
    assert _rounds(world) == []


def test_the_rounds_logo_is_the_one_of_what_is_on_screen(world: offline.World) -> None:
    _save_logo(world, OLD)
    assert world.service.options(TENANT, BRAND).logo_key == OLD
