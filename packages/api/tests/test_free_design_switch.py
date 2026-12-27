"""`QUALIFY_FREE_DESIGN`: off unless it says exactly `on` or lists tenants."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

import pytest

from qualify_api.creative.free_design_switch import FREE_DESIGN_SWITCH_ENV, free_design_enabled

ONE = UUID("c0000000-0000-4000-8000-000025042551")
TWO = UUID("c0000000-0000-4000-8000-000025042552")
OTHER = UUID("c0000000-0000-4000-8000-000025042553")
_ROOT = Path(__file__).resolve().parents[3]


def test_unset_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(FREE_DESIGN_SWITCH_ENV, raising=False)
    assert not free_design_enabled(ONE)


@pytest.mark.parametrize("value", ["on", "ON", " On "])
def test_on_is_every_business(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(FREE_DESIGN_SWITCH_ENV, value)
    assert free_design_enabled(ONE) and free_design_enabled(OTHER)


@pytest.mark.parametrize("value", [f"{ONE},{TWO}", f" {ONE} , {TWO},", str(ONE).upper()])
def test_a_list_is_only_those_businesses(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(FREE_DESIGN_SWITCH_ENV, value)
    assert free_design_enabled(ONE) and not free_design_enabled(OTHER)


@pytest.mark.parametrize(
    "value", ["", "off", "OFF", "1", "true", "yes", "encendido", "*", ",", f"on,{ONE}", f"{ONE},x"]
)
def test_anything_else_is_off(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(FREE_DESIGN_SWITCH_ENV, value)
    assert not free_design_enabled(ONE)


@pytest.mark.parametrize("path", [".env.example", "deploy/.env.prod.example"])
def test_the_env_examples_document_it_without_turning_it_on(path: str) -> None:
    lines = [
        line.lstrip("# ").strip()
        for line in (_ROOT / path).read_text(encoding="utf-8").splitlines()
        if line.lstrip("# ").startswith(f"{FREE_DESIGN_SWITCH_ENV}=")
    ]
    assert lines in ([f"{FREE_DESIGN_SWITCH_ENV}=off"], [f"{FREE_DESIGN_SWITCH_ENV}="])
