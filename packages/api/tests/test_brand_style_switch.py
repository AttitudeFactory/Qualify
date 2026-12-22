"""`QUALIFY_BRAND_STYLE` (m-25042551): off unless it says exactly `on` or lists tenants."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

import pytest

from qualify_api.creative.brand_style_switch import BRAND_STYLE_SWITCH_ENV, brand_style_enabled

ONE = UUID("c0000000-0000-4000-8000-000025042551")
TWO = UUID("c0000000-0000-4000-8000-000025042552")
OTHER = UUID("c0000000-0000-4000-8000-000025042553")
_ROOT = Path(__file__).resolve().parents[3]


def test_unset_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(BRAND_STYLE_SWITCH_ENV, raising=False)
    assert not brand_style_enabled(ONE)


@pytest.mark.parametrize("value", ["on", "ON", " On "])
def test_on_is_every_business(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(BRAND_STYLE_SWITCH_ENV, value)
    assert brand_style_enabled(ONE) and brand_style_enabled(OTHER)


@pytest.mark.parametrize("value", [f"{ONE},{TWO}", f" {ONE} , {TWO},", str(ONE).upper()])
def test_a_list_is_only_those_businesses(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(BRAND_STYLE_SWITCH_ENV, value)
    assert brand_style_enabled(ONE) and not brand_style_enabled(OTHER)


@pytest.mark.parametrize(
    "value", ["", "off", "OFF", "1", "true", "yes", "encendido", "*", ",", f"on,{ONE}", f"{ONE},x"]
)
def test_anything_else_is_off(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(BRAND_STYLE_SWITCH_ENV, value)
    assert not brand_style_enabled(ONE)


@pytest.mark.parametrize("path", [".env.example", "deploy/.env.prod.example"])
def test_the_env_examples_document_it_without_turning_it_on(path: str) -> None:
    lines = [
        line.lstrip("# ").strip()
        for line in (_ROOT / path).read_text(encoding="utf-8").splitlines()
        if line.lstrip("# ").startswith(f"{BRAND_STYLE_SWITCH_ENV}=")
    ]
    assert lines in ([f"{BRAND_STYLE_SWITCH_ENV}=off"], [f"{BRAND_STYLE_SWITCH_ENV}="])
