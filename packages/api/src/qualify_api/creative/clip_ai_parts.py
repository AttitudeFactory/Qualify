"""m-25129406 (ADR 50 §13, PR 2 «crear»): a Clip with «parte con IA» blocks, created.

One editor (§13.1): a block of the Clip's «Fotos y videos» track is the owner's own
material or a part made by AI (`SourceSegment.kind="ai_part"`, its plan in
`MediaInputs.ai_parts[n]`, contract in `docs/contrato-editor-unico.md`). This module makes
such a Clip exist and be assembled:

- **Creating it** (`ClipAiPartsService.create_clip_with_ai_parts`): the Clip and ONE child
  `CLIP` per AI block — the same child of a video by parts (`media.part`, a `PartRef`, made
  by the Seedance producer unchanged: `reference` / `edit` / `extend`) — born together in
  ONE transaction under the business's lock, dispatched after the commit (the children
  first, the Clip last). Every rule is checked BEFORE any row and before any paid call
  (paid calls only start in the worker): the switch and the contract's rules
  (`validate_brief_recipe`), the recipe as the owner sees it (each AI block at its
  seconds, `virtual_brief`), the queue, today's local cap (the «Crear» counts once), the
  brand, «Sigue a la anterior»'s own switch, the description, the reel's split cuts, the
  dollar cap, and the month: the Clip's price plus ONE vista previa per child, all or
  nothing (`charge_many`, D7). `request_key`: the same «Crear» again returns what it made
  and dispatches nothing.
- **The child's place** (`part_index`, 1-6) is its block's order among the AI blocks on
  the timeline (`ai_part_slots`): the part «Sigue a la anterior» continues is the child
  just below, as the producer looks it up today (`part_extend.pick_previous`). Its
  `media.part.index` is that place, so `service.check_part_link` holds with a `CLIP`
  parent exactly as with a `SHOT_VIDEO` one.
- **Waiting and the assembly** (`ai_parts_gate`, called by `ContentService._generate`):
  the Clip stays `drafting` while a child is made (`ClipBlocksWait`, with a sign of life,
  nothing read, written or paid); once every child is made it gets ONE new brief with
  each AI block replaced by its child's video at ×1 — the interval the join of a video by
  parts keeps (`part_join.part_span`: the trim, an «Igual al original» window, an
  «extend» output that repeats the previous part) — its join kept, its texts and effects
  moved to the real lengths, and is assembled ONCE by `produce_local` (`block_join` as
  always). The automatic assembly writes no charge row, so it never counts in the day's
  10 local builds (§13.5, answer 5). The video comes out `ai_generated=True` with each
  part's provenance (`produce_local`, from the child's asset row).
- **A child that failed** (m-25129407, PR 3 «después de crear»: §11's wait is back) keeps
  the Clip waiting for its owner's choice — «Intentar de nuevo», «Cambiar», «Hacerla
  nueva», another mode or «Quitar» (`clip_ai_part_actions`) — for
  `CLIP_AI_PART_OWNER_WAIT` (72 h) from the latest failure the server saw (the failed
  part's row, its vista previa given back, or its job ending — whichever came last).
  Once that time runs out the Clip fails (`ai_part_expired`) and the vistas previas of
  ALL its parts come back with the Clip's creations — the owner got no video. A part
  never created, or made without its video, is a broken row, not a choice: the Clip
  fails at once (`ai_part_failed`), as in PR 2.
  A part the owner removed is left out, its block dropped from the assembly.
  m-25142979: the pass that sees a part failed stages the owner's email («La parte con
  IA n de tu video no salió») — one per Clip and pass, never twice for the same part and
  revision (`clip_avatar_mail`, `AiPartsWait.failed`).
- **A part added to a made Clip** (m-25142982, `clip_ai_part_actions.add_part`): the
  Clip's new brief is the one it played plus ONE new AI block, a brief the server
  derived (`is_added_part_brief`), so its block's child is the newest place
  (`entry_slots`). It waits as above, but never fails for that part: once the owner's
  time runs out — or the part is broken — it is assembled without it (the video it had),
  and nothing of its other parts comes back (spent on the video the owner has).
  Its failure email (m-25142979) says so: the video stays as it was.
- **After the Clip is made** its brief plays each part as a stretch of the part's file.
  The assembly always plays a part's ACTIVE version (`refresh`): a stretch of an older
  version of one of its parts («Rehacer esta parte», another mode) is swapped for the
  new file — the same cut where it fits — and the Clip waits while that part is made
  m-25400156: a cut a short file forced shorter or earlier is remembered with what was
  wanted (`params.part.cut_wish`) and tried again on the next file, unless the owner
  changed it since; the stretches of one part are fitted together (`_fit_together`).
  again. Nothing else changes, so a Clip assembled again after the owner changed texts,
  joins or order reuses every part as it is (`played` finds them).
- **«Sigue a la anterior» after the owner's OWN video** (Deivid, 2026-11-26): the child's
  `PartRef.extend_own` names the owner's video stretch right before it; the producer
  continues that file. Behind `QUALIFY_CLIP_EXTEND_OWN_VIDEO` (off) until the paid
  measurement Deivid approves (`just eval-extender-propio`).
- **The reference tracks** (m-25142725, PR B; contract §3.4): on a brief with
  `references_version` 1 each child's photos, videos and audios are the tracks' items
  under its block (`ai_parts.references_for_parts`, on the owner's timeline at «Crear»,
  never recomputed after the assembly moves anything), recorded on `PartRef.references`;
  a part under no photo takes none — it no longer inherits the Clip's. A brief with
  `references_version` 0 makes its children exactly as before.

Seconds of video are charged when the Clip is approved (§13.4, with §12.4): approval already
works for a Clip with AI parts and avatars, all or nothing (`ContentService.approve`, #871;
`test_clip_mixed_db.py`). `refuse_ai_parts_approval` is the old PR 3 guard, no longer called
from production. Tenant isolation: every read through `tenant_session` (RLS); every file of an
entry is checked to be the business's before any row. No migration: the children are the
`CLIP` drafts of migration 0119 under a `CLIP` parent.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, Protocol
from uuid import UUID, uuid5

from qualify_creative.creations import CreationNotOffered, CreationPrice, load_weights, weight_for
from qualify_creative.effects import RecipeProblem
from qualify_creative.enums import ContentFormat, ContentKind
from qualify_creative.scene_plan import unroled_image_role
from qualify_creative.schemas import (
    LOCAL_TOTAL_MAX_S,
    SEGMENTS_MAX,
    ClipAvatarSlot,
    ClipReference,
    ContentBrief,
    PartRef,
    SourceSegment,
    VideoPartPlan,
)

from qualify_api.creative.clip_avatar import (
    TOO_MANY_SEGMENTS_TEXT,
    ClipAvatarPlacement,
    ClipAvatarRefused,
    ClipAvatarService,
    _mapper,
    _ordered,
    check_avatar_daily_cap,
    plan_seconds,
    refuse_joined_avatar_effects,
    script_seconds,
)
from qualify_api.creative.clip_avatar import virtual_brief as avatar_virtual_brief
from qualify_api.creative.fsm import DRAFTING
from qualify_api.creative.part_waiting import asked_sql, holds_removal
from qualify_api.creative.queue_dispatch import QUEUE_OFF_TEXT, queue_on_or_off
from qualify_api.creative.video_pipeline.ai_parts import (
    AI_CHILDREN_MAX,
    PartReferences,
    ai_part_blocks,
    ai_part_slots,
    references_for_parts,
)
from qualify_api.planner.publishable import video_seconds_of

if TYPE_CHECKING:  # `parts` is imported where it is used: it would be a cycle here
    from qualify_api.creative.parts import PartBefore

logger = logging.getLogger(__name__)

#: Provenance of this module's rules (the resolved stretches and the waiting rule).
CLIP_AI_PARTS_VERSION = 1

# -- what the owner reads (Spanish, `qualify-copy-es`) -------------------------------------

#: The Clip's failure when one of its parts is broken (never created, or made without its
#: video): there is nothing the owner could choose, so at once.
AI_PART_FAILED = "ai_part_failed"
AI_PART_FAILED_TEXT = (
    "Tu video no se pudo armar porque una de sus partes con IA falló. "
    "No se descontó nada de tu plan. Vuelve a crear el video cuando quieras."
)
#: m-25129407 (ADR 50 §11 P2, §13.1): how long a Clip waits for its owner after one of its
#: AI parts failed, from the latest failure the server saw, before it fails
#: (`AI_PART_EXPIRED`) and every vista previa of its parts comes back.
CLIP_AI_PART_OWNER_WAIT = timedelta(hours=72)
AI_PART_EXPIRED = "ai_part_expired"
AI_PART_EXPIRED_TEXT = (
    "Tu video no se armó porque una de sus partes con IA no salió y pasaron 3 días sin una "
    "elección. No se descontó nada de tu plan. Créalo de nuevo cuando quieras."
)
#: A Clip with AI parts that is not vertical (a part is always 9:16).
NOT_VERTICAL_TEXT = (
    "Las partes con IA solo funcionan en videos verticales. "
    "Cambia el formato a vertical para usarlas."
)
#: Approving a Clip with AI parts waits for PR 4 (the seconds of its parts, their finals).
APPROVE_UNAVAILABLE_CODE = "ai_parts_approve_unavailable"
APPROVE_UNAVAILABLE_TEXT = (
    "Por ahora no se puede aprobar un video con partes con IA. Tu video queda guardado como está."
)
#: A part with nothing to make it from: no words, no reel.
#: AI parts and character scenes in one Clip wait for PR 4 (one path for both children).
WITH_SCENES_CODE = "ai_parts_with_scenes"
WITH_SCENES_TEXT = (
    "Por ahora un video no puede tener partes con IA y escenas de tu personaje a la vez. "
    "Quita una de las dos para crearlo."
)
NEEDS_DESCRIPTION_CODE = "ai_part_needs_description"
NEEDS_DESCRIPTION_TEXT = (
    "Cuéntanos qué se ve en cada parte con IA antes de crear tu video. "
    "Escríbelo en la parte que está vacía."
)


class ClipAiPartsRefused(ClipAvatarRefused):
    """A Clip with AI parts refused before anything is written or paid (`code` stable,
    `owner_message` in Spanish, `block` the AI block's place on the track from 0)."""


@dataclass(frozen=True)
class ClipWithAiParts:
    """What `create_clip_with_ai_parts` gives back: the Clip and its AI parts, by place."""

    clip_id: UUID
    part_ids: tuple[UUID, ...]
    #: ADR 50 §14: the avatar blocks of a mixed Clip, by slot (after the AI parts)
    block_ids: tuple[UUID, ...] = ()


#: m-25205601 «Probar esta parte» (ADR 50 §13): how long a try waits to be used by its Clip,
#: from its own creation — after it the try is no longer adopted (and nothing is given back:
#: the owner got the video). Its files are purged with the retention's 90 days.
#: 2 days of margin under the provider's 7-day draft window (`DRAFT_TTL_SECONDS`), so an adopted
#: try can still go to 1080p — Deivid, 2026-12-19
CLIP_AI_PART_TRY_TTL = timedelta(days=5)

#: m-25205601 (PR 3, D18-D21): a part that follows another AI part («Sigue a la anterior») is
#: tried chained to the try of the part before it — one touch makes at most this many tries
#: (Deivid, P4 = B); a longer stretch asks for its first untried part to be tried first.
AI_PART_TRY_CHAIN_MAX = 2
AI_PART_TRY_CHAIN_TOO_LONG = "ai_part_try_chain_too_long"
AI_PART_TRY_QUOTE_CHANGED = "ai_part_try_quote_changed"
#: m-25205601 (Deivid, 2026-12-19): with the queue off the parts would be made in a thread of the
#: screen's process, charged but out of the worker's hands — refused before anything is charged
QUEUE_OFF_CODE = "queue_off"
#: the derived keys of the links a touch makes behind the touched one (D20)
TRY_CHAIN_NAMESPACE = UUID("4f1c2b7e-2512-4940-8a6c-251294060002")
TRY_CHAIN_HINT = "Esta parte sigue a la anterior, así que la probamos también."


def chain_too_long_text(first_untried: int) -> str:
    """What the owner reads when a touch would need more than `AI_PART_TRY_CHAIN_MAX` tries:
    `first_untried` is the number the editor shows on the first untried part of the stretch."""
    return f"Primero prueba la parte {first_untried}; después podrás probar esta."


def quote_changed_text(previews: int) -> str:
    """What the owner reads when the cost the screen showed is not the one at the touch."""
    if previews == 1:
        return "El costo cambió: ahora es 1 vista previa. Revísalo y vuelve a tocar."
    return f"El costo cambió: ahora son {previews} vistas previas. Revísalo y vuelve a tocar."


def try_button_text(previews: int) -> str:
    """The label of the «Probar esta parte» button for a quote of `previews` (D21)."""
    if previews == 0:
        return "Ver la prueba"
    if previews == 1:
        return "Probar esta parte · 1 vista previa"
    return f"Probar las {previews} partes · {previews} vistas previas"


#: m-25205601 (PR 2): «Crear» found its try taken by another «Crear» made at the same time,
#: and the same `try_key` asked again once its try is a part of a Clip.
AI_PART_TRY_TAKEN = "ai_part_try_taken"
AI_PART_TRY_TAKEN_TEXT = "Otra creación usó esta prueba al mismo tiempo. Vuelve a tocar «Crear»."
AI_PART_TRY_ADOPTED = "ai_part_try_adopted"
AI_PART_TRY_ADOPTED_TEXT = "Esta prueba ya está en tu video."


@dataclass(frozen=True)
class AiPartTry:
    """What `try_ai_part` gives back: the loose draft that holds the tried part, the
    fingerprint of what it was made from (`part_fingerprint`), its status and when it stops
    being adoptable (`CLIP_AI_PART_TRY_TTL` from its creation)."""

    draft_id: UUID
    fingerprint: str
    status: str
    expires_at: datetime
    #: m-25205601 (PR 3, D19): the vistas previas THIS call charged (0 when it found the try
    #: already made, or its key again), and the loose drafts of the chain it belongs to,
    #: from its root to this one (just this one for a part that follows no AI part)
    charged_previews: int = 0
    chain: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class TryChainRefusal:
    """Why a touch cannot be made, read for free: more tries than `AI_PART_TRY_CHAIN_MAX`
    (`first_untried` is the number the editor shows on the first part of the stretch with no
    try — the one to try first, which never needs more than one), or the generation queue
    being off (`queue_off`, no `first_untried`)."""

    code: str
    text: str
    first_untried: int | None = None


@dataclass(frozen=True)
class TryQuote:
    """What a touch of «Probar esta parte» would do, read for free (`try_quote`): the vistas
    previas it charges (`previews`; None when `refusal` says why not), the places of the parts
    it makes (`slots`) and the live try it starts from or returns (`reused`)."""

    previews: int | None
    slots: tuple[int, ...] = ()
    reused: UUID | None = None
    refusal: TryChainRefusal | None = None


@dataclass(frozen=True)
class ChainWalk:
    """`walk_chain`'s answer: the links to make (their positions in the chain, root first),
    the live try right before the first of them (or the touched one when none is made) and the
    refusal when they are too many."""

    made: tuple[int, ...]
    anchor: UUID | None
    refusal_at: int | None = None

    def quote(self, links: Sequence[PlannedPart]) -> TryQuote:
        if self.refusal_at is not None:
            first = links[self.refusal_at].slot
            return TryQuote(
                None,
                reused=self.anchor,
                refusal=TryChainRefusal(
                    AI_PART_TRY_CHAIN_TOO_LONG, chain_too_long_text(first), first
                ),
            )
        return TryQuote(len(self.made), tuple(links[k].slot for k in self.made), reused=self.anchor)


@dataclass(frozen=True)
class PreparedAiParts:
    """`_prepare_ai_parts`' answer: the Clip's stamp, its stamped brief, and each part's
    stamped brief with the voice and pipeline versions it is born with."""

    inputs: Any
    clip_brief: ContentBrief
    prepared: tuple[tuple[PlannedPart, ContentBrief, int, str], ...]


# -- what the database tells -------------------------------------------------------------


@dataclass(frozen=True)
class AiPartRow:
    """One AI part (a child `CLIP` with `media.part`) of a Clip, as stored."""

    id: UUID
    slot: int
    status: str
    removed: bool = False
    failure_reason: str | None = None
    #: Its current revision (what its vista previa was charged at, to give it back).
    revision: int = 1
    #: m-25129407: when the part last moved (its row, its vista previa given back at its
    #: revision, its job ending) — for a failed part, when it failed (the owner's 72 h run
    #: from the latest one); None when unknown.
    changed_at: datetime | None = None
    #: Its mode as made now (`reference` / `edit` / `extend`).
    mode: str = "reference"
    #: Its last failure in the owner's words, when it has one.
    failure_detail: str | None = None
    #: m-25389771: a «Sigue a la anterior» that continues the owner's own video.
    own_video: bool = False
    #: m-25389771: the provider was already asked for its current revision (or may be at
    #: any moment): a captured request, a vendor task or a claimed job.
    asked: bool = False


def dependent_follower(rows: Sequence[AiPartRow], slot: int) -> AiPartRow | None:
    """m-25389771: the kept part right after `slot` when it continues that part's file
    («Sigue a la anterior», not one that continues the owner's own video). Pure."""
    follower = next((r for r in rows if r.slot > slot and not r.removed), None)
    if follower is None or follower.mode != "extend" or follower.own_video:
        return None
    return follower


def removal_blocked(rows: Sequence[AiPartRow], slot: int) -> bool:
    """m-25389771: «Quitar» of the part at `slot` is refused only while the part that
    depends on it is being made AND the provider was already asked for it. One that only
    waits becomes «Nueva». The one rule of the screen, the action and the email. Pure."""
    follower = dependent_follower(rows, slot)
    return follower is not None and holds_removal(follower.status, follower.asked)


@dataclass(frozen=True)
class AiPartVideo:
    """A part's kept video (its active version's): the file, its length and the asset's
    params (what `part_join.part_span` reads to keep the right interval)."""

    asset_id: UUID
    object_key: str
    seconds: float
    params: Mapping[str, Any]


class AiPartsStore(Protocol):
    def parts_of(self, *, tenant_id: UUID, clip_id: UUID) -> tuple[AiPartRow, ...]: ...

    def part_video(self, *, tenant_id: UUID, part_id: UUID) -> AiPartVideo | None: ...

    def set_part_trim(
        self, *, tenant_id: UUID, asset_id: UUID, start_s: float, end_s: float
    ) -> None:
        """m-25205615: the interval of a part's file the owner keeps, written in its
        asset's `params.part` (`trim_start_s` / `trim_end_s`, what `part_span` reads)."""
        ...

    def restore_part_trim(
        self, *, tenant_id: UUID, asset_id: UUID, start_s: float | None, end_s: float | None
    ) -> None:
        """m-25388633: the interval as it was before a trim that did not come out (None:
        that end was not set)."""
        ...

    def set_cut_wish(self, *, tenant_id: UUID, asset_id: UUID, wish: Mapping[str, Any]) -> None:
        """m-25400156: the cuts wanted of a part's file beside the ones it could give,
        written in its asset's `params.part.cut_wish` (`_cut_wish`)."""
        ...

    def played(self, *, tenant_id: UUID, clip_id: UUID, keys: Sequence[str]) -> dict[str, UUID]:
        """m-25129407: of `keys`, the ones that are a video (of any version) of one of the
        Clip's AI parts → that part's id."""
        ...

    def file_params(
        self, *, tenant_id: UUID, clip_id: UUID, keys: Sequence[str]
    ) -> dict[str, Mapping[str, Any]]:
        """m-25390354: of `keys`, each AI part file's asset params (what says where the
        file's own interval starts)."""
        ...


class PostgresAiPartsStore:
    """The AI parts as Postgres keeps them — every read through `tenant_session` (RLS)."""

    def parts_of(self, *, tenant_id: UUID, clip_id: UUID) -> tuple[AiPartRow, ...]:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text(f"""
                SELECT d.id, d.part_index, d.status, d.part_removed_at IS NOT NULL AS removed,
                       d.failure_reason, d.revision, d.failure_detail,
                       COALESCE(b.media->'part'->>'mode', 'reference') AS mode,
                       COALESCE(jsonb_typeof(b.media->'part'->'extend_own') = 'object', false)
                           AS own_video,
                       {asked_sql("d")} AS asked,
                       -- m-25129407 (review): when the part last moved. A failure does not
                       -- always write `updated_at` (`finish_generation`, the reaper), but it
                       -- always gives its vista previa back at its revision and ends its job
                       GREATEST(
                           d.updated_at,
                           (SELECT max(c.refunded_at) FROM creation_charges c
                            WHERE c.draft_id = d.id AND c.revision = d.revision),
                           (SELECT max(j.finished_at) FROM creative_jobs j
                            WHERE j.draft_id = d.id AND j.revision = d.revision)
                       ) AS changed_at
                FROM content_drafts d JOIN content_briefs b ON b.id = d.brief_id
                WHERE d.parent_draft_id = :c AND b.media->'part' IS NOT NULL
                  AND jsonb_typeof(b.media->'part') = 'object'
                ORDER BY d.part_index
            """),
                {"c": clip_id},
            ).all()
        return tuple(
            AiPartRow(
                id=row.id,
                slot=int(row.part_index),
                status=str(row.status),
                removed=bool(row.removed),
                failure_reason=row.failure_reason,
                revision=int(row.revision),
                changed_at=row.changed_at,
                mode=str(row.mode),
                failure_detail=row.failure_detail,
                own_video=bool(row.own_video),
                asked=bool(row.asked),
            )
            for row in rows
        )

    def played(self, *, tenant_id: UUID, clip_id: UUID, keys: Sequence[str]) -> dict[str, UUID]:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import bindparam, text  # noqa: PLC0415

        if not keys:
            return {}
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text("""
                SELECT a.object_key, d.id
                FROM image_assets a
                JOIN content_drafts d ON d.id = a.draft_id
                JOIN content_briefs b ON b.id = d.brief_id
                WHERE a.object_key IN :keys AND d.parent_draft_id = :c
                  AND jsonb_typeof(b.media->'part') = 'object'
            """).bindparams(bindparam("keys", expanding=True)),
                {"keys": list(keys), "c": clip_id},
            ).all()
        return {str(row.object_key): row.id for row in rows}

    def file_params(
        self, *, tenant_id: UUID, clip_id: UUID, keys: Sequence[str]
    ) -> dict[str, Mapping[str, Any]]:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import bindparam, text  # noqa: PLC0415

        if not keys:
            return {}
        with tenant_session(tenant_id) as session:
            rows = session.execute(
                text("""
                SELECT a.object_key, a.params
                FROM image_assets a JOIN content_drafts d ON d.id = a.draft_id
                WHERE a.object_key IN :keys AND d.parent_draft_id = :c
                ORDER BY a.created_at
            """).bindparams(bindparam("keys", expanding=True)),
                {"keys": list(keys), "c": clip_id},
            ).all()
        return {str(r.object_key): r.params for r in rows if isinstance(r.params, Mapping)}

    def part_video(self, *, tenant_id: UUID, part_id: UUID) -> AiPartVideo | None:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            row = session.execute(
                text("""
                SELECT a.id, a.object_key, a.params
                FROM image_assets a JOIN content_drafts d ON d.id = a.draft_id
                WHERE a.draft_id = :p AND a.media_type = 'video' AND a.object_key IS NOT NULL
                  AND a.version_id IS NOT DISTINCT FROM d.active_version_id
                ORDER BY a.position, a.created_at DESC
                LIMIT 1
            """),
                {"p": part_id},
            ).first()
        if row is None:
            return None
        params = row.params if isinstance(row.params, Mapping) else {}
        # Seedance answers the length as text ("5") and the row keeps it that way
        seconds = video_seconds_of(params.get("duration_seconds"))
        if seconds is None:
            return None
        return AiPartVideo(
            asset_id=row.id, object_key=str(row.object_key), seconds=seconds, params=params
        )

    def set_part_trim(
        self, *, tenant_id: UUID, asset_id: UUID, start_s: float, end_s: float
    ) -> None:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            session.execute(
                text("""
                UPDATE image_assets
                SET params = jsonb_set(
                    jsonb_set(params, '{part,trim_start_s}', to_jsonb(CAST(:s AS float8))),
                    '{part,trim_end_s}', to_jsonb(CAST(:e AS float8))
                )
                WHERE id = :a AND jsonb_typeof(params->'part') = 'object'
            """),
                {"a": asset_id, "s": round(start_s, 3), "e": round(end_s, 3)},
            )

    def set_cut_wish(self, *, tenant_id: UUID, asset_id: UUID, wish: Mapping[str, Any]) -> None:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415
        from sqlalchemy import text  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            session.execute(
                text("""
                UPDATE image_assets
                SET params = jsonb_set(params, '{part,cut_wish}', CAST(:w AS jsonb))
                WHERE id = :a AND jsonb_typeof(params->'part') = 'object'
            """),
                {"a": asset_id, "w": json.dumps(dict(wish))},
            )

    def restore_part_trim(
        self, *, tenant_id: UUID, asset_id: UUID, start_s: float | None, end_s: float | None
    ) -> None:
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            restore_part_trim_in_session(session, asset_id=asset_id, start_s=start_s, end_s=end_s)


def restore_part_trim_in_session(
    session: Any, *, asset_id: UUID, start_s: float | None, end_s: float | None
) -> None:
    """`AiPartsStore.restore_part_trim` in the caller's transaction (its business's, RLS)."""
    from sqlalchemy import text  # noqa: PLC0415

    ends = {"trim_start_s": start_s, "trim_end_s": end_s}
    session.execute(
        text("""
        UPDATE image_assets
        SET params = jsonb_set(
            params, '{part}',
            ((params->'part') - 'trim_start_s' - 'trim_end_s') || CAST(:ends AS jsonb)
        )
        WHERE id = :a AND jsonb_typeof(params->'part') = 'object'
    """),
        {"a": asset_id, "ends": json.dumps({k: v for k, v in ends.items() if v is not None})},
    )


# -- pure ----------------------------------------------------------------------------------


def has_ai_part_blocks(brief: ContentBrief) -> bool:
    """A top-level Clip with at least one «parte con IA» block still in its recipe."""
    return (
        brief.kind is ContentKind.CLIP
        and brief.media.part is None
        and bool(ai_part_blocks(brief.media.segments))
    )


#: The placeholder stretch of an AI part not made yet, only to check the recipe the owner
#: sees (`virtual_brief`): never stored, never read.
_PLAN_NAMESPACE = UUID("4f1c2b7e-2512-4940-8a6c-251294060001")


def _placeholder(
    tenant_id: UUID, entry_at: int, segment: SourceSegment, seconds: int
) -> SourceSegment:
    folder = uuid5(_PLAN_NAMESPACE, f"{tenant_id}:{entry_at}")
    return SourceSegment(
        key=f"t/{tenant_id}/generated/{folder}/ai-part-plan.mp4",
        start_s=0.0,
        end_s=float(seconds),
        speed=1.0,
        transition_in=segment.transition_in,
    )


def virtual_brief(brief: ContentBrief, tenant_id: UUID) -> ContentBrief:
    """The recipe as the owner sees it before «Crear»: each AI block a stretch of its
    entry's seconds at ×1, in its place, with its join. Only to check what the assembly
    will make of it (`refuse_unbuilt_recipe`, through `new_draft_inputs`) — the AI rules
    themselves are `validate_brief_recipe`'s on the real brief. Pure."""
    media = brief.media
    segments = []
    for segment in media.segments:
        entry_at = segment.ai_part_at
        if entry_at is None or entry_at >= len(media.ai_parts):
            segments.append(segment)
            continue
        segments.append(
            _placeholder(tenant_id, entry_at, segment, media.ai_parts[entry_at].seconds)
        )
    # m-25142725: the tracks only feed the children; the recipe checked here is the
    # assembly's, which never reads them (`without_tracks`)
    return without_tracks(
        brief.model_copy(
            update={"media": media.model_copy(update={"segments": tuple(segments), "ai_parts": ()})}
        )
    )


@dataclass(frozen=True)
class PlannedPart:
    """One AI block of a Clip, as created: its block's place on the track (from 0), its
    entry in `ai_parts`, its child's place (`part_index`) and the entry."""

    at: int
    entry_at: int
    slot: int
    entry: VideoPartPlan


def is_added_part_brief(brief: ContentBrief, *, made: bool = True) -> bool:
    """m-25142982: a MADE Clip's brief with an AI block added by its owner
    (`clip_ai_part_actions.add_part`) — AI blocks in a brief the server derived
    (`derived_from_brief_id`, which «Crear» always clears). m-25112921 (ADR 50 §14):
    `made` — the Clip already has a done version; a brief the server derived while the
    Clip was still on its first «Crear» can never count as an added part. Pure."""
    media = brief.media
    return (
        made
        and has_ai_part_blocks(brief)
        and media.derived_from_brief_id is not None
        # review of m-25142982: never a Clip of another path the server derived
        and not media.clip_avatar_plan
        and not media.clip_avatar_block
        and not media.character_scenes
    )


def entry_slots(
    brief: ContentBrief, rows: Sequence[AiPartRow] = (), *, made: bool = True
) -> dict[int, int]:
    """Each AI block's child place (`part_index`), `{entry_at: slot}`. A «Crear» brief:
    by the order of its blocks on the timeline (`ai_part_slots`). m-25142982: a made Clip
    with a part added (`is_added_part_brief`) — its parts made before are stretches of
    their files, so its AI blocks are the NEWEST children: the highest places among
    `rows` (every AI part of the Clip, removed ones too), in timeline order. An added
    part always takes the place after every child the Clip has, and nothing else is
    added while the Clip waits for it. Pure."""
    slots = ai_part_slots(brief.media.segments)
    if not slots or not is_added_part_brief(brief, made=made) or not rows:
        return slots
    newest = sorted(row.slot for row in rows)[-len(slots) :]
    if len(newest) < len(slots):
        return slots  # broken: `ai_parts_gate` finds no row for a place and fails it
    return {entry_at: newest[order - 1] for entry_at, order in slots.items()}


def planned_parts(
    brief: ContentBrief, slots: Mapping[int, int] | None = None
) -> tuple[PlannedPart, ...]:
    """The Clip's AI blocks in timeline order with their child's place (`slots`, default
    the «Crear» order `ai_part_slots`; m-25142982: `entry_slots`). Pure."""
    media = brief.media
    if slots is None:
        slots = ai_part_slots(media.segments)
    found: list[PlannedPart] = []
    for at, segment in enumerate(media.segments):
        entry_at = segment.ai_part_at
        if entry_at is None or entry_at >= len(media.ai_parts) or slots.get(entry_at) is None:
            continue
        if any(p.entry_at == entry_at for p in found):
            continue
        found.append(PlannedPart(at, entry_at, slots[entry_at], media.ai_parts[entry_at]))
    return tuple(found)


def follows_ai_part(brief: ContentBrief, planned: PlannedPart) -> bool:
    """«Sigue a la anterior» right after ANOTHER AI part (D13 case a): an `extend` whose
    previous block of the timeline is an AI block. After the owner's own video (case b) it
    needs no previous try. Pure."""
    return (
        planned.entry.mode == "extend"
        and planned.at > 0
        and brief.media.segments[planned.at - 1].ai_part_at is not None
    )


def chain_links(brief: ContentBrief, planned: PlannedPart) -> tuple[PlannedPart, ...]:
    """m-25205601 (D18): the parts a try of `planned` may need, from the chain's root to
    `planned`: walking back while a part follows another AI part, the root being an AI part
    that is not an `extend`, or an `extend` right after the owner's own video. Pure."""
    every = {p.entry_at: p for p in planned_parts(brief)}
    links = [planned]
    while follows_ai_part(brief, links[0]):
        before = brief.media.segments[links[0].at - 1].ai_part_at
        previous = every.get(before) if before is not None else None
        if previous is None or any(p.entry_at == previous.entry_at for p in links):
            raise ValueError("an AI part follows a block with no AI part")
        links.insert(0, previous)
    return tuple(links)


def walk_chain(fingerprints: Sequence[str], live: Mapping[str, UUID]) -> ChainWalk:
    """m-25205601 (D18): which links of a chain (`fingerprints`, root first, each already
    chained to the one before it) a touch has to make, given the LIVE tries by fingerprint.
    Back from the touched link, the first live try is the anchor (reused, never charged); the
    links after it are made. More than `AI_PART_TRY_CHAIN_MAX` of them are refused, naming
    the first (`refusal_at`). The touched link live: nothing is made. Pure."""
    at = len(fingerprints) - 1
    while at >= 0 and fingerprints[at] not in live:
        at -= 1
    made = tuple(range(at + 1, len(fingerprints)))
    anchor = live[fingerprints[at]] if at >= 0 else None
    if len(made) > AI_PART_TRY_CHAIN_MAX:
        return ChainWalk(made, anchor, refusal_at=made[0])
    return ChainWalk(made, anchor)


def part_references(clip: ContentBrief, entry_at: int) -> PartReferences | None:
    """m-25142725: what the AI part of `clip`'s entry `entry_at` takes from the reference
    tracks (`references_for_parts`, the active video model's caps), None when its block
    is not on the timeline. Pure."""
    return next((r for r in references_for_parts(clip) if r.entry_at == entry_at), None)


def _references_of(brief: ContentBrief) -> dict[int, PartReferences]:
    """m-25142725 (PR B): each part's items of the reference tracks, on the owner's timeline,
    once — over a cap the Clip is refused here (`RecipeRefused`), before any read or write.
    Empty on a brief with `references_version` 0. Pure."""
    from qualify_api.creative.video_pipeline.recipe import RecipeRefused  # noqa: PLC0415

    references: dict[int, PartReferences] = {}
    if brief.media.references_version >= 1:
        references = {r.entry_at: r for r in references_for_parts(brief)}
        over = tuple(p for r in references.values() for p in r.problems)
        if over:
            raise RecipeRefused(over)
    return references


#: The brief fields a row stores (`service._brief_row`): what a fingerprint reads, so a stored
#: brief and the stamped one it came from give the same one.
_FINGERPRINT_FIELDS = frozenset(
    {
        "brand_id",
        "objective",
        "content_type",
        "topic",
        "product_ref",
        "platform",
        "format",
        "intent",
        "image_route",
        "source_media_key",
        "video_plan",
        "constraints",
        "variants_requested",
        "kind",
        "media",
        "awareness_level",
    }
)


#: m-25026640: where a part's reference sits on the tracks — never in its fingerprint.
_PLACE_OF_A_REFERENCE = ("start_s", "end_s", "row")


def part_fingerprint(
    child: ContentBrief,
    *,
    voice_version: int,
    pipeline_version: str,
    price: CreationPrice,
    weights_version: str | None = None,
    previous: str | None = None,
) -> str:
    """m-25205601 (D5, D16): what a tried part was made from, as a sha256 of the canonical JSON of
    its stamped child brief WITHOUT its place on the timeline, with the voice and pipeline
    versions, its price (`weight_for`) and the version of the price table. Two parts with the
    same fingerprint make the same video at the same cost, wherever they sit — so «Crear» can
    take a try as its own part instead of making and charging it again. Pure and
    deterministic; a change of anything the recipe, the brand or the price table says gives
    another one.

    The place left out: `media.part.index`, `follows_try` and, m-25026640, `start_s`, `end_s`
    and `row` of each of `media.part.references` (moving or trimming another block shifts
    them; only their `key`, `kind`, origin and order reach the video). `extend_own`'s seconds
    stay: they say which stretch is continued. The stored brief is not touched.

    `previous`: the fingerprint of the try an `extend` part right after another AI part
    continues — part of the answer, so a change in the previous part changes this one too."""
    dumped = child.model_dump(mode="json", include=set(_FINGERPRINT_FIELDS))
    part = (dumped.get("media") or {}).get("part")
    if isinstance(part, dict):
        part.pop("index", None)
        part.pop("follows_try", None)
        for reference in part.get("references") or ():
            for name in _PLACE_OF_A_REFERENCE:
                reference.pop(name, None)
    weights = load_weights() if weights_version is None else load_weights(weights_version)
    payload = {
        "brief": dumped,
        "voice_version": voice_version,
        "pipeline_version": pipeline_version,
        "price": [
            price.request_kind,
            price.weight,
            price.presenter_seconds,
            price.videos,
            price.video_seconds,
        ],
        "weights": [weights.version, weights.pricing_table_version],
    }
    if previous is not None:
        payload["previous"] = previous
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _entry_from_references(
    clip: ContentBrief, entry: VideoPartPlan, references: PartReferences | None
) -> tuple[VideoPartPlan, tuple[ClipReference, ...]]:
    """m-25142725 (PR B): `entry` with its `clip_*_keys` derived from the tracks' items
    under its block — always an explicit photo tuple, empty when none applies, so the
    part never inherits the Clip's photos; a product's photo is the `product`, any other
    photo `unroled_image_role` — and the items it took, for `PartRef.references`. Over
    its model's caps it is refused (`RecipeRefused`), never cut. Pure."""
    from qualify_api.creative.video_pipeline.recipe import RecipeRefused  # noqa: PLC0415

    if references is not None and references.problems:
        raise RecipeRefused(references.problems)
    photos = references.photos if references is not None else ()
    videos = references.videos if references is not None else ()
    audios = references.audios if references is not None else ()
    unroled = unroled_image_role(clip)
    derived = VideoPartPlan.model_validate(
        {
            **entry.model_dump(),
            "clip_image_keys": tuple(ref.key for ref in photos),
            "clip_image_roles": tuple(
                "product" if ref.origin == "product" else unroled for ref in photos
            ),
            # «Igual al original»: its `clip_video_keys` are the reel's window it changes
            # (the part's source, never a reference: `REEL_WINDOW_ENTRY_FIELD`) — kept
            "clip_video_keys": (
                entry.clip_video_keys if entry.mode == "edit" else tuple(ref.key for ref in videos)
            ),
            "clip_audio_keys": tuple(ref.key for ref in audios),
        }
    )
    return derived, (*photos, *videos, *audios)


def entry_in_mode(
    old: PartRef, entry: VideoPartPlan
) -> tuple[VideoPartPlan, tuple[ClipReference, ...]]:
    """m-25142725: a part of a Clip on the tracks made again in another mode
    (`clip_ai_part_actions`, «Cambiar a…» / «Hacerla nueva»): `entry` (from `old`) with
    the videos and audios it took at «Crear» only while it stays «Nueva» — never a
    reference turned into the source of «Igual al original» — and the items it still
    uses, for `PartRef.references`. Its photos stay as given. Pure."""
    keeps_av = entry.mode == "reference"
    videos = tuple(r for r in old.references if r.kind == "video" and keeps_av)
    audios = tuple(r for r in old.references if r.kind == "audio" and keeps_av)
    photos = tuple(
        r for r in old.references if r.kind == "photo" and r.key in (entry.clip_image_keys or ())
    )
    window = entry.clip_video_keys if entry.mode == "edit" and old.mode == "edit" else ()
    derived = VideoPartPlan.model_validate(
        {
            **entry.model_dump(),
            "clip_video_keys": window or tuple(r.key for r in videos),
            "clip_audio_keys": tuple(r.key for r in audios),
        }
    )
    return derived, (*photos, *videos, *audios)


def without_tracks(brief: ContentBrief, *, photos: Iterable[str] = ()) -> ContentBrief:
    """`brief` without the Clip's reference tracks (`clip_references`, and version 0):
    they only feed «Crear»; a child, a recipe checked after it, and the assembled Clip
    carry what they took instead. A Pinterest origin (`source_pins`) of a photo only the
    tracks held goes with them — kept only for `photos`, the track photos a part took
    (its own `clip_image_keys`). Pure; `brief` itself when it has no tracks."""
    media = brief.media
    if not media.clip_references and not media.references_version:
        return brief
    tracks = {ref.key for ref in media.clip_references if ref.kind == "photo"}
    kept = (media.pinterest_image_keys - tracks) | set(photos)
    return brief.model_copy(
        update={
            "media": media.model_copy(
                update={
                    "clip_references": (),
                    "references_version": 0,
                    "source_pins": tuple(p for p in media.source_pins if p.image_key in kept),
                }
            )
        }
    )


def child_brief(
    clip: ContentBrief, planned: PlannedPart, references: PartReferences | None = None
) -> ContentBrief:
    """An AI part's own brief: the child of a video by parts (`parts._child_brief`, a
    9:16 `CLIP` of the part's generation length in its mode, no logo, no subtitles, no
    texts — the Clip carries them once), under a Clip instead of a `SHOT_VIDEO`. It never
    carries the Clip's `ai_parts`. An «extend» right after the owner's own video names
    that stretch (`PartRef.extend_own`, m-25129406) — the producer continues it.

    m-25142725 (PR B): on a Clip with `references_version` 1 the part's photos, videos
    and audios are the tracks' items under its block (`references`, else
    `part_references` of `clip`), recorded on `PartRef.references`; the child never
    carries the Clip's tracks. A Clip with `references_version` 0 is made as before. Pure."""
    from qualify_api.creative.parts import _child_brief  # noqa: PLC0415

    on_tracks = clip.media.references_version >= 1
    taken: tuple[ClipReference, ...] = ()
    if on_tracks:
        if references is None:
            references = part_references(clip, planned.entry_at)
        entry, taken = _entry_from_references(clip, planned.entry, references)
        planned = replace(planned, entry=entry)
    own: SourceSegment | None = None
    if planned.entry.mode == "extend" and planned.at > 0:
        before = clip.media.segments[planned.at - 1]
        if before.kind == "video":
            own = before.model_copy(update={"transition_in": None})
    # never the Clip's AI plan, nor the avatar plan it also waits for (ADR 50 §14)
    parent = clip.model_copy(
        update={"media": clip.media.model_copy(update={"ai_parts": (), "clip_avatar_plan": ()})}
    )
    if on_tracks:
        # the child's tracks are resolved into its own keys (provenance on `PartRef`): it
        # is a brief before the tracks, never one whose keys `references_and_old_fields`
        # would refuse; a Pinterest origin of a track photo goes only to the part that
        # took it
        parent = without_tracks(parent, photos=planned.entry.clip_image_keys or ())
    made = _child_brief(parent, planned.entry, planned.slot, None, extend_own=own)
    update: dict[str, Any] = {"ai_parts": ()}
    if on_tracks and made.media.part is not None:
        update["part"] = PartRef.model_validate(
            {**made.media.part.model_dump(), "references": [r.model_dump() for r in taken]}
        )
    return made.model_copy(update={"media": made.media.model_copy(update=update)})


@dataclass(frozen=True)
class Resolved:
    """`resolve`'s answer: the brief the Clip is assembled from, and how many of its texts
    and effects moved to the real lengths or were cut away."""

    brief: ContentBrief
    moved: int = 0
    dropped: int = 0
    #: m-25400156: (the part's asset, its `cut_wish`) of each file that could not give
    #: the cut wanted — to be written with the brief.
    wishes: tuple[tuple[UUID, Mapping[str, Any]], ...] = ()


def _file_seconds(video: AiPartVideo) -> float:
    """m-25400156: how long the part's file is, as measured (never past what the
    provider answered, `_made_bounds`); the provider's answer when it was not measured
    (`part_extend.new_stretch_end`: of an «extend», it may count the new stretch only)."""
    from qualify_api.creative.part_extend import new_stretch_end  # noqa: PLC0415

    part = video.params.get("part")
    meta = part if isinstance(part, Mapping) else {}
    measured = meta.get("made_seconds")
    if not isinstance(measured, int | float) or measured <= 0:
        return new_stretch_end(meta, video.seconds) or video.seconds
    return _made_bounds(video)[1]


def part_stretch(
    segment: SourceSegment, video: AiPartVideo, seconds: float | None = None
) -> SourceSegment:
    """An AI block as the stretch of its child's video it plays: at ×1, the interval the
    join of a video by parts keeps (`part_join.part_span`: the trim, an «Igual al
    original» window, an «extend» that repeats the part before), never longer than the
    block's planned `seconds` (a 4 s part that came out 4.2 s plays 4 s), its join kept.
    Pure."""
    from qualify_api.creative.part_join import part_span  # noqa: PLC0415

    start, end = part_span(video.params)
    length = _file_seconds(video)
    end_s = length if end is None else min(end, length)
    start_s = min(max(0.0, start), max(0.0, end_s - 0.1))
    if seconds is not None:
        end_s = min(end_s, start_s + seconds)
    return SourceSegment(
        key=video.object_key,
        start_s=round(start_s, 3),
        end_s=round(end_s, 3),
        speed=1.0,
        transition_in=segment.transition_in,
    )


def resolve(brief: ContentBrief, videos: Mapping[int, AiPartVideo]) -> Resolved:
    """The Clip's recipe with its AI parts made (`videos`: entry → its child's video): each
    AI block the stretch of its video (`part_stretch`), `ai_parts` emptied; every text and
    effect timed on the planned timeline moved to the real one (a time inside a part
    keeps its place in it), cut at the new end, dropped when it would start at or after
    it. m-25129407: an AI block whose entry has no video (its part removed by the owner)
    is dropped — its seconds collapse, so a text inside it goes with it. Pure."""
    media = brief.media
    points: list[tuple[float, float]] = [(0.0, 0.0)]
    segments: list[SourceSegment] = []
    wishes: list[tuple[UUID, Mapping[str, Any]]] = []
    for segment in media.segments:
        e, r = points[-1]
        entry_at = segment.ai_part_at
        if entry_at is None:
            segments.append(segment)
            points.append((e + segment.output_seconds, r + segment.output_seconds))
            continue
        planned = float(media.ai_parts[entry_at].seconds)
        if entry_at not in videos:
            points.append((e + planned, r))
            continue
        video = videos[entry_at]
        stretch = part_stretch(segment, video, planned)
        segments.append(stretch)
        points.append((e + planned, r + stretch.output_seconds))
        meta = video.params.get("part")
        meta = meta if isinstance(meta, Mapping) else {}
        wanted = planned
        trim_start, trim_end = meta.get("trim_start_s"), meta.get("trim_end_s")
        if trim_start is not None and trim_end is not None:
            wanted = min(wanted, trim_end - trim_start)
        offset = stretch.start_s - _natural_start(video.params)
        wish = _cut_wish(video, [(stretch, offset, wanted)])
        if wish is not None:
            wishes.append((video.asset_id, wish))
    return replace(_retimed(brief, segments, points), wishes=tuple(wishes))


def _natural_start(params: Mapping[str, Any]) -> float:
    """Where a part file's own interval starts, WITHOUT the owner's trim: `part_span`'s
    start (an «Igual al original» window, an «extend» that repeats the part before). Pure."""
    from qualify_api.creative.part_join import part_span  # noqa: PLC0415

    part = params.get("part")
    if not isinstance(part, Mapping):
        return 0.0
    untrimmed = {k: v for k, v in part.items() if k not in ("trim_start_s", "trim_end_s")}
    return part_span({"part": untrimmed})[0]


def _made_bounds(video: AiPartVideo) -> tuple[float, float]:
    """The stretch of a part's file that was really made for it, `(low, high)`: all of it,
    after the part before in an «extend» that repeats it; never past the end the provider
    answered (`part_extend.new_stretch_end`). A file that was not measured counts its
    `generation_seconds`, else that end. Pure."""
    from qualify_api.creative.part_extend import (  # noqa: PLC0415
        extend_offset,
        new_stretch_end,
    )
    from qualify_api.creative.part_join import made_seconds  # noqa: PLC0415

    part = video.params.get("part")
    meta = part if isinstance(part, Mapping) else {}
    low = extend_offset(meta)
    high = made_seconds(video.params)
    if low > 0 and (high is None or high <= low or not meta.get("made_seconds")):
        # the generated length is the new stretch only, after the part before
        generated = meta.get("generation_seconds")
        high = None if not generated else low + float(generated)
    answered = new_stretch_end(meta, video.seconds) or video.seconds
    if high is None:
        high = answered
    elif answered > low:
        high = min(high, answered)
    return min(low, max(0.0, high - 0.1)), high


def _trim_of(params: Mapping[str, Any]) -> list[Any]:
    part = params.get("part")
    meta = part if isinstance(part, Mapping) else {}
    return [meta.get("trim_start_s"), meta.get("trim_end_s")]


def _same(a: float, b: float) -> bool:
    return abs(a - b) < 2e-3


def _cut_wish(
    video: AiPartVideo, cuts: Sequence[tuple[SourceSegment, float, float]]
) -> dict[str, Any] | None:
    """m-25400156: what `params.part.cut_wish` keeps of `cuts` (the stretch played, the
    offset and length wanted) when one of them is not the cut wanted, else None. The
    file's trim is kept beside them: a trim by its owner since forgets the wish. Pure."""
    natural = _natural_start(video.params)
    if all(
        _same(s.start_s, natural + offset) and _same(s.end_s - s.start_s, length)
        for s, offset, length in cuts
    ):
        return None
    return {
        "trim": _trim_of(video.params),
        "cuts": [
            [s.start_s, s.end_s, round(offset, 3), round(length, 3)] for s, offset, length in cuts
        ],
    }


def remembered_cuts(
    params: Mapping[str, Any] | None, played: Sequence[SourceSegment]
) -> list[tuple[float, float]] | None:
    """m-25400156: (offset, length) wanted of each stretch of one file as its `cut_wish`
    remembers them, while every stretch is still one it fitted and the owner trimmed
    nothing since; else None. Pure."""
    part = (params or {}).get("part")
    wish = part.get("cut_wish") if isinstance(part, Mapping) else None
    if params is None or not isinstance(wish, Mapping) or wish.get("trim") != _trim_of(params):
        return None
    left = list(wish.get("cuts") or ())
    found: list[tuple[float, float]] = []
    for s in played:
        hit = next((c for c in left if _same(c[0], s.start_s) and _same(c[1], s.end_s)), None)
        if hit is None:
            return None
        left.remove(hit)
        found.append((float(hit[2]), float(hit[3])))
    return found


def _wanted_cuts(
    params: Mapping[str, Any] | None, played: Sequence[SourceSegment], natural: float
) -> list[tuple[float, float]]:
    """m-25400156: (offset from where the file's own interval starts, length) wanted of
    each stretch of one file: the remembered ones (`remembered_cuts`), else the stretches
    as they are (their offset from `natural`). In milliseconds, so a pass run again works
    from the same numbers. Pure."""
    found = remembered_cuts(params, played)
    if found is not None:
        return found
    return [(round(s.start_s - natural, 3), round(s.end_s - s.start_s, 3)) for s in played]


def _fit_together(
    wanted: Sequence[tuple[float, float]], low: float, high: float
) -> list[tuple[float, float]]:
    """m-25400156: the stretches of ONE part (`wanted`: start, length) placed inside its
    file's `[low, high]`, as (start, length) in the same order given. They keep their
    order in the file and never overlap more than wanted: each slides back before it is
    cut, and when all cannot fit they shrink in the same proportion. Pure."""
    order = sorted(range(len(wanted)), key=lambda i: wanted[i][0])
    at = [wanted[i][0] for i in order]
    lengths = [wanted[i][1] for i in order]
    n = len(order)

    def gap(j: int, i: int) -> float:
        """The least distance from the start of `j` to the start of `i` (after it)."""
        return min(at[i] - at[j], lengths[j])

    least: list[float] = []
    for i in range(n):
        least.append(max((least[j] + gap(j, i) for j in range(i)), default=0.0))
    need = max((p + length for p, length in zip(least, lengths, strict=True)), default=0.0)
    scale = min(1.0, (high - low) / need) if need > 0 else 1.0
    starts: list[float] = []
    for i in range(n):
        after = (starts[j] + gap(j, i) * scale for j in range(i))
        starts.append(max(at[i], low, *after))
    for i in reversed(range(n)):
        before = (starts[k] - gap(i, k) * scale for k in range(i + 1, n))
        starts[i] = min(starts[i], high - lengths[i] * scale, *before)
    placed = [(0.0, 0.0)] * n
    for i, original in enumerate(order):
        placed[original] = (starts[i], lengths[i] * scale)
    return placed


def _cap_what_is_won(before: Sequence[SourceSegment], out: list[SourceSegment]) -> None:
    """m-25400156: gives each stretch of `out` that grew over `before` only what fits in
    the video's 60 s, in order, cutting its end — nothing is placed again, so no overlap
    appears. A video already past the 60 s does not grow. In place."""

    def length(s: SourceSegment) -> float:
        return round(s.end_s - s.start_s, 3)

    def until(s: SourceSegment, size: float) -> SourceSegment:
        return s.model_copy(update={"end_s": round(s.start_s + size, 3)})

    grown = {
        i: length(s) for i, s in enumerate(out) if length(s) > length(before[i])
    }  # block -> the length it could have
    for i in grown:
        out[i] = until(out[i], length(before[i]))
    for i, wanted in grown.items():
        held = length(before[i])
        room = LOCAL_TOTAL_MAX_S - sum(s.output_seconds for s in out)
        more = min(wanted - held, math.floor(max(0.0, room) * out[i].speed * 1000 + 1e-6) / 1000)
        out[i] = until(out[i], held + more)
        # the recipe's own sum is strict: not a hair of float noise past it
        while more > 0 and sum(s.output_seconds for s in out) > LOCAL_TOTAL_MAX_S:
            more = round(more - 0.001, 3)
            out[i] = until(out[i], held + more)


def refresh(
    brief: ContentBrief,
    swaps: Mapping[str, AiPartVideo],
    before: Mapping[str, Mapping[str, Any]] | None = None,
) -> Resolved:
    """m-25129407: a made Clip's recipe with each stretch of an OLD version of one of its
    parts (`swaps`: the old file → the part's active video) played from the new file, its
    speed and join kept; texts and effects moved to the new lengths as `resolve` moves
    them. m-25390354: the cut is kept relative to where each file's own interval starts
    (`_natural_start`; `before`: the old file → its asset params), with the same length,
    anywhere inside what was made (`_made_bounds`, not only the planned seconds): slid
    back when it does not fit at the end, the whole of it when the new file is shorter.
    Without the old file's params the cut starts where it did. m-25400156: the cut tried
    is the one wanted (`_wanted_cuts`), the stretches of one part fitted together
    (`_fit_together`), and what is won back stops at the video's 60 s. Pure."""
    segments = list(brief.media.segments)
    #: new file -> (block, offset wanted, length wanted) of each stretch that plays it
    groups: dict[str, list[tuple[int, float, float]]] = {}
    videos: dict[str, AiPartVideo] = {}
    for key, video in swaps.items():
        at = [i for i, s in enumerate(segments) if s.kind == "video" and s.key == key]
        if not at:
            continue
        old = (before or {}).get(key)
        natural = _natural_start(video.params if old is None else old)
        wanted = _wanted_cuts(old, [segments[i] for i in at], natural)
        videos[video.object_key] = video
        groups.setdefault(video.object_key, []).extend(
            (i, offset, length) for i, (offset, length) in zip(at, wanted, strict=True)
        )

    #: block -> the stretch of its new file, in milliseconds
    placed: dict[int, SourceSegment] = {}
    for new_key, cuts in groups.items():
        video = videos[new_key]
        natural = _natural_start(video.params)
        fitted = _fit_together(
            [(natural + offset, length) for _, offset, length in cuts], *_made_bounds(video)
        )
        for (i, _, _), (start, length) in zip(cuts, fitted, strict=True):
            placed[i] = SourceSegment(
                key=new_key,
                start_s=round(start, 3),
                end_s=round(start + length, 3),
                # the owner's speed on that stretch is kept (review of m-25129407)
                speed=segments[i].speed,
                transition_in=segments[i].transition_in,
            )
    out = [placed.get(i, segment) for i, segment in enumerate(segments)]
    _cap_what_is_won(segments, out)

    points: list[tuple[float, float]] = [(0.0, 0.0)]
    for segment, stretch in zip(segments, out, strict=True):
        e, r = points[-1]
        points.append((e + segment.output_seconds, r + stretch.output_seconds))
    wishes: list[tuple[UUID, Mapping[str, Any]]] = []
    for new_key, cuts in groups.items():
        wish = _cut_wish(videos[new_key], [(out[i], offset, size) for i, offset, size in cuts])
        if wish is not None:
            wishes.append((videos[new_key].asset_id, wish))
    return replace(_retimed(brief, out, points), wishes=tuple(wishes))


def _retimed(
    brief: ContentBrief, segments: Sequence[SourceSegment], points: Sequence[tuple[float, float]]
) -> Resolved:
    """`brief` with `segments` and its texts and effects moved from the planned timeline
    to the real one through `points` (`(planned, real)` at each block's end). The first
    block never keeps a join (nothing before it to join with), and a text or effect is
    cut where the joined blocks end (`recipe.joined_end_s`). Pure."""
    from qualify_api.creative.video_pipeline.recipe import joined_end_s  # noqa: PLC0415

    # m-25142725: the tracks fed the parts; the assembled Clip has none left, nor a
    # Pinterest origin of a photo only they held
    brief = without_tracks(brief)
    media = brief.media
    segments = list(segments)
    if segments and segments[0].transition_in is not None:
        segments[0] = segments[0].model_copy(update={"transition_in": None})
    total = joined_end_s(segments, points[-1][1])
    move = _mapper(points)
    moved = dropped = 0
    texts = []
    for layer in media.text_layers:
        start = round(move(layer.start_s), 3)
        end = None if layer.end_s is None else round(min(move(layer.end_s), total), 3)
        if start >= total or (end is not None and end <= start):
            dropped += 1
            continue
        moved += int((start, end) != (layer.start_s, layer.end_s))
        texts.append(layer.model_copy(update={"start_s": start, "end_s": end}))
    effects = []
    for effect in media.effects:
        if effect.start_s is None or effect.end_s is None:
            effects.append(effect)
            continue
        start = round(move(effect.start_s), 3)
        end = round(min(move(effect.end_s), total), 3)
        if start >= total or end <= start:
            dropped += 1
            continue
        moved += int((start, end) != (effect.start_s, effect.end_s))
        effects.append(effect.model_copy(update={"start_s": start, "end_s": end}))
    fresh = ContentBrief.model_validate(
        {
            **brief.model_dump(),
            "media": {
                **media.model_dump(),
                "segments": tuple(s.model_dump() for s in segments),
                "text_layers": tuple(t.model_dump() for t in texts),
                "effects": tuple(f.model_dump() for f in effects),
                "ai_parts": (),
            },
        }
    )
    return Resolved(fresh, moved=moved, dropped=dropped)


def remaining_brief(
    brief: ContentBrief,
    tenant_id: UUID,
    *,
    rows: Sequence[AiPartRow] = (),
    removed_parts: frozenset[int] = frozenset(),
    removed_avatars: frozenset[int] = frozenset(),
    made: bool,
) -> ContentBrief:
    """m-25460987: the recipe a waiting Clip will be assembled from once what its owner
    took out is gone, only to check it (never stored: the assembly moves the stored
    texts itself). AI blocks are stretches at their planned seconds and the avatars left
    stay in `clip_avatar_plan`, their `at` counted over the blocks left. What was removed
    (`removed_parts`: child places, as `entry_slots` reads `rows` and `made`;
    `removed_avatars`: plan slots) lasts its planned seconds on the planned timeline and
    none on the real one, so texts and effects move as the assembly moves them
    (`_retimed`). With nothing removed, the recipe as the owner sees it, unmoved. Pure."""
    planned = virtual_brief(brief, tenant_id) if has_ai_part_blocks(brief) else brief
    slots = entry_slots(brief, rows, made=made)
    gone_entries = {entry_at for entry_at, slot in slots.items() if slot in removed_parts}
    plan = planned.media.clip_avatar_plan
    if not gone_entries and not removed_avatars.intersection(e.slot for e in plan):
        return planned
    line = avatar_virtual_brief(planned, plan, tenant_id)
    own_blocks = iter(brief.media.segments)
    points: list[tuple[float, float]] = [(0.0, 0.0)]
    kept: list[SourceSegment] = []
    is_own: list[bool] = []
    left: list[ClipAvatarSlot] = []
    for segment, (_, avatar) in zip(
        line.media.segments, _ordered(planned.media.segments, plan), strict=True
    ):
        if avatar is None:
            gone = next(own_blocks).ai_part_at in gone_entries
        else:
            gone = avatar.slot in removed_avatars
        e, r = points[-1]
        length = segment.output_seconds
        points.append((e + length, r if gone else r + length))
        if gone:
            continue
        if avatar is not None:
            left.append(avatar.model_copy(update={"at": sum(is_own)}))
        kept.append(segment)
        is_own.append(avatar is None)
    moved = _retimed(line, kept, points).brief.media
    return planned.model_copy(
        update={
            "media": planned.media.model_copy(
                update={
                    "segments": tuple(
                        s for s, own in zip(moved.segments, is_own, strict=True) if own
                    ),
                    "clip_avatar_plan": tuple(left),
                    "text_layers": moved.text_layers,
                    "effects": moved.effects,
                }
            )
        }
    )


PartState = Literal["creating", "ready", "failed", "removed"]


@dataclass(frozen=True)
class AiPartsWait:
    """The Clip goes on waiting: a part is still being made (`creating`), or one failed
    and the owner has until `wait_until` to choose what to do (`part_failed`)."""

    reason: str
    wait_until: datetime | None = None
    #: m-25142979: with `part_failed`, the failed parts the owner must choose for (not
    #: removed) — what the failure email of this pass is staged from.
    failed: tuple[AiPartRow, ...] = ()


@dataclass(frozen=True)
class AiPartsReady:
    """Every part made: the brief the Clip is assembled from. `changed=False`: the brief
    as it is (a made Clip whose parts are all at their active version) — nothing to
    write before the assembly."""

    brief: ContentBrief
    parts: int
    moved: int = 0
    dropped: int = 0
    changed: bool = True
    #: m-25112921 (ADR 50 §14): each part's video by its entry, as `resolve` takes them —
    #: so a Clip with avatar blocks too is assembled once: `fit_plan`, then `resolve` on
    #: ITS brief. Empty when nothing was resolved.
    videos: Mapping[int, AiPartVideo] = field(default_factory=dict)
    #: m-25400156: `Resolved.wishes`, written before the brief is.
    wishes: tuple[tuple[UUID, Mapping[str, Any]], ...] = ()


@dataclass(frozen=True)
class AiPartsFailed:
    """The Clip fails and the vistas previas of ALL its parts come back with its own
    creations (Deivid via the coordinator, 2026-11-26: the owner got no video): a part
    never created or made without its video (`ai_part_failed`, at once), or a failed part
    the owner chose nothing for within `CLIP_AI_PART_OWNER_WAIT` (`expired`,
    `ai_part_expired`). `parts`: every part row of the Clip, to give back."""

    parts: tuple[AiPartRow, ...]
    expired: bool = False

    @property
    def reason(self) -> str:
        return AI_PART_EXPIRED if self.expired else AI_PART_FAILED

    @property
    def detail(self) -> str:
        return AI_PART_EXPIRED_TEXT if self.expired else AI_PART_FAILED_TEXT


def part_state(row: AiPartRow | None) -> PartState:
    """A part's state as the Clip reads it: removed by its owner, failed (a missing row
    reads failed: a broken Clip), being made, or made. Pure."""
    if row is not None and row.removed:
        return "removed"
    if row is None or row.status == "failed":
        return "failed"
    if row.status == "drafting":
        return "creating"
    return "ready"


def owner_deadline(failed: Sequence[AiPartRow]) -> datetime | None:
    """When the owner's time runs out: `CLIP_AI_PART_OWNER_WAIT` after the latest failure
    seen among the failed parts; None when none says when it failed. Pure."""
    seen = [row.changed_at for row in failed if row.changed_at is not None]
    return max(seen) + CLIP_AI_PART_OWNER_WAIT if seen else None


def plays_ai_parts(brief: ContentBrief, tenant_id: UUID) -> bool:
    """m-25129407: a MADE top-level Clip (its brief derived by the server, no AI block left)
    that plays a file the server generated — perhaps an older version of one of its AI
    parts, which `ai_parts_gate` swaps for the active one. False with
    `QUALIFY_CLIP_AI_PARTS` off: then no part is ever made again, so nothing is read.
    Pure but for the switch."""
    from qualify_api.creative.clip_avatar import is_generated_file  # noqa: PLC0415
    from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on  # noqa: PLC0415

    media = brief.media
    if (
        brief.kind is not ContentKind.CLIP
        or media.part is not None
        or media.derived_from_brief_id is None
        or ai_part_blocks(media.segments)
    ):
        return False
    if not any(s.kind == "video" and is_generated_file(tenant_id, s.key) for s in media.segments):
        return False
    return clip_ai_parts_on()


def ai_parts_gate(
    *,
    tenant_id: UUID,
    clip_id: UUID,
    brief: ContentBrief,
    store: AiPartsStore,
    now: datetime | None = None,
    made: bool = True,
) -> AiPartsWait | AiPartsReady | AiPartsFailed:
    """What a Clip with AI parts does on this pass. With AI blocks still in its recipe
    (its first «Crear»): fail at once when a part is broken (never created, made without
    its video); when a part failed, wait for the owner's choice until
    `CLIP_AI_PART_OWNER_WAIT` after the latest failure, then fail (`expired`); wait while
    a part is being made; else be assembled from the videos of the parts kept (a removed
    part's block is dropped). A failure is checked BEFORE «creating»: a «Sigue a la
    anterior» after a failed part waits for it, and the owner's clock must run anyway.
    A made Clip (`plays_ai_parts`): `refresh_gate`. m-25142982: a made Clip waiting for a
    part its owner added (`is_added_part_brief`) leaves that part out instead of failing.
    `made` (m-25112921): the Clip already has a done version — without it no brief is an
    added part's. Reads the parts once (and each made part's video); writes nothing."""
    if not has_ai_part_blocks(brief):
        return refresh_gate(tenant_id=tenant_id, clip_id=clip_id, brief=brief, store=store)
    moment = now or datetime.now(UTC)
    found = store.parts_of(tenant_id=tenant_id, clip_id=clip_id)
    planned = planned_parts(brief, entry_slots(brief, found, made=made))
    # m-25142982: a made Clip waiting for a part its owner added never fails for it — the
    # video it had is kept: that part is left out (its block dropped) once the owner's
    # time runs out, or when it is broken; the vistas previas of its other parts were
    # spent on the video the owner already has, so none comes back
    added = is_added_part_brief(brief, made=made)
    rows = {row.slot: row for row in found}
    states = [(p, rows.get(p.slot), part_state(rows.get(p.slot))) for p in planned]
    if any(row is None for _, row, _ in states):
        logger.error("clip %s: an AI part was never created", clip_id)
        if not added:
            return AiPartsFailed(found)
    live = [(p, row, state) for p, row, state in states if state != "removed" and row]
    failed = [row for _, row, state in live if state == "failed" and row is not None]
    if failed:
        deadline = owner_deadline(failed)
        if deadline is not None and moment >= deadline:
            if not added:
                return AiPartsFailed(found, expired=True)
            logger.info("clip %s: the owner's time ran out; assembled without it", clip_id)
            live = [(p, row, state) for p, row, state in live if state != "failed"]
        else:
            return AiPartsWait("part_failed", wait_until=deadline, failed=tuple(failed))
    if any(state == "creating" for _, _, state in live):
        return AiPartsWait("creating")
    videos: dict[int, AiPartVideo] = {}
    for part, row, _ in live:
        assert row is not None
        video = store.part_video(tenant_id=tenant_id, part_id=row.id)
        if video is None:
            # made but without its video (purged, a broken row): never assembled without it
            logger.error("clip %s: AI part %s is made but has no video", clip_id, row.id)
            if added:
                continue
            return AiPartsFailed(found)
        videos[part.entry_at] = video
    resolved = resolve(brief, videos)
    return AiPartsReady(
        resolved.brief,
        parts=len(videos),
        moved=resolved.moved,
        dropped=resolved.dropped,
        videos=videos,
        wishes=resolved.wishes,
    )


def refresh_gate(
    *,
    tenant_id: UUID,
    clip_id: UUID,
    brief: ContentBrief,
    store: AiPartsStore,
) -> AiPartsWait | AiPartsReady:
    """m-25129407: a made Clip assembled again. Each of its AI parts it plays must be at
    its active version: wait while one is being made again («Rehacer esta parte»,
    another mode); swap the file of an older version for the active one (`refresh`);
    otherwise the brief as it is (`changed=False`) — the owner's new texts, joins or
    order reuse every part untouched. A part made again that did not come out keeps its
    previous version (the generation's own rule), so its old file stays. A part without
    a video now is left to the assembly, which refuses a file it cannot read — the Clip
    keeps its previous version. Writes nothing."""
    from qualify_api.creative.clip_avatar import is_generated_file  # noqa: PLC0415

    keys = [
        s.key
        for s in brief.media.segments
        if s.kind == "video" and is_generated_file(tenant_id, s.key)
    ]
    reader = getattr(store, "played", None)
    played = reader(tenant_id=tenant_id, clip_id=clip_id, keys=keys) if keys and reader else {}
    if not played:
        return AiPartsReady(brief, parts=0, changed=False)
    rows = {row.id: row for row in store.parts_of(tenant_id=tenant_id, clip_id=clip_id)}
    if any(rows.get(part_id) and rows[part_id].status == "drafting" for part_id in played.values()):
        return AiPartsWait("creating")
    swaps = _outdated(store, tenant_id, played)
    if not swaps:
        return AiPartsReady(brief, parts=len(set(played.values())), changed=False)
    before = store.file_params(tenant_id=tenant_id, clip_id=clip_id, keys=list(swaps))
    refreshed = refresh(brief, swaps, before)
    return AiPartsReady(
        refreshed.brief,
        parts=len(set(played.values())),
        moved=refreshed.moved,
        dropped=refreshed.dropped,
        wishes=refreshed.wishes,
    )


def _outdated(
    store: AiPartsStore, tenant_id: UUID, played: Mapping[str, UUID]
) -> dict[str, AiPartVideo]:
    """Of the files played (file → part), those of an older version → the active video."""
    swaps: dict[str, AiPartVideo] = {}
    for key, part_id in played.items():
        video = store.part_video(tenant_id=tenant_id, part_id=part_id)
        if video is not None and video.object_key != key:
            swaps[key] = video
    return swaps


def stretch_before(
    *,
    tenant_id: UUID,
    clip_id: UUID,
    brief: ContentBrief,
    previous_id: UUID,
    follower_id: UUID,
    store: AiPartsStore,
    made: bool,
) -> tuple[float, float] | None:
    """m-25399878: `(start_s, end_s)` of the previous part's ACTIVE file as the Clip plays it
    last before the follower's block — what a «Sigue a la anterior» part continues. An AI
    block not assembled yet is `part_stretch`; a stretch of its file is the recipe's, moved by
    `refresh` (as the assembly does) when it still names an older file. None when it cannot be
    told: either part is not on the timeline, or an older file sits beside AI blocks (the
    assembly does not swap those). Reads only."""
    from qualify_api.creative.clip_avatar import is_generated_file  # noqa: PLC0415

    segments = brief.media.segments
    rows = store.parts_of(tenant_id=tenant_id, clip_id=clip_id)
    by_slot = {r.slot: r.id for r in rows}
    slots = entry_slots(brief, rows, made=made)
    keys = [s.key for s in segments if s.kind == "video" and is_generated_file(tenant_id, s.key)]
    played = store.played(tenant_id=tenant_id, clip_id=clip_id, keys=keys) if keys else {}
    owners = [
        played.get(s.key) if s.ai_part_at is None else by_slot.get(slots.get(s.ai_part_at, 0))
        for s in segments
    ]
    if follower_id not in owners:
        return None
    before = [i for i in range(owners.index(follower_id)) if owners[i] == previous_id]
    if not before:
        return None
    at = before[-1]
    entry_at = segments[at].ai_part_at
    if entry_at is not None:
        video = store.part_video(tenant_id=tenant_id, part_id=previous_id)
        if video is None:
            return None
        seconds = float(brief.media.ai_parts[entry_at].seconds)
        stretch = part_stretch(segments[at], video, seconds)
    else:
        swaps = _outdated(store, tenant_id, played)
        if swaps:
            if has_ai_part_blocks(brief):
                return None
            old = store.file_params(tenant_id=tenant_id, clip_id=clip_id, keys=list(swaps))
            segments = refresh(brief, swaps, old).brief.media.segments
        stretch = segments[at]
    return stretch.start_s, stretch.end_s


@dataclass(frozen=True)
class _PreparedTry:
    """A try's chain as «Crear» would make it: each link's `(part, stamped brief, voice
    version, pipeline version)` and its chained fingerprint, root first."""

    items: tuple[tuple[PlannedPart, ContentBrief, int, str], ...]
    fingerprints: tuple[str, ...]

    def stamped(self, k: int) -> ContentBrief:
        return self.items[k][1]


class _LiveTry(NamedTuple):
    """A live try with what a chain says of it: its draft, its brief, its chained fingerprint,
    when it stops being adoptable and its chain's drafts from the root."""

    record: Any
    stored: ContentBrief
    fingerprint: str
    expires_at: datetime
    chain: tuple[UUID, ...]


# -- the service ---------------------------------------------------------------------------


class ClipAiPartsService(ClipAvatarService):
    """Creates a Clip with its AI parts (`create_clip_with_ai_parts`), over the
    `ContentService` that owns drafts and quota — with the Clip service's own lock, insert
    and dispatch-after-commit (`ClipAvatarService`)."""

    def __init__(
        self,
        content: Any,
        *,
        parts_store: AiPartsStore | None = None,
        store: Any = None,
        env: Mapping[str, str] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(content, store=store, env=env)
        self._parts = parts_store or PostgresAiPartsStore()
        self._clock = (
            clock or getattr(content, "_clip_avatar_clock", None) or (lambda: datetime.now(UTC))
        )

    def create_clip_with_ai_parts(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        user_id: UUID,
        brief: ContentBrief,
        request_key: UUID | None = None,
        avatar_blocks: Sequence[ClipAvatarPlacement] = (),
    ) -> ClipWithAiParts:
        """A `local` Clip and its AI parts, born together (module docstring). ADR 50 §14:
        `avatar_blocks` — the Clip's avatars in the same «Crear» (before which of the
        owner's blocks each goes, `ClipAvatarPlacement.at`): the AI parts take the places
        1..M in timeline order, the avatars M+1..M+A; ONE transaction, lock, daily cap,
        month check and `charge_many` (the Clip's price and one vista previa per part and
        per avatar). Both switches must be on. Refused with
        nothing written nor paid: `RecipeRefused` (the switch first, then the contract's
        and the recipe's rules), `ClipAiPartsRefused`, `PartsExtendUnavailable`,
        `PartsSourceInvalid`, `PartsOverBudget`, `LocalDailyCapReached`,
        `NotEnoughCreations`, `BrandNotReady`, `RouteBlockedByPolicy`."""
        from qualify_api.creative.creations import PreviewCharge, summed_price  # noqa: PLC0415
        from qualify_api.creative.local_cap import check_local_daily_cap  # noqa: PLC0415
        from qualify_api.creative.service import DuplicateDraftRequest  # noqa: PLC0415

        # 1. what needs no read: the switch and every rule of the contract, then ours
        placements = tuple(avatar_blocks)
        brief, plan = self._prepare_recipe(
            tenant_id=tenant_id, brand_id=brand_id, brief=brief, placements=placements
        )
        self._refuse_without_queue()
        references = _references_of(brief)
        planned = planned_parts(brief)
        if not planned:
            raise ValueError("a Clip with AI parts has at least one")
        self._refuse_unmakable(brief, planned)
        # 2. reads, nothing written: the same request again, the reel's split cuts, the
        # brand, the recipe as the owner sees it, the queue, today's local cap, the Clip's
        # price — then each part's brief, its files and the dollar cap
        repo = self._content.repository
        if request_key is not None:
            existing = repo.draft_id_for_request(tenant_id=tenant_id, request_key=request_key)
            if existing is not None:
                return self._made_parts(tenant_id, existing)
        prepared_parts = self._prepare_ai_parts(
            tenant_id=tenant_id,
            brand_id=brand_id,
            brief=brief,
            planned=planned,
            references=references,
            recipe_brief=(
                avatar_virtual_brief(virtual_brief(brief, tenant_id), plan, tenant_id)
                if plan
                else virtual_brief(brief, tenant_id)
            ),
            expect_avatar_plan=bool(plan),
        )
        inputs, clip_brief = prepared_parts.inputs, prepared_parts.clip_brief
        prepared = list(prepared_parts.prepared)
        prices = [weight_for(stamped) for _, stamped, _, _ in prepared]
        blocks = self._prepare_blocks(tenant_id, brand_id, clip_brief, placements)
        block_prices = [weight_for(stamped) for stamped, _, _ in blocks]
        seconds = plan_seconds(placements)

        # 3. one transaction under the business's lock
        made_parts: list[UUID] = []

        def write() -> list[UUID]:
            if request_key is not None:
                existing = repo.draft_id_for_request(tenant_id=tenant_id, request_key=request_key)
                if existing is not None:
                    raise DuplicateDraftRequest(existing)
            # the «Crear» is one local build of the day: checked again under the lock
            check_local_daily_cap(repo, tenant_id=tenant_id)
            if placements:
                check_avatar_daily_cap(
                    self._store, tenant_id=tenant_id, asking=len(placements), first_create=True
                )
                self._refuse_without_quota(tenant_id, brand_id, seconds, blocks=len(placements))
            # m-25205601 (D10): the tries this «Crear» takes as its own parts, found and
            # locked (`FOR UPDATE`) under the business's lock — what they cost was paid
            adopting = self._adoptable_tries(tenant_id, brand_id, brief, prepared, prices)
            creations = self._content.creations
            # (D11) what is charged and checked is what is NOT adopted — the dollar cap too:
            # an adopted part makes no new call to the provider
            from qualify_api.creative.parts import PartBefore  # noqa: PLC0415

            # an adopted part is not priced, yet a part after it may continue its file
            adopted_before: dict[int, PartBefore] = {}
            for n, (record, _) in adopting.items():
                part = prepared[n][1].media.part
                if part is not None:
                    adopted_before[part.index + 1] = PartBefore(
                        part, made=record.status != DRAFTING
                    )
            self._refuse_over_budget(
                tenant_id,
                brand_id,
                [stamped for n, (_, stamped, _, _) in enumerate(prepared) if n not in adopting],
                before=lambda: adopted_before,
            )
            charges_needed = [
                *(price for n, price in enumerate(prices) if n not in adopting),
                *block_prices,
                *([inputs.price] if inputs.price is not None else []),
            ]
            if creations is not None:
                # all or nothing, before any row: the Clip and one vista previa per part
                # and per avatar
                short = creations.balance(tenant_id=tenant_id, brand_id=brand_id).shortfall(
                    summed_price(
                        [
                            PreviewCharge(draft_id=UUID(int=n), revision=1, price=price)
                            for n, price in enumerate(charges_needed)
                        ]
                    )
                )
                if short is not None:
                    raise short
            insert = self._bare_insert()
            clip_id = insert(
                tenant_id=tenant_id,
                user_id=user_id,
                brief=clip_brief,
                voice_profile_version=inputs.voice_version,
                pipeline_version=inputs.pipeline_version,
                request_key=request_key,
            )
            self._adopt_tries(tenant_id, user_id, clip_id, adopting, prepared)
            made: list[UUID] = []
            for n, (p, stamped, voice_version, pipeline_version) in enumerate(prepared):
                if n in adopting:
                    made.append(adopting[n][0].id)
                    continue
                made.append(
                    insert(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        brief=stamped,
                        voice_profile_version=voice_version,
                        pipeline_version=pipeline_version,
                        request_key=None,
                        parent_draft_id=clip_id,
                        part_index=p.slot,
                    )
                )
            made_blocks: list[UUID] = []
            for entry, (stamped, voice_version, pipeline_version) in zip(plan, blocks, strict=True):
                made_blocks.append(
                    insert(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        brief=stamped,
                        voice_profile_version=voice_version,
                        pipeline_version=pipeline_version,
                        request_key=None,
                        parent_draft_id=clip_id,
                        part_index=entry.slot,
                    )
                )
            if creations is not None:
                charges = [
                    PreviewCharge(draft_id=part_id, revision=1, price=price)
                    for n, (part_id, price) in enumerate(zip(made, prices, strict=True))
                    if n not in adopting
                ]
                charges.extend(
                    PreviewCharge(draft_id=block_id, revision=1, price=price)
                    for block_id, price in zip(made_blocks, block_prices, strict=True)
                )
                if inputs.price is not None:
                    charges.append(PreviewCharge(draft_id=clip_id, revision=1, price=inputs.price))
                creations.charge_many(tenant_id=tenant_id, brand_id=brand_id, charges=charges)
            made_parts[:] = made
            # the parts and avatars first, then the Clip (it waits for them); a part taken
            # from a try is not sent again: it was dispatched when it was tried
            fresh = [part_id for n, part_id in enumerate(made) if n not in adopting]
            return [*fresh, *made_blocks, clip_id]

        try:
            ids = self._write_and_dispatch(tenant_id, write)
        except DuplicateDraftRequest as duplicate:
            return self._made_parts(tenant_id, duplicate.draft_id)
        clip_id = ids[-1]
        part_ids = tuple(made_parts)
        block_ids = tuple(ids[len(ids) - 1 - len(blocks) : -1])
        logger.info(
            "clip %s: created with %d AI part(s) and %d avatar(s) it waits for",
            clip_id,
            len(part_ids),
            len(block_ids),
        )
        return ClipWithAiParts(clip_id=clip_id, part_ids=part_ids, block_ids=block_ids)

    def try_ai_part(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        user_id: UUID,
        brief: ContentBrief,
        entry_at: int,
        try_key: UUID,
        avatar_blocks: Sequence[ClipAvatarPlacement] = (),
        expected_previews: int | None = None,
    ) -> AiPartTry:
        """m-25205601 «Probar esta parte» (ADR 50 §13): make ONE AI part of a Clip the owner is
        still editing — `brief` as the editor holds it, `entry_at` the part's entry in
        `ai_parts`, `avatar_blocks` as «Crear» takes them — before the Clip exists: one
        loose `CLIP` draft (no parent, no `part_index`, `try_key`), the SAME child «Crear»
        would make (`_prepare_ai_parts`), charged ONE vista previa in the same transaction
        under the business's lock, dispatched after the commit. No daily cap, and it never
        counts in the day's 10 local builds. `try_key` is its idempotency key: the same key
        again returns what it made, without charging or dispatching; so does a LIVE try of
        the same fingerprint (`part_fingerprint`, made under another key).

        «Sigue a la anterior» right after another AI part (D13 a) is tried chained to the try of
        the part before it (D18-D21): the chain is walked back (`walk_chain`) to the first live
        try (reused, never charged) or to its root, and the parts after it are made together —
        at most `AI_PART_TRY_CHAIN_MAX` per touch — in ONE transaction, with ONE `charge_many`,
        each linked to the one before (`media.part.follows_try`). The links behind the touched
        one get a key derived from `try_key` and their fingerprint (`TRY_CHAIN_NAMESPACE`), so
        the same touch again finds them. `expected_previews`: what the screen showed
        (`try_quote`) — another number refuses with `ai_part_try_quote_changed`, nothing written.

        Refused with nothing written or paid: `RecipeRefused` (the switch first),
        `ClipAiPartsRefused` (`ai_part_try_chain_too_long`, `ai_part_try_quote_changed`,
        `extend_needs_block_before`, …), `PartsExtendUnavailable`, `PartsOverBudget`,
        `NotEnoughCreations`, `BrandNotReady`, `RouteBlockedByPolicy`."""
        from qualify_api.creative.creations import PreviewCharge, summed_price  # noqa: PLC0415

        brief, plan, links, references = self._try_links(
            tenant_id=tenant_id,
            brand_id=brand_id,
            brief=brief,
            entry_at=entry_at,
            placements=tuple(avatar_blocks),
        )
        self._refuse_without_queue()
        repo = self._content.repository
        known = repo.draft_for_try(tenant_id=tenant_id, brand_id=brand_id, try_key=try_key)
        if known is not None:
            return self._tried(tenant_id, known)
        prepared = self._try_prepare(
            tenant_id=tenant_id,
            brand_id=brand_id,
            brief=brief,
            plan=plan,
            links=links,
            references=references,
        )
        walk = walk_chain(prepared.fingerprints, self._live_fingerprints(tenant_id, brand_id))
        self._refuse_chain(walk, links)
        self._refuse_try_over_budget(tenant_id, brand_id, prepared, walk)
        checked = walk.made
        outcome: list[AiPartTry] = []

        def write() -> list[UUID]:
            # under the lock: the same key again, or what another touch made meanwhile
            again = repo.draft_for_try(tenant_id=tenant_id, brand_id=brand_id, try_key=try_key)
            if again is not None:
                outcome.append(self._tried(tenant_id, again))
                return []
            live = walk_chain(prepared.fingerprints, self._live_fingerprints(tenant_id, brand_id))
            self._refuse_chain(live, links)
            made = live.made
            if made and expected_previews is not None and expected_previews != len(made):
                raise ClipAiPartsRefused(
                    AI_PART_TRY_QUOTE_CHANGED,
                    quote_changed_text(len(made)),
                    raw=f"quote {expected_previews} became {len(made)}",
                    block=links[-1].at,
                )
            if not made:
                # P5 = A: the same try is alive («Ver la prueba», whatever the screen
                # expected) — nothing is made, nothing is charged
                found = (
                    repo.get_draft(tenant_id=tenant_id, draft_id=live.anchor)
                    if live.anchor is not None
                    else None
                )
                if found is None:
                    raise RuntimeError("a live try was not found under the lock")
                outcome.append(self._tried(tenant_id, found))
                return []
            if made != checked:
                self._refuse_try_over_budget(tenant_id, brand_id, prepared, live)
            creations = self._content.creations
            prices = [weight_for(prepared.stamped(k)) for k in made]
            if creations is not None:
                # all or nothing, before any row: the vistas previa of every link
                short = creations.balance(tenant_id=tenant_id, brand_id=brand_id).shortfall(
                    summed_price(
                        [
                            PreviewCharge(draft_id=UUID(int=n), revision=1, price=price)
                            for n, price in enumerate(prices)
                        ]
                    )
                )
                if short is not None:
                    raise short
            insert = self._bare_insert()
            previous_id = live.anchor
            made_ids: list[UUID] = []
            for k in made:
                _, stamped, voice_version, pipeline_version = prepared.items[k]
                part = stamped.media.part
                if k > 0 and part is not None:
                    # linked to the try before it: the anchor, or the one made a moment ago
                    linked = part.model_copy(update={"follows_try": previous_id})
                    stamped = stamped.model_copy(
                        update={"media": stamped.media.model_copy(update={"part": linked})}
                    )
                last = k == len(links) - 1
                made_ids.append(
                    insert(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        brief=stamped,
                        voice_profile_version=voice_version,
                        pipeline_version=pipeline_version,
                        request_key=None,
                        try_key=(
                            try_key
                            if last
                            else uuid5(TRY_CHAIN_NAMESPACE, f"{try_key}:{prepared.fingerprints[k]}")
                        ),
                    )
                )
                previous_id = made_ids[-1]
            if creations is not None:
                creations.charge_many(
                    tenant_id=tenant_id,
                    brand_id=brand_id,
                    charges=[
                        PreviewCharge(draft_id=draft_id, revision=1, price=price)
                        for draft_id, price in zip(made_ids, prices, strict=True)
                    ],
                )
            record = repo.get_draft(tenant_id=tenant_id, draft_id=made_ids[-1])
            if record is None:
                raise RuntimeError("a try was not found right after it was made")
            outcome.append(replace(self._tried(tenant_id, record), charged_previews=len(made)))
            return made_ids

        self._write_and_dispatch(tenant_id, write)
        made_try = outcome[0]
        logger.info(
            "try %s: AI part %s of a Clip being edited (%d charged)",
            made_try.draft_id,
            entry_at,
            made_try.charged_previews,
        )
        return made_try

    def try_quote(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        brief: ContentBrief,
        entry_at: int,
        avatar_blocks: Sequence[ClipAvatarPlacement] = (),
    ) -> TryQuote:
        """m-25205601 (D21): what a touch of «Probar esta parte» on `entry_at` would do, read
        for free — the same recipe checks and the same chain walk as `try_ai_part`, nothing
        written or charged, no lock. The screen shows `try_button_text(previews)` (and
        `TRY_CHAIN_HINT` with 2), or the refusal's text when the stretch is too long; the
        touch sends `previews` back as `expected_previews`."""
        brief, plan, links, references = self._try_links(
            tenant_id=tenant_id,
            brand_id=brand_id,
            brief=brief,
            entry_at=entry_at,
            placements=tuple(avatar_blocks),
        )
        if not queue_on_or_off():
            return TryQuote(None, refusal=TryChainRefusal(QUEUE_OFF_CODE, QUEUE_OFF_TEXT))
        prepared = self._try_prepare(
            tenant_id=tenant_id,
            brand_id=brand_id,
            brief=brief,
            plan=plan,
            links=links,
            references=references,
        )
        walk = walk_chain(prepared.fingerprints, self._live_fingerprints(tenant_id, brand_id))
        return walk.quote(links)

    def _try_links(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        brief: ContentBrief,
        entry_at: int,
        placements: tuple[ClipAvatarPlacement, ...],
    ) -> tuple[
        ContentBrief,
        tuple[ClipAvatarSlot, ...],
        tuple[PlannedPart, ...],
        dict[int, PartReferences],
    ]:
        """What a try checks before any read: the recipe (`_prepare_recipe`), the part and the
        chain it may need (`chain_links`), the tracks' items, and that every link can be made.
        Nothing read, nothing written."""
        brief, plan = self._prepare_recipe(
            tenant_id=tenant_id, brand_id=brand_id, brief=brief, placements=placements
        )
        planned = next((p for p in planned_parts(brief) if p.entry_at == entry_at), None)
        if planned is None:
            raise ValueError("there is no AI part at that entry")
        links = chain_links(brief, planned)
        references = _references_of(brief)
        self._refuse_unmakable(brief, links)
        return brief, plan, links, references

    def _try_prepare(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        brief: ContentBrief,
        plan: tuple[ClipAvatarSlot, ...],
        links: tuple[PlannedPart, ...],
        references: Mapping[int, PartReferences],
    ) -> _PreparedTry:
        """Every link of the chain as «Crear» would make it (`_prepare_ai_parts`, no daily cap)
        and its fingerprint, each chained to the one before it (D16)."""
        prepared_parts = self._prepare_ai_parts(
            tenant_id=tenant_id,
            brand_id=brand_id,
            brief=brief,
            planned=links,
            references=references,
            recipe_brief=(
                avatar_virtual_brief(virtual_brief(brief, tenant_id), plan, tenant_id)
                if plan
                else virtual_brief(brief, tenant_id)
            ),
            expect_avatar_plan=bool(plan),
            check_daily_cap=False,
        )
        fingerprints: list[str] = []
        for _, stamped, voice_version, pipeline_version in prepared_parts.prepared:
            fingerprints.append(
                part_fingerprint(
                    stamped,
                    voice_version=voice_version,
                    pipeline_version=pipeline_version,
                    price=weight_for(stamped),
                    previous=fingerprints[-1] if fingerprints else None,
                )
            )
        return _PreparedTry(prepared_parts.prepared, tuple(fingerprints))

    @staticmethod
    def _refuse_without_queue() -> None:
        """«Crear» with AI parts or avatars, and «Probar esta parte», charge and then generate;
        with the queue off that would run in a thread of the screen's process, out of the
        worker's hands. Refused before anything is written or charged (a malformed switch
        counts as off)."""
        if not queue_on_or_off():
            raise ClipAiPartsRefused(QUEUE_OFF_CODE, QUEUE_OFF_TEXT, raw="the queue is off")

    @staticmethod
    def _refuse_chain(walk: ChainWalk, links: Sequence[PlannedPart]) -> None:
        """A touch that would make more than `AI_PART_TRY_CHAIN_MAX` tries, refused with the
        part to try first (D18)."""
        if walk.refusal_at is None:
            return
        refusal = walk.quote(links).refusal
        if refusal is None:
            raise RuntimeError("a chain refusal without its text")
        raise ClipAiPartsRefused(
            refusal.code,
            refusal.text,
            raw=f"{len(walk.made)} untried parts, the first is part {refusal.first_untried}",
            block=links[walk.refusal_at].at,
        )

    def tries_of(self, tenant_id: UUID, brand_id: UUID) -> tuple[AiPartTry, ...]:
        """m-25205601 (for ED-08a): the brand's LIVE tries — being made or made, within their
        5 days, files kept, not yet taken by a Clip — newest first, each with its
        fingerprint, when it stops being adoptable and its chain. A «Sigue a la anterior» try
        counts only while the try before it does, and stops being adoptable with the first of
        its chain (D17). A failed, expired or adopted try is not in it. One read through
        `tenant_session` (RLS: this business's only)."""
        return tuple(
            AiPartTry(
                draft_id=live.record.id,
                fingerprint=live.fingerprint,
                status=live.record.status,
                expires_at=live.expires_at,
                chain=live.chain,
            )
            for live in self._live_chain(tenant_id, brand_id)
        )

    def _live_chain(self, tenant_id: UUID, brand_id: UUID) -> list[_LiveTry]:
        """The brand's live tries (newest first) whose chain holds: one that follows another
        try needs it live too (a failed, adopted or expired one before it leaves it out)."""
        since = self._clock() - CLIP_AI_PART_TRY_TTL
        repo = self._content.repository
        live = repo.live_tries(tenant_id=tenant_id, brand_id=brand_id, since=since)
        by_id = {record.id: stored for record, stored in live}
        now = self._clock()
        sound: dict[UUID, bool] = {}

        def holds(draft_id: UUID, depth: int = 0) -> bool:
            # every link of its chain is live too, down to the root
            if draft_id not in sound:
                part = by_id[draft_id].media.part
                before = part.follows_try if part is not None else None
                sound[draft_id] = before is None or (
                    before in by_id and depth < AI_CHILDREN_MAX and holds(before, depth + 1)
                )
            return sound[draft_id]

        found: list[_LiveTry] = []
        for record, stored in live:
            if not holds(record.id):
                continue
            info = self._chain_info(tenant_id, record, stored)
            # the chain stops being adoptable with its first link (D17)
            if info is not None and info[1] > now:
                found.append(_LiveTry(record, stored, *info))
        return found

    def _live_fingerprints(self, tenant_id: UUID, brand_id: UUID) -> dict[str, UUID]:
        """`{fingerprint: draft id}` of the brand's live tries; the newest one of a
        fingerprint."""
        by_fingerprint: dict[str, UUID] = {}
        for live in self._live_chain(tenant_id, brand_id):
            by_fingerprint.setdefault(live.fingerprint, live.record.id)
        return by_fingerprint

    def _chain_info(
        self, tenant_id: UUID, record: Any, stored: ContentBrief, depth: int = 0
    ) -> tuple[str, datetime, tuple[UUID, ...]] | None:
        """A stored try's chained fingerprint (as `part_fingerprint` reads it back from its
        row, with the one of the try its brief follows), when it stops being adoptable (the
        first expiry of its chain, D17) and its chain's drafts from the root. None for a draft
        that is not an AI part, a price not offered now, or a chain that is broken."""
        part = stored.media.part
        if part is None:
            return None
        before: tuple[str, datetime, tuple[UUID, ...]] | None = None
        if part.follows_try is not None:
            repo = self._content.repository
            previous = repo.get_draft(tenant_id=tenant_id, draft_id=part.follows_try)
            previous_brief = (
                repo.get_brief(tenant_id=tenant_id, brief_id=previous.brief_id)
                if previous is not None
                else None
            )
            if previous is None or previous_brief is None or depth >= AI_CHILDREN_MAX:
                return None
            before = self._chain_info(tenant_id, previous, previous_brief, depth + 1)
            if before is None:
                return None
        try:
            fingerprint = part_fingerprint(
                stored,
                voice_version=record.voice_profile_version or 0,
                pipeline_version=record.pipeline_version,
                price=weight_for(stored),
                previous=before[0] if before is not None else None,
            )
        except CreationNotOffered:
            return None
        expires = record.created_at + CLIP_AI_PART_TRY_TTL
        if before is not None:
            expires = min(expires, before[1])
        chain = (*(before[2] if before is not None else ()), record.id)
        return fingerprint, expires, chain

    def _adoptable_tries(
        self,
        tenant_id: UUID,
        brand_id: UUID,
        brief: ContentBrief,
        prepared: Sequence[tuple[PlannedPart, ContentBrief, int, str]],
        prices: Sequence[CreationPrice],
    ) -> dict[int, tuple[Any, ContentBrief]]:
        """m-25205601 (D10, D16): for each part «Crear» is about to make, the live try of the
        same fingerprint it takes instead — `{index in prepared: (the try's draft, its brief)}`.
        Called under the business's lock: the candidates (same brand, `try_key`, no parent,
        `drafting` or `generated`, under 5 days, files kept) are read `FOR UPDATE`, so the
        worker finishing or failing one waits for this transaction. A try goes to ONE part;
        each part takes the newest. A part that follows another AI part takes a try only if
        that try follows the one taken for the part before it, in this same Clip: a chain is
        taken by its longest valid prefix, never from the middle. Nothing written."""
        wanted: dict[int, str] = {}
        after: dict[int, int | None] = {}
        place = {p.at: n for n, (p, _, _, _) in enumerate(prepared)}
        for n, (p, stamped, voice_version, pipeline_version) in enumerate(prepared):
            before: int | None = None
            if follows_ai_part(brief, p):
                before = place.get(p.at - 1)
                if before is None or before not in wanted:
                    continue  # nothing to chain it to: made anew
            wanted[n] = part_fingerprint(
                stamped,
                voice_version=voice_version,
                pipeline_version=pipeline_version,
                price=prices[n],
                previous=wanted[before] if before is not None else None,
            )
            after[n] = before
        if not wanted:
            return {}
        since = self._clock() - CLIP_AI_PART_TRY_TTL
        repo = self._content.repository
        tried = self._live_chain(tenant_id, brand_id)
        taken: set[UUID] = set()
        chosen: dict[int, tuple[Any, ContentBrief]] = {}
        for n, fingerprint in wanted.items():
            before = after[n]
            if before is not None and before not in chosen:
                continue
            for live in tried:
                if live.fingerprint != fingerprint or live.record.id in taken:
                    continue
                part = live.stored.media.part
                if before is not None and (
                    part is None or part.follows_try != chosen[before][0].id
                ):
                    continue
                chosen[n] = (live.record, live.stored)
                taken.add(live.record.id)
                break
        # lock only the chosen ones, and check them again under the lock: one that moved
        # since the read (failed, purged, taken) is made anew — and so is what follows it
        still = repo.lock_tries(
            tenant_id=tenant_id, brand_id=brand_id, ids=sorted(taken), since=since
        )
        kept: dict[int, tuple[Any, ContentBrief]] = {}
        for n, pair in chosen.items():
            before = after[n]
            if pair[0].id in still and (before is None or before in kept):
                kept[n] = pair
        return kept

    def _adopt_tries(
        self,
        tenant_id: UUID,
        user_id: UUID,
        clip_id: UUID,
        adopting: Mapping[int, tuple[Any, ContentBrief]],
        prepared: Sequence[tuple[PlannedPart, ContentBrief, int, str]],
    ) -> None:
        """m-25205601 (D10, D11): the chosen tries become parts of the Clip, in their places,
        ALL in one `UPDATE … FROM (VALUES …) RETURNING` — every one or none: fewer rows back
        than asked (another «Crear» took one) is `ClipAiPartsRefused("ai_part_try_taken")`,
        and the whole transaction rolls back. A try whose place on the timeline changed first
        gets its brief rewritten with the new `media.part.index` (what `replace_brief` does
        for a part's new version), so `check_part_link` holds once it has a parent. Under the
        business's lock, inside the «Crear» transaction."""
        if not adopting:
            return
        repo = self._content.repository
        places: list[tuple[UUID, int]] = []
        for n, (record, stored) in adopting.items():
            slot = prepared[n][0].slot
            part = stored.media.part
            if part is not None and part.index != slot:
                moved = stored.model_copy(
                    update={
                        "media": stored.media.model_copy(
                            update={"part": part.model_copy(update={"index": slot})}
                        )
                    }
                )
                repo.replace_brief(
                    tenant_id=tenant_id, draft_id=record.id, user_id=user_id, brief=moved
                )
            places.append((record.id, slot))
        taken = repo.adopt_tries(tenant_id=tenant_id, clip_id=clip_id, places=places)
        if taken != {draft_id for draft_id, _ in places}:
            raise ClipAiPartsRefused(
                AI_PART_TRY_TAKEN, AI_PART_TRY_TAKEN_TEXT, raw="a try was taken meanwhile"
            )

    def _tried(self, tenant_id: UUID, record: Any) -> AiPartTry:
        """The try an earlier call with the same key made (or the live one a touch found), as
        `AiPartTry` with its chain; it charged nothing now. Once a Clip took it (it has a
        parent) the key is spent: `ClipAiPartsRefused("ai_part_try_adopted")`, nothing charged
        or sent."""
        if getattr(record, "parent_draft_id", None) is not None:
            raise ClipAiPartsRefused(
                AI_PART_TRY_ADOPTED, AI_PART_TRY_ADOPTED_TEXT, raw=f"try {record.id} adopted"
            )
        stored = self._content.repository.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        info = self._chain_info(tenant_id, record, stored) if stored is not None else None
        return AiPartTry(
            draft_id=record.id,
            fingerprint=info[0] if info is not None else "",
            status=record.status,
            expires_at=info[1] if info is not None else record.created_at + CLIP_AI_PART_TRY_TTL,
            chain=info[2] if info is not None else (record.id,),
        )

    def _prepare_recipe(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        brief: ContentBrief,
        placements: Sequence[ClipAvatarPlacement],
    ) -> tuple[ContentBrief, tuple[ClipAvatarSlot, ...]]:
        """What a first «Crear» (and a «Probar esta parte», m-25205601) checks of the recipe
        before any read: the Clip's own rules, the avatars' (`_check_placements`), the
        contract (`validate_brief_recipe`) and «Sigue a la anterior» after an avatar. Returns
        the brief carrying the avatar plan, and the plan. Nothing read, nothing written."""
        from qualify_api.creative.video_pipeline.recipe import (  # noqa: PLC0415
            RecipeRefused,
            validate_brief_recipe,
        )

        if brief.brand_id != brand_id:
            raise ValueError("brief.brand_id does not match brand_id")
        media = brief.media
        if media.clip_avatar_plan or media.clip_avatar_block:
            raise ValueError("a Clip's avatar plan is the server's to write")
        if media.part is not None and media.part.follows_try is not None:
            # m-25205601 (D13): the link between two tries is the server's to write
            raise ValueError("the try a part follows is the server's to write")
        if placements:
            # the avatar kind's own switch (QUALIFY_CLIP_AI_PARTS is `validate_brief_recipe`'s)
            self._check_placements(placements)
        if media.character_scenes:
            # review of m-25129406: this service makes no scene child, so such a Clip
            # would pay its previews and wait for scenes that never come — until PR 4
            # joins both paths (§12.4 + §13.4), not both in one video
            raise ClipAiPartsRefused(
                WITH_SCENES_CODE,
                WITH_SCENES_TEXT,
                raw=f"{len(media.character_scenes)} character scene(s)",
            )
        if any(p.at > len(media.segments) for p in placements):
            raise ValueError("an avatar goes before one of the blocks, or at the end")
        if len(media.segments) + len(placements) > SEGMENTS_MAX:
            raise ClipAvatarRefused(
                "too_many_segments",
                TOO_MANY_SEGMENTS_TEXT,
                raw=f"{len(media.segments)} blocks + {len(placements)} avatars",
            )
        # the AI parts take 1..M; the avatars M+1..M+A (ADR 50 §14.2)
        first_slot = len(ai_part_slots(media.segments)) + 1
        if first_slot - 1 + len(placements) > AI_CHILDREN_MAX:
            raise RecipeRefused(
                (RecipeProblem(code="too_many_ai_children", part=None, field="ai_parts"),)
            )
        plan = tuple(
            ClipAvatarSlot(
                slot=first_slot + n,
                at=placement.at,
                seconds_estimate=max(1, script_seconds(placement.block.script)),
            )
            for n, placement in enumerate(placements)
        )
        if plan:
            brief = brief.model_copy(
                update={"media": media.model_copy(update={"clip_avatar_plan": plan})}
            )
            media = brief.media
        problems = validate_brief_recipe(brief, tenant_id=tenant_id)
        if problems:
            raise RecipeRefused(problems)
        if plan:
            timeline = _ordered(media.segments, plan)
            # «Sigue a la anterior» right after an avatar: no AI part comes before it (the
            # contract reads an avatar as the owner's own media) — refused with the code
            # and text `add_part` gives it on a made Clip, before anything is charged
            from qualify_api.creative.clip_ai_part_actions import (  # noqa: PLC0415
                EXTEND_NEEDS_PART_TEXT,
            )

            for n, (segment, _entry) in enumerate(timeline):
                at_entry = segment.ai_part_at if segment is not None else None
                if (
                    n > 0
                    and timeline[n - 1][1] is not None
                    and at_entry is not None
                    and at_entry < len(media.ai_parts)
                    and media.ai_parts[at_entry].mode == "extend"
                ):
                    raise ClipAiPartsRefused(
                        "extend_needs_block_before",
                        EXTEND_NEEDS_PART_TEXT,
                        raw=f"extend part {at_entry} right after an avatar",
                    )
            # «Textos sí, efectos no» over an avatar, on the timeline the owner sees
            refuse_joined_avatar_effects(
                media.effects,
                avatar_virtual_brief(brief, plan, tenant_id).media.segments,
                [i for i, (_, entry) in enumerate(timeline) if entry is not None],
            )
        return brief, plan

    def _refuse_unmakable(self, brief: ContentBrief, planned: Sequence[PlannedPart]) -> None:
        """A Clip's AI parts that cannot be made as asked: not vertical, «Sigue a la anterior"
        unavailable, or a part with nothing to make it from. Shared by «Crear» and «Probar
        esta parte». Nothing read, nothing written."""
        from qualify_api.creative.part_extend import extend_available  # noqa: PLC0415
        from qualify_api.creative.parts import PartsExtendUnavailable  # noqa: PLC0415

        if brief.format is not ContentFormat.REELS_9_16:
            # a part is always 9:16 (`parts._child_brief`): so is the Clip it goes into
            raise ClipAiPartsRefused(
                "ai_part_outside_clip",
                NOT_VERTICAL_TEXT,
                raw=f"clip format {brief.format.value}",
            )
        if any(p.entry.mode == "extend" for p in planned) and not extend_available():
            raise PartsExtendUnavailable()
        for p in planned:
            if not p.entry.description.strip() and p.entry.analysis_id is None:
                raise ClipAiPartsRefused(NEEDS_DESCRIPTION_CODE, NEEDS_DESCRIPTION_TEXT, block=p.at)
            if "describe_it" in p.entry.notices and not p.entry.description.strip():
                raise ClipAiPartsRefused(NEEDS_DESCRIPTION_CODE, NEEDS_DESCRIPTION_TEXT, block=p.at)

    def _prepare_ai_parts(
        self,
        *,
        tenant_id: UUID,
        brand_id: UUID,
        brief: ContentBrief,
        planned: Sequence[PlannedPart],
        references: Mapping[int, PartReferences],
        recipe_brief: ContentBrief,
        expect_avatar_plan: bool = False,
        check_daily_cap: bool = True,
    ) -> PreparedAiParts:
        """Each of `planned`'s own brief, as the Clip would create it — the reel's split cuts,
        the Clip's stamp (`new_draft_inputs`, `check_daily_cap`), then each part's brief
        (`child_brief`) stamped (`prepare_new_generation`) with the place it has on the
        timeline. The one place a part's brief is made: «Crear», and «Probar esta parte»
        (m-25205601, whose fingerprint must equal the one «Crear» would compute). Refused with
        nothing written."""
        from qualify_api.creative.parts import check_split_parts_for_tenant  # noqa: PLC0415

        check_split_parts_for_tenant(tenant_id=tenant_id, parts=[p.entry for p in planned])
        inputs = self._content.new_draft_inputs(
            tenant_id=tenant_id,
            brand_id=brand_id,
            brief=brief,
            recipe_brief=recipe_brief,
            check_daily_cap=check_daily_cap,
        )
        clip_brief = inputs.brief
        if not has_ai_part_blocks(clip_brief):  # the producer's stamp never drops them
            raise RuntimeError("a Clip's AI parts were lost while being prepared")
        if expect_avatar_plan and not clip_brief.media.clip_avatar_plan:
            raise RuntimeError("a Clip's avatar plan was lost while being prepared")
        prepared: list[tuple[PlannedPart, ContentBrief, int, str]] = []
        for p in planned:
            # a part missing from `references` (v0, or no span) is worked out by
            # `child_brief` itself: on v1 the same `references_for_parts`, no item
            child = child_brief(clip_brief, p, references.get(p.entry_at))
            stamped, voice_version, pipeline_version = self._content.prepare_new_generation(
                tenant_id=tenant_id, brand_id=brand_id, brief=child
            )
            if stamped.media.part is None or stamped.media.part.index != p.slot:
                raise RuntimeError("an AI part's place was lost while being prepared")
            prepared.append((p, stamped, voice_version, pipeline_version))
        return PreparedAiParts(inputs, clip_brief, tuple(prepared))

    def _refuse_try_over_budget(
        self, tenant_id: UUID, brand_id: UUID, prepared: _PreparedTry, walk: ChainWalk
    ) -> None:
        """The dollar cap of the links a touch makes; the first may continue the live try
        that anchors them, which is not priced."""
        from qualify_api.creative.parts import PartBefore  # noqa: PLC0415

        def anchored() -> dict[int, PartBefore]:
            if not walk.made or walk.made[0] == 0:
                return {}
            part = prepared.stamped(walk.made[0] - 1).media.part
            if part is None:
                return {}
            # `get_draft` locks the row: only asked when the cap needs the estimate
            anchor = (
                self._content.repository.get_draft(tenant_id=tenant_id, draft_id=walk.anchor)
                if walk.anchor is not None
                else None
            )
            made = anchor is None or anchor.status != DRAFTING
            return {part.index + 1: PartBefore(part, made=made)}

        self._refuse_over_budget(
            tenant_id, brand_id, [prepared.stamped(k) for k in walk.made], before=anchored
        )

    def _refuse_over_budget(
        self,
        tenant_id: UUID,
        brand_id: UUID,
        briefs: Sequence[ContentBrief],
        *,
        before: Callable[[], Mapping[int, PartBefore]] | None = None,
    ) -> None:
        """The dollar cap: what these parts would cost against what the brand has left.
        `PartsOverBudget` before anything is written or paid. `before`: read only under a
        hard stop (`PartsService.estimated_usd`)."""
        from qualify_api.creative.parts import PartsOverBudget, PartsService  # noqa: PLC0415

        budget = self._content.repository.budget_state(tenant_id=tenant_id, brand_id=brand_id)
        if budget is not None and budget.hard_stop:
            estimate = PartsService(self._content).estimated_usd(
                list(briefs), before=before() if before is not None else None
            )
            if estimate > budget.remaining_usd:
                raise PartsOverBudget(estimated_usd=estimate, remaining_usd=budget.remaining_usd)

    def _made_parts(self, tenant_id: UUID, clip_id: UUID) -> ClipWithAiParts:
        """What an earlier «Crear» with the same key made: the Clip and its parts."""
        rows = self._parts.parts_of(tenant_id=tenant_id, clip_id=clip_id)
        blocks_of = getattr(self._store, "blocks_of", None)
        blocks = blocks_of(tenant_id=tenant_id, clip_id=clip_id) if blocks_of else ()
        return ClipWithAiParts(
            clip_id=clip_id,
            part_ids=tuple(row.id for row in rows),
            block_ids=tuple(row.id for row in blocks),
        )


def refuse_ai_parts_approval(store: AiPartsStore, *, tenant_id: UUID, clip_id: UUID) -> None:
    """The PR 3 guard: refuses (`ClipAiPartsRefused`, `ai_parts_approve_unavailable`) to
    approve a Clip with AI parts. Not called from production any more: `ContentService.approve`
    now charges and approves them all or nothing (#871). Kept, with its test, as the guard."""
    if store.parts_of(tenant_id=tenant_id, clip_id=clip_id):
        raise ClipAiPartsRefused(APPROVE_UNAVAILABLE_CODE, APPROVE_UNAVAILABLE_TEXT)


__all__ = [
    "AI_PART_TRY_ADOPTED",
    "AI_PART_TRY_ADOPTED_TEXT",
    "AI_PART_TRY_TAKEN",
    "AI_PART_TRY_TAKEN_TEXT",
    "AI_PART_TRY_CHAIN_MAX",
    "AI_PART_TRY_CHAIN_TOO_LONG",
    "AI_PART_TRY_QUOTE_CHANGED",
    "QUEUE_OFF_CODE",
    "TRY_CHAIN_HINT",
    "TRY_CHAIN_NAMESPACE",
    "ChainWalk",
    "TryChainRefusal",
    "TryQuote",
    "chain_links",
    "chain_too_long_text",
    "follows_ai_part",
    "quote_changed_text",
    "try_button_text",
    "walk_chain",
    "CLIP_AI_PART_TRY_TTL",
    "AiPartTry",
    "AI_PART_EXPIRED",
    "AI_PART_EXPIRED_TEXT",
    "AI_PART_FAILED",
    "AI_PART_FAILED_TEXT",
    "CLIP_AI_PART_OWNER_WAIT",
    "owner_deadline",
    "part_state",
    "plays_ai_parts",
    "refresh",
    "refresh_gate",
    "APPROVE_UNAVAILABLE_CODE",
    "APPROVE_UNAVAILABLE_TEXT",
    "CLIP_AI_PARTS_VERSION",
    "NEEDS_DESCRIPTION_CODE",
    "NEEDS_DESCRIPTION_TEXT",
    "NOT_VERTICAL_TEXT",
    "WITH_SCENES_CODE",
    "WITH_SCENES_TEXT",
    "AiPartRow",
    "AiPartVideo",
    "AiPartsFailed",
    "AiPartsReady",
    "AiPartsStore",
    "AiPartsWait",
    "ClipAiPartsRefused",
    "ClipAiPartsService",
    "ClipWithAiParts",
    "PlannedPart",
    "PostgresAiPartsStore",
    "Resolved",
    "ai_parts_gate",
    "child_brief",
    "entry_slots",
    "entry_in_mode",
    "has_ai_part_blocks",
    "is_added_part_brief",
    "part_fingerprint",
    "part_stretch",
    "part_references",
    "planned_parts",
    "refuse_ai_parts_approval",
    "resolve",
    "virtual_brief",
    "without_tracks",
]
