"""m-24842963 (NAV-6, N11): the menu's pending counters and the tab's «(N)».

Offline: the pure rules (`pending_vm`), the throttle, the provider seam, and that the
menu, the logout and every counting action are wired to the counter.
"""

from __future__ import annotations

import inspect
import json
import shutil
import subprocess
from types import SimpleNamespace
from uuid import uuid4

import pytest
from qualify_api.attention import PendingCounts
from qualify_api.creative import fsm as draft_fsm
from qualify_api.planner.post_reader import ApprovalStatus, PostSummary

from Qualify import inbox_list_provider, pending_provider, pending_state
from Qualify.pending_state import ATTENTION_TTL_S, PUBLICATIONS_TTL_S, PendingState, due
from Qualify.pending_vm import (
    BADGE_CAP,
    FORGET_TITLE_BUSINESS_JS,
    MenuCounts,
    badge_text,
    clamp,
    count_to_approve,
    entry_aria_label,
    more_button_aria_label,
    title_prefix,
    title_script,
    titled,
)
from Qualify.responder_state import ResponderState
from Qualify.ui import layout

# -- the badge ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("count", "text"),
    [(0, ""), (-3, ""), (1, "1"), (12, "12"), (BADGE_CAP, "99"), (BADGE_CAP + 1, "99+")],
)
def test_badge_shows_nothing_at_zero_and_caps_long_numbers(count: int, text: str) -> None:
    assert badge_text(count) == text


def test_unreadable_counts_read_as_zero() -> None:
    assert clamp(None) == 0
    assert clamp("x") == 0
    assert clamp("4") == 4


def test_the_total_counts_whatsapp_once() -> None:
    # WhatsApp chats are inside «Por responder» (ATENDER-1's single count); since
    # m-25029799 no other entry carries them.
    counts = MenuCounts(respond=5, approve=3, schedule=1)
    assert counts.total == 9
    assert not hasattr(counts, "whatsapp")
    assert MenuCounts().total == 0


# -- the tab title --------------------------------------------------------------------


def test_title_starts_with_the_count_when_something_waits() -> None:
    assert titled("Qualify · Por aprobar", 3) == "(3) Qualify · Por aprobar"
    assert titled("Qualify · Por aprobar", 0) == "Qualify · Por aprobar"
    assert title_prefix(150) == "(99+) "


def test_title_never_stacks_two_prefixes() -> None:
    assert titled("(3) Qualify · Tu semana", 5) == "(5) Qualify · Tu semana"
    assert titled("(99+) Qualify · Tu semana", 0) == "Qualify · Tu semana"
    # A title that merely starts with a parenthesis is left alone.
    assert titled("(Borrador) Qualify", 0) == "(Borrador) Qualify"


def test_title_script_carries_only_an_int() -> None:
    script = title_script(7)
    assert script.rstrip().endswith("})(7);")
    assert "document.title" in script and "MutationObserver" in script
    assert title_script(-2).rstrip().endswith("})(0);")
    # The browser regex strips the same prefix `titled` strips.
    assert "/^\\(\\d+\\+?\\) /" in script


def test_the_tab_title_names_the_business_first() -> None:
    """ADR 43 A9: two tabs on two businesses are told apart in the tab bar."""
    assert titled("Qualify · Inicio", 0, "Bianki") == "Bianki · Inicio · Qualify"
    assert titled("(2) Qualify · Inicio", 3, "Bianki") == "(3) Bianki · Inicio · Qualify"
    assert titled("Qualify · Inicio", 0) == "Qualify · Inicio"  # no session
    # a title already rewritten is not rewritten twice
    assert titled("Bianki · Inicio · Qualify", 0, "Bianki") == "Bianki · Inicio · Qualify"


def test_the_business_name_enters_the_script_only_as_a_json_string() -> None:
    script = title_script(1, 'Pan "y" </script>')
    assert script.startswith('window.__qBusiness = "Pan \\"y\\" </script>";')
    assert title_script(1).startswith('window.__qBusiness = "";')


_NODE = shutil.which("node")

#: A document whose <title> wakes the observer, as the browser's does.
_FAKE_DOM = """
let observer = null, title = %s;
const window = globalThis;
globalThis.document = {
  head: {},
  get title() { return title; },
  set title(value) { title = value; if (observer) observer(); },
};
class MutationObserver { constructor(cb) { this.cb = cb; } observe() { observer = this.cb; } }
"""


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
@pytest.mark.parametrize(
    ("before", "business", "total", "after"),
    [
        ("Qualify · Inicio", "Bianki", 3, "Qualify · Inicio"),
        ("Qualify · Inicio", "Bianki", 0, "Qualify · Inicio"),
        ("Qualify · Inicio", "", 2, "Qualify · Inicio"),
        ("Otra página", "Bianki", 1, "Otra página"),  # no prefix of that business
    ],
)
def test_ending_a_session_undoes_the_written_title(
    before: str, business: str, total: int, after: str
) -> None:
    assert _NODE is not None
    script = "\n".join(
        [
            _FAKE_DOM % json.dumps(before),
            title_script(total, business),
            FORGET_TITLE_BUSINESS_JS,
            "observer();",  # a later mutation must not bring the count or the name back
            "console.log(JSON.stringify([title, window.__qBusiness, window.__qPending]));",
        ]
    )
    run = subprocess.run(
        [_NODE, "-e", script], capture_output=True, text=True, timeout=30, check=True
    )
    assert json.loads(run.stdout) == [after, "", 0]


# -- what «Por aprobar» counts ----------------------------------------------------------


def _post(approval: ApprovalStatus, *, publishable: bool = True, failed: bool = False):
    return PostSummary(
        post_id=uuid4(),
        brand_id=uuid4(),
        title="x",
        approval=approval,
        is_publishable=publishable,
        lifecycle_status=draft_fsm.FAILED if failed else "",
    )


def test_por_aprobar_counts_only_publications_waiting_for_approval() -> None:
    posts = [
        _post(ApprovalStatus.PENDING),
        _post(ApprovalStatus.PENDING, publishable=False),
        _post(ApprovalStatus.APPROVED, publishable=False),  # approved: not the owner's turn
        _post(ApprovalStatus.APPROVED),
        _post(ApprovalStatus.NOT_READY),
        _post(ApprovalStatus.REJECTED),
        _post(ApprovalStatus.PENDING, failed=True),  # generation failed → discarded
    ]
    assert count_to_approve(posts) == 2


# -- the provider ---------------------------------------------------------------------


def test_no_brand_means_nothing_to_approve_or_schedule(monkeypatch) -> None:
    monkeypatch.setattr(pending_provider, "default_brand_id", lambda _t: None)
    called: list[str] = []
    monkeypatch.setattr(
        pending_provider, "production_planner_service", lambda: called.append("svc")
    )
    assert pending_provider.read_publications(uuid4()) == pending_provider.PublicationCounts()
    assert called == []


def test_publication_counts_come_from_the_planner(monkeypatch) -> None:
    tenant, brand = uuid4(), uuid4()

    class _Service:
        def list_posts(self, *, tenant_id, brand_id):
            assert (tenant_id, brand_id) == (tenant, brand)
            return [_post(ApprovalStatus.PENDING), _post(ApprovalStatus.APPROVED)]

        def list_unscheduled(self, *, tenant_id, brand_id):
            assert (tenant_id, brand_id) == (tenant, brand)
            return ["a", "b", "c"]

    monkeypatch.setattr(pending_provider, "default_brand_id", lambda _t: brand)
    monkeypatch.setattr(pending_provider, "production_planner_service", _Service)
    counts = pending_provider.read_publications(tenant)
    assert (counts.approve, counts.schedule) == (1, 3)


def test_who_waits_is_atender_ones_single_count(monkeypatch) -> None:
    tenant = uuid4()
    seen: list = []

    def fake(tenant_id):
        seen.append(tenant_id)
        return PendingCounts(messages=1, whatsapp=2)

    monkeypatch.setattr(pending_provider, "pending_counts", fake)
    assert pending_provider.read_attention(tenant).total == 3
    assert seen == [tenant]


# -- the throttle ---------------------------------------------------------------------


def test_a_count_is_read_when_due_or_forced() -> None:
    now = 1_000.0
    assert due(0.0, ATTENTION_TTL_S, now, force=False)  # never read
    assert not due(now - 5, ATTENTION_TTL_S, now, force=False)
    assert due(now - ATTENTION_TTL_S, ATTENTION_TTL_S, now, force=False)
    assert due(now - 1, PUBLICATIONS_TTL_S, now, force=True)  # after an action


@pytest.mark.parametrize(
    ("check", "tab", "reads"),
    [
        ("unchecked", "comentarios", 1),
        ("blocked", "comentarios", 1),
        ("checked", "comentarios", 0),
        ("none", "comentarios", 0),
        ("unchecked", "mensajes", 0),
    ],
)
async def test_off_mensajes_the_poll_re_reads_the_check_until_checked(
    monkeypatch: pytest.MonkeyPatch, check: str, tab: str, reads: int
) -> None:
    """m-25418623."""
    responder = ResponderState()
    responder._check, responder.active_tab = check, tab
    responder.apply_counts(PendingCounts())
    seen: list[object] = []
    monkeypatch.setattr(inbox_list_provider, "check_state", lambda t: seen.append(t) or "checked")
    monkeypatch.setattr(pending_state, "read_attention", lambda _t: PendingCounts())
    monkeypatch.setattr(pending_state, "read_publications", lambda _t: None)

    async def no_sound(state: object, tenant_id: object) -> None:
        return None

    auth = SimpleNamespace(session_tenant_id=str(uuid4()), business_name="Bianki")

    async def get_state(self: object, cls: type) -> object:
        return responder if cls is ResponderState else auth

    monkeypatch.setattr(pending_state, "message_sound_check", no_sound)
    monkeypatch.setattr(PendingState, "get_state", get_state)
    async for _event in PendingState()._refresh(force=True):
        pass
    assert len(seen) == reads
    assert responder._check == ("checked" if reads else check)


def test_bookkeeping_stays_on_the_server() -> None:
    sent_to_browser = set(PendingState.vars)
    assert {"respond", "approve", "schedule"} <= sent_to_browser
    assert "whatsapp" not in sent_to_browser  # m-25029799: no WhatsApp entry badge
    assert not {"_attention_at", "_publications_at", "_busy_since", "_again"} & sent_to_browser


# -- the menu -------------------------------------------------------------------------


def test_each_counted_entry_is_a_real_menu_entry() -> None:
    labels = {label for label, _icon, _route, enabled in layout.NAV_ITEMS if enabled}
    assert set(layout.NAV_COUNTERS) == {"Por responder", "Por aprobar", "Tu semana"}
    assert set(layout.NAV_COUNTERS) <= labels


def test_counted_entry_renders_a_warn_badge_only_above_zero() -> None:
    assert layout._count_badge("Galería") is None
    rendered = str(layout._count_badge("Por aprobar").render())
    assert "approve_badge" in rendered
    assert "cond_state" in rendered  # nothing rendered when the badge text is empty


def test_the_rail_refreshes_on_every_screen_and_on_a_heartbeat() -> None:
    rail = layout.sidebar()
    assert "on_shell_mount" in str(rail.event_triggers["on_mount"])
    assert "pending_state.tick" in str(rail.render())


# -- wiring: logout and every action that changes a count -----------------------------


def test_logout_resets_the_counts() -> None:
    from Qualify.auth_state import business_state_classes

    assert "PendingState" in {cls.__name__ for cls in business_state_classes()}


@pytest.mark.parametrize(
    ("module", "state", "handlers"),
    [
        ("Qualify.conversations_state", "ConversationsState", ["_reply_once"]),
        ("Qualify.replies_state", "RepliesState", ["_decide_and_send", "discard_draft"]),
        ("Qualify.followups_state", "FollowupsState", ["approve", "discard"]),
        ("Qualify.whatsapp_chats_state", "WhatsAppChatsState", ["_send_once"]),
        ("Qualify.gallery_state", "GalleryState", ["quick_approve", "confirm_reject_post"]),
        ("Qualify.creative_state", "CreativeState", ["approve_selected", "reject_current"]),
        ("Qualify.conversations_state", "ConversationsState", ["load_conversation"]),
        ("Qualify.planner_state", "PlannerState", ["submit_form", "confirm_cancel"]),
    ],
)
def test_counting_actions_refresh_the_menu(module: str, state: str, handlers: list[str]) -> None:
    import importlib

    cls = getattr(importlib.import_module(module), state)
    for name in handlers:
        member = cls.__dict__.get(name) or getattr(cls, name)
        fn = getattr(member, "fn", member)
        assert "PendingState.refresh_now" in inspect.getsource(fn), f"{state}.{name}"


# -- UX review (m-24842963): the number never goes alone, and the phone sees it ---------


@pytest.mark.parametrize(
    ("label", "count", "spoken"),
    [
        ("Por responder", 0, "Por responder"),
        ("Por responder", 1, "Por responder: 1 persona espera tu respuesta"),
        ("Por responder", 3, "Por responder: 3 personas esperan tu respuesta"),
        ("WhatsApp", 2, "WhatsApp"),  # m-25029799: it counts nothing any more
        ("Por aprobar", 1, "Por aprobar: 1 publicación espera tu aprobación"),
        ("Por aprobar", 4, "Por aprobar: 4 publicaciones esperan tu aprobación"),
        ("Tu semana", 1, "Tu semana: 1 publicación aprobada sin día"),
        ("Tu semana", 2, "Tu semana: 2 publicaciones aprobadas sin día"),
        ("Tu semana", 150, "Tu semana: 99+ publicaciones aprobadas sin día"),
        ("Galería", 5, "Galería"),
    ],
)
def test_each_count_is_spoken_with_what_it_counts(label: str, count: int, spoken: str) -> None:
    assert entry_aria_label(label, count) == spoken


def test_the_phone_more_button_says_how_much_waits_inside() -> None:
    # m-24842964 (NAV-7): «Más» on the bottom bar replaced the ☰ button; it counts
    # only what waits behind the drawer and is not on the bar (Por aprobar): WhatsApp
    # chats are already inside «Por responder», so they are never counted twice.
    assert more_button_aria_label(0) == "Más: abrir el menú"
    assert more_button_aria_label(1) == "Más: abrir el menú. 1 publicación por aprobar"
    assert more_button_aria_label(5) == "Más: abrir el menú. 5 publicaciones por aprobar"
    assert MenuCounts(respond=4, approve=2, schedule=3).more == 2
    assert MenuCounts(respond=3).more == 0
    rendered = str(layout._bottom_bar().render())
    assert "more_badge" in rendered and "more_aria" in rendered
    assert "q-menu-count" in rendered


def test_only_people_waiting_are_shown_in_the_warning_tone() -> None:
    tones = {label: tone for label, (_text, tone, _aria) in layout.NAV_COUNTERS.items()}
    assert tones == {
        "Por responder": "warn",
        "Por aprobar": "neutral",
        "Tu semana": "neutral",
    }


def test_counted_entries_carry_their_spoken_name() -> None:
    rendered = str(layout._nav_item("Por aprobar", "check", "/gallery", True).render())
    assert "approve_aria" in rendered
    plain = str(layout._nav_item("Galería", "images", "/catalog", True).render())
    assert "_aria" not in plain
