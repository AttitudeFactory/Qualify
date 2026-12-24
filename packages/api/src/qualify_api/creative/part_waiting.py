"""A «Sigue a la anterior» part that only waits for the part before it (m-25389771 for
the Clip's AI parts, m-25390377 for a video by parts): the one rule of «was the provider
already asked for it» and what «Quitar» does to the worker's turn when it was not. The
screens and the actions of both flows read it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any
from uuid import UUID

from qualify_creative.schemas import ContentBrief
from sqlalchemy import text

from qualify_api.creative.fsm import DRAFTING


def asked_sql(draft: str) -> str:
    """SQL boolean: the provider was already asked (or may be at any moment) for the
    current revision of the `content_drafts` row aliased `draft` (a literal of this code,
    never input). Steps below 0 are frozen inputs, not requests."""
    return f"""
        (EXISTS (SELECT 1 FROM creative_pipeline_steps s
                 WHERE s.draft_id = {draft}.id AND s.revision = {draft}.revision
                   AND s.step >= 0)
         OR EXISTS (SELECT 1 FROM creative_vendor_tasks t
                    WHERE t.draft_id = {draft}.id AND t.revision = {draft}.revision)
         OR EXISTS (SELECT 1 FROM creative_jobs q
                    WHERE q.draft_id = {draft}.id AND q.revision = {draft}.revision
                      AND (q.vendor_task_id IS NOT NULL OR q.status <> 'queued')))
    """


def holds_removal(follower_status: str, follower_asked: bool) -> bool:
    """Whether the part that continues another one keeps it from being removed: only while
    it is being made AND the provider was already asked for it. One that only waits
    becomes «Nueva». Pure."""
    return follower_status == DRAFTING and follower_asked


def take_run(session: Any, draft_id: UUID) -> None:
    """Take the preparation run of a part that waits from any worker holding it (its next
    write fails on the lost lease, so it cannot capture a request of the old brief) and
    wake it. Holds the run's row until the commit; a refusal later rolls all of it back."""
    session.execute(
        text("""
        INSERT INTO creative_pipeline_runs AS r
            (tenant_id, draft_id, revision, phase, pipeline_version)
        SELECT tenant_id, id, revision, 'generation', pipeline_version
        FROM content_drafts WHERE id = :p
        ON CONFLICT (tenant_id, draft_id, revision, phase)
        DO UPDATE SET dirty_version = r.dirty_version + 1,
            lease_token = NULL, lease_until = NULL
    """),
        {"p": draft_id},
    )


def refreeze_step(
    session: Any,
    draft_id: UUID,
    revision: int,
    transform: Callable[[ContentBrief], ContentBrief],
) -> None:
    """A part that waited already froze its inputs (step -1), and the worker replays
    those: the frozen brief is rewritten with `transform` too. Only for a part the
    provider was never asked for."""
    where = """
        WHERE draft_id = :p AND revision = :r AND phase = 'generation' AND step = -1
    """
    params = {"p": draft_id, "r": revision}
    request = session.execute(
        text("SELECT request FROM creative_pipeline_steps" + where), params
    ).scalar()
    if request is None:
        return
    frozen = ContentBrief.model_validate(
        request["brief"], context={"preserve_stored_logo_mode": True}
    )
    request = {**request, "brief": transform(frozen).model_dump(mode="json")}
    session.execute(
        text("UPDATE creative_pipeline_steps SET request = CAST(:q AS jsonb)" + where),
        {**params, "q": json.dumps(request)},
    )
