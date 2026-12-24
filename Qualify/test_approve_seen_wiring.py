"""m-25384385: what each screen reads is what its «Aprobar» sends, from the reader's row to
the approval, and a refusal on «Variaciones» is brought into sight."""

from __future__ import annotations

import inspect
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest
from qualify_api.creative.image_pipeline.text_edit import SEEN_CHANGED_TEXT, ApprovalUnseen
from qualify_api.planner.post_reader import ApprovalStatus, PostSummary

from . import creative_provider, planner_drawer, planner_provider, variations_provider
from .creative_state import _show_action_error
from .planner_state import PlannerState
from .planner_vm import SEE_PIECE_LABEL, EventDetailVM
from .test_action_error_visible import _scripts
from .variations_state import VARIATIONS_ERROR_ID, VariationsState
from .variations_view import variations_view
from .variations_vm import build_angle_vm

_TENANT = UUID("a0000000-0000-4000-8000-000000000001")
_POST = UUID("b0000000-0000-4000-8000-000000000002")
_EVENT = "c0000000-0000-4000-8000-000000000003"


def _summary() -> PostSummary:
    return PostSummary(
        post_id=_POST,
        brand_id=_TENANT,
        title="Promo",
        approval=ApprovalStatus.PENDING,
        images_seen="painted",
    )


@pytest.fixture
def approvals(monkeypatch) -> list[str]:
    sent: list[str] = []
    draft = SimpleNamespace(variants=(SimpleNamespace(variant_id=str(_POST), passed=True),))
    monkeypatch.setattr(planner_provider, "acting_user_id", lambda tenant_id: _TENANT)
    monkeypatch.setattr(creative_provider, "draft_detail", lambda t, d: draft)
    monkeypatch.setattr(
        creative_provider, "approve_draft", lambda t, d, v, u, seen: sent.append(seen)
    )
    return sent


async def _tenant(self) -> UUID:
    return _TENANT


def test_the_gallery_card_carries_what_the_reader_read() -> None:
    assert planner_provider._post_option(_summary()).images_seen == "painted"


async def test_the_event_panel_sends_what_the_reader_read(monkeypatch, approvals) -> None:
    event = SimpleNamespace(
        id=UUID(_EVENT),
        post_id=_POST,
        connection_id=_TENANT,
        scheduled_at=datetime(2026, 12, 28, 15, tzinfo=UTC),
        status="scheduled",
        revision=1,
        destination="",
        output_port=None,
        goals=(),
        publish_attempt_id=None,
    )
    note = "Si es para tus clientes, agrégalo con «Cambiar el texto de la imagen»."
    post = replace(_summary(), style_notes=(note,))
    planned = SimpleNamespace(event=event, post=post, expired=False, tags=())
    service = SimpleNamespace(get=lambda **_: planned)
    monkeypatch.setattr(planner_provider, "production_planner_service", lambda: service)
    monkeypatch.setattr(planner_provider, "_connection_index", lambda tenant_id: ({}, ()))
    monkeypatch.setattr(PlannerState, "_tenant", _tenant)
    state = PlannerState()
    state.detail = planner_provider.event_detail(_TENANT, _EVENT)
    assert isinstance(state.detail, EventDetailVM)
    # the panel has none of those buttons: its own leads to them (m-25042550)
    assert state.detail.style_notes == (
        f"Si es para tus clientes, toca «{SEE_PIECE_LABEL}» y agrégalo con «Cambiar el texto de la "
        "imagen».",
    )
    assert "SEE_PIECE_LABEL," in inspect.getsource(planner_drawer._detail_body)
    _ = [e async for e in PlannerState.approve_post_from_detail.fn(state)]
    assert approvals == ["painted"]


async def test_a_variations_tile_sends_its_value_and_shows_the_refusal(monkeypatch) -> None:
    sent: list[str] = []
    angle = SimpleNamespace(
        id=_POST,
        position=1,
        title="",
        scene="",
        composition="",
        hook="",
        cta="",
        rationale="",
        status="queued",
        draft_id=_POST,
        awareness_level=None,
        failure_reason=None,
        failure_detail=None,
    )
    view = SimpleNamespace(
        angle=angle,
        draft_status="generated",
        preview_key=None,
        images_seen="painted",
        hook="",
        caption="",
        price_conflicts=(),
        price_problem=None,
        draft_failure_detail=None,
        warnings=(),
        can_discard=True,
        can_retry=False,
        can_approve=True,
        can_edit=True,
        can_regenerate=False,
        saved=False,
        can_save=False,
    )

    def approve_angle(*, seen: str, **_: object) -> None:
        sent.append(seen)
        raise ApprovalUnseen(SEEN_CHANGED_TEXT)

    async def session(self) -> tuple[UUID, UUID, UUID]:
        return _TENANT, _TENANT, _TENANT

    async def unchanged(self, tenant_id: UUID, set_id: str) -> None:
        return None

    service = SimpleNamespace(approve_angle=approve_angle)
    monkeypatch.setattr(variations_provider, "_service", lambda: service)
    monkeypatch.setattr(VariationsState, "_session_ids", session)
    monkeypatch.setattr(VariationsState, "_read_set", unchanged)
    state = VariationsState()
    state.angles = [build_angle_vm(view, lambda key: "")]
    events = [e async for e in VariationsState.approve_angle.fn(state, str(_POST))]
    assert sent == ["painted"] and state.error == SEEN_CHANGED_TEXT
    assert _scripts(events) == _scripts(_show_action_error(VARIATIONS_ERROR_ID))
    assert VARIATIONS_ERROR_ID in str(variations_view())
