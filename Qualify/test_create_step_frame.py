"""PASOS-5: the creation steps (m-24985141: the product is optional, chosen in «Qué
mostrar» — never a step of its own), history and session-only resume."""

from __future__ import annotations

from uuid import UUID

import pytest
from reflex.istate.data import ReflexURL, RouterData

from . import creative_state as module
from .creative_state import CreativeState
from .creative_vm import DraftVM
from .generation_state import GenerationState
from .ui.steps_vm import DIR_BACK


def _chosen() -> CreativeState:
    state = CreativeState()
    state.selected_product_id = "catalog-product"
    state.brief_topic = "El almuerzo de hoy"
    return state


def test_the_flow_opens_on_que_mostrar_and_its_first_step_has_no_back() -> None:
    """m-24985141: «Qué mostrar» is step 1 — no product screen before it."""
    state = _chosen()
    state.gen_category, state.brief_kind = "clip", "clip"
    assert state.create_step_n == 1
    assert state.create_step_m == len(state._gen_steps())
    assert state.create_step_title == "Qué mostrar"  # QUALIFY_CLIP_EDITOR off (default)
    assert not state.create_has_back
    assert state.create_back() is None
    assert state.create_step_n == 1
    assert state.brief_topic == "El almuerzo de hoy"
    assert state.selected_product_id == "catalog-product"


def test_with_the_clip_editor_on_step_1_is_arma_tu_video(monkeypatch: pytest.MonkeyPatch) -> None:
    """m-25026621: with `QUALIFY_CLIP_EDITOR` on, a Clip's step 1 is the editor."""
    from . import clip_editor_vm

    monkeypatch.setattr(clip_editor_vm, "CLIP_EDITOR_ON", True)
    state = _chosen()
    state.gen_category, state.brief_kind = "clip", "clip"
    assert state.create_step_n == 1
    assert state.create_step_title == "Arma tu video"
    assert not state.create_has_back


def test_without_a_product_siguiente_is_never_blocked() -> None:
    """m-24985141: no product, no block — and never «Elige un producto para continuar.»."""
    state = CreativeState()
    state.brief_topic = "El almuerzo de hoy"  # m-25434925: step 1 here asks for it
    assert state.create_primary_label == "Siguiente"
    assert not state.create_primary_disabled
    assert state.create_reason == ""
    state.create_continue()
    assert state.create_step_n == 2
    state._show_create_step(99)
    assert state.create_step_n == state.create_step_m
    assert state.create_reason != "Elige un producto para continuar."


def test_an_address_opens_any_step_without_a_product() -> None:
    state = CreativeState()
    state._show_create_step(3)
    assert state.create_step_n == 3
    state._show_create_step(0)
    assert state.create_step_n == 1


def test_step_navigation_and_summary_edit_preserve_the_brief() -> None:
    state = _chosen()
    state.next_view()
    assert state.create_step_n == 2
    event = state.prev_view()
    assert state.create_step_n == 1
    assert state.gen_direction == DIR_BACK
    assert "qStepGo" in str(event)
    state.gen_step = len(state._gen_steps()) - 1
    state.edit_view("topic")
    assert state.gen_direction == DIR_BACK
    assert state.brief_topic == "El almuerzo de hoy"


def test_result_back_reopens_review_and_create_another_restarts_the_form() -> None:
    state = _chosen()
    state.generator_view = "result"
    assert state.create_step_n == state.create_step_m
    state.create_back()
    assert state.generator_view == "form"
    assert state.gen_is_last_view
    state.generator_view = "result"
    event = state.new_generation()
    assert state.create_step_n == 1
    assert "main.q-panel" in str(event)
    assert "window.scrollTo" not in str(event)
    assert state.brief_topic == "El almuerzo de hoy"


def test_later_leaves_for_inicio_without_resetting_the_session_draft() -> None:
    state = _chosen()
    state.next_view()
    event = state.save_for_later()
    assert '"/"' in str(event)
    assert state.create_resume_pending
    state.leave_create_frame()
    assert not state.create_entered
    assert state.create_step_n == 2
    assert state.brief_topic == "El almuerzo de hoy"


def test_going_back_while_a_draft_generates_does_not_enable_a_second_paid_call() -> None:
    state = _chosen()
    state.generator_view = "result"
    state.gen_draft_id = "pending-draft"
    state.gen_draft = DraftVM(
        draft_id="pending-draft",
        status="drafting",
        status_label="",
        status_tone="",
        is_drafting=True,
    )
    state.create_back()
    assert state.generator_view == "form"
    assert state.gen_generating
    assert state.create_primary_disabled
    assert state.create_continue() is None


async def test_pending_draft_keeps_polling_after_returning_to_the_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _chosen()
    state.generator_view = "result"
    state.gen_draft_id = "b0000000-0000-4000-8000-000000000001"
    state.create_back()
    done = DraftVM(draft_id=state.gen_draft_id, status="generated", status_label="", status_tone="")

    async def ids(_state):
        return (UUID("a0000000-0000-4000-8000-000000000001"), None, None)

    monkeypatch.setattr(CreativeState, "_session_ids", ids)
    monkeypatch.setattr(module, "draft_detail", lambda *_args: done)
    monkeypatch.setattr(module, "_generation_done_events", lambda _outcome: [])
    # m-24973458: the only event is the menu's ring being told a piece is watched
    assert [event async for event in CreativeState.poll_generator.fn(state)] == [
        GenerationState.refresh
    ]
    assert state.gen_draft == done
    assert not state.gen_generating
    assert not state.create_primary_disabled


def test_mobile_kind_picker_opens_on_demand_and_closes_after_a_choice() -> None:
    state = _chosen()
    assert not state.create_options_open
    state.toggle_create_options()
    assert state.create_options_open
    state.choose_category("image")
    assert state.gen_category == "image"
    assert not state.create_options_open
    assert state.selected_product_id == "catalog-product"
    assert state.brief_topic == "El almuerzo de hoy"
    state.toggle_create_options()
    state.open_variations()
    assert not state.create_options_open


def test_cancelled_generation_cannot_be_opened_from_the_sticky_review_action() -> None:
    from .creative_vm import queue_vm

    state = _chosen()
    state.generator_view = "result"
    state.gen_draft_id = "cancelled-draft"
    state.gen_draft = DraftVM(
        draft_id=state.gen_draft_id,
        status="failed",
        status_label="Cancelado",
        status_tone="gray",
        is_failed=True,
        queue=queue_vm(cancelled=True),
    )
    assert state.create_primary_disabled
    assert state.create_reason == "Cancelamos tu video. Te devolvimos la creación."
    assert state.create_continue() is None


def test_a_cancelled_change_leaves_the_clip_ready_to_review() -> None:
    from .creative_vm import queue_vm

    state = _chosen()
    state.generator_view = "result"
    state.gen_draft_id = "kept-draft"
    state.gen_draft = DraftVM(
        draft_id=state.gen_draft_id,
        status="generated",
        status_label="Listo",
        status_tone="green",
        queue=queue_vm(cancelled=True, kept_previous=True, refunded_previews=1),
    )
    assert state.gen_is_done
    assert not state.create_primary_disabled
    assert not state.create_reason.startswith("Cancelamos")


def test_invalid_cold_step_without_a_product_returns_guarded_entry_ack() -> None:
    state = CreativeState()
    state.router = RouterData(url=ReflexURL("http://localhost:3000/create?paso=99"))
    event = state.enter_create_step()
    assert state.create_step_n == state.create_step_m  # out of range: the nearest step
    assert state.create_entry_epoch == 1
    assert "__qStepEntry" in str(event)
    assert "99" in str(event)
    assert state.create_entered


@pytest.mark.parametrize("saved_step", [1, 3])
def test_remount_restores_generator_readiness_and_keeps_saved_steps(saved_step: int) -> None:
    """A frame cleanup after route entry must not leave a returning visit loading forever."""
    from .content_generator import _generator_frame

    state = _chosen() if saved_step > 1 else CreativeState()
    state.router = RouterData(url=ReflexURL("http://localhost:3000/create"))
    state._show_create_step(saved_step)
    topic, product = state.brief_topic, state.selected_product_id
    state.enter_create_step()

    # Replay the frame's real lifecycle bindings, including StrictMode's effect replay.
    frame = _generator_frame()
    for trigger in ("on_unmount", "on_mount"):
        for event in frame.event_triggers[trigger].events:
            event.handler.fn(state)

    assert state.create_entered
    assert not state.create_loading
    assert state.create_step_n == saved_step
    assert (state.brief_topic, state.selected_product_id) == (topic, product)
