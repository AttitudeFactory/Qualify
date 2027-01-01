"""QUA-118 Phase 4: the POST gallery (`/drafts`) — derived states on the shared card
view-model, filters, the gallery state, and the calendar's drag & drop. No Reflex
runtime beyond state objects, no database."""

from __future__ import annotations

import ast
import inspect
import json
import re
import textwrap
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from qualify_api.planner.gallery import GalleryState as DerivedState
from qualify_api.planner.post_reader import ApprovalStatus, PostSummary
from qualify_api.planner.publishable import REASON_TEXT, UnpublishableReason

from . import planner_provider
from .gallery_state import GalleryState
from .pending_state import PendingState
from .pending_vm import count_to_approve
from .planner_state import MODE_ASSIGN, PlannerState
from .planner_vm import (
    CARD_ACTION_PLANNER,
    CARD_ACTION_REVIEW,
    CARD_ACTION_SCHEDULE,
    CARD_ACTION_VIEW,
    CARD_ACTION_WAIT,
    CARD_STATES,
    GALLERY_FILTER_ALL,
    GALLERY_LABELS,
    GALLERY_STATE_FILTERS,
    STEP_WHEN,
    CategoryOptionVM,
    ConnectionChoiceVM,
    build_post_option,
    can_schedule_again,
    card_state,
    category_options,
    filter_posts,
    gallery_filter_from_param,
    history_help,
    history_word,
    is_pending_card,
)


def _post(post_id: str, *, state: str = "schedulable", category: str = "galeria", **kw: object):
    params: dict[str, object] = {
        "post_id": post_id,
        "title": "Promo " + post_id,
        "caption_excerpt": "",
        "thumbnail_url": "",
        "category": category,
        "approval": "approved" if state in ("schedulable", "used") else "pending",
        "detail_href": "/drafts/" + post_id,
        "is_publishable": state in ("schedulable", "used"),
        "unpublishable_reason": "",
        "gallery_state": state,
    }
    params.update(kw)
    return build_post_option(**params)  # type: ignore[arg-type]


def test_gallery_distinguishes_video_creation_types_even_when_a_video_failed() -> None:
    state = GalleryState()
    state.posts = [
        _post("human", content_kind="avatar_video"),
        _post("animated", content_kind="animated_avatar_video"),
        _post("clip", content_kind="clip", state="needs_action", lifecycle_status="failed"),
    ]
    assert [p.content_kind_label for p in state.posts] == [
        "Video con avatar humano",
        "Video con avatar animado",
        "Clip",
    ]
    # m-24986801: the two ready ones are approved — they live in «Aprobados»; the
    # not-yet-approved clip waits for review in «Por aprobar»
    assert [p.post_id for p in state.visible] == ["clip"]
    assert [p.post_id for p in state.approved] == ["human", "animated"]
    state.set_content_kind_filter("clip")
    assert [p.post_id for p in state.visible] == ["clip"]
    assert state.state_counts["all"] == 1 and state.state_counts["review"] == 1
    assert state.is_filtered
    state.set_state_filter("drafting")
    assert state.visible == []  # type and state both apply
    state.clear_filters()
    assert len(state.visible) == 1 and not state.is_filtered


# --- the card's derived state and history --------------------------------------------


def test_gallery_labels_are_the_six_post_states_and_none_of_the_event_words() -> None:
    assert {s.value for s in DerivedState} == set(GALLERY_LABELS)
    words = {label for label, _tone in GALLERY_LABELS.values()}
    assert words == {
        "Creándose",
        "Le falta algo",
        "Lista para programar",
        "Ya salió",
        "Descartada",
        "No salió",
    }
    assert words.isdisjoint({"Programado", "Pendiente", "Publicado", "Vencido", "Fallido"})
    # m-24842981: the filters are the card's states — «Por revisar» split out first
    assert [label for _value, label in GALLERY_STATE_FILTERS] == [
        "Por revisar",
        "Le falta algo",
        "Preparando el video final",
        "Lista para programar",
        "Programada",
        "Ya salió",
        "Descartada",
        "Creándose",
        "No salió",
    ]


def test_the_card_carries_state_word_tone_and_history_badges() -> None:
    post = _post("p1", state="schedulable", times_published=3, has_live_event=True)
    assert (post.gallery_label, post.gallery_tone) == ("Lista para programar", "ok")
    assert post.used_count == 3 and post.in_calendar is True
    used = _post("p2", state="used", times_published=1)
    assert (used.gallery_label, used.gallery_tone) == ("Ya salió", "info")
    draft = _post("p3", state="draft", approval="not_ready", is_publishable=False)
    assert (draft.gallery_label, draft.gallery_tone) == ("Creándose", "neutral")
    assert not draft.schedulable
    unknown = _post("p4", state="")
    assert (unknown.gallery_label, unknown.gallery_tone) == ("", "neutral")
    assert unknown.card_state == ""


# --- m-24842981 (CREAR-3): the state in words and ONE main button per card --------------


def test_each_card_state_has_its_words_and_its_one_main_button() -> None:
    cases = {
        "review": _post("a", state="needs_action", lifecycle_status="generated"),
        "missing": _post(
            "b", state="needs_action", approval="approved", lifecycle_status="approved"
        ),
        "ready": _post("c", state="schedulable"),
        "scheduled": _post("g", state="used", has_live_event=True),
        "used": _post("d", state="used", times_published=1),
        "discarded": _post("e", state="discarded", approval="rejected"),
        "drafting": _post("f", state="draft", approval="not_ready", lifecycle_status="drafting"),
        "failed": _post("h", state="failed", approval="not_ready", lifecycle_status="failed"),
    }
    seen = {
        key: (p.card_state, p.card_label, p.card_action, p.card_action_label)
        for key, p in cases.items()
    }
    assert seen == {
        "review": ("review", "Por revisar", CARD_ACTION_REVIEW, "Revisar"),
        "missing": ("missing", "Le falta algo", CARD_ACTION_REVIEW, "Ver qué falta"),
        "ready": ("ready", "Lista para programar", CARD_ACTION_SCHEDULE, "Elegir día y hora"),
        "scheduled": ("scheduled", "Programada", CARD_ACTION_PLANNER, "Ver en Tu semana"),
        "used": ("used", "Ya salió", CARD_ACTION_VIEW, "Ver"),
        "discarded": ("discarded", "Descartada", CARD_ACTION_VIEW, "Ver"),
        "drafting": ("drafting", "Creándose", CARD_ACTION_VIEW, "Ver"),
        "failed": ("failed", "No salió", CARD_ACTION_VIEW, "Ver qué pasó"),
    }
    # the drawer's pill prints the same words as the card
    assert cases["review"].gallery_label == "Por revisar"


def test_waiting_for_review_wins_over_what_else_is_missing() -> None:
    assert card_state("needs_action", waiting_review=True) == CARD_STATES["review"]
    assert card_state("needs_action", waiting_review=False) == CARD_STATES["missing"]
    assert card_state("schedulable", waiting_review=True) == CARD_STATES["ready"]
    assert card_state("nonsense", waiting_review=False) is None


def test_an_approved_publication_whose_final_is_being_made_waits_with_the_button_off() -> None:
    """Review 2026-10-24 (finding 8): approved, its video final still being made — the
    card says «Preparando el video final» and its one button says the same, disabled
    (the page renders CARD_ACTION_WAIT as a disabled button). A failed final stays «Le
    falta algo»: its page offers «Intentar de nuevo». Review still comes first."""
    assert (
        card_state("needs_action", waiting_review=False, final_rendering=True)
        == (CARD_STATES["preparing"])
    )
    assert (
        card_state("needs_action", waiting_review=True, final_rendering=True)
        == (CARD_STATES["review"])
    )
    post = _post(
        "w",
        state="needs_action",
        approval="approved",
        lifecycle_status="approved",
        final_rendering=True,
    )
    assert (post.card_state, post.card_label, post.card_action, post.card_action_label) == (
        "preparing",
        "Preparando el video final",
        CARD_ACTION_WAIT,
        "Preparando el video final",
    )
    assert post.gallery_label == "Preparando el video final"  # the drawer pill too


def test_the_gallery_card_disables_the_button_while_the_final_is_made() -> None:
    from . import creative_pages
    from .test_campaigns_ui import _PostVar

    rendered = str(creative_pages._gallery_card(_PostVar))
    assert CARD_ACTION_WAIT in rendered and "disabled:true" in rendered.replace(" ", "")


def test_the_gallery_asks_for_the_final_only_of_posts_held_by_a_preview(monkeypatch) -> None:
    """`load_gallery` reads the final's state (the final poll's light read) only for a
    post the gate holds as «still a preview», and a failed read leaves the card alone."""
    from types import SimpleNamespace
    from uuid import UUID

    from qualify_api.planner.post_reader import UnpublishableReason
    from qualify_api.planner.publishable import REASON_TEXT

    from . import planner_provider
    from .creative_vm import video_draft_vm

    pending = REASON_TEXT[UnpublishableReason.MEDIA_DRAFT_PENDING]
    asked: list[UUID] = []
    answers = {
        UUID(int=1): video_draft_vm("rendering", None),
        UUID(int=2): video_draft_vm("failed", None, "x", approved=True),
    }

    def fake_state(tenant_id, draft_id):  # noqa: ANN001, ANN202
        asked.append(draft_id)
        if draft_id == UUID(int=3):
            raise RuntimeError("db down")
        return answers.get(draft_id)

    monkeypatch.setattr(planner_provider, "final_video_state", fake_state)

    def post(n: int, reason: str = pending, outputs: tuple = ()):  # noqa: ANN202
        return SimpleNamespace(post_id=UUID(int=n), unpublishable_reason=reason, outputs=outputs)

    tenant = UUID(int=99)
    assert planner_provider._final_rendering(tenant, post(1)) is True
    assert planner_provider._final_rendering(tenant, post(2)) is False  # failed: «Le falta algo»
    assert planner_provider._final_rendering(tenant, post(3)) is False  # unreadable
    assert planner_provider._final_rendering(tenant, post(4, "Falta la foto.")) is False
    by_output = post(5, "", (SimpleNamespace(unpublishable_reason=pending),))
    answers[UUID(int=5)] = video_draft_vm("rendering", None)
    assert planner_provider._final_rendering(tenant, by_output) is True
    assert asked == [UUID(int=1), UUID(int=2), UUID(int=3), UUID(int=5)]


def test_on_the_calendar_but_never_out_is_programada_not_ya_salio() -> None:
    """UX review (m-24842981): a one-use publication already on the calendar for
    Thursday has not gone out — the card must not say «Ya salió»."""
    assert card_state("used", waiting_review=False, times_published=0) == CARD_STATES["scheduled"]
    assert card_state("used", waiting_review=False, times_published=1) == CARD_STATES["used"]
    post = _post("s", state="used", has_live_event=True)
    assert (post.card_label, post.card_action_label) == ("Programada", "Ver en Tu semana")
    assert post.gallery_label == "Programada"  # the drawer pill says the same


def test_history_word_and_its_visible_help() -> None:
    assert (history_word(0), history_help(0)) == (
        "Por probar",
        "Todavía no ha salido en tus redes: aún no sabemos si funciona.",
    )
    assert (history_word(1), history_help(1)) == (
        "Por probar",
        "Salió 1 vez en tus redes: aún no sabemos si funciona.",
    )
    assert (history_word(3), history_help(3)) == (
        "Ya probada",
        "Ya salió 3 veces en tus redes: puedes repetirla.",
    )
    post = _post("a", state="schedulable", times_published=3)
    assert (post.history_word, post.history_help) == (history_word(3), history_help(3))
    used = _post("b", state="used", times_published=2)
    assert used.history_word == "Ya probada"


def test_the_history_line_only_shows_where_it_helps_decide() -> None:
    """UX review (m-24842981): only ready and already-out cards say «Ya probada» /
    «Por probar»; review, missing, drafting, scheduled and discarded cards do not."""
    quiet = [
        _post("a", state="needs_action", lifecycle_status="generated"),
        _post("b", state="needs_action", approval="approved", lifecycle_status="approved"),
        _post("c", state="draft", approval="not_ready", lifecycle_status="drafting"),
        _post("d", state="used", has_live_event=True),
        _post("e", state="discarded", approval="rejected", times_published=4),
    ]
    assert [(p.history_word, p.history_help) for p in quiet] == [("", "")] * len(quiet)


def test_the_gallery_card_prints_no_cold_hot_or_evergreen_and_no_title_only_help() -> None:
    """m-24842981: no visible «Cold», «Hot» nor «evergreen» on «Por aprobar» and its
    publication page, and the help is not in a `title=` attribute."""
    import inspect

    from . import creative_pages

    sources = [
        inspect.getsource(fn)
        for fn in (
            creative_pages._gallery_state_badge,
            creative_pages._card_main_button,
            creative_pages._gallery_card,
            creative_pages._history_line,
            creative_pages.drafts_index,
        )
    ]
    strings = [
        node.value
        for src in sources
        for node in ast.walk(ast.parse(textwrap.dedent(src)))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    # "cold" / "hot" in lower case are the temperature keys (class names, comparisons)
    for s in strings:
        tokens = s.replace("·", " ").split()
        assert "Cold" not in tokens and "Hot" not in tokens, s
        assert "evergreen" not in s.lower(), s
        # UX review: the old metaphor's glyphs go too — the icon says what the word says
        assert s not in ("snowflake", "flame"), s
    for src in sources:
        tree = ast.parse(textwrap.dedent(src))
        assert not any(isinstance(k, ast.keyword) and k.arg == "title" for k in ast.walk(tree))
    words = {label for _key, label in GALLERY_STATE_FILTERS}
    words |= {s.action_label for s in CARD_STATES.values()}
    assert not any(w in " ".join(words) for w in ("Cold", "Hot", "evergreen", "POST"))


def test_the_media_label_names_medium_and_format() -> None:
    assert _post("a", category="reel", video_url="/r2media/x").media_label == "Video · Reel 9:16"
    assert _post("b", category="galeria").media_label == "Imagen · Carrusel 1:1"
    assert _post("c", category="story").media_label == "Imagen · Historia 9:16"
    assert _post("d", category="").media_label == "Imagen · Publicación 4:5"


# --- filters --------------------------------------------------------------------------


def test_filter_posts_by_state_and_category() -> None:
    posts = [
        _post("a", state="schedulable", category="reel"),
        _post("b", state="draft", category="galeria"),
        _post("c", state="used", category="reel", times_published=1),
        _post("d", state="discarded", category="story"),
    ]
    assert [p.post_id for p in filter_posts(posts, state=GALLERY_FILTER_ALL, category="")] == [
        "a",
        "b",
        "c",
        "d",
    ]
    assert [p.post_id for p in filter_posts(posts, state="used", category="all")] == ["c"]
    assert [p.post_id for p in filter_posts(posts, state="all", category="reel")] == ["a", "c"]
    assert [p.post_id for p in filter_posts(posts, state="drafting", category="reel")] == []
    assert category_options(posts) == [
        CategoryOptionVM(value="reel", label="Reel"),
        CategoryOptionVM(value="galeria", label="Carrusel"),
        CategoryOptionVM(value="story", label="Historia"),
    ]


def test_gallery_state_filters_count_and_clear() -> None:
    state = GalleryState()
    state.posts = [
        _post("a", state="needs_action", category="reel", lifecycle_status="generated"),
        _post("b", state="draft", category="galeria"),
        _post("c", state="needs_action", category="galeria", lifecycle_status="generated"),
        _post("d", state="schedulable", category="reel"),
        _post("e", state="discarded", category="reel"),
    ]
    # m-24986801: «Por aprobar» counts only what waits for the owner
    assert state.total_count == 3 and state.visible_count == 3 and not state.is_filtered
    assert state.state_counts["all"] == 3
    assert state.state_counts["review"] == 2 and state.state_counts["drafting"] == 1
    assert "ready" not in state.state_counts and "discarded" not in state.state_counts
    state.set_state_filter("review")
    state.set_category_filter("reel")
    assert [p.post_id for p in state.visible] == ["a"] and state.is_filtered
    state.set_state_filter("ready")  # an approved state is not a chip here → all
    assert state.state_filter == GALLERY_FILTER_ALL
    state.set_state_filter("nonsense")  # unknown → all
    assert state.state_filter == GALLERY_FILTER_ALL
    state.clear_filters()
    assert state.visible_count == 3 and not state.is_filtered


def test_assign_from_the_gallery_hands_the_post_to_the_planner_drawer() -> None:
    event = GalleryState().assign("p9")
    assert "/planner?post=p9" in str(event.args)


# --- drag & drop into a calendar cell ------------------------------------------------


def _planner() -> PlannerState:
    state = PlannerState()
    state.connections = [ConnectionChoiceVM(id="c1", label="@bianki", platform="instagram")]
    state.monday_iso = "2026-09-21"
    state.today_iso = "2026-09-23"
    state.schedulable = [_post("p1")]
    return state


def test_dropping_a_card_on_a_cell_opens_the_drawer_prefilled_and_creates_nothing() -> None:
    state = _planner()
    state.start_drag("p1")
    assert state.dragging
    state.drop_on_slot("2026-09-25", 15)
    assert not state.dragging and state.form_open
    assert state.form_mode == MODE_ASSIGN
    [item] = state.plan_items
    assert item.post_id == "p1" and (item.date, item.time) == ("2026-09-25", "15:00")
    assert state.form_step == STEP_WHEN  # the POST is chosen: straight to its programming
    assert item.connection_ids == ["c1"]


def test_a_drop_on_a_past_day_or_without_a_drag_does_nothing() -> None:
    state = _planner()
    state.drop_on_slot("2026-09-25", 9)  # nothing being dragged
    assert not state.form_open
    state.start_drag("p1")
    state.drop_on_slot("2026-09-22", 9)  # yesterday
    assert not state.form_open and not state.dragging
    state.start_drag("p1")
    state.end_drag()  # released outside any cell
    assert not state.dragging and not state.form_open


# --- QUA-118 v2 polish: order and quick review ------------------------------------------


def test_por_aprobar_shows_por_revisar_first_then_creandose() -> None:
    from .gallery_state import sort_for_gallery

    posts = [
        _post("a", state="draft"),
        _post("b", state="needs_action", lifecycle_status="generated"),
        _post("c", state="draft"),
        _post("d", state="needs_action", lifecycle_status="generated"),
    ]
    assert [p.post_id for p in sort_for_gallery(posts)] == ["b", "d", "a", "c"]


def test_only_a_post_waiting_for_review_offers_approve_and_reject() -> None:
    assert _post("a", state="needs_action", lifecycle_status="generated").can_review
    assert not _post("b", state="schedulable", lifecycle_status="approved").can_review
    assert not _post("c", state="discarded", lifecycle_status="rejected").can_review


def test_rejecting_from_a_card_asks_first() -> None:
    state = GalleryState()
    state.ask_reject_post("p1", "Promo p1")
    assert (state.reject_post_id, state.reject_post_title) == ("p1", "Promo p1")
    state.set_reject_post_open(False)  # «Volver»
    assert state.reject_post_id == "" and state.reject_post_title == ""


def test_every_screen_that_approves_a_draft_says_why_a_price_blocks_it() -> None:
    """Ticket 24803289: the content service refuses a variations piece whose copy quotes
    a price that is not the catalog's (`ApprovalBlocked`). Every screen that approves
    through `approve_draft` — the POST's page and the gallery card — must show that
    reason, not a generic error (the gallery card did, before this test)."""
    import ast
    from pathlib import Path

    here = Path(__file__).parent
    callers = []
    for path in sorted(here.glob("*.py")):
        if path.name.startswith("test_") or path.name == "creative_provider.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
            if "approve_draft" not in names:
                continue
            handled = {
                h.type.id
                for h in ast.walk(fn)
                if isinstance(h, ast.ExceptHandler) and isinstance(h.type, ast.Name)
            }
            callers.append((path.name, fn.name, "ApprovalBlocked" in handled))
    assert {(f, n) for f, n, _ in callers} >= {
        ("creative_state.py", "approve_selected"),
        ("gallery_state.py", "quick_approve"),
    }
    assert all(ok for _, _, ok in callers), callers


# --- «Aprobar» on a card says it is not out yet (m-24842978) ----------------------------

_QA_POST_ID = "d0000000-0000-4000-8000-000000000002"


async def _quick_approve(
    monkeypatch, gallery, video_draft=None, login="10000000-0000-4000-8000-000000000001"
) -> tuple[GalleryState, list, list]:
    """Run «Aprobar» on a card with the backend faked: `gallery` is what the grid reads
    right after approving (a `GalleryData`, or an exception to raise); `video_draft` is
    the approved piece's Seedance 2.5 draft state (m-24820142), none by default."""
    from dataclasses import replace
    from uuid import UUID

    from . import gallery_state as gallery_state_module
    from .creative_vm import CopyVariantVM, DraftVM

    variant = CopyVariantVM(
        variant_id="e0000000-0000-4000-8000-000000000002",
        ordinal=0,
        label="Variante 1",
        hook="Gancho",
        caption="Texto",
        hashtags_text="",
        cta="",
        ads_primary_text="",
        ads_headline="",
        ads_description="",
        has_ads=False,
        passed=True,
        failure_labels=(),
        was_edited=False,
        rendered_caption="Texto",
    )
    draft = DraftVM(
        draft_id=_QA_POST_ID,
        status="generated",
        status_label="Por revisar",
        status_tone="warn",
        variants=(variant,),
        can_approve=True,
    )

    async def fake_tenant_login(self):
        return UUID("a0000000-0000-4000-8000-000000000001"), login

    def fake_load_gallery(tenant_id):
        if isinstance(gallery, Exception):
            raise gallery
        return gallery

    approved: list[UUID] = []
    approved_vm = replace(draft, status="approved")
    if video_draft is not None:
        approved_vm = replace(approved_vm, video_draft=video_draft)

    def fake_approve(tenant_id, draft_id, variant_id, user_id, seen):
        approved.append(draft_id)
        return approved_vm

    monkeypatch.setattr(GalleryState, "_tenant_login", fake_tenant_login)
    monkeypatch.setattr(gallery_state_module, "acting_user_id", lambda tenant_id: tenant_id)
    monkeypatch.setattr(gallery_state_module, "draft_detail", lambda tenant_id, draft_id: draft)
    monkeypatch.setattr(gallery_state_module, "approve_draft", fake_approve)
    monkeypatch.setattr(gallery_state_module, "load_gallery", fake_load_gallery)

    state = GalleryState()
    events = [e async for e in GalleryState.quick_approve.fn(state, _QA_POST_ID)]
    return state, events, approved


def _gallery(*, schedulable: bool, note: str = ""):
    from .planner_provider import GalleryData

    if schedulable:
        return GalleryData(posts=[_post(_QA_POST_ID, state="schedulable")])
    # «aprobada pero no lista»: approved, but the evaluator says it cannot go out yet
    post = _post(
        _QA_POST_ID,
        state="needs_action",
        approval="approved",
        is_publishable=False,
        unpublishable_reason=note,
    )
    return GalleryData(posts=[post])


async def test_quick_approve_toast_says_not_out_yet_and_offers_elegir_dia_y_hora(
    monkeypatch,
) -> None:
    from uuid import UUID

    from . import gallery_state as gallery_state_module
    from .creative_vm import APPROVED_TOAST as DRAFT_PAGE_TOAST

    state, events, approved = await _quick_approve(monkeypatch, _gallery(schedulable=True))

    assert approved == [UUID(_QA_POST_ID)]
    assert [p.post_id for p in state.posts] == [_QA_POST_ID]  # the grid is fresh
    assert gallery_state_module.APPROVED_TOAST == DRAFT_PAGE_TOAST  # one wording, both places
    toast = str(events[0])
    assert "Publicación aprobada. Ahora elige cuándo sale." in toast
    assert "Ver publicación" not in toast  # nothing to wait for: the way is Tu semana
    # the action button, wired to Tu semana's drawer on this publication
    assert "label='Elegir día y hora'" in toast and '["onClick"]' in toast
    assert f"/planner?post={_QA_POST_ID}" in toast
    assert "POST aprobado" not in toast
    # no second read of the grid; only the menu's pending counts (m-24842963)
    assert len(events) == 2 and events[-1] is PendingState.refresh_now


async def test_quick_approve_of_a_not_ready_publication_offers_no_dead_end(monkeypatch) -> None:
    gallery = _gallery(schedulable=False, note="Conecta una cuenta de Instagram.")
    state, events, _ = await _quick_approve(monkeypatch, gallery)

    assert state.posts[0].readiness_note == "Conecta una cuenta de Instagram."
    toast = str(events[0])
    assert "Publicación aprobada. Revisa lo que falta antes de elegir cuándo sale." in toast
    assert "Elegir d" not in toast and "/planner" not in toast


async def test_quick_approve_with_an_unreadable_grid_still_offers_the_way(monkeypatch) -> None:
    _state, events, _ = await _quick_approve(monkeypatch, RuntimeError("db down"))

    # the approval stands, so the way to Tu semana is offered (it is the real gate) …
    assert f"/planner?post={_QA_POST_ID}" in str(events[0])
    # … and the grid is read again by `reload`, which shows its own error if it fails
    assert events[-2] is GalleryState.reload
    assert events[-1] is PendingState.refresh_now  # m-24842963: the menu's count


def test_schedule_readiness_reads_the_publication_from_the_grid() -> None:
    from .gallery_state import schedule_readiness

    ready = _post("p1", state="schedulable")
    not_ready = _post(
        "p2",
        state="needs_action",
        approval="approved",
        is_publishable=False,
        unpublishable_reason="Falta la foto.",
    )
    assert schedule_readiness([ready, not_ready], "p1") == (True, "")
    assert schedule_readiness([ready, not_ready], "p2") == (False, "Falta la foto.")
    # not in the grid: Tu semana stays the gate and says why itself
    assert schedule_readiness([], "p3") == (True, "")


def test_gallery_review_errors_speak_of_the_publication() -> None:
    from . import gallery_state as gallery_state_module

    for text in (gallery_state_module._REVIEW_FAILED, gallery_state_module._NO_PASSING_VARIANT):
        assert "POST" not in text and "variante" not in text


async def test_a_quick_approval_whose_final_could_not_be_ordered_says_so(monkeypatch) -> None:
    """Review round 3 (m-24820142): the card's «Aprobar» uses the piece's own notice — a
    final that could not be ordered never reads «ya puedes programarlo»."""
    from types import SimpleNamespace
    from uuid import UUID

    from . import gallery_state as module
    from .creative_vm import video_draft_vm

    tenant, user, post = UUID(int=1), UUID(int=2), str(UUID(int=3))

    async def _tenant_login(self) -> tuple[UUID, str]:  # noqa: ANN001
        return tenant, str(user)

    monkeypatch.setattr(GalleryState, "_tenant_login", _tenant_login)
    monkeypatch.setattr(module, "acting_user_id", lambda t: user)
    variant = SimpleNamespace(passed=True, variant_id=str(UUID(int=4)))
    monkeypatch.setattr(module, "draft_detail", lambda t, d: SimpleNamespace(variants=[variant]))
    failed = video_draft_vm("failed", None, "El video final no se llegó a pedir.", approved=True)
    monkeypatch.setattr(module, "approve_draft", lambda *a: SimpleNamespace(video_draft=failed))
    monkeypatch.setattr(module, "load_gallery", lambda t: _gallery(schedulable=True))

    events = [e async for e in GalleryState.quick_approve.fn(GalleryState(), post)]

    toast = str(events[0])
    assert "No pudimos preparar el video final" in toast
    # m-24842978 merged: a final that could not be ordered holds the publication back,
    # so no day and time is offered even when the grid says it could be planned
    assert "Elegir d" in toast
    # m-24842981 (finding 8): the way to its page, where «Intentar de nuevo» lives
    assert f"/planner?post={post}" in toast


async def test_a_quick_approval_whose_final_is_rendering_offers_no_day_and_time(
    monkeypatch,
) -> None:
    """m-24820142 over m-24842978: approving a 2.5 draft orders its 1080p final; until it
    lands the publication cannot be scheduled (MEDIA_DRAFT_PENDING), so the toast says
    the final is being made and offers no «Elegir día y hora»."""
    from .creative_vm import video_draft_vm

    rendering = video_draft_vm("rendering", None)
    _state, events, approved = await _quick_approve(
        monkeypatch, _gallery(schedulable=True), video_draft=rendering
    )

    assert approved
    toast = str(events[0])
    assert "Tu video final estará listo en unos minutos" in toast
    assert "Elegir d" in toast
    # m-24842981 (finding 8): «Ábrela» comes with somewhere to tap
    assert f"/planner?post={_QA_POST_ID}" in toast


# --- m-24986801: «Por aprobar» keeps what waits; «Aprobados» what is approved ------------


def _mix() -> list:
    return [
        _post("rev", state="needs_action", lifecycle_status="generated", content_kind="clip"),
        _post("mak", state="draft"),
        _post(
            "miss",
            state="needs_action",
            approval="approved",
            lifecycle_status="approved",
            approved_at="2026-11-01T10:00:00+00:00",
            content_kind="clip",
        ),
        _post(
            "old",
            state="schedulable",
            approved_at="2026-10-01T10:00:00+00:00",
            content_kind="carousel",
        ),
        _post("new", state="schedulable", approved_at="2026-11-05T10:00:00+00:00"),
        _post("legacy", state="used", times_published=2),
        _post("gone", state="discarded"),
    ]


def test_each_card_state_lives_in_exactly_one_place() -> None:
    state = GalleryState()
    state.posts = _mix()
    assert [p.post_id for p in state.visible] == ["rev", "mak"]
    # «Le falta algo» first, then newest approval, undated (old rows) last
    assert [p.post_id for p in state.approved] == ["miss", "new", "old", "legacy"]
    assert [p.post_id for p in state.discarded] == ["gone"]
    assert state.pending_count == 2 and state.approved_count == 4
    assert state.discarded_count == 1
    assert state.posts_tab_label == "Publicaciones"  # still loading: no number yet
    state.loading = False
    assert state.posts_tab_label == "Publicaciones (2)"
    assert state.approved_tab_label == "Publicaciones (4)"
    assert state.pending_count_line == "2 publicaciones"


def test_a_publication_waiting_for_review_never_reaches_aprobados() -> None:
    """UX review: not approved yet and lacking something else is «Por revisar» — shown,
    chipped and counted as such, with its warning line kept; «Le falta algo» is a state
    of «Aprobados» only."""
    waiting = _post(
        "w",
        state="needs_action",
        lifecycle_status="reviewing",
        unpublishable_reason="Conecta una cuenta de Instagram para publicarla.",
    )
    assert waiting.card_state == "review" and waiting.card_label == "Por revisar"
    assert waiting.readiness_note == "Conecta una cuenta de Instagram para publicarla."
    assert not waiting.is_approved
    state = GalleryState()
    state.posts = [waiting]
    assert [p.post_id for p in state.visible] == ["w"] and state.approved == []
    assert state.state_counts["review"] == 1
    state.set_state_filter("review")  # what Inicio's `?estado=por-completar` opens
    assert [p.post_id for p in state.visible] == ["w"]
    approved = _post("a", state="needs_action", approval="approved", lifecycle_status="approved")
    assert approved.card_state == "missing"  # only once approved


def test_a_ficha_opened_from_aprobados_carries_where_to_go_back() -> None:
    state = GalleryState()
    state.posts = _mix()
    assert all(p.detail_href.endswith("?desde=aprobados") for p in state.approved)
    assert all("desde" not in p.detail_href for p in state.visible)
    event = state.assign_from_approved("p9")
    assert "/planner?post=p9&desde=aprobados" in str(event.args)


def test_aprobados_filters_by_the_types_that_exist() -> None:
    state = GalleryState()
    state.posts = _mix()
    state.route = "/aprobados"
    assert [o.value for o in state.approved_kind_options] == ["clip", "carousel"]
    script = state.set_approved_kind_filter("clip")
    assert [p.post_id for p in state.approved_visible] == ["miss"]
    assert state.approved_is_filtered
    assert state.approved_count_line == "1 de 4 publicaciones"
    assert "/aprobados?ver=publicaciones&tipo=clip" in str(script)
    state.set_approved_kind_filter("invented")
    assert state.approved_kind_filter == GALLERY_FILTER_ALL
    state.approved_state_filter = "ready"  # an old `/drafts?estado=listo`
    assert [p.post_id for p in state.approved_visible] == ["new", "old"]
    assert state.approved_state_label == "Lista para programar"
    state.approved_kind_filter = "carousel"
    script = state.clear_approved_state()  # the chip takes off the state alone
    assert state.approved_kind_filter == "carousel" and state.approved_state_label == ""
    assert "tipo=carousel" in str(script) and "estado" not in str(script)
    state.clear_approved_filters()
    assert not state.approved_is_filtered and state.approved_visible_count == 4


def test_the_slugs_name_card_states_and_old_ones_move_to_aprobados() -> None:
    from .planner_vm import approved_redirect, gallery_filter_from_param

    assert gallery_filter_from_param("por-completar") == "review"  # Inicio's link
    assert gallery_filter_from_param("por-revisar") == "review"
    assert gallery_filter_from_param("creandose") == "drafting"
    assert gallery_filter_from_param("borrador") == "drafting"
    assert approved_redirect("listo") == "/aprobados?estado=listo"
    assert approved_redirect("usado") == "/aprobados?estado=usado"
    assert approved_redirect("por-completar") == "" and approved_redirect("") == ""
    state = GalleryState()
    state.posts = _mix()
    state.set_state_filter(gallery_filter_from_param("por-completar") or "")
    assert [p.post_id for p in state.visible] == ["rev"]  # the bug: it used to be empty


async def test_the_view_comes_from_the_address_and_is_written_back() -> None:
    from .planner_vm import view_from_param

    assert view_from_param("stickers") == "stickers"
    assert view_from_param("PUBLICACIONES") == "publicaciones"
    assert view_from_param("otra") == "" and view_from_param(None) == ""
    state = GalleryState()
    state.route = "/drafts"
    script = await GalleryState.set_view.fn(state, "stickers")
    assert state.view == "stickers" and state.view_chosen
    assert "replaceState" in str(script) and "/drafts?ver=stickers" in str(script)
    assert await GalleryState.set_view.fn(state, "nonsense") is None
    assert state.view == "stickers"


def test_the_aprobados_address_keeps_every_filter_on_screen() -> None:
    state = GalleryState()
    state.posts = _mix()
    state.route = "/aprobados"
    state.approved_state_filter, state.approved_state_slug = "ready", "listo"
    script = state.set_approved_kind_filter("clip")
    assert "/aprobados?ver=publicaciones&tipo=clip&estado=listo" in str(script)
    state.view = "stickers"
    assert state._address("video") == "/aprobados?ver=stickers&tipo=video"
    script = state.clear_approved_filters()
    assert state.approved_state_slug == "" and "estado" not in str(script)


async def test_the_tab_is_chosen_only_with_this_visits_numbers(monkeypatch) -> None:
    """Review finding 1: a previous visit's sticker numbers never pick the tab."""
    from .seasonal_state import SeasonalState

    seasonal = SeasonalState()
    seasonal.loaded = True
    seasonal.seasons = []  # 0 stickers waiting…
    state = GalleryState()

    async def get_state(_self, _cls):  # noqa: ANN202
        return seasonal

    monkeypatch.setattr(GalleryState, "get_state", get_state)
    state.posts = []
    state.route = "/drafts"
    state._read_view()  # a new visit, no `?ver=`: loading, not decided
    assert state.loading and not state.view_chosen
    state.loading = False
    await GalleryState.settle_view.fn(state)
    assert not state.view_chosen  # the stickers of this visit have not been read yet
    from .seasonal_vm import SeasonalItemVM, SeasonVM

    seasonal.seasons = [
        SeasonVM(key="k", label="K", pending_pieces=[SeasonalItemVM(id="1", ready=True)])
    ]
    event = state.stickers_read()
    assert state._stickers_visit == state._visit and event is GalleryState.settle_view
    await GalleryState.settle_view.fn(state)
    assert state.view == "stickers" and state.view_chosen


def test_both_screens_reuse_the_one_card_and_say_the_specs_words() -> None:
    import json

    from .approved_page import approved_index
    from .creative_pages import drafts_index

    def says(page: str, text: str) -> bool:
        return text in page or json.dumps(text)[1:-1] in page

    drafts = str(drafts_index())
    for text in (
        "Lo que espera tu visto bueno: nada sale sin que tú lo apruebes.",
        "¡Al día! Nada espera tu aprobación",
        "Descartadas (",
        "Aún no tienes stickers ni videos por aprobar",
    ):
        assert says(drafts, text), text
    approved = str(approved_index())
    for text in (
        "Lo que ya aprobaste, listo para programar o mandar por WhatsApp.",
        "Todavía no apruebas ninguna publicación",
        "Ver lo que espera tu aprobación",
        "Nada de ese tipo todavía",
        "Aún no apruebas stickers ni videos",
        "Ir a Por responder",
    ):
        assert says(approved, text), text


def test_the_empty_list_says_al_dia_only_with_no_old_failure_below() -> None:
    from .creative_pages import _gallery_empty

    ternary = r'failed_earlier_count\w* > 0\) \? ("[^"]*") : ("[^"]*")'
    title = re.search(ternary, str(_gallery_empty()))
    assert title is not None
    with_old, without = (json.loads(text) for text in title.groups())
    assert with_old == "Nada espera tu aprobación"
    assert without == "¡Al día! Nada espera tu aprobación"


def test_a_failed_load_never_says_al_dia_and_the_filters_wait_for_posts() -> None:
    import inspect

    from . import creative_pages as cp

    pending = inspect.getsource(cp._pending_posts)
    assert "load_error()" in pending and "GalleryState.error" in pending
    assert "GalleryState.pending_count > 0, _gallery_toolbar()" in pending
    assert "retry_callout(" in inspect.getsource(cp.load_error)
    assert "pending_count > 0" in inspect.getsource(cp._gallery_empty)


def test_the_list_has_no_link_wrapping_a_button_and_only_a_worded_glow() -> None:
    import inspect

    from . import creative_pages as cp

    for fn in (cp._gallery_toolbar, cp._gallery_empty, cp._card_main_button, cp._gallery_card):
        source = "".join(inspect.getsource(fn).split())
        assert "rx.link(rx.button(" not in source and "rx.link(rx.cond(" not in source
    assert 'rx.cond(post.history_word != "", " q-chip-temp' in inspect.getsource(cp._gallery_card)


def test_aprobados_keeps_its_cards_on_a_failed_reload_and_wraps_no_button_in_a_link() -> None:
    import inspect

    from . import approved_page, seasonal_ui
    from . import creative_pages as cp

    posts = "".join(inspect.getsource(approved_page._posts).split())
    # cards first; a failed load only silences the empty state
    assert "approved_visible_count>0," in posts
    assert posts.index("approved_visible_count>0") < posts.index('GalleryState.error!=""', 100)
    assert 'rx.cond(GalleryState.error!="",rx.fragment(),_empty())' in posts
    for fn in (approved_page._empty, seasonal_ui._create_link):
        assert "button_link(" in inspect.getsource(fn), fn.__name__
    card = "".join(inspect.getsource(cp._gallery_card).split())
    assert 'post.in_calendar&(post.card_state!="scheduled")' in card


async def test_a_failed_reload_says_the_cards_may_be_old(monkeypatch) -> None:
    from types import SimpleNamespace

    from . import gallery_state as gs

    def boom(_tenant):
        raise RuntimeError

    async def auth(_self, _cls):
        return SimpleNamespace(session_tenant_id="7b0f0f52-3c11-4c53-9d3c-0d1f0e1f2a3b")

    monkeypatch.setattr(gs, "load_gallery", boom)
    monkeypatch.setattr(GalleryState, "get_state", auth)
    approved = build_post_option(
        post_id="p1",
        title="Pan",
        caption_excerpt="",
        thumbnail_url="",
        category="galeria",
        approval="approved",
        detail_href="",
        is_publishable=True,
        unpublishable_reason="",
        gallery_state="schedulable",
    )
    for posts, text in (([], gs.APPROVED_LOAD_FAILED), ([approved], gs.RELOAD_FAILED)):
        state = GalleryState()
        state.route, state.posts = gs.APPROVED_ROUTE, posts
        _ = [event async for event in GalleryState._fetch(state)]
        assert state.error == text and state.posts == posts


async def test_an_address_with_estado_drops_the_kept_type_and_category(monkeypatch) -> None:
    """m-25434922: Inicio's link lists everything it counted, whatever «Tipo» was left."""

    class Proxy:
        def __init__(self, state: GalleryState) -> None:
            object.__setattr__(self, "state", state)

        async def __aenter__(self) -> Proxy:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

        def __getattr__(self, name: str) -> object:
            return getattr(self.state, name)

        def __setattr__(self, name: str, value: object) -> None:
            setattr(self.state, name, value)

    async def no_read(_self):
        for event in ():
            yield event

    address: dict[str, str] = {}
    monkeypatch.setattr(GalleryState, "_query", lambda _self, key: address.get(key, ""))
    monkeypatch.setattr(GalleryState, "_fetch", no_read)

    async def arrive(estado: str) -> list[str]:
        state = GalleryState()
        state.posts = [
            _post("clip", state="needs_action", content_kind="clip"),
            _post("car", state="needs_action", content_kind="carousel", category="reels"),
        ]
        state.content_kind_filter, state.category_filter = "clip", "galeria"
        address["estado"] = estado
        _ = [event async for event in GalleryState.load.fn(Proxy(state))]
        return [p.post_id for p in state.visible]

    assert await arrive("por-completar") == ["clip", "car"]
    assert await arrive("") == ["clip"]  # opened without it: the filters stay


def test_seasonal_ui_has_no_unitless_gap() -> None:
    import re
    from pathlib import Path

    from . import seasonal_ui

    assert not re.search(r'gap="\d+"', Path(seasonal_ui.__file__).read_text(encoding="utf-8"))


def test_the_discarded_fold_shows_its_arrow() -> None:
    from .creative_pages import drafts_index

    page = str(drafts_index())
    assert "RadixAccordion" in page and "Descartadas (" in page
    assert 'htmlFor:"drafts-kind-filter"' in page  # «Tipo» labels the select


async def test_quick_approve_sends_the_picture_on_that_card_and_shows_the_new_one(
    monkeypatch,
) -> None:
    """m-25384385: with several cards, the tapped one's value; a change made elsewhere is
    not approved, the grid shows the picture as it is now and one more tap approves it."""
    from dataclasses import replace
    from uuid import UUID

    from qualify_api.creative.image_pipeline.text_edit import SEEN_CHANGED_TEXT, ApprovalUnseen

    from . import gallery_state as module
    from .planner_provider import GalleryData

    other = "d0000000-0000-4000-8000-000000000009"
    now = GalleryData(
        posts=[
            _post(other, images_seen="other"),
            _post(_QA_POST_ID, images_seen="new", thumbnail_url="/new.png"),
        ]
    )
    state, _, _ = await _quick_approve(monkeypatch, now)
    sent: list[str] = []

    def approve(tenant_id, draft_id, variant_id, user_id, seen):
        sent.append(seen)
        if seen != "new":
            raise ApprovalUnseen(SEEN_CHANGED_TEXT)
        return replace(module.draft_detail(tenant_id, UUID(_QA_POST_ID)), status="approved")

    monkeypatch.setattr(module, "approve_draft", approve)
    state.posts = [
        _post(other, images_seen="other"),
        _post(_QA_POST_ID, images_seen="old", thumbnail_url="/old.png"),
    ]
    events = [e async for e in GalleryState.quick_approve.fn(state, _QA_POST_ID)]
    assert sent == ["old"] and state.busy_post_id == ""
    assert state.posts == now.posts
    assert len(events) == 1 and SEEN_CHANGED_TEXT in str(events[0])
    _ = [e async for e in GalleryState.quick_approve.fn(state, _QA_POST_ID)]
    assert sent == ["old", "new"]


# --- m-25418624: each thing is said once ---------------------------------------------


def test_the_pending_card_note_drops_only_not_approved() -> None:
    not_approved = REASON_TEXT[UnpublishableReason.NOT_APPROVED]
    plain = _post("a", state="needs_action", unpublishable_reason=not_approved)
    assert plain.readiness_note == not_approved and plain.card_note == ""
    edited = REASON_TEXT[UnpublishableReason.REVISION_NOT_APPROVED]
    other = _post("b", state="needs_action", unpublishable_reason=edited)
    assert other.card_note == other.readiness_note == edited


def test_only_the_pending_card_hides_the_not_approved_notice() -> None:
    from . import creative_pages as cp
    from .test_campaigns_ui import _PostVar

    pending = str(cp._gallery_card(_PostVar))
    approved = str(cp._gallery_card(_PostVar, approved=True))
    assert "card_note" in pending and "readiness_note" not in pending
    assert "readiness_note" in approved and "card_note" not in approved


def test_the_state_chips_need_two_states_or_one_chosen() -> None:
    waiting = _post("a", state="needs_action", lifecycle_status="generated")
    making = _post("b", state="draft", content_kind="clip")
    state = GalleryState()
    state.posts = [waiting]
    assert not state.show_state_chips
    state.set_state_filter("drafting")  # chosen: the row stays, to take it off
    assert state.show_state_chips
    state.set_state_filter("all")  # «Todas»: the pressed button keeps the focus
    assert state.show_state_chips
    state = GalleryState()
    state.posts = [waiting, making]
    assert state.show_state_chips
    state.set_content_kind_filter("clip")  # «Tipo» leaves one state: the row stays
    assert [p.post_id for p in state.visible] == ["b"] and state.show_state_chips


def test_the_total_is_only_in_the_tab() -> None:
    from . import approved_page
    from . import creative_pages as cp

    for function, flag, line in (
        (cp._pending_posts, "visible_count<GalleryState.pending_count", "pending_count_line"),
        (
            approved_page._posts,
            "approved_visible_count<GalleryState.approved_count",
            "approved_count_line",
        ),
    ):
        source = "".join(inspect.getsource(function).split())
        assert f"rx.cond(GalleryState.{flag},rx.text(GalleryState.{line}," in source
    assert "count=None if value == GALLERY_FILTER_ALL" in inspect.getsource(cp._state_chip)
    assert "GalleryState.show_state_chips" in inspect.getsource(cp._gallery_toolbar)


async def test_quick_approve_without_access_approves_nothing_and_says_so(monkeypatch) -> None:
    from qualify_api.auth import NOT_A_MEMBER_MESSAGE

    state, events, approved = await _quick_approve(monkeypatch, None, login="")
    assert approved == [] and state.busy_post_id == ""
    assert len(events) == 1 and NOT_A_MEMBER_MESSAGE in str(events[0])


async def test_quick_approve_without_access_says_so_long_enough_to_read(monkeypatch) -> None:
    from qualify_api.auth import NOT_A_MEMBER_MESSAGE

    state, events, approved = await _quick_approve(
        monkeypatch, _gallery(schedulable=True), login=""
    )

    assert approved == [] and state.busy_post_id == ""
    assert len(events) == 1 and NOT_A_MEMBER_MESSAGE in str(events[0])
    assert '["duration"] : 10000' in str(events[0])


# --- m-25437694: «No salió» ----------------------------------------------------------------

_NOW = datetime(2030, 3, 10, 12, tzinfo=UTC)


def _summary(*, age: timedelta, reason: str = "provider_error", status: str = "failed"):
    return PostSummary(
        post_id=uuid4(),
        brand_id=uuid4(),
        title="Promo",
        approval=ApprovalStatus.PENDING if status == "generated" else ApprovalStatus.NOT_READY,
        lifecycle_status=status,
        failure_reason=reason,
        failed_at=(_NOW - age).isoformat() if status == "failed" else None,
    )


def _card(post: PostSummary):
    return planner_provider._post_option(post, now=_NOW)


def test_a_failure_stays_seven_days_and_then_folds_apart() -> None:
    second = timedelta(seconds=1)
    for age, folded in (
        (timedelta(0), False),
        (timedelta(days=7) - second, False),
        (timedelta(days=7), True),
        (timedelta(days=7) + second, True),
    ):
        card = _card(_summary(age=age))
        assert (card.card_state, card.failed_earlier, is_pending_card(card)) == (
            "failed",
            folded,
            not folded,
        ), age
    # made again and failed again (failed → drafting → failed): back in the list
    first = _summary(age=timedelta(days=30))
    again = replace(first, lifecycle_status="drafting", failure_reason="", failed_at=None)
    anew = replace(first, failed_at=(_NOW - timedelta(minutes=1)).isoformat())
    seen = [_card(post) for post in (first, again, anew)]
    assert [(c.card_state, c.failed_earlier, is_pending_card(c)) for c in seen] == [
        ("failed", True, False),
        ("drafting", False, True),
        ("failed", False, True),
    ]
    # an old failure with no reason kept is one too
    assert _card(_summary(age=timedelta(days=1), reason="")).card_state == "failed"


def test_what_the_owner_cancelled_stays_folded_as_before() -> None:
    card = _card(_summary(age=timedelta(0), reason="cancelled"))
    assert (card.card_state, card.card_label, card.failed_earlier) == (
        "discarded",
        "Descartada",
        False,
    )
    assert not is_pending_card(card)


def test_a_failed_publication_offers_no_decision() -> None:
    for reason in ("provider_error", "timeout", ""):
        card = _card(_summary(age=timedelta(0), reason=reason))
        assert not (card.can_review or card.schedulable or card.can_discard_failed)
        assert not can_schedule_again(card)
        assert card.card_action == CARD_ACTION_VIEW


def test_the_counter_the_filter_and_the_link_say_what_is_seen() -> None:
    new = _summary(age=timedelta(days=1))
    waiting = _summary(age=timedelta(0), status="generated")
    old = _summary(age=timedelta(days=9))
    cancelled = _summary(age=timedelta(0), reason="cancelled")
    state = GalleryState()
    state.posts = [_card(p) for p in (new, waiting, old, cancelled)]
    state.loading = False
    # by creation date as read: a failure is not sent to the end
    assert [p.post_id for p in state.visible] == [str(new.post_id), str(waiting.post_id)]
    assert state.posts_tab_label == "Publicaciones (2)"
    assert (state.failed_earlier_count, state.discarded_count) == (1, 1)
    assert state.state_counts["failed"] == 1 and state.show_state_chips
    state.set_state_filter(gallery_filter_from_param("no-salio"))
    assert [p.post_id for p in state.visible] == [str(new.post_id)]
    # the menu's number only counts what can be decided
    assert count_to_approve([new, old, cancelled]) == 0


def test_a_list_of_only_failed_ones_is_not_all_done() -> None:
    state = GalleryState()
    state.posts = [_card(_summary(age=timedelta(days=1)))]
    state.loading = False
    assert state.pending_count == 1 and state.visible_count == 1
    state.posts = [_card(_summary(age=timedelta(days=8)))]
    assert state.pending_count == 0 and state.failed_earlier_count == 1
