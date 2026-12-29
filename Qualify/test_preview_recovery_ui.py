"""m-25419940 on screen: a paid video that could not be brought is on its way by itself, or is
given up and given back. View-models, state and components; no database, no vendor."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.creative.draft_mode import FINAL_RECOVERING_TEXT
from qualify_api.creative.part_progress import PartAction, PartProgressRow, PartState

from . import clip_avatar_vm, clip_parts_wait_vm, content_generator, creative_pages, creative_vm
from . import creative_provider as provider
from .creative_provider import ClipWaitPart
from .creative_state import _POLL_TIMEOUT, CreativeState
from .part_progress_panel import part_progress_panel
from .part_progress_vm import part_row_vm
from .test_part_progress_state import progress, shown

#: The approved words: not one may change.
CREATING = (
    "Tu video sigue en camino. No tienes que hacer nada: cuando esté listo, aparecerá en "
    "Por aprobar."
)
PIECE = "Este video sigue en camino. No tienes que hacer nada."
LOST = "No pudimos recuperar tu video y te devolvimos la creación. Créalo otra vez cuando quieras."
STAYS = "Puedes quedarte aquí: el resultado aparece solo cuando esté listo."


def _text(component: Any) -> str:
    return re.sub(r"\\u([0-9a-f]{4})", lambda m: chr(int(m[1], 16)), str(component))


def _draft(status: str, **extra: Any) -> creative_vm.DraftVM:
    return creative_vm.build_draft_vm(
        draft_id=str(uuid4()),
        status=status,
        failure_reason="provider_error" if status == "failed" else None,
        variants=(),
        image_url=None,
        total_cost_usd=None,
        voice_profile_version=None,
        model_ids=(),
        requires_ai_disclosure=False,
        created_label="",
        **extra,
    )


def test_the_approved_words() -> None:
    assert creative_vm.PREVIEW_RECOVERING_CREATE_TEXT == CREATING
    assert creative_vm.PREVIEW_RECOVERING_TEXT == PIECE
    assert creative_vm.PREVIEW_LOST_TEXT == LOST


def test_only_a_piece_still_being_made_is_recovering() -> None:
    assert _draft("drafting", recovering=True).recovering
    assert not _draft("drafting").recovering
    assert not _draft("generated", recovering=True).recovering


def test_lost_and_given_back_says_so_as_its_one_message() -> None:
    vm = _draft("failed", preview_refunded=True, failure_detail="No salió.")
    assert vm.failure is not None and vm.failure.label == LOST
    assert vm.failure_detail == ""  # the screen shows the detail over the label
    summary = creative_vm.build_draft_summary_vm(
        draft_id="d",
        topic="Arepa",
        status="failed",
        created_label="",
        failure_reason="provider_error",
        preview_refunded=True,
    )
    assert summary.failure_label == LOST


def test_lost_without_the_give_back_on_record_keeps_todays_words() -> None:
    vm = _draft("failed", failure_detail="No salió.")
    assert vm.failure == creative_vm.failure_vm("provider_error", "No salió.")
    assert vm.failure_detail == "No salió."


def test_the_create_screen_reads_the_piece() -> None:
    recovering = CreativeState.__dict__["gen_recovering"].fget
    assert recovering(SimpleNamespace(gen_draft=_draft("drafting", recovering=True)))
    assert not recovering(SimpleNamespace(gen_draft=None))


def test_crear_shows_only_the_notice_while_recovering() -> None:
    wait = _text(content_generator._waiting())
    # the first branch of the condition is the notice alone: no bar, no label, no stays
    notice, usual = wait.index(CREATING), wait.index("q-progress-panel")
    assert "gen_recovering" in wait[:notice] and notice < usual
    assert "gen_waiting_label" not in wait[:notice] and wait.index(STAYS) > usual
    assert re.search(r'gen_timed_out\w* \? "" : "' + re.escape(STAYS), wait)


def test_the_piece_page_shows_only_the_notice_while_recovering() -> None:
    panel = _text(creative_pages._drafting_panel())
    notice = panel.index(PIECE)
    # announced once, as a status; the stages and the clock belong to the other branch
    # (the other status on the card is the spinner's own «Cargando»; no live region wraps it)
    assert f'role:"status",size:"1"}},"{PIECE}"' in panel and "aria-live" not in panel
    assert "poll_elapsed_label" in panel[:notice] and "!(" in panel[:notice]
    stage = panel.index(creative_pages.GENERATION_STAGES[0])
    assert stage > notice and panel.index("Texto → imagen → revisión.") > notice


def test_a_video_by_parts_says_it_once_under_its_line() -> None:
    two = progress(
        _row(PartState.CREATING, recovering=True), _row(PartState.QUEUED, recovering=True)
    )
    state = shown(two)
    assert state.status_line.startswith("Creando tus partes")
    assert state.recovering_line == PIECE and state.decision_rows == []
    painted = _text(part_progress_panel("parent"))
    line = re.search(r"recovering_line_rx_state_", painted)
    assert line and painted.index("status_line_rx_state_") < line.start()
    assert "foreach" not in painted[line.start() : line.start() + 200]


def test_it_is_not_said_while_a_part_waits_for_the_owner_or_none_recovers() -> None:
    failed = _row(PartState.FAILED, actions=(PartAction.RETRY,))
    assert shown(progress(_row(PartState.CREATING, recovering=True), failed)).recovering_line == ""
    assert shown(progress(_row(PartState.CREATING))).recovering_line == ""


def test_the_ai_parts_row_keeps_the_mark() -> None:
    part = ClipWaitPart(str(uuid4()), 1, "reference", "creating", recovering=True)
    assert clip_parts_wait_vm.rows([part])[0].recovering


@pytest.mark.parametrize(
    ("error", "recovering", "hidden"),
    [(_POLL_TIMEOUT, True, True), (_POLL_TIMEOUT, False, False), ("Otro.", True, False)],
)
def test_the_late_notice_hides_only_while_recovering(
    error: str, recovering: bool, hidden: bool
) -> None:
    state = SimpleNamespace(detail_error=error, draft=_draft("drafting", recovering=recovering))
    assert CreativeState.__dict__["late_notice_hidden"].fget(state) is hidden


def test_the_late_notice_hides_nothing_without_a_piece() -> None:
    state = SimpleNamespace(detail_error=_POLL_TIMEOUT, draft=None)
    assert not CreativeState.__dict__["late_notice_hidden"].fget(state)


def test_the_piece_page_promises_no_update_once_it_stopped_reading() -> None:
    panel = _text(creative_pages._drafting_panel())
    stopped = '"Texto → imagen → revisión."'
    reading = '"Texto → imagen → revisión. La pantalla se actualiza sola."'
    # recovering first, then the line by whether the screen still reads
    assert re.search(r"poll_timed_out\w*[^\"]*" + re.escape(stopped), panel)
    assert panel.index(PIECE) < panel.index(stopped) < panel.index(reading)
    assert "late_notice_hidden" in _text(creative_pages.draft_detail_index())


def _row(state: PartState, **extra: Any) -> PartProgressRow:
    return PartProgressRow(
        index=2,
        total=3,
        draft_id=uuid4(),
        mode="reference",
        seconds=4,
        state=state,
        **extra,
    )


@pytest.mark.parametrize("state", [PartState.QUEUED, PartState.CREATING])
def test_a_part_on_its_way_says_so(state: PartState) -> None:
    assert part_row_vm(_row(state, recovering=True)).detail == PIECE
    assert part_row_vm(_row(state)).detail == ""


def test_a_part_that_failed_keeps_its_own_words() -> None:
    assert part_row_vm(_row(PartState.FAILED, recovering=True)).detail != PIECE


def test_an_ai_part_on_its_way_says_so() -> None:
    def part(**extra: Any) -> ClipWaitPart:
        return ClipWaitPart(str(uuid4()), 1, "reference", "creating", **extra)

    assert clip_parts_wait_vm.rows([part(recovering=True)])[0].detail == PIECE
    assert clip_parts_wait_vm.rows([part()])[0].detail == ""


def _wait(state: str) -> SimpleNamespace:
    return SimpleNamespace(
        clip_id=uuid4(), state=state, owner_text="Del servidor.", needs_attention=False, blocks=()
    )


def test_the_avatar_card_says_so_only_while_nothing_waits_for_the_owner() -> None:
    card = clip_avatar_vm.wait_card
    assert card(_wait("waiting_blocks"), recovering=True)["text"] == PIECE
    assert card(_wait("waiting_blocks"))["text"] == clip_avatar_vm.LEARNING_LINE
    assert card(_wait("block_failed"), recovering=True)["text"] == "Del servidor."


def test_the_list_of_avatar_cards_reads_once(monkeypatch: pytest.MonkeyPatch) -> None:
    waits = {clip: _wait("waiting_blocks") for clip in (uuid4(), uuid4())}
    service = SimpleNamespace(clip_wait=lambda *, tenant_id, clip_id: waits[clip_id])
    asked: list[list[Any]] = []

    def recovering(_tenant: Any, ids: list[Any]) -> frozenset[Any]:
        asked.append(ids)
        return frozenset(ids[:1])

    monkeypatch.setattr(provider, "recovering_previews", recovering)
    cards = provider.clip_waits(uuid4(), [str(c) for c in waits], service=service)
    assert asked == [list(waits)]
    assert [c["card"]["text"] for c in cards.values()] == [PIECE, clip_avatar_vm.LEARNING_LINE]


def test_a_final_keeps_its_own_words() -> None:
    video = creative_vm.video_draft_vm(
        creative_vm.VIDEO_RENDERING, None, approved=True, recovering=True
    )
    assert creative_vm.FINAL_RECOVERING_TEXT == FINAL_RECOVERING_TEXT
    assert FINAL_RECOVERING_TEXT in str(video) and PIECE not in str(video)
    assert not _draft("approved", recovering=True).recovering
