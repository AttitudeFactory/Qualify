"""m-25379649, offline: the owner's order-form editor. Its rules (vm), the provider's scope
and the state's flows with a fake backend: no database, no Meta."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.auth import NotAMember
from qualify_api.tenancy.acting import current_acting_login
from qualify_api.whatsapp.flow_builder import build_spec, draft_from_spec, load_default_spec
from qualify_api.whatsapp.flow_errors import (
    DISCONNECTED_MESSAGE,
    UNKNOWN_MESSAGE,
    FlowProblem,
)
from qualify_api.whatsapp.order_form import (
    LABEL_LIMITS,
    TEST_CODE_TTL,
    DraftConflict,
    FormTestResult,
    FormTestStatus,
    OrderForm,
    PublishResult,
    validate_draft,
)

from . import whatsapp_form_provider as provider
from . import whatsapp_form_state as module
from . import whatsapp_form_vm as vm
from .test_whatsapp_menu_publish import _Proxy
from .whatsapp_form_provider import PublishOutcome
from .whatsapp_form_state import WhatsAppFormState
from .whatsapp_menu_propose_vm import FORM_EXISTS, PROPOSAL_UNSAVED, PROPOSAL_WAITS
from .whatsapp_menu_provider import UnknownWhatsAppNumber
from .whatsapp_menu_state import WhatsAppMenuState
from .whatsapp_state import WhatsAppState

TENANT, CONNECTION, LOGIN = uuid4(), uuid4(), uuid4()
DEFAULT = draft_from_spec(load_default_spec().to_dict())
NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)

# --- the words and the rules ------------------------------------------------------------


def test_the_palette_is_the_backends_closed_list_in_the_owners_words() -> None:
    assert {p.kind for p in vm.PALETTE} == set(LABEL_LIMITS)
    assert [p.name for p in vm.PALETTE] == [
        "Producto",
        "Cantidad",
        "Retiro o envío",
        "Dirección",
        "Fecha y hora",
        "Nombre",
        "Teléfono",
        "Texto libre",
        "Una opción de una lista",
        "Casilla para marcar",
    ]
    assert all(len(p.label) <= LABEL_LIMITS[p.kind] for p in vm.PALETTE)


def test_a_form_with_the_whole_palette_compiles() -> None:
    draft = vm.add_step({"screens": []})
    draft = vm.set_title(draft, 0, "Tu pedido")
    for i, pick in enumerate(vm.PALETTE):
        draft = vm.add_field(draft, 0, pick.kind)
        if not pick.label:
            draft = vm.set_label(draft, 0, i, f"Dato {i}")
        if pick.kind == "choice":
            assert validate_draft(draft)  # the options are the owner's to write
            draft = vm.set_option(vm.set_option(draft, 0, i, 0, "Ajo"), 0, i, 1, "Picante")
    assert validate_draft(draft) == []
    assert len(build_spec(draft).screens[0].fields) == len(vm.PALETTE)


def test_edits_copy_the_draft_and_refuse_positions_that_do_not_exist() -> None:
    before = copy.deepcopy(DEFAULT)
    moved = vm.move_field(DEFAULT, 0, 3, -1)
    assert [f["label"] for f in moved["screens"][0]["fields"]][2:4] == [
        "Dirección de envío",
        "¿Cómo lo recibes?",
    ]
    assert vm.set_required(DEFAULT, 0, 3, True)["screens"][0]["fields"][3]["required"] is True
    assert DEFAULT == before
    for refused in (
        vm.move_field(DEFAULT, 0, 0, -1),
        vm.move_field(DEFAULT, 0, 4, 1),
        vm.move_field(DEFAULT, 0, 1, 2),
        vm.move_step(DEFAULT, 0, 1),
        vm.remove_step(DEFAULT, 1),
        vm.remove_field(DEFAULT, 0, -1),
        vm.set_title(DEFAULT, 0, None),
        vm.set_label(DEFAULT, 0, "0", "x"),
        vm.set_required(DEFAULT, 0, 0, False),  # Producto is always required
        vm.add_field(DEFAULT, 0, "product"),  # one per form
        vm.add_field(DEFAULT, 0, "script"),
        vm.add_option(DEFAULT, 0, 0),  # not a list
        vm.set_option(DEFAULT, 0, 0, 0, "x"),
        vm.remove_option(DEFAULT, 0, 0, 0),
    ):
        assert refused is None


def test_steps_stop_at_the_limit() -> None:
    draft = {"screens": [{"title": "a", "fields": []}] * vm.MAX_SCREENS}
    assert vm.add_step(draft) is None


def test_the_counter_counts_like_the_backend() -> None:
    limit = LABEL_LIMITS["product"]
    assert limit == 20 and vm.counter("x" * 18, limit) == ("18 de 20 letras", False)
    decomposed = " " + "n\u0303" * 20 + " "  # 20 «ñ» once composed
    draft = vm.set_label(DEFAULT, 0, 0, decomposed)
    assert vm.counter(decomposed, limit) == ("20 de 20 letras", False)
    assert validate_draft(draft) == []
    assert vm.counter("x" * 21, limit) == ("21 de 20 letras", True)
    assert validate_draft(vm.set_label(DEFAULT, 0, 0, "x" * 21))


def test_one_problem_keeps_its_sentence_and_several_share_a_heading() -> None:
    title = vm.set_title(DEFAULT, 0, "x" * 31)
    assert vm.problem_lines(validate_draft(title)) == (
        "No pudimos preparar tu formulario: el título del paso 1 es muy largo",
        [],
    )
    assert vm.problem_lines(validate_draft(vm.set_label(title, 0, 1, ""))) == (
        "Arregla esto para seguir:",
        ["El título del paso 1 es muy largo", "Falta el nombre del dato 2 del paso 1"],
    )
    assert vm.problem_lines([]) == ("", [])


def test_only_what_the_owner_cannot_fix_asks_for_help() -> None:
    assert vm.help_message(validate_draft({"screens": []})) == ""
    assert vm.help_message([FlowProblem(UNKNOWN_MESSAGE, needs_help=True)]) == vm.HELP_MESSAGE
    disconnected = [FlowProblem(DISCONNECTED_MESSAGE, needs_help=True)]
    assert vm.help_message(disconnected) == vm.HELP_DISCONNECTED


@pytest.mark.parametrize(
    "stored", [None, {}, {"screens": "x"}, {"screens": [None, {"fields": [None, {"kind": "?"}]}]}]
)
def test_an_odd_stored_draft_still_opens(stored: Any) -> None:
    assert vm.build_steps(vm.readable(stored)) is not None
    assert vm.readable(DEFAULT) == DEFAULT


def test_the_approved_texts() -> None:
    assert vm.TEST_SENT == "Te mandamos el formulario a tu WhatsApp para que lo pruebes."
    assert vm.TEST_OPEN == (
        "Abre WhatsApp y envía el mensaje que ya está escrito. Te respondemos con tu "
        "formulario. Tienes 15 minutos."
    )
    assert TEST_CODE_TTL.total_seconds() == 15 * 60  # said in TEST_OPEN and TEST_EXPIRED
    assert vm.PUBLISHED_LIVE == ("Publicamos tu formulario. Tus clientes ya lo ven en el menú.")
    assert vm.PREVIOUS_NOTICE == (
        "Tu formulario anterior sigue funcionando una semana para quien ya lo tenga en su chat."
    )
    assert vm.PUBLISH_BUTTON == "Publicar mi formulario"


# --- the provider: the session's tenant, a number of its own -----------------------------


def test_another_business_number_never_reaches_the_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def scope(tenant_id: UUID, connection_id: UUID) -> Any:
        assert tenant_id == TENANT
        raise UnknownWhatsAppNumber(str(connection_id))

    def service() -> Any:
        raise AssertionError("the service was called")

    monkeypatch.setattr(provider, "number_scope", scope)
    monkeypatch.setattr(provider, "_service", service)
    other = uuid4()
    for call in (
        lambda: provider.load_form(TENANT, other),
        lambda: provider.save_form(TENANT, other, {}, revision=0, email="a@b.c"),
        lambda: provider.try_form(
            TENANT, other, revision=0, email="a@b.c", again=False, live=False
        ),
        lambda: provider.try_form(TENANT, other, revision=0, email="a@b.c", again=True, live=True),
        lambda: provider.tried_state(TENANT, other),
        lambda: provider.publish_form(TENANT, other, revision=0, email="a@b.c"),
    ):
        with pytest.raises(UnknownWhatsAppNumber):
            call()


# --- the state ------------------------------------------------------------------------------


class Backend:
    """What the provider would do, for one number; `calls` says who asked for what."""

    def __init__(self) -> None:
        self.stored: dict[str, Any] = copy.deepcopy(DEFAULT)
        self.revision = 0
        self.live: str | None = None
        self.calls: list[str] = []
        self.fail: Exception | None = None
        self.during: Callable[[], None] = lambda: None
        self.tried = FormTestResult("ready", link="https://wa.me/1?text=x", expires_at=NOW)
        self.status = FormTestStatus("none")
        self.lives: list[bool] = []
        self.outcome = PublishOutcome(PublishResult("published"), "live")

    def form(self) -> OrderForm:
        return OrderForm(copy.deepcopy(self.stored), self.revision, self.live, False)

    def _called(self, name: str, tenant: UUID, connection: UUID, revision: int | None) -> None:
        assert (tenant, connection) == (TENANT, CONNECTION)
        assert current_acting_login() == LOGIN
        self.calls.append(name)
        self.during()
        if self.fail:
            raise self.fail
        if revision is not None and revision != self.revision:
            raise DraftConflict(self.form())

    def load(self, tenant: UUID, connection: UUID) -> OrderForm:
        self._called("load", tenant, connection, None)
        return self.form()

    def save(
        self, tenant: UUID, connection: UUID, draft: dict, *, revision: int, email: str
    ) -> OrderForm:
        json.dumps(draft)  # plain JSON, never a Reflex proxy
        self._called("save", tenant, connection, revision)
        self.stored, self.revision = copy.deepcopy(draft), revision + 1
        return self.form()

    def try_it(
        self,
        tenant: UUID,
        connection: UUID,
        *,
        revision: int,
        email: str,
        again: bool,
        live: bool,
    ) -> FormTestResult:
        self._called("again" if again else "try", tenant, connection, revision)
        self.lives.append(live)
        return self.tried

    def state(self, tenant: UUID, connection: UUID) -> FormTestStatus:
        self._called("status", tenant, connection, None)
        return self.status

    def publish(
        self, tenant: UUID, connection: UUID, *, revision: int, email: str
    ) -> PublishOutcome:
        self._called("publish", tenant, connection, revision)
        return self.outcome


class Editor:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.backend = Backend()
        self.auth = SimpleNamespace(
            session_tenant_id=str(TENANT), user_email="a@b.c", _auth_user_id=str(LOGIN)
        )
        self.shell = SimpleNamespace(selected_connection_id=str(CONNECTION))
        self.proposed: dict[str, Any] | None = None  # «Cuéntanos cómo vendes»
        self.menu = SimpleNamespace(
            takes_order_form=False,
            step_lines=[],
            flow_ready=True,
            _form_from={},
            _flow_params=lambda: {"flujo": "menu", "paso": "4"},
            _has_form_proposal=lambda owner: self.proposed is not None,
            _take_form_proposal=lambda owner: self.proposed,
        )
        found = {"AuthState": self.auth, "WhatsAppState": self.shell}

        async def get_state(_self: object, cls: type) -> object:
            return found.get(cls.__name__, self.menu)

        monkeypatch.setattr(WhatsAppFormState, "get_state", get_state)
        for name, fake in (
            ("load_form", self.backend.load),
            ("save_form", self.backend.save),
            ("try_form", self.backend.try_it),
            ("tried_state", self.backend.state),
            ("publish_form", self.backend.publish),
        ):
            monkeypatch.setattr(module, name, fake)
        self.state = WhatsAppFormState()

    async def run(self, handler: Any, *args: Any) -> list[Any]:
        result = handler.fn(_Proxy(self.state), *args)  # type: ignore[arg-type]
        if hasattr(result, "__aiter__"):
            return [event async for event in result]
        await result
        return []

    def type_title(self, title: str) -> None:
        """What the owner does: open the first step, write, «Listo»."""
        self.state.open_step(0)
        self.state.set_title(title, 0, self.state.shape)
        self.state.back()

    async def to_test(self) -> None:
        await self.run(WhatsAppFormState.open_editor)
        await self.run(WhatsAppFormState.go_test)
        assert self.state.view == vm.VIEW_TEST

    async def to_publish(self) -> None:
        await self.to_test()
        self.state.go_publish()
        assert self.state.view == vm.VIEW_PUBLISH


@pytest.fixture
def editor(monkeypatch: pytest.MonkeyPatch) -> Editor:
    return Editor(monkeypatch)


async def test_it_opens_with_the_standard_form(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    assert [f.name for f in state.steps[0].fields] == [
        "Producto",
        "Cantidad",
        "¿Cómo lo recibes?",
        "Dirección de envío",
        "Notas",
    ]
    assert state.is_open and not state.dirty and not state.loading


async def test_proposed_questions_arrive_unsaved_and_after_the_owners_own_changes(
    editor: Editor,
) -> None:
    editor.proposed = vm.set_title(DEFAULT, 0, "Tu pedido de ropa")
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    assert state.dirty and state.steps[0].title == "Tu pedido de ropa"
    assert state.notice == PROPOSAL_UNSAVED
    assert [call for call in editor.backend.calls if "save" in str(call)] == []
    state._edit(vm.set_title(DEFAULT, 0, "Lo mío"))
    await editor.run(WhatsAppFormState.open_editor)  # still unsaved here: it stays
    assert state.steps[0].title == "Lo mío" and state.notice == PROPOSAL_WAITS


@pytest.mark.parametrize("leave", [False, True])
async def test_the_proposed_questions_never_replace_a_form_without_asking(
    editor: Editor, leave: bool
) -> None:
    editor.backend.revision = 3
    editor.proposed = vm.set_title(DEFAULT, 0, "Tu pedido de ropa")
    await editor.run(WhatsAppFormState.open_editor)
    state, stored = editor.state, editor.backend.stored
    assert state.notice == FORM_EXISTS and state.replaces
    editor.type_title("Tu pedido")  # still the proposal's
    assert state.notice == FORM_EXISTS
    await editor.run(WhatsAppFormState.go_test)
    assert state.replacing and state.view == vm.VIEW_STEPS and not state.busy
    state.set_replacing(False)  # «Cancelar»
    assert state.replace_and_test() is None
    await editor.run(WhatsAppFormState.try_it)
    await editor.run(WhatsAppFormState.publish)
    assert editor.backend.stored is stored and state.dirty and state.replaces
    if leave:  # «Guardar y salir» says it too, in its own question
        await editor.run(WhatsAppFormState.set_open, False)
        assert state.leaving and state.replaces and editor.backend.stored is stored
        return
    await editor.run(WhatsAppFormState.go_test)
    assert state.replace_and_test() is WhatsAppFormState.go_test
    await editor.run(WhatsAppFormState.go_test)
    assert state.view == vm.VIEW_TEST and editor.backend.calls.count("save") == 1
    editor.type_title("Otro")  # from here on it is the owner's own form
    await editor.run(WhatsAppFormState.go_test)
    assert not state.replacing and editor.backend.calls.count("save") == 2


async def test_a_first_form_is_tried_without_asking(editor: Editor) -> None:
    editor.proposed = vm.set_title(DEFAULT, 0, "Tu pedido de ropa")
    await editor.to_test()
    assert editor.backend.calls.count("save") == 1 and not editor.state.replacing


async def test_a_failed_load_offers_a_way_out(editor: Editor) -> None:
    editor.backend.fail = RuntimeError("boom")
    await editor.run(WhatsAppFormState.open_editor)
    assert editor.state.load_error == vm.LOAD_FAILED and not editor.state.loading


async def test_without_a_login_nothing_is_called(editor: Editor) -> None:
    editor.auth._auth_user_id = ""
    await editor.run(WhatsAppFormState.open_editor)
    assert editor.state.load_error == vm.NO_SESSION and editor.backend.calls == []


async def test_building_a_step_by_hand(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    state.add_step(state.shape)
    state.add_step(state.shape - 1)  # the second tap of a double tap
    assert (state.view, state.step, state.title) == (vm.VIEW_STEP, 1, "Paso 2 de tu formulario")
    state.set_title("Entrega", 1, state.shape)
    state.open_palette()
    assert next(p for p in state.palette if p.kind == "product").taken
    state.add_question("choice", state.shape)
    assert state.view == vm.VIEW_FIELD and state.current_field.is_choice
    state.set_label("Salsa", 1, 0, state.shape)
    state.set_option("Ajo", 0, 1, 0, state.shape)
    state.set_option("x" * 31, 1, 1, 0, state.shape)
    assert state.current_field.options[1].count == "31 de 30 letras"
    assert state.current_field.options[1].issue == vm.TOO_LONG
    state.remove_option(1, state.shape)
    state.set_required(False, 1, 0, state.shape)
    state.back()
    assert state.view == vm.VIEW_STEP and state.current_step.asks == "Salsa"
    state.back()
    state.move_step(1, -1, state.shape)
    assert [s.name for s in state.steps] == ["Entrega", "Hacer pedido"]
    assert state.announced == "«Entrega» ahora es el paso 1 de 2."
    assert state.dirty and editor.backend.calls == ["load"]  # nothing written by editing


async def test_saving_is_only_a_draft(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.state.open_step(0)
    editor.state.set_title("", 0, editor.state.shape)  # incomplete is fine for a draft
    await editor.run(WhatsAppFormState.save)
    assert editor.backend.calls == ["load", "save"]
    assert (editor.state.dirty, editor.state.revision) == (False, 1)
    assert editor.state.notice == vm.SAVED and not editor.state.busy


async def test_what_is_typed_while_saving_is_not_lost(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    editor.type_title("Uno")
    editor.backend.during = lambda: editor.type_title("Dos")
    await editor.run(WhatsAppFormState.go_test)
    assert editor.backend.stored["screens"][0]["title"] == "Uno"
    assert state.steps[0].title == "Dos" and state.dirty and not state.busy
    assert state.notice == vm.SAVED_NOT_LAST
    assert state.view == vm.VIEW_STEPS  # what would be tried is not what is on screen


async def test_a_failed_save_keeps_the_edits(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.type_title("Uno")
    editor.backend.fail = RuntimeError("boom")
    await editor.run(WhatsAppFormState.save)
    assert editor.state.error == vm.SAVE_FAILED
    assert editor.state.dirty and editor.state.steps[0].title == "Uno"
    editor.backend.fail = NotAMember()
    await editor.run(WhatsAppFormState.save)
    assert editor.state.error == NotAMember.message


async def _conflicted(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.type_title("Lo mío")
    editor.backend.stored["screens"][0]["title"] = "Lo de la otra pestaña"
    editor.backend.revision = 3
    await editor.run(WhatsAppFormState.save)
    assert editor.state.conflict and not editor.state.busy
    assert editor.state.steps[0].title == "Lo mío" and editor.state.dirty
    assert editor.state.conflict_lines[0].startswith("1. Lo de la otra pestaña: Producto")
    assert editor.backend.revision == 3  # nothing written over it


async def test_two_tabs_keep_mine(editor: Editor) -> None:
    await _conflicted(editor)
    assert editor.state.keep_mine() is WhatsAppFormState.save
    await editor.run(WhatsAppFormState.save)
    assert editor.backend.stored["screens"][0]["title"] == "Lo mío"
    assert editor.state.revision == 4 and not editor.state.conflict


async def test_two_tabs_use_theirs_and_nothing_moves_until_the_owner_chooses(
    editor: Editor,
) -> None:
    await _conflicted(editor)
    before = list(editor.backend.calls)
    for handler in (WhatsAppFormState.save, WhatsAppFormState.go_test):
        await editor.run(handler)
    assert editor.backend.calls == before
    assert editor.state.notice == vm.CHOOSE_FIRST
    editor.state.use_theirs()
    assert editor.state.notice == ""
    assert editor.state.steps[0].title == "Lo de la otra pestaña"
    assert (editor.state.revision, editor.state.dirty) == (3, False)


async def test_leaving_with_changes_asks_first(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.type_title("Uno")
    assert await editor.state.set_open(False) is None
    assert editor.state.is_open and editor.state.leaving
    await editor.run(WhatsAppFormState.leave_saving)
    assert editor.backend.stored["screens"][0]["title"] == "Uno"
    assert not editor.state.is_open
    assert editor.menu._form_from == {"flujo": "menu", "paso": "4"}
    assert not editor.menu.flow_ready  # its marker waits for the «atrás» of the close


async def test_leaving_without_saving_drops_them_only_when_asked(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.type_title("Uno")
    editor.state.is_open = False  # the page went away: the edits wait
    await editor.run(WhatsAppFormState.open_editor)
    assert editor.state.steps[0].title == "Uno" and editor.backend.calls == ["load"]
    events = await editor.state.leave_without_saving()
    assert "refresh_order_form" in str(events)  # the menu reads the form again
    assert not editor.state.is_open and not editor.state.dirty
    assert editor.backend.calls == ["load"]


async def test_the_phones_back_goes_one_view_back_then_out(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    state.open_step(0)
    state.open_field(1)
    here = {"flujo": vm.FLOW_NAME}
    for step, view in (("3", vm.VIEW_FIELD), ("2", vm.VIEW_STEP), ("1", vm.VIEW_STEPS)):
        state.follow_address({**here, "paso": step}, str(CONNECTION))
        assert state.view == view
    editor.type_title("Uno")
    state.follow_address({"flujo": "menu"}, str(CONNECTION))
    assert state.is_open and state.leaving
    state.dirty = False
    state.follow_address({}, str(CONNECTION))
    assert not state.is_open


def test_closing_the_editor_does_not_take_the_owner_out_of_the_menu_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state, address = WhatsAppMenuState(), {"flujo": "menu", "paso": "1"}
    monkeypatch.setattr(WhatsAppMenuState, "_flow_params", lambda self: address)
    state.advanced_open, state._form_from = True, dict(address)
    for address in ({"flujo": "formulario", "paso": "1"}, {"flujo": "menu", "paso": "1"}):
        state.restore_flow()  # however long it took to come back
        assert state.advanced_open
    address = {"flujo": "menu", "paso": "2"}  # a real «atrás» out of «Más opciones»
    state.restore_flow()
    assert not state.advanced_open and not state._form_from


async def test_an_incomplete_form_is_not_tried_and_the_marks_follow_the_edits(
    editor: Editor,
) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    state.open_step(0)
    state.open_field(0)
    shape = state.shape
    state.remove_field(shape)
    state.remove_field(shape)  # a double tap takes away one question, not two
    assert [f.name for f in state.steps[0].fields] == [
        "Cantidad",
        "¿Cómo lo recibes?",
        "Dirección de envío",
        "Notas",
    ]
    await editor.run(WhatsAppFormState.go_test)
    assert state.problem == (
        "No pudimos preparar tu formulario: falta el dato «Producto». Agrégalo a un paso"
    )
    assert state.help_message == "" and editor.backend.calls == ["load"]
    state.open_step(0)
    state.set_title("", 0, state.shape)
    assert state.steps[0].has_issue and state.steps[0].issue == "Falta el título del paso 1"
    state.set_title("Tu pedido", 0, state.shape)
    state.open_palette()
    state.add_question("product", state.shape)
    assert state.problem == ""


async def test_the_sent_text_waits_for_the_send(editor: Editor) -> None:
    await editor.to_test()
    state = editor.state
    assert state.test_state == "none" and not state.polling
    await editor.run(WhatsAppFormState.try_it, False)
    assert (state.test_state, state.test_link) == ("waiting", "https://wa.me/1?text=x")
    assert state.polling
    for status in ("waiting", "sending", "sent"):
        editor.backend.status = FormTestStatus(status)
        await editor.run(WhatsAppFormState.tick)
        assert state.test_state == status
        assert state.polling == (status != "sent")
    before = len(editor.backend.calls)
    await editor.run(WhatsAppFormState.tick)
    assert len(editor.backend.calls) == before  # settled: nothing reads any more
    editor.backend.tried = FormTestResult("sending")
    await editor.run(WhatsAppFormState.try_it, True)
    assert editor.backend.calls[-1] == "again" and state.test_state == "sending"


async def test_each_button_tries_its_own_kind_and_a_live_try_is_not_a_tested_form(
    editor: Editor,
) -> None:
    await editor.to_test()
    state = editor.state
    await editor.run(WhatsAppFormState.try_it, False, True)
    assert editor.backend.lives == [True] and state.test_live
    editor.backend.status = FormTestStatus("sent", live=True)
    await editor.run(WhatsAppFormState.tick)
    assert state.test_live and state.untested
    await editor.run(WhatsAppFormState.try_it, False)
    assert editor.backend.lives == [True, False] and not state.test_live


@pytest.mark.parametrize("settled", ["failed", "expired"])
async def test_polling_stops_when_it_settles_the_owner_leaves_or_it_takes_too_long(
    editor: Editor, settled: str
) -> None:
    await editor.to_test()
    state = editor.state
    await editor.run(WhatsAppFormState.try_it, False)
    editor.backend.status = FormTestStatus("waiting")
    state.back()
    assert not state.polling
    state.view = vm.VIEW_TEST
    state.is_open = False
    assert not state.polling
    state.is_open = True
    state._polls = vm.MAX_POLLS
    await editor.run(WhatsAppFormState.tick)
    assert state.test_stalled and not state.polling
    editor.backend.status = FormTestStatus(settled)
    await editor.run(WhatsAppFormState.check_again)
    assert state.test_state == settled and not state.polling and not state.test_link


async def test_a_change_after_the_try_says_so(editor: Editor) -> None:
    editor.backend.status = FormTestStatus("sent", outdated=True)
    await editor.to_test()
    assert editor.state.test_outdated and editor.state.test_state == "sent"
    editor.backend.status = FormTestStatus("waiting", outdated=True)
    await WhatsAppFormState._read_test(_Proxy(editor.state), await editor.state._session())
    assert editor.state.test_state == "none"  # that link would bring the old form


async def test_a_try_that_fails_says_what_to_do(editor: Editor) -> None:
    await editor.to_test()
    state = editor.state
    editor.backend.tried = FormTestResult("pending")
    await editor.run(WhatsAppFormState.try_it, False)
    assert state.error == vm.TEST_PENDING and state.test_state == "none"
    disconnected = FlowProblem(DISCONNECTED_MESSAGE, needs_help=True)
    editor.backend.tried = FormTestResult("problems", problems=(disconnected,))
    await editor.run(WhatsAppFormState.try_it, False)
    assert state.problem == DISCONNECTED_MESSAGE and state.help_message == vm.HELP_DISCONNECTED


@pytest.mark.parametrize("action", ["try", "publish"])
async def test_a_draft_saved_elsewhere_is_shown_before_trying_or_publishing(
    editor: Editor, action: str
) -> None:
    await editor.to_publish()
    editor.backend.stored["screens"][0]["title"] = "El nuevo"
    editor.backend.revision = 9
    if action == "try":
        editor.state.back()
        await editor.run(WhatsAppFormState.try_it, False)
    else:
        await editor.run(WhatsAppFormState.publish)
    state = editor.state
    assert state.view == vm.VIEW_STEPS and state.steps[0].title == "El nuevo"
    assert state.notice == vm.CHANGED_ELSEWHERE and state.revision == 9
    assert not state.published and not state.conflict


@pytest.mark.parametrize(
    ("use", "said"),
    [
        ("live", vm.PUBLISHED_LIVE),
        ("paused", vm.PUBLISHED_PAUSED),
        ("none", vm.PUBLISHED_NO_MENU),
        ("", vm.PUBLISHED_ONLY),
    ],
)
async def test_publishing_says_only_what_is_true_of_the_menu(
    editor: Editor, use: str, said: str
) -> None:
    editor.backend.live = "PUBLISHED"
    editor.backend.outcome = PublishOutcome(PublishResult("published"), use)
    await editor.to_publish()
    assert editor.state.has_previous
    events = await editor.run(WhatsAppFormState.publish)
    assert editor.state.published == said and editor.state.replaced
    assert events == [WhatsAppMenuState.reload]
    await editor.run(WhatsAppFormState.publish)  # nothing new to publish
    assert editor.backend.calls.count("publish") == 1


async def test_the_first_form_replaces_none(editor: Editor) -> None:
    await editor.to_publish()
    await editor.run(WhatsAppFormState.publish)
    assert editor.state.published and not editor.state.replaced


async def test_nothing_is_published_without_the_owners_button(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    await editor.run(WhatsAppFormState.publish)  # not from its view
    editor.type_title("Uno")
    await editor.run(WhatsAppFormState.go_test)
    await editor.run(WhatsAppFormState.try_it, False)
    editor.state.go_publish()
    assert "publish" not in editor.backend.calls


@pytest.mark.parametrize("status", ["pending", "problems"])
async def test_an_unconfirmed_or_refused_publish_never_says_published(
    editor: Editor, status: str
) -> None:
    problems = (FlowProblem(UNKNOWN_MESSAGE, needs_help=True),) if status == "problems" else ()
    editor.backend.outcome = PublishOutcome(PublishResult(status, problems))
    await editor.to_publish()
    assert await editor.run(WhatsAppFormState.publish) == []
    state = editor.state
    assert not state.published and not state.busy
    assert (state.error or state.problem) == (problems and UNKNOWN_MESSAGE or vm.PUBLISH_PENDING)


async def test_another_number_on_screen_stops_every_action(editor: Editor) -> None:
    await editor.to_test()
    before = list(editor.backend.calls)
    editor.shell.selected_connection_id = str(uuid4())
    for handler in (WhatsAppFormState.try_it, WhatsAppFormState.go_test):
        await editor.run(handler)
    editor.state.view = vm.VIEW_PUBLISH
    await editor.run(WhatsAppFormState.publish)
    assert editor.backend.calls == before


# --- answers that arrive late (review of 2026-12-22) --------------------------------------


@pytest.mark.parametrize("back_to_a", [False, True])
@pytest.mark.parametrize("action", ["load", "save", "status", "try", "publish"])
async def test_an_answer_for_another_opening_is_dropped(
    editor: Editor, action: str, back_to_a: bool
) -> None:
    """Business A asks; `reset()` (business switch, logout) and B's editor come first."""
    state, backend = editor.state, editor.backend
    if action != "load":
        await editor.run(WhatsAppFormState.open_editor)
    if action == "save":
        editor.type_title("De A")
    if action in ("status", "try", "publish"):
        state.view, state.test_state = vm.VIEW_TEST, "waiting"
    if action == "publish":
        state.go_publish()
    backend.status = FormTestStatus("sent")
    theirs = {"screens": [{"title": "De B", "fields": []}]}

    def switch() -> None:
        state.reset()
        for owner in ("b", "a") if back_to_a else ("b",):
            state._clear()
            state._owner = (str(TENANT), str(CONNECTION)) if owner == "a" else ("b", "b")
        state.is_open = True
        state._adopt(theirs, 7)

    backend.during = switch
    handler = {
        "load": WhatsAppFormState.open_editor,
        "save": WhatsAppFormState.save,
        "status": WhatsAppFormState.tick,
        "try": WhatsAppFormState.try_it,
        "publish": WhatsAppFormState.publish,
    }[action]
    events = await editor.run(handler)
    assert WhatsAppMenuState.reload not in events
    assert (state.steps[0].title, state.revision, state.dirty) == ("De B", 7, False)
    assert (state.test_state, state.published, state.notice, state.error) == ("none", "", "", "")


async def test_a_reset_alone_also_drops_it(editor: Editor) -> None:
    editor.backend.during = editor.state.reset
    await editor.run(WhatsAppFormState.open_editor)
    assert editor.state.steps == [] and not editor.state.is_open


@pytest.mark.parametrize("saved_too", [False, True])
async def test_changing_the_form_while_it_is_published(editor: Editor, saved_too: bool) -> None:
    await editor.to_publish()
    state = editor.state

    def change() -> None:
        state.view = vm.VIEW_STEPS
        editor.type_title("Más nuevo")
        if saved_too:
            state.dirty, state.revision = False, state.revision + 1

    editor.backend.during = change
    events = await editor.run(WhatsAppFormState.publish)
    assert events == [WhatsAppMenuState.reload]
    assert not state.published and not state.same_as_published and state.has_previous
    assert state.notice == vm.PUBLISHED_NOT_LAST


async def test_another_draft_takes_the_published_message_away(editor: Editor) -> None:
    await editor.to_publish()
    await editor.run(WhatsAppFormState.publish)
    assert editor.state.published
    editor.state.back()
    editor.backend.revision = 9
    await editor.run(WhatsAppFormState.try_it, False)
    assert not editor.state.published and not editor.state.same_as_published
    await editor.run(WhatsAppFormState.go_test)
    editor.state.go_publish()
    await editor.run(WhatsAppFormState.publish)
    assert editor.backend.calls.count("publish") == 2


async def test_the_second_tap_changes_nothing(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    state.open_step(0)
    state.open_palette()
    shape = state.shape
    state.add_question("choice", shape)
    state.add_question("choice", shape)
    assert len(state.steps[0].fields) == 6
    state.set_option("Ajo", 0, 0, 5, state.shape)
    state.add_option(state.shape)
    shape = state.shape
    state.remove_option(1, shape)
    state.remove_option(1, shape)
    assert [o.text for o in state.current_field.options] == ["Ajo", ""]
    state.open_field(0)
    before, shape = state._plain(), state.shape
    state.remove_field(shape)
    state.set_label("tarde", 0, 0, shape)  # typed in the question just removed
    state.set_required(False, 0, 1, shape)
    assert state._plain()["screens"][0]["fields"] == before["screens"][0]["fields"][1:]
    shape = state.shape
    state.remove_step(shape)
    state.remove_step(shape)
    assert state.steps == []


async def test_another_number_asks_before_dropping_the_changes(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    editor.type_title("De A")
    state.is_open = False
    other = str(uuid4())
    editor.shell.selected_connection_id = other
    await editor.run(WhatsAppFormState.open_editor)
    assert state.switching and not state.is_open and state.steps[0].title == "De A"
    assert state.number == str(CONNECTION)  # «sin guardar» is said on that number only
    state.set_switching(False)
    assert await state.drop_other() is None and state.dirty
    await editor.run(WhatsAppFormState.open_editor)
    state.busy = "save"
    assert await state.drop_other() is None and state.dirty
    state.busy = ""
    assert await state.drop_other() is WhatsAppFormState.open_editor
    assert not state.dirty and not state.switching


async def test_a_button_that_cannot_act_says_why(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    editor.type_title("Uno")
    before = list(editor.backend.calls)
    state.leaving, state.busy = True, "publish"
    assert await editor.run(WhatsAppFormState.leave_saving)  # scrolls to the message
    assert state.is_open and state.dirty and state.notice == vm.WAIT
    state.busy = ""
    editor.shell.selected_connection_id = str(uuid4())
    assert await editor.run(WhatsAppFormState.save)
    assert state.notice == vm.OTHER_NUMBER
    editor.shell.selected_connection_id = str(CONNECTION)
    state.conflict = True
    assert await editor.run(WhatsAppFormState.save)
    assert state.notice == vm.CHOOSE_FIRST
    state.conflict, state.view = False, vm.VIEW_PUBLISH
    assert await editor.run(WhatsAppFormState.publish)
    assert state.notice == vm.SAVE_FIRST and not state.busy
    editor.auth.session_tenant_id = ""
    assert await editor.run(WhatsAppFormState.save)
    assert state.notice == vm.NO_SESSION
    assert editor.backend.calls == before


async def test_opening_again_does_not_interrupt_what_runs(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    editor.type_title("Uno")
    state._claim("save")
    assert await state.leave_without_saving() is None and state.dirty  # it would be stored anyway
    state.is_open = False
    await editor.run(WhatsAppFormState.open_editor)
    assert state.is_open and state.busy == "save"


@pytest.mark.parametrize("reopened", [False, True])
async def test_a_publish_ends_with_the_editor_closed(editor: Editor, reopened: bool) -> None:
    await editor.to_publish()
    state = editor.state

    def leave() -> None:  # nothing unsaved: ✕ just closes
        state.is_open = reopened

    editor.backend.during = leave
    assert await editor.run(WhatsAppFormState.publish) == [WhatsAppMenuState.reload]
    editor.backend.during = lambda: None
    if not reopened:
        await editor.run(WhatsAppFormState.open_editor)
    assert state.is_open and state.published == vm.PUBLISHED_LIVE
    await state.set_open(False)
    await editor.run(WhatsAppFormState.open_editor)
    assert not state.published and state.view == vm.VIEW_STEPS  # seen: a fresh start


@pytest.mark.parametrize(
    ("use", "said"), [("none", vm.PUBLISHED_CONNECT), ("live", vm.PUBLISHED_LIVE)]
)
async def test_a_menu_that_does_not_use_the_form_yet_is_told_to_connect_it(
    editor: Editor, use: str, said: str
) -> None:
    editor.menu.takes_order_form = True
    editor.backend.live = "PUBLISHED"
    editor.backend.outcome = PublishOutcome(PublishResult("published"), use)
    await editor.to_publish()
    await editor.run(WhatsAppFormState.publish)
    assert editor.state.published == said


async def test_the_version_that_never_reached_the_phone_is_said(editor: Editor) -> None:
    await editor.to_publish()
    state = editor.state
    assert state.untested
    state.back()
    await editor.run(WhatsAppFormState.try_it, False)
    editor.backend.status = FormTestStatus("sent")
    state.go_publish()
    await editor.run(WhatsAppFormState.tick)  # it lands while they are already here
    assert not state.untested and not state.polling
    state.back()
    state.back()
    editor.type_title("Otro")
    editor.backend.status = FormTestStatus("sent", outdated=True)
    await editor.run(WhatsAppFormState.go_test)
    assert state.untested


# --- an action the app never saw end, and text that arrives late -----------------------------


def _restart(editor: Editor) -> None:
    """The app restarted in the middle: `busy` stays and nobody will end it."""
    state = editor.state
    state._busy_since -= module.BUSY_STALE_S


@pytest.mark.parametrize("closed", [False, True])
@pytest.mark.parametrize("landed", [False, True])
async def test_a_lost_save_frees_the_editor_and_keeps_what_was_typed(
    editor: Editor, landed: bool, closed: bool
) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state, backend = editor.state, editor.backend
    editor.type_title("Uno")
    state._claim("save")
    state._sent = state._plain()
    if landed:
        backend.stored, backend.revision = state._plain(), 1
    editor.type_title("Dos")  # after it was sent
    assert await editor.run(WhatsAppFormState.recover) == [] and state.busy  # may still end
    _restart(editor)
    token = state._token
    state.is_open = not closed
    await editor.run(WhatsAppFormState.open_editor if closed else WhatsAppFormState.recover)
    assert state.is_open and not state.busy and state._token != token
    assert state.dirty and state.steps[0].title == "Dos" and not state.conflict
    assert state.notice == vm.INTERRUPTED
    await editor.run(WhatsAppFormState.save)
    assert backend.stored["screens"][0]["title"] == "Dos" and not state.dirty


async def test_a_lost_action_over_someone_elses_save_lets_the_owner_choose(
    editor: Editor,
) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.type_title("Lo mío")
    editor.state._claim("save")
    _restart(editor)
    editor.backend.stored, editor.backend.revision = {"screens": []}, 5
    await editor.run(WhatsAppFormState.recover)
    assert editor.state.conflict and editor.state.steps[0].title == "Lo mío"


@pytest.mark.parametrize("landed", [False, True])
async def test_a_lost_publish_is_never_said_to_have_worked(
    editor: Editor, monkeypatch: pytest.MonkeyPatch, landed: bool
) -> None:
    await editor.to_publish()
    state = editor.state
    state._claim("publish")
    _restart(editor)
    live = "PUBLISHED" if landed else None
    form = OrderForm(copy.deepcopy(DEFAULT), 0, live, landed)
    monkeypatch.setattr(module, "load_form", lambda tenant, connection: form)
    events = await editor.run(WhatsAppFormState.recover)
    assert not state.published and not state.busy and state.notice == vm.INTERRUPTED
    assert state.same_as_published is state.has_previous is landed  # what is stored
    assert (WhatsAppMenuState.reload in events) is landed


async def test_a_lost_publish_with_the_form_closed_is_told_on_return(editor: Editor) -> None:
    await editor.to_publish()
    editor.state._claim("publish")
    await editor.state.set_open(False)
    assert not editor.state.is_open
    _restart(editor)
    await editor.run(WhatsAppFormState.recover)
    await editor.run(WhatsAppFormState.open_editor)
    assert editor.state.is_open and editor.state.notice == vm.INTERRUPTED


async def test_a_lost_action_that_cannot_be_read_again_still_frees_the_editor(
    editor: Editor,
) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.type_title("Uno")
    editor.state._claim("save")
    _restart(editor)
    editor.backend.fail = RuntimeError("boom")
    await editor.run(WhatsAppFormState.recover)
    assert not editor.state.busy and editor.state.dirty
    assert editor.state.error == vm.INTERRUPTED
    editor.backend.fail = None
    await editor.run(WhatsAppFormState.open_editor)  # opening again reads it
    assert editor.state.notice == vm.INTERRUPTED and not editor.state.error


async def test_a_lost_action_of_another_number_waits_for_it(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.type_title("De A")
    editor.state._claim("save")
    _restart(editor)
    editor.shell.selected_connection_id = str(uuid4())
    await editor.run(WhatsAppFormState.recover)
    assert not editor.state.busy and editor.backend.calls == ["load"]
    editor.shell.selected_connection_id = str(CONNECTION)
    await editor.run(WhatsAppFormState.open_editor)
    assert editor.backend.calls == ["load", "load"]
    assert editor.state.dirty and editor.state.steps[0].title == "De A"


async def test_the_last_text_typed_lands_after_its_view_is_gone(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    state.open_step(0)
    state.open_field(3)
    shape = state.shape
    state.back()
    state.back()
    state.set_label("Al final", 0, 3, shape)
    state.set_required(True, 0, 3, shape)
    state.set_title("Tu pedido", 0, shape)
    assert state.view == vm.VIEW_STEPS and state.dirty
    assert (state.steps[0].title, state.steps[0].fields[3].name) == ("Tu pedido", "Al final")
    assert state._plain()["screens"][0]["fields"][3]["required"]
    state.set_title("Tarde", 9, shape)
    state.set_title("Tarde", 0, shape - 1)
    assert state.steps[0].title == "Tu pedido"


async def test_back_on_the_first_number_its_edits_cannot_be_dropped(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    editor.type_title("De A")
    state.is_open = False
    editor.shell.selected_connection_id = str(uuid4())
    await editor.run(WhatsAppFormState.open_editor)
    assert state.switching
    editor.shell.selected_connection_id = str(CONNECTION)  # back on A, the dialog still open
    assert await state.drop_other() is WhatsAppFormState.open_editor
    assert state.dirty and state.steps[0].title == "De A" and not state.switching
    state.switching = True
    state.follow_address({"flujo": "menu"}, str(CONNECTION))
    assert not state.switching


@pytest.mark.parametrize("phone_back", [False, True])
async def test_closing_with_another_number_on_screen_keeps_the_edits(
    editor: Editor, phone_back: bool
) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    editor.type_title("De A")
    other = editor.shell.selected_connection_id = str(uuid4())
    if phone_back:
        state.follow_address({"flujo": "menu"}, other)
    else:
        await state.set_open(False)
    assert not state.is_open and not state.leaving and state.dirty
    editor.shell.selected_connection_id = str(CONNECTION)
    await editor.run(WhatsAppFormState.open_editor)
    assert state.is_open and state.steps[0].title == "De A" and state.dirty


@pytest.mark.parametrize("typed", [False, True])
async def test_a_save_that_ends_closes_the_question_about_leaving(
    editor: Editor, typed: bool
) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    editor.type_title("Uno")

    def leave() -> None:
        state.leaving = True
        if typed:
            editor.type_title("Dos")

    editor.backend.during = leave
    await editor.run(WhatsAppFormState.save)
    assert state.leaving is typed and state.is_open


def test_the_words_of_each_question() -> None:
    draft = vm.add_step({"screens": []})
    for kind in ("choice", "checkbox", "text", "address", "product"):
        draft = vm.add_field(draft, 0, kind)
    choice, checkbox, text, address, product = vm.build_steps(draft)[0].fields
    assert (choice.placeholder, checkbox.placeholder) == (
        "Ej.: ¿Qué salsa?",
        "Ej.: Quiero cubiertos",
    )
    assert (text.placeholder, address.placeholder) == ("Ej.: ¿Algo que debamos saber?", "")
    assert address.required_hint == "Tu cliente no puede enviar el pedido sin llenarlo."
    assert text.required_hint == "Tu cliente puede dejarlo vacío."
    assert checkbox.required_hint == "Tu cliente puede dejarla sin marcar."
    ticked = vm.build_steps(vm.set_required(draft, 0, 1, True))[0].fields[1]
    assert ticked.required_hint == "Tu cliente no puede enviar el pedido sin marcarla."
    assert product.required_hint == vm.REQUIRED_LOCKED
    picks = [p.kind for p in vm.palette_for(DEFAULT)]
    assert picks[-4:] == ["product", "quantity", "delivery", "address"]
    assert vm.PUBLISHED_PAUSED == (
        "Publicamos tu formulario. Tu menú está en pausa: tus clientes lo verán cuando actives "
        "«Responder en tu WhatsApp»."
    )
    assert vm.UNTESTED == (
        "Todavía no probaste el formulario que vas a publicar. Toca «Atrás» si quieres verlo "
        "primero en tu teléfono."
    )


def test_opening_another_form_is_red_only_when_something_is_lost() -> None:
    from .whatsapp_form_ui import _switch_dialog

    drawn = str(_switch_dialog())
    # one button whose colour follows `dirty`; "" falls back to the accent
    assert drawn.count(f'"{vm.SWITCH_OPEN}"') == 1 and drawn.count('"tomato"') == 1
    assert 'dirty_rx_state_ ? "tomato" : ""' in drawn


async def test_leaving_the_page_closes_the_switch_dialog(monkeypatch: pytest.MonkeyPatch) -> None:
    states: dict[type, SimpleNamespace] = {}

    async def get_state(_self: object, cls: type) -> SimpleNamespace:
        return states.setdefault(
            cls, SimpleNamespace(switching=True, is_open=True, _leave_page=lambda: None)
        )

    monkeypatch.setattr(WhatsAppState, "get_state", get_state)
    await WhatsAppState.leave_page_flows.fn(WhatsAppState())  # type: ignore[attr-defined]
    form = states[WhatsAppFormState]
    assert not form.switching and not form.is_open
