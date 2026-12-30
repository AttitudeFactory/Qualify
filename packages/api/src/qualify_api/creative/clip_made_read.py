"""m-25389196: what «Editar video» reads of a made Clip, through `tenant_session` (RLS).
Facts only, and reads only: nothing is decided, locked, written or charged.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from qualify_creative.schemas import ContentBrief
from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from qualify_api.creative import models as orm
from qualify_api.creative.clip_ai_parts import AiPartVideo, PostgresAiPartsStore
from qualify_api.creative.clip_avatar import (
    GeneratedSource,
    db_generated_sources,
    is_generated_file,
)
from qualify_api.creative.parts import PartChangeRefused, refuse_if_parent_purged
from qualify_api.creative.queue_dispatch import queue_on_or_off
from qualify_api.creative.service import PostgresContentRepository
from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on


@dataclass(frozen=True)
class MadeClipFacts:
    """A draft as «Editar video» needs it. `brief` is the one the read of the draft that gave
    `revision` named, fetched afterwards on its own. `video_params`: the asset params of its
    active version. `has_ai_parts` counts the removed parts too. `parts`: by stretch key,
    `(part id, its kept video)` of the files that are an AI part's; `sources`: the other
    files the generator made."""

    status: str
    revision: int
    brief: ContentBrief
    child: bool
    made: bool
    purged: bool
    has_ai_parts: bool
    ai_parts_on: bool
    queue_on: bool
    video_params: tuple[Mapping[str, Any] | None, ...] = ()
    parts: Mapping[str, tuple[UUID, AiPartVideo | None]] = field(default_factory=dict)
    sources: Mapping[str, GeneratedSource] = field(default_factory=dict)


def read_made_clip_facts(tenant_id: UUID, clip_id: UUID) -> MadeClipFacts | None:
    """None for no draft of this business (RLS), or one with no brief. Blocking."""
    with tenant_session(tenant_id) as session:
        draft = session.get(orm.ContentDraft, clip_id)
        if draft is None:
            return None
        status, revision, brief_id = draft.status, draft.revision, draft.brief_id
        child = draft.parent_draft_id is not None
        version_id = draft.active_version_id
        params = (
            ()
            if version_id is None
            else tuple(
                session.scalars(
                    select(orm.ImageAsset.params).where(
                        orm.ImageAsset.draft_id == clip_id,
                        orm.ImageAsset.version_id == version_id,
                    )
                )
            )
        )
        try:
            refuse_if_parent_purged(session, clip_id)
            purged = False
        except PartChangeRefused:
            purged = True
    brief = PostgresContentRepository().get_brief(tenant_id=tenant_id, brief_id=brief_id)
    if brief is None:
        return None

    keys = [
        s.key
        for s in brief.media.segments
        if s.kind == "video" and is_generated_file(tenant_id, s.key)
    ]
    store = PostgresAiPartsStore()
    played = store.played(tenant_id=tenant_id, clip_id=clip_id, keys=keys) if keys else {}
    videos = {
        part_id: store.part_video(tenant_id=tenant_id, part_id=part_id)
        for part_id in set(played.values())
    }
    rest = [key for key in keys if key not in played]
    return MadeClipFacts(
        status=status,
        revision=revision,
        brief=brief,
        child=child,
        made=version_id is not None,
        purged=purged,
        has_ai_parts=bool(store.parts_of(tenant_id=tenant_id, clip_id=clip_id)),
        ai_parts_on=clip_ai_parts_on(),
        queue_on=queue_on_or_off(),  # as `rearrange` reads it
        video_params=params,
        parts={key: (part_id, videos[part_id]) for key, part_id in played.items()},
        sources=db_generated_sources(tenant_id, rest) if rest else {},
    )
