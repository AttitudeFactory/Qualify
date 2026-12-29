"""m-25129410: with `QUALIFY_CLIP_EDITOR` and `QUALIFY_CLIP_AI_PARTS` both on no NEW video
by parts (`SHOT_VIDEO` parent) is made; the ones already made go on as before."""

from __future__ import annotations

from uuid import uuid4

import pytest

from qualify_api.creative.parts import PartChanges, PartsVideoRetired, video_by_parts_retired

from .test_creative_parts import (
    BRAND_ID,
    FOUR_PARTS,
    TENANT_ID,
    USER_ID,
    parent_brief,
    world,
)

SWITCHES = [("on", "on", True), ("off", "on", False), ("on", "off", False), ("", "", False)]


def _switch(monkeypatch: pytest.MonkeyPatch, editor: str, ai_parts: str) -> None:
    monkeypatch.setenv("QUALIFY_CLIP_EDITOR", editor)
    monkeypatch.setenv("QUALIFY_CLIP_AI_PARTS", ai_parts)


@pytest.mark.parametrize(("editor", "ai_parts", "retired"), SWITCHES)
def test_create_and_recreate_make_no_new_parent(
    monkeypatch: pytest.MonkeyPatch, editor: str, ai_parts: str, retired: bool
) -> None:
    _switch(monkeypatch, "off", "off")
    _, content, repo, ledger, dispatcher, _, parent = world()
    _switch(monkeypatch, editor, ai_parts)
    assert video_by_parts_retired() is retired
    drafts, rows = len(repo.drafts), dict(ledger.rows)

    def create() -> object:
        return content.create_draft(
            tenant_id=TENANT_ID,
            brand_id=BRAND_ID,
            brief=parent_brief(*FOUR_PARTS),
            user_id=USER_ID,
        )

    def recreate() -> object:
        return content.recreate(tenant_id=TENANT_ID, draft_id=parent, user_id=USER_ID)

    if not retired:
        create()
        recreate()
        assert len(repo.drafts) == drafts + 2
        return
    for make in (create, recreate):
        with pytest.raises(PartsVideoRetired):
            make()
    assert len(repo.drafts) == drafts and ledger.rows == rows and dispatcher.calls == []


def test_an_existing_video_still_makes_and_redoes_its_parts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _switch(monkeypatch, "off", "off")
    parts, content, repo, _, _, _, parent = world()
    _switch(monkeypatch, "on", "on")
    assert content.get_draft(tenant_id=TENANT_ID, draft_id=parent) is not None
    ids = parts.create_parts(tenant_id=TENANT_ID, parent_id=parent, user_id=USER_ID)
    for child in ids:
        content.run_generation(tenant_id=TENANT_ID, draft_id=child)
    child = parts.regenerate_part(
        tenant_id=TENANT_ID,
        parent_id=parent,
        part_index=2,
        changes=PartChanges(description="Papas recién fritas."),
        user_id=USER_ID,
    )
    assert child == ids[1] and repo.drafts[child].revision == 2


def test_the_balance_is_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    _switch(monkeypatch, "off", "off")
    _, content, *_ = world()
    content._creations = object()  # type: ignore[assignment]  # any read would raise
    _switch(monkeypatch, "on", "on")
    with pytest.raises(PartsVideoRetired):
        content.create_draft(
            tenant_id=TENANT_ID,
            brand_id=BRAND_ID,
            brief=parent_brief(*FOUR_PARTS),
            user_id=USER_ID,
        )


def test_a_repeated_request_still_returns_its_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    """A retry of a request made before the switches: its draft, not a refusal."""
    _switch(monkeypatch, "off", "off")
    _, content, repo, *_, parent = world()
    _switch(monkeypatch, "on", "on")
    repo.draft_id_for_request = lambda **_: parent  # type: ignore[attr-defined]
    drafts = len(repo.drafts)
    again = content.create_draft(
        tenant_id=TENANT_ID,
        brand_id=BRAND_ID,
        brief=parent_brief(*FOUR_PARTS),
        user_id=USER_ID,
        request_key=uuid4(),
    )
    assert again == parent and len(repo.drafts) == drafts


def test_another_version_of_an_existing_parent_is_still_made(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _switch(monkeypatch, "off", "off")
    _, content, repo, _, dispatcher, _, parent = world()
    _switch(monkeypatch, "on", "on")
    drafts, before = len(repo.drafts), repo.drafts[parent].revision
    content.reject(
        tenant_id=TENANT_ID,
        draft_id=parent,
        reason="Pediste otra versión",
        user_id=USER_ID,
        regenerate=True,
    )
    assert repo.drafts[parent].revision == before + 1 and len(repo.drafts) == drafts
    assert dispatcher.calls == [(TENANT_ID, parent)]
