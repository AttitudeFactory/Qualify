"""Configuración in the new style (m-25249767): each READ (mail, country and currency, plan,
the web connection) has its own error, apart from a save error, and renders its own
«Reintentar»; a failed read is never drawn as a default value."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import reflex as rx
from sqlalchemy.exc import OperationalError

from . import clarity_state as clarity
from . import settings_state as module
from .ask_more_ui import ask_more_block
from .clarity_state import ClarityState
from .settings_page import _ask_team, _error_with_exit, _plan_card, settings_index
from .settings_state import SettingsState

_T = UUID("a0000000-0000-4000-8000-000000000001")
_DOWN = OperationalError("x", {}, Exception("down"))


def _wire(monkeypatch, *, fail: bool, session: bool = True) -> None:
    async def tenant(self: SettingsState) -> UUID | None:
        return _T if session else None

    async def identity(self: SettingsState) -> tuple[UUID, UUID] | None:
        return (_T, _T) if session else None

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise _DOWN

    def locale(tenant_id: UUID) -> Any:
        return SimpleNamespace(country="CO", currency="COP")

    def plan(tenant_id: UUID) -> Any:
        return SimpleNamespace(code="basic", unlimited=False)

    def mail(tenant_id: UUID, user_id: UUID, **kwargs: Any) -> tuple[bool, bool]:
        return (kwargs.get("enabled", False), True)

    monkeypatch.setattr(SettingsState, "_tenant", tenant)
    monkeypatch.setattr(SettingsState, "_mail_identity", identity)
    monkeypatch.setattr(module, "read_locale", boom if fail else locale)
    monkeypatch.setattr(module, "read_plan", boom if fail else plan)
    monkeypatch.setattr(module, "plan_label", lambda p: "Plan Básico")
    monkeypatch.setattr("qualify_api.mail.final_summary.preference", boom if fail else mail)


async def test_each_failed_read_sets_its_own_error_and_a_good_retry_clears_it(monkeypatch):
    state = SettingsState()
    _wire(monkeypatch, fail=True)
    await SettingsState.load_morning_mail.fn(state)
    await SettingsState.load_locale.fn(state)
    await SettingsState.load_plan.fn(state)
    assert state.morning_mail_load_error == module.MAIL_LOAD_FAILED
    assert not state.morning_mail_loaded  # the default ON is never taken for the real value
    assert state.locale_load_error == module._LOAD_FAILED and not state.locale_loaded
    assert state.plan_error and state.plan_text == ""
    _wire(monkeypatch, fail=False)
    await SettingsState.load_morning_mail.fn(state)
    await SettingsState.load_locale.fn(state)
    await SettingsState.load_plan.fn(state)
    assert state.morning_mail_load_error == "" and state.morning_mail_loaded
    assert state.locale_load_error == "" and state.locale_loaded and state.country == "CO"
    assert state.plan_error == "" and state.plan_text == "Plan Básico"


async def test_a_new_read_never_leaves_the_previous_values_usable(monkeypatch):
    state = SettingsState()
    _wire(monkeypatch, fail=False)
    await SettingsState.load_morning_mail.fn(state)
    await SettingsState.load_locale.fn(state)
    _wire(monkeypatch, fail=True)
    await SettingsState.load_morning_mail.fn(state)
    await SettingsState.load_locale.fn(state)
    assert not state.morning_mail_loaded and state.morning_mail_load_error
    assert not state.locale_loaded and state.locale_load_error


async def test_a_member_without_this_mail_gets_no_retry(monkeypatch):
    def denied(*args: Any, **kwargs: Any) -> Any:
        raise LookupError("preference unavailable")

    state = SettingsState()
    _wire(monkeypatch, fail=False)
    monkeypatch.setattr("qualify_api.mail.final_summary.preference", denied)
    await SettingsState.load_morning_mail.fn(state)
    assert state.morning_mail_denied and state.morning_mail_load_error == ""


async def test_no_session_is_a_failed_read_with_its_own_text(monkeypatch):
    state = SettingsState()
    _wire(monkeypatch, fail=False, session=False)
    await SettingsState.load_morning_mail.fn(state)
    await SettingsState.load_locale.fn(state)
    await SettingsState.load_plan.fn(state)
    assert state.morning_mail_load_error == module.MAIL_NO_SESSION
    assert state.locale_load_error == module.LOCALE_NO_SESSION and state.locale_error == ""
    assert state.plan_error == module.PLAN_NO_SESSION and not state.morning_mail_loaded


async def test_a_failed_save_is_not_a_load_error_and_keeps_the_switch(monkeypatch):
    state = SettingsState()
    _wire(monkeypatch, fail=False)
    await SettingsState.load_morning_mail.fn(state)
    state.morning_mail_enabled = True
    state.country, state.currency = "CO", "COP"
    _wire(monkeypatch, fail=True)
    await SettingsState.save_morning_mail.fn(state, False)
    await SettingsState.save_locale.fn(state)
    assert state.morning_mail_enabled is True and state.morning_mail_error
    assert state.locale_error == module._SAVE_FAILED
    assert state.morning_mail_load_error == "" and state.locale_load_error == ""


async def test_the_web_config_read_has_its_own_error_and_keeps_what_was_loaded(monkeypatch):
    state = ClarityState()
    session = {"id": str(_T)}

    async def get_state(self: ClarityState, cls: Any) -> Any:
        return SimpleNamespace(session_tenant_id=session["id"])

    def config(tenant_id: UUID) -> Any:
        return SimpleNamespace(project_id="p1")

    def down(tenant_id: UUID) -> Any:
        raise _DOWN

    monkeypatch.setattr(ClarityState, "get_state", get_state)

    async def run() -> list[Any]:
        return [e async for e in ClarityState.load_config.fn(state)]

    monkeypatch.setattr(clarity, "config_for", down)
    sent = await run()
    assert state.config_error == clarity._LOAD_FAILED and state.action_error == ""
    assert not state.config_loaded and len(sent) == 1  # the scroll script, also on failure
    monkeypatch.setattr(clarity, "config_for", config)
    await run()
    assert state.config_error == "" and state.config_loaded
    monkeypatch.setattr(clarity, "config_for", down)
    await run()
    assert state.config_error and state.config_loaded  # error above, content below
    session["id"] = ""
    await run()
    assert state.config_error == clarity.NO_TENANTS


def _rendered(component: rx.Component) -> str:
    return json.dumps(component.render(), default=str)


def test_each_failed_load_renders_its_own_reload():
    page = _rendered(settings_index())
    assert page.count("Reintentar") >= 4
    for handler in ("load_morning_mail", "load_locale", "load_plan", "load_config"):
        assert handler in page, handler
    assert "load_plan" in _rendered(_plan_card())


def test_no_load_text_says_reload_the_page() -> None:
    texts = [
        module._LOAD_FAILED,
        module.LOCALE_NO_SESSION,
        module.MAIL_LOAD_FAILED,
        module.MAIL_NO_SESSION,
        module.PLAN_FAILED,
        module.PLAN_NO_SESSION,
        clarity._LOAD_FAILED,
    ]
    assert all("Recarga la página" not in text for text in texts)
    assert all("Reintentar" in text for text in (module._LOAD_FAILED, module.PLAN_FAILED))


def test_the_ask_more_block_builds_with_a_var_and_with_a_literal() -> None:
    # content_generator passes a Var: a Python `if` on it would stop the app compiling
    assert ask_more_block(SettingsState.country)
    assert "soft" in _rendered(ask_more_block("settings"))


def test_a_closed_session_while_saving_gets_its_way_out() -> None:
    page = _rendered(settings_index())
    assert page.count("/login") >= 4
    assert "Reintentar" not in _rendered(_error_with_exit(SettingsState.locale_error, "x"))


def test_the_team_request_hides_once_filed_and_the_denied_mail_has_no_footer() -> None:
    page = _rendered(settings_index())
    assert "Ya le escribimos al equipo" not in page
    assert "team_notice" in page and "morning_mail_denied" in page
    assert "Escribir al equipo" in _rendered(_ask_team())
