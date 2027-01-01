"""m-25029798 (BU-A11, first part): the WhatsApp chat opens beside the single list of
«Por responder», as an Instagram chat does — offline.

A real `WhatsAppChatsState` over fakes: the chat opens only on a number of THIS business
(`numbers_for`, the session's tenant), at one address shape for both channels; the
address decides on entry and on «atrás»; «‹ Por responder» closes it in place and gives
the list its scroll back; an old `/whatsapp` chat address redirects once, whitelisted;
the page draws its layers only while it is open.
"""

from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
import reflex as rx
from qualify_api.whatsapp.chats import ThreadNotFound

from . import whatsapp_chats_state as state_module
from .nav_url import inbox_back_script, inbox_chat_href
from .whatsapp_chats_state import WhatsAppChatsState
from .whatsapp_chats_vm import MessageVM
from .whatsapp_vm import legacy_chat_target, legacy_panel_target

TENANT = UUID("a0000000-0000-4000-8000-000025029798")
MINE = "d0000000-0000-4000-8000-000025029798"  # this business's number
THEIRS = "d1000000-0000-4000-8000-000025029798"  # another business's number
THREAD = "f0000000-0000-4000-8000-000025029798"
OTHER_THREAD = "f1000000-0000-4000-8000-000025029798"


@dataclass(frozen=True)
class _Number:
    connection_id: str


@pytest.fixture
def numbers(monkeypatch: pytest.MonkeyPatch) -> list[UUID]:
    """`numbers_for` answers this business's numbers only (as RLS does); records who
    asked."""
    asked: list[UUID] = []

    def numbers_for(tenant_id: UUID) -> list[_Number]:
        asked.append(tenant_id)
        return [_Number(MINE)] if tenant_id == TENANT else []

    async def tenant(self: WhatsAppChatsState) -> UUID:
        return TENANT

    monkeypatch.setattr(state_module, "numbers_for", numbers_for)
    monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
    return asked


#: The business's Instagram accounts the Instagram pane has read (`_instagram_owns`).
_INSTAGRAM: list[str] = []


@pytest.fixture(autouse=True)
def instagram_accounts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    _INSTAGRAM.clear()

    async def owns(self: WhatsAppChatsState, connection_id: str) -> bool:
        return connection_id in _INSTAGRAM

    monkeypatch.setattr(WhatsAppChatsState, "_instagram_owns", owns)
    return _INSTAGRAM


def _at(state: Any, query: str) -> None:
    from reflex.istate.data import ReflexURL, RouterData

    state.router = RouterData(url=ReflexURL(f"http://localhost/responder?{query}"))


async def _drain(gen: Any) -> list[Any]:
    return [e async for e in gen]


def _text(events: Any) -> str:
    return json.dumps(str(events), ensure_ascii=False)


# --- a tap on a row ---------------------------------------------------------------------


def test_a_tap_asks_for_a_check_first_and_refuses_anything_but_ids() -> None:
    state = WhatsAppChatsState()
    assert WhatsAppChatsState.open_from_inbox.fn(state, "Laura", THREAD) is None  # type: ignore[attr-defined]
    assert WhatsAppChatsState.open_from_inbox.fn(state, MINE, "<script>") is None  # type: ignore[attr-defined]
    assert state.open_thread_id == ""
    spec = WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD)  # type: ignore[attr-defined]
    assert spec is WhatsAppChatsState.open_pending
    assert state.open_thread_id == ""  # nothing opens before the number is checked


async def test_the_tapped_chat_opens_at_its_por_responder_address(numbers: list[UUID]) -> None:
    state = WhatsAppChatsState()
    _at(state, "tab=mensajes&filtro=todos&canal=whatsapp")
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD)  # type: ignore[attr-defined]
    events = await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    assert numbers == [TENANT]
    assert state.open_thread_id == THREAD and state._connection_id == MINE
    text = _text(events)
    assert "pushState" in text
    assert f"/responder?tab=mensajes&filtro=todos&canal=whatsapp&cuenta={MINE}&chat={THREAD}" in (
        text
    )
    assert "/whatsapp" not in text
    # m-25029799: no number list is read to open it — only the conversation.
    assert WhatsAppChatsState.load_conversation in events
    assert not hasattr(WhatsAppChatsState, "load_list")


async def test_a_second_chat_replaces_the_address_of_the_first(numbers: list[UUID]) -> None:
    state = WhatsAppChatsState()
    _at(state, "tab=mensajes")
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD, True)  # type: ignore[attr-defined]
    events = await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    assert "replaceState" in _text(events) and "pushState" not in _text(events)


async def _open_with_draft(numbers: list[UUID]) -> WhatsAppChatsState:
    """THREAD open on MINE, loaded, with a reply half written."""
    state = WhatsAppChatsState()
    _at(state, "tab=mensajes")
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD)  # type: ignore[attr-defined]
    await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    state.conv_loaded_for = THREAD
    state.messages = [MessageVM("m1", False, "Hola", False, "10:00", "", "", "")]
    state.draft_text = "Ya casi"
    numbers.clear()
    return state


def _tap_open_chat(state: WhatsAppChatsState) -> None:
    """A tap on the open chat's row only puts its address back."""
    spec = WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD, True)  # type: ignore[attr-defined]
    assert spec is not WhatsAppChatsState.open_pending
    text = _text(spec)
    assert "replaceState" in text and "pushState" not in text
    assert f"cuenta={MINE}&chat={THREAD}" in text


async def test_tapping_the_open_chat_keeps_it_and_its_reply(numbers: list[UUID]) -> None:
    """m-25407369: once or twice, nothing is reset, reloaded or checked."""
    state = await _open_with_draft(numbers)
    for _ in range(2):
        _tap_open_chat(state)
    assert state.draft_text == "Ya casi" and len(state.messages) == 1
    assert state.conv_loaded_for == state.open_thread_id == THREAD
    assert state.opening_thread_id == "" and numbers == []


async def test_tapping_the_open_chat_again_wins_over_another_on_its_way(
    numbers: list[UUID],
) -> None:
    state = await _open_with_draft(numbers)
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, OTHER_THREAD, True)  # type: ignore[attr-defined]
    _tap_open_chat(state)
    assert state.opening_thread_id == ""
    assert await _drain(WhatsAppChatsState.open_pending.fn(state)) == []  # type: ignore[attr-defined]
    assert state.open_thread_id == THREAD and state.draft_text == "Ya casi"


async def test_tapping_the_open_chat_puts_its_address_back_under_the_new_filter(
    numbers: list[UUID],
) -> None:
    """A filter change pushes the list's address: the tap writes the chat in it again."""
    state = await _open_with_draft(numbers)
    _at(state, "tab=mensajes&filtro=por-responder&canal=whatsapp")
    spec = WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD)  # type: ignore[attr-defined]
    href = (
        f"/responder?tab=mensajes&filtro=por-responder&canal=whatsapp&cuenta={MINE}&chat={THREAD}"
    )
    assert "replaceState" in _text(spec) and href in _text(spec)
    assert state.chat_return_href == href and state.chat_account == MINE
    assert state.draft_text == "Ya casi" and numbers == []


async def test_the_open_chat_tapped_while_another_is_checked_stays(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    state = await _open_with_draft(numbers)

    def numbers_for(tenant_id: UUID) -> list[_Number]:
        _tap_open_chat(state)
        return [_Number(MINE)]

    monkeypatch.setattr(state_module, "numbers_for", numbers_for)
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, OTHER_THREAD, True)  # type: ignore[attr-defined]
    assert await _drain(WhatsAppChatsState.open_pending.fn(state)) == []  # type: ignore[attr-defined]
    assert state.open_thread_id == THREAD and state.draft_text == "Ya casi"
    assert state.opening_thread_id == ""


async def test_tapping_a_chat_still_loading_asks_for_it_again(numbers: list[UUID]) -> None:
    state = await _open_with_draft(numbers)
    state.conv_loading_for, state.conv_loaded_for = THREAD, ""
    spec = WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD)  # type: ignore[attr-defined]
    assert spec is WhatsAppChatsState.open_pending


async def test_tapping_again_retries_a_failed_load_and_other_chats_still_open(
    numbers: list[UUID],
) -> None:
    state = await _open_with_draft(numbers)
    for connection, thread, error in (
        (MINE, THREAD, state_module._CONV_FAILED),
        (THEIRS, THREAD, ""),
        (MINE, OTHER_THREAD, ""),
    ):
        state.conv_error = error
        spec = WhatsAppChatsState.open_from_inbox.fn(state, connection, thread)  # type: ignore[attr-defined]
        assert spec is WhatsAppChatsState.open_pending, (connection, thread, error)


async def test_a_number_of_another_business_opens_nothing(numbers: list[UUID]) -> None:
    """Two businesses: the ids of the other one's number and chat never open — not from
    a tap forged over the wire, not from an address."""
    state = WhatsAppChatsState()
    _at(state, f"tab=mensajes&cuenta={THEIRS}&chat={THREAD}")
    WhatsAppChatsState.open_from_inbox.fn(state, THEIRS, THREAD)  # type: ignore[attr-defined]
    assert await _drain(WhatsAppChatsState.open_pending.fn(state)) == []  # type: ignore[attr-defined]
    assert state.open_thread_id == "" and state._connection_id == ""
    state.follow_address(state.router.url.query_parameters)  # the entry
    spec = await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    assert spec is WhatsAppChatsState.open_pending
    assert await _drain(WhatsAppChatsState.open_pending.fn(state)) == []  # type: ignore[attr-defined]
    assert state.open_thread_id == "" and state.thread_row.thread_id == ""


async def test_whatever_happens_the_chat_stops_being_on_its_way(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`opening_thread_id` keeps the tapped row marked (`inbox_tap`): every way out of
    the check takes it off — opened, not this business's, no session, session changed."""
    tenants: list[UUID | None] = []

    async def tenant(self: WhatsAppChatsState) -> UUID | None:
        return tenants.pop(0)

    monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
    for connection, answers, opens in (
        (MINE, [TENANT, TENANT], True),
        (THEIRS, [TENANT, TENANT], False),
        (MINE, [None], False),
        (MINE, [TENANT, UUID(int=9)], False),
    ):
        state = WhatsAppChatsState()
        _at(state, "tab=mensajes")
        tenants[:] = answers
        WhatsAppChatsState.open_from_inbox.fn(state, connection, THREAD)  # type: ignore[attr-defined]
        assert state.opening_thread_id == THREAD
        await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
        assert state.opening_thread_id == "", answers
        assert (state.open_thread_id == THREAD) is opens, answers


@dataclass
class _GoneGateway:
    """The provider's `_owned`: a chat that is not this number's (another number, another
    business, an Instagram chat) is `ThreadNotFound`."""

    def timezone(self, tenant: UUID) -> str:
        return "America/Bogota"

    def agents(self, tenant: UUID) -> list[Any]:
        return []

    def conversation(self, tenant: UUID, connection: UUID, thread: UUID) -> Any:
        raise ThreadNotFound(str(thread))


async def test_a_chat_that_is_not_of_that_number_closes_with_the_notice(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(state_module, "gateway", lambda: _GoneGateway())
    state = WhatsAppChatsState()
    _at(state, f"tab=mensajes&cuenta={MINE}&chat={OTHER_THREAD}")
    await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    assert state.open_thread_id == OTHER_THREAD  # opened only to be read through `_owned`
    await state._read_conversation(silent=False)
    assert state.open_thread_id == "" and state.messages == []
    assert state.banner == state_module._THREAD_GONE


# --- the address decides ----------------------------------------------------------------


async def test_the_address_opens_without_writing_one(numbers: list[UUID]) -> None:
    state = WhatsAppChatsState()
    _at(state, f"tab=mensajes&cuenta={MINE}&chat={THREAD}")
    spec = await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    assert spec is WhatsAppChatsState.open_pending
    events = await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    assert state.open_thread_id == THREAD
    assert "pushState" not in _text(events) and "replaceState" not in _text(events)


async def test_the_same_chat_in_the_address_only_moves_its_drawers() -> None:
    state = WhatsAppChatsState()
    state._connection_id, state.open_thread_id = MINE, THREAD
    _at(state, f"tab=mensajes&cuenta={MINE}&chat={THREAD}")
    events = await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    assert events == [WhatsAppChatsState.restore_flow, WhatsAppChatsState.restore_picker]
    assert state.open_thread_id == THREAD


async def test_back_to_the_list_address_closes_the_chat_and_gives_the_scroll_back() -> None:
    from .inbox_list_state import InboxListState

    state = WhatsAppChatsState()
    state._connection_id, state.open_thread_id = MINE, THREAD
    _at(state, "tab=mensajes&filtro=todos")
    spec = await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    assert spec is InboxListState.restore_scroll
    assert state.open_thread_id == ""
    # Nothing open, nothing asked: no scroll to give back.
    assert (await WhatsAppChatsState.restore_inbox_address.fn(state)) is None  # type: ignore[attr-defined]


async def test_an_instagram_chat_in_the_address_closes_the_whatsapp_one() -> None:
    state = WhatsAppChatsState()
    state._connection_id, state.open_thread_id = MINE, THREAD
    _at(state, f"tab=mensajes&cuenta={uuid4()}&chat={uuid4()}")
    spec = await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    assert state.open_thread_id == ""
    assert spec is WhatsAppChatsState.open_pending  # checked: not a number → nothing


def test_an_instagram_row_makes_the_whatsapp_chat_give_way_silently() -> None:
    state = WhatsAppChatsState()
    state._connection_id, state.open_thread_id = MINE, THREAD
    state._pending_thread = THREAD
    assert WhatsAppChatsState.leave_for_other_chat.fn(state) is None  # type: ignore[attr-defined]
    assert state.open_thread_id == "" and state._pending_thread == ""


# --- addresses --------------------------------------------------------------------------


def test_one_address_shape_for_both_channels() -> None:
    assert inbox_chat_href(MINE, THREAD) == f"/responder?tab=mensajes&cuenta={MINE}&chat={THREAD}"
    assert inbox_chat_href(MINE, THREAD, view={"filtro": "todos", "canal": "whatsapp"}) == (
        f"/responder?tab=mensajes&filtro=todos&canal=whatsapp&cuenta={MINE}&chat={THREAD}"
    )
    assert inbox_chat_href("Laura", "+57300") == "/responder?tab=mensajes"
    assert inbox_chat_href(view={"filtro": "<b>", "otro": "x"}) == "/responder?tab=mensajes"


def test_the_back_script_goes_back_only_to_the_list() -> None:
    script = inbox_back_script("/responder?tab=mensajes&filtro=todos")
    assert "history.back()" in script and "replaceState" in script
    assert "chat=" in script  # a previous chat's step is never «the list»
    assert '"/responder"' in script and "mensajes" in script


@pytest.mark.parametrize(
    "query",
    [
        {"tab": "chats", "cuenta": MINE, "chat": THREAD},
        {
            "tab": "chats",
            "cuenta": MINE,
            "chat": THREAD,
            "filtro": "por-responder",
            "desde": "por-responder",
        },
        {"cuenta": MINE, "chat": THREAD},  # a bare /whatsapp is Chats
    ],
)
def test_an_old_whatsapp_chat_address_lands_in_por_responder(query: dict[str, str]) -> None:
    target = f"/responder?tab=mensajes&cuenta={MINE}&chat={THREAD}"
    assert legacy_chat_target(query) == target
    assert legacy_panel_target(query) == target


def test_the_old_address_keeps_only_whitelisted_values() -> None:
    template = str(uuid4())
    moved = legacy_chat_target(
        {
            "tab": "chats",
            "cuenta": MINE,
            "chat": THREAD,
            "flujo": "mensaje-chat",
            "paso": "2",
            "objeto": template,
            "volver": "https://otro.sitio",
            "nombre": "Laura",
        }
    )
    assert moved == (
        f"/responder?tab=mensajes&cuenta={MINE}&chat={THREAD}"
        f"&flujo=mensaje-chat&paso=2&objeto={template}"
    )
    drops = legacy_chat_target(
        {"tab": "chats", "cuenta": MINE, "chat": THREAD, "flujo": "promocion", "paso": "99999"}
    )
    assert drops == f"/responder?tab=mensajes&cuenta={MINE}&chat={THREAD}"


@pytest.mark.parametrize(
    "query",
    [
        # m-25029799: the list itself moved — it lands on the list of «Por responder».
        {"tab": "chats"},
        {"tab": "chats", "filtro": "cerrados"},
        {"tab": "chats", "chat": THREAD},  # no number: the chat cannot be placed
        {"tab": "chats", "cuenta": MINE, "chat": "Laura"},
        {"tab": "chats", "cuenta": [MINE], "chat": THREAD},
    ],
)
def test_a_chat_that_cannot_be_placed_lands_on_the_list(query: dict[str, Any]) -> None:
    target = legacy_chat_target(query)
    assert target is not None and target.startswith("/responder?tab=mensajes&filtro=")
    assert "canal=whatsapp" in target and "chat=" not in target


def test_no_redirect_for_another_panel() -> None:
    assert legacy_chat_target({"tab": "numero", "cuenta": MINE, "chat": THREAD}) is None


def test_the_redirect_never_loops() -> None:
    """The target is `/responder`, which never redirects to `/whatsapp`; promotions and
    the settings keep their own targets."""
    target = legacy_chat_target({"cuenta": MINE, "chat": THREAD})
    assert target is not None and target.startswith("/responder?")
    assert legacy_panel_target({"tab": "promociones"}) == "/whatsapp/promociones?sub=enviadas"
    assert legacy_panel_target({"tab": "respuesta"}) == "/chats/ajustes/whatsapp"


# --- the page ---------------------------------------------------------------------------


def test_por_responder_mounts_the_whatsapp_chat_and_its_layers_only_while_open() -> None:
    from .conversations_page import messages_tab

    rendered = str(messages_tab())
    assert "whats_app_chats_state" in rendered and "has_open_thread" in rendered
    # the layers (15 s refresh, drawers, dialogs) ride inside that condition
    assert rendered.count("wa-reply-field") == 1
    assert "q-wa-chats--open" in rendered


def test_one_back_button_the_open_chats_own() -> None:
    """The page header no longer repeats «‹ Por responder» (two on a desk, for both
    channels): each chat's header carries the only one."""
    from .conversations_page import _back_button as instagram_back
    from .responder_page import responder_header
    from .whatsapp_tab_chats import _back_button as whatsapp_back

    rendered = str(responder_header())
    assert "back_to_inbox" not in rendered and "close_conversation" not in rendered
    assert "back_to_inbox" in str(whatsapp_back())
    assert "close_conversation" in str(instagram_back())


async def test_por_responder_entry_asks_the_whatsapp_pane_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from .responder_state import ResponderState

    state = ResponderState()
    from reflex.istate.data import ReflexURL, RouterData

    from .conversations_state import ConversationsState

    states = {
        ConversationsState: ConversationsState(),
        WhatsAppChatsState: WhatsAppChatsState(),
    }

    async def get_state(self: Any, cls: Any) -> Any:
        return states[cls]

    monkeypatch.setattr(ResponderState, "get_state", get_state)
    state.router = RouterData(url=ReflexURL("http://localhost/responder?tab=mensajes"))
    events = await ResponderState.enter_page.fn(state)  # type: ignore[attr-defined]
    assert WhatsAppChatsState.restore_inbox_address in events
    state.router = RouterData(url=ReflexURL("http://localhost/responder?tab=comentarios"))
    events = await ResponderState.enter_page.fn(state)  # type: ignore[attr-defined]
    assert WhatsAppChatsState.restore_inbox_address not in events  # hidden tab: nothing


def test_a_business_switch_or_logout_resets_the_open_chat() -> None:
    from .auth_state import business_state_classes
    from .inbox_list_state import InboxListState

    assert {WhatsAppChatsState, InboxListState} <= set(business_state_classes())


# --- review fixes (C1, C2 and the nits) -------------------------------------------------


async def test_an_instagram_chat_address_asks_for_no_number_check(
    numbers: list[UUID], instagram_accounts: list[str]
) -> None:
    """An Instagram account the Instagram pane already holds owns the `cuenta`: no
    `numbers_for` read, nothing opens here (even with a WhatsApp chat id)."""
    account = str(uuid4())
    instagram_accounts.append(account)
    state = WhatsAppChatsState()
    _at(state, f"tab=mensajes&cuenta={account}&chat={THREAD}")
    assert (await WhatsAppChatsState.restore_inbox_address.fn(state)) is None  # type: ignore[attr-defined]
    assert numbers == [] and state.open_thread_id == "" and state._pending_thread == ""


async def test_an_instagram_account_with_a_whatsapp_chat_id_opens_nothing(
    numbers: list[UUID],
) -> None:
    """Before the Instagram pane read its accounts: the number check runs and refuses."""
    state = WhatsAppChatsState()
    _at(state, f"tab=mensajes&cuenta={uuid4()}&chat={THREAD}")
    await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    assert await _drain(WhatsAppChatsState.open_pending.fn(state)) == []  # type: ignore[attr-defined]
    assert state.open_thread_id == ""


async def test_a_tenant_change_mid_flight_writes_nothing(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = {"n": 0}

    async def tenant(self: WhatsAppChatsState) -> UUID:
        calls["n"] += 1
        return TENANT if calls["n"] == 1 else UUID(int=7)  # logout / switch meanwhile

    monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
    state = WhatsAppChatsState()
    _at(state, "tab=mensajes")
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD)  # type: ignore[attr-defined]
    assert await _drain(WhatsAppChatsState.open_pending.fn(state)) == []  # type: ignore[attr-defined]
    assert state.open_thread_id == "" and state._connection_id == ""


async def test_a_failed_number_check_after_a_tap_puts_the_list_address_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.exc import OperationalError

    def numbers_for(tenant_id: UUID) -> list[Any]:
        raise OperationalError("select", {}, Exception("down"))

    async def tenant(self: WhatsAppChatsState) -> UUID:
        return TENANT

    monkeypatch.setattr(state_module, "numbers_for", numbers_for)
    monkeypatch.setattr(WhatsAppChatsState, "_tenant", tenant)
    state = WhatsAppChatsState()
    _at(state, f"tab=mensajes&filtro=todos&cuenta={uuid4()}&chat={uuid4()}")  # Instagram's
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD, True)  # type: ignore[attr-defined]
    events = await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    assert "replaceState" in _text(events) and "/responder?tab=mensajes&filtro=todos" in _text(
        events
    )
    assert "chat=" not in _text(events)
    assert state.open_thread_id == "" and state.banner != ""


async def test_whatsapp_then_instagram_before_the_check_returns_opens_only_instagram(
    numbers: list[UUID],
) -> None:
    """C1, one direction: a WhatsApp tap still being checked, then an Instagram tap —
    the WhatsApp check lands on nothing."""
    state = WhatsAppChatsState()
    _at(state, "tab=mensajes")
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD)  # type: ignore[attr-defined]
    WhatsAppChatsState.leave_for_other_chat.fn(state)  # type: ignore[attr-defined]
    assert await _drain(WhatsAppChatsState.open_pending.fn(state)) == []  # type: ignore[attr-defined]
    assert state.open_thread_id == ""


async def test_instagram_then_whatsapp_before_instagram_loads_opens_only_whatsapp() -> None:
    """C1, the other direction: an Instagram tap that waits for its account's list or
    for the chat by id, then a WhatsApp tap — the late Instagram read opens nothing."""
    from .conversations_state import ConversationsState
    from .test_conversations_provider import OTHER_CONNECTION, _account

    conv = ConversationsState()
    conv.accounts = [_account(OTHER_CONNECTION, label="@otra")]
    pending = str(uuid4())
    ConversationsState.open_from_inbox.fn(conv, str(OTHER_CONNECTION), pending)  # type: ignore[attr-defined]
    assert conv._pending_open == pending
    ConversationsState.leave_for_other_chat.fn(conv)  # type: ignore[attr-defined]
    assert conv._pending_open == ""
    # the account's list lands: nothing is waiting any more
    assert ConversationsState.open_pending.fn(conv) is None  # type: ignore[attr-defined]
    assert conv.open_thread_id == ""


@pytest.mark.parametrize("outcome", ["found", "not_found", "db_error"])
async def test_a_late_instagram_read_by_id_after_the_switch_opens_and_says_nothing(
    outcome: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Instagram chat read by id is still in flight when a WhatsApp row takes the
    pane: whatever it brings back (the chat, «ya no está», a database error), nothing
    opens, no banner and no toast."""
    from qualify_api.conversations.service import ThreadNotFound as DmThreadNotFound
    from sqlalchemy.exc import OperationalError

    from . import conversations_state as conv_module
    from .conversations_state import ConversationsState
    from .test_conversations_provider import OTHER_CONNECTION, _account

    conv = ConversationsState()
    conv.accounts = [_account(OTHER_CONNECTION, label="@otra")]
    conv.selected_connection_id = str(OTHER_CONNECTION)
    pending = str(uuid4())

    class _Gw:
        def thread_listing(self, tenant: UUID, connection: UUID, thread: UUID) -> object:
            # the WhatsApp tap lands while this read is on the wire
            ConversationsState.leave_for_other_chat.fn(conv)  # type: ignore[attr-defined]
            if outcome == "not_found":
                raise DmThreadNotFound(str(thread))
            if outcome == "db_error":
                raise OperationalError("select", {}, Exception("down"))
            return object()

    async def tenant(self: ConversationsState) -> UUID:
        return TENANT

    monkeypatch.setattr(conv_module, "gateway", lambda: _Gw())
    monkeypatch.setattr(ConversationsState, "_tenant", tenant)
    events = ConversationsState.open_from_inbox.fn(conv, str(OTHER_CONNECTION), pending)  # type: ignore[attr-defined]
    assert events == [ConversationsState.open_by_id]
    late = await _drain(ConversationsState.open_by_id.fn(conv))  # type: ignore[attr-defined]
    assert late == [] and conv.open_thread_id == "" and conv.banner == ""


async def test_an_action_after_a_channel_switch_acts_on_no_hidden_chat(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    """After an Instagram row took the pane, a WhatsApp act (a late tap on its header)
    finds no open chat and calls nothing."""
    calls: list[str] = []

    class _Gw:
        def close(self, *a: Any) -> None:
            calls.append("close")

    monkeypatch.setattr(state_module, "gateway", lambda: _Gw())
    state = WhatsAppChatsState()
    state._connection_id, state.open_thread_id = MINE, THREAD
    WhatsAppChatsState.leave_for_other_chat.fn(state)  # type: ignore[attr-defined]
    assert await _drain(WhatsAppChatsState.close_conversation.fn(state)) == []  # type: ignore[attr-defined]
    assert calls == []


async def test_number_settings_links_name_the_chats_number_and_come_back_to_it(
    numbers: list[UUID],
) -> None:
    """C2: «Cambiar estos datos» and «Completar / Poner en el mapa» open THAT number's
    settings (`cuenta`), with the way back to the chat on the same list view.
    m-25027373: those settings are pages of «Ajustes de chats» now."""
    from urllib.parse import parse_qs, urlsplit

    from .whatsapp_payments_state import chat_return_path

    state = WhatsAppChatsState()
    _at(state, "tab=mensajes&filtro=todos&canal=whatsapp")
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD)  # type: ignore[attr-defined]
    await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    chat = f"/responder?tab=mensajes&filtro=todos&canal=whatsapp&cuenta={MINE}&chat={THREAD}"
    for href, page in (
        (state.payments_change_href, "/chats/ajustes/formas-de-pago"),
        (state.pick_profile_href, "/chats/ajustes/whatsapp/perfil"),
    ):
        parts = urlsplit(href)
        query = parse_qs(parts.query)
        assert parts.path == page and query["cuenta"] == [MINE], href
        assert query["volver"] == [chat], href
        assert chat_return_path({"volver": query["volver"][0]}) == chat
    WhatsAppChatsState.back_to_inbox.fn(state)  # type: ignore[attr-defined]
    assert state.chat_account == "" and state.chat_return_href == ""


async def _leave(
    monkeypatch: pytest.MonkeyPatch, chats: WhatsAppChatsState, conv: Any = None, inbox: Any = None
) -> None:
    """The page's `on_unmount`, over the states given."""
    from typing import cast

    from .conversations_state import ConversationsState
    from .followups_state import FollowupsState
    from .inbox_list_state import InboxListState
    from .responder_state import ResponderState

    states = {
        InboxListState: inbox or InboxListState(),
        WhatsAppChatsState: chats,
        ConversationsState: conv or ConversationsState(),
        FollowupsState: FollowupsState(),
    }

    async def get_state(self: Any, cls: Any) -> Any:
        return states[cls]

    monkeypatch.setattr(ResponderState, "get_state", get_state)
    await ResponderState.leave_page_flows.fn(cast(Any, ResponderState()))  # type: ignore[attr-defined]


async def test_leaving_por_responder_forgets_the_saved_scroll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from .conversations_state import ConversationsState
    from .inbox_list_state import InboxListState

    inbox, chats, conv = InboxListState(), WhatsAppChatsState(), ConversationsState()
    inbox._scroll = [640, 0]
    WhatsAppChatsState.open_from_inbox.fn(chats, MINE, THREAD)  # type: ignore[attr-defined]
    conv._pending_open = OTHER_THREAD
    await _leave(monkeypatch, chats, inbox=inbox, conv=conv)
    assert inbox._scroll == []
    # a tap still being read opens nothing afterwards
    assert chats.opening_thread_id == "" and conv.opening_thread_id == ""


# --- leaving the page with a chat open hides it (m-25408095) ------------------------------


async def _left_with_a_chat(monkeypatch: pytest.MonkeyPatch) -> WhatsAppChatsState:
    state = WhatsAppChatsState()
    state._connection_id, state.open_thread_id = MINE, THREAD
    state.draft_text = "Hola, a medio escribir"
    assert state.has_open_thread
    state._clean()
    await _leave(monkeypatch, state)
    assert not state.has_open_thread
    return state


async def test_leaving_with_a_chat_open_takes_it_off_the_screen_and_keeps_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = await _left_with_a_chat(monkeypatch)
    assert "has_open_thread" in str(state.get_delta())  # the browser is told
    assert state.open_thread_id == THREAD and state.draft_text == "Hola, a medio escribir"


async def test_coming_back_to_the_same_chat_shows_it_with_its_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = await _left_with_a_chat(monkeypatch)
    _at(state, f"tab=mensajes&cuenta={MINE}&chat={THREAD}")
    state.follow_address(state.router.url.query_parameters)  # the entry
    await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    assert state.has_open_thread and state.draft_text == "Hola, a medio escribir"


async def test_coming_back_to_the_list_closes_the_hidden_chat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = await _left_with_a_chat(monkeypatch)
    _at(state, "tab=mensajes")
    state.follow_address(state.router.url.query_parameters)  # the entry
    await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    assert state.open_thread_id == "" and state.draft_text == ""
    state.open_thread_id = THREAD  # the next chat is not born hidden
    assert state.has_open_thread


async def test_tapping_another_chat_over_a_hidden_one_pushes_its_address(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    from .chat_row_vm import CHANNEL_WHATSAPP, ChatRowVM
    from .conversations_state import ConversationsState
    from .inbox_list_state import InboxListState

    state = await _left_with_a_chat(monkeypatch)
    conv, inbox = ConversationsState(), InboxListState()
    blank: dict[str, Any] = {f.name: "" for f in dataclasses.fields(ChatRowVM)}
    blank.update(thread_id=OTHER_THREAD, connection_id=MINE, channel=CHANNEL_WHATSAPP)
    inbox.rows = [ChatRowVM(**blank)]

    async def get_state(self: Any, cls: Any) -> Any:
        return {ConversationsState: conv, WhatsAppChatsState: state}[cls]

    monkeypatch.setattr(InboxListState, "get_state", get_state)
    _at(state, "tab=mensajes")
    events = await InboxListState.open_row.fn(inbox, OTHER_THREAD, 1, [0, 0])  # type: ignore[attr-defined]
    # not «replace»: the address on screen is the list's
    assert events == [WhatsAppChatsState.open_pending] and state._replace_url is False
    opened = await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    assert "pushState" in _text(opened) and "replaceState" not in _text(opened)
    assert state.has_open_thread and state.open_thread_id == OTHER_THREAD


async def test_tapping_the_hidden_chat_shows_it_again(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    state = await _left_with_a_chat(monkeypatch)
    _at(state, "tab=mensajes")
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD)  # type: ignore[attr-defined]
    opened = await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    assert "pushState" in _text(opened)
    assert state.has_open_thread and state.draft_text == "Hola, a medio escribir"


async def test_a_hidden_chat_tapped_in_the_list_comes_back_with_its_reply(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Loaded before it was hidden: the «already open» shortcut must not answer it."""
    from .chat_row_vm import CHANNEL_WHATSAPP, ChatRowVM
    from .conversations_state import ConversationsState
    from .inbox_list_state import InboxListState

    state = await _left_with_a_chat(monkeypatch)
    state.conv_loaded_for = THREAD
    conv, inbox = ConversationsState(), InboxListState()
    blank: dict[str, Any] = {f.name: "" for f in dataclasses.fields(ChatRowVM)}
    blank.update(thread_id=THREAD, connection_id=MINE, channel=CHANNEL_WHATSAPP)
    inbox.rows = [ChatRowVM(**blank)]

    async def get_state(self: Any, cls: Any) -> Any:
        return {ConversationsState: conv, WhatsAppChatsState: state}[cls]

    monkeypatch.setattr(InboxListState, "get_state", get_state)
    _at(state, "tab=mensajes")
    events = await InboxListState.open_row.fn(inbox, THREAD, 1, [0, 0])  # type: ignore[attr-defined]
    assert events == [WhatsAppChatsState.open_pending] and state.opening_thread_id == THREAD
    opened = await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    assert "pushState" in _text(opened) and "replaceState" not in _text(opened)
    assert state.has_open_thread and state.draft_text == "Hola, a medio escribir"


async def test_leaving_drops_the_tap_still_being_checked(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    state = WhatsAppChatsState()
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD, True)  # type: ignore[attr-defined]
    await _leave(monkeypatch, state)
    assert await _drain(WhatsAppChatsState.open_pending.fn(state)) == []  # type: ignore[attr-defined]
    assert state.open_thread_id == ""
    assert not state._replace_url and not state._pending_writes


@pytest.mark.parametrize(
    "query",
    ["tab=mensajes", "tab=comentarios", f"tab=mensajes&cuenta={THEIRS}&chat={THREAD}"],
)
async def test_the_entry_hides_a_chat_its_address_does_not_ask_for(
    monkeypatch: pytest.MonkeyPatch, query: str
) -> None:
    from .conversations_state import ConversationsState
    from .responder_state import ResponderState

    state, conv = WhatsAppChatsState(), ConversationsState()
    state._connection_id, state.open_thread_id = MINE, THREAD
    state.draft_text = "Hola, a medio escribir"

    async def get_state(self: Any, cls: Any) -> Any:
        return {WhatsAppChatsState: state, ConversationsState: conv}[cls]

    monkeypatch.setattr(ResponderState, "get_state", get_state)
    page = ResponderState()
    _at(page, query)
    await ResponderState.enter_page.fn(page)  # type: ignore[attr-defined]
    assert not state.has_open_thread and state.open_thread_id == THREAD
    _at(page, f"tab=mensajes&cuenta={MINE}&chat={THREAD}")
    await ResponderState.enter_page.fn(page)  # type: ignore[attr-defined]
    assert state.has_open_thread and state.draft_text == "Hola, a medio escribir"


async def test_a_new_entry_drops_the_tap_still_being_checked(numbers: list[UUID]) -> None:
    """It would open (and push its address) over another tab; a deep link's own address
    still opens, since it is asked for after the entry."""
    state = WhatsAppChatsState()
    _at(state, "tab=mensajes")
    WhatsAppChatsState.open_from_inbox.fn(state, MINE, THREAD, True)  # type: ignore[attr-defined]
    state.follow_address({"tab": "comentarios"})
    assert await _drain(WhatsAppChatsState.open_pending.fn(state)) == []  # type: ignore[attr-defined]
    assert state.open_thread_id == ""
    assert not state._replace_url and not state._pending_writes
    _at(state, f"tab=mensajes&cuenta={MINE}&chat={THREAD}")
    state.follow_address(state.router.url.query_parameters)
    await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    assert state.open_thread_id == THREAD


def test_a_hidden_chat_marks_no_row_counts_no_suggestion_and_says_nothing() -> None:
    from .conversations_page import _conversation_pane, messages_assist_count
    from .inbox_list_page import _row
    from .inbox_list_state import InboxListState

    row = str(rx.foreach(InboxListState.rows, _row))
    for state in ("conversations_state", "whats_app_chats_state"):
        # the row is marked only for a chat on screen
        marked = (
            rf"{state}\w*\.has_open_thread_rx_state_\)\), \(\) => \(\(row_rx_state_"
            rf"[^=]*=== \w*{state}\w*\.open_thread_id"
        )
        assert re.search(marked, row)
    assert "has_open_thread" in str(messages_assist_count())
    pane = str(_conversation_pane())
    for state in ("conversations_state", "whats_app_chats_state"):
        # the empty pane draws a channel's banner only with no chat of it open
        assert re.search(rf"{state}\.open_thread_id_rx_state_\?\.valueOf\?\.\(\) === \"\"", pane)


# --- UX review (U1, U3, U4, U5) ---------------------------------------------------------


def test_with_a_chat_open_the_list_extras_step_aside() -> None:
    """U1/U4: the Instagram account banner, the one-time explanation and «Quién te
    espera» are drawn only while no chat (either channel) is open."""
    from .conversations_page import EMPTY_PANE_TEXT, messages_tab
    from .inbox_list_page import inbox_list_pane
    from .responder_page import _who_is_waiting

    for rendered in (str(messages_tab()), str(inbox_list_pane()), str(_who_is_waiting())):
        assert "has_open_thread" in rendered
    # The compiled page escapes accents (`í`): look for the text as JSON writes it.
    escaped = json.dumps(EMPTY_PANE_TEXT)[1:-1]
    pane = str(messages_tab())
    assert EMPTY_PANE_TEXT in pane or escaped in pane
    assert EMPTY_PANE_TEXT == (
        "Elige un chat para leerlo y responder. Aquí están juntos los de Instagram y WhatsApp."
    )


def test_whatsapp_has_no_list_of_its_own_any_more() -> None:
    """m-25029799: the list that said «ahora se abren en Por responder» is gone with its
    notice — every chat is listed in «Por responder»."""
    from . import whatsapp_tab_chats

    for gone in ("chats_tab", "MOVED_NOTICE", "MOVED_ACTION", "MOVED_HREF", "_filters"):
        assert not hasattr(whatsapp_tab_chats, gone), gone


def test_a_desk_closes_the_chat_with_its_own_x() -> None:
    """At >= 1024 px the back row hides: «✕» (Volver a Por responder) closes the chat with
    the same handler on both channels; a 44 px target, hidden below 1024 px."""
    from pathlib import Path

    from .conversations_page import _conversation_header as instagram_header
    from .whatsapp_tab_chats import _conversation_header as whatsapp_header

    for rendered, handler in (
        (str(instagram_header()), "close_conversation"),
        (str(whatsapp_header()), "back_to_inbox"),
    ):
        assert "Volver a Por responder" in rendered and "q-chat-close" in rendered
        assert handler in rendered and "var(--q-tap)" in rendered  # T.TAP
    css = (Path(__file__).resolve().parents[1] / "assets" / "qualify-inbox.css").read_text()
    assert ".q-chat-head .q-chat-close {\n  display: none;" in css
    assert ".q-chat-head__id > .q-chat-close {\n    display: inline-flex;" in css


# --- a tap between the entry and its restore (the address is applied late) ---------------


async def _entry_then_tap(monkeypatch: pytest.MonkeyPatch, query: str, channel: str) -> Any:
    """`/responder` entered at `query`, then a row of `channel` tapped before the queued
    `restore_inbox_address` runs; then that runs, and the number check it left, if any.
    Returns the WhatsApp pane, the Instagram pane and the tapped row."""
    from .conversations_state import ConversationsState
    from .conversations_vm import EMPTY_THREAD
    from .inbox_list_state import InboxListState
    from .responder_state import ResponderState
    from .test_conversations_provider import CONNECTION, _account
    from .test_inbox_list import NOW, ZONE, as_chat_row, ig_row, inbox_row

    if channel == "instagram":
        source = ig_row(connection_id=CONNECTION, last_message_at=NOW)
    else:
        source = inbox_row(connection_id=UUID(MINE), thread_id=UUID(THREAD))
    row = as_chat_row(source, now=NOW, zone=ZONE)
    assert row is not None
    listing, wa, conv = InboxListState(), WhatsAppChatsState(), ConversationsState()
    listing.rows = [row]
    conv.accounts = [_account(CONNECTION)]
    conv.selected_connection_id = str(CONNECTION)
    conv.rows = [dataclasses.replace(EMPTY_THREAD, thread_id=str(source.thread_id))]
    panes = {ConversationsState: conv, WhatsAppChatsState: wa}

    async def get_state(self: Any, cls: Any) -> Any:
        return panes[cls]

    monkeypatch.setattr(ResponderState, "get_state", get_state)
    monkeypatch.setattr(InboxListState, "get_state", get_state)
    responder = ResponderState()
    for state in (responder, listing, wa, conv):
        _at(state, query)
    await ResponderState.enter_page.fn(responder)  # type: ignore[attr-defined]
    await InboxListState.open_row.fn(listing, row.thread_id, 1, [0, 0])  # type: ignore[attr-defined]
    await WhatsAppChatsState.restore_inbox_address.fn(wa)  # type: ignore[attr-defined]
    await _drain(WhatsAppChatsState.open_pending.fn(wa))  # type: ignore[attr-defined]
    return wa, conv, row


async def test_a_whatsapp_tap_before_the_restore_is_not_undone(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    wa, _conv, row = await _entry_then_tap(monkeypatch, "tab=mensajes", "whatsapp")
    assert wa.has_open_thread and wa.open_thread_id == row.thread_id


async def test_the_restore_never_reopens_a_whatsapp_chat_over_a_tapped_instagram_one(
    numbers: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    query = f"tab=mensajes&cuenta={MINE}&chat={OTHER_THREAD}"
    wa, conv, row = await _entry_then_tap(monkeypatch, query, "instagram")
    assert wa.open_thread_id == "" and wa.opening_thread_id == ""
    assert conv.open_thread_id == row.thread_id


@pytest.mark.parametrize("act", ["back_to_inbox", "leave_screen"])
async def test_back_or_leaving_before_the_restore_leaves_nothing_to_open(
    numbers: list[UUID], act: str
) -> None:
    state = await _open_with_draft(numbers)
    _at(state, f"tab=mensajes&cuenta={MINE}&chat={OTHER_THREAD}")
    state.follow_address(state.router.url.query_parameters)
    getattr(WhatsAppChatsState, act).fn(state)
    assert await WhatsAppChatsState.restore_inbox_address.fn(state) is None  # type: ignore[attr-defined]
    assert state.opening_thread_id == ""
    if act == "leave_screen":
        assert state.open_thread_id == THREAD and state.draft_text == "Ya casi"


async def test_the_next_entry_restores_the_chat_of_its_address_again(
    numbers: list[UUID],
) -> None:
    state = WhatsAppChatsState()
    WhatsAppChatsState.back_to_inbox.fn(state)  # type: ignore[attr-defined]
    _at(state, f"tab=mensajes&cuenta={MINE}&chat={THREAD}")
    state.follow_address(state.router.url.query_parameters)
    spec = await WhatsAppChatsState.restore_inbox_address.fn(state)  # type: ignore[attr-defined]
    assert spec is WhatsAppChatsState.open_pending
    await _drain(WhatsAppChatsState.open_pending.fn(state))  # type: ignore[attr-defined]
    assert state.open_thread_id == THREAD
