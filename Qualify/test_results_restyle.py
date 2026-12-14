"""Resultados in the new style (m-25249767): thousands with a dot, every failed load offers
«Reintentar», no false zeros over an error, and «conecta tu Instagram» comes first."""

from __future__ import annotations

import re
from types import SimpleNamespace
from uuid import UUID

import pytest
from qualify_api.home import HomeCounts, ResultsCounts

from . import components, home_vm, results_page, results_vm
from . import state as state_module
from .clarity_page import clarity_content
from .state import DashboardState
from .whatsapp_page import whatsapp_activity


def test_figures_carry_the_thousands_dot() -> None:
    stats = results_vm.build_results_vm(
        ResultsCounts(messages_week_dm=1171, people_week_dm=1284)
    ).social
    assert stats[0].value == 1171
    assert stats[0].value_label == "1.171"
    assert stats[0].hint == "1.284 personas"
    assert results_vm.people_hint(1) == "1 persona"
    week = home_vm.build_home_vm(HomeCounts(messages_week_dm=1171)).week
    assert week[0].value_label == "1.171"
    assert week[0].hint.startswith("1.171 por Instagram")


def test_each_failed_load_offers_its_own_retry_or_the_way_back_in() -> None:
    for built, event in (
        (components._mentions_load_error, "load_mentions"),  # noqa: SLF001
        (clarity_content, "clarity_state.load"),
        (whatsapp_activity, "load_numbers"),
    ):
        rendered = str(built().render())
        assert "Reintentar" in rendered
        assert "Iniciar sesi" in rendered  # the session closed: a retry could not work
        assert event in rendered


def test_the_mention_figures_are_not_drawn_over_an_error() -> None:
    rendered = str(components.stats_row().render())
    assert re.search(r'mentions_error\S* === ""', rendered.replace("\\", ""))
    assert "is_loading_mentions" in rendered


def test_the_mention_figures_carry_the_dot_too() -> None:
    state = DashboardState()
    state.total_mentions, state.negative_count, state.no_text_count = 1171, 2, 1284
    assert state.figures["total"] == "1.171"
    assert state.figures["negative"] == "2"
    assert state.states_hint == "1.284 sin texto para leer"


async def _opened(
    monkeypatch: pytest.MonkeyPatch, *, retry: bool = False, accounts_fail: bool = False
) -> DashboardState:
    """`load_mentions` at `?sentimiento=negativas`, with «Positiva» picked on screen."""
    state = DashboardState()
    state.sentiment_filter = "Positiva"
    url = SimpleNamespace(query_parameters={"sentimiento": "negativas"})
    monkeypatch.setattr(DashboardState, "router", SimpleNamespace(url=url))

    def accounts(tenant_id: UUID) -> dict[str, str]:
        if accounts_fail:
            raise RuntimeError
        return {}

    monkeypatch.setattr(state_module, "_account_options", accounts)

    async def tenant(self: DashboardState) -> UUID:
        return UUID(int=1)

    async def restart(self: DashboardState) -> None:
        return None

    monkeypatch.setattr(DashboardState, "_tenant", tenant)
    monkeypatch.setattr(DashboardState, "_restart", restart)
    async for _ in DashboardState.load_mentions.fn(state, retry):
        pass
    assert state.is_loading_mentions is False
    return state


async def test_a_retry_keeps_the_filter_on_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    assert (await _opened(monkeypatch, retry=False)).sentiment_filter == "Negativa"
    assert (await _opened(monkeypatch, retry=True)).sentiment_filter == "Positiva"


async def test_unread_accounts_never_count_as_none(monkeypatch: pytest.MonkeyPatch) -> None:
    assert (await _opened(monkeypatch)).accounts_known is True
    assert (await _opened(monkeypatch, accounts_fail=True)).accounts_known is False


def test_without_any_instagram_account_the_tab_is_only_the_way_to_connect_it() -> None:
    rendered = str(results_page._mentions_tab().render())  # noqa: SLF001
    connect = rendered.index("Conecta tu Instagram para ver qui")  # the render escapes the accent
    assert "instagram_connected" in rendered[:connect]
    assert "accounts_known" in rendered[:connect]  # an account to reconnect keeps its old mentions
    assert connect < rendered.index("Total menciones")
    assert connect < rendered.index("No hay menciones en este periodo")


def test_two_failed_whatsapp_loads_are_one_notice_that_retries_both() -> None:
    week = str(results_page._whatsapp_week().render())  # noqa: SLF001
    assert "results_state.load" in week
    assert "load_numbers" in week
