"""m-25026457: «Cerrar» / «Reabrir» an Instagram Direct chat, offline.

Same harness as `test_conversations_templates_state.py`: the real gateway over the
backend's memory repositories, tenant/user stubbed on the class.

Pins:
1. «Cerrar» writes `closed`, keeps the chat on screen with «Reabrir», and moves its row
   out of «Abiertas»/«Pendientes» into «Cerradas» (counts follow); «Reabrir» undoes it.
2. A newer message from the person reopens it: the next refresh lists it pending again.
3. Another account's or business's thread is `ThreadNotFound` — nothing written, the
   neutral «ya no está disponible» banner; a database error says «inténtalo de nuevo».
4. The header draws ONE status button whose label flips (focus stays on it).
5. A close over a stale screen (the person wrote since) is refused: the fresh state goes
   on screen with «… te acaba de escribir…», and a second «Cerrar» then works.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_api.conversations.service import ThreadNotFound
from sqlalchemy.exc import OperationalError

from . import conversations_state as state_module
from .conversations_state import _ACTION_FAILED, _THREAD_GONE, ConversationsState
from .conversations_vm import (
    EMPTY_THREAD,
    ThreadExtra,
    ThreadRowVM,
    changed_since_seen_notice,
    seen_inbound_at,
)
from .pending_state import PendingState
from .test_conversations_provider import (
    CONNECTION,
    NOW,
    OTHER_CONNECTION,
    TENANT,
    World,
    _account,
)
from .test_conversations_templates_state import _drain, _install


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    return _install(monkeypatch, World())


async def _listed_state(world: World) -> tuple[ConversationsState, UUID]:
    """One pending chat, listed through the real read, and open on screen."""
    thread = world.inbound()
    state = ConversationsState()
    state.accounts = [_account(CONNECTION), _account(OTHER_CONNECTION, label="@otra")]
    state.selected_connection_id = str(CONNECTION)
    await state._read_list(silent=False)
    state.open_thread_id = str(thread)
    return state, thread


def _pending(rows: list[ThreadRowVM]) -> list[str]:
    """Open chats still waiting (m-25017859: the chips left; the single list counts by
    `inbox.awaiting`, tested in `test_inbox_list.py`)."""
    return [r.thread_id for r in rows if not r.is_closed and r.attention == "pending"]


def _closed(rows: list[ThreadRowVM]) -> list[str]:
    return [r.thread_id for r in rows if r.is_closed]


def _status(world: World, thread: UUID) -> str:
    record = world.repo.get_thread(tenant_id=TENANT, thread_id=thread)
    assert record is not None
    return record.status


async def _act(state: ConversationsState, action: str) -> list[Any]:
    """The header's tap: the action plus what the screen shows for the open chat."""
    row = state.open_thread
    thread_id = row.thread_id or state.open_thread_id
    return await _drain(
        ConversationsState.change_chat_status.fn(state, action, thread_id, row.last_inbound_iso)
    )


async def test_closing_moves_the_chat_to_cerrados_and_keeps_it_on_screen(world: World) -> None:
    state, thread = await _listed_state(world)
    assert len(_pending(state.rows)) == 1
    events = await _act(state, "close")
    assert _status(world, thread) == "closed"
    assert state.chat_status_busy == "" and state.banner == ""
    assert state.open_thread.is_closed  # the header now offers «Reabrir»
    assert PendingState.refresh_now in events and ConversationsState.refresh in events
    # The 15 s heartbeat (or the refresh it yields) reads it back closed.
    await state._read_list(silent=True)
    assert state.open_thread_id == str(thread)  # still open on screen
    assert _pending(state.rows) == [] and _closed(state.rows) == [str(thread)]
    assert all(r.is_closed for r in state.rows)


async def test_reopening_brings_it_back(world: World) -> None:
    state, thread = await _listed_state(world)
    await _act(state, "close")
    await _act(state, "reopen")
    assert _status(world, thread) == "open"
    await state._read_list(silent=True)
    assert not state.open_thread.is_closed
    assert len(_closed(state.rows)) == 0
    assert _pending(state.rows) == [str(thread)]


async def test_closing_twice_is_harmless(world: World) -> None:
    state, thread = await _listed_state(world)
    await _act(state, "close")
    await _act(state, "close")
    assert _status(world, thread) == "closed" and state.banner == ""


async def test_a_new_message_reopens_it_and_the_refresh_lists_it_pending(world: World) -> None:
    state, thread = await _listed_state(world)
    await _act(state, "close")
    await state._read_list(silent=True)
    assert len(_pending(state.rows)) == 0
    again = world.inbound(at=NOW - timedelta(minutes=5))  # same person, newer message
    assert again == thread
    fresh = await state._read_list(silent=True)
    assert _status(world, thread) == "open"
    assert _pending(state.rows) == [str(thread)]
    assert len(_closed(state.rows)) == 0
    assert [r.thread_id for r in fresh] == [str(thread)]  # announced and pulsing


async def test_another_accounts_chat_is_refused_and_nothing_is_written(world: World) -> None:
    other = world.inbound(connection_id=OTHER_CONNECTION, counterpart="igsid-bob")
    state = ConversationsState()
    state.accounts = [_account(CONNECTION)]
    state.selected_connection_id = str(CONNECTION)
    state.rows = [dataclasses.replace(EMPTY_THREAD, thread_id=str(other))]
    state.open_thread_id = str(other)
    events = await _act(state, "close")
    assert _status(world, other) == "open"
    assert (state.banner, state.banner_tone) == (_THREAD_GONE, "warn")
    assert state.chat_status_busy == "" and ConversationsState.refresh in events


async def test_an_unknown_chat_is_refused(world: World) -> None:
    state, _thread = await _listed_state(world)
    state.open_thread_id = str(uuid4())
    await _act(state, "close")
    assert (state.banner, state.banner_tone) == (_THREAD_GONE, "warn")


async def test_another_business_cannot_close_it_through_the_gateway(world: World) -> None:
    thread = world.inbound()
    with pytest.raises(ThreadNotFound):
        world.gateway.close(uuid4(), CONNECTION, thread, None)
    with pytest.raises(ThreadNotFound):
        world.gateway.reopen(TENANT, OTHER_CONNECTION, thread)
    assert _status(world, thread) == "open"


async def test_a_database_error_asks_to_try_again(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    state, thread = await _listed_state(world)

    class _Broken:
        def close(self, *args: Any) -> None:
            raise OperationalError("UPDATE", {}, Exception("down"))

    monkeypatch.setattr(state_module, "gateway", lambda: _Broken())
    events = await _act(state, "close")
    assert (state.banner, state.banner_tone) == (_ACTION_FAILED, "error")
    assert state.chat_status_busy == "" and events == []
    assert not state.open_thread.is_closed and _status(world, thread) == "open"


async def test_an_unknown_action_or_no_open_chat_does_nothing(world: World) -> None:
    state, thread = await _listed_state(world)
    assert await _act(state, "delete") == []
    state.open_thread_id = ""
    assert await _act(state, "close") == []
    assert _status(world, thread) == "open"


def test_the_header_draws_one_status_button_for_both_states() -> None:
    from .conversations_page import _conversation_header

    rendered = str(_conversation_header().render())

    def present(text: str) -> bool:
        escaped = json.dumps(text)[1:-1].replace("\\", "\\\\")
        return text in rendered or escaped in rendered

    for text in ("Cerrar", "Reabrir", "Cerrado", "change_chat_status", "q-conv-status"):
        assert present(text), text
    # Exactly one status button: the label flips, the element (and its focus) stays.
    assert rendered.count("q-conv-status") == 1
    assert present("rotate-ccw") or present("RotateCcw")
    assert present("archive") or present("Archive")
    # The tap carries what the row on screen shows, not a later read.
    binding = rendered[rendered.index("change_chat_status") :][:600]
    assert "last_inbound_iso" in binding and "thread_id" in binding


NOTICE = "@alice te acaba de escribir. Lee su mensaje antes de cerrar."


async def test_a_close_over_a_stale_screen_is_refused_and_shows_the_new_message(
    world: World,
) -> None:
    world.store.extras = {}
    state, thread = await _listed_state(world)
    state.rows = [dataclasses.replace(r, title="@alice") for r in state.rows]
    seen = state.open_thread.last_inbound_iso
    world.inbound(at=NOW - timedelta(minutes=2))  # the person writes; no refresh yet
    # The store's preview follows the new message, as the real one does.
    world.store.extras[str(thread)] = ThreadExtra(preview="¿Tienen domicilio?")
    events = await _act(state, "close")
    assert _status(world, thread) == "open"  # nothing written
    assert (state.banner, state.banner_tone) == (NOTICE, "warn")
    row = state.open_thread
    assert not row.is_closed and row.attention == "pending" and row.last_inbound_iso != seen
    assert row.title == "@alice" and state.open_thread_id == str(thread)
    assert row.preview == "¿Tienen domicilio?"  # the new message is on the row already
    assert len(_pending(state.rows)) == 1
    assert ConversationsState.refresh in events and state.chat_status_busy == ""
    # The refresh that follows does not announce it again: the notice already did.
    assert await state._read_list(silent=True) == []
    # With the fresh view on screen, a second tap closes it.
    await _act(state, "close")
    assert _status(world, thread) == "closed" and state.open_thread.is_closed


async def test_the_close_sends_what_the_screen_showed_not_a_fresh_read(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    state, _thread = await _listed_state(world)
    shown = state.open_thread.last_inbound_iso
    world.inbound(at=NOW - timedelta(minutes=2))  # the backend moved on
    sent: list[Any] = []

    class _Spy:
        def close(self, tenant: UUID, connection: UUID, thread: UUID, seen: Any) -> None:
            sent.append(seen)

    monkeypatch.setattr(state_module, "gateway", lambda: _Spy())
    await _act(state, "close")
    assert sent == [datetime.fromisoformat(shown)]


def test_the_notice_names_the_person_or_a_neutral_stand_in() -> None:
    assert (
        changed_since_seen_notice("Ana")
        == "Ana te acaba de escribir. Lee su mensaje antes de cerrar."
    )
    assert changed_since_seen_notice("").startswith("Cliente de Instagram te acaba")
    assert seen_inbound_at("") is None


async def test_a_second_tap_while_busy_is_ignored(world: World) -> None:
    state, thread = await _listed_state(world)
    state.chat_status_busy = "close"
    assert await _act(state, "close") == []
    assert _status(world, thread) == "open" and state.chat_status_busy == "close"


async def test_a_tap_on_a_header_no_longer_open_or_a_forged_instant_is_ignored(
    world: World,
) -> None:
    state, thread = await _listed_state(world)
    fn = ConversationsState.change_chat_status.fn
    assert await _drain(fn(state, "close", str(uuid4()), "")) == []
    assert state.banner == ""
    # A malformed instant closes nothing, but says so: never a dead button.
    assert await _drain(fn(state, "close", str(thread), "not-a-date")) == []
    assert _status(world, thread) == "open" and state.chat_status_busy == ""
    assert (state.banner, state.banner_tone) == (_ACTION_FAILED, "error")


async def test_an_unexpected_error_never_leaves_the_button_spinning(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    state, _thread = await _listed_state(world)

    class _Boom:
        def close(self, *args: Any) -> None:
            raise RuntimeError("bug")

    monkeypatch.setattr(state_module, "gateway", lambda: _Boom())
    # m-25027374 (C1): worded, never raised, and the button is free again.
    await _act(state, "close")
    assert state.chat_status_busy == ""
    assert state.banner == state_module._ACTION_FAILED
    state.chat_status_busy = "reopen"
    state._reset_conversation()
    assert state.chat_status_busy == ""


async def test_reabrir_on_a_pending_chat_announces_nothing(world: World) -> None:
    """A status flip is not a new message: no «Nuevo mensaje de …», even when the read
    that follows still holds the row as closed (a stale heartbeat, another tab)."""
    state, thread = await _listed_state(world)
    await _act(state, "close")
    await state._read_list(silent=True)
    assert state.open_thread.is_closed and state.open_thread.attention == "pending"
    world.gateway.reopen(TENANT, CONNECTION, thread)  # e.g. from another tab
    assert await state._read_list(silent=True) == []
    assert not state.open_thread.is_closed


async def test_a_refresh_asked_during_another_runs_again_after_it(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    state, _thread = await _listed_state(world)
    state._refreshing = True
    assert await _drain(ConversationsState.refresh.fn(state)) == []
    assert state._refresh_again is True  # queued, not dropped
    state._refreshing = False
    reads: list[bool] = []
    real = ConversationsState._read_list

    async def read_list(self: ConversationsState, *, silent: bool) -> list[Any]:
        reads.append(silent)
        if len(reads) == 1:
            # Another refresh (the one an action yields) arrives while this one reads.
            assert await _drain(ConversationsState.refresh.fn(self)) == []
        return await real(self, silent=silent)

    monkeypatch.setattr(ConversationsState, "_read_list", read_list)
    await _drain(ConversationsState.refresh.fn(state))
    assert reads == [True, True]  # the late request ran, after the in-flight read
    assert state._refresh_again is False and state._refreshing is False
    # Released under the same lock as the last check: the next request runs at once.
    await _drain(ConversationsState.refresh.fn(state))
    assert len(reads) == 3


async def test_a_microsecond_instant_reaches_the_backend_unchanged(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    """row → `last_inbound_iso` → the tap → state → provider: the compare-and-set
    refuses if 1 µs is lost, so the round trip must be exact."""
    instant = (NOW - timedelta(hours=1)).replace(microsecond=431987)
    thread = world.inbound(at=instant)
    state = ConversationsState()
    state.accounts = [_account(CONNECTION)]
    state.selected_connection_id = str(CONNECTION)
    await state._read_list(silent=False)
    state.open_thread_id = str(thread)
    assert seen_inbound_at(state.open_thread.last_inbound_iso) == instant
    sent: list[Any] = []
    real_close = world.gateway.close

    def close(tenant: UUID, connection: UUID, thread_id: UUID, seen: Any) -> Any:
        sent.append(seen)
        return real_close(tenant, connection, thread_id, seen)

    monkeypatch.setattr(world.gateway, "close", close)
    await _act(state, "close")
    assert sent == [instant] and sent[0].microsecond == 431987
    assert _status(world, thread) == "closed"  # the backend accepted the same instant


def test_the_close_refreshes_the_single_list_too() -> None:
    """m-25017859: after «Cerrar» / «Reabrir» the single list and its chips re-read."""
    from .inbox_list_state import InboxListState

    assert state_module._inbox_list_refresh() is InboxListState.refresh


# --- leaving «Por responder» with the chat open hides it (m-25408095) -----------------------


def _at(state: Any, query: str) -> None:
    from reflex.istate.data import ReflexURL, RouterData

    state.router = RouterData(url=ReflexURL(f"http://localhost/responder?{query}"))


def _page(monkeypatch: pytest.MonkeyPatch, conv: ConversationsState) -> None:
    """The states `/responder` reaches from `ResponderState`."""
    from .followups_state import FollowupsState
    from .inbox_list_state import InboxListState
    from .responder_state import ResponderState
    from .whatsapp_chats_state import WhatsAppChatsState

    states = {
        ConversationsState: conv,
        WhatsAppChatsState: WhatsAppChatsState(),
        InboxListState: InboxListState(),
        FollowupsState: FollowupsState(),
    }

    async def get_state(self: Any, cls: Any) -> Any:
        return states[cls]

    monkeypatch.setattr(ResponderState, "get_state", get_state)


async def _leave() -> None:
    from .responder_state import ResponderState

    await ResponderState.leave_page_flows.fn(ResponderState())  # type: ignore[attr-defined]


async def _enter(conv: ConversationsState, query: str) -> None:
    """`/responder` on_load's first response, at this address."""
    from .responder_state import ResponderState

    page = ResponderState()
    _at(page, query)
    _at(conv, query)
    await ResponderState.enter_page.fn(page)  # type: ignore[attr-defined]


async def _left_with_a_chat(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> tuple[ConversationsState, str]:
    """The chat open with a half-written reply, then the page's `on_unmount`."""
    state, thread = await _listed_state(world)
    state.draft_text = "Hola, a medio escribir"
    assert state.has_open_thread
    _page(monkeypatch, state)
    await _leave()
    assert not state.has_open_thread
    return state, str(thread)


async def test_leaving_with_a_chat_open_takes_it_off_the_screen_and_keeps_it(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, thread = await _left_with_a_chat(world, monkeypatch)
    assert state.open_thread_id == thread and state.draft_text == "Hola, a medio escribir"


async def test_coming_back_to_the_same_chat_shows_it_with_its_reply(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, thread = await _left_with_a_chat(world, monkeypatch)
    _at(state, f"tab=mensajes&cuenta={CONNECTION}&chat={thread}")
    ConversationsState.restore_address.fn(state)  # type: ignore[attr-defined]
    assert not state.has_open_thread  # a late restore of the visit left behind
    await _enter(state, f"tab=mensajes&cuenta={CONNECTION}&chat={thread}")
    assert state.has_open_thread and state.draft_text == "Hola, a medio escribir"


async def test_coming_back_to_the_list_closes_the_hidden_chat(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, _ = await _left_with_a_chat(world, monkeypatch)
    await _enter(state, "tab=mensajes")
    assert not state.has_open_thread  # still hidden while the entry reads
    ConversationsState.restore_address.fn(state)  # type: ignore[attr-defined]
    assert state.open_thread_id == "" and state.draft_text == ""


async def test_tapping_another_chat_over_a_hidden_one_pushes_its_address(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = world.inbound(counterpart="igsid-bob")
    state, _ = await _left_with_a_chat(world, monkeypatch)
    await state._read_list(silent=True)
    _at(state, "tab=mensajes")
    events = str(ConversationsState.open_conversation.fn(state, str(other)))  # type: ignore[attr-defined]
    assert "pushState" in events and "replaceState" not in events
    assert state.has_open_thread and state.draft_text == ""


async def test_tapping_the_hidden_chat_shows_it_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, thread = await _left_with_a_chat(world, monkeypatch)
    _at(state, "tab=mensajes")
    events = str(ConversationsState.open_conversation.fn(state, thread))  # type: ignore[attr-defined]
    assert "pushState" in events
    assert state.has_open_thread and state.draft_text == "Hola, a medio escribir"


async def test_a_hidden_chat_tapped_in_the_list_comes_back_with_its_reply(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from .chat_row_vm import CHANNEL_INSTAGRAM, ChatRowVM
    from .inbox_list_state import InboxListState
    from .whatsapp_chats_state import WhatsAppChatsState

    state, thread = await _left_with_a_chat(world, monkeypatch)
    wa, inbox = WhatsAppChatsState(), InboxListState()
    blank: dict[str, Any] = {f.name: "" for f in dataclasses.fields(ChatRowVM)}
    blank.update(thread_id=thread, connection_id=str(CONNECTION), channel=CHANNEL_INSTAGRAM)
    inbox.rows = [ChatRowVM(**blank)]

    async def get_state(self: Any, cls: Any) -> Any:
        return {ConversationsState: state, WhatsAppChatsState: wa}[cls]

    monkeypatch.setattr(InboxListState, "get_state", get_state)
    _at(state, "tab=mensajes")
    events = str(await InboxListState.open_row.fn(inbox, thread, 1, [0, 0]))  # type: ignore[attr-defined]
    assert "pushState" in events and "replaceState" not in events
    assert state.has_open_thread and state.draft_text == "Hola, a medio escribir"


# --- the entry's late restore, and the pages that never unmount (m-25408095) ----------------


@pytest.mark.parametrize("same", [True, False])
async def test_a_chat_tapped_before_the_entry_finishes_survives_its_restore(
    world: World, monkeypatch: pytest.MonkeyPatch, same: bool
) -> None:
    """`restore_address` comes after the reads, carrying the ENTRY's address (the list)."""
    other = world.inbound(counterpart="igsid-bob")
    state, thread = await _left_with_a_chat(world, monkeypatch)
    await state._read_list(silent=True)
    await _enter(state, "tab=mensajes")
    tapped = thread if same else str(other)
    ConversationsState.open_conversation.fn(state, tapped)  # type: ignore[attr-defined]
    state.draft_text = state.draft_text or "Ya te respondo"
    draft = state.draft_text
    ConversationsState.restore_address.fn(state)  # type: ignore[attr-defined]
    assert state.open_thread_id == tapped and state.has_open_thread
    assert state.draft_text == draft


async def test_a_tap_still_being_read_survives_the_entrys_restore(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, _ = await _left_with_a_chat(world, monkeypatch)
    await _enter(state, "tab=mensajes")
    asked = str(uuid4())
    ConversationsState.open_from_inbox.fn(state, str(CONNECTION), asked)  # type: ignore[attr-defined]
    ConversationsState.restore_address.fn(state)  # type: ignore[attr-defined]
    assert state._pending_open == asked and state.draft_text == "Hola, a medio escribir"


async def test_back_during_the_reads_wins_over_the_older_entry(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second entry finds the accounts loading: the first one's restore must still
    apply the newest address, not the one it carries."""
    state, thread = await _listed_state(world)
    _page(monkeypatch, state)
    chat = f"tab=mensajes&cuenta={CONNECTION}&chat={thread}"
    await _enter(state, chat)
    await _enter(state, "tab=mensajes")
    _at(state, chat)  # what the late event carries
    ConversationsState.restore_address.fn(state)  # type: ignore[attr-defined]
    assert state.open_thread_id == ""


async def test_back_to_another_accounts_chat_during_the_reads_reads_that_account(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, _ = await _listed_state(world)
    _page(monkeypatch, state)
    await _enter(state, f"tab=mensajes&cuenta={OTHER_CONNECTION}&chat={uuid4()}")
    spec = ConversationsState.restore_address.fn(state)  # type: ignore[attr-defined]
    assert spec is ConversationsState.load_accounts


async def test_leaving_drops_the_tap_still_being_read(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, _ = await _listed_state(world)
    _page(monkeypatch, state)
    ConversationsState.open_from_inbox.fn(state, str(CONNECTION), str(uuid4()), True)  # type: ignore[attr-defined]
    await _leave()
    assert ConversationsState.open_pending.fn(state) is None  # type: ignore[attr-defined]
    assert await _drain(ConversationsState.open_by_id.fn(state)) == []  # type: ignore[attr-defined]
    assert not state._replace_url


@pytest.mark.parametrize("query", ["tab=mensajes", "tab=comentarios", "tab=compradores"])
async def test_the_entry_hides_a_chat_its_address_does_not_ask_for(
    world: World, monkeypatch: pytest.MonkeyPatch, query: str
) -> None:
    """The page does not unmount on a tab change or the menu's «Por responder»."""
    state, thread = await _listed_state(world)
    state.draft_text = "Hola, a medio escribir"
    _page(monkeypatch, state)
    await _enter(state, query)
    assert not state.has_open_thread and state.open_thread_id == str(thread)
    await _enter(state, f"tab=mensajes&cuenta={CONNECTION}&chat={thread}")
    assert state.has_open_thread and state.draft_text == "Hola, a medio escribir"


@pytest.mark.parametrize("new_entry", ["tab=comentarios", "tab=mensajes"])
async def test_a_new_entry_drops_the_tap_still_being_read(
    world: World, monkeypatch: pytest.MonkeyPatch, new_entry: str
) -> None:
    """It would open (and push its address) over another tab."""
    state, _ = await _listed_state(world)
    _page(monkeypatch, state)
    ConversationsState.open_from_inbox.fn(state, str(CONNECTION), str(uuid4()), True)  # type: ignore[attr-defined]
    await _enter(state, new_entry)
    assert ConversationsState.open_pending.fn(state) is None  # type: ignore[attr-defined]
    assert await _drain(ConversationsState.open_by_id.fn(state)) == []  # type: ignore[attr-defined]
    assert not state._replace_url


# --- a tap before the accounts are read (m-25408095) ----------------------------------------


def _reads_accounts(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    accounts = [_account(CONNECTION), _account(OTHER_CONNECTION, label="@otra")]
    monkeypatch.setattr(world.gateway, "accounts", lambda tenant_id: accounts)
    monkeypatch.setattr(world.gateway, "timezone", lambda tenant_id: "America/Bogota")


async def _finish_entry(state: ConversationsState) -> None:
    """The entry's real `load_accounts`, and the event it chains to open a tapped chat."""
    events = await _drain(ConversationsState.load_accounts.fn(state))  # type: ignore[attr-defined]
    if ConversationsState.open_pending in events:
        ConversationsState.open_pending.fn(state)  # type: ignore[attr-defined]


async def test_a_tap_before_the_accounts_are_read_opens_its_chat(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    thread = str(world.inbound(connection_id=OTHER_CONNECTION, counterpart="igsid-bob"))
    _reads_accounts(world, monkeypatch)
    state = ConversationsState()
    _page(monkeypatch, state)
    await _enter(state, "tab=mensajes")
    ConversationsState.open_from_inbox.fn(state, str(OTHER_CONNECTION), thread)  # type: ignore[attr-defined]
    await _finish_entry(state)
    assert state.selected_connection_id == str(OTHER_CONNECTION)
    assert state.open_thread_id == thread and state.has_open_thread


async def test_a_tap_before_the_accounts_are_read_stays_marked_until_it_opens(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`opening_thread_id` keeps the tapped row marked (`inbox_tap`)."""
    thread = str(world.inbound(connection_id=OTHER_CONNECTION, counterpart="igsid-bob"))
    _reads_accounts(world, monkeypatch)
    state = ConversationsState()
    ConversationsState.open_from_inbox.fn(state, str(OTHER_CONNECTION), thread)  # type: ignore[attr-defined]
    assert state.opening_thread_id == thread
    events = await _drain(ConversationsState.load_accounts.fn(state))  # type: ignore[attr-defined]
    assert ConversationsState.open_pending in events
    assert state.opening_thread_id == thread and state.open_thread_id == ""
    ConversationsState.open_pending.fn(state)  # type: ignore[attr-defined]
    assert state.open_thread_id == thread and state.opening_thread_id == ""


async def test_a_tap_before_the_accounts_are_read_never_trusts_the_wire(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reads_accounts(world, monkeypatch)
    state = ConversationsState()
    ConversationsState.open_from_inbox.fn(state, str(uuid4()), str(uuid4()), True)  # type: ignore[attr-defined]
    await _finish_entry(state)
    assert state.open_thread_id == "" and state._pending_open == ""
    assert not state._replace_url and state.selected_connection_id == str(CONNECTION)


@pytest.mark.parametrize("dropped_by", ["failed_read", "leaving", "entry", "whatsapp_tap"])
async def test_a_tap_before_the_accounts_are_read_can_be_dropped(
    world: World, monkeypatch: pytest.MonkeyPatch, dropped_by: str
) -> None:
    thread = str(world.inbound())
    _reads_accounts(world, monkeypatch)
    state = ConversationsState()
    _page(monkeypatch, state)
    ConversationsState.open_from_inbox.fn(state, str(CONNECTION), thread)  # type: ignore[attr-defined]
    if dropped_by == "failed_read":

        def broken(tenant_id: UUID) -> str:
            raise OperationalError("select", {}, Exception("down"))

        monkeypatch.setattr(world.gateway, "timezone", broken)
        await _finish_entry(state)
        _reads_accounts(world, monkeypatch)
    elif dropped_by == "leaving":
        await _leave()
    elif dropped_by == "entry":
        await _enter(state, "tab=mensajes")
    else:
        ConversationsState.leave_for_other_chat.fn(state)  # type: ignore[attr-defined]
    await _finish_entry(state)  # «Reintentar», or the next entry's read
    assert state.open_thread_id == "" and state._pending_open == ""


async def test_the_entrys_account_never_replaces_the_one_just_tapped(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    thread = str(world.inbound(connection_id=OTHER_CONNECTION, counterpart="igsid-bob"))
    _reads_accounts(world, monkeypatch)
    state, _ = await _listed_state(world)
    _page(monkeypatch, state)
    await _enter(state, f"tab=mensajes&cuenta={CONNECTION}")
    ConversationsState.open_from_inbox.fn(state, str(OTHER_CONNECTION), thread)  # type: ignore[attr-defined]
    await _finish_entry(state)
    assert state.selected_connection_id == str(OTHER_CONNECTION)


# --- an older tap still being read never opens over what came after (m-25408095) ------------


async def _read_lands_after(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    act: Callable[[ConversationsState, str], Any],
) -> tuple[ConversationsState, str]:
    """X is asked for by id (not in the rows); `act(state, other)` happens while it is
    being read; then the read lands. `other` is a chat of the rows, not the open one."""
    state, shown = await _listed_state(world)
    other = str(world.inbound(counterpart="igsid-carol"))
    await state._read_list(silent=True)
    asked = str(world.inbound(counterpart="igsid-bob"))
    ConversationsState.open_from_inbox.fn(state, str(CONNECTION), asked)  # type: ignore[attr-defined]
    real = world.gateway.thread_listing

    def slow(*args: Any) -> Any:
        act(state, other)
        return real(*args)

    monkeypatch.setattr(world.gateway, "thread_listing", slow)
    assert await _drain(ConversationsState.open_by_id.fn(state)) == []  # type: ignore[attr-defined]
    return state, other if state.open_thread_id != str(shown) else str(shown)


async def test_a_late_read_by_id_never_opens_over_a_later_tap(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    tapped: list[str] = []

    def tap(state: ConversationsState, other: str) -> None:
        tapped.append(other)
        ConversationsState.open_conversation.fn(state, other)  # type: ignore[attr-defined]
        state.draft_text = "Ya te respondo"

    state, _ = await _read_lands_after(world, monkeypatch, tap)
    assert [state.open_thread_id] == tapped and state.draft_text == "Ya te respondo"


async def test_tapping_the_open_chat_also_drops_the_older_tap(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def tap(state: ConversationsState, other: str) -> None:
        state.draft_text = "Ya te respondo"
        ConversationsState.open_conversation.fn(state, state.open_thread_id)  # type: ignore[attr-defined]

    state, shown = await _read_lands_after(world, monkeypatch, tap)
    assert state.open_thread_id == shown and state.draft_text == "Ya te respondo"


async def test_a_late_read_by_id_opens_nothing_after_going_back(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def close(state: ConversationsState, other: str) -> None:
        ConversationsState.close_conversation.fn(state)  # type: ignore[attr-defined]

    state, _ = await _read_lands_after(world, monkeypatch, close)
    assert state.open_thread_id == ""


@pytest.mark.parametrize("action", ["close_conversation", "select_account"])
def test_going_back_or_switching_account_drops_both_pending_marks(action: str) -> None:
    state = ConversationsState()
    state.accounts = [_account(CONNECTION), _account(OTHER_CONNECTION, label="@otra")]
    state.selected_connection_id = str(CONNECTION)
    state._pending_open, state._pending_connection = str(uuid4()), str(OTHER_CONNECTION)
    args = (str(OTHER_CONNECTION),) if action == "select_account" else ()
    getattr(ConversationsState, action).fn(state, *args)
    assert state._pending_open == "" and state._pending_connection == ""


@pytest.mark.parametrize("failure", ["no_session", "accounts"])
async def test_a_failed_accounts_read_forgets_the_taps_replace(
    world: World, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    if failure == "no_session":

        async def nobody(self: ConversationsState) -> None:
            return None

        monkeypatch.setattr(ConversationsState, "_tenant", nobody)
    else:

        def broken(tenant_id: UUID) -> str:
            raise OperationalError("select", {}, Exception("down"))

        monkeypatch.setattr(world.gateway, "timezone", broken)
    state = ConversationsState()
    ConversationsState.open_from_inbox.fn(state, str(CONNECTION), str(uuid4()), True)  # type: ignore[attr-defined]
    await _finish_entry(state)
    assert state._pending_open == "" and not state._replace_url
