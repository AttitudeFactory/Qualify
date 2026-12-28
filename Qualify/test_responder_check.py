"""m-25418623: before Instagram's first check nothing says «Al día», and with nothing
connected «Quién te espera» is not shown. Offline, with fakes."""

from __future__ import annotations

import inspect
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.attention import PendingCounts
from qualify_api.conversations.repository import MemoryConversationRepository, SyncCheck

from . import inbox_list_provider, responder_provider, responder_state
from .chat_row_vm import CHANNEL_INSTAGRAM, CHANNEL_WHATSAPP
from .conversations_page import _instagram_tools
from .inbox_list_page import _body, _empty
from .inbox_list_vm import (
    ALL_CHANNELS,
    CHECK_BLOCKED,
    CHECK_CHECKED,
    CHECK_NONE,
    CHECK_UNCHECKED,
    EMPTY_WAIT_ACTION,
    FILTER_ALL,
    FILTER_AWAITING,
    FILTER_CLOSED,
    FILTER_EXPIRED,
    FILTER_PAYMENT,
    NOTHING_CONNECTED_HREF,
    empty_for,
)
from .inbox_page import _reel_summary_card
from .leads_page import _empty_state, leads_tab
from .responder_page import _who_is_waiting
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


@pytest.mark.parametrize("check", [CHECK_UNCHECKED, CHECK_BLOCKED])
def test_unchecked_never_says_al_dia(check: str) -> None:
    assert _badges(PendingCounts(), check) == [
        ("Sin revisar", "neutral", "clock"),
        ("Nadie espera", "neutral", ""),
        ("Nadie espera", "neutral", ""),
        ("Nadie espera", "neutral", ""),
    ]
    assert not all_clear(PendingCounts(), check)
    some = PendingCounts(messages=1, whatsapp=2)
    labels = [r.count_label for r in count_rows(some, check)]
    assert labels == ["1 espera", "Nadie espera", "Nadie espera", "2 esperan"]
    assert "Al día" not in labels


def _account(connection_id: str, *, degraded: bool = False, dms: bool = True) -> SimpleNamespace:
    return SimpleNamespace(connection_id=connection_id, is_degraded=degraded, can_manage_dms=dms)


@pytest.mark.parametrize(
    ("accounts", "checked", "whatsapp", "expected"),
    [
        ((), {}, False, CHECK_NONE),
        ((), {}, True, CHECK_CHECKED),
        ((_account(_A),), {}, False, CHECK_UNCHECKED),
        ((_account(_A),), {_A: False}, True, CHECK_UNCHECKED),
        ((_account(_A), _account(_B)), {_B: True}, False, CHECK_UNCHECKED),
        ((_account(_A), _account(_B)), {_A: True, _B: True}, False, CHECK_CHECKED),
        ((_account(_A), _account(_B, degraded=True)), {_A: True}, False, CHECK_CHECKED),
        ((_account(_A), _account(_B, dms=False)), {_A: True}, False, CHECK_CHECKED),
        ((_account(_A, degraded=True),), {}, True, CHECK_BLOCKED),
        ((_account(_A, dms=False),), {}, False, CHECK_BLOCKED),
        ((_account(_A, degraded=True),), {_A: True}, False, CHECK_CHECKED),
        ((_account(_A),), {_A: SyncCheck(False, "access_disabled")}, False, CHECK_BLOCKED),
        ((_account(_A),), {_A: SyncCheck(False, "permission_missing")}, False, CHECK_BLOCKED),
        ((_account(_A),), {_A: SyncCheck(False, "auth_expired")}, False, CHECK_BLOCKED),
        (
            (_account(_A), _account(_B)),
            {_A: SyncCheck(False, "access_disabled"), _B: True},
            False,
            CHECK_CHECKED,
        ),
    ],
    ids=[
        "nothing",
        "whatsapp-only",
        "no-row",
        "not-checked",
        "one-of-two",
        "both",
        "degraded-ignored",
        "no-permission-ignored",
        "blocked-degraded",
        "blocked-no-permission",
        "blocked-but-checked",
        "access-disabled",
        "access-permission-missing",
        "access-auth-expired",
        "disabled-ignored",
    ],
)
def test_check_state(
    monkeypatch: pytest.MonkeyPatch,
    accounts: tuple[SimpleNamespace, ...],
    checked: dict[str, bool | SyncCheck],
    whatsapp: bool,
    expected: str,
) -> None:
    reads: list[UUID] = []

    def read(tenant_id: UUID) -> dict[UUID, SyncCheck]:
        reads.append(tenant_id)
        return {
            UUID(k): v if isinstance(v, SyncCheck) else SyncCheck(v, "ok")
            for k, v in checked.items()
        }

    gateway = SimpleNamespace(accounts=lambda _t: list(accounts), sync_checks=read)
    monkeypatch.setattr(inbox_list_provider, "conversations_gateway", lambda: gateway)
    monkeypatch.setattr(inbox_list_provider, "numbers", lambda _t: ("number",) if whatsapp else ())
    assert inbox_list_provider.check_state(_TENANT) == expected
    assert len(reads) == (1 if accounts else 0)  # one read however many accounts


@pytest.mark.parametrize("threads", [False, True])
def test_a_failed_first_attempt_counts_only_with_threads(threads: bool) -> None:
    repo = MemoryConversationRepository()
    failed, fine, unfinished = UUID(_A), UUID(_B), UUID(int=12)
    for connection, status in ((failed, "failed"), (fine, "ok")):
        repo.sync_finished(
            tenant_id=_TENANT,
            connection_id=connection,
            channel="dm",
            now=_DONE,
            status=status,
            error=None,
            cursor=None,
        )
    repo.sync_started(tenant_id=_TENANT, connection_id=unfinished, channel="dm", now=_DONE)
    if threads:
        repo.upsert_thread(
            tenant_id=_TENANT, connection_id=failed, channel="dm", counterpart_external_id="x"
        )
    assert repo.sync_checks(tenant_id=_TENANT, channel="dm") == {
        failed: SyncCheck(threads, "unknown"),
        fine: SyncCheck(True, "unknown"),
        unfinished: SyncCheck(False, "unknown"),
    }
    assert repo.sync_checks(tenant_id=UUID(int=2), channel="dm") == {}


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


def test_a_blocked_empty_list_points_to_the_notice_above() -> None:
    vm = empty_for(FILTER_AWAITING, [CHANNEL_INSTAGRAM], ALL_CHANNELS, CHECK_BLOCKED)
    assert (vm.title, vm.body, vm.action) == (
        "Todavía no revisamos tus mensajes",
        "Sigue el aviso de arriba para verlos aquí.",
        EMPTY_WAIT_ACTION,
    )


# --- the screens' conditions, as rendered ------------------------------------------------


def _js(value: str) -> str:
    """A rendered condition without the states' long prefixes."""
    return re.sub(r"reflex___\w+\.(\w+?)_rx_state_", r"\1", value)


def _conds(node: Any) -> Iterator[tuple[str, str, str]]:
    """Every `rx.cond` under `node`: (condition, true branch, false branch)."""
    if isinstance(node, dict):
        if "cond_state" in node:
            yield (
                _js(node["cond_state"]),
                _js(str(node["true_value"])),
                _js(str(node["false_value"])),
            )
        for child in node.values():
            yield from _conds(child)
    elif isinstance(node, list | tuple):
        for child in node:
            yield from _conds(child)


def _branches(component: Any, condition: str) -> tuple[str, str]:
    found = [(t, f) for c, t, f in _conds(component.render()) if c == condition]
    assert found, [c for c, _t, _f in _conds(component.render())]
    return found[0]


_EMPTY_BRANCH = "{'name': 'Fragment', 'props': [], 'children': []}"


def test_the_waiting_block_hides_on_the_phone_and_with_nothing_connected() -> None:
    block = _who_is_waiting()
    condition, hidden, _shown = next(_conds(block.render()))
    assert condition.startswith("pyOr(nothing_connected, ") and hidden == _EMPTY_BRANCH
    with_tab, without_tab = _branches(block, "has_tab_param")
    hide = '(min-width: 0)"] : ({ ["display"] : "none" })'
    show = '(min-width: 48em)"] : ({ ["display"] : "block" })'
    assert hide in with_tab and show in with_tab
    assert '["display"] : "none"' not in without_tab


def test_the_list_shows_the_connect_state_only_with_nothing_connected() -> None:
    connect, other = _branches(_body(), "nothing_connected")
    link = f'to:"{NOTHING_CONNECTED_HREF}"'
    assert link in connect and link not in other


def test_the_empty_list_has_a_wait_case_with_no_button() -> None:
    cases = dict(
        (keys[0], str(body))
        for node in _walk(_empty().render())
        for keys, body in node.get("match_cases", [])
    )
    assert "LucideClock" in cases['"wait"']
    assert "RadixThemesButton" not in cases['"wait"']


def _walk(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list | tuple):
        for child in node:
            yield from _walk(child)


def test_the_never_checked_banner_is_not_said_twice() -> None:
    said = (
        'pyAnd((conversations_state.access?.["kind"]?.valueOf?.() === '
        '"never_synced"?.valueOf?.()), () => (inbox_list_state.unchecked_empty))'
    )
    said = said.replace("conversations_state.", "").replace("inbox_list_state.", "")
    tools = _instagram_tools()
    hidden, banner = _branches(tools, said)
    assert hidden == _EMPTY_BRANCH and banner != _EMPTY_BRANCH
    assert next(_conds(tools.render()))[0] == (
        f"pyAnd(has_accounts, () => (pyOr(has_many_accounts, () => "
        f"(pyAnd(show_access_banner, () => (!({said})))))))"
    )


def test_the_leads_empty_state_leads_to_the_forms() -> None:
    rendered = str(_empty_state().render())
    assert "/promotions/forms" in rendered and "Ver formularios de anuncios" in rendered
    assert "Ir a Por responder" not in rendered
    hidden, link = _branches(leads_tab(), "pyAnd(show_empty_state, () => (!(has_form_link)))")
    assert hidden == _EMPTY_BRANCH and "/promotions/forms" in link


def test_one_comment_is_singular() -> None:
    source = inspect.getsource(_reel_summary_card)
    assert "reel.total == 1" in source and '"1 comentario",' in source
