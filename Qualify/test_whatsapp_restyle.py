"""WhatsApp in the new style (m-25249767): a failed load shows its own «Reintentar» where the
content would be, and a failed READ of the payment methods is never taken for «none»."""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
import reflex as rx
from sqlalchemy.exc import OperationalError

from . import whatsapp_campaigns_state as campaigns_state
from . import whatsapp_contacts_state as contacts_state
from . import whatsapp_location_vm as location_vm
from . import whatsapp_menu_state as menu_state
from . import whatsapp_payments_state as module
from . import whatsapp_state, whatsapp_tab_campaigns
from . import whatsapp_templates_state as templates_state
from .whatsapp_location_ui import map_point_block
from .whatsapp_page import _whatsapp_body, profile_tab, qr_tab
from .whatsapp_payments_state import WhatsAppPaymentsState
from .whatsapp_payments_vm import LOAD_FAILED, SAVE_FAILED
from .whatsapp_tab_campaigns import campaigns_tab
from .whatsapp_tab_contacts import contacts_tab
from .whatsapp_tab_menu import menu_tab
from .whatsapp_tab_payments import payments_tab
from .whatsapp_tab_templates import templates_tab

_T = UUID("a0000000-0000-4000-8000-000000000001")
_B = UUID("b0000000-0000-4000-8000-000000000001")
_DOWN = OperationalError("x", {}, Exception("down"))


def _patch_reads(monkeypatch, *, fail: bool, number: str = "conn") -> None:
    """The payments reads and the number on screen (`number`)."""

    async def ids(self: WhatsAppPaymentsState) -> tuple[UUID, UUID, UUID | None]:
        return (_T, _B, None)

    async def get_state(self: WhatsAppPaymentsState, cls: Any) -> Any:
        return SimpleNamespace(selected_connection_id=number)

    def read(tenant_id: UUID, brand_id: UUID) -> list[dict[str, Any]]:
        if fail:
            raise _DOWN
        return []

    monkeypatch.setattr(WhatsAppPaymentsState, "_session_ids", ids)
    monkeypatch.setattr(WhatsAppPaymentsState, "get_state", get_state)
    monkeypatch.setattr(module, "list_methods", read)
    monkeypatch.setattr(module, "business_currency", lambda t: "VES")


async def test_a_good_load_clears_the_load_error_and_keeps_a_save_message(monkeypatch) -> None:
    state = WhatsAppPaymentsState()
    state.error = "Esa forma de pago ya no está."
    _patch_reads(monkeypatch, fail=True)
    await state._load("conn")
    assert state.load_error == LOAD_FAILED and not state.loading
    assert state.error == "Esa forma de pago ya no está."
    _patch_reads(monkeypatch, fail=False)
    await state._load("conn")
    assert state.load_error == "" and state.loaded_for == "conn"
    assert state.error == "Esa forma de pago ya no está."


async def test_a_late_result_of_the_previous_number_is_ignored(monkeypatch) -> None:
    state = WhatsAppPaymentsState()
    _patch_reads(monkeypatch, fail=True, number="other")
    await state._load("conn")
    assert state.load_error == "" and state.error == ""
    _patch_reads(monkeypatch, fail=False, number="other")
    await state._load("conn")
    assert state.loaded_for == ""


async def test_no_session_on_load_is_a_failed_read_not_an_empty_list(monkeypatch) -> None:
    state = WhatsAppPaymentsState()
    _patch_reads(monkeypatch, fail=False)

    async def no_session(self: WhatsAppPaymentsState) -> None:
        self.error = module._NO_SESSION
        return None

    monkeypatch.setattr(WhatsAppPaymentsState, "_session_ids", no_session)
    await state._load("conn")
    assert state.load_error == module._NO_SESSION and state.error == ""


async def test_a_failed_save_does_not_set_the_load_error(monkeypatch) -> None:
    state = WhatsAppPaymentsState()
    state._methods = [{"method_id": "m1", "name": "A", "active": True}]  # type: ignore[list-item]

    async def boom(self: WhatsAppPaymentsState) -> None:
        raise _DOWN

    monkeypatch.setattr(WhatsAppPaymentsState, "_session_ids", boom)
    state.ask_delete("m1")
    state.confirm_delete()
    await WhatsAppPaymentsState.store_delete.fn(state, "m1")
    assert state.error == SAVE_FAILED and state.load_error == ""


async def test_campaigns_a_failed_read_is_its_own_error_and_keeps_what_was_read(monkeypatch):
    state = campaigns_state.WhatsAppCampaignsState()

    async def scope(self: Any) -> tuple[str, UUID, str]:
        return str(_B), _T, "a@b.co"

    def reading(*, fail: bool) -> None:
        def rows(tenant_id: UUID, connection_id: UUID) -> list[str]:
            if fail:
                raise _DOWN
            return ["promo"]

        monkeypatch.setattr(campaigns_state, "campaign_rows", rows)

    monkeypatch.setattr(campaigns_state.WhatsAppCampaignsState, "_scope", scope)
    reading(fail=True)
    await state._load(force=False)
    assert state.load_error == campaigns_state._LOAD_FAILED and state.failed
    assert state.banner == ""
    reading(fail=False)
    await state._load(force=False)
    assert state.load_error == "" and state.ready and not state.failed
    state.banner = "Promoción detenida."  # the result of an action
    reading(fail=True)
    await state._load(force=True)
    assert state.load_error and state.ready and not state.failed and state.campaigns == ["promo"]
    reading(fail=False)
    await state._load(force=True)
    assert state.load_error == "" and state.banner == "Promoción detenida."


@pytest.mark.parametrize("fail", [True, False])
async def test_campaigns_a_late_answer_of_the_previous_number_is_dropped(monkeypatch, fail):
    state = campaigns_state.WhatsAppCampaignsState()
    number = [str(_B)]

    async def scope(self: Any) -> tuple[str, UUID, str]:
        return number[0], _T, "a@b.co"

    def rows(tenant_id: UUID, connection_id: UUID) -> list[str]:
        number[0] = str(_T)  # the owner switched while this answer was on its way…
        state.loading_for = str(_T)  # …and the new number is already loading
        if fail:
            raise _DOWN
        return ["promo"]

    monkeypatch.setattr(campaigns_state.WhatsAppCampaignsState, "_scope", scope)
    monkeypatch.setattr(campaigns_state, "campaign_rows", rows)
    await state._load(force=False)
    assert state.load_error == "" and state.campaigns == []
    assert state.loading_for == str(_T)


async def test_contacts_a_failed_read_is_its_own_error_and_keeps_what_was_read(monkeypatch):
    state = contacts_state.WhatsAppContactsState()

    async def tenant(self: Any) -> tuple[str, UUID]:
        return "t", _T

    def reading(*, fail: bool) -> None:
        def rows(tenant_id: UUID, *, include_revoked: bool) -> list[str]:
            if fail:
                raise _DOWN
            return ["cliente"]

        monkeypatch.setattr(contacts_state, "list_opt_ins", rows)

    monkeypatch.setattr(contacts_state.WhatsAppContactsState, "_tenant", tenant)
    reading(fail=True)
    await state._load(force=False)
    assert state.load_error == contacts_state._LOAD_FAILED and state.failed
    reading(fail=False)
    await state._load(force=False)
    assert state.load_error == "" and state.ready
    state.banner = "Listo."
    reading(fail=True)
    await state._load(force=True)
    assert state.load_error and state.ready and state.opt_ins == ["cliente"]
    reading(fail=False)
    await state._load(force=True)
    assert state.load_error == "" and state.banner == "Listo."


async def test_qr_a_failed_read_is_its_own_error_and_a_create_error_is_not_one(monkeypatch):
    state = whatsapp_state.WhatsAppState()
    state.selected_connection_id = str(_B)

    async def tenant(self: Any) -> tuple[str, UUID]:
        return "t", _T

    async def unreadable(tenant_id: UUID, connection_id: UUID) -> list[Any]:
        raise _DOWN

    async def readable(tenant_id: UUID, connection_id: UUID) -> list[Any]:
        return []

    monkeypatch.setattr(whatsapp_state.WhatsAppState, "_session_tenant", tenant)

    async def not_created(tenant_id: UUID, connection_id: UUID, message: str) -> None:
        raise _DOWN

    monkeypatch.setattr(whatsapp_state, "create_qr_code", not_created)
    state.qr_text = "hola"
    _ = [e async for e in whatsapp_state.WhatsAppState.create_qr.fn(state)]
    assert state.qr_banner != "" and state.qr_load_error == "" and not state.qr_failed
    monkeypatch.setattr(whatsapp_state, "list_qr_codes", unreadable)
    await state._load_qr(force=False)
    assert state.qr_load_error != "" and state.qr_failed
    monkeypatch.setattr(whatsapp_state, "list_qr_codes", readable)
    await state._load_qr(force=False)
    assert state.qr_load_error == "" and state.qr_ready


def _rendered(component: rx.Component) -> str:
    return json.dumps(component.render(), default=str)


@pytest.mark.parametrize(
    ("build", "handler"),
    [
        (campaigns_tab, "whats_app_campaigns_state.reload"),
        (templates_tab, "whats_app_templates_state.reload"),
        (contacts_tab, "whats_app_contacts_state.reload"),
        (menu_tab, "whats_app_menu_state.reload"),
        (profile_tab, "whats_app_state.reload_profile"),
        (qr_tab, "whats_app_state.reload_qr"),
        (payments_tab, "whats_app_payments_state.ensure_loaded"),
        (map_point_block, "whats_app_location_state.ensure_loaded"),
        (lambda: _whatsapp_body(mine=rx.Var.create(True)), "whats_app_state.load_numbers"),
    ],
)
def test_each_failed_load_renders_its_own_reload(build: Callable[[], rx.Component], handler: str):
    text = _rendered(build())
    assert "Reintentar" in text
    assert handler in text
    assert "Volver a leer los" not in text and "Volver a leer las" not in text


def test_a_saved_draft_asks_before_it_spends() -> None:
    source = inspect.getsource(whatsapp_tab_campaigns._detail_footer)
    assert "on_confirm=S.launch_campaign(S.detail_id)" in source
    assert "on_click=S.launch_campaign" not in source


def test_no_load_failure_text_names_a_campaign_a_template_or_a_contact() -> None:
    texts = [
        campaigns_state._LOAD_FAILED,
        campaigns_state._WIZARD_LOAD_FAILED,
        templates_state._LOAD_FAILED,
        contacts_state._LOAD_FAILED,
        menu_state._LOAD_FAILED,
        whatsapp_state._LOAD_FAILED,
        location_vm.LOAD_FAILED,
        LOAD_FAILED,
    ]
    for text in texts:
        assert text.startswith("No pudimos cargar")
        assert "campaña" not in text and "plantilla" not in text and "contacto" not in text
    # Only the ones with a «Reintentar» beside them promise it.
    assert "Reintentar" not in campaigns_state._WIZARD_LOAD_FAILED
    assert "Reintentar" not in templates_state._ACTION_FAILED
