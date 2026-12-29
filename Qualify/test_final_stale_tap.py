"""m-25406905, the screen's side of a final's retry: a tap on a button that stopped working
reads the piece again and shows why; the focus follows the box the screen redraws."""

from __future__ import annotations

import json
import shutil
import subprocess
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.part_final import SCHEDULED_RETRY_TEXT, VideoScheduled
from qualify_api.creative.service import DraftExpired

from Qualify import creative_state, final_review_provider, final_review_state
from Qualify.creative_state import CreativeState
from Qualify.creative_vm import NO_VIDEO_DRAFT, follow_focus_script
from Qualify.final_review_panel import final_review_panel
from Qualify.final_review_state import FinalReviewState, _retry_events
from Qualify.final_review_vm import REJOINING_TEXT, FinalPanelVM, final_state
from Qualify.final_video_vm import JOIN_FAILED_TEXT

_PIECE = UUID(int=41)
_NOT_APPROVED = "Primero aprueba la publicación; después preparamos el video final."


class _Ficha:
    retrying_final, action_error = False, ""

    def __init__(self) -> None:
        self.applied: list[Any] = []

    async def __aenter__(self) -> Any:
        return self

    async def __aexit__(self, *_a: object) -> None:
        return None

    def _route_draft_id(self) -> UUID:
        return _PIECE

    async def _session_ids(self) -> tuple[UUID, UUID]:
        return UUID(int=1), UUID(int=2)

    def _apply_detail(self, vm: Any) -> bool:
        self.applied.append(vm)
        return True

    def _starts_final_poll(self, _vm: Any) -> bool:
        return False


@pytest.mark.parametrize("refusal", [InvalidTransition("x"), DraftExpired()])
@pytest.mark.parametrize("status", ["approved", "generated"])
async def test_a_stale_tap_on_the_piece_reads_it_again(
    monkeypatch: pytest.MonkeyPatch, refusal: Exception, status: str
) -> None:
    now = SimpleNamespace(status=status, video_draft=NO_VIDEO_DRAFT)

    def refuse(*_a: Any) -> None:
        raise refusal

    monkeypatch.setattr(creative_state, "retry_final", refuse)
    monkeypatch.setattr(creative_state, "draft_detail", lambda *_a: now)
    state = _Ficha()
    events = [e async for e in CreativeState.retry_final_render.fn(state)]
    assert state.applied == [now] and not state.retrying_final
    assert "q-final-video-notice" in str(events[0])
    if status == "approved":
        assert state.action_error == ""
    else:
        said = refusal.detail if isinstance(refusal, DraftExpired) else _NOT_APPROVED
        assert state.action_error == said


@pytest.mark.parametrize("refusal", [InvalidTransition("x"), DraftExpired()])
async def test_a_stale_tap_on_revisa_el_video_reads_the_panel_again(
    monkeypatch: pytest.MonkeyPatch, refusal: Exception
) -> None:
    read: list[UUID] = []

    class _Panel:
        busy, _load_token = False, "t"
        panel = FinalPanelVM(piece_id=str(_PIECE), can_retry=True)

        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *_a: object) -> None:
            return None

        async def _identity(self) -> tuple[UUID, UUID]:
            return UUID(int=1), UUID(int=2)

        async def _write_if_current(self, *_a: Any, **changes: Any) -> bool:
            assert "error" not in changes
            return True

        async def _read(self, piece: UUID) -> None:
            read.append(piece)

    def refuse(*_a: Any) -> None:
        raise refusal

    monkeypatch.setattr(final_review_state, "retry_review", refuse)
    state = _Panel()
    event = await FinalReviewState.retry.fn(state)
    assert read == [_PIECE] and not state.busy
    assert "q-final-panel-notice" in str(event[0])


@pytest.mark.parametrize("status", ["approved", "generated"])
async def test_a_scheduled_video_says_what_to_do_on_the_piece(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    """m-25434911: unlike a stale button, the reason stays on an approved piece."""
    now = SimpleNamespace(status=status, video_draft=NO_VIDEO_DRAFT)

    def refuse(*_a: Any) -> None:
        raise VideoScheduled()

    monkeypatch.setattr(creative_state, "retry_final", refuse)
    monkeypatch.setattr(creative_state, "draft_detail", lambda *_a: now)
    state = _Ficha()
    [e async for e in CreativeState.retry_final_render.fn(state)]
    assert (
        state.action_error
        == SCHEDULED_RETRY_TEXT
        == (
            "Este video ya está programado. Ábrelo en Tu semana y toca Cancelar publicación; "
            "no se borra. Después toca Intentar de nuevo."
        )
    )


async def test_a_scheduled_video_says_what_to_do_on_revisa_el_video(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Panel:
        busy, error, blocked_note = False, "", ""
        panel = SimpleNamespace(piece_id=str(_PIECE), can_retry=True)
        _load_token = 1

        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *_a: object) -> None:
            return None

        async def _identity(self) -> tuple[UUID, UUID]:
            return UUID(int=1), UUID(int=2)

        async def _write_if_current(self, *_a: Any, **_k: Any) -> bool:
            return True

        async def _read(self, _piece: UUID) -> None:
            return None

    def refuse(*_a: Any) -> None:
        raise VideoScheduled()

    monkeypatch.setattr(final_review_state, "retry_review", refuse)
    state = _Panel()
    events = await FinalReviewState.retry.fn(state)
    assert state.blocked_note == SCHEDULED_RETRY_TEXT and not state.busy
    assert len(events) == 1 and "q-final-panel-notice" in str(events[0])


def test_revisa_el_video_paints_why_the_tap_could_not_go_on() -> None:
    assert "blocked_note" in str(final_review_panel())


def test_a_video_joined_again_says_so_in_the_toast() -> None:
    panel = FinalPanelVM(state="other_version", tone="warn", note=REJOINING_TEXT)
    said = str(_retry_events(panel, "")[-1])
    assert "Estamos juntando tus partes otra vez" in said
    assert "Cuando est" in said and "apru" in said


@pytest.mark.parametrize(
    ("state", "card", "said"),
    [
        ("rejoining", {}, REJOINING_TEXT),
        ("failed", {"status_text": JOIN_FAILED_TEXT}, JOIN_FAILED_TEXT),
        ("waiting", {"creating_text": "La parte 2 todavía se está creando."}, "La parte 2"),
        ("waiting", {"approve_hint": "Disponible cuando decidas."}, "Disponible cuando"),
        ("ready", {}, ""),
    ],
)
def test_revisa_el_video_says_joining_only_while_joining(
    monkeypatch: pytest.MonkeyPatch, state: str, card: dict[str, str], said: str
) -> None:
    words = dict.fromkeys(
        ("status_text", "creating_text", "unmade_text", "expired_text", "approve_hint"), ""
    )
    read = SimpleNamespace(state=state, vm=SimpleNamespace(**{**words, **card}))
    monkeypatch.setattr(final_review_provider, "read_card", lambda *_a: read)
    monkeypatch.setattr(final_review_provider, "_charges_again", lambda *_a: False)
    note = final_review_provider.parts_note(UUID(int=1), _PIECE)
    assert note.startswith(said) and bool(note) == bool(said)


@pytest.mark.parametrize(("event_id", "kept"), [("", ""), ("an-event", "programado")])
async def test_the_scheduled_notice_goes_once_the_video_is_off_the_calendar(
    monkeypatch: pytest.MonkeyPatch, event_id: str, kept: str
) -> None:
    class _Panel:
        blocked_note, discard_id, _load_token, _only_failed = "programado", "", 0, False
        open, busy, loading, error, success = True, False, False, "", ""
        panel = FinalPanelVM(piece_id=str(_PIECE))

        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *_a: object) -> None:
            return None

        async def _identity(self) -> tuple[UUID, UUID]:
            return UUID(int=1), UUID(int=2)

    panel = FinalPanelVM(piece_id=str(_PIECE), event_id=event_id)
    monkeypatch.setattr(final_review_state, "load_final_panel", lambda *_a, **_k: (panel, ()))
    state = _Panel()
    await FinalReviewState._read(state, _PIECE, clear_success=False, from_refresh=True)
    assert state.blocked_note == kept


@pytest.mark.parametrize(("status", "toast"), [("generated", True), ("approved", False)])
async def test_a_retry_on_a_parts_video_reads_its_card_again(
    monkeypatch: pytest.MonkeyPatch, status: str, toast: bool
) -> None:
    now = SimpleNamespace(status=status, kind="shot_video", video_draft=NO_VIDEO_DRAFT)
    monkeypatch.setattr(creative_state, "retry_final", lambda *_a: now)
    monkeypatch.setattr(creative_state, "rejoining_text", lambda *_a: REJOINING_TEXT)
    events = [str(e) async for e in CreativeState.retry_final_render.fn(_Ficha())]
    # the card, not the notice the parts page no longer draws
    assert "q-final-video" in events[0] and "q-final-video-notice" not in events[0]
    assert "refresh" in events[-1]
    assert any("Estamos juntando" in e for e in events) is toast


def test_a_failed_join_past_its_time_asks_for_no_confirmation() -> None:
    assert final_state("failed", overdue=True, hour="9:00 a. m.") == (
        "Falta el video final",
        "error",
        "No salió a las 9:00 a. m. porque falta el video final.",
    )


def test_joining_again_is_said_as_news() -> None:
    panel = FinalPanelVM(state="other_version", tone="warn", note=REJOINING_TEXT)
    assert "toast?.info" in str(_retry_events(panel, "")[-1]).replace('"', "")


@pytest.mark.parametrize("uses", [0, 8])
def test_the_seconds_sentence_is_said_only_while_approving_again_is_free(
    monkeypatch: pytest.MonkeyPatch, uses: int
) -> None:
    service = SimpleNamespace(parts_approval_videos=lambda **_k: (uses, None))
    monkeypatch.setattr(final_review_provider, "production_content_service", lambda: service)
    ids = UUID(int=1), _PIECE
    for text in (
        final_review_provider.rejoining_text(*ids),
        final_review_provider.parts_changed_text(*ids),
    ):
        assert ("No usa más segundos de tu mes." in text) is (uses == 0)
    assert final_review_provider.rejoining_text(*ids).startswith("Estamos juntando")


# the box the script finds first is swapped for another one two frames later
_DOM = """
let box = {focus() { document.activeElement = this; this.n = 1; }};
const next = {focus() { document.activeElement = this; this.n = 2; }};
const other = {};
const document = {body: {}, getElementById: () => box};
document.activeElement = document.body;
let frames = 0;
const window = {requestAnimationFrame(go) {
  frames += 1;
  if (frames === 2) { box = next; document.activeElement = MOVED; }
  if (frames < 200) setImmediate(go);
}};
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
@pytest.mark.parametrize(("moved", "focused"), [("document.body", 2), ("other", 0)])
def test_the_focus_follows_the_box_that_replaces_it(moved: str, focused: int) -> None:
    script = (
        _DOM.replace("MOVED", moved)
        + follow_focus_script("q-final-video-notice")
        + "; process.on('exit', () => console.log(JSON.stringify("
        + "[document.activeElement.n || 0, frames])));"
    )
    out = subprocess.run(
        [str(shutil.which("node")), "-e", script], capture_output=True, text=True, check=True
    )
    found, frames = json.loads(out.stdout)
    assert found == focused and frames == 119
