"""m-25406906: «Descartar» on an approved card whose video final failed."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest

from . import creative_pages, gallery_state, planner_provider
from .gallery_state import GalleryState
from .test_campaigns_ui import _PostVar
from .test_gallery import _post

POST_ID = "d0000000-0000-4000-8000-000000000003"
TENANT_ID = UUID("a0000000-0000-4000-8000-000000000001")


def test_the_card_offers_discard_on_the_server_verdict() -> None:
    assert "can_discard_failed" in str(creative_pages._gallery_card(_PostVar))
    assert not _post("a").can_discard_failed
    assert _post("a", can_discard_failed=True).can_discard_failed


def test_only_approved_posts_are_asked_about_and_a_failed_read_offers_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    posts = [
        SimpleNamespace(post_id=UUID(int=n), lifecycle_status=status)
        for n, status in enumerate(("approved", "generated", "published"), 1)
    ]
    asked: list[list[UUID]] = []

    def read(*, tenant_id: UUID, draft_ids: list[UUID]) -> frozenset[UUID]:
        asked.append(list(draft_ids))
        return frozenset(draft_ids)

    monkeypatch.setattr(planner_provider, "failed_final_discardable", read)
    assert planner_provider._failed_discardable(TENANT_ID, posts) == {UUID(int=1)}
    assert asked == [[UUID(int=1)]]

    def broken(**_kw: object) -> frozenset[UUID]:
        raise RuntimeError("down")

    monkeypatch.setattr(planner_provider, "failed_final_discardable", broken)
    assert planner_provider._failed_discardable(TENANT_ID, posts) == frozenset()


async def _confirm(
    monkeypatch: pytest.MonkeyPatch, *, failed_final: bool, refuse: bool = False
) -> tuple[list[str], list[str]]:
    calls: list[str] = []

    async def tenant(_self: object) -> UUID:
        return TENANT_ID

    def new_path(**_kw: object) -> None:
        calls.append("failed_final")
        if refuse:
            raise gallery_state.FailedFinalNotDiscardable(POST_ID)

    monkeypatch.setattr(GalleryState, "_tenant", tenant)
    monkeypatch.setattr(gallery_state, "acting_user_id", lambda tenant_id: tenant_id)
    monkeypatch.setattr(gallery_state, "discard_failed_final", new_path)
    monkeypatch.setattr(gallery_state, "reject_draft", lambda *_a, **_kw: calls.append("reject"))

    class _State(SimpleNamespace):
        async def __aenter__(self) -> _State:
            return self

        async def __aexit__(self, *_exc: object) -> None:
            return None

    state = _State(
        posts=[_post(POST_ID, can_discard_failed=failed_final)],
        busy_post_id="",
        reject_post_id="",
        reject_post_title="",
        reject_post_own=False,
        reject_post_failed_final=False,
    )
    state._tenant = lambda: tenant(state)
    GalleryState.ask_reject_post.fn(state, POST_ID, "Promo")
    events = [str(e) async for e in GalleryState.confirm_reject_post.fn(state)]
    return calls, events


@pytest.mark.parametrize(("failed_final", "path"), [(True, "failed_final"), (False, "reject")])
async def test_confirming_takes_the_path_of_the_card(
    monkeypatch: pytest.MonkeyPatch, failed_final: bool, path: str
) -> None:
    calls, events = await _confirm(monkeypatch, failed_final=failed_final)
    assert calls == [path]
    assert any("Publicación descartada." in e for e in events)


async def test_a_refusal_says_the_usual_error_and_reads_the_gallery_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls, events = await _confirm(monkeypatch, failed_final=True, refuse=True)
    assert calls == ["failed_final"]
    assert len(events) == 2 and "reload" in events[1]
    assert not any("descartada" in e for e in events)
