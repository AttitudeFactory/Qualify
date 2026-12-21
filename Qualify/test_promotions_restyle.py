"""Anuncios in the new style (m-25249767): each failed read (the ads, one ad, the month plan,
the investment profile) has its own «Reintentar» or «Iniciar sesión» and is never drawn as
«no ads yet», «no plan» or «not answered»; a wrong address only leads back to the list."""

from __future__ import annotations

import json

import pytest
import reflex as rx

from . import ad_results_state as state_module
from .ad_month_plan_ui import month_plan_card
from .ad_month_plan_vm import LOAD_FAILED as PLAN_FAILED
from .ad_month_plan_vm import NO_SESSION as PLAN_NO_SESSION
from .ad_results_page import _ads_list, _detail_facts, _detail_unread, ad_result_detail_index
from .ad_results_state import AdResultsState
from .ad_results_vm import LOAD_FAILED, NO_SESSION, NOT_FOUND
from .investment_profile_page import investment_profile_card
from .test_ad_results import Context


def _rendered(component: rx.Component) -> str:
    return json.dumps(component.render(), default=str, ensure_ascii=False)


@pytest.mark.asyncio
async def test_a_wrong_address_is_not_found_and_never_a_retry(monkeypatch) -> None:
    context = Context()
    context.promotion_id = "not-an-id"
    monkeypatch.setattr(state_module, "load_ad", lambda *a: pytest.fail("no read"))
    await AdResultsState.load_detail.fn(context)
    assert context.error == NOT_FOUND and not context.loading


@pytest.mark.asyncio
async def test_a_closed_session_on_the_detail_asks_to_sign_in(monkeypatch) -> None:
    context = Context()
    context.auth._auth_user_id = ""
    monkeypatch.setattr(state_module, "load_ad", lambda *a: pytest.fail("no read"))
    await AdResultsState.load_detail.fn(context)
    assert context.error == NO_SESSION


def test_the_list_retries_and_never_shows_the_empty_state_on_a_failed_read() -> None:
    page = _rendered(_ads_list())
    assert "Reintentar" in page and "load_list" in page and "/login" in page
    # the error branch sits before (outside) the «no ads yet» invitation
    assert page.index("Reintentar") < page.index("no tienes anuncios")
    assert "Volver a consultar" not in page


def test_the_detail_retries_a_failed_read_and_sends_a_wrong_address_back() -> None:
    unread = _rendered(_detail_unread())
    assert "load_detail" in unread and "Reintentar" in unread
    assert "No encontramos este anuncio" in unread and "/promotions" in unread
    assert "Volver a consultar" not in _rendered(ad_result_detail_index())


def test_a_stale_value_is_never_called_checked() -> None:
    facts = _rendered(_detail_facts())
    assert "Presupuesto total guardado" in facts and "Final guardado" in facts


def test_month_plan_and_profile_failures_have_their_way_out() -> None:
    plan = _rendered(month_plan_card())
    assert "Reintentar" in plan and "/login" in plan
    assert "Vuelve a entrar" not in PLAN_FAILED and PLAN_NO_SESSION != PLAN_FAILED
    profile = _rendered(investment_profile_card())
    assert "Reintentar" in profile and "Calcularlo" in profile


def test_no_link_wraps_a_button_on_these_screens() -> None:
    for component in (ad_result_detail_index(), _ads_list(), investment_profile_card()):
        tree = component.render()
        assert not _link_with_button(tree)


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


def test_texts_say_what_to_do_next() -> None:
    assert "Vuelve a Anuncios" in NOT_FOUND and "Vuelve a intentarlo" in LOAD_FAILED


@pytest.mark.asyncio
async def test_another_business_ad_is_not_found_and_a_transient_failure_retries(
    monkeypatch,
) -> None:
    from qualify_api.ads.results import PromotionNotFound, ResultsUnavailable

    def gone(*args: object) -> None:
        raise PromotionNotFound("Esta promoción no está disponible en tu negocio.")

    def busy(*args: object) -> None:
        raise ResultsUnavailable("Falta comprobar la zona horaria de la cuenta publicitaria.")

    context = Context()
    monkeypatch.setattr(state_module, "load_ad", gone)
    await AdResultsState.load_detail.fn(context)
    assert context.error == NOT_FOUND
    monkeypatch.setattr(state_module, "load_ad", busy)
    await AdResultsState.load_detail.fn(context)
    assert context.error.startswith("Falta comprobar") and context.error != NOT_FOUND


def test_a_closed_session_shows_one_sign_in_and_a_stale_ad_its_refresh_up_top() -> None:
    from .ad_results_page import _detail, ad_results_index

    page = _rendered(ad_results_index())
    assert "consultar tus anuncios" in page  # the list's NO_SESSION hides the other cards
    detail = _rendered(_detail())
    # one refresh in the stale branch (under the notice), one at the end otherwise
    assert detail.count("Actualizar con Meta") == 2
    assert detail.index("estado guardado") < detail.index("Cuenta para anuncios")
