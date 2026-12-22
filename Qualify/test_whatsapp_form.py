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
from qualify_api.whatsapp.flow_builder import build_spec, load_default_spec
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
    _draft_from_spec,
    validate_draft,
)

from . import whatsapp_form_provider as provider
from . import whatsapp_form_state as module
from . import whatsapp_form_vm as vm
from .test_whatsapp_menu_publish import _Proxy
from .whatsapp_form_provider import PublishOutcome
from .whatsapp_form_state import WhatsAppFormState
from .whatsapp_menu_provider import UnknownWhatsAppNumber
from .whatsapp_menu_state import WhatsAppMenuState

TENANT, CONNECTION, LOGIN = uuid4(), uuid4(), uuid4()
DEFAULT = _draft_from_spec(load_default_spec().to_dict())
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
    assert [f["label"] for f in moved["screens"][0]["fields"]][2:] == ["Notas", "¿Cómo lo recibes?"]
    assert vm.set_required(DEFAULT, 0, 3, True)["screens"][0]["fields"][3]["required"] is True
    assert DEFAULT == before
    for refused in (
        vm.move_field(DEFAULT, 0, 0, -1),
        vm.move_field(DEFAULT, 0, 3, 1),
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
        lambda: provider.try_form(TENANT, other, revision=0, email="a@b.c", again=False),
        lambda: provider.try_form(TENANT, other, revision=0, email="a@b.c", again=True),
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
        self, tenant: UUID, connection: UUID, *, revision: int, email: str, again: bool
    ) -> FormTestResult:
        self._called("again" if again else "try", tenant, connection, revision)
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
        self.menu = SimpleNamespace(_form_left_at=0.0)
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
        "Notas",
    ]
    assert state.is_open and not state.dirty and not state.loading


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
    state.add_step()
    assert (state.view, state.step, state.title) == (vm.VIEW_STEP, 1, "Paso 2")
    state.set_title("Entrega")
    state.open_palette()
    assert next(p for p in state.palette if p.kind == "product").taken
    state.add_question("choice")
    assert state.view == vm.VIEW_FIELD and state.current_field.is_choice
    state.set_label("Salsa")
    state.set_option(0, "Ajo")
    state.set_option(1, "x" * 31)
    assert state.current_field.options[1].count == "31 de 30 letras"
    assert state.current_field.options[1].issue == vm.TOO_LONG
    state.remove_option(1)
    state.set_required(False)
    state.back()
    assert state.view == vm.VIEW_STEP and state.current_step.asks == "Salsa"
    state.back()
    state.move_step(1, -1)
    assert [s.name for s in state.steps] == ["Entrega", "Hacer pedido"]
    assert state.announced == "«Entrega» ahora es el paso 1 de 2."
    assert state.dirty and editor.backend.calls == ["load"]  # nothing written by editing


async def test_saving_is_only_a_draft(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.state.open_step(0)
    editor.state.set_title("")  # incomplete is fine for a draft
    await editor.run(WhatsAppFormState.save)
    assert editor.backend.calls == ["load", "save"]
    assert (editor.state.dirty, editor.state.revision) == (False, 1)
    assert editor.state.notice == vm.SAVED and not editor.state.busy


async def test_what_is_typed_while_saving_is_not_lost(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    state.set_title("Uno")
    editor.backend.during = lambda: state.set_title("Dos")
    await editor.run(WhatsAppFormState.go_test)
    assert editor.backend.stored["screens"][0]["title"] == "Uno"
    assert state.steps[0].title == "Dos" and state.dirty and not state.busy
    assert state.view == vm.VIEW_STEPS  # what would be tried is not what is on screen


async def test_a_failed_save_keeps_the_edits(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.state.set_title("Uno")
    editor.backend.fail = RuntimeError("boom")
    await editor.run(WhatsAppFormState.save)
    assert editor.state.error == vm.SAVE_FAILED
    assert editor.state.dirty and editor.state.steps[0].title == "Uno"
    editor.backend.fail = NotAMember()
    await editor.run(WhatsAppFormState.save)
    assert editor.state.error == NotAMember.message


async def _conflicted(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.state.set_title("Lo mío")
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
    editor.state.use_theirs()
    assert editor.state.steps[0].title == "Lo de la otra pestaña"
    assert (editor.state.revision, editor.state.dirty) == (3, False)


async def test_leaving_with_changes_asks_first(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.state.set_title("Uno")
    assert await editor.state.set_open(False) is None
    assert editor.state.is_open and editor.state.leaving
    await editor.run(WhatsAppFormState.leave_saving)
    assert editor.backend.stored["screens"][0]["title"] == "Uno"
    assert not editor.state.is_open and editor.menu._form_left_at > 0


async def test_leaving_without_saving_drops_them_only_when_asked(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    editor.state.set_title("Uno")
    editor.state.is_open = False  # the page went away: the edits wait
    await editor.run(WhatsAppFormState.open_editor)
    assert editor.state.steps[0].title == "Uno" and editor.backend.calls == ["load"]
    await editor.state.leave_without_saving()
    assert not editor.state.is_open and not editor.state.dirty
    assert editor.backend.calls == ["load"]


async def test_the_phones_back_goes_one_view_back_then_out(editor: Editor) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    state.open_step(0)
    state.open_field(1)
    here = {"flujo": vm.FLOW_NAME}
    assert not state.follow_address({**here, "paso": "3"}) and state.view == vm.VIEW_FIELD
    assert not state.follow_address({**here, "paso": "2"}) and state.view == vm.VIEW_STEP
    assert not state.follow_address({**here, "paso": "1"}) and state.view == vm.VIEW_STEPS
    state.set_title("Uno")
    assert state.follow_address({"flujo": "menu"}) and state.is_open and state.leaving
    state.dirty = False
    assert state.follow_address({}) and not state.is_open
    assert not state.follow_address({})


def test_closing_the_editor_does_not_take_the_owner_out_of_the_menu_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = WhatsAppMenuState()
    monkeypatch.setattr(WhatsAppMenuState, "_flow_params", lambda self: {"flujo": "menu"})
    state.advanced_open = True
    state._form_left_at = module.time.time()
    state.restore_flow()
    assert state.advanced_open
    state.restore_flow()  # only that one «atrás»
    assert not state.advanced_open


async def test_an_incomplete_form_is_not_tried_and_the_marks_follow_the_edits(
    editor: Editor,
) -> None:
    await editor.run(WhatsAppFormState.open_editor)
    state = editor.state
    state.open_step(0)
    state.open_field(0)
    state.remove_field()
    await editor.run(WhatsAppFormState.go_test)
    assert state.problem == (
        "No pudimos preparar tu formulario: falta el dato «Producto». Agrégalo a un paso"
    )
    assert state.help_message == "" and editor.backend.calls == ["load"]
    state.set_title("")
    assert state.steps[0].has_issue and state.steps[0].issue == "Falta el título del paso 1"
    state.set_title("Tu pedido")
    state.add_question("product")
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
    editor.state.set_title("Uno")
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
