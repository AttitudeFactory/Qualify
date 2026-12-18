"""Formularios and «¿Cuánto te conviene pagar por un cliente?» in the new style
(m-25249767): a failed read has its own error with «Reintentar» (or «Iniciar sesión»),
apart from a save error, and is never drawn as «no forms», «no page connected» or as the
unanswered questions."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import reflex as rx

from . import ad_forms_state as forms_module
from . import investment_profile_state as profile_module
from .ad_forms_page import _listing_body, ad_forms_index
from .ad_forms_state import AdFormsState
from .ad_forms_vm import LOAD_FAILED as FORMS_FAILED
from .ad_forms_vm import NO_SESSION as FORMS_NO_SESSION
from .investment_profile_page import investment_profile_card, investment_profile_index
from .investment_profile_state import InvestmentProfileState
from .investment_profile_vm import LOAD_FAILED as PROFILE_FAILED
from .investment_profile_vm import NO_SESSION as PROFILE_NO_SESSION
from .test_ad_forms import Context as FormsContext
from .test_investment_profile import Context as ProfileContext


def _rendered(component: rx.Component) -> str:
    return json.dumps(component.render(), default=str)


def _down(*args: object) -> None:
    raise RuntimeError("database down")


@pytest.mark.asyncio
async def test_a_failed_forms_read_is_a_load_error_not_an_action_error(monkeypatch) -> None:
    context = FormsContext()
    monkeypatch.setattr(forms_module, "form_screen", _down)
    await AdFormsState.load.fn(context)
    assert context.load_error == FORMS_FAILED and context.error == "" and not context.loading
    context.auth._auth_user_id = ""
    await AdFormsState.load.fn(context)
    assert context.load_error == FORMS_NO_SESSION


def test_the_forms_list_retries_before_any_empty_or_no_page_state() -> None:
    body = _rendered(_listing_body())
    assert "Reintentar" in body and "/login" in body and "load_error" in body
    retry = body.index("Reintentar")
    assert retry < body.index("Revisar Tus redes") and retry < body.index("Todav")
    page = _rendered(ad_forms_index())
    # one way to fix a missing page: the notice (with forms) or the empty state (without)
    assert page.count("Revisar Tus redes") == 2 and "Recibir sus datos aqu" in page
    assert "Volver a consultar" not in page


@pytest.mark.asyncio
async def test_a_failed_profile_read_never_shows_the_questions(monkeypatch) -> None:
    context = ProfileContext()
    context.mode = ""
    context.load_error = ""
    monkeypatch.setattr(profile_module, "load_profile", _down)
    await InvestmentProfileState.load.fn(context)
    assert context.load_error == PROFILE_FAILED and context.error == ""
    view = SimpleNamespace(
        mode="",
        loading=False,
        load_error=context.load_error,
        supported=True,
        profile=SimpleNamespace(exists=False),
        offer=False,
    )
    assert not InvestmentProfileState.showing_steps.fget(view)
    view.load_error = ""
    assert InvestmentProfileState.showing_steps.fget(view)


@pytest.mark.asyncio
async def test_a_closed_session_on_the_profile_asks_to_sign_in() -> None:
    context = ProfileContext()
    context.load_error = ""
    context.auth._auth_user_id = ""
    await InvestmentProfileState.load.fn(context)
    assert context.load_error == PROFILE_NO_SESSION


def test_the_profile_screens_retry_and_no_link_wraps_a_button() -> None:
    page = _rendered(investment_profile_index())
    assert "Reintentar" in page and "load_error" in page
    assert "Volver a consultar" not in page
    assert "load_error" in _rendered(investment_profile_card())
    for component in (investment_profile_index(), ad_forms_index()):
        assert not _link_with_button(component.render())


def _link_with_button(node: object, inside_link: bool = False) -> bool:
    if isinstance(node, dict):
        name = str(node.get("name", ""))
        if inside_link and "RadixThemesButton" in name:
            return True
        here = inside_link or name == "RadixThemesLink"
        return any(_link_with_button(child, here) for child in node.values())
    if isinstance(node, list):
        return any(_link_with_button(child, inside_link) for child in node)
    return False


def test_load_texts_say_what_to_do_next() -> None:
    for text in (FORMS_FAILED, PROFILE_FAILED):
        assert "Vuelve a intentarlo" in text


def test_a_failed_read_in_the_offer_flow_still_lets_the_owner_promote() -> None:
    from .investment_profile_page import _steps, _waiting

    waiting = _rendered(_waiting())
    assert "Seguir con tu anuncio" in waiting and "return_to" in waiting
    assert "Ir a Tus redes" not in waiting and "Revisar Tus redes" in waiting
    # a lost session hides the step's own solid button
    assert "load_error" in _rendered(_steps())
