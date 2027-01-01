"""m-25460500 — «Cuando estás cerrado», offline: the words, the draft, the provider over the
in-memory store (another business's number, the hours that block it), and the state's gate,
errors, stale answers and unsaved changes."""

from __future__ import annotations

import re
from datetime import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.business_info import Shift
from qualify_api.whatsapp.closed_hours import (
    MAX_NOTICE_CHARS,
    BusinessClock,
    ClosedHoursService,
    MemoryClosedNoticeStore,
    NoticeNeedsHours,
    NoticeNumberNotFound,
)

from . import whatsapp_closed_provider as provider
from . import whatsapp_closed_state as state_module
from . import whatsapp_closed_vm as vm
from .auth_state import AuthState
from .business_info_vm import returns_to_post
from .catalog_vm import return_place_for, safe_return_path
from .close_guard import CLOSED_GUARD, disarm_all_script
from .whatsapp_closed_state import WhatsAppClosedState
from .whatsapp_state import WhatsAppState

_HERE = Path(__file__).parent
TENANT = UUID("a0000000-0000-4000-8000-000025460500")
OTHER = UUID("b0000000-0000-4000-8000-000025460500")
CONN = "d0000000-0000-4000-8000-000025460500"
CONN_2 = "e0000000-0000-4000-8000-000025460500"
OWN = "Hola, ya cerramos. Volvemos {apertura}."
OPEN_WEEK = tuple(Shift(weekday=d, opens_at=time(8), closes_at=time(18)) for d in range(1, 8))


# -- words and draft ------------------------------------------------------------------------


def test_no_copy_says_qualify_answers_by_itself_or_uses_english() -> None:
    texts = [v for k, v in vars(vm).items() if k.isupper() and isinstance(v, str)]
    assert len(texts) > 30
    for text in texts:
        assert not re.search(
            r"autom[aá]tic|respuesta autom|\bbot\b|\bchat ?bot|\bonline\b|\btoken\b|placeholder",
            text,
            re.IGNORECASE,
        ), text
    assert "una sola vez" in vm.SWITCH_HELP and "Por responder" in vm.SWITCH_HELP


def test_a_suggested_text_follows_the_orders_choice_and_an_own_one_stays() -> None:
    yes, no = vm.suggested(True), vm.suggested(False)
    assert yes != no and not vm.is_own_text(yes) and not vm.is_own_text(no)
    assert vm.text_after_orders(yes, False) == no
    assert vm.text_after_orders(no, True) == yes
    assert vm.text_after_orders("  ", False) == no
    assert vm.text_after_orders(OWN, False) == OWN
    assert vm.is_own_text(OWN) and vm.is_own_text("x" * (MAX_NOTICE_CHARS + 1))


def test_the_opening_is_inserted_at_the_cursor() -> None:
    assert vm.with_opening("Abrimos.", 7) == "Abrimos {apertura}."
    assert vm.with_opening("Abrimos  y ya", 8) == "Abrimos {apertura} y ya"
    assert vm.with_opening("Abrimos", -1) == "Abrimos {apertura}"
    assert vm.with_opening("", 0) == "{apertura}"


def test_text_problems_are_the_services() -> None:
    assert vm.text_problem(OWN) == ""
    assert vm.text_problem("Hola {nombre}") != ""
    assert str(MAX_NOTICE_CHARS) in vm.text_problem("x" * (MAX_NOTICE_CHARS + 1))
    assert vm.counter(" hola ") == f"4/{MAX_NOTICE_CHARS}"


def test_the_hours_link_comes_back_to_the_same_number() -> None:
    back = vm.closed_href(CONN)
    assert safe_return_path(back) == back
    assert returns_to_post(back) and return_place_for(back) == "Cuando estás cerrado"
    assert vm.hours_href(CONN).startswith("/brand/negocio?dato=horario&volver=")
    assert not returns_to_post("/chats/ajustes/whatsapp/perfil")


def test_only_paths_of_the_app_are_followed() -> None:
    assert vm.app_path("/catalog?x=1") == "/catalog?x=1"
    for bad in ("//evil.co", "https://evil.co", "/\\evil.co", None, 3):
        assert vm.app_path(bad) == ""


def test_the_guard_is_disarmed_with_the_others() -> None:
    assert CLOSED_GUARD in disarm_all_script()


def test_the_state_resets_on_logout() -> None:
    assert "WhatsAppClosedState," in (_HERE / "auth_state.py").read_text("utf-8")


def test_the_panel_never_touches_the_backend() -> None:
    source = (_HERE / "whatsapp_tab_closed.py").read_text("utf-8")
    assert "qualify_api" not in source and "whatsapp_closed_provider" not in source


# -- provider --------------------------------------------------------------------------------


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> MemoryClosedNoticeStore:
    store = MemoryClosedNoticeStore()
    monkeypatch.setattr(provider, "_service", lambda: ClosedHoursService(store))
    monkeypatch.setattr(provider, "_brand_facts", lambda *_: (True, "Lunes a domingo", True))
    monkeypatch.setattr(provider, "acting_user_id", lambda _t: None)
    return store


def _number(store: MemoryClosedNoticeStore, shifts: Any, zone: str | None) -> None:
    store.add_number(
        tenant_id=TENANT,
        connection_id=UUID(CONN),
        clock=BusinessClock(shifts=shifts, timezone=zone, country="CO"),
    )


def test_load_brings_the_suggested_text_and_what_the_customer_reads(
    store: MemoryClosedNoticeStore,
) -> None:
    _number(store, OPEN_WEEK, "America/Bogota")
    view = provider.load(TENANT, UUID(CONN))
    assert not view.enabled and view.takes_orders and view.blocker == ""
    assert view.text == vm.suggested(True)
    assert view.opening and vm.OPENING not in view.preview and view.opening in view.preview


@pytest.mark.parametrize(
    ("shifts", "zone", "blocker"),
    [
        ((), "America/Bogota", vm.BLOCK_HOURS),
        (OPEN_WEEK, None, vm.BLOCK_ZONE),
        (
            tuple(Shift(weekday=d, opens_at=time(0), closes_at=time(0)) for d in range(1, 8)),
            "America/Bogota",
            vm.BLOCK_ALWAYS_OPEN,
        ),
    ],
)
def test_what_blocks_it_is_told(
    store: MemoryClosedNoticeStore, shifts: Any, zone: str | None, blocker: str
) -> None:
    _number(store, shifts, zone)
    view = provider.load(TENANT, UUID(CONN))
    assert view.blocker == blocker and view.blocker_text and view.preview == ""
    assert view.text == vm.suggested(True)  # the message can still be written


def test_a_number_without_a_business_says_so(
    store: MemoryClosedNoticeStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    _number(store, OPEN_WEEK, "America/Bogota")
    monkeypatch.setattr(provider, "_brand_facts", lambda *_: (False, "", False))
    assert provider.load(TENANT, UUID(CONN)).blocker == vm.BLOCK_BRAND


def test_the_menu_tip_is_about_the_number_on_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    """U3: the brand's other number has a published menu; this one does not."""
    published = {UUID(CONN): None, UUID(CONN_2): UUID(CONN_2)}
    asked: list[UUID] = []

    def list_menus(*, tenant_id: UUID, phone_number_row_id: UUID) -> list[Any]:
        asked.append(phone_number_row_id)
        return [SimpleNamespace(published_version_id=published[phone_number_row_id])]

    info = SimpleNamespace(get=lambda **_: SimpleNamespace(shifts=OPEN_WEEK))
    monkeypatch.setattr(
        provider, "number_scope", lambda _t, c: SimpleNamespace(brand_id=OTHER, phone_row_id=c)
    )
    monkeypatch.setattr(
        provider, "default_repository", lambda: SimpleNamespace(list_menus=list_menus)
    )
    monkeypatch.setattr(provider, "PostgresBusinessInfoRepository", lambda: None)
    monkeypatch.setattr(provider, "BusinessInfoService", lambda _r: info)
    monkeypatch.setattr(provider, "read_business_locale", lambda _t: None)
    assert provider._brand_facts(TENANT, UUID(CONN))[2] is False
    assert provider._brand_facts(TENANT, UUID(CONN_2))[2] is True
    assert asked == [UUID(CONN), UUID(CONN_2)]


def test_another_business_cannot_read_or_save_the_number(store: MemoryClosedNoticeStore) -> None:
    _number(store, OPEN_WEEK, "America/Bogota")
    with pytest.raises(NoticeNumberNotFound):
        provider.load(OTHER, UUID(CONN))
    with pytest.raises(NoticeNumberNotFound):
        provider.save(OTHER, UUID(CONN), enabled=True, text=OWN, takes_orders=True)
    provider.save(TENANT, UUID(CONN), enabled=True, text=OWN, takes_orders=False)
    view = provider.load(TENANT, UUID(CONN))
    assert (view.enabled, view.takes_orders, view.text) == (True, False, OWN)


# -- state -----------------------------------------------------------------------------------


class _Box:
    def __init__(self) -> None:
        self.tenant = str(TENANT)
        self.selected = CONN
        self.numbers = [CONN, CONN_2]
        self.view = vm.ClosedView(
            text=vm.suggested(True), hours="Lunes a domingo", opening="mañana", preview="Hola"
        )
        self.loads: list[tuple[UUID, UUID]] = []
        self.saves: list[dict[str, Any]] = []
        self.error: Exception | None = None
        self.on_load: Any = None


@pytest.fixture
def box(monkeypatch: pytest.MonkeyPatch) -> _Box:
    box = _Box()

    async def get_state(self: Any, cls: type) -> Any:
        if cls is AuthState:
            return SimpleNamespace(session_tenant_id=box.tenant)
        assert cls is WhatsAppState
        return SimpleNamespace(
            selected_connection_id=box.selected,
            numbers=[SimpleNamespace(connection_id=c) for c in box.numbers],
        )

    def load(tenant: UUID, connection: UUID) -> vm.ClosedView:
        box.loads.append((tenant, connection))
        if box.on_load:
            box.on_load()
        if box.error:
            raise box.error
        return box.view

    def save(tenant: UUID, connection: UUID, **draft: Any) -> Any:
        if box.error:
            raise box.error
        box.saves.append({"tenant": tenant, "connection": connection, **draft})
        return SimpleNamespace(
            enabled=draft["enabled"],
            takes_orders=draft["takes_orders"],
            template=draft["text"].strip(),  # as the service does
        )

    monkeypatch.setattr(WhatsAppClosedState, "get_state", get_state)
    monkeypatch.setattr(state_module, "load", load)
    monkeypatch.setattr(state_module, "save", save)
    monkeypatch.setattr(state_module, "preview", lambda _t, _c, text, _o: f"leído: {text}")
    monkeypatch.setattr(state_module, "_PREVIEW_PAUSE_S", 0)
    return box


async def _enter(state: WhatsAppClosedState) -> list[Any]:
    return [e async for e in WhatsAppClosedState.ensure_loaded.fn(state)]


async def _loaded(box: _Box) -> WhatsAppClosedState:
    state = WhatsAppClosedState()
    await _enter(state)
    return state


async def _save(state: WhatsAppClosedState) -> list[Any]:
    return [e async for e in WhatsAppClosedState.save_notice.fn(state)]


async def test_it_opens_off_and_clean(box: _Box) -> None:
    state = await _loaded(box)
    assert box.loads == [(TENANT, UUID(CONN))]
    assert not state.enabled and not state.dirty and state.loaded_for == CONN


async def test_no_session_or_a_number_that_is_not_listed_reads_nothing(box: _Box) -> None:
    box.tenant = ""
    assert (await _loaded(box)).load_error == vm.NO_SESSION
    box.tenant, box.numbers = str(TENANT), [CONN_2]
    state = await _loaded(box)
    assert state.load_error == vm.LOAD_FAILED and box.loads == []
    assert await _save(state) == [] and box.saves == []


async def test_an_answer_for_a_number_no_longer_on_screen_is_dropped(box: _Box) -> None:
    box.on_load = lambda: setattr(box, "selected", CONN_2)
    state = await _loaded(box)
    assert state.loaded_for == "" and state.text == "" and not state.loading


async def test_a_failed_read_offers_a_retry(box: _Box) -> None:
    box.error = RuntimeError("db")
    state = await _loaded(box)
    assert state.load_error == vm.LOAD_FAILED and state.loaded_for == ""


async def test_without_hours_it_cannot_be_turned_on_but_can_be_turned_off(box: _Box) -> None:
    box.view = vm.ClosedView(text=vm.suggested(True), blocker=vm.BLOCK_HOURS, blocker_text="x")
    state = await _loaded(box)
    state.set_enabled(True)
    assert not state.enabled and state.switch_locked and not state.not_sent
    assert state.orders_idle
    # The hours were removed while it was on: it says nobody gets it.
    box.view = vm.ClosedView(
        enabled=True, text=OWN, blocker=vm.BLOCK_HOURS, blocker_text=NoticeNeedsHours().message
    )
    state = await _loaded(box)
    assert state.not_sent and not state.switch_locked
    state.set_enabled(False)
    assert not state.enabled and state.dirty


async def test_saving_sends_the_whole_draft_once(box: _Box) -> None:
    state = await _loaded(box)
    assert state.orders_idle  # off: «No» would not stop any order, and it says so
    state.set_enabled(True)
    assert not state.orders_idle
    state.set_takes_orders(False)
    assert state.text == vm.suggested(False) and state.dirty
    state.set_text(OWN)
    events = await _save(state)
    assert box.saves == [
        {
            "tenant": TENANT,
            "connection": UUID(CONN),
            "enabled": True,
            "text": OWN,
            "takes_orders": False,
        }
    ]
    assert vm.SAVED_ON in str(events) and not state.dirty and not state.saving
    state.set_takes_orders(True)
    assert state.text == OWN  # never replaced


async def test_an_invalid_text_is_not_sent_to_the_service(box: _Box) -> None:
    state = await _loaded(box)
    state.set_text("Hola {nombre}")
    assert state.text_error
    assert await _save(state) == [] and box.saves == [] and state.save_error == state.text_error


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (NoticeNeedsHours(), NoticeNeedsHours().message),
        (PermissionError("x"), vm.NO_SESSION),
        (RuntimeError("secret detail"), vm.SAVE_FAILED),
    ],
)
async def test_a_failed_save_keeps_the_draft(box: _Box, error: Exception, words: str) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    box.error = error
    assert await _save(state) == []
    assert state.save_error == words and state.text == OWN and state.dirty and not state.saving


async def test_hours_removed_meanwhile_show_the_way_out(box: _Box) -> None:
    state = await _loaded(box)
    state.set_enabled(True)
    box.error = NoticeNeedsHours()
    await _save(state)
    assert state.blocker == vm.BLOCK_HOURS and state.blocker_text and state.hours == ""
    assert not state.not_sent and state.enabled  # nothing was saved; the draft stays


async def test_the_preview_is_the_services_for_the_draft(box: _Box) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    await WhatsAppClosedState.refresh_preview.fn(state)
    assert state.preview == f"leído: {OWN}" and state.preview_error == ""


async def test_leaving_with_changes_asks_first(box: _Box) -> None:
    state = await _loaded(box)
    assert "/catalog" in str(state.leave_to("/catalog"))  # nothing to lose
    assert state.leave_to("https://evil.co") is None and not state.leave_open
    state.set_text(OWN)
    assert state.choose_number(CONN_2) is None and state.leave_open
    state.set_leave_open(False)  # «Seguir editando»
    assert state.text == OWN and state._leave_target == ""
    assert state.leave_to("/catalog") is None and state.leave_open
    events = await _save(state)  # «Guardar y salir»
    assert len(box.saves) == 1 and "/catalog" in str(events[-1]) and not state.leave_open
    state.set_text("otro {apertura}")
    state.choose_number(CONN_2)
    assert "select_connection" in str(state.discard_and_leave())  # «Salir sin guardar»
    assert state.discard_and_leave() == []  # a second tap
    assert state.text == OWN and not state.dirty


async def test_coming_back_keeps_what_was_not_saved(box: _Box) -> None:
    """U1: the phone's «atrás» leaves without asking; the text waits in the same session."""
    state = await _loaded(box)
    state.set_enabled(True)
    state.set_text(OWN)
    box.view = vm.ClosedView(
        text=vm.suggested(True), hours="Lunes", opening="el lunes", preview="x", has_menu=True
    )
    events = await _enter(state)
    assert state.enabled and state.text == OWN and state.dirty
    assert (state.hours, state.opening, state.has_menu) == ("Lunes", "el lunes", True)
    assert "refresh_preview" in str(events)  # the preview is of the draft, not of what is saved
    state.leave_to("/catalog")
    state.discard_and_leave()  # «Salir sin guardar» leaves nothing behind
    assert await _enter(state) == [] and state.text == vm.suggested(True) and not state.dirty


async def test_a_failed_read_on_the_way_back_keeps_the_draft(box: _Box) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    box.error = RuntimeError("db")
    await _enter(state)
    assert state.load_error == vm.LOAD_FAILED
    box.error = None
    await _enter(state)  # «Reintentar»
    assert state.text == OWN and state.dirty and state.load_error == ""


async def test_each_number_keeps_its_own_draft(box: _Box) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    box.selected = CONN_2  # «atrás» between two numbers never asks
    await _enter(state)
    assert state.loaded_for == CONN_2 and state.text == vm.suggested(True) and not state.dirty
    box.selected = CONN
    await _enter(state)
    assert state.text == OWN and state.dirty
    await _save(state)
    box.view = vm.ClosedView(text=OWN)
    assert await _enter(state) == [] and not state.dirty


async def test_the_draft_of_another_business_is_never_shown(box: _Box) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    box.tenant = str(OTHER)
    await _enter(state)
    assert state.text == vm.suggested(True) and not state.dirty


async def test_a_change_made_elsewhere_is_told_on_return(box: _Box) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    await _enter(state)
    assert state.dirty and not state.changed_elsewhere  # the owner's own draft, nothing else
    box.view = vm.ClosedView(text="Otra persona {apertura}")
    for _ in range(2):  # still told if the owner leaves and comes back again
        await _enter(state)
        assert state.text == OWN and state.changed_elsewhere
    assert "refresh_preview" in str(state.show_saved())  # «Ver lo guardado»
    assert state.text == "Otra persona {apertura}"
    assert not state.dirty and not state.changed_elsewhere
    state.set_text(OWN)
    assert not state.changed_elsewhere
    box.view = vm.ClosedView(text="Una más {apertura}")
    await _enter(state)
    assert state.changed_elsewhere
    await _save(state)
    assert not state.changed_elsewhere and not state.dirty
    state.set_text("Otro {apertura}")
    box.view = vm.ClosedView(text="Otro {apertura}")
    assert await _enter(state) == [] and not state.dirty  # someone saved the same


async def _leave_while_saving(
    box: _Box, state: WhatsAppClosedState, monkeypatch: pytest.MonkeyPatch, leave: Any
) -> None:
    """The owner leaves before the running save ends."""
    real_save, left = state_module.save, []

    async def to_thread(fn: Any, *args: Any, **kwargs: Any) -> Any:
        if fn is real_save and not left:
            left.append(True)
            await leave()
        return fn(*args, **kwargs)

    monkeypatch.setattr(state_module.asyncio, "to_thread", to_thread)
    assert await _save(state) == []


async def test_leaving_without_saving_during_a_save_keeps_nothing(
    box: _Box, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = await _loaded(box)
    state.set_text(OWN)

    async def leave() -> None:
        state.leave_to("/catalog")
        assert "/catalog" in str(state.discard_and_leave())

    await _leave_while_saving(box, state, monkeypatch, leave)
    assert not state.dirty and not state.saving and state.loaded_for == ""
    box.view = vm.ClosedView(text=OWN)
    assert await _enter(state) == [] and state.text == OWN and not state.dirty


@pytest.mark.parametrize("typed", ["", "Más {apertura}"])
async def test_a_save_that_ends_on_another_number_leaves_no_false_draft(
    box: _Box, monkeypatch: pytest.MonkeyPatch, typed: str
) -> None:
    state = await _loaded(box)
    state.set_text(f" {OWN} ")

    async def leave() -> None:
        if typed:
            state.set_text(typed)
        box.selected = CONN_2
        await _enter(state)

    await _leave_while_saving(box, state, monkeypatch, leave)
    assert state.loaded_for == CONN_2 and state.text == vm.suggested(True) and not state.dirty
    assert len(state._drafts) == (1 if typed else 0)
    box.selected, box.view = CONN, vm.ClosedView(text=OWN)
    await _enter(state)
    assert state.text == (typed or OWN) and state.dirty is bool(typed)
    assert not state.changed_elsewhere  # it was the owner's own save


async def _save_while_saving(
    box: _Box, state: WhatsAppClosedState, monkeypatch: pytest.MonkeyPatch, typed: str = ""
) -> list[Any]:
    """«Guardar», and «Guardar y salir» to the catalog before it ends."""
    running = _save(state)
    real_save = state_module.save

    async def to_thread(fn: Any, *args: Any, **kwargs: Any) -> Any:
        if fn is real_save and len(asked) == 0:
            asked.append(True)
            if typed:
                state.set_text(typed)
            state.leave_to("/catalog")
            assert await _save(state) == []
            state.set_leave_open(False)  # the dialog closes itself after its button
        return fn(*args, **kwargs)

    asked: list[bool] = []
    monkeypatch.setattr(state_module.asyncio, "to_thread", to_thread)
    return await running


async def test_save_and_leave_during_a_save_leaves_when_it_ends(
    box: _Box, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    events = await _save_while_saving(box, state, monkeypatch)
    assert len(box.saves) == 1 and "/catalog" in str(events[-1])


async def test_what_was_typed_during_the_save_is_saved_before_leaving(
    box: _Box, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    events = await _save_while_saving(box, state, monkeypatch, typed="Otro {apertura}")
    assert "save_notice" in str(events[-1]) and "/catalog" not in str(events)
    events = await _save(state)
    assert [s["text"] for s in box.saves] == [OWN, "Otro {apertura}"]
    assert "/catalog" in str(events[-1]) and not state.dirty


async def test_save_and_leave_stays_when_the_running_save_fails(
    box: _Box, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    box.error = RuntimeError("db")
    assert await _save_while_saving(box, state, monkeypatch) == []
    assert state.save_error == vm.SAVE_FAILED and state.text == OWN
    box.error = None
    assert "/catalog" not in str(await _save(state))  # a later «Guardar» does not leave


async def test_the_suggested_text_comes_back_with_the_cursor_in_the_box(box: _Box) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    events = str(state.restore_text())
    assert state.text == vm.suggested(True)
    assert "refresh_preview" in events and state_module.MESSAGE_ID in events


async def test_a_text_without_the_opening_says_how_to_add_it(box: _Box) -> None:
    state = await _loaded(box)
    assert state.has_opening and vm.OPENING in state.help_text and "mañana" in state.help_text
    state.set_text("Ya cerramos.")
    assert not state.has_opening and state.help_text == vm.NO_OPENING_HELP
    assert vm.INSERT_OPENING in vm.NO_OPENING_HELP


async def test_a_refused_save_does_not_leave(box: _Box) -> None:
    state = await _loaded(box)
    state.set_text(OWN)
    state.leave_to("/catalog")
    box.error = RuntimeError("db")
    assert await _save(state) == [] and state.save_error == vm.SAVE_FAILED
