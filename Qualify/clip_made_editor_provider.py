"""m-25389196: what «Editar video» reads of a made Clip: the service's facts, decided by
`clip_made_editor_vm`. Reads only.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from qualify_api.creative.clip_made_read import read_made_clip_facts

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
    facts = read_made_clip_facts(tenant_id, clip_id)
    if facts is None:
        return None
    reason = vm.open_reason(
        facts.brief,
        status=facts.status,
        made=facts.made,
        child=facts.child,
        has_final=any(vm.has_final(p) for p in facts.video_params),
        purged=facts.purged,
        # every part, the removed ones too: what `rearrange` needs the switch on for
        has_ai_parts=facts.has_ai_parts,
        ai_parts_on=facts.ai_parts_on,
        queue_on=facts.queue_on,
    )
    if reason:
        return MadeClipRead(reason, facts.revision)

    parts = {key: vm.PartFile(part_id, video) for key, (part_id, video) in facts.parts.items()}
    avatars = {key for key, made in facts.sources.items() if made.block and made.clip_id == clip_id}
    clip = vm.load(facts.brief, parts=parts, avatar_keys=avatars)
    files = tuple((block.id, block.segment.key) for block in clip.blocks)
    return MadeClipRead("", facts.revision, clip, files)
