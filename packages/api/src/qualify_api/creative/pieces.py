"""The files of the pieces a brand already made — what a carousel's «de una pieza
existente» slide picks from (§ request 2026-10-09), and the check that a key a brief
names IS one of them.

`owned_by` (media.py) only proves a key sits under the caller's TENANT prefix; a tenant
holds several brands, and a key from the browser must never pull another brand's piece
into this brand's carousel. So the producer asks this reader — through the tenant door,
so RLS scopes it too — whether the key is a file of one of THIS brand's drafts.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import ColumnElement, and_, func, not_, or_, select

from qualify_api.creative.draft_mode import DRAFT_FINAL
from qualify_api.creative.models import ContentBrief, ContentDraft, CopyVariant, ImageAsset
from qualify_api.creative.versions import visible_version

#: How many files the picker offers — the most recent first.
DEFAULT_PIECE_LIMIT = 60


def top_level_piece(alias: str = "") -> str:
    """m-25205601 (D3): the SQL condition of a draft the owner sees as a PIECE — no parent
    (a part of a video by parts, a Clip's AI part, an avatar block or a scene is never a
    piece on its own) and no `try_key` (a «Probar esta parte» draft is a loose AI part).
    `alias` is the `content_drafts` alias in the query (`"d"` → `d.parent_draft_id IS NULL
    AND d.try_key IS NULL`). Every list or counter the owner reads says it; the retention
    purge and a Clip's root (`COALESCE(parent_draft_id, id)`) deliberately do not, so an
    expired try is purged like any draft (`test_top_level_piece_guard.py` keeps the list)."""
    prefix = f"{alias}." if alias else ""
    return f"{prefix}parent_draft_id IS NULL AND {prefix}try_key IS NULL"


#: `top_level_piece()` for a query that names `content_drafts` unaliased.
TOP_LEVEL_PIECE = top_level_piece()


def orm_top_level_piece(model: Any = ContentDraft) -> ColumnElement[bool]:
    """`top_level_piece` as an ORM filter on `model` (`ContentDraft` or an alias of it)."""
    return and_(model.parent_draft_id.is_(None), model.try_key.is_(None))


def unplayed_parts_sql(
    where: str, *, brief: str = "up.brief_id", version: str = "up.active_version_id"
) -> str:
    """m-25389196: the ids of the «partes con IA» their Clip does not play — THE rule of
    what is neither charged, finished at 1080p nor counted: no file of the part, of any of
    its versions (480p, kept 1080p), is in the Clip's recipe nor in the video it shows —
    and nothing there names its folder (`/generated/{part}/`: a file whose row is gone).
    Never a part without knowing: with no video file, a video row without its file, a
    visible video of the Clip that records no stretches or a recipe with AI blocks still to
    assemble, it is not listed. `where` narrows the parts (`uc` the part, `up` its Clip);
    `brief` and `version`: the Clip's recipe and video version read. Set based, so inside another
    query it runs once: `image_assets` has no index on `draft_id`."""
    laid = "us.params->'local'->'segments'"
    played = " OR ".join(
        f"{stretches} @> jsonb_build_array(jsonb_build_object('key', {file}))"
        for stretches in (laid, "upb.media->'segments'")
        for file in (
            "uf.object_key",
            "uf.params->'draft'->>'part_final_key'",
            "uf.params->'draft'->>'draft_object_key'",
        )
    )
    return f"""SELECT uc.id FROM content_drafts uc
        JOIN content_briefs ub ON ub.id = uc.brief_id
          AND ub.kind = 'clip' AND jsonb_typeof(ub.media->'part') = 'object'
        JOIN content_drafts up ON up.id = uc.parent_draft_id
        JOIN content_briefs upb ON upb.id = {brief}
        JOIN image_assets us ON us.draft_id = up.id AND us.media_type = 'video'
          AND (us.version_id IS NULL OR us.version_id = {version})
        JOIN image_assets uf ON uf.draft_id = uc.id AND uf.media_type = 'video'
        WHERE ({where}) AND NOT upb.media->'segments'
          @> jsonb_build_array(jsonb_build_object('kind', 'ai_part'))
        GROUP BY uc.id
        HAVING bool_and(uf.object_key IS NOT NULL AND NOT COALESCE({played}, false))
          AND bool_and(COALESCE(jsonb_typeof({laid}) = 'array' AND {laid} <> '[]'::jsonb, false))
          AND NOT bool_or(strpos(
              CONCAT(CAST({laid} AS text), CAST(upb.media->'segments' AS text)),
              CONCAT('/generated/', CAST(uc.id AS text), '/')) > 0)"""


#: m-25389196: narrows `unplayed_parts_sql` to the parts a `failed` final could warn of
#: (any version: a superset of the ones `final_failed_piece` reads). The rule reads the
#: files of every part it is given, so Inicio gives it these alone.
PARTS_WITH_A_FAILED_FINAL = """uc.id IN (SELECT ff.draft_id FROM image_assets ff
    WHERE ff.media_type = 'video' AND ff.params->'draft'->>'status' = 'failed')"""


def final_failed_piece(alias: str) -> str:
    """m-25406906: the SQL condition of an approved piece whose video final failed — the ONE
    rule behind Inicio's count and the list its notice opens. `alias` is the outer
    `content_drafts` alias (or the table's name). Only the version on screen counts, of the
    piece and of its parts. Three cases: one of the piece's videos has a `failed` final; a
    Clip with AI children failed to be put together with them; or it still waits and one of
    those children (an approved, not removed, «parte con IA» or character scene) has a
    `failed` final — never a part its Clip no longer plays (`unplayed_parts_sql`); or
    (m-25434896) the same of a video by parts still waiting for its join. A final
    half-made or never ordered does not count."""
    d = alias
    unplayed = unplayed_parts_sql(f"uc.status = 'approved' AND {PARTS_WITH_A_FAILED_FINAL}")
    # Nothing inside the subqueries names the outer row, so each runs once per query and
    # not once per piece: `image_assets` has no index on `draft_id`.
    return f"""{d}.status = 'approved' AND {top_level_piece(d)} AND
        {d}.id IN (SELECT fv.draft_id FROM image_assets fv
            JOIN content_drafts v ON v.id = fv.draft_id
            WHERE (fv.version_id IS NULL OR fv.version_id = v.active_version_id)
              AND (fv.params->'draft'->>'status' = 'failed'
                OR fv.params->'draft'->>'finish' = 'clip_final'
                  AND fv.params->'draft'->>'status' = 'clip_final_failed'
                OR (fv.params->'draft'->>'finish' = 'clip_final'
                    AND fv.params->'draft'->>'status' = 'clip_final_pending'
                  OR fv.params->'draft'->>'finish' = 'join'
                    AND fv.params->'draft'->>'status' = 'join_final_pending')
                  AND v.id IN (SELECT fc.parent_draft_id FROM content_drafts fc
                      JOIN content_briefs fb ON fb.id = fc.brief_id
                      JOIN image_assets fp ON fp.draft_id = fc.id
                      WHERE fc.status = 'approved' AND fc.part_removed_at IS NULL
                        AND fc.id NOT IN ({unplayed})
                        AND (fb.kind = 'character_scene'
                          OR fb.kind = 'clip' AND fb.media->>'part' IS NOT NULL)
                        AND (fp.version_id IS NULL OR fp.version_id = fc.active_version_id)
                        AND fp.params->'draft'->>'status' = 'failed')))"""


#: m-24820142: a Seedance 2.5 video still at its 480p draft (`draft_mode.draft_pending`)
#: is not offered: a carousel reusing it would carry a 480p video with no draft block
#: of its own, and so be publishable. Its final (same row, `status` "final") is.
_NOT_A_PENDING_DRAFT = or_(
    ImageAsset.params.is_(None),
    not_(ImageAsset.params.has_key("draft")),
    func.jsonb_typeof(ImageAsset.params["draft"]) != "object",
    ImageAsset.params[("draft", "status")].astext == DRAFT_FINAL,
)


@dataclass(frozen=True)
class PieceFile:
    """One stored file of one of the brand's drafts."""

    draft_id: UUID
    object_key: str
    media_type: str  # "image" | "video"
    content_type: str | None
    width: int | None
    height: int | None
    position: int
    #: A video's thumbnail (`params.thumbnail_key`), when it has one.
    poster_key: str | None
    #: What the piece is about (the brief's topic).
    topic: str
    created_at: datetime | None = None
    #: The piece's title — its chosen copy's hook (§ request 2026-10-14: a picker shows
    #: a piece by its title, not by the prompt it was made from); "" when it has none.
    title: str = ""
    #: m-25143472: the row's id (`image_assets.id`), for the writes that cache what was
    #: measured of it.
    asset_id: UUID | None = None
    #: m-25143472: a video's sound as measured once (`params["sound"]`,
    #: `creative.piece_sounds`), None before it was.
    sound: dict[str, Any] | None = None


class PieceFiles(Protocol):
    def file(self, *, tenant_id: UUID, brand_id: UUID, object_key: str) -> PieceFile | None: ...

    def files(
        self, *, tenant_id: UUID, brand_id: UUID, limit: int = DEFAULT_PIECE_LIMIT
    ) -> list[PieceFile]: ...


def _piece(asset: ImageAsset, draft: ContentDraft, topic: str | None) -> PieceFile:
    params = asset.params or {}
    poster = params.get("thumbnail_key")
    sound = params.get("sound")
    return PieceFile(
        draft_id=draft.id,
        object_key=str(asset.object_key),
        media_type=asset.media_type,
        content_type=asset.content_type,
        width=asset.width,
        height=asset.height,
        position=asset.position,
        poster_key=str(poster) if poster else None,
        topic=topic or "",
        created_at=asset.created_at,
        asset_id=asset.id,
        sound=dict(sound) if isinstance(sound, dict) else None,
    )


class DbPieceFiles:
    def file(self, *, tenant_id: UUID, brand_id: UUID, object_key: str) -> PieceFile | None:
        """The brand's file stored under `object_key`, or None — not this brand's, or
        not a piece's file at all."""
        if not object_key:
            return None
        with tenant_session(tenant_id) as session:
            row = session.execute(
                select(ImageAsset, ContentDraft, ContentBrief.topic)
                .join(ContentDraft, ContentDraft.id == ImageAsset.draft_id)
                .join(ContentBrief, ContentBrief.id == ContentDraft.brief_id)
                .where(
                    ContentDraft.brand_id == brand_id,
                    ImageAsset.object_key == object_key,
                    # m-24828907: a purged piece's files are gone from R2
                    ContentDraft.media_purged_at.is_(None),
                    _NOT_A_PENDING_DRAFT,
                    visible_version(ImageAsset),
                )
                .limit(1)
            ).first()
            return _piece(*row) if row is not None else None

    def files(
        self, *, tenant_id: UUID, brand_id: UUID, limit: int = DEFAULT_PIECE_LIMIT
    ) -> list[PieceFile]:
        """The brand's stored images and videos, the most recent piece first and each
        piece's files in their order.

        m-25026648: `limit` caps FILES but never splits a piece — a piece whose files
        start before the cap comes whole, even if that runs a little past it; the
        pieces after it are left out. Cutting by file rows used to hand a gallery half
        of the piece sitting on the edge."""
        newest_first = (ContentDraft.created_at.desc(), ContentDraft.id.desc())
        # With an ORDER BY and the default RANGE frame, a row's running count includes
        # its peers — every file of its own piece — so subtracting the piece's own count
        # leaves the files of the newer pieces only.
        files_before = (
            func.count().over(order_by=newest_first)
            - func.count().over(partition_by=ContentDraft.id)
        ).label("files_before")
        listed = (
            select(ImageAsset.id.label("asset_id"), files_before)
            .join(ContentDraft, ContentDraft.id == ImageAsset.draft_id)
            .where(
                ContentDraft.brand_id == brand_id,
                ImageAsset.object_key.is_not(None),
                ImageAsset.media_type.in_(("image", "video")),
                ContentDraft.media_purged_at.is_(None),  # m-24828907
                # VE-08: a part's files show inside its video by parts, never loose; a try
                # (m-25205601) is no piece either
                orm_top_level_piece(ContentDraft),
                _NOT_A_PENDING_DRAFT,
                visible_version(ImageAsset),
            )
            .subquery()
        )
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                select(ImageAsset, ContentDraft, ContentBrief.topic)
                .join(listed, listed.c.asset_id == ImageAsset.id)
                .join(ContentDraft, ContentDraft.id == ImageAsset.draft_id)
                .join(ContentBrief, ContentBrief.id == ContentDraft.brief_id)
                .where(listed.c.files_before < limit)
                .order_by(*newest_first, ImageAsset.position)
            ).all()
            titles = _titles(session, {draft.id: draft.selected_variant_id for _, draft, _ in rows})
            return [replace(_piece(*row), title=titles.get(row[1].id, "")) for row in rows]


def _titles(session: Any, drafts: dict[UUID, UUID | None]) -> dict[UUID, str]:
    """Each draft's title: the hook of its chosen copy variant, else of its first."""
    if not drafts:
        return {}
    variants = session.execute(
        select(CopyVariant.draft_id, CopyVariant.id, CopyVariant.copy, CopyVariant.edited_copy)
        .where(CopyVariant.draft_id.in_(list(drafts)), visible_version(CopyVariant))
        .order_by(CopyVariant.draft_id, CopyVariant.ordinal)
    ).all()
    titles: dict[UUID, str] = {}
    for draft_id, variant_id, copy, edited in variants:
        chosen = drafts.get(draft_id)
        if draft_id in titles and variant_id != chosen:
            continue
        hook = str(((edited or copy) or {}).get("hook") or "").strip()
        if hook and (draft_id not in titles or variant_id == chosen):
            titles[draft_id] = " ".join(hook.split())
    return titles
