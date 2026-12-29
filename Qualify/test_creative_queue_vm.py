"""Owner-facing queue facts: estimates, cancellation and ordinary generation."""

from uuid import UUID, uuid4

import pytest
from qualify_api.creative.queue_visibility import estimate_minutes

from Qualify.creative_vm import queue_vm

from .test_creative_state import _DRAFT_UUID, _approvable_state
from .test_piece_ad_destination import _Proxy


def test_six_minutes_from_real_load() -> None:
    vm = queue_vm(queued=True, can_cancel=True, estimated_minutes=estimate_minutes(12, 4, 120))
    assert vm.note == "Tu video está en fila. Estará listo en unos 6 minutos."
    assert vm.can_cancel


def test_singular_and_under_a_minute() -> None:
    assert queue_vm(queued=True, estimated_minutes=1).note == (
        "Tu video está en fila. Estará listo en 1 minuto."
    )
    assert queue_vm(queued=True, estimated_minutes=estimate_minutes(1, 4, 120)).note == ""
    assert queue_vm(queued=True).note == ""


def test_cancelled_and_sent() -> None:
    # not read from the rows: nothing is said to have come back
    assert queue_vm(cancelled=True).note == "Cancelamos tu video."
    kept = queue_vm(cancelled=True, kept_previous=True, refunded_previews=1)
    assert kept.note == (
        "Cancelamos el cambio. Tu video sigue como estaba y te devolvimos la vista previa."
    )
    free = queue_vm(cancelled=True, kept_previous=True, refunded_previews=0)
    assert free.note == "Cancelamos el cambio. Tu video sigue como estaba."
    one = queue_vm(cancelled=True, refunded_previews=1)
    assert one.note == "Cancelamos tu video. Te devolvimos la vista previa."
    two = queue_vm(cancelled=True, refunded_previews=2)
    assert two.note == "Cancelamos tu video. Te devolvimos 2 vistas previas."
    assert queue_vm(cancelled=True, refunded_previews=0).note == "Cancelamos tu video."
    both = queue_vm(cancelled=True, kept_previous=True, refunded_previews=2)
    assert both.note == (
        "Cancelamos el cambio. Tu video sigue como estaba y te devolvimos 2 vistas previas."
    )
    assert both.kept_previous and not two.kept_previous
    assert not queue_vm().can_cancel
    assert queue_vm(estimated_minutes=6).note == ""


def test_unknown_capacity_does_not_make_up_wait() -> None:
    assert estimate_minutes(12, 0, 120) is None
    assert estimate_minutes(12, 4, float("nan")) is None
    assert estimate_minutes(12, 4, -10) is None


def test_notice_compiles_with_actual_state_vars() -> None:
    from Qualify.creative_state import CreativeState
    from Qualify.queue_notice import queue_notice

    component = str(queue_notice(CreativeState.draft.queue, CreativeState.draft.draft_id))
    assert "button_line" in component and "button" in component
    assert "44px" in component
    assert "cancel_queue" in component


def test_cancelled_is_not_labelled_as_a_generation_failure() -> None:
    from Qualify.creative_vm import build_draft_summary_vm

    vm = build_draft_summary_vm(
        draft_id="d", topic="t", status="failed", created_label="", failure_reason="cancelled"
    )
    assert vm.status == "failed"  # backend FSM remains unchanged
    assert vm.status_label == "Cancelado" and vm.status_tone == "gray"


def test_wait_label_matches_notice_and_returns_to_generation_once_sent() -> None:
    assert queue_vm(queued=True, can_cancel=True, estimated_minutes=6).label == "En fila"
    assert queue_vm(queued=True, estimated_minutes=0).label == ""
    assert queue_vm(queued=False, estimated_minutes=6).label == ""
    assert queue_vm(cancelled=True).label == ""


def test_cancelled_final_is_not_retryable_even_without_queue_visibility() -> None:
    from qualify_creative.queue_errors import CANCELLED_TEXT

    from Qualify.creative_vm import video_draft_vm

    vm = video_draft_vm("failed", None, CANCELLED_TEXT, approved=True)
    assert not vm.can_retry
    assert vm.badge == "Cancelado"
    assert vm.note == "Cancelamos tu video."  # the stored words claim a creation back
    assert vm.final_expired  # the page's «Crear otra publicación» (m-25406905)
    preview = video_draft_vm("failed", None, CANCELLED_TEXT, approved=False)
    assert not preview.final_expired


def test_the_button_says_what_cancelling_does() -> None:
    change = queue_vm(can_cancel=True, cancels_change=True)
    assert (change.button, change.button_line) == (
        "Cancelar el cambio",
        "Tu video vuelve a como estaba.",
    )
    first = queue_vm(can_cancel=True, first_video=True)
    assert (first.button, first.button_line) == ("Cancelar este video", "")
    other = queue_vm(can_cancel=True)
    assert (other.button, other.button_line) == ("Cancelar", "")


def test_the_video_draft_notice_stays_after_a_cancel_that_kept_the_version() -> None:
    from Qualify.creative_pages import _video_draft_notice

    assert "kept_previous" in str(_video_draft_notice())


@pytest.mark.parametrize("is_failed", [False, True], ids=["change_kept", "video_cancelled"])
async def test_cancelling_reads_again_what_approving_and_another_version_use(
    monkeypatch: pytest.MonkeyPatch, is_failed: bool
) -> None:
    from dataclasses import replace

    from Qualify import creative_state
    from Qualify.creative_state import CreativeState

    state = _approvable_state(monkeypatch)
    after = replace(
        state.draft,
        is_failed=is_failed,
        queue=queue_vm(cancelled=True, kept_previous=not is_failed),
    )
    read: list[str] = []

    async def session(self) -> tuple[UUID, UUID, UUID]:
        return (uuid4(), uuid4(), uuid4())

    async def regen(self, *_args) -> None:
        read.append("regen")

    async def approval(self, *_args) -> None:
        read.append("approval")

    async def creations(self, *_args) -> None:
        return None

    monkeypatch.setattr(CreativeState, "_session_ids", session)
    monkeypatch.setattr(CreativeState, "_load_regen_creations", regen)
    monkeypatch.setattr(CreativeState, "_load_approval_videos", approval)
    monkeypatch.setattr(CreativeState, "_refresh_creations", creations)
    monkeypatch.setattr(creative_state, "cancel_draft_queue", lambda *_args: None)
    monkeypatch.setattr(creative_state, "draft_detail", lambda *_args: after)
    handler = CreativeState.event_handlers["cancel_queue"]
    await handler.fn(_Proxy(state), str(_DRAFT_UUID))
    assert read == ([] if is_failed else ["regen", "approval"])


def test_a_kept_version_says_only_what_was_given_back() -> None:
    def note(previews: int, creations: int, **kw: bool) -> str:
        return queue_vm(
            cancelled=True,
            kept_previous=True,
            refunded_previews=previews,
            refunded_creations=creations,
            **kw,
        ).note

    start = "Cancelamos el cambio. Tu publicación sigue como estaba"
    for given, end in {
        (0, 0): ".",
        (0, 1): " y te devolvimos la creación.",
        (0, 3): " y te devolvimos 3 creaciones.",
        (1, 0): " y te devolvimos la vista previa.",
        (2, 0): " y te devolvimos 2 vistas previas.",
        (1, 1): " y te devolvimos la vista previa y la creación.",
        (2, 1): " y te devolvimos 2 vistas previas y 1 creación.",
        (1, 3): " y te devolvimos 1 vista previa y 3 creaciones.",
    }.items():
        assert note(*given, video=False) == start + end
    assert note(0, 1) == (
        "Cancelamos el cambio. Tu video sigue como estaba y te devolvimos la creación."
    )
    assert note(0, 1, video=False, was_approved=True) == (
        start + " y te devolvimos la creación. Apruébala de nuevo para poder programarla."
    )
    assert note(1, 0, was_approved=True) == (
        "Cancelamos el cambio. Tu video sigue como estaba y te devolvimos la vista previa. "
        "Apruébalo de nuevo para poder programarlo."
    )


@pytest.mark.parametrize(
    ("video", "was_approved", "line"),
    [
        (False, False, "Tu publicación vuelve a como estaba."),
        (True, False, "Tu video vuelve a como estaba."),
        (False, True, "Tu publicación vuelve a como estaba, pero tendrás que aprobarla de nuevo."),
        (True, True, "Tu video vuelve a como estaba, pero tendrás que aprobarlo de nuevo."),
    ],
)
def test_the_line_under_cancelar_el_cambio(video: bool, was_approved: bool, line: str) -> None:
    change = queue_vm(can_cancel=True, cancels_change=True, video=video, was_approved=was_approved)
    assert (change.button, change.button_line) == ("Cancelar el cambio", line)


def test_the_page_offers_another_publication_under_a_cancelled_finals_words() -> None:
    """m-25406905: a cancelled final hides the video notice, so the button is its own."""
    from Qualify.creative_pages import _cancelled_final_next

    shown = str(_cancelled_final_next())
    for part in ("go_create_another", "final_expired", "cancelled"):
        assert part in shown


@pytest.mark.parametrize(
    ("kind", "video"),
    [
        ("static_flyer", False),  # an image, a story (a format) and an image carousel
        ("carousel", False),
        ("template", False),
        ("creator_script", False),
        ("clip", True),
        ("avatar_video", True),
        ("animated_avatar_video", True),
        ("shot_video", True),  # «Video por partes»
    ],
)
@pytest.mark.parametrize(
    ("previews", "creations", "back"),
    [
        (None, 0, ""),
        (0, 0, ""),
        (0, 1, " Te devolvimos la creación."),
        (0, 3, " Te devolvimos 3 creaciones."),
        (1, 0, " Te devolvimos la vista previa."),
        (3, 0, " Te devolvimos 3 vistas previas."),
        (2, 1, " Te devolvimos 2 vistas previas y 1 creación."),
    ],
)
def test_the_queue_words_name_each_kind_of_piece(
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    video: bool,
    previews: int | None,
    creations: int,
    back: str,
) -> None:
    from qualify_api.creative.queue_visibility import QueueStatus

    from Qualify import creative_provider

    # the server leaves `video` True outside a change, whatever the piece is
    status = QueueStatus(cancelled=True, refunded_previews=previews, refunded_creations=creations)
    monkeypatch.setenv("QUALIFY_CREATIVE_DISPATCHER", "queue")
    monkeypatch.setattr(creative_provider, "queue_status", lambda **_kw: status)
    what = "tu video" if video else "tu publicación"
    assert creative_provider.draft_queue(uuid4(), uuid4(), kind).note == f"Cancelamos {what}.{back}"

    status = QueueStatus(queued=True, estimated_minutes=6)
    waiting = (
        "Tu video está en fila. Estará listo"
        if video
        else ("Tu publicación está en fila. Estará lista")
    )
    note = creative_provider.draft_queue(uuid4(), uuid4(), kind).note
    assert note == f"{waiting} en unos 6 minutos."


@pytest.mark.parametrize("kind", ["static_flyer", "clip"])
async def test_a_refused_cancel_names_the_kind_of_piece(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    from dataclasses import replace

    from qualify_api.creative.queue_visibility import (
        CANCEL_NOT_AVAILABLE,
        QueueCancellationUnavailable,
    )

    from Qualify import creative_state
    from Qualify.creative_state import CreativeState
    from Qualify.creative_vm import PIECE_CANCEL_NOT_AVAILABLE

    state = _approvable_state(monkeypatch)
    state.draft = replace(state.draft, kind=kind, draft_id=str(_DRAFT_UUID))

    async def session(self) -> tuple[UUID, UUID, UUID]:
        return (uuid4(), uuid4(), uuid4())

    async def creations(self, *_args) -> None:
        return None

    def refuse(*_args) -> None:
        raise QueueCancellationUnavailable(CANCEL_NOT_AVAILABLE)

    monkeypatch.setattr(CreativeState, "_session_ids", session)
    monkeypatch.setattr(CreativeState, "_refresh_creations", creations)
    monkeypatch.setattr(creative_state, "cancel_draft_queue", refuse)
    monkeypatch.setattr(creative_state, "draft_detail", lambda *_args: None)
    handler = CreativeState.event_handlers["cancel_queue"]
    await handler.fn(_Proxy(state), str(_DRAFT_UUID))
    expected = CANCEL_NOT_AVAILABLE if kind == "clip" else PIECE_CANCEL_NOT_AVAILABLE
    assert state.action_error == expected


def test_the_video_kinds_are_the_servers() -> None:
    from qualify_api.creative.queue_visibility import _VIDEO_KINDS

    from Qualify.creative_vm import QUEUE_VIDEO_KINDS

    assert QUEUE_VIDEO_KINDS == _VIDEO_KINDS


@pytest.mark.parametrize("video", [False, True])
def test_the_cancelled_panel_title_follows_the_kind_of_piece(video: bool) -> None:
    from Qualify.creative_pages import _cancelled_title

    assert queue_vm(cancelled=True, video=video).video is video
    shown = str(_cancelled_title())
    # the var spells what is not ASCII as JavaScript escapes
    assert "Video cancelado" in shown and "Publicaci\\u00f3n cancelada" in shown
