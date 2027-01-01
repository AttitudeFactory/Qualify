"""m-25129407 (ADR 50 §13.3, PR 3 «después de crear»): what the owner does with the «parte
con IA» blocks of a Clip — always on his explicit tap, never by itself.

**While the Clip waits for its parts** (`drafting`, its first «Crear»), a part that
failed keeps it waiting for the owner's choice for 72 h (`clip_ai_parts.ai_parts_gate`):

- `retry_part` «Intentar de nuevo» (same part, same form) and, with `PartChanges`,
  «Cambiar» (its description or photos first) — the rules of a video by parts
  (`part_actions._refusal`: a «Nueva» part refused for its photos is never asked again
  with the same photos);
- `make_part_new` «Hacerla nueva»: an «Igual al original» part made «Nueva»;
- `change_part_mode`: another mode (`reference` / `edit` / `extend`);
- `remove_part` «Quitar»: the part is MARKED removed (`part_removed_at`, never deleted:
  its charges, jobs and versions stay) and the Clip goes on without its block. A
  «Sigue a la anterior» right after it becomes «Nueva» (it would continue nothing).

**After the Clip is made** (`generated` / `rejected`):

- `redo_part` «Rehacer esta parte» (its description or photos; none = another attempt as
  it is) and `change_part_mode`: ONE new version of the part AND a new version of the
  Clip that waits for it and plays its new file (`clip_ai_parts.refresh_gate`). A
  version of the part that does not come out keeps the one it had (the generation's
  rule), so the Clip comes out as before — never without its part.
- `trim_part` (m-25205615, D9) «Recortar parte»: the handles of a part slide and shorten
  the stretch it plays, in steps of ½ s inside what was made (`made_seconds`). Free: no
  charge, no new version of the part — its file's `params.part` keeps the interval and the
  Clip is assembled again with its parts reused (as `rearrange` does), texts and effects
  moved to the new length. Allowed on a `generated` or `rejected` Clip; an approved one
  is `clip_busy`. The same trim twice changes nothing.
- `rearrange`: the Clip's blocks, texts, effects and joins changed — their order, a
  cut, a block taken out — assembled again, every AI part reused as it is (no part is
  asked for again: their files are the stretches the recipe already plays). A NEW AI
  block is refused there (`ai_part_added`): it comes through `add_part`. m-25389196: also
  a Clip with no AI part (only a `local` recipe, so nothing is ever paid), saved over the
  version the owner read (`expected_revision`).
- `add_part` (m-25142982) «Agregar → Parte con IA»: ONE new AI part at the owner's
  position, 1 vista previa, and a new version of the Clip that waits for it (its recipe:
  the stretches it played, plus the new block — `with_block_added`, a brief the server
  derives, so `clip_ai_parts.entry_slots` gives the block the new child's place, the one
  after every child). The other parts are reused; refused on an approved Clip and while
  anything of it is made. Should the new part fail, the Clip waits for the owner's choice
  as on its first «Crear» (retry, change, remove) — but never fails for it: once the
  owner's time runs out it is assembled without it, the video he had.

**Money and limits, all before any write** (the acceptance criteria of m-25129407): the
switch `QUALIFY_CLIP_AI_PARTS`, the part's rules, «Sigue a la anterior»'s switch, the
dollar cap of the business (`PartsOverBudget`), today's local cap where the owner's tap
assembles the Clip again (§13.5: «Rehacer esta parte», another mode on a made Clip and
`rearrange` count once; a retry while the Clip still waits for its FIRST assembly does
not — «Crear» counted that one), and the month (`NotEnoughCreations`): ONE vista previa
per part made again (what creating it charged, `weight_for`), all or nothing with the
Clip's own row (`charge_many`, the first write). Everything runs in ONE transaction
under the business's lock, after the Clip's fence (its calendar events, then its row: a
publication, a scheduled or purged Clip refuse — `parts.lock_parent_for_part_change`)
and the part's row lock, both read again: anything that moved meanwhile refuses with
nothing written. Dispatched after the commit (the part first, then the Clip). A double
tap makes one attempt: a part already being made again is the answer.

**Refunds.** A part made again that fails gives its vista previa back with the
generation's own refund at its revision; a Clip whose owner's time runs out gives back
the vistas previas of every part at its current revision (idempotent: a row given back
already is skipped). Nothing here refunds by itself.

No migration: the children are the `CLIP` drafts of migration 0119 under a `CLIP`
parent; removal is `part_removed_at` (m-24985192). Tenant isolation: every read and write
through the repository and `tenant_session` (RLS).
"""

from __future__ import annotations

import logging
import math
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, NamedTuple
from uuid import UUID

from qualify_creative.creations import weight_for
from qualify_creative.enums import ContentKind
from qualify_creative.schemas import (
    CLIP_MODE_OF_PART,
    LOCAL_TOTAL_MAX_S,
    SEGMENTS_MAX,
    ClipLogo,
    ClipReference,
    ContentBrief,
    EffectUse,
    SourceSegment,
    TrimBefore,
    VideoPartPlan,
    VideoTextLayer,
)

from qualify_api.creative.clip_ai_parts import (
    AiPartRow,
    AiPartVideo,
    ClipAiPartsRefused,
    ClipAiPartsService,
    PartState,
    dependent_follower,
    entry_in_mode,
    entry_slots,
    has_ai_part_blocks,
    owner_deadline,
    part_state,
    remaining_brief,
    removal_blocked,
    virtual_brief,
    without_tracks,
)
from qualify_api.creative.clip_avatar import (
    _JOIN_EDGE_S,
    ClipAvatarRefused,
    ClipRow,
    LineBlock,
    _laid_windows,
    block_stretches,
    is_generated_file,
    refuse_joined_avatar_effects,
    refuse_planned_avatar_effects,
    stretch_problem,
    with_owner_rebuild,
)
from qualify_api.creative.fsm import (
    APPROVED,
    DRAFTING,
    FAILED,
    GENERATED,
    PUBLISHED,
    REJECTED,
    STAGED,
    DraftTrigger,
    apply_transition,
)
from qualify_api.creative.part_actions import PART_NEXT_BEING_MADE_TEXT, _refusal
from qualify_api.creative.part_progress import PartAction
from qualify_api.creative.part_waiting import refreeze_step, take_run
from qualify_api.creative.parts import (
    PART_SCHEDULED_TEXT,
    PURGED_PARENT_TEXT,
    PartChangeRefused,
    PartChanges,
    part_brief_with,
)
from qualify_api.creative.service import DraftRecord, UnknownDraft

logger = logging.getLogger(__name__)

# -- what the owner reads (Spanish, `qualify-copy-es`; «bloque» is allowed on screen) --------

#: The switch went off after the Clip was created: nothing is made again.
SWITCHED_OFF_TEXT = "Las partes con IA no están disponibles por ahora. Tu video queda como está."
#: The Clip no longer waits for its parts (assembled, failed, or another tab chose).
CLIP_NOT_WAITING_TEXT = (
    "Ya no hace falta elegir nada para esta parte. Abre tu video de nuevo para ver cómo va."
)
#: The Clip is being assembled (or waits for a part made again): nothing changes meanwhile.
CLIP_BUSY_TEXT = "Tu video se está armando. Cuando termine, podrás cambiarlo."
#: The Clip failed: it is created again from scratch.
CLIP_FAILED_TEXT = "Este video no se pudo armar. Créalo de nuevo cuando quieras."
#: Something moved between the owner's screen and his tap (another tab, the server).
CLIP_MOVED_TEXT = "Tu video cambió mientras tanto. Vuelve a abrirlo y elige otra vez."
#: The part did not fail: there is nothing to try again.
PART_NOT_FAILED_TEXT = "Esta parte ya salió bien. No hace falta intentarla de nuevo."
#: The part is not made yet (after the Clip was made: being made again).
PART_NOT_READY_TEXT = "Esta parte todavía se está creando. Cuando termine, podrás rehacerla."
#: «Quitar» on a part being made.
PART_BEING_MADE_TEXT = "Esta parte se está creando. Cuando termine, podrás quitarla."
#: The part's block is no longer in the video (removed, or taken out of the recipe).
PART_NOT_IN_VIDEO_TEXT = "Esta parte ya no está en tu video."
#: «Quitar» would leave the video empty or too short.
LAST_BLOCK_TEXT = (
    "Si quitas esta parte, tu video se queda sin nada que mostrar. Intenta de nuevo o cámbiala."
)
#: Another mode that is the part's own.
MODE_UNCHANGED_TEXT = "Esta parte ya está así. Elige otra opción."
#: «Igual al original» on a part that does not come from a moment of the inspiration video.
EDIT_UNAVAILABLE_TEXT = (
    "«Igual al original» solo funciona en partes que salen de un momento del video de "
    "inspiración. Elige «Nueva»."
)
#: «Sigue a la anterior» without a part with AI right before it.
EXTEND_NEEDS_PART_TEXT = (
    "«Sigue a la anterior» necesita una parte con IA justo antes. Elige «Nueva»."
)
#: «Sigue a la anterior» on a part that does not come from the same moment as the one before.
EXTEND_NOT_SAME_MOMENT_TEXT = (
    "«Sigue a la anterior» solo funciona si esta parte y la anterior salen del mismo momento "
    "del video de inspiración. Elige «Nueva»."
)
#: A photo that is not this business's.
PHOTO_NOT_OWNED_TEXT = (
    "No pudimos usar una de esas fotos. Elige otra de tus fotos o súbela de nuevo."
)
#: A new AI block sent with «rearrange» (the order, cuts and joins of a made Clip):
#: m-25142982 — a new part comes one at a time through «Agregar → Parte con IA».
AI_PART_ADDED_TEXT = (
    "No guardamos el cambio. Para sumar una parte con IA, toca «Agregar» y elige "
    "«Parte con IA». Después ordena tu video."
)
#: m-25142982: a part added to an approved Clip (its finals are made, or being made).
CLIP_APPROVED_TEXT = (
    "Este video ya está aprobado, así que no puedes agregarle partes. "
    "Crea un video nuevo para usar otra parte con IA."
)
#: m-25142982: 6 AI parts kept in the Clip already (a removed one keeps its place, so
#: removing one is no way out: never «Quita una»).
ADD_MAX_PARTS_TEXT = (
    "Tu video ya tiene 6 partes con IA, el máximo. Crea un video nuevo para agregar más."
)
#: m-25142982: every child place of the Clip is taken (6, removed parts included).
NO_PLACE_LEFT_TEXT = (
    "Ya usaste las 6 partes con IA de este video, contando las que quitaste o no salieron. "
    "Crea un video nuevo para agregar más."
)
#: m-25142982 (m-25142725): a new part with files of its own in a video whose parts take
#: their photos, videos and audios from the reference tracks (their names on screen,
#: Deivid: «Fotos de referencia», «Videos de referencia», «Audios de referencia»).
ADD_ON_TRACKS_TEXT = (
    "En este video, las partes con IA usan las «Fotos de referencia» y los «Videos de "
    "referencia». Quita los archivos de esta parte y agrégala de nuevo: tomará los de ahí."
)
#: m-25142982: a new part with nothing to make it from.
ADD_NEEDS_DESCRIPTION_TEXT = "Cuéntanos qué se ve en esta parte con IA antes de agregarla."
#: m-25142982: the Clip has its 8 blocks already.
ADD_TOO_MANY_BLOCKS_TEXT = (
    "Tu video ya tiene 8 fotos, videos o partes con IA, el máximo. "
    "Crea un video nuevo para agregar más."
)
#: m-25142982: a Clip a part cannot go into (not vertical, not made of your blocks, or
#: with your character or avatar in it).
ADD_UNAVAILABLE_TEXT = (
    "A este video no se le pueden agregar partes con IA. Crea un video nuevo para usarlas."
)
#: A stretch of a generated file that is not one of this Clip's.
STRETCH_NOT_OF_CLIP_TEXT = (
    "Uno de los bloques de tu video ya no está disponible. Vuelve a abrir tu video e "
    "inténtalo de nuevo."
)

#: m-25389196: «Editar video» refusals (approved texts).
SAVE_MOVED_TEXT = (
    "Tu video cambió mientras tanto, así que no guardamos estos cambios. "
    "Abre la versión nueva para editarla."
)
SAVE_FAILED_TEXT = "No pudimos guardar tus cambios. Siguen aquí: vuelve a intentarlo en un momento."
CANNOT_EDIT_TEXT = "Este tipo de video no se puede editar."
FILE_MISSING_TEXT = "Ya no encontramos {name}. Quita ese bloque para guardar tus cambios."
ALL_FILES_MISSING_TEXT = "Ya no encontramos los archivos de este video, así que no se puede editar."

#: m-25454614: the Clip's logo is gone when its owner saves.
LOGO_MISSING_TEXT = "Ya no encontramos tu logo. Elige otro o quítalo para guardar tus cambios."

#: m-25389196: how long saving waits for all the files to be asked for.
FILES_CHECK_SECONDS = 6.0

#: m-25205615: «Recortar parte» refusals.
TRIM_APPROVED_TEXT = (
    "Este video ya está aprobado, así que no puedes recortar sus partes. "
    "Crea un video nuevo si quieres otro corte."
)
TRIM_PART_NOT_READY_TEXT = "Esta parte todavía se está creando. Cuando termine, podrás recortarla."
TRIM_PART_FAILED_TEXT = (
    "Esta parte no salió bien, así que no se puede recortar. "
    "Tócala en «Rehacer esta parte» y, cuando esté lista, recórtala."
)
TRIM_UNKNOWN_LENGTH_TEXT = (
    "No pudimos saber cuánto dura esta parte, así que no se puede recortar. "
    "Si la rehaces con «Rehacer esta parte» (usa 1 vista previa), luego podrás recortarla."
)
TRIM_REPEATED_TEXT = (
    "No pudimos guardar el recorte. Tu video quedó como estaba. "
    "Actualiza la página y vuelve a intentarlo."
)
TRIM_SPLIT_TEXT = (
    "Esta parte está repartida en varios tramos de tu video, así que no se puede recortar. "
    "Quita los tramos que sobran y vuelve a intentarlo."
)
TRIM_STEP_TEXT = "Mueve los bordes de la parte de medio segundo en medio segundo."
TRIM_TOO_SHORT_TEXT = "La parte tiene que durar al menos 1 segundo."
TRIM_TOO_LONG_TEXT = (
    "Con ese corte tu video pasaría de 60 segundos. "
    "Acorta esta parte o quita otra parte, una foto o un video."
)


def _trim_range_text(usable: float) -> str:
    shown = f"{usable:g}".replace(".", ",")
    unit = "segundo" if usable == 1 else "segundos"
    return f"Esta parte dura {shown} {unit}. El corte tiene que quedar dentro de ese tiempo."


#: m-25129407 (Deivid, 2026-11-27): the notice on a «Sigue a la anterior» part that
#: continues an older version of the part before it.
FOLLOWS_OLD_VERSION = "follows_old_version"
FOLLOWS_OLD_VERSION_TEXT = (
    "Esta parte sigue a una versión anterior. Rehazla para que continúe la nueva."
)

#: The contract's «Sigue a la anterior» codes, replaced on an added part by `extend_problem`
#: (the block before it is a stretch of a part's file, which the contract reads as the
#: owner's own video).
_EXTEND_CODES = frozenset(
    {
        "extend_after_own_media",
        "extend_needs_block_before",
        "extend_not_same_moment",
        "extend_own_video_speed",
        "extend_own_video_short",
    }
)

#: The modes a part can be asked in (a `local` part is the owner's own blocks, §13.2).
PART_MODES = ("reference", "edit", "extend")
#: m-25205615: the handles move in steps of half a second; a stretch lasts 1 s at least (the
#: shortest part there is, `VideoPartPlan.seconds`).
TRIM_STEP_S = 0.5
TRIM_MIN_S = 1.0
#: A made Clip: what the owner sees and may change.
_MADE = frozenset({GENERATED, REJECTED})

#: Where the Clip is: waiting for its first parts, made, or busy (being assembled, or
#: waiting for a part made again — nothing changes meanwhile).
Phase = Literal["waiting", "made", "busy"]


# -- what the screen reads ----------------------------------------------------------------


class ClipFilesMissing(ClipAiPartsRefused):
    """m-25389196: files of the recipe to save are gone (`files_missing`). `blocks`: their
    places on the new timeline, from 0, for the screen to name each one."""

    def __init__(self, blocks: tuple[int, ...], owner_message: str) -> None:
        super().__init__("files_missing", owner_message, raw=f"blocks {list(blocks)}")
        self.blocks = blocks


@dataclass(frozen=True)
class LogoEdit:
    """m-25454614: what «Editar video» does with the Clip's logo (`rearrange`). `placement`
    None takes it off the video (and forgets its file; on a Clip without `clip_logo` it
    changes nothing); else it goes there, with `key` another variant of the Brand Kit's logo
    (None: the file it has). The service only requires `key` to be a file of the brand's
    folder: offering only the Brand Kit's logos is the screen's job."""

    placement: ClipLogo | None
    key: str | None = None


@dataclass(frozen=True)
class AiPartView:
    """One AI part of a Clip as the screen shows it: its place (`slot`), mode, state
    (`creating` / `ready` / `failed` / `removed`), its failure words and what the owner may
    ask for — `retry`, `change`, `make_new`, `change_mode`, `remove` on a failed part of
    a waiting Clip; `redo`, `change_mode` on a made part of a made Clip."""

    part_id: UUID
    slot: int
    mode: str
    state: str
    owner_text: str | None = None
    actions: tuple[str, ...] = ()
    #: m-25129407 (Deivid, 2026-11-27): a «Sigue a la anterior» part that continues an
    #: OLDER version of the part before it (that one was redone since). Never redone by
    #: itself: the owner chooses (`notice` = `FOLLOWS_OLD_VERSION`, `notice_text` his
    #: words). Derived each time, so redoing it or giving it another mode clears it.
    follows_old_version: bool = False
    notice: str | None = None
    notice_text: str | None = None


@dataclass(frozen=True)
class ClipAiPartsView:
    """A Clip's AI parts as the screen reads them, derived from the rows each time.
    `wait_until`: with a failed part of a waiting Clip, when it stops waiting for the
    owner and fails; `needs_attention`: the owner has a choice to make."""

    clip_id: UUID
    clip_status: str
    waiting: bool
    parts: tuple[AiPartView, ...]
    wait_until: datetime | None = None
    needs_attention: bool = False
    #: m-25142982: «Agregar → Parte con IA» is offered (`ClipAiPartActions.can_add_part`).
    can_add_part: bool = False


@dataclass(frozen=True)
class AddPartOffer:
    """«Agregar → Parte con IA» on a Clip that offers it (`add_part_offer`).
    `clip_revision`: the Clip's version this was read from — `add_part`'s
    `expected_revision`, so a part never lands on another timeline. `reason`: why it is off
    now ("" = on), `add_part`'s own words. `on_tracks`: the new part takes its photos and
    videos from the Clip's reference tracks, so it takes none of its own."""

    clip_revision: int
    reason: str = ""
    on_tracks: bool = False


#: A failed part's words when its row has none of its own.
PART_FAILED_TEXT = (
    "Esta parte no salió. Puedes intentarla de nuevo, cambiarla o quitarla. "
    "Tu video te espera 3 días."
)


@dataclass(frozen=True)
class _Seen:
    """What an action read before it writes: the Clip, its brief, the part and its rows."""

    clip: DraftRecord
    brief: ContentBrief
    phase: Phase
    row: AiPartRow
    rows: tuple[AiPartRow, ...]
    child: DraftRecord
    child_brief: ContentBrief

    @property
    def made(self) -> bool:
        """The Clip has a done version (m-25354788: a mixed Clip not made yet has none)."""
        return self.clip.active_version_id is not None


def mode_change_problem(
    part: VideoPartPlan, mode: str, *, previous: VideoPartPlan | None
) -> tuple[str, str] | None:
    """Why `part` cannot be asked in `mode` — `(code, owner text)` — or None. `previous`:
    the kept AI part right before it (its place minus one among the kept), None without
    one. Pure.

    - the same mode: nothing to change;
    - «Igual al original» (`edit`) only for a part the plan made from the inspiration
      video's moment as it is (`original_mode == "edit"`): another part has no window of
      the reel to copy;
    - «Sigue a la anterior» (`extend`) only with a kept AI part right before it — the
      producer continues that part's vendor file (`part_extend.pick_previous`) — and
      split from the same take as it: the contract's rule of the timeline
      (`video_pipeline.ai_parts`, `extend_not_same_moment`);
    - «Nueva» (`reference`) always."""
    if mode not in PART_MODES:
        raise ValueError(f"not a mode of a part with AI: {mode!r}")
    if mode == part.mode:
        return "mode_unchanged", MODE_UNCHANGED_TEXT
    if mode == "edit" and (part.original_mode != "edit" or part.analysis_id is None):
        return "edit_needs_reel_window", EDIT_UNAVAILABLE_TEXT
    if mode == "extend":
        return extend_problem(part, previous)
    return None


def extend_problem(part: VideoPartPlan, previous: VideoPartPlan | None) -> tuple[str, str] | None:
    """Why `part` cannot be «Sigue a la anterior» — `(code, owner text)` — or None: it
    needs a kept AI part right before it (`previous`, None without one) split from the
    same take of the inspiration video (the contract's rule, `extend_not_same_moment`).
    Pure."""
    if previous is None:
        return "extend_needs_block_before", EXTEND_NEEDS_PART_TEXT
    same_moment = (
        part.original_mode == "extend"
        and part.analysis_id is not None
        and part.analysis_id == previous.analysis_id
        and bool(part.shot_indexes)
        and bool(previous.shot_indexes)
        and part.shot_indexes[0] == previous.shot_indexes[-1]
    )
    if not same_moment:
        return "extend_not_same_moment", EXTEND_NOT_SAME_MOMENT_TEXT
    return None


def with_block_added(
    brief: ContentBrief,
    entry: VideoPartPlan,
    position: int,
    *,
    origin: UUID,
    transition_in: EffectUse | None = None,
    text_layers: Sequence[VideoTextLayer] | None = None,
    effects: Sequence[EffectUse] | None = None,
) -> ContentBrief:
    """m-25142982: a made Clip's recipe with ONE new «parte con IA» block at `position`
    (from 0; its length the entry's `seconds`, its join `transition_in`, none on the first
    block) and its entry as `ai_parts[0]`. Its texts and effects (None keeps them) are
    moved on the JOINED video, where they are stored: what starts at or after where the
    block after it started goes later by what the video grew (the new block's seconds less
    its join), what ends after the block before it ended ends later. With a transition
    before the place, with `retime_on_joined`'s margin, at a cut too. The way back, when
    the part never comes, is that function's (`LineBlock.added`). A brief the server derives
    (`derived_from_brief_id`, kept or set to the Clip's). Pure."""
    from qualify_creative.schemas import AI_PART_KIND, ai_part_key  # noqa: PLC0415

    from qualify_api.creative.video_pipeline.ai_parts import _join_overlaps_s  # noqa: PLC0415

    media = brief.media
    if not 0 <= position <= len(media.segments):
        raise ValueError(f"no place {position} in a Clip of {len(media.segments)} blocks")
    block = SourceSegment(
        kind=AI_PART_KIND,
        key=ai_part_key(0),
        start_s=0.0,
        end_s=float(entry.seconds),
        transition_in=None if position == 0 else transition_in,
    )
    segments = [*media.segments[:position], block, *media.segments[position:]]
    lengths = [s.output_seconds for s in media.segments]
    was, now = _join_overlaps_s(media.segments), _join_overlaps_s(segments)
    # `left`: where the block before ends; `at`: where the one after starts
    if any(was[: position + 1]):
        windows = _laid_windows(lengths, was)
        left = windows[position - 1][1] if position else 0.0
        at = windows[position][0] if position < len(windows) else left
    else:
        # end to end, added as one sum: to the last bit what an exact start is compared to
        left = at = sum(lengths[:position])
    grow = float(entry.seconds) - now[position]
    if position < len(lengths):
        grow -= now[position + 1] - was[position]
    # a transition before the place leaves decimals in `left` and `at`, a cut there too
    margin = _JOIN_EDGE_S if any(was[: position + 1]) else 0.0

    def later(start: float, end: float | None) -> dict[str, float | None]:
        goes = start >= at - margin
        return {
            "start_s": round(start + grow if goes else start, 3),
            "end_s": None
            if end is None
            else round(end + grow if goes or end > left + margin else end, 3),
        }

    texts = (
        tuple(t.model_copy(update=later(t.start_s, t.end_s)) for t in media.text_layers)
        if text_layers is None
        else tuple(text_layers)
    )
    moved_effects = (
        tuple(
            e
            if e.start_s is None or e.end_s is None
            else e.model_copy(update=later(e.start_s, e.end_s))
            for e in media.effects
        )
        if effects is None
        else tuple(effects)
    )
    plan = entry.model_copy(update={"transition_in": None})
    return ContentBrief.model_validate(
        {
            **brief.model_dump(),
            "media": {
                **media.model_dump(),
                "segments": tuple(s.model_dump() for s in segments),
                "ai_parts": (plan.model_dump(),),
                "text_layers": tuple(t.model_dump() for t in texts),
                "effects": tuple(e.model_dump() for e in moved_effects),
                "derived_from_brief_id": media.derived_from_brief_id or origin,
            },
        }
    )


def kept_brief(
    brief: ContentBrief,
    removed_slots: frozenset[int],
    rows: Sequence[AiPartRow] = (),
    *,
    made: bool = True,
) -> ContentBrief:
    """The waiting Clip's recipe without the blocks of its removed parts (their entries
    stay, unplayed) — what it will be assembled from. The first block keeps no join.
    `rows`: the Clip's AI parts, for the places of a part added to a made Clip
    (`entry_slots`, m-25142982). `made`: the Clip already has a done version — a mixed Clip
    (avatars and parts, ADR 50 §14) not made yet never has an added part. Pure."""
    slots = entry_slots(brief, rows, made=made)
    segments = [
        s
        for s in brief.media.segments
        if s.ai_part_at is None or slots.get(s.ai_part_at) not in removed_slots
    ]
    if segments and segments[0].transition_in is not None:
        segments[0] = segments[0].model_copy(update={"transition_in": None})
    return brief.model_copy(
        update={"media": brief.media.model_copy(update={"segments": tuple(segments)})}
    )


@dataclass(frozen=True)
class TrimAsk:
    """One part to trim as read: its state, its kept video and the asked interval."""

    state: PartState
    video: AiPartVideo | None
    start_s: float
    end_s: float


@dataclass(frozen=True)
class TrimPlan:
    """What a trim changes. `brief` is None when nothing does."""

    brief: ContentBrief | None
    #: (the part's asset, start, end) of each trim that changes something
    writes: tuple[tuple[UUID, float, float], ...] = ()
    before: tuple[TrimBefore, ...] = ()


def trimmable(brief: ContentBrief, video: AiPartVideo | None) -> tuple[int, float, float]:
    """(the part's block in the recipe, its file's offset, its usable seconds), or the
    reason it cannot be trimmed. Pure."""
    at = [
        i
        for i, s in enumerate(brief.media.segments)
        if s.kind == "video" and video is not None and s.key == video.object_key
    ]
    if video is None or not at:
        raise ClipAiPartsRefused("part_not_in_video", PART_NOT_IN_VIDEO_TEXT)
    if len(at) > 1:
        raise ClipAiPartsRefused("trim_part_split", TRIM_SPLIT_TEXT)
    return at[0], *usable_stretch(video.params)


def usable_stretch(params: Mapping[str, Any] | None) -> tuple[float, float]:
    """(where a part file's own stretch starts, its usable seconds) by what was made, or
    `trim_unknown_length`. Pure."""
    from qualify_api.creative.part_extend import extend_offset  # noqa: PLC0415
    from qualify_api.creative.part_join import made_seconds  # noqa: PLC0415

    made = made_seconds(params)
    part_meta = (params or {}).get("part")
    meta = part_meta if isinstance(part_meta, Mapping) else {}
    shift = extend_offset(meta or None)
    measured = meta.get("made_seconds")
    if shift > 0 and not (isinstance(measured, int | float) and measured > 0):
        made = None  # the file holds the previous part first: only a measure tells
    usable = None if made is None else made - shift
    if usable is None or usable < TRIM_MIN_S:
        raise ClipAiPartsRefused("trim_unknown_length", TRIM_UNKNOWN_LENGTH_TEXT)
    return shift, usable


def plan_trims(
    tenant_id: UUID, brief: ContentBrief, brief_id: UUID, asks: Sequence[TrimAsk]
) -> TrimPlan:
    """Every rule of «Recortar parte» over a made Clip's recipe, and the recipe it gives
    (texts and effects moved to the new lengths, `derived_from_brief_id` set). Raises
    `ClipAiPartsRefused`; writes nothing."""
    from qualify_api.creative.clip_ai_parts import _retimed  # noqa: PLC0415
    from qualify_api.creative.video_pipeline.recipe import (  # noqa: PLC0415
        refuse_unbuilt_recipe,
    )

    segments = list(brief.media.segments)
    writes: list[tuple[UUID, float, float]] = []
    before_trims: list[TrimBefore] = []
    for ask in asks:
        if ask.state == "creating":
            raise ClipAiPartsRefused("part_not_ready", TRIM_PART_NOT_READY_TEXT)
        if ask.state == "failed":
            raise ClipAiPartsRefused("part_failed", TRIM_PART_FAILED_TEXT)
        video = ask.video
        at, shift, usable = trimmable(brief, video)
        assert video is not None  # `trimmable` refused it
        problem = trim_problem(ask.start_s, ask.end_s, usable)
        if problem is not None:
            raise ClipAiPartsRefused(*problem)
        old = segments[at]
        new = old.model_copy(
            update={
                "start_s": round(shift + ask.start_s, 3),
                "end_s": round(shift + ask.end_s, 3),
            }
        )
        if abs(new.start_s - old.start_s) < 1e-3 and abs(new.end_s - old.end_s) < 1e-3:
            continue  # the same trim
        segments[at] = new
        meta = video.params.get("part")
        meta = meta if isinstance(meta, Mapping) else {}
        writes.append((video.asset_id, ask.start_s, ask.end_s))
        before_trims.append(
            TrimBefore(
                asset_id=video.asset_id,
                start_s=meta.get("trim_start_s"),
                end_s=meta.get("trim_end_s"),
            )
        )
    if not writes:
        return TrimPlan(None)
    if sum(s.output_seconds for s in segments) > LOCAL_TOTAL_MAX_S + 1e-6:
        raise ClipAiPartsRefused("trim_too_long", TRIM_TOO_LONG_TEXT)
    line = [
        LineBlock(before.output_seconds, before.transition_in, after)
        for before, after in zip(brief.media.segments, segments, strict=True)
    ]
    resolved = _retimed(brief, line)
    media = resolved.brief.media
    derived = resolved.brief.model_copy(
        update={
            "media": media.model_copy(
                update={"derived_from_brief_id": media.derived_from_brief_id or brief_id}
            )
        }
    )
    refuse_unbuilt_recipe(derived, tenant_id=tenant_id)
    return TrimPlan(derived, tuple(writes), tuple(before_trims))


def _generated_stretches(tenant_id: UUID, brief: ContentBrief) -> Counter[tuple[str, float, float]]:
    """How many times `brief` plays each stretch of a generated video."""
    return Counter(
        (s.key, s.start_s, s.end_s)
        for s in brief.media.segments
        if s.kind == "video" and is_generated_file(tenant_id, s.key)
    )


class Rearranged(NamedTuple):
    """What `rearrange` did: the Clip's new brief, and the seconds of video that came back
    from what was taken out (m-25460119)."""

    brief_id: UUID
    seconds_back: int = 0


class ClipAiPartActions(ClipAiPartsService):
    """The owner's actions on a Clip's AI parts (module docstring), over the
    `ContentService` that owns drafts and quota, with the Clip service's lock, insert and
    dispatch-after-commit."""

    # -- reads ----------------------------------------------------------------------------

    def parts_view(self, *, tenant_id: UUID, clip_id: UUID) -> ClipAiPartsView | None:
        """The Clip's AI parts as the screen shows them; None for no Clip of this business
        (RLS) or one without AI parts. Free."""
        repo = self._content.repository
        clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
        if clip is None or clip.parent_draft_id is not None:
            return None
        brief = repo.get_brief(tenant_id=tenant_id, brief_id=clip.brief_id)
        if brief is None or brief.kind is not ContentKind.CLIP:
            return None
        rows = self._parts.parts_of(tenant_id=tenant_id, clip_id=clip_id)
        if not rows:
            return None
        waiting = clip.status == DRAFTING and has_ai_part_blocks(brief)
        made = clip.status in _MADE
        played = set(self._played(tenant_id, clip_id, brief).values()) if made else set()
        waited = (
            _waited_slots(brief, rows, made=clip.active_version_id is not None) if waiting else None
        )
        from qualify_api.creative.media import owner_failure_detail  # noqa: PLC0415

        views = []
        for row in rows:
            state = part_state(row)
            actions: tuple[str, ...] = ()
            if waiting and state == "failed" and (waited is None or row.slot in waited):
                actions = (*_failed_actions(row), "change_mode")
                if not removal_blocked(rows, row.slot):
                    actions = (*actions, "remove")
            elif made and state in ("ready", "failed") and row.id in played:
                # a version made again that did not come out leaves the part failed with
                # its previous file still in the video: it can be made again — «redo» as
                # it is only where a failed part allows a retry (`failed_part`)
                redo_ok = state == "ready" or "retry" in _failed_actions(row)
                actions = ("redo", "change_mode") if redo_ok else ("change_mode",)
            stale = self._follows_old_version(tenant_id, row, rows)
            views.append(
                AiPartView(
                    part_id=row.id,
                    slot=row.slot,
                    mode=row.mode,
                    state=state,
                    owner_text=(owner_failure_detail(row.failure_detail) or PART_FAILED_TEXT)
                    if state == "failed"
                    else None,
                    actions=actions,
                    follows_old_version=stale,
                    notice=FOLLOWS_OLD_VERSION if stale else None,
                    notice_text=FOLLOWS_OLD_VERSION_TEXT if stale else None,
                )
            )
        failed = [
            r for r in rows if part_state(r) == "failed" and (waited is None or r.slot in waited)
        ]
        return ClipAiPartsView(
            clip_id=clip_id,
            clip_status=clip.status,
            waiting=waiting,
            parts=tuple(views),
            wait_until=owner_deadline(failed) if waiting and failed else None,
            needs_attention=waiting and bool(failed),
            can_add_part=made and self.can_add_part(tenant_id=tenant_id, clip_id=clip_id),
        )

    # -- while the Clip waits, and after it is made -----------------------------------------

    def retry_part(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        clip_id: UUID,
        part_id: UUID,
        changes: PartChanges | None = None,
    ) -> UUID:
        """«Intentar de nuevo» (no `changes`) or «Cambiar» (its description or photos) of a
        FAILED part of a waiting Clip: made again in the form it has, 1 vista previa. The
        part's id."""
        action = PartAction.RETRY if changes is None else PartAction.CHANGE

        def build(seen: _Seen) -> ContentBrief | None:
            refused = _refusal(action, seen.row.mode, seen.row.failure_reason)
            if refused is not None:
                raise ClipAiPartsRefused("part_action_refused", refused)
            if changes is None:
                return None
            return part_brief_with(seen.brief, seen.child_brief, changes)

        self._refuse_foreign_photos(tenant_id, changes)
        return self._remake(
            tenant_id=tenant_id,
            user_id=user_id,
            clip_id=clip_id,
            part_id=part_id,
            build=build,
            phases=("waiting",),
        )

    def make_part_new(
        self, *, tenant_id: UUID, user_id: UUID, clip_id: UUID, part_id: UUID
    ) -> UUID:
        """«Hacerla nueva»: a FAILED «Igual al original» part of a waiting Clip made «Nueva»
        — the screen offers it where a video by parts does (`failed_part`). The part's
        id."""

        def build(seen: _Seen) -> ContentBrief | None:
            refused = _refusal(PartAction.MAKE_NEW, seen.row.mode, seen.row.failure_reason)
            if refused is not None:
                raise ClipAiPartsRefused("part_action_refused", refused)
            return self._in_mode(seen, "reference")

        return self._remake(
            tenant_id=tenant_id,
            user_id=user_id,
            clip_id=clip_id,
            part_id=part_id,
            build=build,
            phases=("waiting",),
        )

    def change_part_mode(
        self, *, tenant_id: UUID, user_id: UUID, clip_id: UUID, part_id: UUID, mode: str
    ) -> UUID:
        """Another mode for a part (`mode_change_problem`): a failed part of a waiting Clip,
        or a made part of a made Clip (then the Clip is assembled again with it, and that
        counts in today's local cap). 1 vista previa. The part's id."""

        def build(seen: _Seen) -> ContentBrief | None:
            from qualify_api.creative.parts import (  # noqa: PLC0415
                check_split_parts_for_tenant,
            )

            plan = _plan_of(seen.child_brief)
            previous = self._previous_plan(tenant_id, seen)
            problem = mode_change_problem(plan, mode, previous=previous)
            if problem is not None:
                raise ClipAiPartsRefused(*problem)
            if mode == "extend" and previous is not None:
                # the reel's split cuts, checked as «Crear» checks them (PartsSourceInvalid)
                check_split_parts_for_tenant(
                    tenant_id=tenant_id,
                    parts=[previous, plan.model_copy(update={"mode": "extend"})],
                )
            return self._in_mode(seen, mode)

        return self._remake(
            tenant_id=tenant_id,
            user_id=user_id,
            clip_id=clip_id,
            part_id=part_id,
            build=build,
            phases=("waiting", "made"),
        )

    def redo_part(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        clip_id: UUID,
        part_id: UUID,
        changes: PartChanges | None = None,
    ) -> UUID:
        """«Rehacer esta parte» of a made Clip: a new version of the part — its description
        or photos changed first (`PartChanges`; none: another attempt as it is), never its
        mode — and a new version of the Clip that plays it. 1 vista previa, and the Clip's
        assembly counts in today's local cap. The part's id."""

        def build(seen: _Seen) -> ContentBrief | None:
            if part_state(seen.row) == "failed":
                # a version made again that failed: the rules of a failed part (a «Nueva»
                # refused for its photos is never sent again with the same photos — a
                # paid call bound to fail; re-review of m-25129407)
                action = PartAction.RETRY if changes is None else PartAction.CHANGE
                refused = _refusal(action, seen.row.mode, seen.row.failure_reason)
                if refused is not None:
                    raise ClipAiPartsRefused("part_action_refused", refused)
            if changes is None:
                return None
            return part_brief_with(seen.brief, seen.child_brief, changes)

        self._refuse_foreign_photos(tenant_id, changes)
        return self._remake(
            tenant_id=tenant_id,
            user_id=user_id,
            clip_id=clip_id,
            part_id=part_id,
            build=build,
            phases=("made",),
        )

    # -- «Recortar parte» (m-25205615) -------------------------------------------------------

    def trim_part(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        clip_id: UUID,
        part_id: UUID,
        start_s: float,
        end_s: float,
    ) -> UUID:
        """`trim_parts` with one part."""
        return self.trim_parts(
            tenant_id=tenant_id,
            user_id=user_id,
            clip_id=clip_id,
            trims=((part_id, start_s, end_s),),
        )

    def trim_parts(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        clip_id: UUID,
        trims: Sequence[tuple[UUID, float, float]],
    ) -> UUID:
        """«Recortar parte» of a made Clip: for each `(part_id, start_s, end_s)` the stretch
        of that part's file the video plays becomes `[start_s, end_s]` — seconds from where
        the part's own video starts, in steps of ½ s, inside what was made
        (`part_join.made_seconds`); sliding keeps the length, shortening changes it (and the
        60 s of the video are checked again, with every trim applied). Free: no charge, no
        new version of a part. The intervals are kept in the part files' `params.part` and
        the Clip is assembled ONCE (one of today's local builds) with its parts reused and
        its text kept, texts and effects moved to the new lengths. The Clip's brief id; a
        trim that changes nothing is left out, and when none changes nothing is assembled.

        All or nothing — refused with nothing written (`ClipAiPartsRefused`): the switch is
        off, a part is named twice, the Clip is not made (`clip_busy`, also an approved
        one), a part is being made, failed, removed or not in the video, no trim of the
        rules above (`trim_*`), today's local cap is spent or the Clip moved meanwhile
        (`clip_moved`)."""
        self._refuse_if_off()
        self._refuse_without_queue()
        if not trims:
            raise ValueError("no part to trim")
        if len({part_id for part_id, _, _ in trims}) != len(trims):
            raise ClipAiPartsRefused("trim_repeated_part", TRIM_REPEATED_TEXT)
        reads = [self._read(tenant_id, clip_id, part_id) for part_id, _, _ in trims]
        seen = reads[0]
        if any(one.row.removed for one in reads):
            raise ClipAiPartsRefused("part_not_in_video", PART_NOT_IN_VIDEO_TEXT)
        if self._is_postgres():
            # a Clip whose files the retention purge removed is never assembled again
            from qualify_shared.db.session import tenant_session  # noqa: PLC0415

            from qualify_api.creative.parts import refuse_if_parent_purged  # noqa: PLC0415

            with tenant_session(tenant_id) as session:
                refuse_if_parent_purged(session, clip_id)
        if seen.phase != "made":
            raise ClipAiPartsRefused(
                "clip_busy", TRIM_APPROVED_TEXT if seen.clip.status == APPROVED else CLIP_BUSY_TEXT
            )
        asks = []
        for one, (part_id, start_s, end_s) in zip(reads, trims, strict=True):
            video = self._parts.part_video(tenant_id=tenant_id, part_id=part_id)
            asks.append(TrimAsk(part_state(one.row), video, start_s, end_s))
        plan = plan_trims(tenant_id, seen.brief, seen.clip.brief_id, asks)
        if plan.brief is None:
            return seen.clip.brief_id  # nothing to write or assemble
        brief, writes, before_trims = plan.brief, plan.writes, plan.before
        row = ClipRow(
            id=seen.clip.id,
            brand_id=seen.clip.brand_id,
            brief_id=seen.clip.brief_id,
            status=seen.clip.status,
            revision=seen.clip.revision,
            parent_draft_id=None,
        )
        made_brief: list[UUID] = []

        def write() -> list[UUID]:
            for one in reads:
                if not self._fence(tenant_id, one):
                    raise ClipAiPartsRefused("clip_moved", CLIP_MOVED_TEXT, raw="part")
            for asset_id, start_s, end_s in writes:
                self._parts.set_part_trim(
                    tenant_id=tenant_id, asset_id=asset_id, start_s=start_s, end_s=end_s
                )
            # the local cap, the Clip's charge row (0 creations), the revision, `drafting`
            # and its own dispatch after the commit — fenced on the Clip's status and revision
            made_brief.append(self._new_version(tenant_id, user_id, row, brief, trims=before_trims))
            return []

        self._write_and_dispatch(tenant_id, write)
        logger.info("clip %s: %d AI part(s) trimmed by their owner", clip_id, len(writes))
        return made_brief[0]

    # -- «Quitar» -------------------------------------------------------------------------

    def remove_part(self, *, tenant_id: UUID, user_id: UUID, clip_id: UUID, part_id: UUID) -> bool:
        """«Quitar» a FAILED part of a waiting Clip: marked removed, never deleted, nothing
        charged; the Clip goes on without its block (and is assembled as soon as nothing
        else is missing). A «Sigue a la anterior» that continues it becomes «Nueva» (one
        only waiting for it is woken) — refused once the provider was asked for that one
        (`PART_NEXT_BEING_MADE_TEXT`). True when this call
        removed it, False when it was removed already (idempotent). Refused with nothing
        written: the Clip no longer waits, the part did not fail, or the video would be
        left with nothing to show (or would break a rule of its recipe)."""
        from qualify_api.creative.video_pipeline.recipe import (  # noqa: PLC0415
            RecipeRefused,
            refuse_unbuilt_recipe,
        )

        self._refuse_without_queue()
        seen = self._read(tenant_id, clip_id, part_id)
        if seen.row.removed:
            return False
        if seen.phase != "waiting":
            raise ClipAiPartsRefused("clip_not_waiting", CLIP_NOT_WAITING_TEXT)
        _refuse_unless_waited(seen)
        state = part_state(seen.row)
        if state == "creating":
            raise ClipAiPartsRefused("part_being_made", PART_BEING_MADE_TEXT)
        if state != "failed":
            raise ClipAiPartsRefused("part_not_failed", PART_NOT_FAILED_TEXT)
        removed = frozenset({r.slot for r in seen.rows if r.removed} | {seen.row.slot})
        kept = kept_brief(seen.brief, removed, seen.rows, made=seen.made)
        if not kept.media.segments:
            raise ClipAiPartsRefused("last_block", LAST_BLOCK_TEXT)
        # the recipe it will be assembled from, its texts and effects already moved
        # (m-25460987), checked as «Crear» checked it
        gone_avatars = (
            frozenset(
                b.slot
                for b in self._store.blocks_of(tenant_id=tenant_id, clip_id=clip_id)
                if b.removed
            )
            if seen.brief.media.clip_avatar_plan
            else frozenset()
        )
        rest = remaining_brief(
            seen.brief,
            tenant_id,
            rows=seen.rows,
            removed_parts=removed,
            removed_avatars=gone_avatars,
            made=seen.made,
        )
        refuse_unbuilt_recipe(rest, tenant_id=tenant_id)
        try:
            refuse_planned_avatar_effects(rest, tenant_id, gone_avatars)
        except ClipAvatarRefused as exc:
            # as a rule of the recipe: the screen says the part cannot be taken out, not
            # to move an effect the owner cannot move on a waiting Clip. The avatars'
            # code is no `RecipeRefusal`, so there is no problem to list, only the reason
            logger.info("clip %s: AI part not removed (%s)", clip_id, exc.code)
            refused = RecipeRefused(())
            refused.reason = exc.code
            raise refused from exc
        follower = dependent_follower(seen.rows, seen.row.slot)
        if removal_blocked(seen.rows, seen.row.slot):
            raise PartChangeRefused(PART_NEXT_BEING_MADE_TEXT)
        waiting = follower is not None and follower.status == DRAFTING
        repo = self._content.repository
        done: list[bool] = []

        def write() -> list[UUID]:
            # before any draft lock: the worker takes a run's row, then its draft's. The one
            # deadlock left is with a worker finishing this same removed part after a retry
            # from another tab (`part_extend.release_next_extend`: the part's row, then the
            # follower's run): Postgres aborts one of the two and nothing is paid twice
            if waiting:
                self._take_run(tenant_id, follower)
            if not self._fence(tenant_id, seen):
                done.append(False)
                return []
            if follower is not None:
                self._fence_row(tenant_id, seen.clip.id, follower)
                self._as_new(tenant_id, user_id, follower.id)
                if waiting:
                    self._refreeze_as_new(tenant_id, follower)
            marked = bool(
                repo.mark_part_removed(tenant_id=tenant_id, draft_id=part_id, user_id=user_id)
            )
            done.append(marked)
            self._touch_clip(tenant_id, user_id, seen)
            return []

        self._write_and_dispatch(tenant_id, write)
        if done and done[0]:
            logger.info("clip %s: AI part %s removed by its owner", clip_id, part_id)
        return bool(done and done[0])

    # -- the Clip again, its parts reused --------------------------------------------------

    def rearrange(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        clip_id: UUID,
        segments: Sequence[SourceSegment],
        text_layers: Sequence[VideoTextLayer] | None = None,
        effects: Sequence[EffectUse] | None = None,
        expected_revision: int | None = None,
        logo: LogoEdit | None = None,
    ) -> Rearranged:
        """A made Clip assembled again with its blocks (`segments`: their order, cuts and
        joins; one taken out), texts or effects changed (None keeps them) — every AI part
        reused as the recipe plays it, none asked for again; a stretch of an older version
        of a part is played from its active one (`refresh_gate`). Free, and it counts in
        today's local cap (§13.5). The Clip's new brief id, and the seconds of video that came
        back from the queued finals of the parts taken out (m-25460119). `expected_revision`: the
        Clip's version the owner edited (m-25389196); another one now is `clip_moved`, so
        a late retry or a second tab never writes over a newer version. A screen ALWAYS
        sends it; None only for a caller that just read the Clip itself.

        Refused with nothing written: the queue is off; the switch is off on a Clip that
        has AI parts, removed ones included (`switched_off`); the Clip is not made (being
        made, failed, approved, scheduled or published); it has character scenes
        (`character_scenes`); its recipe, before or after, is not `local` (`not_local`:
        it would be a paid generation); a new AI block is asked for (`ai_part_added`); a
        generated file that is not one of this Clip's (`stretch_not_of_clip`); the recipe
        breaks a rule (`RecipeRefused`); an AI part is cut outside what was made
        (`trim_*`); an avatar is cut or repeated (`avatar_trim`) or is not at ×1
        (`avatar_block_speed`); an effect crosses an avatar (`avatar_block_effect`); a file is gone
        (`ClipFilesMissing`) or cannot be asked for now (`files_unchecked`); today's
        local cap is spent (`LocalDailyCapReached`) or the Clip moved meanwhile
        (`clip_moved`).

        `logo` (m-25454614, `LogoEdit`): None leaves it as it is — a Clip whose brief names
        a logo file and no `clip_logo` gains none. Taking it off also clears
        `brand_logo_key`: a brief with a file and no `clip_logo` reads as a Clip made before,
        so its AI blocks made again would carry the logo the owner took off
        (`parent_logo_key`). On such a Clip, whose logo is painted on its AI blocks, taking
        it off changes nothing. A logo to draw whose file is gone is `logo_missing` (the
        blocks' own notice first); one that is not this brand's is `RecipeRefused`."""
        from qualify_api.creative.video_pipeline.ai_parts import (  # noqa: PLC0415
            ai_part_blocks,
        )
        from qualify_api.creative.video_pipeline.local import is_local_recipe  # noqa: PLC0415
        from qualify_api.creative.video_pipeline.recipe import (  # noqa: PLC0415
            refuse_unbuilt_recipe,
        )

        self._refuse_without_queue()
        repo = self._content.repository
        clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
        if clip is None or clip.parent_draft_id is not None:
            raise UnknownDraft(str(clip_id))
        current = repo.get_brief(tenant_id=tenant_id, brief_id=clip.brief_id)
        if current is None or current.kind is not ContentKind.CLIP:
            raise UnknownDraft(str(clip_id))
        # removed parts count: a Clip may still play a file of one
        rows = self._parts.parts_of(tenant_id=tenant_id, clip_id=clip_id)
        if rows:
            self._refuse_if_off()
        self._refuse_unless_made(clip, current)
        # `clip` is the one read: what is compared here is what the write is fenced on
        if expected_revision is not None and expected_revision != clip.revision:
            raise ClipAiPartsRefused(
                "clip_moved", SAVE_MOVED_TEXT, raw=f"revision {expected_revision}"
            )
        if self._is_postgres():
            # a Clip whose files the retention purge removed is never assembled again
            from qualify_shared.db.session import tenant_session  # noqa: PLC0415

            from qualify_api.creative.parts import refuse_if_parent_purged  # noqa: PLC0415

            with tenant_session(tenant_id) as session:
                refuse_if_parent_purged(session, clip_id)
        if current.media.character_scenes:
            raise ClipAiPartsRefused("character_scenes", CANNOT_EDIT_TEXT)
        if not is_local_recipe(current):
            raise ClipAiPartsRefused("not_local", CANNOT_EDIT_TEXT)
        if ai_part_blocks(tuple(segments)):
            raise ClipAiPartsRefused("ai_part_added", AI_PART_ADDED_TEXT)
        keys = [
            s.key for s in segments if s.kind == "video" and is_generated_file(tenant_id, s.key)
        ]
        known = {s.key for s in current.media.segments}
        played = self._parts.played(tenant_id=tenant_id, clip_id=clip_id, keys=keys)
        # a removed part's file stays only where the recipe already plays it
        removed = {r.id for r in rows if r.removed}
        if any(key not in known and (key not in played or played[key] in removed) for key in keys):
            raise ClipAiPartsRefused("stretch_not_of_clip", STRETCH_NOT_OF_CLIP_TEXT)
        media = current.media
        logo_change: dict[str, Any] = {}
        if logo is not None and logo.placement is None:
            if media.clip_logo is not None:
                logo_change = {"clip_logo": None, "brand_logo_key": None}
        elif logo is not None:
            logo_change["clip_logo"] = logo.placement.model_dump()
            if logo.key is not None:
                logo_change["brand_logo_key"] = logo.key
                # never both the Clip's logo and an extra reference (`MediaInputs`)
                logo_change["brand_logo_reference_keys"] = tuple(
                    k for k in media.brand_logo_reference_keys if k != logo.key
                )
        fresh = ContentBrief.model_validate(
            {
                **current.model_dump(),
                "media": {
                    **media.model_dump(),
                    **logo_change,
                    "segments": tuple(s.model_dump() for s in segments),
                    "text_layers": tuple(
                        t.model_dump()
                        for t in (media.text_layers if text_layers is None else text_layers)
                    ),
                    "effects": tuple(
                        e.model_dump() for e in (media.effects if effects is None else effects)
                    ),
                    "derived_from_brief_id": media.derived_from_brief_id or clip.brief_id,
                },
            }
        )
        refuse_unbuilt_recipe(fresh, tenant_id=tenant_id)
        if not is_local_recipe(fresh):
            raise ClipAiPartsRefused("not_local", CANNOT_EDIT_TEXT)
        self._refuse_cuts_not_made(tenant_id, clip_id, current, fresh)
        self._refuse_avatar_rules(tenant_id, clip_id, fresh)
        # asks the file store: before any lock or transaction
        self._refuse_missing_files(
            tenant_id,
            fresh.media.segments,
            logo_key=fresh.media.brand_logo_key if fresh.media.clip_logo is not None else None,
        )
        row = ClipRow(
            id=clip.id,
            brand_id=clip.brand_id,
            brief_id=clip.brief_id,
            status=clip.status,
            revision=clip.revision,
            parent_draft_id=None,
        )
        made_brief: list[UUID] = []
        dropped = self._dropped_parts(tenant_id, clip_id, current, fresh)
        back: list[int] = []

        def write() -> list[UUID]:
            self._fence_clip(tenant_id, clip, moved_text=SAVE_MOVED_TEXT)
            back.append(self._withdraw_dropped(tenant_id, dropped))
            # the local cap, the Clip's charge row (0 creations), the revision, `drafting`
            # and its own dispatch after the commit
            made_brief.append(self._new_version(tenant_id, user_id, row, fresh))
            return []

        self._write_and_dispatch(tenant_id, write)
        logger.info("clip %s: assembled again by its owner, its AI parts reused", clip_id)
        return Rearranged(made_brief[0], back[0])

    def _dropped_parts(
        self, tenant_id: UUID, clip_id: UUID, current: ContentBrief, fresh: ContentBrief
    ) -> list[UUID]:
        """m-25460119: the parts with AI `current` plays a file of and `fresh` none."""

        def played_by(brief: ContentBrief) -> set[UUID]:
            keys = list({key for key, _, _ in _generated_stretches(tenant_id, brief)})
            if not keys:
                return set()
            return set(self._parts.played(tenant_id=tenant_id, clip_id=clip_id, keys=keys).values())

        return sorted(played_by(current) - played_by(fresh))

    def _withdraw_dropped(self, tenant_id: UUID, part_ids: Sequence[UUID]) -> int:
        """Their queued finals are not asked for (`parts.withdraw_children_finals`); the
        seconds that came back. In the write, the Clip fenced."""
        if not part_ids or not self._is_postgres():
            return 0
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415

        from qualify_api.creative.parts import withdraw_children_finals  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            return withdraw_children_finals(session, part_ids, "part_removed")

    def _refuse_cuts_not_made(
        self, tenant_id: UUID, clip_id: UUID, current: ContentBrief, fresh: ContentBrief
    ) -> None:
        """m-25389196: a stretch of an AI part's file that changed follows the rules of
        «Recortar parte» (`trim_problem`; a part split into several different stretches is
        `trim_part_split`); one sent as it is stays as it is. The cut lives in the recipe:
        a new version of the part (`refresh`) and the 1080p (`final_brief`) keep it, so
        nothing is written on the part's file.

        An avatar is only moved or taken out: approving charges the seconds its stretch
        plays, once, so one cut or played more times than the recipe plays it is
        `avatar_trim`. A recipe that already cuts it may keep that cut."""
        extra = _generated_stretches(tenant_id, fresh) - _generated_stretches(tenant_id, current)
        if extra:
            keys = list({key for key, _, _ in extra})
            parts = self._parts.played(tenant_id=tenant_id, clip_id=clip_id, keys=keys)
            others = [key for key in keys if key not in parts]
            sources = (
                self._store.generated_sources(tenant_id=tenant_id, keys=others) if others else {}
            )
            if any(source.block for source in sources.values()):
                raise ClipAiPartsRefused("avatar_trim", TRIM_REPEATED_TEXT)
        as_it_was = {(s.key, s.start_s, s.end_s) for s in current.media.segments}
        changed = [
            s
            for s in fresh.media.segments
            if s.kind == "video"
            and (s.key, s.start_s, s.end_s) not in as_it_was
            and is_generated_file(tenant_id, s.key)
        ]
        if not changed:
            return
        keys = [s.key for s in changed]
        played = self._parts.played(tenant_id=tenant_id, clip_id=clip_id, keys=keys)
        if not played:
            return  # not a part: an avatar is checked above
        params = self._parts.file_params(tenant_id=tenant_id, clip_id=clip_id, keys=list(played))
        for segment in changed:
            if segment.key not in played:
                continue
            of_file = {(s.start_s, s.end_s) for s in fresh.media.segments if s.key == segment.key}
            if len(of_file) > 1:
                raise ClipAiPartsRefused("trim_part_split", TRIM_SPLIT_TEXT)
            shift, usable = usable_stretch(params.get(segment.key))
            problem = trim_problem(
                round(segment.start_s - shift, 3), round(segment.end_s - shift, 3), usable
            )
            if problem is not None:
                raise ClipAiPartsRefused(*problem)

    def _refuse_avatar_rules(self, tenant_id: UUID, clip_id: UUID, fresh: ContentBrief) -> None:
        """m-25389196: an avatar at ×1 (the assembly's rule, `stretch_problem`) and «Textos sí,
        efectos no» on the new order (as `place_block` checks it) — refused here, before an
        assembly that would fail and cost one of today's changes."""
        segments = fresh.media.segments
        keys = [
            s.key for s in segments if s.kind == "video" and is_generated_file(tenant_id, s.key)
        ]
        sped = any(s.speed != 1.0 and s.key in keys for s in segments)
        if not keys or not (fresh.media.effects or sped):
            return
        sources = self._store.generated_sources(tenant_id=tenant_id, keys=keys)
        blocks = block_stretches(segments, sources)
        for stretch in blocks:
            problem = stretch_problem(stretch, clip_id)
            if problem is not None:
                raise ClipAiPartsRefused(*problem, block=stretch.index)
        refuse_joined_avatar_effects(fresh.media.effects, segments, [b.index for b in blocks])

    def _refuse_missing_files(
        self, tenant_id: UUID, segments: Sequence[SourceSegment], *, logo_key: str | None = None
    ) -> None:
        """m-25389196: every file the new recipe plays is still there. «Gone» (which ones,
        `ClipFilesMissing`) is not «could not ask» (`files_unchecked`, temporary).
        m-25454614: `logo_key`, the logo it draws, is asked in the same batch."""
        gone_of = getattr(getattr(self._content, "_media", None), "file_gone", None)
        if not callable(gone_of):
            return
        keys = {s.key for s in segments}
        if logo_key:
            keys.add(logo_key)
        pool = ThreadPoolExecutor(max_workers=len(keys) or 1)
        try:
            asked = {key: pool.submit(gone_of, tenant_id, key) for key in keys}
            if wait(asked.values(), timeout=FILES_CHECK_SECONDS).not_done:
                raise TimeoutError("the files took too long to answer")
            gone = {key: future.result() for key, future in asked.items()}
        except Exception as exc:
            logger.warning("a clip's files could not be asked for: %s", type(exc).__name__)
            raise ClipAiPartsRefused(
                "files_unchecked", SAVE_FAILED_TEXT, raw=type(exc).__name__
            ) from exc
        finally:
            # never waits for a late answer: each request has its own timeouts
            pool.shutdown(wait=False, cancel_futures=True)
        missing = tuple(at for at, s in enumerate(segments) if gone[s.key])
        if not missing:
            if logo_key and gone[logo_key]:
                raise ClipAiPartsRefused("logo_missing", LOGO_MISSING_TEXT)
            return
        if len(missing) == len(segments):
            raise ClipFilesMissing(missing, ALL_FILES_MISSING_TEXT)
        first = missing[0]
        name = f"{'Foto' if segments[first].kind == 'photo' else 'Video'} {first + 1}"
        raise ClipFilesMissing(missing, FILE_MISSING_TEXT.format(name=name))

    # -- a new part in a made Clip (m-25142982) ---------------------------------------------

    def can_add_part(self, *, tenant_id: UUID, clip_id: UUID) -> bool:
        """Whether «Agregar → Parte con IA» can be tapped on this Clip now (`add_part_offer`
        offers it with nothing against it). Free; False for no Clip of this business."""
        offer = self.add_part_offer(tenant_id=tenant_id, clip_id=clip_id)
        return offer is not None and not offer.reason

    def add_part_offer(self, *, tenant_id: UUID, clip_id: UUID) -> AddPartOffer | None:
        """«Agregar → Parte con IA» on this Clip. None when it is not offered: the switch
        off, no Clip of this business (RLS), not made or approved, its files purged,
        something of it being made, or a Clip a part cannot go into. Else why it is off now,
        checked as `add_part` checks it and in its order (a child place, then a block); the
        month and today's cap are told by `add_part`'s refusal. Free: nothing written or
        charged."""

        from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on  # noqa: PLC0415

        if not clip_ai_parts_on():
            return None
        repo = self._content.repository
        clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
        if clip is None or clip.parent_draft_id is not None or clip.status not in _MADE:
            return None
        brief = repo.get_brief(tenant_id=tenant_id, brief_id=clip.brief_id)
        if brief is None:
            return None
        if self._is_postgres():
            # as `add_part`: nothing goes under a video the retention purge removed
            from qualify_shared.db.session import tenant_session  # noqa: PLC0415

            from qualify_api.creative.parts import refuse_if_parent_purged  # noqa: PLC0415

            try:
                with tenant_session(tenant_id) as session:
                    refuse_if_parent_purged(session, clip_id)
            except PartChangeRefused:
                return None
        if self._add_unavailable(tenant_id, clip_id, brief) is not None:
            return None
        rows = self._parts.parts_of(tenant_id=tenant_id, clip_id=clip_id)
        if any(r.status == DRAFTING and not r.removed for r in rows):
            return None
        out = self._out_of_video(tenant_id, clip_id, brief, rows)
        problem = self._place_problem(self._child_places(tenant_id, clip_id), out)
        reason = "" if problem is None else problem[1]
        if not reason and len(brief.media.segments) >= SEGMENTS_MAX:
            reason = ADD_TOO_MANY_BLOCKS_TEXT
        # the recipe `add_part` reads the tracks from: the one asked for, else this one
        asked = brief.media.model_copy(
            update={"derived_from_brief_id": brief.media.derived_from_brief_id or clip.brief_id}
        )
        on_tracks = self._with_asked_tracks(tenant_id, brief.model_copy(update={"media": asked}))
        return AddPartOffer(
            clip_revision=clip.revision, reason=reason, on_tracks=on_tracks is not None
        )

    def add_part(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        clip_id: UUID,
        entry: VideoPartPlan,
        position: int,
        transition_in: EffectUse | None = None,
        text_layers: Sequence[VideoTextLayer] | None = None,
        effects: Sequence[EffectUse] | None = None,
        request_key: UUID | None = None,
        expected_revision: int | None = None,
    ) -> UUID:
        """«Agregar → Parte con IA» on a made Clip («Por aprobar»): ONE new AI part (`entry`,
        a `VideoPartPlan` as the editor sends it) at `position` on the timeline (from 0)
        with its join `transition_in`, and a new version of the Clip that waits for it and
        then plays it, every other part reused as it is. 1 vista previa (what creating it
        charges, `weight_for`), all or nothing with the Clip's own charge row, and the
        Clip's assembly counts in today's local cap (§13.5). The texts and effects move
        with the timeline (`with_block_added`; given ones are kept as sent). The new
        part's id. `request_key`: the same tap again returns that part, nothing written
        or dispatched. `expected_revision`: the Clip's version the owner's `position` was
        chosen on (`AddPartOffer.clip_revision`); another one now is `clip_moved`.

        Refused with nothing written nor paid: the switch is off; the Clip is approved
        (`clip_approved`), failed, scheduled or published, not made yet, or something of
        it is being made (`clip_busy`); a Clip a part cannot go into
        (`ai_part_outside_clip`); 6 AI children already with its scenes, or no place
        left (`too_many_ai_children`, `no_place_left`), more than 8 blocks or 60 s
        (`RecipeRefused`); a part with nothing to make it from, a photo that is not the
        business's; «Sigue a la anterior» without the AI part right before it on the
        timeline, or from another moment of the reel (the rules of «Rehacer»,
        `extend_problem`); `PartsExtendUnavailable`, `PartsSourceInvalid`,
        `PartsOverBudget`, `LocalDailyCapReached`, `NotEnoughCreations`; or the Clip moved
        meanwhile (`clip_moved`)."""
        from qualify_api.creative.clip_ai_parts import (  # noqa: PLC0415
            NEEDS_DESCRIPTION_CODE,
            PlannedPart,
            child_brief,
            part_references,
        )
        from qualify_api.creative.creations import PreviewCharge, summed_price  # noqa: PLC0415
        from qualify_api.creative.local_cap import check_local_daily_cap  # noqa: PLC0415
        from qualify_api.creative.part_extend import extend_available  # noqa: PLC0415
        from qualify_api.creative.parts import (  # noqa: PLC0415
            PartBefore,
            PartsExtendUnavailable,
            PartsOverBudget,
            PartsService,
            check_split_parts_for_tenant,
        )
        from qualify_api.creative.service import (  # noqa: PLC0415
            BRAND_APPLIED_PIPELINE_VERSION,
            PIPELINE_VERSION,
            DuplicateDraftRequest,
        )
        from qualify_api.creative.video_pipeline.recipe import (  # noqa: PLC0415
            RecipeRefused,
            refuse_unbuilt_recipe,
            validate_brief_recipe,
        )

        # 1. the switch, the queue, the same tap again, then the Clip as it is now
        self._refuse_if_off()
        self._refuse_without_queue()
        repo = self._content.repository
        if request_key is not None:
            earlier = self._added_before(tenant_id, clip_id, request_key)
            if earlier is not None:
                return earlier
        clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
        if clip is None or clip.parent_draft_id is not None:
            raise UnknownDraft(str(clip_id))
        current = repo.get_brief(tenant_id=tenant_id, brief_id=clip.brief_id)
        if current is None or current.kind is not ContentKind.CLIP:
            raise UnknownDraft(str(clip_id))
        if clip.status == APPROVED:
            raise ClipAiPartsRefused("clip_approved", CLIP_APPROVED_TEXT)
        self._refuse_unless_made(clip, current)
        if self._is_postgres():
            from qualify_shared.db.session import tenant_session  # noqa: PLC0415

            from qualify_api.creative.parts import refuse_if_parent_purged  # noqa: PLC0415

            with tenant_session(tenant_id) as session:
                refuse_if_parent_purged(session, clip_id)
        unavailable = self._add_unavailable(tenant_id, clip_id, current)
        if unavailable is not None:
            raise ClipAiPartsRefused("ai_part_outside_clip", ADD_UNAVAILABLE_TEXT, raw=unavailable)
        rows = self._parts.parts_of(tenant_id=tenant_id, clip_id=clip_id)
        if any(r.status == DRAFTING and not r.removed for r in rows):
            # a part being made again, or the finals of an approval: nothing changes now
            raise ClipAiPartsRefused("clip_busy", CLIP_BUSY_TEXT)
        places = self._child_places(tenant_id, clip_id)
        problem = self._place_problem(places, self._out_of_video(tenant_id, clip_id, current, rows))
        if problem is not None:
            raise ClipAiPartsRefused(*problem)
        # the owner's screen showed another timeline (the Clip moved meanwhile)
        if not 0 <= position <= len(current.media.segments):
            raise ClipAiPartsRefused("clip_moved", CLIP_MOVED_TEXT, raw=f"position {position}")
        if expected_revision is not None and expected_revision != clip.revision:
            raise ClipAiPartsRefused(
                "clip_moved", CLIP_MOVED_TEXT, raw=f"revision {expected_revision}"
            )
        slot = max((place for place, _ in places), default=0) + 1
        if len(current.media.segments) >= SEGMENTS_MAX:
            raise ClipAiPartsRefused("too_many_blocks", ADD_TOO_MANY_BLOCKS_TEXT)

        # 2. the part: what it is made from, its files, its mode, the recipe with it
        if not entry.description.strip() and entry.analysis_id is None:
            raise ClipAiPartsRefused(
                NEEDS_DESCRIPTION_CODE, ADD_NEEDS_DESCRIPTION_TEXT, block=position
            )
        if "describe_it" in entry.notices and not entry.description.strip():
            raise ClipAiPartsRefused(
                NEEDS_DESCRIPTION_CODE, ADD_NEEDS_DESCRIPTION_TEXT, block=position
            )
        self._refuse_foreign_photos(
            tenant_id, PartChanges(photo_keys=tuple(entry.clip_image_keys or ()))
        )
        fresh = with_block_added(
            current,
            entry,
            position,
            origin=clip.brief_id,
            transition_in=transition_in,
            text_layers=text_layers,
            effects=effects,
        )
        problems = validate_brief_recipe(fresh, tenant_id=tenant_id)
        if entry.mode == "extend":
            # «Sigue a la anterior» is checked below with the rules of «Rehacer»: the block
            # right before is a stretch of the part it continues, never the owner's media
            problems = tuple(p for p in problems if p.code not in _EXTEND_CODES)
        if problems:
            raise RecipeRefused(problems)
        # the recipe as the owner sees it: the 8 blocks, the 60 s, the joins
        refuse_unbuilt_recipe(virtual_brief(fresh, tenant_id), tenant_id=tenant_id)
        split = [entry]
        previous: VideoPartPlan | None = None
        if entry.mode == "extend":
            if not extend_available():
                raise PartsExtendUnavailable()
            previous = self._plan_right_before(
                tenant_id, clip_id, current, rows, position, places=places, slot=slot
            )
            refused = extend_problem(entry, previous)
            if refused is not None:
                raise ClipAiPartsRefused(*refused, block=position)
            assert previous is not None
            split = [previous, entry]
        check_split_parts_for_tenant(tenant_id=tenant_id, parts=split)
        planned = PlannedPart(position, 0, slot, fresh.media.ai_parts[0])
        on_tracks = self._with_asked_tracks(tenant_id, fresh)
        if on_tracks is None:
            made = child_brief(fresh, planned)
        else:
            # m-25142725 + m-25142982: a Clip asked on the reference tracks — the new part
            # takes the tracks' items under its block (`part_references`), as «Crear» gave
            # each part, recorded on `PartRef.references` with the Pinterest origins of
            # the photos it took; it never inherits the Clip's tracks (version 0). Over
            # its model's caps: `RecipeRefused`, before anything is written. Files of its
            # own on the entry would be dropped for the tracks' (review of the merge):
            # refused instead, as «Crear» refuses them on the tracks
            # (`references_and_old_fields`) — the reel window of «Igual al original» aside
            if (
                entry.clip_image_keys
                or entry.clip_audio_keys
                or (entry.clip_video_keys and entry.mode != "edit")
            ):
                raise ClipAiPartsRefused(
                    "references_and_old_fields", ADD_ON_TRACKS_TEXT, block=position
                )
            made = child_brief(on_tracks, planned, part_references(on_tracks, 0))
        part = made.media.part
        if part is not None and part.extend_own is not None:
            # it continues the AI part before it, never the stretch that plays it
            made = made.model_copy(
                update={
                    "media": made.media.model_copy(
                        update={"part": part.model_copy(update={"extend_own": None})}
                    )
                }
            )
        stamped, voice_version, pipeline_version = self._content.prepare_new_generation(
            tenant_id=tenant_id, brand_id=clip.brand_id, brief=made
        )
        if stamped.media.part is None or stamped.media.part.index != slot:
            raise RuntimeError("an AI part's place was lost while being prepared")

        # 3. money and limits, all before any write
        budget = repo.budget_state(tenant_id=tenant_id, brand_id=clip.brand_id)
        if budget is not None and budget.hard_stop:
            estimate = PartsService(self._content).estimated_usd(
                [stamped],
                before={slot: PartBefore(previous, made=True)} if previous else None,
            )
            if estimate > budget.remaining_usd:
                raise PartsOverBudget(estimated_usd=estimate, remaining_usd=budget.remaining_usd)
        check_local_daily_cap(repo, tenant_id=tenant_id)
        part_price = weight_for(stamped)
        clip_price = weight_for(current, redo=True)
        version = getattr(
            getattr(self._content, "_media", None),
            "new_generation_pipeline_version",
            PIPELINE_VERSION,
        )
        insert = self._bare_insert()

        def write() -> list[UUID]:
            if request_key is not None:
                existing = repo.draft_id_for_request(tenant_id=tenant_id, request_key=request_key)
                if existing is not None:
                    raise DuplicateDraftRequest(existing)
            self._fence_clip(tenant_id, clip)
            if self._child_places(tenant_id, clip_id) != places:
                raise ClipAiPartsRefused("clip_moved", CLIP_MOVED_TEXT, raw="children")
            check_local_daily_cap(repo, tenant_id=tenant_id)  # again, under the lock
            creations = self._content.creations
            charges = [
                PreviewCharge(draft_id=clip_id, revision=clip.revision + 1, price=clip_price)
            ]
            if creations is not None:
                # all or nothing, before any row: the part's vista previa and the Clip's row
                short = creations.balance(tenant_id=tenant_id, brand_id=clip.brand_id).shortfall(
                    summed_price(
                        [
                            PreviewCharge(draft_id=UUID(int=0), revision=1, price=part_price),
                            *charges,
                        ]
                    )
                )
                if short is not None:
                    raise short
            part_id = insert(
                tenant_id=tenant_id,
                user_id=user_id,
                brief=stamped,
                voice_profile_version=voice_version,
                pipeline_version=pipeline_version,
                request_key=request_key,
                parent_draft_id=clip_id,
                part_index=slot,
            )
            if creations is not None:
                creations.charge_many(
                    tenant_id=tenant_id,
                    brand_id=clip.brand_id,
                    charges=[
                        PreviewCharge(draft_id=part_id, revision=1, price=part_price),
                        *charges,
                    ],
                )
            repo.replace_brief(
                tenant_id=tenant_id,
                draft_id=clip_id,
                user_id=user_id,
                # m-25388633: the version with the new part keeps the text shown
                brief=with_owner_rebuild(fresh, clip.revision + 1, previous_brief_id=clip.brief_id),
            )
            if version == BRAND_APPLIED_PIPELINE_VERSION:
                repo.bump_revision(tenant_id=tenant_id, draft_id=clip_id, pipeline_version=version)
            else:
                repo.bump_revision(tenant_id=tenant_id, draft_id=clip_id)
            status = clip.status
            if status == GENERATED:
                status = apply_transition(status, DraftTrigger.REJECT)
            repo.update_status(
                tenant_id=tenant_id,
                draft_id=clip_id,
                new_status=apply_transition(status, DraftTrigger.REGENERATE),
                failure_reason=None,
            )
            # the part first, then the Clip (it waits for it)
            return [part_id, clip_id]

        try:
            ids = self._write_and_dispatch(tenant_id, write)
        except DuplicateDraftRequest as duplicate:
            return duplicate.draft_id
        logger.info("clip %s: AI part %s added by its owner at block %d", clip_id, ids[0], position)
        return ids[0]

    def _with_asked_tracks(self, tenant_id: UUID, fresh: ContentBrief) -> ContentBrief | None:
        """`fresh` (a made Clip's recipe with the new block) with the reference tracks of
        the brief its owner asked for (`derived_from_brief_id`: the assembly drops them,
        `without_tracks`) and their Pinterest origins — only to work out what the new part
        takes from them, never stored. The tracks' times are read on the timeline the
        owner sees now. None for a Clip asked without tracks (version 0)."""
        origin = fresh.media.derived_from_brief_id
        if origin is None:
            return None
        asked = self._content.repository.get_brief(tenant_id=tenant_id, brief_id=origin)
        if asked is None or asked.media.references_version < 1:
            return None
        pins = {p.image_key: p for p in (*asked.media.source_pins, *fresh.media.source_pins)}
        return fresh.model_copy(
            update={
                "media": fresh.media.model_copy(
                    update={
                        "clip_references": asked.media.clip_references,
                        "references_version": asked.media.references_version,
                        "source_pins": tuple(pins.values()),
                    }
                )
            }
        )

    def _added_before(self, tenant_id: UUID, clip_id: UUID, request_key: UUID) -> UUID | None:
        """The part an earlier tap with `request_key` added to this Clip, None for none.
        A key of another request is a caller's bug (`ValueError`)."""
        repo = self._content.repository
        existing = repo.draft_id_for_request(tenant_id=tenant_id, request_key=request_key)
        if existing is None:
            return None
        record = repo.get_draft(tenant_id=tenant_id, draft_id=existing)
        if record is None or record.parent_draft_id != clip_id:
            raise ValueError("request_key belongs to another request")
        return existing

    def _add_unavailable(self, tenant_id: UUID, clip_id: UUID, brief: ContentBrief) -> str | None:
        """Why no AI part can go into this Clip (for the log), None when one can: a
        vertical `local` Clip made of the owner's blocks and its own AI parts — never
        one with character scenes (their children and charges are not an AI part's) or
        still waiting for its avatars, nor a part of a video by parts. m-25354788 (ADR 50
        §14): a Clip made with avatars takes one — its avatar blocks are its own."""
        from qualify_creative.enums import ContentFormat  # noqa: PLC0415

        from qualify_api.creative.video_pipeline.local import is_local_recipe  # noqa: PLC0415

        media = brief.media
        if media.part is not None or not is_local_recipe(brief):
            return "not a local Clip"
        if brief.format is not ContentFormat.REELS_9_16:
            return f"clip format {brief.format.value}"
        if media.character_scenes or media.clip_avatar_block:
            return "a Clip with scenes"
        if media.clip_avatar_plan:
            return "a Clip still waiting for its avatars"
        if has_ai_part_blocks(brief):
            return "a Clip still waiting for its parts"
        keys = [
            s.key
            for s in media.segments
            if s.kind == "video" and is_generated_file(tenant_id, s.key)
        ]
        played = self._parts.played(tenant_id=tenant_id, clip_id=clip_id, keys=keys) if keys else {}
        # the Clip's own avatar blocks (ADR 50 §14) are not foreign generated files
        rest = [key for key in keys if key not in played]
        avatars = self._store.generated_sources(tenant_id=tenant_id, keys=rest) if rest else {}
        if any(
            key not in avatars or not avatars[key].block or avatars[key].clip_id != clip_id
            for key in rest
        ):
            return "a Clip that plays generated files other than its AI parts"
        return None

    def _child_places(self, tenant_id: UUID, clip_id: UUID) -> tuple[tuple[int, bool], ...]:
        """Every child of the Clip — its AI parts and any other child (a scene, an avatar
        block) — as `(part_index, removed)`, by place: the places 1-6 they share."""
        if self._is_postgres():
            from qualify_shared.db.session import tenant_session  # noqa: PLC0415
            from sqlalchemy import text  # noqa: PLC0415

            with tenant_session(tenant_id) as session:
                found = session.execute(
                    text("""
                    SELECT part_index, part_removed_at IS NOT NULL AS removed
                    FROM content_drafts WHERE parent_draft_id = :c
                    ORDER BY part_index
                """),
                    {"c": clip_id},
                ).all()
            return tuple((int(row.part_index), bool(row.removed)) for row in found)
        repo = self._content.repository
        parents = getattr(repo, "parents", {})
        removed = getattr(repo, "removed", set())
        return tuple(
            sorted(
                (slot, draft_id in removed)
                for draft_id, (parent, slot) in parents.items()
                if parent == clip_id
            )
        )

    def _out_of_video(
        self, tenant_id: UUID, clip_id: UUID, brief: ContentBrief, rows: Sequence[AiPartRow]
    ) -> frozenset[int]:
        """The places of the made Clip's AI parts that failed and that it does not play —
        an added part whose owner's time ran out (the Clip was assembled without it):
        they hold no part of the 6 in the video (review of m-25142982), though they keep
        their place."""
        played = set(self._played(tenant_id, clip_id, brief).values())
        return frozenset(r.slot for r in rows if part_state(r) == "failed" and r.id not in played)

    @staticmethod
    def _place_problem(
        places: Sequence[tuple[int, bool]], out_of_video: frozenset[int] = frozenset()
    ) -> tuple[str, str] | None:
        """`(code, owner text)` when no child can be added: 6 kept AI children already in
        the video (parts and scenes together, §13.2; `out_of_video` not counted), or every
        place 1-6 taken (a removed or left-out part keeps its place: its charges and
        versions stay). Pure."""
        from qualify_api.creative.video_pipeline.ai_parts import (  # noqa: PLC0415
            AI_CHILDREN_MAX,
        )

        kept = sum(1 for place, removed in places if not removed and place not in out_of_video)
        if kept >= AI_CHILDREN_MAX:
            return "too_many_ai_children", ADD_MAX_PARTS_TEXT
        if max((place for place, _ in places), default=0) >= AI_CHILDREN_MAX:
            return "no_place_left", NO_PLACE_LEFT_TEXT
        return None

    def _plan_right_before(
        self,
        tenant_id: UUID,
        clip_id: UUID,
        brief: ContentBrief,
        rows: Sequence[AiPartRow],
        position: int,
        *,
        places: Sequence[tuple[int, bool]],
        slot: int,
    ) -> VideoPartPlan | None:
        """For a part added at `position`: the plan of the AI part it would continue —
        the kept part with the highest place (the one `part_extend.pick_previous` gives
        the new, highest place), and ONLY when the block right before `position` plays
        that part's file (the rule of «Rehacer», review of m-25129407). Review of
        m-25142982: that part is made now (a failed «Rehacer» leaves nothing the producer
        continues: `pick_previous` would wait for ever), and it IS the kept child right
        below the new place (`slot`) — no other child (a scene, an avatar block) between.
        None otherwise."""
        kept = [r for r in rows if not r.removed]
        if position == 0 or not kept:
            return None
        previous = max(kept, key=lambda r: r.slot)
        if part_state(previous) != "ready":
            return None
        below = [place for place, removed in places if not removed and place < slot]
        if not below or max(below) != previous.slot:
            return None
        before = brief.media.segments[position - 1]
        if self._played(tenant_id, clip_id, brief).get(before.key) != previous.id:
            return None
        repo = self._content.repository
        record = repo.get_draft(tenant_id=tenant_id, draft_id=previous.id)
        made = (
            None
            if record is None
            else repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        )
        if made is None or made.media.part is None:
            return None
        return _plan_of(made)

    def _fence_clip(
        self, tenant_id: UUID, clip: DraftRecord, *, moved_text: str = CLIP_MOVED_TEXT
    ) -> None:
        """Inside the write: the Clip's fence (its calendar events, then its row: a
        publication, a scheduled or purged Clip refuse), read again — the status, revision
        and brief as read, else `clip_moved`."""
        if self._is_postgres():
            from qualify_shared.db.session import tenant_session  # noqa: PLC0415
            from sqlalchemy import text  # noqa: PLC0415

            from qualify_api.creative.parts import lock_parent_for_part_change  # noqa: PLC0415

            with tenant_session(tenant_id) as session:
                lock_parent_for_part_change(session, clip.id)
                row = session.execute(
                    text("SELECT status, revision, brief_id FROM content_drafts WHERE id = :c"),
                    {"c": clip.id},
                ).first()
            now = None if row is None else (str(row.status), int(row.revision), row.brief_id)
        else:
            record = self._content.repository.get_draft(tenant_id=tenant_id, draft_id=clip.id)
            now = None if record is None else (record.status, record.revision, record.brief_id)
        if now != (clip.status, clip.revision, clip.brief_id):
            raise ClipAiPartsRefused("clip_moved", moved_text, raw="clip")

    # -- the common path -----------------------------------------------------------------

    def _remake(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        clip_id: UUID,
        part_id: UUID,
        build: Callable[[_Seen], ContentBrief | None],
        phases: Sequence[Phase],
    ) -> UUID:
        """A part made again (`build`: its new brief, None = as it is), and on a made Clip
        the Clip's new version that waits for it — every check before any write, then ONE
        transaction (module docstring)."""
        from qualify_api.creative.creations import PreviewCharge, summed_price  # noqa: PLC0415
        from qualify_api.creative.local_cap import check_local_daily_cap  # noqa: PLC0415
        from qualify_api.creative.part_extend import extend_available  # noqa: PLC0415
        from qualify_api.creative.parts import (  # noqa: PLC0415
            PartBefore,
            PartsExtendUnavailable,
            PartsOverBudget,
            PartsService,
        )

        self._refuse_if_off()
        self._refuse_without_queue()
        seen = self._read(tenant_id, clip_id, part_id)
        if seen.row.removed:
            raise ClipAiPartsRefused("part_not_in_video", PART_NOT_IN_VIDEO_TEXT)
        if seen.row.status == DRAFTING:
            return part_id  # already being made again (a double tap, another tab)
        if seen.phase not in phases:
            raise ClipAiPartsRefused(
                *(
                    ("clip_not_waiting", CLIP_NOT_WAITING_TEXT)
                    if seen.phase == "made"
                    else ("clip_busy", CLIP_BUSY_TEXT)
                )
            )
        made = seen.phase == "made"
        if not made:
            _refuse_unless_waited(seen)
        state = part_state(seen.row)
        if not made and state != "failed":
            raise ClipAiPartsRefused("part_not_failed", PART_NOT_FAILED_TEXT)
        if made:
            # `failed`: a version made again that did not come out (its previous file is
            # still in the video) — it can be made again too (review of m-25129407)
            if state not in ("ready", "failed"):
                raise ClipAiPartsRefused("part_not_ready", PART_NOT_READY_TEXT)
            if not self._plays(tenant_id, seen):
                raise ClipAiPartsRefused("part_not_in_video", PART_NOT_IN_VIDEO_TEXT)
        fresh = build(seen)
        pipeline_version: str | None = None
        if fresh is not None:
            fresh, _voice, pipeline_version = self._content.prepare_new_generation(
                tenant_id=tenant_id, brand_id=seen.clip.brand_id, brief=fresh
            )
            if fresh.media.part is None or fresh.media.part.index != seen.row.slot:
                raise RuntimeError("a part's place was lost while being prepared")
        priced = fresh or seen.child_brief
        part = priced.media.part
        assert part is not None
        if part.mode == "extend" and not extend_available():
            raise PartsExtendUnavailable()
        repo = self._content.repository
        budget = repo.budget_state(tenant_id=tenant_id, brand_id=seen.clip.brand_id)
        if budget is not None and budget.hard_stop:
            continued: dict[int, PartBefore] = {}
            if part.mode == "extend" and part.extend_own is None:
                # the kept AI part right before it: its file is the one continued
                kept = [r for r in seen.rows if not r.removed and r.slot < seen.row.slot]
                if kept:
                    previous_row = max(kept, key=lambda r: r.slot)
                    record = repo.get_draft(tenant_id=tenant_id, draft_id=previous_row.id)
                    previous_brief = (
                        None
                        if record is None
                        else repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
                    )
                    if previous_brief is not None and previous_brief.media.part is not None:
                        continued[part.index] = PartBefore(previous_brief.media.part, made=True)
            estimate = PartsService(self._content).estimated_usd([priced], before=continued)
            if estimate > budget.remaining_usd:
                raise PartsOverBudget(estimated_usd=estimate, remaining_usd=budget.remaining_usd)
        if made:
            # the owner's tap assembles the Clip again: one local build of today (§13.5)
            check_local_daily_cap(repo, tenant_id=tenant_id)
        from qualify_api.creative.service import (  # noqa: PLC0415
            BRAND_APPLIED_PIPELINE_VERSION,
            PIPELINE_VERSION,
        )

        part_price = weight_for(priced)
        clip_price = weight_for(seen.brief, redo=True) if made else None
        # the Clip's next version is stamped as `_new_version` stamps one
        version = getattr(
            getattr(self._content, "_media", None),
            "new_generation_pipeline_version",
            PIPELINE_VERSION,
        )

        def write() -> list[UUID]:
            if not self._fence(tenant_id, seen):
                return []  # made again meanwhile (another tab): nothing more
            if made:
                check_local_daily_cap(repo, tenant_id=tenant_id)  # again, under the lock
            self._retire_final(tenant_id, seen)  # before anything is charged
            creations = self._content.creations
            if creations is not None:
                charges = [
                    PreviewCharge(
                        draft_id=part_id, revision=seen.child.revision + 1, price=part_price
                    )
                ]
                if clip_price is not None:
                    charges.append(
                        PreviewCharge(
                            draft_id=clip_id, revision=seen.clip.revision + 1, price=clip_price
                        )
                    )
                # all or nothing, the first write: refused, nothing else is written
                short = creations.balance(
                    tenant_id=tenant_id, brand_id=seen.clip.brand_id
                ).shortfall(summed_price(charges))
                if short is not None:
                    raise short
                creations.charge_many(
                    tenant_id=tenant_id, brand_id=seen.clip.brand_id, charges=charges
                )
            self._restart_part(tenant_id, user_id, seen, fresh, pipeline_version)
            if not made:
                self._touch_clip(tenant_id, user_id, seen)
                return [part_id]
            status = seen.clip.status
            if status == GENERATED:
                status = apply_transition(status, DraftTrigger.REJECT)
            # m-25388633: the version that plays the part made again keeps the text shown
            media = seen.brief.media
            derived = seen.brief.model_copy(
                update={
                    "media": media.model_copy(
                        update={
                            "derived_from_brief_id": media.derived_from_brief_id
                            or seen.clip.brief_id
                        }
                    )
                }
            )
            repo.replace_brief(
                tenant_id=tenant_id,
                draft_id=clip_id,
                user_id=user_id,
                # m-25400724: what «Cancelar» gives back to the Clip
                brief=with_owner_rebuild(
                    derived, seen.clip.revision + 1, previous_brief_id=seen.clip.brief_id
                ),
            )
            if version == BRAND_APPLIED_PIPELINE_VERSION:
                repo.bump_revision(tenant_id=tenant_id, draft_id=clip_id, pipeline_version=version)
            else:
                repo.bump_revision(tenant_id=tenant_id, draft_id=clip_id)
            repo.update_status(
                tenant_id=tenant_id,
                draft_id=clip_id,
                new_status=apply_transition(status, DraftTrigger.REGENERATE),
                failure_reason=None,
            )
            return [part_id, clip_id]

        self._write_and_dispatch(tenant_id, write)
        logger.info("clip %s: AI part %s asked for again (%s)", clip_id, part_id, seen.phase)
        return part_id

    def _read(self, tenant_id: UUID, clip_id: UUID, part_id: UUID) -> _Seen:
        """The Clip, its brief, the part and every part row as they are now. `UnknownDraft`
        for no such Clip or part of this business (RLS). Refused (nothing written): a Clip
        that failed, is scheduled or published."""
        repo = self._content.repository
        clip = repo.get_draft(tenant_id=tenant_id, draft_id=clip_id)
        if clip is None or clip.parent_draft_id is not None:
            raise UnknownDraft(str(clip_id))
        brief = repo.get_brief(tenant_id=tenant_id, brief_id=clip.brief_id)
        if brief is None or brief.kind is not ContentKind.CLIP:
            raise UnknownDraft(str(clip_id))
        rows = self._parts.parts_of(tenant_id=tenant_id, clip_id=clip_id)
        row = next((r for r in rows if r.id == part_id), None)
        child = repo.get_draft(tenant_id=tenant_id, draft_id=part_id)
        child_brief = (
            None if child is None else repo.get_brief(tenant_id=tenant_id, brief_id=child.brief_id)
        )
        if row is None or child is None or child_brief is None or child_brief.media.part is None:
            raise UnknownDraft(f"{clip_id}/{part_id}")
        if clip.status == FAILED:
            raise ClipAiPartsRefused("clip_failed", CLIP_FAILED_TEXT)
        if clip.status in (STAGED, PUBLISHED):
            raise PartChangeRefused(PART_SCHEDULED_TEXT)
        phase: Phase
        if clip.status == DRAFTING and has_ai_part_blocks(brief):
            phase = "waiting"
        elif clip.status in _MADE:
            phase = "made"
        else:
            # being assembled, or waiting for a part made again, or approved (PR 4)
            phase = "busy"
        return _Seen(clip, brief, phase, row, rows, child, child_brief)

    def _refuse_unless_made(self, clip: DraftRecord, brief: ContentBrief) -> None:
        if clip.status in _MADE:
            return
        if clip.status == FAILED:
            raise ClipAiPartsRefused("clip_failed", CLIP_FAILED_TEXT)
        if clip.status in (STAGED, PUBLISHED):
            raise PartChangeRefused(PART_SCHEDULED_TEXT)
        if clip.status == DRAFTING and has_ai_part_blocks(brief):
            raise ClipAiPartsRefused("clip_not_made", CLIP_BUSY_TEXT)
        raise ClipAiPartsRefused("clip_busy", CLIP_BUSY_TEXT)

    @staticmethod
    def _refuse_without_queue() -> None:
        """m-25205601: with the generation queue off (or a malformed switch) a part made again,
        or added, would be charged and generated in a thread of the screen's process —
        refused before any lock, write or charge."""
        from qualify_api.creative.queue_dispatch import (  # noqa: PLC0415
            QUEUE_OFF_TEXT,
            queue_on_or_off,
        )

        if not queue_on_or_off():
            raise ClipAiPartsRefused("queue_off", QUEUE_OFF_TEXT, raw="the queue is off")

    def _refuse_if_off(self) -> None:
        from qualify_api.creative.video_pipeline.ai_parts import clip_ai_parts_on  # noqa: PLC0415

        if not clip_ai_parts_on():
            raise ClipAiPartsRefused("switched_off", SWITCHED_OFF_TEXT)

    def _refuse_foreign_photos(self, tenant_id: UUID, changes: PartChanges | None) -> None:
        from qualify_api.creative.media import owned_by  # noqa: PLC0415

        if changes is None or changes.photo_keys is None:
            return
        if any(not owned_by(tenant_id, key) for key in changes.photo_keys):
            raise ClipAiPartsRefused("ai_part_file_not_owned", PHOTO_NOT_OWNED_TEXT)

    def _previous_plan(self, tenant_id: UUID, seen: _Seen) -> VideoPartPlan | None:
        """The plan of the kept AI part right before this one (the place «Sigue a la
        anterior» continues, `part_extend.pick_previous`) — and ONLY when that part's block is
        the one right before this part's block on the Clip's timeline (review of
        m-25129407: the contract's rule, `video_pipeline.ai_parts`; an own photo or video
        in between leaves nothing to continue). None otherwise."""
        before = [r for r in seen.rows if r.slot < seen.row.slot and not r.removed]
        if not before:
            return None
        previous = max(before, key=lambda r: r.slot)
        if self._block_before(tenant_id, seen) != previous.id:
            return None
        repo = self._content.repository
        record = repo.get_draft(tenant_id=tenant_id, draft_id=previous.id)
        brief = (
            None
            if record is None
            else repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        )
        if brief is None or brief.media.part is None:
            return None
        return _plan_of(brief)

    def _block_before(self, tenant_id: UUID, seen: _Seen) -> UUID | None:
        """The AI part whose block plays right before this part's block on the timeline
        as it will be assembled (a waiting Clip: its recipe without the removed parts'
        blocks; a made one: the files it plays), None when it is the owner's own media or
        nothing."""
        if seen.phase == "waiting":
            removed = frozenset(r.slot for r in seen.rows if r.removed)
            slots = entry_slots(seen.brief, seen.rows, made=seen.made)
            by_slot = {r.slot: r.id for r in seen.rows}
            # m-25142982: a made Clip waiting for a part its owner added plays its other
            # parts as stretches of their files
            played = self._played(tenant_id, seen.clip.id, seen.brief)
            owners = [
                played.get(s.key)
                if s.ai_part_at is None
                else by_slot.get(slots.get(s.ai_part_at, 0))
                for s in kept_brief(seen.brief, removed, seen.rows, made=seen.made).media.segments
            ]
        else:
            played = self._played(tenant_id, seen.clip.id, seen.brief)
            owners = [played.get(s.key) for s in seen.brief.media.segments]
        at = next((i for i, owner in enumerate(owners) if owner == seen.row.id), None)
        if at is None or at == 0:
            return None
        return owners[at - 1]

    def _follows_old_version(
        self, tenant_id: UUID, row: AiPartRow, rows: Sequence[AiPartRow]
    ) -> bool:
        """A made «Sigue a la anterior» part whose made previous part no longer shows the
        file it continued (`part_extend.extend_is_stale`, the rule of «Video por partes»):
        that part was redone after it. False while either is being made, failed or
        removed, and for any other mode — so redoing it, or another mode, clears it."""
        from qualify_api.creative.part_extend import (  # noqa: PLC0415
            continued_key,
            extend_is_stale,
            source_key,
        )

        if row.mode != "extend" or part_state(row) != "ready":
            return False
        before = [r for r in rows if r.slot < row.slot and not r.removed]
        if not before:
            return False
        previous = max(before, key=lambda r: r.slot)
        if part_state(previous) != "ready":
            return False
        own = self._parts.part_video(tenant_id=tenant_id, part_id=row.id)
        prev = self._parts.part_video(tenant_id=tenant_id, part_id=previous.id)
        if own is None or prev is None:
            return False
        return extend_is_stale(
            continued=continued_key(own.params),
            previous_source=source_key(prev.params),
            own_made_at=_made_at(own.params),
            previous_made_at=_made_at(prev.params),
        )

    def _played(self, tenant_id: UUID, clip_id: UUID, brief: ContentBrief) -> dict[str, UUID]:
        """The files of the Clip's AI parts its recipe plays → their part."""
        keys = [
            s.key
            for s in brief.media.segments
            if s.kind == "video" and is_generated_file(tenant_id, s.key)
        ]
        if not keys:
            return {}
        return self._parts.played(tenant_id=tenant_id, clip_id=clip_id, keys=keys)

    def _plays(self, tenant_id: UUID, seen: _Seen) -> bool:
        """Whether the made Clip's recipe plays a file of this part."""
        return seen.row.id in self._played(tenant_id, seen.clip.id, seen.brief).values()

    def _in_mode(self, seen: _Seen, mode: str) -> ContentBrief:
        """The part's new brief in `mode`: same description, cuts, length, trim and photos
        (the owner may have changed them), its child of the Clip as `child_brief` builds
        it, chosen by the owner (`mode_changed_by_owner`)."""
        from qualify_api.creative.parts import _child_brief  # noqa: PLC0415

        part = seen.child_brief.media.part
        assert part is not None
        entry = VideoPartPlan.model_validate(
            {
                **part.model_dump(exclude={"index", "extend_own"}),
                "mode": mode,
                "mode_changed_by_owner": True,
            }
        )
        # m-25142725: a part that took references from the tracks keeps only what its new
        # mode uses, and never carries the Clip's tracks
        old = seen.child_brief.media
        on_tracks = bool(part.references) or seen.brief.media.references_version >= 1
        taken: tuple[ClipReference, ...] = ()
        if on_tracks:
            entry, taken = entry_in_mode(part, entry)
        photos = set(entry.clip_image_keys or ()) & set(old.clip_image_keys)
        parent = without_tracks(
            seen.brief.model_copy(
                update={"media": seen.brief.media.model_copy(update={"ai_parts": ()})}
            ),
            photos=photos,
        )
        made = _child_brief(parent, entry, seen.row.slot, None)
        media: dict[str, Any] = {
            **made.media.model_dump(),
            "ai_parts": (),
            "clip_image_keys": old.clip_image_keys,
            "clip_image_roles": old.clip_image_roles,
        }
        if on_tracks:
            # the Pinterest origins the part had, for the photos it keeps (another
            # part's track photo never comes with them)
            media["source_pins"] = [
                p.model_dump() for p in old.source_pins if p.image_key in old.clip_image_keys
            ] + [
                p.model_dump()
                for p in made.media.source_pins
                if p.image_key not in {*old.clip_image_keys, *made.media.clip_image_keys}
            ]
        if taken and media["part"] is not None:
            media["part"] = {**media["part"], "references": [r.model_dump() for r in taken]}
        return ContentBrief.model_validate({**made.model_dump(), "media": media})

    # -- writes, inside `_write_and_dispatch` ----------------------------------------------

    def _fence(self, tenant_id: UUID, seen: _Seen) -> bool:
        """The Clip's fence, then the part's row, read again: the Clip as read (status,
        revision, brief) or `clip_moved`; the part as read — False when it is being made
        already (nothing more to do), `clip_moved` when it changed any other way."""
        if self._is_postgres():
            from qualify_shared.db.session import tenant_session  # noqa: PLC0415
            from sqlalchemy import text  # noqa: PLC0415

            from qualify_api.creative.parts import (  # noqa: PLC0415
                lock_finals,
                lock_parent_for_part_change,
            )

            with tenant_session(tenant_id) as session:
                lock_parent_for_part_change(session, seen.clip.id)
                # m-25460059: the part's final runs and jobs BEFORE its row, the order of
                # `part_changing` and of the worker
                lock_finals(session, seen.row.id)
                clip = session.execute(
                    text("SELECT status, revision, brief_id FROM content_drafts WHERE id = :c"),
                    {"c": seen.clip.id},
                ).first()
                part = session.execute(
                    text("""
                    SELECT status, revision, part_removed_at IS NOT NULL AS removed,
                           media_purged_at IS NOT NULL AS purged
                    FROM content_drafts WHERE id = :p AND parent_draft_id = :c FOR UPDATE
                """),
                    {"p": seen.row.id, "c": seen.clip.id},
                ).first()
            clip_now = (
                None if clip is None else (str(clip.status), int(clip.revision), clip.brief_id)
            )
            if part is not None and part.purged:
                raise PartChangeRefused(PURGED_PARENT_TEXT)
            part_now = (
                None if part is None else (str(part.status), int(part.revision), part.removed)
            )
        else:
            repo = self._content.repository
            clip_row = repo.get_draft(tenant_id=tenant_id, draft_id=seen.clip.id)
            part_row = repo.get_draft(tenant_id=tenant_id, draft_id=seen.row.id)
            removed = getattr(repo, "removed", set())
            clip_now = (
                None
                if clip_row is None
                else (clip_row.status, clip_row.revision, clip_row.brief_id)
            )
            part_now = (
                None
                if part_row is None
                else (part_row.status, part_row.revision, seen.row.id in removed)
            )
        if clip_now != (seen.clip.status, seen.clip.revision, seen.clip.brief_id):
            raise ClipAiPartsRefused("clip_moved", CLIP_MOVED_TEXT, raw="clip")
        if part_now is not None and part_now[0] == DRAFTING and not part_now[2]:
            return False
        if part_now != (seen.child.status, seen.child.revision, seen.row.removed):
            raise ClipAiPartsRefused("clip_moved", CLIP_MOVED_TEXT, raw="part")
        return True

    def _fence_row(self, tenant_id: UUID, clip_id: UUID, row: AiPartRow) -> None:
        """Lock another part's row (the follower of a removed one), read it again and
        refuse when the provider was asked for it, or it was started again meanwhile."""
        if self._is_postgres():
            from qualify_shared.db.session import tenant_session  # noqa: PLC0415
            from sqlalchemy import text  # noqa: PLC0415

            with tenant_session(tenant_id) as session:
                session.execute(
                    text("SELECT 1 FROM content_drafts WHERE id = :p FOR UPDATE"), {"p": row.id}
                )
        rows = self._parts.parts_of(tenant_id=tenant_id, clip_id=clip_id)
        now = next((r for r in rows if r.id == row.id), None)
        if now is None or now.status != DRAFTING:
            return
        if now.asked or row.status != DRAFTING or now.revision != row.revision:
            raise PartChangeRefused(PART_NEXT_BEING_MADE_TEXT)

    def _take_run(self, tenant_id: UUID, row: AiPartRow) -> None:
        """m-25389771: take the preparation run of a part that waits from any worker
        holding it (its next write fails on the lost lease, so it cannot capture a request
        of the old brief) and wake it. Holds the run's row until the commit; a refusal
        later rolls all of it back."""
        if not self._is_postgres():
            return
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            take_run(session, row.id)

    def _refreeze_as_new(self, tenant_id: UUID, row: AiPartRow) -> None:
        """m-25389771: a part that waited already froze its inputs (step -1), and the
        worker replays those: the frozen brief becomes «Nueva» too. Only for a part the
        provider was never asked for."""
        if not self._is_postgres():
            return
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415

        with tenant_session(tenant_id) as session:
            refreeze_step(session, row.id, row.revision, _new_part_brief)

    def _retire_final(self, tenant_id: UUID, seen: _Seen) -> None:
        """m-25460059: a part still `approved` (its Clip went back to «Por aprobar») leaves
        behind the final of the version it replaces, as a video by parts does
        (`parts.retire_unmade_final`): queued or failed, withdrawn and its seconds given
        back; being made, refused with nothing written; made, untouched."""
        if seen.child.status != APPROVED or not self._is_postgres():
            return
        from qualify_shared.db.session import tenant_session  # noqa: PLC0415

        from qualify_api.creative.parts import (  # noqa: PLC0415
            PART_FINAL_IN_FLIGHT_TEXT,
            PartChangeRefused,
            retire_unmade_final,
        )

        try:
            with tenant_session(tenant_id) as session:
                retire_unmade_final(session, seen.row.id, "part_remade")
        except PartChangeRefused as refused:
            raise ClipAiPartsRefused("part_final_in_flight", PART_FINAL_IN_FLIGHT_TEXT) from refused

    def _restart_part(
        self,
        tenant_id: UUID,
        user_id: UUID,
        seen: _Seen,
        fresh: ContentBrief | None,
        pipeline_version: str | None,
    ) -> None:
        """The part's new revision in `drafting`: its new brief (when it changes), the
        revision (the version shown is kept in its versions), its status — a failed part
        through `PART_RETRY`, a made or approved one through reject and regenerate — and its last
        failure words cleared."""
        repo = self._content.repository
        status = seen.child.status
        if status == FAILED:
            new_status = apply_transition(status, DraftTrigger.PART_RETRY)
        else:
            if status in (GENERATED, APPROVED):
                status = apply_transition(status, DraftTrigger.REJECT)
            new_status = apply_transition(status, DraftTrigger.REGENERATE)
        if fresh is not None:
            repo.replace_brief(
                tenant_id=tenant_id, draft_id=seen.row.id, user_id=user_id, brief=fresh
            )
        if pipeline_version is not None and self._is_postgres():
            repo.bump_revision(
                tenant_id=tenant_id, draft_id=seen.row.id, pipeline_version=pipeline_version
            )
        else:
            repo.bump_revision(tenant_id=tenant_id, draft_id=seen.row.id)
        repo.update_status(
            tenant_id=tenant_id, draft_id=seen.row.id, new_status=new_status, failure_reason=None
        )
        self._clear_failure_detail(tenant_id, seen.row.id)

    def _touch_clip(self, tenant_id: UUID, user_id: UUID, seen: _Seen) -> None:
        """A waiting Clip after its owner chose: the same brief written again — so a pass
        of its own that read the parts before this choice cannot fail it or place its
        parts over it (its fence compares the brief) — and its run woken AFTER the commit,
        in a transaction of its own: the worker takes the run's row before the Clip's, so
        taking it here, after the Clip's, could deadlock (review of m-25129407)."""
        self._content.repository.replace_brief(
            tenant_id=tenant_id, draft_id=seen.clip.id, user_id=user_id, brief=seen.brief
        )
        if not self._is_postgres():
            return
        from qualify_shared.db.session import after_tenant_commit  # noqa: PLC0415

        part_id = seen.row.id

        def wake() -> None:
            # never in the way of the dispatches after it: without the wake the Clip
            # still retries by itself every 30 s
            try:
                self._wake_clip(tenant_id, part_id)
            except Exception:
                logger.exception("clip %s: waking it after the owner's choice", seen.clip.id)

        after_tenant_commit(tenant_id, wake)

    def _as_new(self, tenant_id: UUID, user_id: UUID, part_id: UUID) -> None:
        """A «Sigue a la anterior» whose part before it was removed made «Nueva» (a new
        brief, as `part_actions.PartRecovery._as_reference`): the versions it made keep
        theirs."""
        repo = self._content.repository
        record = repo.get_draft(tenant_id=tenant_id, draft_id=part_id)
        old = (
            None
            if record is None
            else repo.get_brief(tenant_id=tenant_id, brief_id=record.brief_id)
        )
        if old is None or old.media.part is None:
            raise UnknownDraft(str(part_id))
        repo.replace_brief(
            tenant_id=tenant_id, draft_id=part_id, user_id=user_id, brief=_new_part_brief(old)
        )


def _new_part_brief(old: ContentBrief) -> ContentBrief:
    """A part's brief made «Nueva»: it continues nothing. Pure."""
    assert old.media.part is not None
    return ContentBrief.model_validate(
        {
            **old.model_dump(),
            "media": {
                **old.media.model_dump(),
                "part": {
                    **old.media.part.model_dump(),
                    "mode": "reference",
                    "extend_own": None,
                    "follows_try": None,
                },
                "clip_reference_mode": CLIP_MODE_OF_PART["reference"],
                "clip_video_keys": (),
            },
        }
    )


def trim_problem(start_s: float, end_s: float, usable: float) -> tuple[str, str] | None:
    """m-25205615: why a trim of a part's stretch breaks a rule — `(code, owner text)` — or
    None. Steps of `TRIM_STEP_S`, inside `[0, usable]` (what was made), at least
    `TRIM_MIN_S` long. Pure."""
    for value in (start_s, end_s):
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not math.isfinite(value)
        ):
            return "trim_step", TRIM_STEP_TEXT
        steps = value / TRIM_STEP_S
        if abs(steps - round(steps)) > 1e-6:
            return "trim_step", TRIM_STEP_TEXT
    if start_s < 0 or end_s > usable + 1e-6 or end_s < start_s:
        return "trim_out_of_range", _trim_range_text(usable)
    if end_s - start_s < TRIM_MIN_S - 1e-6:
        return "trim_too_short", TRIM_TOO_SHORT_TEXT
    return None


def _waited_slots(
    brief: ContentBrief, rows: Sequence[AiPartRow], *, made: bool = True
) -> frozenset[int] | None:
    """m-25142982 (review): the places a made Clip waiting for a part its owner added
    waits for (that part's); None for a Clip waiting for its first «Crear» (all its
    parts). Its other parts — one left out when the owner's time ran out, one whose
    «Rehacer» did not come out — offer nothing while it waits. `made`: the Clip has a done
    version (a mixed Clip not made yet waits for all its parts). Pure."""
    from qualify_api.creative.clip_ai_parts import is_added_part_brief  # noqa: PLC0415

    if not is_added_part_brief(brief, made=made):
        return None
    return frozenset(entry_slots(brief, rows, made=made).values())


def _refuse_unless_waited(seen: _Seen) -> None:
    """A part the waiting Clip does not wait for (`_waited_slots`): `part_not_in_video`,
    nothing written — never a vista previa for something the video will not play."""
    waited = _waited_slots(seen.brief, seen.rows, made=seen.made)
    if waited is not None and seen.row.slot not in waited:
        raise ClipAiPartsRefused("part_not_in_video", PART_NOT_IN_VIDEO_TEXT)


def _failed_actions(row: AiPartRow) -> tuple[str, ...]:
    """The video-by-parts actions a failed part offers (`part_progress.failed_part`),
    without «Quitar» (the view adds it with «change_mode»)."""
    from qualify_api.creative.part_progress import failed_part  # noqa: PLC0415

    _, allowed = failed_part(row.mode, row.failure_reason)
    return tuple(str(a) for a in allowed if a is not PartAction.REMOVE)


def _made_at(params: Any) -> float | None:
    """When a part's vista previa was made (`params.draft.created_at`), None unknown."""
    from collections.abc import Mapping  # noqa: PLC0415

    draft = params.get("draft") if isinstance(params, Mapping) else None
    value = draft.get("created_at") if isinstance(draft, Mapping) else None
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None


def _plan_of(brief: ContentBrief) -> VideoPartPlan:
    """A part's plan entry as its child brief stores it (its `PartRef` without place)."""
    part = brief.media.part
    assert part is not None
    return VideoPartPlan.model_validate(part.model_dump(exclude={"index", "extend_own"}))


__all__ = [
    "AddPartOffer",
    "ADD_MAX_PARTS_TEXT",
    "ADD_NEEDS_DESCRIPTION_TEXT",
    "ADD_ON_TRACKS_TEXT",
    "ADD_TOO_MANY_BLOCKS_TEXT",
    "ADD_UNAVAILABLE_TEXT",
    "AI_PART_ADDED_TEXT",
    "ALL_FILES_MISSING_TEXT",
    "CANNOT_EDIT_TEXT",
    "CLIP_APPROVED_TEXT",
    "CLIP_BUSY_TEXT",
    "CLIP_FAILED_TEXT",
    "CLIP_MOVED_TEXT",
    "CLIP_NOT_WAITING_TEXT",
    "EDIT_UNAVAILABLE_TEXT",
    "EXTEND_NEEDS_PART_TEXT",
    "EXTEND_NOT_SAME_MOMENT_TEXT",
    "FILE_MISSING_TEXT",
    "FOLLOWS_OLD_VERSION",
    "FOLLOWS_OLD_VERSION_TEXT",
    "LAST_BLOCK_TEXT",
    "LOGO_MISSING_TEXT",
    "MODE_UNCHANGED_TEXT",
    "NO_PLACE_LEFT_TEXT",
    "PART_BEING_MADE_TEXT",
    "PART_FAILED_TEXT",
    "PART_MODES",
    "PART_NOT_FAILED_TEXT",
    "PART_NOT_IN_VIDEO_TEXT",
    "PART_NOT_READY_TEXT",
    "PHOTO_NOT_OWNED_TEXT",
    "SAVE_FAILED_TEXT",
    "SAVE_MOVED_TEXT",
    "STRETCH_NOT_OF_CLIP_TEXT",
    "SWITCHED_OFF_TEXT",
    "TRIM_APPROVED_TEXT",
    "TRIM_MIN_S",
    "TRIM_PART_FAILED_TEXT",
    "TRIM_PART_NOT_READY_TEXT",
    "TRIM_SPLIT_TEXT",
    "TRIM_STEP_S",
    "TRIM_STEP_TEXT",
    "TRIM_TOO_LONG_TEXT",
    "TRIM_TOO_SHORT_TEXT",
    "TRIM_UNKNOWN_LENGTH_TEXT",
    "AiPartView",
    "ClipAiPartActions",
    "ClipAiPartsView",
    "ClipFilesMissing",
    "LogoEdit",
    "extend_problem",
    "kept_brief",
    "mode_change_problem",
    "trim_problem",
    "usable_stretch",
    "with_block_added",
]
