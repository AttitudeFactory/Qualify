"""m-25454614: the owner's logo on a Clip made in the editor — the pure rules."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from qualify_creative.schemas import ClipLogo

from . import clip_logo_vm as vm

_A, _B = "tenants/t/logo-a.png", "tenants/t/logo-b.png"
_ASSETS = [
    {"kind": "logo", "key": _A, "label": "Blanco", "view": "/a.png"},
    {"kind": "logo", "key": _B, "label": "", "view": "/b.png"},
    {"kind": "element", "key": "tenants/t/hoja.png", "label": "Hoja", "view": "/h.png"},
]


def test_the_first_one_starts_at_the_top_left_and_a_variant_keeps_place_and_size() -> None:
    logo = vm.put({}, _A)
    assert logo == {"key": _A, "x": vm.START_X, "y": vm.START_Y, "width": 0.22}
    logo = vm.sized(vm.moved(logo, 0.7, 0.4), 50)
    assert vm.put(logo, _B) == {"key": _B, "x": 0.7, "y": 0.4, "width": 0.5}
    assert vm.put(logo, "") == logo


def test_a_position_and_a_size_stay_inside_what_the_video_takes() -> None:
    logo = vm.put({}, _A)
    assert (vm.moved(logo, 7, -3)["x"], vm.moved(logo, 7, -3)["y"]) == (1.0, 0.0)
    assert vm.moved(logo, float("nan"), 0.5) == logo
    assert vm.moved(logo, "x", 0.5) == logo
    assert vm.sized(logo, 1)["width"] == 0.08
    assert vm.sized(logo, 100)["width"] == 0.88
    assert vm.sized(logo, None) == logo
    # without a logo there is nothing to move
    assert vm.moved({}, 0.5, 0.5) == {} and vm.sized({}, 40) == {}
    assert (vm.size_percent({}), vm.size_percent(vm.sized(logo, 41))) == (22, 41)


def test_the_choices_are_the_brands_logos_with_the_one_on_the_video_marked() -> None:
    rows = vm.choices(vm.put({}, _B), _ASSETS)
    assert [(r["key"], r["label"], r["chosen"]) for r in rows] == [
        (_A, "Blanco", ""),
        (_B, vm.TITLE, "1"),
    ]


def test_a_logo_deleted_from_the_brand_is_missing_and_no_logo_is_not() -> None:
    logo = vm.put({}, _A)
    assert not vm.is_missing(logo, _ASSETS)
    assert vm.is_missing(logo, _ASSETS[1:])
    assert not vm.is_missing({}, [])


def test_without_the_owners_logo_the_brief_names_none() -> None:
    assert vm.media({}, [_A, _B]) == {"brand_logo_key": None, "brand_logo_reference_keys": []}


@pytest.mark.parametrize(
    ("label", "shown"),
    [("Imagotipo", "El dibujo con el nombre"), ("logo", "Tu logo"), ("mi sello", "Mi sello")],
)
def test_each_version_of_the_logo_is_named_in_plain_words(label: str, shown: str) -> None:
    (row,) = vm.choices({}, [{"kind": "logo", "key": _A, "label": label}])
    assert row["label"] == shown


def test_the_brief_carries_it_once_and_reads_back_the_same() -> None:
    logo = vm.moved(vm.put({}, _A), 0.5, 0.3)
    data = vm.media(logo, [_A, _B])
    assert data["brand_logo_key"] == _A
    assert data["brand_logo_reference_keys"] == [_B]  # never the same file twice
    spot = ClipLogo.model_validate(data["clip_logo"])
    stored = SimpleNamespace(brand_logo_key=_A, clip_logo=spot)
    assert vm.of_brief(stored) == logo


def test_a_logo_the_app_picked_is_not_the_owners() -> None:
    assert vm.of_brief(SimpleNamespace(brand_logo_key=_A, clip_logo=None)) == {}
    assert vm.of_brief(SimpleNamespace(brand_logo_key=None, clip_logo=None)) == {}


def test_the_preview_draws_it_only_with_its_picture() -> None:
    logo = vm.put({}, _A)
    assert vm.preview_row(logo, "/a.png") == {
        "view": "/a.png",
        "x": str(vm.START_X),
        "y": str(vm.START_Y),
        "w": "0.22",
    }
    assert vm.preview_row(logo, "")["view"] == "" and vm.preview_row({}, "/a.png")["view"] == ""
