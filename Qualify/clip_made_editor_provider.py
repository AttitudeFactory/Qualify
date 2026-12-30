"""m-25389196: what «Editar video» reads of a made Clip, through `tenant_session` (RLS).
Reads only: nothing is locked, written or charged (`clip_made_editor_vm` does the rest).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from qualify_api.creative import models as orm
from qualify_api.creative.clip_ai_parts import PostgresAiPartsStore
from qualify_api.creative.clip_avatar import db_generated_sources, is_generated_file
from qualify_api.creative.parts import PartChangeRefused, refuse_if_parent_purged
from qualify_api.creative.queue_dispatch import queue_on_or_off
from qualify_api.creative.service import PostgresContentRepository
from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on
from qualify_shared.db.session import tenant_session
from sqlalchemy import select

from . import clip_made_editor_vm as vm


@dataclass(frozen=True)
class MadeClipRead:
    """`reason` ("" = it can be opened, `clip` is then set) and the Clip's `revision` it
    was read at. `files`: `(block id, the file it plays)` of each block, for the screen to
    mark the missing ones (whether they are there is the server's to check)."""

    reason: str
    revision: int
    clip: vm.MadeClip | None = None
    files: tuple[tuple[str, str], ...] = ()


def read_made_clip(tenant_id: UUID, clip_id: UUID) -> MadeClipRead | None:
    """The made Clip for the editor; None for no Clip of this business (RLS). Blocking."""
    with tenant_session(tenant_id) as session:
        draft = session.get(orm.ContentDraft, clip_id)
        if draft is None:
            return None
        status, revision, brief_id = draft.status, draft.revision, draft.brief_id
        child = draft.parent_draft_id is not None
        version_id = draft.active_version_id
        params = (
            []
            if version_id is None
            else list(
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
    reason = vm.open_reason(
        brief,
        status=status,
        made=version_id is not None,
        child=child,
        has_final=any(vm.has_final(p) for p in params),
        purged=purged,
        # every part, the removed ones too: what `rearrange` needs the switch on for
        has_ai_parts=bool(store.parts_of(tenant_id=tenant_id, clip_id=clip_id)),
        ai_parts_on=clip_ai_parts_on(),
        queue_on=queue_on_or_off(),  # as `rearrange` reads it
    )
    if reason:
        return MadeClipRead(reason, revision)

    videos = {
        part_id: store.part_video(tenant_id=tenant_id, part_id=part_id)
        for part_id in set(played.values())
    }
    parts = {key: vm.PartFile(part_id, videos[part_id]) for key, part_id in played.items()}
    rest = [key for key in keys if key not in played]
    sources = db_generated_sources(tenant_id, rest) if rest else {}
    avatars = {key for key, made in sources.items() if made.block and made.clip_id == clip_id}
    clip = vm.load(brief, parts=parts, avatar_keys=avatars)
    files = tuple((block.id, block.segment.key) for block in clip.blocks)
    return MadeClipRead("", revision, clip, files)
