"""«Publicar ahora» in the new style (m-25249767): a failed read of the accounts has its own
«Reintentar» (or one «Iniciar sesión») on every step where it matters, and is never drawn as
«no Instagram»; one solid button per state; no link wraps a button. `/vitrina` and
`/clarity` are only redirects (to Inicio and to Resultados), so they have no screen."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import reflex as rx

from . import publishing_state as state_module
from .publishing_page import (
    _account_step,
    _accounts_notice,
    _assistant_frame,
    _done_panel,
    _leftover_callout,
    _review_step,
    _series_failure,
    _what_step,
)
from .publishing_state import LOAD_FAILED, NO_SESSION, PublishState
from .test_promotions_restyle import _link_with_button

TENANT = "f5a0b1e9-24c8-4b4e-ae08-1c716d00da90"


def _rendered(component: rx.Component) -> str:
    return json.dumps(component.render(), default=str, ensure_ascii=False)


class _Context:
    """Just what `load_active_connections` touches before it returns on a failure."""

    def __init__(self, tenant: str = TENANT) -> None:
        self.auth = SimpleNamespace(session_tenant_id=tenant)
        self.is_loading_connections = False
        self.load_error = ""
        self.connections_loaded = True

    async def __aenter__(self) -> _Context:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def get_state(self, _state: object) -> SimpleNamespace:
        return self.auth


async def _run(context: _Context) -> None:
    async for _ in PublishState.load_active_connections.fn(context):
        pass


@pytest.mark.asyncio
async def test_a_failed_read_is_its_own_error_and_never_no_instagram(monkeypatch) -> None:
    def broken(_tenant: object) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(state_module, "active_connections", broken)
    context = _Context()
    await _run(context)
    assert context.load_error == LOAD_FAILED
    assert not context.connections_loaded and not context.is_loading_connections


@pytest.mark.asyncio
async def test_no_session_asks_to_sign_in_without_reading(monkeypatch) -> None:
    monkeypatch.setattr(state_module, "active_connections", lambda *_: pytest.fail("no read"))
    context = _Context(tenant="")
    await _run(context)
    assert context.load_error == NO_SESSION


def _flags(*, loaded: bool, error: str, selectable: int) -> bool:
    ns = SimpleNamespace(connections_loaded=loaded, load_error=error, selectable_count=selectable)
    return PublishState.no_instagram.fget(ns)


def test_no_instagram_only_once_read() -> None:
    assert _flags(loaded=True, error="", selectable=0)
    assert not _flags(loaded=False, error="", selectable=0)  # still reading
    assert not _flags(loaded=False, error=LOAD_FAILED, selectable=0)  # failed read
    assert not _flags(loaded=True, error="", selectable=1)
    assert PublishState.session_lost.fget(SimpleNamespace(load_error=NO_SESSION))
    assert not PublishState.session_lost.fget(SimpleNamespace(load_error=LOAD_FAILED))


def test_the_notice_retries_or_signs_in_before_the_connect_invitation() -> None:
    notice = _rendered(_accounts_notice(solid=True, waiting=True))
    assert "Reintentar" in notice and "load_active_connections" in notice
    assert "/login" in notice and "Iniciar sesi" in notice
    assert notice.index("Reintentar") < notice.index("Primero conecta tu Instagram")
    assert "Buscando tus cuentas" in notice


def test_every_step_that_needs_the_accounts_shows_the_notice() -> None:
    # step 1, the account step and the review: before, a failed read left «Publicar» off
    # with no reason (the account step is skipped with fewer than two accounts)
    for step in (_what_step(), _account_step(), _review_step()):
        page = _rendered(step)
        assert "Reintentar" in page and "Primero conecta tu Instagram" in page
    assert "No se pudieron cargar" not in _rendered(_account_step())


def test_the_foot_hides_its_primary_while_sign_in_or_continue_is_the_way() -> None:
    frame = _rendered(_assistant_frame())
    assert "session_lost" in frame and "leftover_text" in frame


def test_no_link_wraps_a_button_on_this_screen() -> None:
    for component in (
        _what_step(),
        _account_step(),
        _review_step(),
        _leftover_callout(),
        _series_failure(),
        _done_panel(),
    ):
        assert not _link_with_button(component.render())


def test_texts_say_what_to_do_next() -> None:
    assert LOAD_FAILED.endswith("Vuelve a intentarlo.") and "internet" not in LOAD_FAILED
    assert "Vuelve a entrar" in NO_SESSION


def test_step_one_says_it_in_one_line_and_the_review_in_the_empty_state() -> None:
    # on a phone the step-1 notice must not push the photos below the fold
    step_one = _rendered(_accounts_notice(solid=True, compact=True))
    assert "RadixThemesCallout.Root" in step_one and "Toma un par de minutos" in step_one
    review = _rendered(_accounts_notice(solid=True))
    assert "Primero conecta tu Instagram" in review
    assert "Para publicar, primero conecta" not in review  # the body no longer repeats it
