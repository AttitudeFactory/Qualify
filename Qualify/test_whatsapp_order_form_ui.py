"""The order form (WhatsApp Flow, epic m-25362551) in `/whatsapp`, network-free:

- the menu's «Formulario de pedido» step (m-25362556): form ↔ definition, its errors, the
  preview, and the publish block / `MenuNeedsOrderFlow` on the publish path;
- the template's «Botón para pedir por formulario» (m-25362558): validation, the FLOW
  button Meta receives, the picker and `FlowButtonNotPublished`;
- the owner's warning (m-25362557): which form's notice the screens show.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.whatsapp.menus import MenuNeedsOrderFlow
from qualify_api.whatsapp.menus.engine import SendFlow
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.templates import (
    FlowButtonNotPublished,
    FlowButtonReplaced,
    MemoryTemplateRepository,
    TemplateService,
)

from . import whatsapp_menu_state as menu_module
from .test_whatsapp_menu_publish import _fake_publish, _run, _state
from .test_whatsapp_templates import FakeClient
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_menu_vm import (
    DEFAULT_FLOW_CTA,
    FLOW_PREVIEW_NOTE,
    KIND_FLOW,
    KIND_LIST,
    NO_EMOJI,
    actions_to_messages,
    change_kind,
    definition_to_form,
    form_to_payload,
    new_node,
    validate_form,
)
from .whatsapp_templates_provider import create_template
from .whatsapp_templates_state import WhatsAppTemplatesState, _failure_notice
from .whatsapp_templates_vm import (
    BUTTON_KINDS,
    BUTTONS_FLOW,
    EMPTY_FORM,
    FLOW_BUTTON_KIND_LABEL,
    FLOW_BUTTON_NEEDS_FORM,
    FLOW_BUTTON_NOT_PUBLISHED,
    FLOW_BUTTON_REPLACED,
    FLOW_BUTTON_UNSUPPORTED,
    FLOW_TEXT_TOO_LONG,
    NEWEST_FORM_BLOCKED,
    OrderFormVM,
    TemplateForm,
    build_components,
    first_screen,
    order_form_notice,
    pickable_forms,
    preview_buttons,
    validate_template_form,
    wizard_block,
)

TENANT = UUID("00000000-0000-0000-0000-0000000000a1")
CONNECTION = UUID("00000000-0000-0000-0000-0000000000c1")


def _menu(node: dict[str, Any]) -> MenuDefinition:
    return MenuDefinition.model_validate(
        {
            "version": 1,
            "start_node": "pedido",
            "entry": {"on_first_message": True},
            "nodes": {"pedido": node},
        }
    )


# --- the menu step --------------------------------------------------------------------


def test_the_step_round_trips_and_needs_no_next() -> None:
    definition = _menu({"kind": "flow", "body": "Pide aquí", "cta": "Pedir ya"})
    form = definition_to_form(definition)
    node = form.nodes[0]
    assert node.kind == KIND_FLOW and node.body == "Pide aquí" and node.button_label == "Pedir ya"
    result = validate_form(form)
    assert result.error_count == 0
    assert form_to_payload(form)["nodes"]["pedido"] == {
        "kind": "flow",
        "body": "Pide aquí",
        "header": None,
        "footer": None,
        "cta": "Pedir ya",
        "title": None,
    }


def test_a_new_step_says_hacer_pedido_and_a_list_label_does_not_leak() -> None:
    assert new_node(KIND_FLOW, "f").button_label == DEFAULT_FLOW_CTA
    listed = new_node(KIND_LIST, "l")
    assert change_kind(listed, KIND_FLOW).button_label == DEFAULT_FLOW_CTA
    assert change_kind(change_kind(listed, KIND_FLOW), KIND_LIST).button_label == "Ver opciones"


@pytest.mark.parametrize(("cta", "fragment"), [("Pedir 🍔", NO_EMOJI), ("x" * 31, "Máximo 30")])
def test_a_bad_button_text_is_said_under_the_button(cta: str, fragment: str) -> None:
    form = definition_to_form(_menu({"kind": "flow", "body": "Pide", "cta": "Pedir"}))
    form = dataclasses.replace(form, nodes=[dataclasses.replace(form.nodes[0], button_label=cta)])
    result = validate_form(form)
    assert fragment in result.form.nodes[0].errors["button_label"]


def test_the_preview_shows_the_button_and_what_happens_next() -> None:
    messages = actions_to_messages([SendFlow(body="Pide aquí", cta="Hacer pedido")], 0)
    assert [m.direction for m in messages] == ["out", "note"]
    assert "[Hacer pedido]" in messages[0].text and messages[1].text == FLOW_PREVIEW_NOTE
    assert len({m.key for m in messages}) == 2


def _with_flow_step(monkeypatch: pytest.MonkeyPatch, *, ready: bool) -> WhatsAppMenuState:
    state = _state(monkeypatch)
    state.order_form_ready = ready
    state.open_map()
    state.add_node(KIND_FLOW)
    state.set_node_field("body", "Llena el formulario y te lo preparamos.")
    assert state.error_count == 0
    return state


def test_without_a_form_the_menu_cannot_be_published(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _with_flow_step(monkeypatch, ready=False)
    assert state.needs_order_form and not state.can_publish
    assert state.publish_block_reason == MenuNeedsOrderFlow.message
    state.order_form_ready = True
    assert state.can_publish and state.publish_block_reason == ""


async def test_a_refused_publish_resets_and_says_why_by_the_button(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _with_flow_step(monkeypatch, ready=True)
    calls: list[str] = []
    monkeypatch.setattr(menu_module, "save_version", lambda *a, **k: _saved(state, calls))

    async def refused(*a: object, **kw: object) -> object:
        raise MenuNeedsOrderFlow("v")

    monkeypatch.setattr(menu_module, "publish_version", refused)
    await _run(WhatsAppMenuState.publish_current, state)
    assert not state.publishing and not state.saving
    assert state.publish_block_reason == MenuNeedsOrderFlow.message


def _saved(state: WhatsAppMenuState, calls: list[str]) -> object:
    from .test_whatsapp_menu_publish import V2, _detail, _version

    calls.append("save")
    return _detail([_version(V2, 2)], published=False)


async def test_publishing_with_a_form_still_works(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _with_flow_step(monkeypatch, ready=True)
    calls: list[str] = []
    monkeypatch.setattr(menu_module, "save_version", lambda *a, **k: _saved(state, calls))
    monkeypatch.setattr(menu_module, "publish_version", _fake_publish(calls))
    await _run(WhatsAppMenuState.publish_current, state)
    assert calls[0] == "save" and calls[1].startswith("publish:")


# --- the template button --------------------------------------------------------------


def _flow_form(**overrides: Any) -> TemplateForm:
    base = dataclasses.replace(
        EMPTY_FORM,
        name="pide_aqui",
        body="Haz tu pedido sin escribir.",
        button_kind=BUTTONS_FLOW,
        flow_text="Hacer pedido",
        flow_id="meta-flow-1",
        flow_screen="PEDIDO",
    )
    return dataclasses.replace(base, **overrides)


def test_the_button_kind_is_named_once() -> None:
    assert (BUTTONS_FLOW, FLOW_BUTTON_KIND_LABEL) in BUTTON_KINDS


def test_the_flow_button_meta_receives() -> None:
    form = _flow_form()
    assert validate_template_form(form) == ""
    assert build_components(form)[-1] == {
        "type": "BUTTONS",
        "buttons": [
            {
                "type": "FLOW",
                "text": "Hacer pedido",
                "flow_id": "meta-flow-1",
                "navigate_screen": "PEDIDO",
                "flow_action": "navigate",
            }
        ],
    }
    assert preview_buttons(form) == ["Hacer pedido"]
    # a campaign can send it: the backend adds the button's signed token
    assert wizard_block("marketing", build_components(form)) == ""


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"flow_text": "x" * 26}, FLOW_TEXT_TOO_LONG),
        ({"flow_text": " "}, "Escribe el texto del botón."),
        ({"flow_id": ""}, FLOW_BUTTON_NEEDS_FORM),
        ({"flow_screen": ""}, "Elige tu formulario de pedido."),
    ],
)
def test_the_flow_button_validation(overrides: dict[str, Any], message: str) -> None:
    assert validate_template_form(_flow_form(**overrides)) == message


def test_the_first_screen_comes_from_the_flow_json() -> None:
    assert first_screen({"version": "7.0", "screens": [{"id": "PEDIDO"}, {"id": "FIN"}]}) == (
        "PEDIDO"
    )
    assert first_screen(None) == "" and first_screen({"screens": []}) == ""


def _vm(flow_id: str, status: str, *, screen: str = "PEDIDO", notice: str = "") -> OrderFormVM:
    return OrderFormVM(
        flow_id=flow_id,
        name=f"Pedido {flow_id}",
        status=status,
        first_screen=screen,
        notice=notice,
        sendable=status in ("PUBLISHED", "THROTTLED"),
    )


def test_the_picker_offers_only_sendable_forms_with_a_screen() -> None:
    forms = [_vm("a", "BLOCKED"), _vm("b", "THROTTLED"), _vm("c", "PUBLISHED", screen="")]
    assert [f.flow_id for f in pickable_forms(forms)] == ["b"]


def test_the_warning_follows_the_form_a_menu_sends() -> None:
    blocked = _vm("a", "BLOCKED", notice="bloqueado")
    throttled = _vm("b", "THROTTLED", notice="limitado")
    assert order_form_notice([blocked, throttled]) == "limitado"  # the sendable one wins
    assert order_form_notice([blocked]) == "bloqueado"
    assert order_form_notice([_vm("c", "PUBLISHED")]) == ""
    assert order_form_notice([]) == ""


def test_the_state_preselects_the_only_form_and_builds_its_screen() -> None:
    state = WhatsAppTemplatesState()
    state.order_forms = [_vm("a", "BLOCKED", notice="bloqueado"), _vm("b", "PUBLISHED")]
    state.set_button_kind(BUTTONS_FLOW)
    assert state.form_flow_id == "b" and state.flow_notice == ""
    assert state._form().flow_screen == "PEDIDO"
    state.set_flow_id("a")  # not pickable: blocked
    assert state.form_flow_id == "b"
    state.order_forms = [_vm("a", "BLOCKED", notice="bloqueado")]
    assert state.flow_notice == "bloqueado"


def test_an_unpublished_form_is_said_in_the_owners_words() -> None:
    assert _failure_notice(FlowButtonNotPublished("meta-flow-1")) == (
        FLOW_BUTTON_NOT_PUBLISHED,
        "warn",
    )


async def test_create_refuses_a_form_that_is_not_published() -> None:
    repo = MemoryTemplateRepository()
    repo.add_number(
        tenant_id=TENANT, connection_id=CONNECTION, waba_id="waba-1", phone_row_id=uuid4()
    )
    client = FakeClient()

    async def factory(*, tenant_id: UUID, connection_id: UUID) -> FakeClient:
        return client

    flows = SimpleNamespace(
        list=lambda **kw: [SimpleNamespace(meta_flow_id="meta-flow-1", status="DRAFT")]
    )
    service = TemplateService(repo, factory, flows)  # type: ignore[arg-type]
    with pytest.raises(FlowButtonNotPublished):
        await create_template(TENANT, CONNECTION, _flow_form(), service=service)
    assert client.created == []


def test_the_wizard_refuses_flow_buttons_a_campaign_cannot_send() -> None:
    body = {"type": "BODY", "text": "Hola"}
    button = build_components(_flow_form())[-1]["buttons"][0]
    two = {"type": "BUTTONS", "buttons": [button, {**button, "text": "Otro"}]}
    assert wizard_block("marketing", [body, two]) == FLOW_BUTTON_UNSUPPORTED
    data_exchange = {"type": "BUTTONS", "buttons": [{**button, "flow_action": "data_exchange"}]}
    assert wizard_block("marketing", [body, data_exchange]) == FLOW_BUTTON_UNSUPPORTED


def test_the_order_forms_are_read_for_the_templates_own_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from . import whatsapp_templates_provider as provider

    phone = uuid4()
    seen: list[UUID] = []

    class _Repo:
        def waba_for_connection(self, *, tenant_id: UUID, connection_id: UUID) -> object:
            return SimpleNamespace(waba_id="waba-1", phone_number_row_id=phone)

    def listed(tenant_id: UUID, phone_row_id: UUID) -> list[object]:
        seen.append(phone_row_id)
        return [
            SimpleNamespace(
                meta_flow_id="m1",
                name="Pedidos",
                status="THROTTLED",
                flow_json={"screens": [{"id": "PEDIDO"}]},
                spec_hash=None,
                replaced_at=None,
                created_at=None,
            )
        ]

    monkeypatch.setattr(provider, "PostgresTemplateRepository", _Repo)
    monkeypatch.setattr(provider, "list_order_flows", listed)
    (form,) = provider.connection_order_forms(TENANT, CONNECTION)
    assert seen == [phone]
    assert (form.first_screen, form.sendable) == ("PEDIDO", True)
    assert "10 clientes por hora" in form.notice


# --- «Escríbenos…»: the shared «Pedir ayuda 1:1» drawer, scoped by its opener ---------


class _SupportProxy:
    """Reflex's StateProxy in a test: `async with self` is a no-op lock."""

    def __init__(self, state: object) -> None:
        object.__setattr__(self, "_state", state)

    async def __aenter__(self) -> _SupportProxy:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def __getattr__(self, name: str) -> object:
        return getattr(self._state, name)

    def __setattr__(self, name: str, value: object) -> None:
        setattr(self._state, name, value)


def _support_state(monkeypatch: pytest.MonkeyPatch, seen: list[dict]) -> Any:
    from . import connections_state as module
    from .connections_state import ConnectionsState

    auth = SimpleNamespace(user_email="duena@example.com", session_tenant_id=str(TENANT))

    async def get_state(self: object, cls: object) -> object:
        return auth

    def request_support(tenant_id: UUID, **kw: Any) -> object:
        seen.append(kw["context"])
        return SimpleNamespace(notified=True, reference="Q-1")

    monkeypatch.setattr(ConnectionsState, "get_state", get_state)
    monkeypatch.setattr(module, "request_support", request_support)
    state = ConnectionsState()
    state.guidance_code, state.guidance_pages = "link_required", 2  # an old connect try
    return state


async def test_the_order_form_request_names_its_screen_and_skips_the_connect_try(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from .connections_state import SUPPORT_SCREEN_ORDER_FORM, ConnectionsState

    seen: list[dict] = []
    state = _support_state(monkeypatch, seen)
    await ConnectionsState.open_support_for.fn(state, SUPPORT_SCREEN_ORDER_FORM, "Mi formulario")
    assert state.support_open and state.support_message == "Mi formulario"
    assert not state.support_has_guidance  # no «Adjuntamos el resultado de tu último intento»
    await ConnectionsState.submit_support.fn(_SupportProxy(state))
    assert seen == [{"screen": SUPPORT_SCREEN_ORDER_FORM}]
    assert state.order_form_support_notice != "" and state.connections_support_notice == ""


async def test_connections_keeps_its_context_and_never_inherits_the_prefill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from .connections_state import SUPPORT_SCREEN_ORDER_FORM, ConnectionsState

    seen: list[dict] = []
    state = _support_state(monkeypatch, seen)
    await ConnectionsState.open_support_for.fn(state, SUPPORT_SCREEN_ORDER_FORM, "Mi formulario")
    ConnectionsState.set_support_open.fn(state, False)
    await ConnectionsState.open_support.fn(state)
    assert state.support_message == "" and state.support_has_guidance
    await ConnectionsState.submit_support.fn(_SupportProxy(state))
    assert seen == [{"screen": "connections", "outcome": "link_required", "pages": 2}]
    assert state.connections_support_notice != "" and state.order_form_support_notice == ""
    ConnectionsState.set_support_open.fn(state, False)
    assert state.support_notice == ""


async def test_reopening_from_the_same_screen_keeps_the_typed_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from .connections_state import SUPPORT_SCREEN_ORDER_FORM, ConnectionsState

    state = _support_state(monkeypatch, [])
    await ConnectionsState.open_support.fn(state)
    ConnectionsState.set_support_message.fn(state, "No me deja conectar")
    ConnectionsState.set_support_open.fn(state, False)
    await ConnectionsState.open_support.fn(state)
    assert state.support_message == "No me deja conectar"
    await ConnectionsState.open_support_for.fn(state, SUPPORT_SCREEN_ORDER_FORM, "Mi formulario")
    assert state.support_message == "Mi formulario"


async def test_an_unknown_screen_opens_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    from .connections_state import ConnectionsState

    state = _support_state(monkeypatch, [])
    await ConnectionsState.open_support_for.fn(state, "otra", "x")
    assert state.support_screen == "connections" and state.support_message == ""


def test_the_owner_never_reads_the_technical_name_nor_picks_a_replaced_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from . import whatsapp_templates_provider as provider

    def row(meta_id: str, replaced_at: datetime | None, day: int) -> SimpleNamespace:
        return SimpleNamespace(
            meta_flow_id=meta_id,
            name="Pedido 1a2b3c4d 9f8e7d6c",
            status="THROTTLED",
            flow_json={"screens": [{"id": "PEDIDO"}]},
            spec_hash="h",
            replaced_at=replaced_at,
            created_at=datetime(2026, 12, day, 12, tzinfo=UTC),
        )

    rows = [row("new", None, 21), row("old", datetime(2026, 12, 21, tzinfo=UTC), 1)]
    monkeypatch.setattr(provider, "list_order_flows", lambda *_: rows)
    forms = provider.list_order_forms(TENANT, uuid4())
    assert [f.name for f in pickable_forms(forms)] == ["Formulario de pedido"]
    assert all("1a2b3c4d" not in f.notice and "tu formulario de pedido:" in f.notice for f in forms)

    monkeypatch.setattr(provider, "tenant_zone", lambda _: UTC)
    rows[1] = row("old", None, 1)
    assert [f.name for f in provider.list_order_forms(TENANT, uuid4())] == [
        "Formulario de pedido (21/12)",
        "Formulario de pedido (01/12)",
    ]


def test_a_blocked_new_form_says_the_previous_one_is_being_sent() -> None:
    blocked = _vm("new", "BLOCKED", notice="bloqueado")
    old = dataclasses.replace(_vm("old", "PUBLISHED"), replaced=True)
    assert order_form_notice([blocked, old]) == NEWEST_FORM_BLOCKED
    assert order_form_notice([_vm("new", "PUBLISHED"), old]) == ""


async def test_a_replaced_form_reloads_the_list_so_the_newer_one_can_be_picked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from . import whatsapp_templates_state as module

    def form(flow_id: str) -> OrderFormVM:
        return OrderFormVM(flow_id, "Pedido", "PUBLISHED", "PEDIDO", "", sendable=True)

    async def scope(self: object) -> tuple[str, UUID]:
        return str(CONNECTION), TENANT

    async def refuse(*_: object) -> None:
        raise FlowButtonReplaced("old")

    async def login(self: object) -> str:
        return str(uuid4())

    monkeypatch.setattr(WhatsAppTemplatesState, "_scope", scope)
    monkeypatch.setattr(WhatsAppTemplatesState, "_login", login)
    monkeypatch.setattr(module, "validate_template_form", lambda _: "")
    monkeypatch.setattr(module, "create_template", refuse)
    monkeypatch.setattr(module, "connection_order_forms", lambda *_: [form("new")])
    state = WhatsAppTemplatesState()
    state.order_forms, state.form_flow_id, state.step = [form("old")], "old", module.STEP_REVIEW
    async for _ in WhatsAppTemplatesState.submit.fn(_SupportProxy(state)):
        pass
    assert [f.flow_id for f in state.order_forms] == ["new"] and state.form_flow_id == ""
    assert state.form_error == FLOW_BUTTON_REPLACED and not state.submitting
