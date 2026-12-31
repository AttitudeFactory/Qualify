"""m-25434896: what the owner's screens show of a closed video (a Clip or a video by parts,
for any of the four causes) — its own page, «Tu semana», the review panel and «Tu video
completo» once it is back at review."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from qualify_api.creative import clip_final as cf
from qualify_api.creative.draft_mode import closed_video_text, says_closed
from qualify_api.creative.final_video import VideoUse, final_video_from
from qualify_api.creative.part_final import JOIN_FINAL_PENDING, PartPreview, PartsToJoin

from Qualify import creative_pages, planner_provider
from Qualify import creative_provider as provider
from Qualify import creative_vm as vm
from Qualify.creative_state import CreativeState
from Qualify.discard_dialog import DISCARD_FAILED_FINAL_TEXT, discard_done_text
from Qualify.final_review_panel import choose_time_shown
from Qualify.final_review_state import FinalReviewState
from Qualify.final_review_vm import FinalPanelVM
from Qualify.final_video_vm import final_video_card
from Qualify.test_draft_detail_parts import _evaluate, _evaluate_states, needs_node

_ID = UUID(int=50)
_CAUSES = ("lost", "stopped", "expired", "cancelled")
_NOT_CLOSED = (
    cf.CHILD_EXPIRED_TEXT,
    "No pudimos preparar tu video final y ya no se puede intentar otra vez. "
    "Te devolvimos sus segundos. Crea otra publicación para tenerlo.",
)


def _words(cause: str) -> str:
    return closed_video_text(cause, seconds=15)


def _seen_video(monkeypatch: pytest.MonkeyPatch, kind: str, words: str) -> vm.VideoDraftVM:
    """The video state the screens read, built by the provider from the server's words."""
    if kind == "clip":
        view = cf.ClipFinalView("expired", words)
        service = SimpleNamespace(clip_final_view=lambda **_kw: view)
        params = [{"draft": {"finish": cf.FINISH_CLIP_FINAL, "status": cf.CLIP_FINAL_PENDING}}]
        monkeypatch.setattr(provider, "_clip_child_params", lambda *_a: [])
        read = provider.clip_final_video
    else:
        service = SimpleNamespace(closed_final=lambda **_kw: words)
        params = [{"draft": {"status": JOIN_FINAL_PENDING}}]
        read = provider.closed_final_video
    monkeypatch.setattr(provider, "production_content_service", lambda: service)
    video = read(_ID, _ID, params, approved=True)
    assert video is not None
    return video


def test_only_a_closed_videos_words_read_as_closed() -> None:
    assert all(says_closed(_words(cause)) for cause in _CAUSES)
    assert says_closed(closed_video_text("stopped", seconds=1, pending=4))
    assert not any(says_closed(words) for words in _NOT_CLOSED)


@pytest.mark.parametrize("cause", _CAUSES)
@pytest.mark.parametrize("kind", ["clip", "parts"])
def test_its_page_says_it_and_offers_another_publication(
    monkeypatch: pytest.MonkeyPatch, kind: str, cause: str
) -> None:
    video = _seen_video(monkeypatch, kind, _words(cause))
    assert (video.note, video.no_final, video.can_retry, video.final_expired) == (
        _words(cause),
        True,
        False,
        True,
    )
    state = SimpleNamespace(draft=SimpleNamespace(video_draft=video))
    assert CreativeState.computed_vars["no_final_note"]._fget(state) == _words(cause)  # noqa: SLF001
    # the parts page draws that note with its button, and never a second notice
    drawn = str(creative_pages._parts_parent_made().render())  # noqa: SLF001
    assert "no_final_note" in drawn and "go_create_another" in drawn


@needs_node
@pytest.mark.parametrize("kind", ["clip", "parts"])
def test_the_parts_notice_never_adds_a_second_one(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    video = _seen_video(monkeypatch, kind, _words("cancelled"))
    creative = {
        "draft": {"status": "approved", "video_draft": asdict(video)},
        "no_final_note": video.note,
    }
    assert _evaluate(creative_pages._parts_notice_due(), creative) is False  # noqa: SLF001


@pytest.mark.parametrize("words", _NOT_CLOSED)
@pytest.mark.parametrize("kind", ["clip", "parts"])
def test_an_expired_video_not_closed_does_not_inherit_it(
    monkeypatch: pytest.MonkeyPatch, kind: str, words: str
) -> None:
    assert not _seen_video(monkeypatch, kind, words).no_final


@pytest.mark.parametrize("hours", [24, -2, -48])
@pytest.mark.parametrize("cause", _CAUSES)
@pytest.mark.parametrize("kind", ["clip", "parts"])
def test_the_calendar_promises_nothing_of_it(
    monkeypatch: pytest.MonkeyPatch, kind: str, cause: str, hours: int
) -> None:
    video = _seen_video(monkeypatch, kind, _words(cause))
    at = datetime.now(UTC) + timedelta(hours=hours)
    planned = SimpleNamespace(
        event=SimpleNamespace(
            id=uuid4(),
            post_id=_ID,
            connection_id=uuid4(),
            scheduled_at=at,
            status="scheduled",
            revision=1,
        ),
        post=None,
    )

    def card_input(_planned: object, *, video_states: dict) -> object:
        return planner_provider.CardInput(
            event_id="e",
            post_id=str(_ID),
            scheduled_at=at,
            status="scheduled",
            connection_id="c",
            post_title="Video",
            approval="approved",
            final_state=video.state,
            final_badge=video.badge,
            final_tone=video.tone,
            final_note=video.note,
            final_lost=video.no_final,
            overdue=hours == -2,
            expired=hours == -48,
        )

    monkeypatch.setattr(planner_provider, "_card_input", card_input)
    monkeypatch.setattr(planner_provider, "_video_state", lambda *_a: video)
    seen = planner_provider._video_note(_ID, planned, object(), UTC)  # noqa: SLF001
    assert seen.endswith(_words(cause))
    assert "Elige otra hora" not in seen and "en que esté lista" not in seen
    assert seen.startswith("No salió a las ") is (hours < 0)
    if hours < 0:
        assert "porque falta el video final." in seen


@needs_node
@pytest.mark.parametrize("kind", ["clip", "parts"])
def test_the_review_panel_hides_the_time_choice(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    video = _seen_video(monkeypatch, kind, _words("stopped"))
    for create_another, shown in (
        (video.final_expired and not video.can_retry, False),
        (False, True),
    ):
        panel = FinalPanelVM(piece_id="p", state="failed", create_another=create_another)
        var = choose_time_shown(FinalReviewState.panel)
        assert _evaluate_states(var, {FinalReviewState: {"panel": asdict(panel)}}) is shown


@pytest.mark.parametrize("owed", [True, False])
def test_the_card_back_at_review_does_not_call_free_what_it_charges_again(owed: bool) -> None:
    tenant, parent = uuid4(), uuid4()
    parts = tuple(
        PartPreview(
            draft_id=uuid4(),
            part_index=index,
            status="approved" if index < 3 else "generated",
            revision=1,
            version_id=uuid4(),
            object_key=f"t/{tenant}/generated/{uuid4()}/r1/clip.mp4",
            params={},
        )
        for index in (1, 2, 3)
    )
    snapshot = PartsToJoin(parent_id=parent, revision=1, planned=3, parts=parts, status="generated")
    again = frozenset({parts[0].draft_id}) if owed else frozenset()
    facts = final_video_from(
        snapshot,
        tenant,
        now=0.0,
        run=None,
        video_use=VideoUse(uses=9, quota=40, left=30),
        charged_again=again,
    )
    note = final_video_card(facts).charged_note
    assert note == (
        "La parte 2 ya está aprobada y no gasta tus segundos otra vez."
        if owed
        else "Las partes 1 y 2 ya están aprobadas y no gastan tus segundos otra vez."
    )


def test_a_removed_part_leaves_no_gap_in_what_the_card_numbers() -> None:
    """Plan part 1 removed: the plan's parts 2, 3 and 4 are read as 1, 2 and 3."""
    tenant, parent = uuid4(), uuid4()
    parts = tuple(
        PartPreview(
            draft_id=uuid4(),
            part_index=index,
            status=status,
            revision=1,
            version_id=uuid4(),
            object_key=f"t/{tenant}/generated/{uuid4()}/r1/clip.mp4",
            params={},
        )
        for index, status in ((2, "approved"), (3, "drafting"))
    )
    snapshot = PartsToJoin(
        parent_id=parent,
        revision=1,
        planned=4,
        parts=parts,
        status="generated",
        removed=frozenset({1}),
    )
    facts = final_video_from(snapshot, tenant, now=0.0, run=None)
    assert facts.approved_parts == (1,)
    assert facts.creating_parts == (2,)
    assert facts.unmade_parts == (3,)


@pytest.mark.parametrize(
    ("seconds", "said"),
    [
        (0, "Publicación descartada."),
        (1, "Publicación descartada. Te devolvimos 1 segundo."),
        (15, "Publicación descartada. Te devolvimos 15 segundos."),
    ],
)
def test_after_a_discard_it_says_the_seconds_the_ledger_gave_back(seconds: int, said: str) -> None:
    assert discard_done_text(seconds) == said
    assert "segundos" not in DISCARD_FAILED_FINAL_TEXT  # it promises nothing either way


@pytest.mark.parametrize(
    ("earlier", "said"),
    [
        (15, "Publicación descartada. Sus 15 segundos ya habían vuelto."),
        (1, "Publicación descartada."),
    ],
)
def test_after_a_discard_it_says_the_seconds_that_had_already_come_back(
    earlier: int, said: str
) -> None:
    assert discard_done_text(0, earlier) == said
