"""m-25418623: before Instagram's first check nothing says «Al día», and with nothing
connected «Quién te espera» is not shown. Offline, with fakes."""

from __future__ import annotations

import inspect
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.attention import PendingCounts

from . import inbox_list_provider, responder_provider, responder_state
from .chat_row_vm import CHANNEL_INSTAGRAM, CHANNEL_WHATSAPP
from .inbox_list_vm import (
    ALL_CHANNELS,
    CHECK_CHECKED,
    CHECK_NONE,
    CHECK_UNCHECKED,
    EMPTY_WAIT_ACTION,
    FILTER_ALL,
    FILTER_AWAITING,
    FILTER_CLOSED,
    FILTER_EXPIRED,
    FILTER_PAYMENT,
    empty_for,
)
from .inbox_page import _reel_summary_card
from .leads_page import _empty_state, leads_tab
from .responder_state import ResponderState
from .responder_vm import all_clear, count_rows

_TENANT = UUID(int=1)
_A, _B = str(UUID(int=10)), str(UUID(int=11))
_DONE = datetime(2026, 12, 28, tzinfo=UTC)


def _badges(counts: PendingCounts, check: str) -> list[tuple[str, str, str]]:
    return [(r.count_label, r.tone, r.badge_icon) for r in count_rows(counts, check)]


@pytest.mark.parametrize("check", [CHECK_CHECKED, CHECK_NONE])
def test_checked_and_none_keep_the_usual_words(check: str) -> None:
    assert _badges(PendingCounts(), check) == [("Al día", "ok", "check")] * 4
    assert all_clear(PendingCounts(), check)


def test_unchecked_never_says_al_dia() -> None:
    assert _badges(PendingCounts(), CHECK_UNCHECKED) == [
        ("Sin revisar", "neutral", "clock"),
        ("Nadie espera", "neutral", ""),
        ("Nadie espera", "neutral", ""),
        ("Nadie espera", "neutral", ""),
    ]
    assert not all_clear(PendingCounts(), CHECK_UNCHECKED)
    some = PendingCounts(messages=1, whatsapp=2)
    labels = [r.count_label for r in count_rows(some, CHECK_UNCHECKED)]
    assert labels == ["1 espera", "Nadie espera", "Nadie espera", "2 esperan"]
    assert "Al día" not in labels


@pytest.mark.parametrize(
    ("accounts", "finished", "whatsapp", "expected"),
    [
        ((), {}, False, CHECK_NONE),
        ((), {}, True, CHECK_CHECKED),
        ((_A,), {}, False, CHECK_UNCHECKED),
        ((_A,), {_A: None}, True, CHECK_UNCHECKED),
        ((_A, _B), {_B: _DONE}, False, CHECK_CHECKED),
    ],
    ids=["nothing", "whatsapp-only", "no-row", "unfinished", "one-of-two"],
)
def test_check_state(
    monkeypatch: pytest.MonkeyPatch,
    accounts: tuple[str, ...],
    finished: dict[str, datetime | None],
    whatsapp: bool,
    expected: str,
) -> None:
    def access(tenant_id: UUID, connection_id: UUID) -> Any:
        key = str(connection_id)
        return SimpleNamespace(last_sync_finished_at=finished[key]) if key in finished else None

    gateway = SimpleNamespace(
        accounts=lambda _t: [SimpleNamespace(connection_id=a) for a in accounts],
        access=access,
    )
    monkeypatch.setattr(inbox_list_provider, "conversations_gateway", lambda: gateway)
    monkeypatch.setattr(inbox_list_provider, "numbers", lambda _t: ("number",) if whatsapp else ())
    assert inbox_list_provider.check_state(_TENANT) == expected


def test_the_entry_read_checks_before_counting(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        responder_provider, "check_state", lambda _t: calls.append("check") or CHECK_NONE
    )
    monkeypatch.setattr(
        responder_provider, "counts_for", lambda _t: calls.append("counts") or PendingCounts()
    )
    assert responder_provider.entry_for(_TENANT) == (PendingCounts(), CHECK_NONE)
    assert calls == ["check", "counts"]


@pytest.mark.parametrize("filter_key", [FILTER_AWAITING, FILTER_ALL])
@pytest.mark.parametrize("channel", [ALL_CHANNELS, CHANNEL_INSTAGRAM])
def test_the_empty_list_says_it_was_not_checked(filter_key: str, channel: str) -> None:
    vm = empty_for(filter_key, [CHANNEL_INSTAGRAM], channel, CHECK_UNCHECKED)
    assert (vm.title, vm.body, vm.action) == (
        "Todavía no revisamos tus mensajes",
        "Apenas los revisemos, aparecen aquí.",
        EMPTY_WAIT_ACTION,
    )


@pytest.mark.parametrize(
    ("filter_key", "channel"),
    [
        (FILTER_AWAITING, CHANNEL_WHATSAPP),
        (FILTER_ALL, CHANNEL_WHATSAPP),
        (FILTER_CLOSED, ALL_CHANNELS),
        (FILTER_EXPIRED, ALL_CHANNELS),
        (FILTER_PAYMENT, ALL_CHANNELS),
    ],
)
def test_the_other_views_keep_their_words(filter_key: str, channel: str) -> None:
    connected = [CHANNEL_INSTAGRAM, CHANNEL_WHATSAPP]
    assert empty_for(filter_key, connected, channel, CHECK_UNCHECKED) == empty_for(
        filter_key, connected, channel
    )


@pytest.mark.parametrize("check", [CHECK_NONE, CHECK_UNCHECKED])
async def test_load_counts_paints_the_check_with_the_figures(
    monkeypatch: pytest.MonkeyPatch, check: str
) -> None:
    monkeypatch.setattr(responder_state, "entry_for", lambda _t: (PendingCounts(), check))

    async def get_state(self: Any, cls: Any) -> Any:
        return SimpleNamespace(session_tenant_id=str(_TENANT))

    monkeypatch.setattr(ResponderState, "get_state", get_state)
    state = ResponderState()
    await ResponderState.load_counts.fn(state)  # type: ignore[attr-defined]
    assert state.counts_loaded and state.counts_error == ""
    assert state.nothing_connected == (check == CHECK_NONE)
    assert state.is_all_clear == (check == CHECK_NONE)  # NONE hides the whole block
    first = state.rows[0].count_label
    assert first == ("Sin revisar" if check == CHECK_UNCHECKED else "Al día")
    # A later figure keeps the stored check; a fresh check replaces it.
    state.merge_counts(whatsapp=0)
    assert state.rows[0].count_label == first
    state.merge_counts(check=CHECK_CHECKED)
    assert state.rows[0].count_label == "Al día" and not state.nothing_connected


def test_the_waiting_block_is_hidden_with_nothing_connected() -> None:
    from .responder_page import _who_is_waiting

    assert "nothing_connected" in str(_who_is_waiting().render())


def test_the_leads_empty_state_leads_to_the_forms() -> None:
    rendered = str(_empty_state().render())
    assert "/promotions/forms" in rendered and "Ver formularios de anuncios" in rendered
    assert "Ir a Por responder" not in rendered
    tab = str(leads_tab().render())
    assert "has_form_link" in tab and "show_empty_state" in tab


def test_one_comment_is_singular() -> None:
    source = inspect.getsource(_reel_summary_card)
    assert "reel.total == 1" in source and '"1 comentario",' in source
