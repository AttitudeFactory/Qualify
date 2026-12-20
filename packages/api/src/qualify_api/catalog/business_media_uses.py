"""«Usada en»: the publications that use one Galería medium (m-25264116, epic m-25264110).

`media_uses(tenant_id=..., media_id=...)` answers the file detail sheet: one
`PostSummary` per publication (top-level piece) that uses the medium, newest first —
the same summary the planner's gallery shows (title, `thumbnail_url` as a raw key the app
mints, `lifecycle_status`, `caption_excerpt`, `detail_href` = `/drafts/{id}`), so the
sheet renders and opens it like any other card (`planner.gallery.gallery_state` gives the
card's state). Empty = not used yet.

**What counts as «used».** ADR 49 §2.6's delete lock (`piece_media_refs`, m-25017286) is
not built yet, so there is no guard to share; this reads every place a piece records a
Galería medium today:

- the piece's brief (`content_briefs.source_media_key`, `media`, `video_plan`,
  `constraints`) naming any file under the medium's folder `gallery/{tenant}/{media_id}/`
  — in practice the pieces «Crear publicación con estas» makes (`gallery_piece.py` slides
  and single pieces), plus any plan that kept the original R2 key as text;
- `piece_layers.base_media_ref = 'n:{media_id}'` (no writer yet; ready for «Usar mi foto»).

NOT covered: the generator's «Elegir de tu Galería» (`Qualify/gen_gallery_pick_provider.py`)
COPIES the medium to `t/{tenant}/uploads/gallery/<new>` and keeps no medium id, so a Clip or
part that took a medium that way is not found. Removed parts (`part_removed_at`) do not count.

A part (a Clip's AI part, a part of a video by parts) counts for its parent piece. When
`piece_media_refs` lands, add it here so «used» means the same in both places.

Everything goes through `tenant_session`: another business's medium matches nothing.
"""

from __future__ import annotations

from uuid import UUID

from qualify_shared.db.session import tenant_session
from qualify_shared.objects.keys import gallery_media_prefix
from sqlalchemy import Text, cast, func, or_, select

from qualify_api.creative.models import ContentBrief, ContentDraft, PieceLayer
from qualify_api.planner.draft_post_reader import DraftPostReader
from qualify_api.planner.post_reader import PostSummary

#: `piece_layers.base_media_ref` prefix of a business medium (`gallery_piece.py` format).
BUSINESS_MEDIA_REF = "n:"


def pieces_using(*, tenant_id: UUID, media_id: UUID) -> tuple[UUID, ...]:
    """Ids of the pieces (a part maps to its parent) that use the medium, newest first."""
    folder = gallery_media_prefix(tenant_id, media_id)  # UUIDs only: no LIKE wildcard
    # shortcut: unindexed scan of the tenant's briefs per call; fine at today's volumes,
    # replace with `piece_media_refs` (m-25017286) when it lands.
    brief_text = func.concat_ws(
        " ",
        ContentBrief.source_media_key,
        cast(ContentBrief.media, Text),
        cast(ContentBrief.video_plan, Text),
        cast(ContentBrief.constraints, Text),
    )
    in_layer = select(PieceLayer.draft_id).where(
        PieceLayer.base_media_ref == f"{BUSINESS_MEDIA_REF}{media_id}"
    )
    piece = func.coalesce(ContentDraft.parent_draft_id, ContentDraft.id)
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            select(piece, func.max(ContentDraft.created_at))
            .join(ContentBrief, ContentBrief.id == ContentDraft.brief_id)
            .where(
                ContentDraft.part_removed_at.is_(None),
                or_(brief_text.contains(folder), ContentDraft.id.in_(in_layer)),
            )
            .group_by(piece)
            .order_by(func.max(ContentDraft.created_at).desc(), piece)
        ).all()
    return tuple(row[0] for row in rows)


def media_uses(
    *, tenant_id: UUID, media_id: UUID, reader: DraftPostReader | None = None
) -> tuple[PostSummary, ...]:
    """The publications using the medium, newest first; `()` when none (or not this
    tenant's). Loose AI tries and deeper parts are left out by `get_many` (top-level only)."""
    ids = pieces_using(tenant_id=tenant_id, media_id=media_id)
    if not ids:
        return ()
    found = (reader or DraftPostReader()).get_many(tenant_id=tenant_id, post_ids=ids)
    return tuple(found[i] for i in ids if i in found)
