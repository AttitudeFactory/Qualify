"""m-25042560: Inicio's style message — its line and button for each row of the spec's table,
never beside the style card of «Hoy tienes», and nothing read with the switch off."""

from __future__ import annotations

from uuid import uuid4

import pytest
from qualify_api.creative.brand_style_samples import MISSING_LOGO, MISSING_PHOTO
from qualify_api.home import HomeCounts

from . import home_provider as provider
from .home_state import HomeState
from .home_vm import (
    INVITE_SEE,
    NEEDS_LOGO,
    NEEDS_PHOTO,
    STYLE_OPTIONS_URL,
    build_home_vm,
)


@pytest.mark.parametrize(
    ("missing", "line", "button", "route"),
    [
        ((), "", INVITE_SEE, "/brand/kit/estilo?volver="),
        ((MISSING_PHOTO,), NEEDS_PHOTO, "Elegir foto", "/brand/kit/estilo?volver="),
        ((MISSING_LOGO,), NEEDS_LOGO, "Subir logo", "/brand/kit?"),
        ((MISSING_LOGO, MISSING_PHOTO), NEEDS_LOGO, "Subir logo", "/brand/kit?"),
    ],
)
def test_each_row_has_its_line_and_button(
    missing: tuple[str, ...], line: str, button: str, route: str
) -> None:
    invite = provider.invite_vm(missing)
    assert (invite.line, invite.button) == (line, button)
    assert invite.href.startswith(route)


def test_the_message_and_the_style_card_are_never_together() -> None:
    both = build_home_vm(HomeCounts(), style_options=4, invite=provider.invite_vm(()))
    assert both.invite and STYLE_OPTIONS_URL not in [c.href for c in both.today]
    alone = build_home_vm(HomeCounts(), style_options=4)
    assert alone.invite is None and STYLE_OPTIONS_URL in [c.href for c in alone.today]


def test_with_the_switch_off_nothing_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def read(*_a: object) -> None:
        raise AssertionError("read with the switch off")

    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    monkeypatch.setattr(provider, "default_brand_id", read)
    monkeypatch.setattr(provider, "invite_missing", read)
    assert provider._invite(uuid4()) is None


@pytest.mark.parametrize("brand_done", [True, False])
def test_the_message_waits_for_the_brand_to_be_done(
    monkeypatch: pytest.MonkeyPatch, brand_done: bool
) -> None:
    read: list[object] = []
    monkeypatch.setattr(provider, "read_home_counts", lambda _t: HomeCounts())
    monkeypatch.setattr(provider, "_drafts_to_review", lambda _t: None)
    monkeypatch.setattr(provider, "_brand_left", lambda _t: "Termina tu marca")
    monkeypatch.setattr(provider, "_style_options", lambda _t: 0)
    monkeypatch.setattr(provider, "_invite", lambda t: read.append(t) or provider.invite_vm(()))
    shown = provider.load_home(uuid4(), brand_done=brand_done)
    assert bool(shown.invite) is brand_done and len(read) == int(brand_done)


async def test_the_button_of_the_message_closes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def close(_self: HomeState) -> None:
        raise AssertionError("closed by the button")

    monkeypatch.setattr(HomeState, "_close_invite", close)
    state = HomeState()
    state.invite_href = "/brand/kit?seccion=brandboard"
    assert "/brand/kit?seccion=brandboard" in str(HomeState.answer_invite.fn(state))


def test_a_failed_read_shows_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(*_a: object) -> None:
        raise RuntimeError("database down")

    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    monkeypatch.setattr(provider, "default_brand_id", down)
    assert provider._invite(uuid4()) is None


def test_the_texts_have_no_long_dashes() -> None:
    from . import home_vm

    for name in (
        "INVITE_TITLE",
        "INVITE_TEXT",
        "INVITE_KEPT",
        "INVITE_SEE",
        "INVITE_CLOSE",
        "NEEDS_LOGO",
    ):
        assert "—" not in getattr(home_vm, name)
