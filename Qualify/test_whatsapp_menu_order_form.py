"""What the menu editor says about the order form (m-25434832): one test per row of the ticket's
tables, that the notes about paying say what the engine does, and reading the form again.
What happens after the FORM is sent is proven in
`packages/api/tests/test_whatsapp_flow_payment.py`."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.whatsapp.menus import MenuNeedsOrderFlow
from qualify_api.whatsapp.menus.engine import (
    CTX_ORDER,
    PAYMENT_NODE_ID,
    Inbound,
    PaymentOption,
    SendText,
    ThreadMenuState,
    step,
)
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.schema import MenuDefinition
from sqlalchemy.exc import SQLAlchemyError

from . import whatsapp_form_provider as provider
from . import whatsapp_menu_map_state as map_module
from . import whatsapp_menu_state as module
from . import whatsapp_order_form_vm as vm
from . import whatsapp_tab_menu as tab
from .menu_map_vm import MENU_MAP_SWITCH
from .test_whatsapp_menu_publish import (
    CONNECTION,
    V1,
    _detail,
    _fake_publish,
    _Proxy,
    _run,
    _state,
    _version,
)
from .whatsapp_form_state import WhatsAppFormState
from .whatsapp_menu_route import LOOSE_FORM, menu_route
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_vm import definition_to_form
from .whatsapp_state import WhatsAppState

FACTS: dict[str, Any] = {
    "revision": 3,
    "published_status": "PUBLISHED",
    "same_as_published": True,
    "menu_use": "live",
}
NEVER_PUBLISHED = {"published_status": None, "same_as_published": False, "menu_use": "none"}
CHANGE, EDIT = "Cambiar mi formulario", vm.ACTION_EDIT
NOTICE = "WhatsApp limitó tu formulario."


def _status(
    ready: bool = True, notice: str = "", loose: bool = False, **facts: object
) -> vm.OrderFormStatus:
    return vm.order_form_status(ready=ready, notice=notice, facts=FACTS | facts, loose=loose)


# --- how the form is ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("found", "text", "button"),
    [
        (_status(), "Tu formulario está funcionando en tu menú.", CHANGE),
        (
            _status(menu_use="none"),
            "Tu formulario está listo. Falta publicar tu menú para que tus clientes lo vean.",
            CHANGE,
        ),
        (
            _status(menu_use="paused"),
            "Tu formulario está listo, pero tu menú está en pausa.",
            CHANGE,
        ),
        (
            _status(same_as_published=False),
            "Tus clientes ven el formulario anterior. Publica tus cambios para que vean el nuevo.",
            CHANGE,
        ),
        (
            _status(ready=False, **NEVER_PUBLISHED),
            "Te falta publicar tu formulario. Hasta entonces no puedes publicar este menú.",
            "Seguir con mi formulario",
        ),
        (
            _status(ready=False, revision=0, **NEVER_PUBLISHED),
            "Todavía no tienes tu formulario de pedido, así que el menú no se puede publicar "
            "con este paso.",
            "Armar mi formulario",
        ),
    ],
    ids=["funciona", "menu_sin_publicar", "menu_en_pausa", "cambios", "sin_publicar", "no_existe"],
)
def test_the_form_as_it_is(found: vm.OrderFormStatus, text: str, button: str) -> None:
    blocks = "publicar este menú" in text or "no se puede publicar" in text
    assert found == vm.OrderFormStatus(text, button, EDIT, warns=blocks)


def test_a_form_whatsapp_limited_can_be_changed_and_asks_for_help() -> None:
    assert _status(notice=NOTICE) == vm.OrderFormStatus(
        NOTICE, CHANGE, EDIT, asks_help=True, warns=True
    )


def test_a_form_whatsapp_blocked_only_asks_for_help() -> None:
    found = _status(ready=False, notice=NOTICE, published_status="BLOCKED")
    assert found == vm.OrderFormStatus(NOTICE, asks_help=True, warns=True)


@pytest.mark.parametrize("ready", [True, False])
def test_a_form_that_could_not_be_read_claims_nothing(ready: bool) -> None:
    for facts in ({}, None):
        found = vm.order_form_status(ready=ready, notice="", facts=facts)
        assert (found.text, found.button, found.action) == (
            "No pudimos revisar tu formulario.",
            "Intentar de nuevo",
            vm.ACTION_RETRY,
        )


def test_the_notice_goes_first_then_the_menu_then_the_changes() -> None:
    """No customer sees «el formulario anterior» while no live menu has the form."""
    changed: dict[str, Any] = {"same_as_published": False}
    assert _status(notice=NOTICE, **changed).text == NOTICE
    assert vm.order_form_status(ready=True, notice=NOTICE, facts={}).text == NOTICE
    assert _status(**changed, menu_use="paused").text == vm.FORM_MENU_PAUSED
    assert _status(**changed, menu_use="none").text == vm.FORM_MENU_UNPUBLISHED
    assert _status(**changed, menu_use="live").text == vm.FORM_CHANGED


def test_a_loose_form_that_works_says_it_is_not_connected() -> None:
    loose = "Tu formulario está listo, pero todavía no está conectado a tu menú."
    assert _status(loose=True, menu_use="none") == vm.OrderFormStatus(
        loose, CHANGE, EDIT, says_loose=True
    )
    here = "Tu formulario funciona en el menú que ven tus clientes, pero no está conectado en este."
    assert _status(loose=True, menu_use="live") == vm.OrderFormStatus(
        here, CHANGE, EDIT, says_loose=True
    )
    changed = _status(loose=True, menu_use="live", same_as_published=False)
    assert changed.text == vm.FORM_CHANGED and not changed.says_loose
    assert _status(loose=True, menu_use="paused").text == vm.FORM_MENU_PAUSED
    assert _status(loose=True, notice=NOTICE).text == NOTICE
    assert _status(loose=True, ready=False, **NEVER_PUBLISHED).text == vm.FORM_UNPUBLISHED


def test_nothing_saved_is_never_told_as_changes() -> None:
    assert _status(revision=0, same_as_published=False).text == vm.FORM_WORKING


def test_the_form_with_todays_prices_alone_is_not_told_as_changed() -> None:
    """The service compares with the fixed form only; here WhatsApp blocked that one."""
    found = _status(published_status="BLOCKED", same_as_published=False)
    assert found.text == vm.FORM_WORKING


# --- what happens when ordering -------------------------------------------------------------


def _with(**changes: dict[str, Any]) -> MenuDefinition:
    data = BIANKI_DEMO_MENU.model_dump(mode="json")
    data["nodes"].update(changes)
    return MenuDefinition.model_validate(data)


FORM_STEP = {"kind": "flow", "body": "Pide aquí", "cta": "Hacer pedido"}


def _connected() -> MenuDefinition:
    data = _with(formulario=FORM_STEP).model_dump(mode="json")
    data["nodes"]["inicio"]["options"][1]["next"] = "formulario"
    return MenuDefinition.model_validate(data)


def _notes(
    menu: MenuDefinition, *, live_form: bool = False, payments: int = 1
) -> dict[str, vm.OrderNotes]:
    form = definition_to_form(menu)
    notes = vm.order_notes(form, menu_route(form), live_form=live_form, payments=payments)
    assert len(notes) == len(form.nodes)
    return {n.node_id: note for n, note in zip(form.nodes, notes) if note != vm.OrderNotes()}


def _form_note(**kw: Any) -> vm.OrderNotes:
    return _notes(_with(formulario=FORM_STEP), **kw)["formulario"]


ARRIVES = "Te llega el pedido al chat y ya puedes responder."
ASKS = "Le preguntamos cómo quiere pagar."


def test_the_form_where_the_customer_types_the_product() -> None:
    assert _form_note() == vm.OrderNotes(
        intro="Tu cliente escribe lo que quiere.",
        then=[
            ARRIVES,
            ASKS,
            "Tú le confirmas el total y, si no paga al recibir, le mandas los datos para pagar.",
        ],
    )


def test_the_form_with_products_and_todays_prices() -> None:
    assert _form_note(live_form=True) == vm.OrderNotes(
        intro="Tu cliente elige de tus productos, con los precios de hoy.",
        then=[
            ARRIVES,
            ASKS,
            "Si los precios no cambiaron y tienes existencias, le mandamos el total y la "
            "información de la forma de pago que elija. Si no, tú le confirmas el total y, si no "
            "paga al recibir, le mandas los datos para pagar.",
        ],
    )


@pytest.mark.parametrize("live_form", [False, True])
def test_a_form_without_active_payment_methods(live_form: bool) -> None:
    assert _form_note(live_form=live_form, payments=0) == vm.OrderNotes(
        intro=vm.PICKS_PRODUCT if live_form else vm.TYPES_PRODUCT,
        payment="Tú acuerdas el pago con tu cliente.",
        adds_payments=True,
    )


@pytest.mark.parametrize("live_form", [False, True])
def test_a_form_with_unreadable_payment_methods(live_form: bool) -> None:
    assert _form_note(live_form=live_form, payments=-1) == vm.OrderNotes(
        intro=vm.PICKS_PRODUCT if live_form else vm.TYPES_PRODUCT,
        payment="No pudimos revisar tus formas de pago.",
    )


def test_a_blocked_form_tells_no_steps() -> None:
    form = definition_to_form(_with(formulario=FORM_STEP))
    for payments in (-1, 0, 1):
        notes = vm.order_notes(
            form, menu_route(form), live_form=False, payments=payments, blocked=True
        )
        assert notes[[n.node_id for n in form.nodes].index("formulario")] == vm.OrderNotes()


BEFORE = "Antes de pasarte el chat, le preguntamos cómo quiere pagar."
INSTEAD = (
    "Si viene de un pedido y elige una forma de pago, recibe esa información en lugar de este "
    "mensaje."
)


def test_the_summary_with_payment_methods_marks_the_last_exit_and_the_person() -> None:
    assert _notes(BIANKI_DEMO_MENU) == {
        "direccion": vm.OrderNotes(exit_keys=["next"], exit_note=BEFORE),
        "pedido_confirmado": vm.OrderNotes(person_note=INSTEAD),
    }


def test_the_summary_without_payment_methods_only_offers_to_add_them() -> None:
    assert _notes(BIANKI_DEMO_MENU, payments=0) == {"resumen": vm.OrderNotes(adds_payments=True)}


def test_the_summary_with_unreadable_payment_methods() -> None:
    assert _notes(BIANKI_DEMO_MENU, payments=-1) == {
        "resumen": vm.OrderNotes(payment="No pudimos revisar tus formas de pago.")
    }


def test_a_summary_no_customer_reaches_marks_nothing() -> None:
    form = definition_to_form(BIANKI_DEMO_MENU)
    route = menu_route(form)
    loose = replace(route.steps["resumen"], is_loose=True)
    route = replace(route, steps=route.steps | {"resumen": loose})
    notes = vm.order_notes(form, route, live_form=False, payments=1)
    assert all(note == vm.OrderNotes() for note in notes)


# --- the notes of the summary say what the engine does --------------------------------------

METHOD = PaymentOption(id="m1", name="Zelle", currency="USD", instructions="pagos@example.com")
PERSON_TEXT = "Ya te atiende una persona."
#: The line has no price and is in no catalog: the summary's question depends on neither.
LINE = {"product_id": "p1", "name": "Arepa", "price": None, "currency": None, "qty": 1}


def _direct() -> MenuDefinition:
    data = BIANKI_DEMO_MENU.model_dump(mode="json")
    data["nodes"]["resumen"]["confirm_next"] = "pedido_confirmado"
    return MenuDefinition.model_validate(data)


def _two_questions() -> MenuDefinition:
    """«Confirmar» → nombre → dirección → a person."""
    data = BIANKI_DEMO_MENU.model_dump(mode="json")
    nodes = data["nodes"]
    nodes["nombre"] = nodes["direccion"] | {"field": "nombre", "next": "direccion"}
    nodes["resumen"]["confirm_next"] = "nombre"
    return MenuDefinition.model_validate(data)


@pytest.mark.parametrize(
    "menu", [_direct(), BIANKI_DEMO_MENU, _two_questions()], ids=["directo", "una", "dos"]
)
def test_the_question_comes_at_the_marked_exit_and_replaces_the_persons_text(
    menu: MenuDefinition,
) -> None:
    data = menu.model_dump(mode="json")
    data["nodes"]["pedido_confirmado"]["message"] = PERSON_TEXT
    menu = MenuDefinition.model_validate(data)
    notes = _notes(menu)
    marked = {(i, key) for i, note in notes.items() for key in note.exit_keys}

    state = ThreadMenuState(node_id="resumen", context={CTX_ORDER: [dict(LINE)]})
    inbound, key = Inbound.button_reply("confirm"), "confirm"
    for _ in range(5):
        at = state.node_id
        result = step(menu, state, inbound, payment_methods=(METHOD,))
        state = result.state
        if state.node_id == PAYMENT_NODE_ID:
            break
        assert (at, key) not in marked and not result.handed_off
        inbound, key = Inbound.text("Calle 1 con 2"), "next"
    assert marked == {(at, key)}
    assert [i for i, note in notes.items() if note.person_note] == ["pedido_confirmado"]

    def said(answer: str) -> list[str]:
        done = step(menu, state, Inbound.button_reply(answer), payment_methods=(METHOD,))
        assert done.handed_off
        return [a.body for a in done.actions if isinstance(a, SendText)]

    assert PERSON_TEXT not in said("pay:m1")
    assert PERSON_TEXT in said("pay:other")  # only a chosen method replaces it


# --- reading the form -----------------------------------------------------------------------


def test_the_facts_come_from_the_forms_service(monkeypatch: pytest.MonkeyPatch) -> None:
    tenant, phone = uuid4(), uuid4()

    def load(*who: object) -> object:
        assert who == (tenant, phone)
        return SimpleNamespace(**{k: v for k, v in FACTS.items() if k != "menu_use"})

    service = SimpleNamespace(load=load, menu_use=lambda *who: "live")
    monkeypatch.setattr(provider, "_service", lambda: service)
    assert provider.order_form_facts(tenant, phone) == FACTS

    def broken(*who: object) -> str:
        raise RuntimeError("db down")

    service.menu_use = broken
    assert provider.order_form_facts(tenant, phone) == {}


class Number:
    """What the reads of the form answer, for the number on screen."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.ready, self.live, self.facts = True, None, dict(FACTS)
        self.fail: Exception | None = None
        self.during = lambda: None
        self.payments: tuple[PaymentOption, ...] | None = None

        def ready(*_: object) -> bool:
            if self.fail:
                raise self.fail
            answer = self.ready
            self.during()
            return answer

        for name, fake in (
            ("has_order_flow", ready),
            ("list_order_forms", lambda *_: []),
            ("live_form_notice", lambda *_: self.live),
            ("order_form_facts", lambda *_: dict(self.facts)),
        ):
            monkeypatch.setattr(module, name, fake)
        self.menu = _state(monkeypatch)
        monkeypatch.setattr(module, "_payment_options", lambda *_: self.payments)
        self.menu.loaded_for = CONNECTION

    async def refresh(self) -> None:
        await WhatsAppMenuState.refresh_order_form.fn(_Proxy(self.menu))  # type: ignore[attr-defined]


@pytest.fixture
def number(monkeypatch: pytest.MonkeyPatch) -> Number:
    return Number(monkeypatch)


async def test_publishing_another_kind_of_form_shows_it_and_keeps_the_draft(
    number: Number,
) -> None:
    """The number used the form with today's prices; the owner published other questions, so
    customers get the one where they type the product."""
    menu = number.menu
    menu._apply(definition_to_form(_connected()), edited=False)
    number.payments, number.live = (METHOD,), ""
    await number.refresh()
    at = [n.node_id for n in menu.nodes].index("formulario")
    assert menu.order_form_live and menu.order_notes[at].intro == vm.PICKS_PRODUCT
    menu.set_welcome("Sin guardar")
    before = (menu._form(), menu.dirty, list(menu._undo_stack), menu._undo_last)

    number.live, number.facts = None, FACTS | {"menu_use": "none"}
    await number.refresh()

    assert menu.order_notes[at].intro == vm.TYPES_PRODUCT and not menu.order_form_live
    assert menu.order_form_status.text == vm.FORM_MENU_UNPUBLISHED
    assert (menu._form(), menu.dirty, list(menu._undo_stack), menu._undo_last) == before
    assert menu.dirty and menu.welcome == "Sin guardar"


async def test_an_older_read_never_replaces_a_newer_one(number: Number) -> None:
    menu = number.menu
    menu._order_form_facts = {"newer": True}
    number.during = lambda: setattr(menu, "_order_form_read", 1)
    await number.refresh()
    assert menu._order_form_facts == {"newer": True} and not menu.order_form_ready


async def test_a_refresh_that_fails_says_so_and_changes_nothing_else(number: Number) -> None:
    menu = number.menu
    await number.refresh()
    number.fail = SQLAlchemyError()
    await number.refresh()
    assert menu.order_form_status.action == vm.ACTION_RETRY
    assert menu.order_form_ready and not menu.load_error
    number.fail = None
    await number.refresh()  # «Intentar de nuevo»
    assert menu.order_form_status.text == vm.FORM_WORKING


async def test_a_refresh_that_fails_drops_what_whatsapp_said_before(number: Number) -> None:
    menu = number.menu
    number.live = NOTICE
    await number.refresh()
    assert menu.order_form_status.text == NOTICE
    number.fail = SQLAlchemyError()
    await number.refresh()
    assert menu.order_form_status.text == vm.FORM_UNREADABLE and menu.order_form_ready


async def test_coming_back_reads_the_payment_methods_and_the_form_and_keeps_the_draft(
    number: Number, monkeypatch: pytest.MonkeyPatch
) -> None:
    """«Agregar formas de pago» leaves the tab with the number loaded."""
    menu = number.menu
    number.payments = ()
    menu._apply(definition_to_form(_with(formulario=FORM_STEP)), edited=False)
    await number.refresh()
    at = [n.node_id for n in menu.nodes].index("formulario")
    assert menu.order_notes[at].adds_payments
    menu.set_welcome("Sin guardar")
    before = (menu._form(), menu.dirty, list(menu._undo_stack), menu._undo_last)

    monkeypatch.setattr(module, "menu_overview", lambda *_: pytest.fail("loaded all again"))
    number.payments, number.facts = (METHOD,), FACTS | {"menu_use": "paused"}
    events = await _run(WhatsAppMenuState.ensure_loaded, menu)
    assert len(events) == 1 and "refresh_order_form" in str(events)
    await number.refresh()

    assert menu.payments_offered == 1 and menu._payment_options == [METHOD]
    assert menu.order_notes[at].then and not menu.order_notes[at].adds_payments
    assert menu.order_form_status.text == vm.FORM_MENU_PAUSED
    assert (menu._form(), menu.dirty, list(menu._undo_stack), menu._undo_last) == before
    assert menu.dirty and not menu.loading_for


async def test_a_published_menu_with_a_loose_form_does_not_say_it_works(number: Number) -> None:
    menu = number.menu
    menu._apply(definition_to_form(_with(formulario=FORM_STEP)), edited=False)
    number.facts = FACTS | {"menu_use": "none"}  # as the service answers for a loose step
    await number.refresh()
    assert menu.has_loose_form and menu.order_form_status.text == vm.FORM_NOT_CONNECTED


async def test_a_form_blocked_shows_no_steps_in_the_editor(number: Number) -> None:
    menu = number.menu
    menu._apply(definition_to_form(_with(formulario=FORM_STEP)), edited=False)
    menu.selected_node = [n.node_id for n in menu.nodes].index("formulario")
    await number.refresh()
    assert menu.selected_orders.intro
    number.ready, number.live = False, NOTICE
    await number.refresh()
    assert menu.selected_orders == vm.OrderNotes()


async def test_a_tab_from_before_the_deploy_offers_to_try_again(number: Number) -> None:
    number.menu.order_form_ready = True  # all that its stored session has
    assert number.menu.order_form_status.action == vm.ACTION_RETRY


async def test_a_number_still_loading_is_left_to_its_load(number: Number) -> None:
    number.menu.loaded_for = ""
    await number.refresh()
    assert not number.menu.order_form_ready and number.menu._order_form_facts == {}


@pytest.fixture
def loading(number: Number, monkeypatch: pytest.MonkeyPatch) -> Number:
    scope = SimpleNamespace(phone_row_id=uuid4(), brand_id=None, brand_name="", business_name="")
    for name, value in (
        ("number_scope", scope),
        ("menu_overview", (number.menu.menus, [])),
        ("preview_catalog", []),
        ("_notice_show_for", False),
        ("_payment_options", None),
        ("business_currency", "COP"),
    ):
        monkeypatch.setattr(module, name, lambda *a, _v=value: _v)
    monkeypatch.setattr(module.inbox_provider, "tenant_zone", lambda *a: None)
    return number


async def test_a_status_that_cannot_be_read_never_breaks_the_menu(loading: Number) -> None:
    loading.facts = {}
    await _run(WhatsAppMenuState.reload, loading.menu)
    menu = loading.menu
    assert not menu.load_error and menu.has_menu and menu.order_form_ready
    assert menu.order_form_status.action == vm.ACTION_RETRY
    # Neither could the payment methods.
    assert [n.payment for n in menu.order_notes if n.payment] == [vm.PAYMENTS_UNREADABLE]


async def test_a_refresh_during_a_load_wins_over_what_the_load_read_before(
    loading: Number,
) -> None:
    menu = loading.menu

    def published_meanwhile() -> None:
        loading.during = lambda: None
        loading.facts = FACTS | {"menu_use": "paused"}
        asyncio.run(loading.refresh())
        loading.facts = FACTS

    loading.during = published_meanwhile
    await _run(WhatsAppMenuState.reload, menu)
    assert menu.order_form_status.text == vm.FORM_MENU_PAUSED


@pytest.mark.parametrize("ready", [True, False])
async def test_publishing_or_pausing_the_menu_reads_the_form_again(
    number: Number, monkeypatch: pytest.MonkeyPatch, ready: bool
) -> None:
    """Without a form that works, its status does not depend on the menu."""
    menu = number.menu
    menu.order_form_ready = ready
    detail = _detail([_version(V1, 1, live=True)], published=True)
    monkeypatch.setattr(module, "publish_version", _fake_publish([]))
    monkeypatch.setattr(module, "set_paused", lambda *a: detail)
    published = await _run(WhatsAppMenuState.publish_current, menu)
    paused = await WhatsAppMenuState.toggle_pause.fn(_Proxy(menu), True)  # type: ignore[attr-defined]
    for events in (published, paused):
        assert ("refresh_order_form" in str(events)) is ready


async def test_a_menu_refused_for_its_form_reads_the_form_again(
    number: Number, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(*a: object, **k: object) -> None:
        raise MenuNeedsOrderFlow(uuid4())

    monkeypatch.setattr(module, "publish_version", refuse)
    events = await _run(WhatsAppMenuState.publish_current, number.menu)
    assert len(events) == 1 and "refresh_order_form" in str(events)


@pytest.mark.parametrize("closes", [True, False])
async def test_the_phones_back_out_of_the_form_reads_it_again(
    monkeypatch: pytest.MonkeyPatch, closes: bool
) -> None:
    form = WhatsAppFormState()
    form.is_open, form.dirty = True, not closes  # with changes it asks first
    form._owner = (str(uuid4()), CONNECTION)

    async def get_state(self: object, cls: type) -> object:
        return form if cls is WhatsAppFormState else SimpleNamespace()

    monkeypatch.setattr(WhatsAppState, "get_state", get_state)
    state = WhatsAppState()
    state.selected_connection_id = CONNECTION
    after = await WhatsAppState.prepare_flow_address.fn(state)  # type: ignore[attr-defined]
    assert form.is_open is not closes
    assert ("refresh_order_form" in str(after)) is closes
    form.is_open, form.dirty = True, not closes
    events = await WhatsAppState.enter_history.fn(state, {})  # type: ignore[attr-defined]
    assert ("refresh_order_form" in str(events)) is closes


async def test_try_again_is_busy_while_it_reads_and_ends_even_when_it_fails(
    number: Number,
) -> None:
    menu = number.menu
    seen: list[bool] = []
    number.during = lambda: seen.append(menu.order_form_reading)
    await number.refresh()
    number.fail = SQLAlchemyError()
    await number.refresh()
    assert seen == [True] and not menu.order_form_reading


# --- on screen ------------------------------------------------------------------------------


async def test_the_open_map_shows_the_form_read_again_and_the_closed_one_computes_nothing(
    number: Number, monkeypatch: pytest.MonkeyPatch
) -> None:
    menu = number.menu
    monkeypatch.setenv(MENU_MAP_SWITCH, "view")
    draft = map_module.map_draft
    monkeypatch.setattr(map_module, "map_draft", lambda *a, **k: pytest.fail("computed closed"))
    menu._apply(definition_to_form(_connected()), edited=False)
    await number.refresh()
    assert menu.map_texts == {}

    monkeypatch.setattr(map_module, "map_draft", draft)
    menu.open_map()
    assert menu.map_texts["formulario"]["said"][0]["text"] == vm.FORM_WORKING
    number.ready, number.facts = False, FACTS | NEVER_PUBLISHED
    await number.refresh()
    said = (menu.map_texts | menu.map_patch)["formulario"]["said"]
    assert [(n["text"], n["tone"]) for n in said] == [(vm.FORM_UNPUBLISHED, "warn")]
    assert menu.publish_block_reason == MenuNeedsOrderFlow.message


def test_a_loose_form_is_told_when_publishing_and_does_not_stop_it(number: Number) -> None:
    menu = number.menu
    menu.order_form_ready = True
    menu._apply(definition_to_form(_with(formulario=FORM_STEP)))
    assert menu.has_loose_form and menu.publish_block_reason == ""
    menu.remove_node([n.node_id for n in menu.nodes].index("formulario"))
    assert not menu.has_loose_form


def test_the_open_step_has_its_notes_and_an_old_session_none(number: Number) -> None:
    menu = number.menu
    menu.payments_offered = 1
    menu._apply(definition_to_form(BIANKI_DEMO_MENU), edited=False)
    menu.selected_node = [n.node_id for n in menu.nodes].index("direccion")
    assert menu.selected_orders.exit_note == BEFORE
    menu.order_notes = []
    assert menu.selected_orders == vm.OrderNotes()


def test_each_exit_and_step_places_its_note() -> None:
    """The keys of `RouteExit` are not the field names of the editor."""
    screen = str(tab._kind_fields())
    for key in ("next", "confirm", "next_after_pick"):
        assert f'exit_keys"]?.includes?.("{key}")' in screen or f'.includes("{key}")' in screen
    assert "person_note" in str(tab._step_detail())
    assert "adds_payments" in screen
    dialog = str(tab._publish_dialog())
    assert "has_loose_form" in dialog and json.dumps(LOOSE_FORM)[1:-1] in dialog
    # The row marks what the card marks: `warns`.
    row = str(tab._step_row(WhatsAppMenuState.nodes[0], WhatsAppMenuState.selected_node))
    assert '["warns"]' in row
