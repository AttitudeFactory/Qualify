"""m-24842984 (PUBLICAR-2, UX epic m-24842956): approve or turn down a publication from its
panel in Tu semana.

- A publication «En revisión» shows «No la quiero» (outlined red) and «Aprobar» (solid),
  under «Nada sale sin tu aprobación. Si la apruebas, sale el {día} a las {hora}».
- «Aprobar» is the gallery's approval (first version that passes the brand rules); the
  panel is read again in place and says when it goes out.
- Approving publishes nothing (N13): only the creative approval runs; the event keeps its
  day and hour and the calendar worker takes it then.
"""

from __future__ import annotations

import inspect
from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID

import pytest
from qualify_api.auth import NOT_A_MEMBER_MESSAGE, NotAMember
from qualify_api.creative.image_pipeline.text_edit import (
    HELD_TEXT,
    OPEN_IT_TEXT,
    SEEN_CHANGED_TEXT,
    ApprovalUnseen,
)
from qualify_api.planner.fsm import EventStatus

from . import planner_drawer, planner_provider, planner_state
from .creative_state import _show_action_error
from .planner_state import PlannerState
from .planner_vm import (
    APPROVED_CHECK_TOAST,
    AUTO_PUBLISH_ACTIVE,
    AUTO_PUBLISH_NO_CONNECTION,
    DATE_CANCELLED_BY_TEXT_EDIT,
    REVIEW_EDIT_LINK,
    REVIEW_EDIT_NOTE,
    REVIEW_ERROR_ID,
    REVIEW_NOTHING_WITHOUT_YOU,
    EventDetailVM,
    approved_line,
    approved_toast,
    review_line,
    status_label,
)
from .test_action_error_visible import _scripts

_TENANT = UUID("a0000000-0000-4000-8000-000000000001")
_POST = UUID("b0000000-0000-4000-8000-000000000002")
_EVENT = "c0000000-0000-4000-8000-000000000003"


# --- the words -----------------------------------------------------------------------


def test_review_line_says_nothing_goes_out_without_you_and_when_it_would() -> None:
    assert review_line("2026-09-28", "15:00") == (
        "Nada sale sin tu aprobación. Si la apruebas, sale el lunes 28 de septiembre "
        "a las 3:00 p. m."
    )
    assert review_line("2026-10-01", "13:30").endswith(
        "sale el jueves 1 de octubre a la 1:30 p. m."
    )


def test_review_line_promises_no_hour_that_is_gone_or_unknown() -> None:
    assert review_line("2026-09-28", "15:00", expired=True) == REVIEW_NOTHING_WITHOUT_YOU
    assert review_line("", "") == REVIEW_NOTHING_WITHOUT_YOU


def test_approved_line_is_unchanged_by_the_shared_phrase() -> None:
    assert approved_line("2026-09-28", "15:00") == (
        "Aprobada por ti: sale el lunes 28 de septiembre a las 3:00 p. m."
    )
    assert approved_line("nope", "15:00") == ""


def test_the_panel_vm_carries_its_review_line() -> None:
    detail = EventDetailVM(local_date="2026-09-28", local_time="15:00", can_reject_post=True)
    assert detail.review_line.startswith(
        "Nada sale sin tu aprobación. Si la apruebas, sale el lunes"
    )
    expired = EventDetailVM(local_date="2026-09-28", local_time="15:00", expired=True)
    assert expired.review_line == REVIEW_NOTHING_WITHOUT_YOU


def _approved(**kw: object) -> EventDetailVM:
    base: dict[str, object] = {
        "local_date": "2026-09-28",
        "local_time": "15:00",
        "approval_tone": "ok",
        "status_tone": "info",
    }
    base.update(kw)
    return EventDetailVM(**base)  # type: ignore[arg-type]


def test_approved_toast_says_when_only_when_it_really_goes_out() -> None:
    assert approved_toast(_approved(), AUTO_PUBLISH_ACTIVE) == (
        "Aprobada por ti: sale el lunes 28 de septiembre a las 3:00 p. m."
    )
    # no account, not ready, expired: never a promise the worker will not keep
    assert approved_toast(_approved(), AUTO_PUBLISH_NO_CONNECTION) == APPROVED_CHECK_TOAST
    assert approved_toast(_approved(approval_tone="warn"), AUTO_PUBLISH_ACTIVE) == (
        APPROVED_CHECK_TOAST
    )
    assert approved_toast(_approved(expired=True), AUTO_PUBLISH_ACTIVE) == APPROVED_CHECK_TOAST


def test_new_strings_are_plain_spanish() -> None:
    for text in (
        REVIEW_NOTHING_WITHOUT_YOU,
        APPROVED_CHECK_TOAST,
        review_line("2026-09-28", "9:00"),
    ):
        for word in ("POST", "post", "feed", "Feed", "publicamos por ti", "automátic"):
            assert word not in text


# --- the panel -----------------------------------------------------------------------


def test_the_footer_offers_aprobar_and_no_la_quiero_for_a_publication_in_review() -> None:
    footer = inspect.getsource(planner_drawer._detail_footer)
    assert '"Aprobar"' in footer and '"No la quiero"' in footer
    assert "PlannerState.approve_post_from_detail" in footer
    assert "PlannerState.reject_post_from_detail" in footer
    assert "PlannerState.review_busy" in footer  # no double tap
    body = inspect.getsource(planner_drawer._detail_body)
    assert "d.review_line" in body
    # the drawer renders with both
    assert "Aprobar" in str(planner_drawer._detail_footer())


def test_the_panel_sends_the_owner_to_the_button_that_a_notice_names() -> None:
    """«Editar texto» and «Pedir otra versión» are on the publication's own page (m-25042550)."""
    add = "Agrégala al texto de la publicación con «Editar texto»."
    said = planner_provider._on_the_panel(f"No pusimos en la imagen esta advertencia. {add}")
    assert said.endswith(
        "Toca «Ver publicación» y agrégala al texto de la publicación con «Editar texto»."
    )
    assert planner_provider._on_the_panel("Puedes usarla así.") == "Puedes usarla así."
    detail = inspect.getsource(planner_provider)
    assert "map(_on_the_panel, post.style_notes)" in detail
    assert "SEE_PIECE" in inspect.getsource(planner_drawer._detail_body)


# --- the provider: the gallery's approval, nothing that publishes ----------------------


class _OnlyGet:
    """A planner service that only reads: any other call (schedule, publish…) fails."""

    def get(self, *, tenant_id: UUID, event_id: UUID) -> object:
        assert tenant_id == _TENANT and str(event_id) == _EVENT
        return SimpleNamespace(event=SimpleNamespace(post_id=_POST))

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"approving must not call PlannerService.{name}")


def _variant(variant_id: str, *, passed: bool) -> SimpleNamespace:
    return SimpleNamespace(variant_id=variant_id, passed=passed)


@pytest.fixture
def provider(monkeypatch):
    from . import creative_provider

    calls: list[tuple[UUID, UUID, UUID, UUID]] = []
    drafts: dict[str, object] = {}
    monkeypatch.setattr(planner_provider, "production_planner_service", lambda: _OnlyGet())
    monkeypatch.setattr(planner_provider, "acting_user_id", lambda tenant_id: _TENANT)
    monkeypatch.setattr(creative_provider, "draft_detail", lambda t, d: drafts.get("draft"))
    monkeypatch.setattr(
        creative_provider,
        "approve_draft",
        lambda t, d, v, u, seen: calls.append((t, d, v, u)),
    )
    return calls, drafts


def test_approve_post_approves_the_first_version_that_passes(provider) -> None:
    calls, drafts = provider
    first_ok = "d0000000-0000-4000-8000-000000000005"
    drafts["draft"] = SimpleNamespace(
        variants=(
            _variant("d0000000-0000-4000-8000-000000000004", passed=False),
            _variant(first_ok, passed=True),
        )
    )
    planner_provider.approve_post(_TENANT, _EVENT, "")
    assert calls == [(_TENANT, _POST, UUID(first_ok), _TENANT)]


def test_approve_post_with_no_passing_version_says_what_to_do(provider) -> None:
    calls, drafts = provider
    drafts["draft"] = SimpleNamespace(variants=(_variant(str(_POST), passed=False),))
    with pytest.raises(planner_provider.NoPassingVariant) as err:
        planner_provider.approve_post(_TENANT, _EVENT, "")
    assert calls == []
    assert planner_provider.approve_error_message(err.value).startswith(
        "Ninguna versión cumple las reglas de tu marca"
    )


def test_approve_post_blocked_by_a_price_says_what_to_correct(provider, monkeypatch) -> None:
    from qualify_api.creative.service import ApprovalBlocked

    from . import creative_provider

    _calls, drafts = provider
    drafts["draft"] = SimpleNamespace(variants=(_variant(str(_POST), passed=True),))

    def blocked(*_args: object) -> None:
        raise ApprovalBlocked("El precio no es el del catálogo: corrígelo.")

    monkeypatch.setattr(creative_provider, "approve_draft", blocked)
    with pytest.raises(planner_provider.PriceBlocked) as err:
        planner_provider.approve_post(_TENANT, _EVENT, "")
    assert planner_provider.approve_error_message(err.value) == (
        "El precio no es el del catálogo: corrígelo."
    )


def test_approve_post_of_a_missing_publication(provider) -> None:
    with pytest.raises(planner_provider.UnknownPost):
        planner_provider.approve_post(_TENANT, _EVENT, "")


def test_approve_error_messages_speak_of_approving() -> None:
    from qualify_api.creative.service import ApprovalBlocked

    blocked = ApprovalBlocked("El precio no es el del catálogo: corrígelo.")
    assert planner_provider.approve_error_message(blocked) == blocked.detail
    moved = planner_provider.CreativeInvalidTransition("approved", "approve")
    assert "no se puede aprobar" in planner_provider.approve_error_message(moved)


def test_the_gallery_and_tu_semana_share_the_no_version_wording() -> None:
    from . import gallery_state

    assert gallery_state._NO_PASSING_VARIANT == planner_provider.NO_PASSING_VARIANT_MESSAGE


# --- the event: approve, read the panel again in place, toast, refresh the week --------


def _panel_state(
    monkeypatch, *, approve=None, detail=None, login=str(_TENANT)
) -> tuple[PlannerState, list[str]]:
    approved: list[str] = []

    async def fake_tenant(self):
        return _TENANT

    async def fake_tenant_login(self):
        return _TENANT, login

    def fake_approve(tenant_id: UUID, event_id: str, seen: str) -> None:
        if isinstance(approve, Exception):
            raise approve
        approved.append(event_id)

    def fake_detail(tenant_id: UUID, event_id: str, view_tz: str) -> EventDetailVM:
        if isinstance(detail, Exception):
            raise detail
        return detail

    monkeypatch.setattr(PlannerState, "_tenant", fake_tenant)
    monkeypatch.setattr(PlannerState, "_tenant_login", fake_tenant_login)
    monkeypatch.setattr(planner_state, "approve_post", fake_approve)
    monkeypatch.setattr(planner_state, "event_detail", fake_detail)
    state = PlannerState()
    state.detail = EventDetailVM(
        event_id=_EVENT,
        local_date="2026-09-28",
        local_time="15:00",
        approval_label="En revisión",
        approval_tone="warn",
        can_reject_post=True,
    )
    state.auto_publish = AUTO_PUBLISH_ACTIVE
    return state, approved


async def test_aprobar_turns_the_panel_approved_in_place_and_says_when(monkeypatch) -> None:
    after = _approved(event_id=_EVENT, approval_label="Listo para publicar")
    state, approved = _panel_state(monkeypatch, detail=after)

    events = [e async for e in PlannerState.approve_post_from_detail.fn(state)]

    assert approved == [_EVENT]
    assert state.detail.approval_label == "Listo para publicar"  # no reload, no skeleton
    assert state.detail.can_reject_post is False
    assert state.detail_loading is False and state.review_busy is False
    assert "Aprobada por ti: sale el lunes 28 de septiembre a las 3:00 p. m." in str(events[0])
    assert events[-1] is PlannerState.load  # the week shows it approved too


async def test_aprobar_that_cannot_go_out_yet_does_not_promise_the_hour(monkeypatch) -> None:
    after = _approved(event_id=_EVENT, approval_tone="warn")  # approved, not ready
    state, _ = _panel_state(monkeypatch, detail=after)
    events = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert APPROVED_CHECK_TOAST in str(events[0])
    assert "sale el" not in str(events[0])


async def test_aprobar_refused_says_why_and_changes_nothing(monkeypatch) -> None:
    state, approved = _panel_state(
        monkeypatch, approve=planner_provider.NoPassingVariant(str(_POST))
    )
    events = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert approved == []
    assert len(events) == 1
    assert "Ninguna versión cumple las reglas de tu marca" in str(events[0])
    assert state.detail.approval_label == "En revisión" and state.review_busy is False


@pytest.mark.parametrize(
    ("login", "approve"), [("", None), (str(_TENANT), NotAMember())], ids=["no login", "removed"]
)
async def test_aprobar_without_access_says_so_on_the_panel(monkeypatch, login, approve) -> None:
    state, approved = _panel_state(monkeypatch, approve=approve, login=login)
    state.detail_open = True
    events = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert approved == [] and state.review_busy is False
    assert state.review_error == NOT_A_MEMBER_MESSAGE
    # said once, on the panel, which is brought into sight: no floating notice
    assert NOT_A_MEMBER_MESSAGE not in str(events)
    assert REVIEW_ERROR_ID in str(events)


async def test_aprobar_without_access_says_so_when_the_panel_is_closed(monkeypatch) -> None:
    state, _ = _panel_state(monkeypatch, approve=NotAMember())
    state.detail_open = False
    events = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert state.review_busy is False and state.review_error == ""
    assert len(events) == 1 and NOT_A_MEMBER_MESSAGE in str(events[0])


async def test_aprobar_with_an_unreadable_panel_still_refreshes(monkeypatch) -> None:
    state, approved = _panel_state(monkeypatch, detail=RuntimeError("db down"))
    events = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert approved == [_EVENT]
    assert APPROVED_CHECK_TOAST in str(events[0])
    assert events[-1] is PlannerState.load


async def test_a_second_tap_while_busy_does_nothing(monkeypatch) -> None:
    state, approved = _panel_state(monkeypatch, detail=_approved(event_id=_EVENT))
    state.review_busy = True
    events = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert events == [] and approved == []


# --- UX review (m-24842984) ------------------------------------------------------------


def test_review_line_promises_no_hour_while_something_is_missing() -> None:
    assert (
        review_line("2026-09-28", "15:00", publish_note="Falta la foto.")
        == REVIEW_NOTHING_WITHOUT_YOU
    )
    missing = EventDetailVM(
        local_date="2026-09-28", local_time="15:00", publish_note="Falta el video."
    )
    assert missing.review_line == REVIEW_NOTHING_WITHOUT_YOU


def test_the_review_hour_shows_only_when_an_account_can_publish() -> None:
    body = inspect.getsource(planner_drawer._detail_body)
    assert "PlannerState.auto_publish == AUTO_PUBLISH_ACTIVE" in body
    assert "callout(REVIEW_NOTHING_WITHOUT_YOU" in body


def test_aprobar_comes_before_no_la_quiero() -> None:
    footer = inspect.getsource(planner_drawer._detail_footer)
    assert footer.index('"Aprobar"') < footer.index('"No la quiero"')


def test_panel_buttons_are_at_least_44px_tall() -> None:
    from pathlib import Path

    css = (Path(__file__).resolve().parent.parent / "assets" / "qualify-planner.css").read_text()
    assert ".q-panel-actions .rt-Button { width: 100%; min-height: 44px; }" in css


def test_the_check_toast_points_up_the_same_panel() -> None:
    assert APPROVED_CHECK_TOAST == (
        "Publicación aprobada. Aquí arriba te decimos qué falta para que salga."
    )


async def test_no_passing_version_stays_on_the_panel_with_a_way_out(monkeypatch) -> None:
    state, _ = _panel_state(monkeypatch, approve=planner_provider.NoPassingVariant(str(_POST)))
    _ = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert state.review_error == REVIEW_EDIT_NOTE
    body = inspect.getsource(planner_drawer._detail_body)
    assert "PlannerState.review_error" in body and "REVIEW_EDIT_LINK" in body
    assert REVIEW_EDIT_LINK == "Ver publicación ›"
    # one way out: the section's own «Ver publicación» steps aside while this one shows
    assert 'PlannerState.review_error == ""' in inspect.getsource(planner_drawer)


async def test_a_blocked_price_stays_on_the_panel_in_the_guards_words(monkeypatch) -> None:
    blocked = planner_provider.PriceBlocked("El precio no es el del catálogo.")
    state, _ = _panel_state(monkeypatch, approve=blocked)
    _ = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert state.review_error == "El precio no es el del catálogo."


async def test_a_refusal_not_about_the_text_leaves_no_panel_note(monkeypatch) -> None:
    state, _ = _panel_state(monkeypatch, approve=planner_provider.UnknownPost(str(_POST)))
    _ = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert state.review_error == ""


def test_the_panel_approval_hands_the_backend_what_it_was_given(monkeypatch) -> None:
    from . import creative_provider

    sent: list[str] = []
    monkeypatch.setattr(planner_provider, "production_planner_service", lambda: _OnlyGet())
    monkeypatch.setattr(planner_provider, "acting_user_id", lambda tenant_id: _TENANT)
    draft = SimpleNamespace(variants=(_variant(str(_POST), passed=True),), images_seen="newer")
    monkeypatch.setattr(creative_provider, "draft_detail", lambda t, d: draft)
    monkeypatch.setattr(
        creative_provider, "approve_draft", lambda t, d, v, u, seen: sent.append(seen)
    )
    planner_provider.approve_post(_TENANT, _EVENT, "on-screen")
    assert sent == ["on-screen"]  # never the draft re-read at approval


async def test_aprobar_sends_the_picture_on_the_panel_and_shows_the_new_one(monkeypatch) -> None:
    """m-25384385: the image changed in another tab."""
    now = EventDetailVM(event_id=_EVENT, thumbnail_url="/new.png", images_seen="new")
    state, _ = _panel_state(monkeypatch, detail=now)
    state.detail = replace(state.detail, thumbnail_url="/old.png", images_seen="old")
    sent: list[str] = []

    def approve(tenant_id: UUID, event_id: str, seen: str) -> None:
        sent.append(seen)
        if seen != "new":
            raise ApprovalUnseen(SEEN_CHANGED_TEXT)

    monkeypatch.setattr(planner_state, "approve_post", approve)
    events = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert sent == ["old"] and state.detail == now and state.review_busy is False
    assert state.review_error == SEEN_CHANGED_TEXT
    assert _scripts(events) == _scripts(_show_action_error(REVIEW_ERROR_ID))
    _ = [e async for e in PlannerState.approve_post_from_detail.fn(state)]  # one more tap
    assert sent == ["old", "new"] and state.review_error == ""


def test_no_event_status_reaches_the_screen_as_its_raw_word() -> None:
    labels = {s.value: status_label(s.value)[0] for s in EventStatus}
    assert labels["cancelled"] == "Fecha cancelada"
    assert set(labels.values()) == {"Programado", "Publicado", "Fallido", "Fecha cancelada"}


@pytest.mark.parametrize(
    ("refusal", "says"),
    [
        (SEEN_CHANGED_TEXT, DATE_CANCELLED_BY_TEXT_EDIT),
        (OPEN_IT_TEXT, DATE_CANCELLED_BY_TEXT_EDIT),
        (HELD_TEXT, HELD_TEXT),
    ],
)
async def test_a_date_cancelled_by_a_text_edit_says_where_to_go(
    monkeypatch, refusal: str, says: str
) -> None:
    after = EventDetailVM(
        event_id=_EVENT, status_label=status_label("cancelled")[0], detail_href="/drafts/x"
    )
    state, _ = _panel_state(monkeypatch, approve=ApprovalUnseen(refusal), detail=after)
    events = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert state.review_error == says
    # no floating notice: only the move to the reason
    assert _scripts(events) == _scripts(_show_action_error(REVIEW_ERROR_ID))
    assert len(events) == len(_show_action_error(REVIEW_ERROR_ID))
    assert not state.detail.can_reject_post  # no «Aprobar»; the piece's link stays
    assert "d.detail_href + PlannerState.week_return_query" in inspect.getsource(
        planner_drawer._detail_body
    )


def test_the_warning_of_a_free_design_names_a_button_of_each_screen() -> None:
    """m-25418712: what the owner is told to press is there, with that name."""
    from types import SimpleNamespace

    from qualify_api.creative.image_pipeline.style_notices import (
        FREE_NOTE_ON_CREATE,
        FREE_NOTE_ON_THE_PAGE,
        FREE_NOTE_ON_THE_PLAN,
        FREE_NOTE_PARAM,
        free_design_notes,
    )

    from . import content_generator, creative_pages, creative_state, planner_drawer
    from .creative_vm import REGENERATE_LABEL

    [note] = free_design_notes([SimpleNamespace(params={FREE_NOTE_PARAM: True})])
    said = note.removesuffix(FREE_NOTE_ON_THE_PAGE)
    assert creative_state._on_create(note) == said + FREE_NOTE_ON_CREATE
    assert planner_provider._on_the_panel(note) == said + FREE_NOTE_ON_THE_PLAN

    assert f"«{content_generator.NEW_VERSION_LABEL}»" in FREE_NOTE_ON_CREATE
    result = inspect.getsource(content_generator._result_view)
    assert "NEW_VERSION_LABEL" in result and "CreativeState.gen_notes" in result
    decide = inspect.getsource(creative_pages._decision_buttons)
    assert '"Descartar"' in decide and "REGENERATE_LABEL" in decide
    assert "«Descartar»" in FREE_NOTE_ON_THE_PAGE
    assert f"«{REGENERATE_LABEL}»" in FREE_NOTE_ON_THE_PAGE
    footer = inspect.getsource(planner_drawer._detail_footer)
    assert '"No la quiero"' in footer and "«No la quiero»" in FREE_NOTE_ON_THE_PLAN
