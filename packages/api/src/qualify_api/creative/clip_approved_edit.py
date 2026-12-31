"""m-25388360 (PR 2): «Editar» an approved Clip — a NEW piece, the approved one untouched.

`trim_approved` checks everything (`plan_trims`, `plan_clip_copy`, the finals, today's local
cap) before a file is copied, copies the files (`ObjectGate.copy_object`, idempotent) and
then, in ONE transaction under the business's lock: looks the attempt up, reads the original
again (refused if it changed or lost its files), creates the copy in `generated` with its
parts, versions, texts and assets, and trims the COPIED parts (`trim_parts`, which charges
0 creations, counts one local build and dispatches after the commit). Anything refused leaves
no piece. The original, its parts, its calendar and its files are only read.

`approved_edit_view` says beforehand whether it can be done, why not, what a copy came from
and whether an unapproved copy already exists. Postgres only; every read and write goes
through the tenant's doors (RLS).

Blocking (database and object store): a screen calls it off its event loop.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID, uuid4, uuid5

from qualify_creative.schemas import ContentBrief, ContentKind, CopiedFrom
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from qualify_shared.objects.gate import ObjectGate
from sqlalchemy import select, text

from qualify_api.creative import models as orm
from qualify_api.creative.clip_ai_part_actions import (
    ClipAiPartActions,
    TrimAsk,
    plan_trims,
    trimmable,
)
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.clip_copy import (
    ClipCopy,
    ClipCopyRefused,
    ClipFamily,
    CopyRefusal,
    PieceCopy,
    PieceSource,
    plan_clip_copy,
)
from qualify_api.creative.clip_final import CLIP_FINAL_FAILED, child_final_state
from qualify_api.creative.draft_mode import FINAL_UNSENT, draft_state
from qualify_api.creative.final_orders import coming_blocks, with_shown_block
from qualify_api.creative.fsm import APPROVED, DRAFTING, GENERATED, PUBLISHED, STAGED
from qualify_api.creative.local_cap import LocalDailyCapReached, check_local_daily_cap
from qualify_api.creative.pieces import orm_top_level_piece, top_level_piece
from qualify_api.creative.service import PostgresContentRepository, UnknownDraft, _brief_row

logger = logging.getLogger(__name__)

#: Never change it: a repeated attempt finds its copy by these ids.
_NAMESPACE = UUID("3f1c9a52-5388-4360-8d6e-91a4c7b2e015")
#: An approved piece, whatever happened to it after (scheduled and publishing are states of
#: its calendar event).
_APPROVED_STATUSES = frozenset({APPROVED, STAGED, PUBLISHED})

PART_FINAL_PENDING_TEXT = (
    "Una parte de tu video todavía se está preparando. Podrás editarlo cuando esté lista."
)
PART_FINAL_FAILED_TEXT = (
    "No pudimos preparar una parte de tu video. Abre el video y toca «Intentar de nuevo»; "
    "cuando esté lista, podrás editarlo."
)
PART_FINAL_EXPIRED_TEXT = (
    "La vista previa de una parte de tu video venció, así que ya no puedes editarlo. "
    "Crea un video nuevo para hacer cambios."
)
FINAL_PENDING_TEXT = "Tu video final todavía no está listo. Podrás editarlo cuando termine."
FINAL_FAILED_TEXT = (
    "No pudimos preparar tu video final. Abre el video y toca «Intentar de nuevo»; "
    "cuando esté listo, podrás editarlo."
)
FINAL_GONE_TEXT = (
    "El video final de esta publicación ya no se puede preparar, así que no puedes "
    "editarlo. Crea un video nuevo para hacer cambios."
)
NO_PARTS_TEXT = (
    "Este video no tiene partes creadas con IA para recortar. Crea uno nuevo para hacer cambios."
)
ORIGINAL_CHANGED_TEXT = (
    "Este video cambió mientras guardábamos tu recorte, así que no lo guardamos. "
    "Recarga la página y vuelve a intentarlo."
)
AVATAR_TEXT = (
    "Los videos con avatar todavía no se pueden editar después de aprobarlos. "
    "Tu video aprobado no cambia."
)
SCENES_TEXT = (
    "Los videos con escenas del personaje todavía no se pueden editar después de aprobarlos. "
    "Tu video aprobado no cambia."
)
PURGED_TEXT = (
    "Los archivos de este video ya se borraron, así que ya no puedes editarlo. "
    "Crea un video nuevo para empezar otra vez."
)
COPY_FAILED_TEXT = (
    "No pudimos guardar tu recorte. Tu video aprobado no cambió. Vuelve a intentarlo en un momento."
)
DEFECT_TEXT = "Este video no se puede editar por ahora. Tu video aprobado no cambió."
NOT_EDITABLE_TEXT = (
    "Este video no se puede editar después de aprobarlo. Crea uno nuevo para hacer cambios."
)
OPEN_COPY_TEXT = (
    "Ya tienes una versión editada de este video en «Por aprobar». Ábrela para seguir con ella."
)
NOT_APPROVED_TEXT = (
    "Este video ya no está aprobado, así que no guardamos tu recorte. "
    "Recarga la página para ver cómo quedó."
)

_TEXTS = {
    "not_approved": NOT_APPROVED_TEXT,
    "purged": PURGED_TEXT,
    "part_final_pending": PART_FINAL_PENDING_TEXT,
    "part_final_failed": PART_FINAL_FAILED_TEXT,
    "part_final_expired": PART_FINAL_EXPIRED_TEXT,
    "final_pending": FINAL_PENDING_TEXT,
    "final_failed": FINAL_FAILED_TEXT,
    "final_gone": FINAL_GONE_TEXT,
    "copy_failed": COPY_FAILED_TEXT,
    "no_parts": NO_PARTS_TEXT,
    "original_changed": ORIGINAL_CHANGED_TEXT,
    CopyRefusal.AVATAR.value: AVATAR_TEXT,
    CopyRefusal.CHARACTER_SCENES.value: SCENES_TEXT,
    CopyRefusal.NOT_LOCAL_CLIP.value: NOT_EDITABLE_TEXT,
    CopyRefusal.LEGACY_FILES.value: NOT_EDITABLE_TEXT,
    CopyRefusal.DESTINATION_CLASH.value: DEFECT_TEXT,
    CopyRefusal.SOURCE_PATH_LEFT.value: DEFECT_TEXT,
}


def _refused(code: str, raw: str = "") -> ClipAiPartsRefused:
    return ClipAiPartsRefused(code, _TEXTS[code], raw=raw or code)


def _part_reason(states: set[str]) -> str:
    """The parts' reason that will not fix itself by waiting, "" when there is none. An
    expired preview wins: no retry can give that part its final."""
    for state in ("expired", "failed"):
        if state in states:
            return f"part_final_{state}"
    return ""


@dataclass(frozen=True)
class ApprovedTrim:
    """`created`: `draft_id` is the new copy (the same one when the attempt is repeated).
    `open_copy`: there is one waiting for approval already; NOTHING was trimmed, open it.
    `unchanged`: the trims change nothing, no piece was made (`draft_id` None)."""

    outcome: Literal["created", "open_copy", "unchanged"]
    draft_id: UUID | None


@dataclass(frozen=True)
class PartTrimRead:
    """An active part of the approved Clip: the seconds its trim may use, or why not."""

    part_id: UUID
    usable_s: float | None
    code: str = ""
    owner_message: str = ""


@dataclass(frozen=True)
class ApprovedEditView:
    """What «Editar» shows before anything is touched."""

    can_edit: bool
    #: "" when `can_edit`, and on a piece that is not approved
    code: str = ""
    owner_message: str = ""
    #: the piece this one is a copy of
    copied_from: CopiedFrom | None = None
    #: its copy still waiting for approval
    open_copy_id: UUID | None = None
    parts: tuple[PartTrimRead, ...] = ()


@dataclass(frozen=True)
class _Piece:
    draft: Any  # orm.ContentDraft
    brief: ContentBrief
    version: Any  # orm.PieceVersion | None
    videos: tuple[Any, ...]  # the active version's orm.ImageAsset rows

    def source(self) -> PieceSource:
        if (
            self.version is None
            or len(self.videos) != 1
            or not self.videos[0].object_key
            or self.videos[0].media_type != "video"
        ):
            raise ClipCopyRefused(CopyRefusal.NOT_LOCAL_CLIP, "no single video")
        asset = self.videos[0]
        return PieceSource(self.draft.id, self.brief, dict(asset.params or {}), asset.object_key)

    def fingerprint(self) -> tuple[Any, ...]:
        """What must not have moved between the files' copy and the transaction."""
        draft = self.draft
        return (
            draft.id,
            draft.brief_id,
            draft.revision,
            draft.approved_revision,
            draft.active_version_id,
            draft.selected_variant_id,
            tuple((a.id, a.object_key, repr(a.params)) for a in self.videos),
        )


@dataclass(frozen=True)
class _Source:
    clip: _Piece
    parts: tuple[_Piece, ...]  # active, by place
    retired_part_ids: tuple[UUID, ...]

    def pieces(self) -> tuple[_Piece, ...]:
        return (self.clip, *self.parts)

    def purged(self) -> bool:
        return any(
            p.draft.media_purged_at is not None or p.draft.media_objects_pending_at is not None
            for p in self.pieces()
        )

    def fingerprint(self) -> tuple[Any, ...]:
        return (
            tuple(p.fingerprint() for p in self.pieces()),
            tuple(sorted(self.retired_part_ids, key=str)),
        )

    def family(self) -> ClipFamily:
        return ClipFamily(
            clip=self.clip.source(),
            parts=tuple(p.source() for p in self.parts),
            retired_part_ids=self.retired_part_ids,
        )


class ClipApprovedEdit(ClipAiPartActions):
    """«Editar» an approved Clip (module docstring)."""

    def __init__(self, content: Any, *, objects: ObjectGate | None = None, **kwargs: Any) -> None:
        super().__init__(content, **kwargs)
        self._objects = objects

    # -- read -----------------------------------------------------------------------------

    def approved_edit_view(self, *, tenant_id: UUID, clip_id: UUID) -> ApprovedEditView | None:
        """None for no Clip of this business (RLS)."""
        try:
            source = self._load(tenant_id, clip_id)
        except UnknownDraft:
            return None
        origin = source.clip.brief.media.copied_from
        if source.clip.draft.status not in _APPROVED_STATUSES:
            return ApprovedEditView(False, copied_from=origin)
        with tenant_session(tenant_id) as session:
            open_copy = self._open_copy(session, clip_id)
        if open_copy is not None:
            return ApprovedEditView(
                False, "open_copy", OPEN_COPY_TEXT, origin, open_copy_id=open_copy
            )
        try:
            self._refuse_if_off()
            self._refuse_without_queue()
            self._check(tenant_id, source)
            check_local_daily_cap(self._content.repository, tenant_id=tenant_id)
        except ClipAiPartsRefused as refused:
            return ApprovedEditView(False, refused.code, refused.owner_message, origin)
        except LocalDailyCapReached as capped:
            return ApprovedEditView(False, capped.code, capped.text, origin)
        parts = []
        for piece in source.parts:
            video = self._parts.part_video(tenant_id=tenant_id, part_id=piece.draft.id)
            try:
                _, _, usable = trimmable(source.clip.brief, video)
                parts.append(PartTrimRead(piece.draft.id, usable))
            except ClipAiPartsRefused as refused:
                parts.append(
                    PartTrimRead(piece.draft.id, None, refused.code, refused.owner_message)
                )
        return ApprovedEditView(True, copied_from=origin, parts=tuple(parts))

    # -- write ----------------------------------------------------------------------------

    def trim_approved(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        clip_id: UUID,
        trims: Sequence[tuple[UUID, float, float]],
        attempt_key: UUID,
    ) -> ApprovedTrim:
        """«Guardar como video nuevo»: a copy of the approved Clip `clip_id` with `trims`
        (`trim_parts`' tuples, over the ORIGINAL's part ids) applied. `attempt_key` is the
        tap's: repeating it gives the same copy. Refused with `ClipAiPartsRefused` (or
        `LocalDailyCapReached`), no piece made; `UnknownDraft` for no such Clip or part."""
        self._refuse_if_off()
        self._refuse_without_queue()
        if not trims:
            raise ValueError("no part to trim")
        if len({part_id for part_id, _, _ in trims}) != len(trims):
            from qualify_api.creative.clip_ai_part_actions import TRIM_REPEATED_TEXT

            raise ClipAiPartsRefused("trim_repeated_part", TRIM_REPEATED_TEXT)
        request_key = uuid5(_NAMESPACE, f"{clip_id}:{attempt_key}")
        source = self._load(tenant_id, clip_id)  # RLS: another business's Clip is unknown
        with tenant_session(tenant_id) as session:
            done = self._done(session, clip_id, request_key)
        if done is not None:
            return done
        if source.clip.draft.status not in _APPROVED_STATUSES:
            raise _refused("not_approved", source.clip.draft.status)
        self._check(tenant_id, source)
        by_id = {p.draft.id: p for p in source.parts}
        asks = []
        for part_id, start_s, end_s in trims:
            if part_id in source.retired_part_ids:
                from qualify_api.creative.clip_ai_part_actions import PART_NOT_IN_VIDEO_TEXT

                raise ClipAiPartsRefused("part_not_in_video", PART_NOT_IN_VIDEO_TEXT)
            if part_id not in by_id:
                raise UnknownDraft(f"{clip_id}/{part_id}")
            video = self._parts.part_video(tenant_id=tenant_id, part_id=part_id)
            asks.append(TrimAsk("ready", video, start_s, end_s))
        planned = plan_trims(tenant_id, source.clip.brief, source.clip.draft.brief_id, asks)
        if planned.brief is None:
            return ApprovedTrim("unchanged", None)
        check_local_daily_cap(self._content.repository, tenant_id=tenant_id)

        # the files' destinations change whenever the original could have
        file_key = uuid5(_NAMESPACE, f"{request_key}:{source.fingerprint()}")
        copy = self._plan(tenant_id, file_key, source)
        self._copy_files(tenant_id, copy)

        with tenant_unit_of_work(tenant_id) as session:
            self._lock(tenant_id)
            done = self._done(session, clip_id, request_key)
            if done is not None:
                return done
            now = self._load(tenant_id, clip_id, lock=True)
            if now.purged():
                raise _refused("purged")
            if now.clip.draft.status not in _APPROVED_STATUSES:
                raise _refused("not_approved", now.clip.draft.status)
            if now.fingerprint() != source.fingerprint():
                raise _refused("original_changed")
            self._insert(session, tenant_id, user_id, source, copy, request_key)
            new_ids = {p.source_id: p.draft_id for p in copy.parts}
            self.trim_parts(
                tenant_id=tenant_id,
                user_id=user_id,
                clip_id=copy.clip.draft_id,
                trims=tuple((new_ids[part_id], s, e) for part_id, s, e in trims),
            )
        logger.info("clip %s: edited as a copy %s", clip_id, copy.clip.draft_id)
        return ApprovedTrim("created", copy.clip.draft_id)

    # -- steps ----------------------------------------------------------------------------

    def _load(self, tenant_id: UUID, clip_id: UUID, *, lock: bool = False) -> _Source:
        """The Clip, its active parts and the ids of its other children, as stored.
        `UnknownDraft` for no top-level Clip of this business."""
        repo = self._content.repository
        if not isinstance(repo, PostgresContentRepository):
            raise RuntimeError("editing an approved Clip needs the Postgres repository")
        with tenant_session(tenant_id) as session:

            def piece(draft: Any) -> _Piece:
                brief = repo.get_brief(tenant_id=tenant_id, brief_id=draft.brief_id)
                if brief is None:
                    raise UnknownDraft(str(draft.id))
                version, videos = None, ()
                if draft.active_version_id is not None:
                    version = session.get(orm.PieceVersion, draft.active_version_id)
                    videos = tuple(
                        session.scalars(
                            select(orm.ImageAsset)
                            .where(
                                orm.ImageAsset.draft_id == draft.id,
                                orm.ImageAsset.version_id == draft.active_version_id,
                            )
                            .order_by(orm.ImageAsset.position, orm.ImageAsset.id)
                            .execution_options(populate_existing=True)
                        )
                    )
                return _Piece(draft, brief, version, videos)

            query = select(orm.ContentDraft).execution_options(populate_existing=True)
            if lock:
                query = query.with_for_update()
            clip = session.scalar(
                query.where(orm.ContentDraft.id == clip_id, orm_top_level_piece())
            )
            if clip is None:
                raise UnknownDraft(str(clip_id))
            found = piece(clip)
            if found.brief.kind is not ContentKind.CLIP:
                raise UnknownDraft(str(clip_id))
            children = session.scalars(
                query.where(orm.ContentDraft.parent_draft_id == clip_id).order_by(
                    orm.ContentDraft.part_index, orm.ContentDraft.id
                )
            ).all()
            # m-25389196: a part the Clip no longer plays is one taken out: no 1080p of
            # it is asked for, and it is not copied as a part
            out = repo.unplayed_parts(
                tenant_id=tenant_id,
                clip_id=clip_id,
                brief_id=clip.brief_id,
                version_id=None,
            )
            parts, retired = [], []
            for child in children:
                kept = child.part_removed_at is None and child.id not in out
                one = piece(child) if kept else None
                if one is not None and one.brief.media.part is not None:
                    parts.append(one)
                else:
                    retired.append(child.id)
            return _Source(found, tuple(parts), tuple(retired))

    def _check(self, tenant_id: UUID, source: _Source) -> None:
        """Every reason known beforehand why this approved Clip cannot be copied."""
        if source.purged():
            raise _refused("purged")
        if not source.parts:
            raise _refused("no_parts")
        # the finals first: «on its way» and «failed» are told apart here
        found: list[tuple[UUID, str, bool]] = []  # part, state, cancelled unsent
        for part in source.parts:
            with tenant_session(tenant_id) as session:
                # m-25406905: paid and done at the vendor: still on its way, no retry to tap
                shown = coming_blocks(session, part.draft.id)
            for asset in part.videos:
                if draft_state(asset.params) is not None:  # without one it is final already
                    block = with_shown_block(asset.params, shown.get(asset.id))
                    unsent = bool((draft_state(block) or {}).get(FINAL_UNSENT))
                    found.append((part.draft.id, child_final_state(block), unsent))
        # m-25434896: one cancelled because of the close says nothing while the detail's
        # own rule finds another cause
        view = (
            self._content.clip_final_view(tenant_id=tenant_id, clip_id=source.clip.draft.id)
            if any(unsent for _, _, unsent in found)
            else None
        )
        causes = view.failed_children if view is not None and view.state == "expired" else None
        states = {
            state
            for part_id, state, unsent in found
            if not (unsent and causes is not None and part_id not in causes)
        }
        block = (
            draft_state(source.clip.videos[0].params) if len(source.clip.videos) == 1 else None
        ) or {}
        try:
            # a throwaway plan: it says what `plan_clip_copy` refuses, and writes nothing
            self._plan(tenant_id, uuid4(), source)
        except ClipAiPartsRefused as refused:
            unready = (CopyRefusal.PART_FINAL_NOT_READY.value, CopyRefusal.FINAL_NOT_READY.value)
            # m-25367033: never «retry» nor «wait» for a final no tap can bring (an expired
            # preview keeps its own words)
            if (
                refused.code in unready
                and "expired" not in states
                and self._final_gone(tenant_id, source.clip.draft.id)
            ):
                raise _refused("final_gone") from None
            if refused.code == CopyRefusal.PART_FINAL_NOT_READY.value:
                raise _refused(_part_reason(states) or "part_final_pending") from None
            if refused.code == CopyRefusal.FINAL_NOT_READY.value:
                if states & {"failed", "expired"}:
                    raise _refused(_part_reason(states)) from None
                if states & {"waiting", "uncertain", "cancelled"}:
                    raise _refused("part_final_pending") from None
                if block.get("status") == CLIP_FINAL_FAILED:
                    raise _refused("final_failed") from None
                raise _refused("final_pending") from None
            raise

    def _final_gone(self, tenant_id: UUID, clip_id: UUID) -> bool:
        """The detail's own rule (`clip_final_view`): its `expired` is a final that will
        never be made (expired, in doubt, cancelled, no attempts or time left, or paid and
        lost), so «Intentar de nuevo» and waiting are both useless."""
        view = self._content.clip_final_view(tenant_id=tenant_id, clip_id=clip_id)
        return view is not None and view.state == "expired"

    def _plan(self, tenant_id: UUID, key: UUID, source: _Source) -> ClipCopy:
        try:
            return plan_clip_copy(tenant_id, key, source.family())
        except ClipCopyRefused as refused:
            code = refused.reason.value
            if _TEXTS.get(code) == DEFECT_TEXT:
                logger.error("clip %s cannot be copied: %s", source.clip.draft.id, refused)
            if code not in _TEXTS:  # a final: `_check` words it
                raise ClipAiPartsRefused(code, NOT_EDITABLE_TEXT, raw=str(refused)) from refused
            raise _refused(code, str(refused)) from refused

    def _gate(self) -> ObjectGate:
        if self._objects is None:
            from qualify_shared.objects.config import R2Settings
            from qualify_shared.objects.s3 import R2ObjectStore

            self._objects = ObjectGate(R2ObjectStore(R2Settings.from_env()))
        return self._objects

    def _copy_files(self, tenant_id: UUID, copy: ClipCopy) -> None:
        try:
            gate = self._gate()
            for file in copy.files:
                gate.copy_object(tenant_id, file.source, file.destination)
        except Exception as exc:
            logger.exception("clip %s: its files could not be copied", copy.clip.source_id)
            raise _refused("copy_failed", type(exc).__name__) from exc

    def _open_copy(self, session: Any, clip_id: UUID) -> UUID | None:
        """The copy of `clip_id` still waiting for approval, if any."""
        return session.execute(
            text(f"""
            SELECT d.id FROM content_drafts d JOIN content_briefs b ON b.id = d.brief_id
            WHERE {top_level_piece("d")} AND d.status IN (:drafting, :generated)
              AND d.media_purged_at IS NULL
              AND b.media->'copied_from'->>'draft_id' = :c
            ORDER BY d.created_at, d.id LIMIT 1
        """),
            {"c": str(clip_id), "drafting": DRAFTING, "generated": GENERATED},
        ).scalar()

    def _done(self, session: Any, clip_id: UUID, request_key: UUID) -> ApprovedTrim | None:
        """What this attempt made already, else the copy already waiting."""
        made = session.scalar(
            select(orm.ContentDraft.id).where(orm.ContentDraft.request_key == request_key)
        )
        if made is not None:
            return ApprovedTrim("created", made)
        waiting = self._open_copy(session, clip_id)
        return None if waiting is None else ApprovedTrim("open_copy", waiting)

    def _insert(
        self,
        session: Any,
        tenant_id: UUID,
        user_id: UUID,
        source: _Source,
        copy: ClipCopy,
        request_key: UUID,
    ) -> None:
        """The copy's rows, in `generated`: no approval, calendar, publication, ad or cost
        row is copied."""
        moved = {f.source: f.destination for f in copy.files}
        clip_id = copy.clip.draft_id
        copies = {p.source_id: p for p in (copy.clip, *copy.parts)}
        for piece in source.pieces():
            old, new = piece.draft, copies[piece.draft.id]
            self._insert_piece(
                session,
                tenant_id,
                user_id,
                piece,
                new,
                preview_key=self._preview_key(old, new, moved),
                parent_draft_id=None if new.draft_id == clip_id else clip_id,
                part_index=None if new.draft_id == clip_id else old.part_index,
                request_key=request_key if new.draft_id == clip_id else None,
            )

    @staticmethod
    def _preview_key(old: Any, new: PieceCopy, moved: dict[str, str]) -> str | None:
        key = old.preview_key
        if key is None or key in moved:
            return None if key is None else moved[key]
        if f"/generated/{old.id}/" in f"/{key}":
            return new.params.get("thumbnail_key")  # never a path into the original
        return key

    def _insert_piece(
        self,
        session: Any,
        tenant_id: UUID,
        user_id: UUID,
        piece: _Piece,
        new: PieceCopy,
        *,
        preview_key: str | None,
        parent_draft_id: UUID | None,
        part_index: int | None,
        request_key: UUID | None,
    ) -> None:
        old, version, asset = piece.draft, piece.version, piece.videos[0]
        origin = CopiedFrom(draft_id=old.id, revision=old.revision, version_id=version.id)
        brief = new.brief.model_copy(
            update={"media": new.brief.media.model_copy(update={"copied_from": origin})}
        )
        brief_row = _brief_row(tenant_id, user_id, brief)
        session.add(brief_row)
        session.flush()
        draft = orm.ContentDraft(
            id=new.draft_id,
            tenant_id=tenant_id,
            brand_id=old.brand_id,
            brief_id=brief_row.id,
            status=GENERATED,
            voice_profile_version=old.voice_profile_version,
            pipeline_version=old.pipeline_version,
            template_id=old.template_id,
            template_version=old.template_version,
            requires_ai_disclosure=old.requires_ai_disclosure,
            title=old.title,
            category=old.category,
            preview_key=preview_key,
            revision=1,
            parent_draft_id=parent_draft_id,
            part_index=part_index,
            request_key=request_key,
        )
        session.add(draft)
        session.flush()
        version_row = orm.PieceVersion(
            id=uuid4(),
            tenant_id=tenant_id,
            brand_id=old.brand_id,
            draft_id=draft.id,
            revision=1,
            status="active",
            model_id=version.model_id,
            model_revision=version.model_revision,
            pipeline_version=version.pipeline_version,
            requires_ai_disclosure=version.requires_ai_disclosure,
            brief_id=brief_row.id,
        )
        session.add(version_row)
        session.flush()
        chosen: UUID | None = None
        for variant in session.scalars(
            select(orm.CopyVariant).where(
                orm.CopyVariant.draft_id == old.id, orm.CopyVariant.version_id == version.id
            )
        ):
            new_variant = uuid4()
            if variant.id == old.selected_variant_id:
                chosen = new_variant
            session.add(
                orm.CopyVariant(
                    id=new_variant,
                    tenant_id=tenant_id,
                    draft_id=draft.id,
                    version_id=version_row.id,
                    ordinal=variant.ordinal,
                    copy=variant.copy,
                    edited_copy=variant.edited_copy,
                    fidelity=variant.fidelity,
                    model_id=variant.model_id,
                    model_revision=variant.model_revision,
                )
            )
        session.add(
            orm.ImageAsset(
                tenant_id=tenant_id,
                draft_id=draft.id,
                version_id=version_row.id,
                media_url=new.object_key,
                object_key=new.object_key,
                content_type=asset.content_type,
                # a local Clip and its parts are built 1080×1920, preview and final alike
                width=asset.width,
                height=asset.height,
                aspect_ratio=asset.aspect_ratio,
                rendered_prompt=asset.rendered_prompt,
                model_id=asset.model_id,
                provider=asset.provider,
                params=new.params,
                fidelity=asset.fidelity,
                media_type=asset.media_type,
                position=asset.position,
                output_port=asset.output_port,
            )
        )
        session.flush()
        draft.active_version_id = version_row.id
        draft.selected_variant_id = chosen
        session.flush()
        # the photos the original holds are held by its copy too (0200)
        session.execute(
            text("""
            INSERT INTO piece_media_refs
                (tenant_id, brand_id, draft_id, business_media_id, product_media_id)
            SELECT tenant_id, brand_id, :new, business_media_id, product_media_id
            FROM piece_media_refs WHERE draft_id = :old
        """),
            {"new": draft.id, "old": old.id},
        )


__all__ = ["ApprovedEditView", "ApprovedTrim", "ClipApprovedEdit", "PartTrimRead"]
