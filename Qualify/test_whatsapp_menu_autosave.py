"""The autosave of the menu editor, without a browser or a database: `_Store` stands for the
repository, with its rules for revisions and versions
(`packages/api/tests/test_whatsapp_menu_drafts*.py` tests the real one)."""

from __future__ import annotations

import asyncio
import inspect
import json
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.whatsapp.menus import (
    MemoryMenuRepository,
    MenuDraftConflict,
    MenuDraftNotSaved,
    MenuDraftRecord,
    MenuVersionConflict,
)
from qualify_api.whatsapp.menus.edit import AiSource
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.schema import MenuDefinition
from sqlalchemy.exc import OperationalError

from . import server_event
from . import whatsapp_menu_autosave_state as autosave
from . import whatsapp_menu_draft_vm as vm
from . import whatsapp_menu_provider as provider
from . import whatsapp_menu_state as module
from .test_whatsapp_menu_publish import (
    CONNECTION,
    MENU_ID,
    TENANT,
    V1,
    V2,
    _detail,
    _Proxy,
    _run,
    _state,
    _version,
)
from .whatsapp_menu_state import WhatsAppMenuState as S
from .whatsapp_menu_undo import pack
from .whatsapp_menu_vm import MenuForm, NodeForm, definition_to_form, validate_form

OTHER = str(uuid4())
V3 = str(uuid4())
MENU = UUID(MENU_ID)


def _form(welcome: str = "Hola") -> MenuForm:
    return replace(definition_to_form(BIANKI_DEMO_MENU), welcome=welcome)


def _stored(form: MenuForm) -> dict[str, Any]:
    return json.loads(json.dumps(vm.stored_form(pack(validate_form(form).form))))


class _Store:
    def __init__(self) -> None:
        self.drafts: dict[UUID, MenuDraftRecord] = {}
        self.latest = 1
        self.fail = 0  # how many of the next writes fail
        self.lose_answer = False
        self.writes: list[MenuDraftRecord] = []
        self.on_write: Any = None
        self.versions = [_version(V1, 1)]
        self.payloads: dict[str, dict[str, Any]] = {}  # of the versions that are not the demo

    def get_draft(self, *, tenant_id: UUID, menu_id: UUID) -> MenuDraftRecord:
        return self.drafts.get(menu_id, MenuDraftRecord(menu_id))

    def _check(self, menu_id: UUID, revision: int) -> MenuDraftRecord:
        if self.on_write is not None:
            self.on_write()
        if self.fail:
            self.fail -= 1
            raise MenuDraftNotSaved("08006")
        now = self.get_draft(tenant_id=TENANT, menu_id=menu_id)
        if revision != now.revision:
            raise MenuDraftConflict(now, self.latest)
        return now

    def save_draft(self, *, menu_id: UUID, expected_revision: int, **kw: Any) -> MenuDraftRecord:
        now = self._check(menu_id, expected_revision)
        if kw["base_version"] < self.latest:
            raise MenuDraftConflict(now, self.latest)
        new = MenuDraftRecord(
            menu_id=menu_id,
            revision=now.revision + 1,
            form=json.loads(json.dumps(kw["form"])),
            form_version=kw["form_version"],
            base_version=kw["base_version"],
            from_version_id=kw["from_version_id"],
            ai=kw["ai"],
        )
        self.drafts[menu_id] = new
        self.writes.append(new)
        if self.lose_answer:
            self.lose_answer = False
            raise MenuDraftNotSaved(None)
        return new

    def clear_draft(self, *, menu_id: UUID, expected_revision: int, **_: Any) -> MenuDraftRecord:
        now = self._check(menu_id, expected_revision)
        if now.form is not None:
            now = MenuDraftRecord(menu_id, revision=now.revision + 1)
            self.drafts[menu_id] = now
        return now

    def put(self, form: dict[str, Any], *, menu: UUID = MENU, **kw: Any) -> MenuDraftRecord:
        """Another tab saves."""
        now = self.get_draft(tenant_id=TENANT, menu_id=menu)
        fields = {"base_version": self.latest, "from_version_id": UUID(V1), **kw}
        new = MenuDraftRecord(menu, revision=now.revision + 1, form=form, **fields)
        self.drafts[menu] = new
        return new

    def detail(self, _tenant: UUID, _scope: object, menu_id: UUID) -> provider.MenuDetail:
        read = _detail(self.versions, published=any(v.is_live for v in self.versions))
        payloads = {**read.payloads, **self.payloads}
        return replace(
            read,
            summary=replace(read.summary, menu_id=str(menu_id)),
            payloads=payloads,
            latest=MenuDefinition.model_validate(payloads[self.versions[0].version_id]),
            draft=self.get_draft(tenant_id=TENANT, menu_id=menu_id),
        )

    def save_version(
        self,
        _tenant: UUID,
        _scope: object,
        menu_id: UUID,
        payload: dict[str, Any],
        *,
        expected_latest: int,
        ai: AiSource | None = None,
        draft_revision: int | None = None,
        draft_sent: tuple[Any, ...] = (),
    ) -> provider.MenuDetail:
        now = self.get_draft(tenant_id=TENANT, menu_id=menu_id)
        if expected_latest < self.latest:
            if draft_revision is None:
                raise MenuVersionConflict(self.latest)
            raise provider.DraftConflict(self.latest, now, draft_revision)
        if draft_revision is not None:
            if draft_revision != now.revision:
                raise provider.DraftConflict(self.latest, now, draft_revision)
            self.clear_draft(menu_id=menu_id, expected_revision=draft_revision)
        self.saved = (payload, ai, draft_revision)
        self.add_version(V2 if self.latest == 1 else str(uuid4()), payload)
        return self.detail(TENANT, None, menu_id)

    def add_version(self, version_id: str, payload: dict[str, Any] | None = None) -> None:
        self.latest += 1
        if payload is not None:
            self.payloads[version_id] = payload
        self.versions = [_version(version_id, self.latest), *self.versions]


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> _Store:
    store = _Store()

    def write(*args: Any, **kw: Any) -> MenuDraftRecord:
        return provider.store_draft(*args, **{**kw, "email": ""}, repo=store)  # type: ignore[arg-type]

    def drop(*args: Any) -> MenuDraftRecord:
        return provider.drop_draft(*args, repo=store)  # type: ignore[arg-type]

    monkeypatch.setattr(provider, "_owned_menu", lambda *_: None)
    monkeypatch.setattr(autosave, "store_draft", write)
    monkeypatch.setattr(module, "drop_draft", drop)
    for part in (autosave, module):
        monkeypatch.setattr(part, "menu_detail", store.detail)
    monkeypatch.setattr(module, "save_version", store.save_version)
    monkeypatch.setattr(vm, "RETRY_AFTER_S", (0.0, 0.0))
    monkeypatch.setattr(vm, "QUIET_S", 0.03)
    monkeypatch.setattr(vm, "LONGEST_S", 0.2)
    monkeypatch.setattr(autosave, "_POLL_S", 0.002)
    monkeypatch.setattr(autosave, "_GIVE_UP_S", 0.3)
    return store


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The events started by handlers, by name."""
    names: list[str] = []
    monkeypatch.setattr(
        autosave, "start_event", lambda e: names.append(e.handler.fn.__name__) or True
    )
    return names


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch, store: _Store, started: list[str]) -> S:
    monkeypatch.setenv(vm.MENU_AUTOSAVE_SWITCH, "on")
    made = _state(monkeypatch)
    made.menus = [made.menu, replace(made.menu, menu_id=OTHER, name="Otro")]
    made.loaded_for = CONNECTION
    _open(made, store)
    return made


def _open(state: S, store: _Store) -> None:
    state._show_detail(store.detail(TENANT, None, MENU), load_form=True)


async def _do(handler: Any, state: S, *args: Any) -> None:
    """A background handler that yields nothing."""
    await handler.fn(_Proxy(state), *args)


def _welcome(store: _Store, menu: UUID = MENU) -> str | None:
    form = store.drafts.get(menu, MenuDraftRecord(menu)).form
    return form["welcome"] if form else None


# --- the stored form ------------------------------------------------------------------------


def test_a_form_with_errors_comes_back_as_it_was() -> None:
    form = replace(_form(""), start_node="no-existe")
    form.nodes[0] = replace(form.nodes[0], body="", title="Sin terminar")
    shown = validate_form(form)
    assert shown.error_count
    back = vm.read_form(_stored(form), vm.FORM_VERSION)
    assert back is not None
    assert pack(back) == pack(shown.form)
    assert "errors" not in json.dumps(_stored(form))


def test_fields_added_and_removed_since_are_tolerated() -> None:
    stored = _stored(_form("Buenas"))
    stored["de_antes"] = {"x": 1}
    del stored["on_first_message"]
    stored["nodes"][0]["de_antes"] = 3
    del stored["nodes"][0]["title"]
    back = vm.read_form(stored, 1)
    assert back is not None
    assert (back.welcome, back.nodes[0].title) == ("Buenas", "")
    assert isinstance(back.on_first_message, bool)


@pytest.mark.parametrize(
    "spoil",
    [
        lambda f: f.update(welcome=3),
        lambda f: f.update(nodes={}),
        lambda f: f["nodes"].append("x"),
        lambda f: f["nodes"][0].update(kind="del-futuro"),
        lambda f: f["nodes"][0].update(node_id=""),
        lambda f: f["nodes"][0].pop("node_id"),
    ],
)
def test_what_is_not_a_form_is_not_read(spoil: Any) -> None:
    form = _stored(_form())
    spoil(form)
    assert vm.read_form(form, 1) is None


def test_another_version_of_the_form(monkeypatch: pytest.MonkeyPatch) -> None:
    form = _stored(_form("Buenas"))
    assert vm.read_form(form, vm.FORM_VERSION + 1) is None
    assert vm.read_form([], 1) is None
    monkeypatch.setattr(vm, "FORM_VERSION", 2)
    assert vm.read_form(form, 1) is None  # no step to convert it
    renamed = {**form, "saludo": form["welcome"]}
    del renamed["welcome"]
    monkeypatch.setitem(vm._UPGRADES, 1, lambda f: {**f, "welcome": f["saludo"]})
    back = vm.read_form(renamed, 1)
    assert back is not None and back.welcome == "Buenas"


def test_every_field_has_a_type_the_reader_knows() -> None:
    assert vm.read_form({}, 1) is not None
    node = vm.read_form({"nodes": [{"node_id": "a", "kind": "text"}]}, 1)
    assert node is not None and isinstance(node.nodes[0], NodeForm)


def test_the_wait() -> None:
    assert vm.save_wait(10.0, 10.0, 10.0) == vm.QUIET_S == 1.5
    assert vm.save_wait(12.0, 10.0, 11.0) == 0.5
    assert vm.save_wait(19.5, 10.0, 19.4) == 0.5  # ten seconds at most
    assert vm.save_wait(25.0, 10.0, 24.9) == 0


@pytest.mark.parametrize(
    ("switch", "tenants", "on"),
    [
        (None, None, False),
        ("off", "all", False),
        ("1", "all", False),
        ("on", None, True),
        (" ON ", "all", True),
        pytest.param("on", str(TENANT), True, id="on-own"),
        pytest.param("on", str(uuid4()), False, id="on-other"),
        ("on", "no-es-un-uuid", False),
    ],
)
def test_the_switch(
    monkeypatch: pytest.MonkeyPatch, switch: str | None, tenants: str | None, on: bool
) -> None:
    for name, value in ((vm.MENU_AUTOSAVE_SWITCH, switch), (vm.MENU_AUTOSAVE_TENANTS, tenants)):
        if value is None:
            monkeypatch.delenv(name)
        else:
            monkeypatch.setenv(name, value)
    assert vm.menu_autosave_on(TENANT) is on
    assert vm.menu_autosave_on(str(TENANT)) is on


# --- off ------------------------------------------------------------------------------------


async def test_off_nothing_is_written_by_itself(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store, started: list[str]
) -> None:
    monkeypatch.setenv(vm.MENU_AUTOSAVE_SWITCH, "off")
    _open(state, store)
    state.set_welcome("Buenas")
    state.guided_go(2)
    await _do(S.autosave, state)
    await _do(S.store_now, state)
    assert (started, store.writes, state.save_note, state.unstored) == ([], [], "", False)
    assert state.dirty and state.unkept
    assert state.choose_version(OTHER) is None  # not an option on screen


async def test_off_a_stored_draft_opens_and_a_version_empties_it(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store
) -> None:
    monkeypatch.setenv(vm.MENU_AUTOSAVE_SWITCH, "off")
    store.put(_stored(_form("Del borrador")))
    _open(state, store)
    assert (state.welcome, state.dirty, state.editing_version_id) == ("Del borrador", True, V1)
    assert (state.save_text, state.unkept) == (vm.BACK, True)
    await _run(S.save_current_version, state)
    assert store.saved[2] == 1 and _welcome(store) is None
    assert not state.dirty and state._draft_revision == 2


# --- the saver ------------------------------------------------------------------------------


async def test_what_is_typed_is_stored_after_a_pause(
    state: S, store: _Store, started: list[str]
) -> None:
    state.set_welcome("Buenas")
    assert (state.save_text, state.unkept, started) == (vm.SAVING, True, ["autosave"])
    await _do(S.autosave, state)
    assert _welcome(store) == "Buenas"
    [written] = store.writes
    assert (written.base_version, str(written.from_version_id)) == (1, V1)
    assert (state.save_text, state.unkept, state.dirty) == (vm.SAVED, False, True)
    assert state._saver_until == (0, 0.0)


async def test_something_to_complete_is_stored_too(state: S, store: _Store) -> None:
    state.set_start_node("no-existe")
    assert state.error_count
    await _do(S.autosave, state)
    assert (
        store.writes[0].form["start_node"] == "no-existe" and state.save_text == vm.SAVED_UNFINISHED
    )


async def test_typing_without_a_pause_is_stored_at_most_every_so_often(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store
) -> None:
    savers: list[asyncio.Task[None]] = []

    def start(event: Any) -> None:
        savers.append(asyncio.create_task(_do(S.autosave, state)))

    monkeypatch.setattr(autosave, "start_event", start)
    for n in range(40):
        state.set_welcome(str(n))
        await asyncio.sleep(0.01)
    assert 1 <= len(store.writes) <= 4
    await asyncio.gather(*savers)
    assert _welcome(store) == "39" and not state.unstored


async def test_an_edit_during_the_write_is_stored_after(state: S, store: _Store) -> None:
    state.set_welcome("Uno")

    def typed() -> None:
        store.on_write = None
        state.set_welcome("Dos")

    store.on_write = typed
    await _do(S.autosave, state)
    assert [w.form["welcome"] for w in store.writes if w.form] == ["Uno", "Dos"]
    assert state.save_text == vm.SAVED


async def test_one_saver_and_a_dead_one_is_replaced(
    state: S, store: _Store, started: list[str]
) -> None:
    state._saver_until = (autosave._PROCESS, time.time() + 9)
    state.set_welcome("Uno")
    assert started == []
    await _do(S.autosave, state)
    assert store.writes == []
    for dead in ((autosave._PROCESS, time.time() - 1), (autosave._PROCESS - 1, time.time() + 9)):
        started.clear()
        state._saver_until = state._write_until = dead
        state.set_welcome(f"Otra {dead[0]}")
        assert started == ["autosave"]
        await _do(S.autosave, state)
        assert not state.unstored


async def test_a_failure_is_tried_again_and_then_said(state: S, store: _Store) -> None:
    state.set_welcome("Buenas")
    store.fail = 2
    await _do(S.autosave, state)
    assert state.save_note == vm.NOTE_SAVED

    state.set_welcome("Otra")
    store.fail = 3
    await _do(S.autosave, state)
    assert (state.save_text, state.unkept, _welcome(store)) == (vm.FAILED, True, "Buenas")
    state.set_welcome("Otra más")
    assert state.save_note == vm.NOTE_FAILED  # until something is stored
    await _do(S.retry_draft, state)
    assert (state.save_note, _welcome(store)) == (vm.NOTE_SAVED, "Otra más")


async def test_a_lost_answer_is_not_a_conflict(state: S, store: _Store) -> None:
    store.lose_answer = True
    state.set_welcome("Buenas")
    await _do(S.autosave, state)
    assert not state.conflict_latest and not state.unstored
    assert state._draft_revision == store.drafts[MENU].revision


async def test_back_to_the_version_empties_the_draft(state: S, store: _Store) -> None:
    state.set_welcome("Buenas")
    await _do(S.autosave, state)
    state.undo_change()
    assert not state.dirty and state.unkept
    await _do(S.autosave, state)
    assert _welcome(store) is None
    assert (state.save_note, state.unstored, state._draft_held) == ("", False, False)


async def test_the_origin_of_an_ai_change_is_kept(state: S, store: _Store) -> None:
    source = AiSource("modelo", "v1")
    state.set_welcome("Buenas")
    state._ai_source = source
    await _do(S.autosave, state)
    state._ai_source = None
    _open(state, store)
    assert state._ai_source == source
    await _run(S.save_current_version, state)
    assert store.saved[1] == source


async def test_another_business_is_never_written_to(state: S, store: _Store) -> None:
    state.set_welcome("Buenas")
    state._scope = {**state._scope, "tenant_id": str(uuid4())}
    await _do(S.store_now, state)
    assert store.writes == []


async def test_a_late_answer_does_not_touch_the_menu_opened_meanwhile(
    state: S, store: _Store
) -> None:
    state.set_welcome("Buenas")

    def replaced() -> None:
        store.on_write = None
        state._show_detail(store.detail(TENANT, None, UUID(OTHER)), load_form=True)

    store.on_write = replaced
    await _do(S.autosave, state)
    assert _welcome(store) == "Buenas" and UUID(OTHER) not in store.drafts
    assert (state.menu.menu_id, state._draft_revision, state._draft_held) == (OTHER, 0, False)


def test_closing_a_step_stores_at_once(state: S, started: list[str]) -> None:
    state.guided_go(2)
    assert started == []  # nothing typed
    state.set_welcome("Buenas")
    for leave in (lambda: state.guided_go(3), state.close_answer_panel, state.save_for_later):
        started.clear()
        leave()
        assert started == ["store_now"]


async def test_a_handler_that_returns_nothing_can_start_an_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Against the installed Reflex: `_apply` starts the saver from any edit."""
    sent: list[Any] = []

    async def enqueue(*events: Any) -> None:
        sent.extend(events)

    context = SimpleNamespace(router_data={"query": {"a": "b"}}, enqueue=enqueue)
    assert not server_event.start_event(S.autosave())  # outside a handler
    monkeypatch.setattr(server_event, "EventContext", SimpleNamespace(get=lambda: context))
    assert server_event.start_event(S.autosave())
    await asyncio.sleep(0)
    [event] = sent
    assert event.name.endswith("whats_app_menu_state.autosave")
    assert event.router_data == {"query": {"a": "b"}}


# --- opening, changing menu, leaving --------------------------------------------------------


async def test_the_menu_opens_where_it_was_left(state: S, store: _Store) -> None:
    store.put(_stored(replace(_form("A medias"), start_node="no-existe")))
    await _do(S.open_menu, state, MENU_ID)
    assert (state.welcome, state.dirty, state.save_text) == ("A medias", True, vm.BACK)
    assert state.error_count and not state.unkept and not state.can_undo


@pytest.mark.parametrize("kind", ["newer", "broken", "unread"])
async def test_a_draft_it_cannot_read_is_left_alone(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store, kind: str
) -> None:
    form, number = (_stored(_form("Del futuro")), 2) if kind == "newer" else ({"nodes": 3}, 1)
    if kind == "unread":
        read = replace(store.detail(TENANT, None, MENU), draft=None)
        monkeypatch.setattr(module, "menu_detail", lambda *_: read)
    else:
        store.put(
            form if kind == "newer" else {"nodes": 3}, form_version=2 if kind == "newer" else 1
        )
    before = dict(store.drafts)
    await _do(S.open_menu, state, MENU_ID)
    assert not state.dirty and (state.banner == vm.UNREADABLE) is (kind != "unread")
    state.set_welcome("Buenas")
    assert (state.save_text, state.unkept) == (vm.MANUAL, True)
    await _do(S.autosave, state)
    await _run(S.save_current_version, state)
    assert store.saved[2] is None and store.drafts == before


async def test_opening_another_menu_stores_first(state: S, store: _Store) -> None:
    state.set_welcome("Buenas")
    await _do(S.open_menu, state, OTHER)  # also what the browser's «atrás» calls
    assert (_welcome(store), state.menu.menu_id) == ("Buenas", OTHER)
    await _do(S.open_menu, state, MENU_ID)
    assert (state.welcome, state.dirty) == ("Buenas", True)


async def test_what_is_typed_while_it_opens_is_stored_too(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store
) -> None:
    reads = []

    def read(*args: Any) -> provider.MenuDetail:
        if not reads:
            state.set_welcome("En medio")
        reads.append(1)
        return store.detail(*args)

    monkeypatch.setattr(module, "menu_detail", read)
    await _do(S.open_menu, state, OTHER)
    assert (_welcome(store), state.menu.menu_id, len(reads)) == ("En medio", OTHER, 2)


async def test_without_storing_it_asks_before_opening_another(state: S, store: _Store) -> None:
    state.set_welcome("Buenas")
    store.fail = 3
    await _do(S.open_menu, state, OTHER)
    assert (state.menu.menu_id, state.welcome) == (MENU_ID, "Buenas")
    assert not state.opening and state.save_note == vm.NOTE_FAILED
    await _do(S.open_menu, state, OTHER, "", True)  # «Cambiar sin guardar»
    assert (state.menu.menu_id, _welcome(store)) == (OTHER, None)


async def test_a_new_menu_waits_for_what_is_typed(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store
) -> None:
    async def address(self: object) -> str:
        return ""

    monkeypatch.setattr(S, "_profile_address", address)
    made = store.detail(TENANT, None, UUID(OTHER))
    monkeypatch.setattr(module, "create_menu", lambda *_, **__: made)
    state.new_name, state.new_template = "Nuevo", "empty"
    state.set_welcome("Buenas")
    store.fail = 3
    await _run(S.create_new_menu, state)
    assert (state.new_error, state.menu.menu_id) == (vm.FAILED_STAY, MENU_ID)
    await _run(S.create_new_menu, state)
    assert (_welcome(store), state.menu.menu_id) == ("Buenas", OTHER)


@pytest.mark.parametrize("fails", [False, True])
async def test_changing_number_stores_first(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store, fails: bool
) -> None:
    async def another(self: object) -> str:
        return str(uuid4())

    def unread(*_: object) -> None:
        raise OperationalError("select", {}, Exception("down"))

    state.set_welcome("Buenas")
    store.fail = 3 if fails else 0
    monkeypatch.setattr(S, "_connection_id", another)
    monkeypatch.setattr(module, "number_scope", unread)
    said = await _run(S.ensure_loaded, state)
    assert _welcome(store) == (None if fails else "Buenas")
    assert ("No pudimos guardar" in str(said)) is fails
    assert (state.menu.menu_id, state.unstored, state.save_note) == ("", False, "")


async def test_going_to_another_page(state: S, store: _Store) -> None:
    state.set_welcome("")
    for go in (S.save_and_open_catalog, S.save_and_open_payments, S.save_and_open_brand):
        [away] = await _run(go, state)
        assert "redirect" in str(away)
    assert _welcome(store) == "" and store.latest == 1  # no version is made

    state.set_welcome("Buenas")
    store.fail = 3
    assert await _run(S.save_and_open_catalog, state) == []
    assert state.banner == vm.FAILED_STAY


async def test_coming_back_shows_what_another_phone_saved(state: S, store: _Store) -> None:
    state.guided_step = 3
    await _do(S.check_draft, state)
    assert state.banner == ""
    store.put(_stored(_form("Del teléfono")))
    await _do(S.check_draft, state)
    assert (state.welcome, state.banner, state.guided_step) == ("Del teléfono", vm.NEWER_SHOWN, 3)
    state.set_welcome("Mía")
    store.put(_stored(_form("Otra vez")))
    await _do(S.check_draft, state)
    assert state.welcome == "Mía" and state.conflict_latest


async def test_switched_on_over_changes_typed_before(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store
) -> None:
    monkeypatch.setenv(vm.MENU_AUTOSAVE_SWITCH, "off")
    _open(state, store)
    state.set_welcome("De antes")
    monkeypatch.setenv(vm.MENU_AUTOSAVE_SWITCH, "on")
    await _do(S.check_draft, state)
    await _do(S.autosave, state)
    assert _welcome(store) == "De antes"


async def test_switched_off_with_changes_not_stored_loses_nothing(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store
) -> None:
    state.set_welcome("Buenas")
    monkeypatch.setenv(vm.MENU_AUTOSAVE_SWITCH, "off")
    await _do(S.open_menu, state, OTHER)
    assert (state.menu.menu_id, state.welcome, state.unkept) == (MENU_ID, "Buenas", True)
    assert store.writes == []


# --- versions -------------------------------------------------------------------------------


async def test_publishing_empties_the_draft(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store
) -> None:
    published: list[str] = []

    async def publish(*args: Any, **_: Any) -> provider.PublishOutcome:
        published.append(str(args[4]))
        detail = store.detail(TENANT, None, MENU)
        return provider.PublishOutcome(detail, "", "ok", True, False)

    monkeypatch.setattr(module, "publish_version", publish)
    state.set_welcome("Buenas")
    await _run(S.publish_current, state)
    assert published == [V2] and _welcome(store) is None
    assert (state.dirty, state.save_note, state.unkept) == (False, "", False)
    state.set_welcome("Después")
    await _do(S.autosave, state)
    assert _welcome(store) == "Después" and not state.conflict_latest


async def test_an_edit_while_a_version_is_saved_stays_a_draft(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store
) -> None:
    state.set_welcome("Buenas")

    def save(*args: Any, **kw: Any) -> provider.MenuDetail:
        detail = store.save_version(*args, **kw)
        state.set_welcome("En medio")
        return detail

    monkeypatch.setattr(module, "save_version", save)
    await _run(S.save_current_version, state)
    assert state.dirty and state.unstored
    await _do(S.autosave, state)
    assert _welcome(store) == "En medio" and store.drafts[MENU].base_version == 2


# --- two tabs -------------------------------------------------------------------------------


@pytest.mark.parametrize("theirs", ["draft", "version"])
async def test_a_save_from_another_tab_stops_until_the_owner_chooses(
    state: S, store: _Store, theirs: str
) -> None:
    state.set_welcome("Mía")
    if theirs == "draft":
        store.put(_stored(_form("Suya")))
    else:
        store.add_version(V3)
    await _do(S.autosave, state)
    assert state.conflict_latest and state.save_text == vm.CHOOSE and state.unkept
    state.set_welcome("")  # goes on typing, with something to complete
    await _do(S.autosave, state)
    assert _welcome(store) == ("Suya" if theirs == "draft" else None)

    await _run(S.keep_mine, state)
    assert not state.conflict_latest and _welcome(store) == "" and state.welcome == ""
    assert store.drafts[MENU].base_version == store.latest


@pytest.mark.parametrize("theirs", ["draft", "version"])
async def test_using_what_was_saved(state: S, store: _Store, theirs: str) -> None:
    state.set_welcome("Mía")
    await _do(S.autosave, state)
    if theirs == "draft":
        store.put(_stored(_form("Suya")))
    else:
        store.add_version(V3)
    state.set_welcome("Mía otra vez")
    state.guided_step = 2
    await _do(S.autosave, state)
    await _run(S.use_theirs, state)
    assert not state.conflict_latest and not state.unkept and state.guided_step == 2
    if theirs == "draft":
        assert (state.welcome, state.dirty) == ("Suya", True)
    else:
        assert (state.editing_version_id, state.dirty, _welcome(store)) == (V3, False, None)


async def test_a_draft_older_than_the_newest_version_asks_on_opening(
    state: S, store: _Store
) -> None:
    store.put(_stored(_form("Vieja")))
    store.add_version(V3)
    await _do(S.open_menu, state, MENU_ID)
    assert (state.welcome, state.editing_version_id) == ("Vieja", V1)
    assert state.conflict_latest == 2 and not state.unkept


async def test_an_older_version_over_a_draft_asks_at_the_first_change(
    state: S, store: _Store
) -> None:
    store.add_version(V2)
    store.put(_stored(_form("Pendiente")), from_version_id=UUID(V2))
    await _do(S.open_menu, state, MENU_ID, V1)
    assert (state.editing_version_id, state.dirty, state.conflict_latest) == (V1, False, 0)
    state.set_welcome("Sobre la vieja")
    assert state.conflict_words[0] == "Ya tienes cambios sin publicar en este menú."
    state.undo_change()
    assert not state.conflict_latest and not state.unkept

    state.set_welcome("Sobre la vieja")
    await _do(S.autosave, state)
    assert _welcome(store) == "Pendiente"
    await _run(S.use_theirs, state)  # «Volver a esos cambios»
    assert (state.welcome, state.editing_version_id, state.conflict_latest) == ("Pendiente", V2, 0)

    await _do(S.open_menu, state, MENU_ID, V1)
    state.set_welcome("Sobre la vieja")
    await _run(S.keep_mine, state)  # «Reemplazarlos»
    assert _welcome(store) == "Sobre la vieja"
    assert str(store.drafts[MENU].from_version_id) == V1


async def test_off_replacing_the_draft_makes_no_version(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store
) -> None:
    monkeypatch.setenv(vm.MENU_AUTOSAVE_SWITCH, "off")
    store.add_version(V2)
    store.put(_stored(_form("Pendiente")), from_version_id=UUID(V2))
    await _do(S.open_menu, state, MENU_ID, V1)
    state.set_welcome("Sobre la vieja")
    await _run(S.keep_mine, state)
    assert (state.conflict_latest, state.dirty, store.latest) == (0, True, 2)
    assert _welcome(store) == "Pendiente"  # until a version is saved


# --- the provider ---------------------------------------------------------------------------


def test_an_unread_draft_does_not_stop_the_menu() -> None:
    def broken(**_: Any) -> MenuDraftRecord:
        raise OperationalError("select", {}, Exception("down"))

    assert provider._draft(SimpleNamespace(get_draft=broken), TENANT, MENU) is None  # type: ignore[arg-type]


def test_the_draft_is_not_in_a_repr() -> None:
    write = provider.DraftWrite(MENU_ID, pack(_form("Secreto")), 1, 1, V1, None)
    assert "snapshot" not in repr(write)


# --- two things at the same time, with a real lock ------------------------------------------


class _Locked(_Proxy):
    """Reflex's proxy with its lock: one block at a time, and every wait lets others in."""

    def __init__(self, state: S, lock: asyncio.Lock) -> None:
        super().__init__(state)
        object.__setattr__(self, "_lock", lock)

    async def __aenter__(self) -> _Locked:
        await self._lock.acquire()
        return self

    async def __aexit__(self, *exc: object) -> None:
        self._lock.release()
        await asyncio.sleep(0)


class _Tab:
    """Runs handlers of one tab together. `hold` stops the next write in the database."""

    def __init__(self, state: S, store: _Store) -> None:
        self.state, self.store, self.lock = state, store, asyncio.Lock()
        self.inside = threading.Event()
        self.go_on = threading.Event()

    def start(self, handler: Any, *args: Any) -> asyncio.Task[list[Any]]:
        async def run() -> list[Any]:
            made = handler.fn(_Locked(self.state, self.lock), *args)
            if hasattr(made, "__aiter__"):
                return [event async for event in made]
            await made
            return []

        return asyncio.create_task(run())

    def hold(self) -> None:
        def wait() -> None:
            self.store.on_write = None
            self.inside.set()
            assert self.go_on.wait(5)

        self.store.on_write = wait

    async def until(self, true: Any) -> None:
        for _ in range(1000):
            if true():
                return
            await asyncio.sleep(0.002)
        raise AssertionError("it never happened")


@pytest.fixture
def tab(state: S, store: _Store) -> Iterator[_Tab]:
    tab = _Tab(state, store)
    yield tab
    tab.go_on.set()


@pytest.fixture
def published(monkeypatch: pytest.MonkeyPatch, store: _Store) -> list[tuple[str, str]]:
    """What went out: the menu and its version."""
    out: list[tuple[str, str]] = []

    async def publish(*args: Any, **_: Any) -> provider.PublishOutcome:
        out.append((str(args[3]), str(args[4])))
        return provider.PublishOutcome(store.detail(TENANT, None, args[3]), "", "ok", True, False)

    monkeypatch.setattr(module, "publish_version", publish)
    return out


async def test_two_writes_of_a_tab_never_overlap(tab: _Tab) -> None:
    tab.state.set_welcome("Uno")
    tab.hold()
    first = tab.start(S.store_now)
    await tab.until(tab.inside.is_set)
    tab.state.set_welcome("Dos")
    second = tab.start(S.store_now)
    await asyncio.sleep(0.05)
    assert tab.store.writes == []  # the second one waits
    tab.go_on.set()
    await asyncio.gather(first, second)
    assert not tab.state.conflict_latest and not tab.state.unstored
    assert [w.form["welcome"] for w in tab.store.writes if w.form] == ["Uno", "Dos"]


async def test_a_version_waits_for_the_write_on_its_way(tab: _Tab) -> None:
    tab.state.set_welcome("Uno")
    tab.hold()
    writing = tab.start(S.store_now)
    await tab.until(tab.inside.is_set)
    saving = tab.start(S.save_current_version)
    await asyncio.sleep(0.05)
    assert tab.store.latest == 1
    tab.go_on.set()
    await asyncio.gather(writing, saving)
    assert tab.store.latest == 2 and _welcome(tab.store) is None
    assert not (tab.state.conflict_latest or tab.state.unkept or tab.state.dirty)


@pytest.mark.parametrize("write", ["fails", "slow"])
async def test_what_is_published_is_what_was_confirmed(
    monkeypatch: pytest.MonkeyPatch, tab: _Tab, published: list[tuple[str, str]], write: str
) -> None:
    """Confirmed on one menu, and another is opened while the draft is being stored."""
    state = tab.state
    monkeypatch.setattr(vm, "RETRY_AFTER_S", (0.1, 0.1))
    state.set_welcome("Buenas")
    if write == "fails":
        tab.store.fail = 1
    else:
        tab.hold()
    publishing = tab.start(S.publish_current)
    await tab.until(lambda: tab.inside.is_set() or state._draft_sent)
    assert state.publishing and not state.can_publish
    assert state.choose_version(OTHER) is None  # only the browser's «atrás» gets there
    opening = tab.start(S.open_menu, OTHER)
    await asyncio.sleep(0.02)
    tab.go_on.set()
    said, _ = await asyncio.gather(publishing, opening)
    assert published == [] and tab.store.latest == 1
    assert "No publicamos" in str(said) and state.menu.name in str(said)
    assert (state.menu.menu_id, _welcome(tab.store)) == (OTHER, "Buenas")
    assert not (state.publishing or state.saving or state.opening)


async def test_an_edit_after_confirming_is_not_published_nor_lost(
    tab: _Tab, published: list[tuple[str, str]]
) -> None:
    tab.state.set_welcome("Confirmado")
    tab.hold()
    publishing = tab.start(S.publish_current)
    await tab.until(tab.inside.is_set)
    tab.state.set_welcome("Después")
    tab.go_on.set()
    await publishing
    assert published == [(MENU_ID, V2)]
    assert "Confirmado" in str(tab.store.saved[0]) and "Después" not in str(tab.store.saved[0])
    assert (tab.state.welcome, tab.state.dirty, tab.state.unkept) == ("Después", True, True)
    await tab.start(S.autosave)
    assert _welcome(tab.store) == "Después" and not tab.state.unkept


async def test_a_draft_that_fails_does_not_stop_publishing(
    tab: _Tab, published: list[tuple[str, str]]
) -> None:
    tab.state.set_welcome("Buenas")
    tab.store.fail = 3
    await tab.start(S.publish_current)
    assert published == [(MENU_ID, V2)]
    assert not (tab.state.dirty or tab.state.unkept or tab.state.publishing)


async def test_a_new_menu_is_made_once_and_only_where_it_was_asked(
    monkeypatch: pytest.MonkeyPatch, tab: _Tab
) -> None:
    made: list[str] = []

    def create(_tenant: Any, _scope: Any, name: str, *_: Any, **__: Any) -> provider.MenuDetail:
        made.append(name)
        return tab.store.detail(TENANT, None, UUID(OTHER))

    async def address(self: object) -> str:
        return ""

    monkeypatch.setattr(module, "create_menu", create)
    monkeypatch.setattr(S, "_profile_address", address)
    state = tab.state
    state.new_name, state.new_template = "Nuevo", "empty"
    state.set_welcome("Buenas")
    tab.hold()
    taps = [tab.start(S.create_new_menu), tab.start(S.create_new_menu)]
    await tab.until(tab.inside.is_set)
    await asyncio.sleep(0.02)
    tab.go_on.set()
    await asyncio.gather(*taps)
    assert made == ["Nuevo"]

    _open(state, tab.store)
    state.set_welcome("Otra")
    tab.inside.clear()
    tab.go_on.clear()
    tab.hold()
    asked = tab.start(S.create_new_menu)
    await tab.until(tab.inside.is_set)
    state._reset_number_scoped()  # another number was chosen
    tab.go_on.set()
    assert "No creamos «Nuevo»" in str(await asked)
    assert made == ["Nuevo"] and not state.creating


@pytest.mark.parametrize("handler", [S.save_and_open_catalog, S.save_and_open_brand])
async def test_leaving_is_dropped_when_something_else_was_opened(tab: _Tab, handler: Any) -> None:
    tab.state.set_welcome("Buenas")
    tab.hold()
    leaving = tab.start(handler)
    await tab.until(tab.inside.is_set)
    opening = tab.start(S.open_menu, OTHER)
    tab.go_on.set()
    gone, _ = await asyncio.gather(leaving, opening)
    # Stored first and the page changes, or the other menu won: never a menu that is not asked.
    assert gone == [] or "redirect" in str(gone)
    assert _welcome(tab.store) == "Buenas"


@pytest.mark.parametrize("fails", [False, True])
async def test_a_menu_of_the_number_before_is_not_opened(
    monkeypatch: pytest.MonkeyPatch, tab: _Tab, started: list[str], fails: bool
) -> None:
    monkeypatch.setattr(
        module, "start_event", lambda e: started.append(e.handler.fn.__name__) or True
    )

    def read(*args: Any) -> provider.MenuDetail:
        tab.inside.set()
        assert tab.go_on.wait(5)
        if fails:
            raise provider.MenuNotFound
        return tab.store.detail(*args)

    monkeypatch.setattr(module, "menu_detail", read)
    opening = tab.start(S.open_menu, OTHER)
    await tab.until(tab.inside.is_set)
    cards = tab.state._cards
    tab.state._reset_number_scoped()
    tab.state._cards = cards  # the new number has menus
    tab.go_on.set()
    await opening
    assert tab.state.menu.menu_id == "" and not tab.state.opening
    assert tab.state.banner == "" and started.count("open_menu") == bool(cards)


# --- what the review found ------------------------------------------------------------------


@pytest.mark.parametrize("switch", ["on", "off"])
async def test_another_version_over_a_waiting_draft_asks_first(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store, switch: str
) -> None:
    monkeypatch.setenv(vm.MENU_AUTOSAVE_SWITCH, switch)
    store.add_version(V2)
    store.put(_stored(_form("Pendiente")), from_version_id=UUID(V2))
    state.order_form_ready = state.takes_order_form = True
    for start in (state.open_proposal, state.open_upgrade):
        await _do(S.open_menu, state, MENU_ID, V1)
        state.order_form_ready = state.takes_order_form = True
        assert not state.dirty and start() is not None
        assert state.conflict_over == vm.OVER_OWN_DRAFT
        assert not state.import_phase and not state.upgrade_step
        assert "pierde lo que acabas" not in " ".join(state.conflict_words)
        await _run(S.use_theirs, state)
        assert (state.welcome, state.dirty) == ("Pendiente", True)

    # An assistant that was already open writes nothing either.
    for handler, begin in (
        (S.save_proposal, {"import_phase": "propose_review", "_proposal": {"payload": {}}}),
        (S.save_upgrade, {"upgrade_step": "review"}),
    ):
        await _do(S.open_menu, state, MENU_ID, V1)
        for name, value in begin.items():
            setattr(state, name, value)
        state._upgrade_base = dict(state._valid_payload)
        assert await _run(handler, state) != []
        assert state.conflict_over == vm.OVER_OWN_DRAFT and not state.saving
        assert _welcome(store) == "Pendiente" and store.latest == 2

    await _run(S.keep_mine, state)  # «Reemplazarlos»: now it may start
    assert not state.conflict_latest and not state.dirty and _welcome(store) == "Pendiente"
    assert state.open_proposal() is not None and state.import_phase


async def test_every_unanswered_save_is_remembered(state: S, store: _Store) -> None:
    state.set_welcome("A")
    store.lose_answer = True
    store.fail = 0
    real, lost = store.save_draft, []

    def flaky(**kw: Any) -> MenuDraftRecord:
        """A lands without an answer; then nothing arrives until B is typed and tried."""
        lost.append(kw["form"]["welcome"])
        if len(lost) == 1:
            return real(**kw)
        raise MenuDraftNotSaved("08006")

    store.save_draft = flaky  # type: ignore[method-assign]
    await _do(S.store_now, state)
    state.set_welcome("B")
    await _do(S.store_now, state)
    assert _welcome(store) == "A" and state.save_note == vm.NOTE_FAILED
    store.save_draft = real  # type: ignore[method-assign]
    state.set_welcome("C")
    await _do(S.store_now, state)
    assert not state.conflict_latest and _welcome(store) == "C"


@pytest.mark.parametrize("repeat", [False, True])
def test_a_version_empties_our_own_unanswered_draft(
    monkeypatch: pytest.MonkeyPatch, repeat: bool
) -> None:
    """Against the repository's own rules, in memory."""
    repo = MemoryMenuRepository()

    def owned(r: Any, tenant_id: UUID, _scope: Any, menu_id: UUID) -> Any:
        return r.get_menu(tenant_id=tenant_id, menu_id=menu_id)

    monkeypatch.setattr(provider, "_owned_menu", owned)
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=uuid4(), name="Principal")
    mine = pack(validate_form(_form("Mía")).form)
    write = provider.DraftWrite(str(menu.id), mine, 0, 0, "", None)
    provider.store_draft(TENANT, None, write, repo=repo)  # type: ignore[arg-type]

    def saved(sent: tuple[Any, ...]) -> provider.MenuDetail:
        payload = BIANKI_DEMO_MENU.model_dump(mode="json")
        draft: Any = {"draft_revision": 0, "draft_sent": sent}
        scope: Any = None
        return provider.save_version(
            TENANT, scope, menu.id, payload, expected_latest=0, **draft, repo=repo
        )

    if not repeat:
        with pytest.raises(provider.DraftConflict):
            saved((pack(validate_form(_form("Otra")).form),))
        return
    detail = saved((mine,))
    assert detail.draft is not None and detail.draft.form is None
    assert detail.draft_left == detail.draft.revision == 2


async def test_without_a_session_it_says_so(state: S, store: _Store) -> None:
    state.set_welcome("Buenas")
    state._scope = {**state._scope, "tenant_id": str(uuid4())}
    await _do(S.autosave, state)
    assert (state.save_note, state.unkept, store.writes) == (vm.NOTE_FAILED, True, [])


async def test_a_read_from_before_our_save_is_not_shown(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store
) -> None:
    state.set_welcome("Uno")
    await _do(S.autosave, state)
    before = store.detail(TENANT, None, MENU)
    state.set_welcome("Dos")
    await _do(S.autosave, state)
    monkeypatch.setattr(autosave, "menu_detail", lambda *_: before)
    await _do(S.check_draft, state)
    assert (state.welcome, state.banner) == ("Dos", "")


def test_the_last_letters_are_only_listened_to_with_the_switch() -> None:
    from . import whatsapp_tab_menu

    source = inspect.getsource(whatsapp_tab_menu)
    assert "S.autosave_on, last_letters()" in source


def test_the_last_letters_go_before_reflex_hangs_up() -> None:
    """In the head, so that their listener is registered before Reflex's."""
    from Qualify.Qualify import app

    assert any("qMenuLastLetters" in str(part) for part in app.head_components)


@pytest.fixture
def auth(monkeypatch: pytest.MonkeyPatch, tab: _Tab) -> Any:
    """`AuthState` in its background event, whose tab has the menu editor open."""

    class Auth(_Locked):
        async def get_state(self, _cls: Any) -> S:
            return tab.state

    monkeypatch.setattr(autosave, "_LEAVING_S", 0.2)
    return Auth(tab.state, tab.lock)


@pytest.mark.parametrize("case", ["stored", "fails", "slow", "nothing"])
async def test_leaving_stores_first_and_never_waits_long(
    state: S, store: _Store, tab: _Tab, auth: Any, case: str
) -> None:
    if case != "nothing":
        state.set_welcome("Buenas")
    store.fail = 1 if case == "fails" else 0
    if case == "slow":
        tab.hold()
    began = time.time()
    kept = await autosave.store_before_leaving(auth)
    assert time.time() - began < 1
    assert _welcome(store) == ("Buenas" if case == "stored" else None)
    assert kept is (case in ("stored", "nothing")) is not state.unstored
    notes = {"stored": vm.NOTE_SAVED, "nothing": ""}
    assert state.save_note == notes.get(case, vm.NOTE_FAILED)
    if case in ("fails", "slow"):  # who stays can go on, also when the answer comes late
        tab.go_on.set()
        await asyncio.sleep(0.05)
        await _do(S.retry_draft, state)
        assert (state.unstored, state.conflict_latest, _welcome(store)) == (False, 0, "Buenas")


async def test_logging_out_stores_before_the_session_ends(
    monkeypatch: pytest.MonkeyPatch, state: S, store: _Store, tab: _Tab
) -> None:
    from . import auth_state

    at_the_end: list[str | None] = []

    class Auth(_Locked):
        _access_token = "token"
        router = SimpleNamespace(session=SimpleNamespace(client_token="t"))

        async def get_state(self, _cls: Any) -> S:
            return state

        async def _reset_business_states(self) -> None:
            at_the_end.append(_welcome(store))

        def reset(self) -> None:
            pass

    monkeypatch.setattr(
        auth_state, "_sign_out_blocking", lambda _token: at_the_end.append(_welcome(store))
    )
    monkeypatch.setattr(auth_state, "forget_tab", lambda _token: None)
    state.set_welcome("Buenas")
    await _run_events(auth_state.AuthState.logout.fn(Auth(state, tab.lock)))
    assert at_the_end == ["Buenas", "Buenas"]


async def _run_events(events: Any) -> list[Any]:
    return [event async for event in events]


async def test_changing_business_is_stopped_once_by_what_is_not_stored(
    state: S, store: _Store, auth: Any
) -> None:
    assert await autosave.store_before_switch(auth) == ""
    state.set_welcome("Buenas")
    assert await autosave.store_before_switch(auth) == "" and _welcome(store) == "Buenas"

    store.fail = 9
    state.set_welcome("Otra")
    told = await autosave.store_before_switch(auth)
    assert f"«{state.menu.name}»" in told and "sigues aquí" in told
    assert await autosave.store_before_switch(auth) == ""  # the owner was told
    state.set_welcome("Y otra")
    assert await autosave.store_before_switch(auth) == told


async def test_retrying_is_said_until_the_next_edit(state: S, store: _Store) -> None:
    store.fail = 3
    state.set_welcome("Buenas")
    await _do(S.store_now, state)
    assert (state.save_note, state.retry_step) == (vm.NOTE_FAILED, "")
    steps: list[str] = []
    store.on_write = lambda: steps.append(state.retry_step)
    store.fail = 3
    await _do(S.retry_draft, state)
    assert (state.save_note, state.retry_step) == (vm.NOTE_FAILED, "")
    await _do(S.retry_draft, state)
    assert set(steps) == {vm.RETRY_GOING}
    assert (state.save_note, state.retry_step) == (vm.NOTE_SAVED, vm.RETRY_DONE)
    state.set_welcome("Otra")
    assert state.retry_step == ""


async def test_a_retry_cut_by_a_restart_ends_with_the_next_save(state: S, store: _Store) -> None:
    state.set_welcome("Buenas")
    state.retry_step = vm.RETRY_GOING  # who was retrying is gone
    await _do(S.store_now, state)
    assert (state.save_note, state.retry_step) == (vm.NOTE_SAVED, vm.RETRY_DONE)


def test_going_back_to_the_own_draft_comes_first() -> None:
    for typed in (True, False):
        own = vm.conflict_words(vm.OVER_OWN_DRAFT, autosave=True, typed=typed)
        assert (own[1], own[3]) == ("Volver a esos cambios", "Reemplazarlos")
    other = vm.conflict_words(vm.OVER_DRAFT, autosave=True, typed=True)
    assert (other[1], other[3]) == ("Quedarme con lo mío", "Usar lo que se guardó")
