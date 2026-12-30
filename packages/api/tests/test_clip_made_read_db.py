"""m-25389196 against Postgres: the facts «Editar video» reads of a made Clip, and none
for another business."""

from __future__ import annotations

from uuid import uuid4

import pytest
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creative.clip_made_read import read_made_clip_facts

from .test_clip_mixed_db import _assembled, _made

pytestmark = pytest.mark.db


def test_the_facts_of_a_made_clip_are_read_only_by_its_business(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _made(monkeypatch)
    _assembled(world)
    tenant, made = world["tenant"], world["made"]
    draft = world["repo"].get_draft(tenant_id=tenant, draft_id=made.clip_id)

    facts = read_made_clip_facts(tenant, made.clip_id)

    assert facts is not None
    assert (facts.status, facts.revision) == ("generated", draft.revision)
    assert facts.brief == world["repo"].get_brief(tenant_id=tenant, brief_id=draft.brief_id)
    assert (facts.made, facts.child, facts.purged) == (True, False, False)
    assert (facts.has_ai_parts, facts.ai_parts_on, facts.queue_on) == (True, True, True)
    assert {part_id for part_id, _video in facts.parts.values()} == set(made.part_ids)
    assert {s.block_id for s in facts.sources.values()} == set(made.block_ids)
    assert read_made_clip_facts(uuid4(), made.clip_id) is None


@pytest.mark.parametrize(
    ("assignment", "status", "purged"),
    [("status = 'approved'", "approved", False), ("media_purged_at = now()", "generated", True)],
)
def test_an_approved_or_expired_clip_with_ai_parts_and_an_avatar_is_read_without_failing(
    monkeypatch: pytest.MonkeyPatch, assignment: str, status: str, purged: bool
) -> None:
    world = _made(monkeypatch)
    _assembled(world)
    tenant, made = world["tenant"], world["made"]

    def set_(what: str) -> None:
        with tenant_session(tenant) as session:
            session.execute(
                text(f"UPDATE content_drafts SET {what} WHERE id = :d"), {"d": made.clip_id}
            )

    set_(assignment)
    try:
        facts = read_made_clip_facts(tenant, made.clip_id)

        assert facts is not None
        assert (facts.status, facts.purged) == (status, purged)
        assert set(part_id for part_id, _video in facts.parts.values()) == set(made.part_ids)
        assert {s.block_id for s in facts.sources.values()} == set(made.block_ids)
    finally:
        # a purged row left behind is picked up by other `db` tests
        set_("media_purged_at = NULL")
