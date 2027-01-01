"""m-25129405 (ADR 50 §13.2 and §13.6): the «parte con IA» block of a Clip — its contract.

One editor (§13.1): a block of the Clip's «Fotos y videos» track is either the owner's
own material (`SourceSegment.kind` `video` / `photo`) or a part made by AI
(`kind="ai_part"`, `key="ai_part:<n>"`), whose entry `MediaInputs.ai_parts[n]` is a
`VideoPartPlan` unchanged (mode, seconds 1-10, trim, description, photos, the reel's
cuts, `mode_reason`). This module holds the pure rules of that block, each with a stable
`RecipeRefusal` code and the Spanish words the screen shows (`AI_PART_TEXTS`); the
recipe's `validate_recipe` and `unbuilt_recipe_problems` call them. Nothing here reads a
file, the database or the network, and nothing is written or paid.

- **The switch** `QUALIFY_CLIP_AI_PARTS` (§13.6), off in every environment: off, any AI
  block (or any `ai_parts` entry) is refused with `switched_off` before anything else is
  read — not even the effects library (`switched_off_problems`).
- **The rules** (`ai_part_problems`, §13.2): at most `SEGMENTS_MAX` blocks; at most
  `AI_CHILDREN_MAX` AI children counting AI parts and character scenes (and the avatar
  blocks a Clip still waits for — all share `part_index` 1-6); an AI block only in a
  normal `local` Clip; one entry per block; ×1; its length is its entry's `seconds`; no
  `local` entry; no recipe of its own on the entry (its texts and effects are the
  Clip's, its join the block's `transition_in`); `extend` continues only the AI part right
  before it, split from the same take of the reel (as VE-13 makes it today); `edit`
  needs the reel's cuts it copies; the owner's «Video o audio tuyo» guide
  (`clip_video_keys` / `clip_audio_keys`, «Nueva» only, as today) is of the business and
  of a type the producer sends (`guide_problems`); and «3 s of own material» only when the
  Clip also carries character scenes or avatars (§13.1). The joins of AI blocks are the
  blocks' own (`transition_in`), so `block_transition_problems` and
  `block_transition_room_problems` already check them, as for any block.

Character scenes (`MediaInputs.character_scenes`, ADR 50 §12, m-25128784, on `main` since
#848) take a child place too: `ai_children_of` counts them, so the cap of 6 holds for
parts and scenes together.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from qualify_creative.effects import RecipeProblem
from qualify_creative.reference_caps import ReferenceCaps, reference_caps_for
from qualify_creative.schemas import (
    AI_PART_KIND,
    LOCAL_TOTAL_MIN_S,
    PART_TRIM_TOLERANCE_S,
    PARTS_MAX,
    SEGMENTS_MAX,
    ClipReference,
    ContentBrief,
    MediaInputs,
    PartRecipe,
    RecipeRefusal,
    ReferenceKind,
    SourceSegment,
    VideoPartPlan,
)

from qualify_api.creative.media import owned_by, parse_tenant_key
from qualify_api.creative.part_extend import EXTEND_SOURCE_MIN_S, EXTEND_SOURCE_MIN_SLACK_S
from qualify_api.creative.piece_sound_keys import piece_sound_seconds
from qualify_api.stock.keys import is_stock_key

if TYPE_CHECKING:
    from qualify_api.creative.clip_avatar import LineBlock

logger = logging.getLogger(__name__)

#: §13.6: off (the default, in every environment) refuses every AI block with
#: `switched_off`; `on` lets the contract's rules run. Turning it on needs §13.8 and
#: Deivid's OK. The screen also needs `QUALIFY_CLIP_EDITOR` on; the contract reads only this.
#: m-25129410: turning BOTH on retires «Video por partes» (`parts.video_by_parts_retired`).
CLIP_AI_PARTS_SWITCH = "QUALIFY_CLIP_AI_PARTS"
#: m-25129406 (Deivid, 2026-11-26: «Construirlo ya en el PR2»): «Sigue a la anterior» right
#: after the owner's OWN video continues that video (`PartRef.extend_own`). Off (the
#: default, every environment) until a paid measurement Deivid approves in session
#: (`just eval-extender-propio`): `extend_after_own_media` stays as in PR 1.
CLIP_EXTEND_OWN_VIDEO_SWITCH = "QUALIFY_CLIP_EXTEND_OWN_VIDEO"
#: What Seedance continues at least (ModelArk takes a 2-30 s source): the owner's video
#: right before must last this long at ×1 — `part_extend`'s own minimum less its float
#: slack (m-25188613), so the Clip, the producer and the bench refuse the same videos.
EXTEND_OWN_MIN_S = EXTEND_SOURCE_MIN_S - EXTEND_SOURCE_MIN_SLACK_S
#: §13.2 (Deivid, 2026-11-26, answer 4): AI parts and character scenes share the child
#: places `part_index` 1-6 — at most this many in one Clip, without a migration.
AI_CHILDREN_MAX = PARTS_MAX
#: §13.1 (P5 of §11): the owner's own material a Clip with scenes or avatars shows.
OWN_MEDIA_MIN_S = LOCAL_TOTAL_MIN_S

#: «Video o audio tuyo»: the file types a part's guide may be — the ones the producer
#: sends to Seedance (`media._REFERENCE_TYPES`).
GUIDE_VIDEO_SUFFIXES = (".mp4", ".mov")
GUIDE_AUDIO_SUFFIXES = (".mp3", ".wav")

#: What the owner reads for each code of this contract (`qualify-copy-es`). The screen
#: calls the track's items «bloques», an AI block «parte con IA» and its modes «Nueva»,
#: «Igual al original» and «Sigue a la anterior».
AI_PART_TEXTS: dict[str, str] = {
    "switched_off": (
        "Las partes con IA todavía no están disponibles. Quítalas para crear tu video."
    ),
    "too_many_blocks": (
        f"Tu video puede tener hasta {SEGMENTS_MAX} fotos, videos o partes con IA. "
        "Quita una para seguir."
    ),
    "too_many_ai_children": (
        f"Entre partes con IA y escenas del personaje puedes tener hasta {AI_CHILDREN_MAX} "
        "en un video. Quita una para seguir."
    ),
    "extend_needs_block_before": (
        "«Sigue a la anterior» necesita una parte con IA justo antes. "
        "Pon esta parte después de una, o elige «Nueva»."
    ),
    "edit_needs_reel_window": (
        "«Igual al original» solo sirve con partes que vienen de un video de inspiración. "
        "Elige «Nueva»."
    ),
    "ai_part_with_speed": (
        "Las partes con IA siempre van a velocidad normal. Quita la cámara rápida de esta parte."
    ),
    "own_media_too_short": (
        "Con un personaje en tu video necesitas al menos 3 segundos de tus fotos o videos. "
        "Agrega más o alarga los que ya tienes."
    ),
    "ai_parts_mismatch": (
        "Tuvimos un problema con una de tus partes con IA. Quítala y agrégala de nuevo."
    ),
    "ai_part_length_mismatch": (
        "Una parte con IA no dura lo que marcaste. Cambia sus segundos para que coincidan."
    ),
    "ai_part_outside_clip": (
        "Las partes con IA solo se pueden usar en un video que armas con tus fotos y videos. "
        "Quita esta parte para seguir."
    ),
    "ai_part_local": (
        "Para usar tus fotos y videos no necesitas una parte con IA. Agrégalos directo en tu video."
    ),
    "ai_part_own_recipe": (
        "Los textos, efectos y uniones van en tu video, no dentro de la parte con IA. "
        "Quítalos de esta parte y agrégalos al video."
    ),
    "ai_part_guide_type": (
        "No podemos usar ese archivo como guía. Sube un video MP4 o MOV, o un audio MP3 o WAV."
    ),
    "extend_after_own_media": (
        "«Sigue a la anterior» solo continúa una parte con IA, no una foto o un video tuyo. "
        "Pon una parte con IA justo antes o elige «Nueva»."
    ),
    # «Igual al original» is no way out here: a part split from a take (`original_mode`
    # `extend`) made `edit` needs a pre-cut window the screen does not have
    # (`_PartSource`: «a converted split part cannot edit the public source without
    # offsets»), and a part without a reel cannot be `edit` at all — only «Nueva»
    "extend_not_same_moment": (
        "«Sigue a la anterior» solo sirve si esta parte y la anterior salen del mismo momento "
        "del video de inspiración. Elige «Nueva»."
    ),
    # m-25129406: only with `QUALIFY_CLIP_EXTEND_OWN_VIDEO` on (UX review of PR 2)
    "extend_own_video_speed": (
        "Ese video va rápido o lento. Déjalo a velocidad normal para continuarlo."
    ),
    # m-25188613 (ux-designer): said while editing, where the owner can still change
    # the stretch. A part that FAILED so reads `enums.OWN_VIDEO_FAILED_TEXTS` instead
    "extend_own_video_short": (
        "El tramo que usas del video que subiste dura menos de 2 segundos. Alarga el tramo "
        "o elige «Nueva»."
    ),
    # m-25188613: said by the producer, before any spend — the stretch marked runs past
    # the end of the video file by more than `part_extend.EXTEND_OWN_END_SLACK_S`
    "extend_own_video_past_end": (
        "El video que subiste termina antes del final del tramo que marcaste. Acorta el "
        "tramo o elige «Nueva»."
    ),
}

#: m-25129406 (UX review): `extend_after_own_media` with `QUALIFY_CLIP_EXTEND_OWN_VIDEO`
#: on — then only a photo right before is refused, and an own video is a way out.
EXTEND_AFTER_PHOTO_TEXT = (
    "«Sigue a la anterior» no puede continuar una foto. Pon una parte con IA o un video tuyo "
    "justo antes, o elige «Nueva»."
)


def ai_part_text(code: str) -> str | None:
    """The Spanish words for a code of this contract, None for any other code. With
    `QUALIFY_CLIP_EXTEND_OWN_VIDEO` on, `extend_after_own_media` says what is left: a
    photo is never continued, a video of the owner is."""
    if code == "extend_after_own_media" and clip_extend_own_video_on():
        return EXTEND_AFTER_PHOTO_TEXT
    return AI_PART_TEXTS.get(code)


@cache
def _warn_bad_switch(name: str, value: str) -> None:
    """Log a misspelled switch ONCE per (switch, value): the editor reads the switches
    dozens of times per event, and one line says it all."""
    logger.error("%s must be off or on, not %r: read as off", name, value)


def _switch_on(name: str) -> bool:
    """`on` → True; `off`/empty → False; anything else is logged once and read as off —
    never turned on by a typo."""
    value = os.environ.get(name, "off").strip().lower()
    if value in ("", "off"):
        return False
    if value == "on":
        return True
    _warn_bad_switch(name, value)
    return False


def clip_editor_switch_on(value: str | None) -> bool:
    """Whether a `QUALIFY_CLIP_EDITOR` value is on: `1`/`on`/`true`; anything else is off.
    The one reading of it, for the screen and the server (m-25129410)."""
    return (value or "").strip().lower() in ("1", "on", "true")


def clip_ai_parts_on() -> bool:
    """Whether `QUALIFY_CLIP_AI_PARTS` is `on`. Anything but `off`/empty/`on` is logged
    (once per value) and read as off: never an AI block by a typo."""
    return _switch_on(CLIP_AI_PARTS_SWITCH)


def clip_extend_own_video_on() -> bool:
    """Whether `QUALIFY_CLIP_EXTEND_OWN_VIDEO` is `on` (m-25129406). As the other switch:
    anything but `off`/empty/`on` is logged (once per value) and read as off."""
    return _switch_on(CLIP_EXTEND_OWN_VIDEO_SWITCH)


def ai_part_slots(segments: Sequence[SourceSegment]) -> dict[int, int]:
    """m-25129406: each `ai_parts` entry's child place (`part_index`, 1-6), by the order
    of its block on the Clip's timeline: the first AI block is 1, the next 2… So the part
    «Sigue a la anterior» continues — the AI block right before it (§3.2) — is always the
    child with the place just below, as the producer looks it up today
    (`part_extend.pick_previous`). `{entry_at: slot}`; a block naming no entry, or one
    already named, is left out (`ai_parts_mismatch` refuses it). Pure."""
    slots: dict[int, int] = {}
    for segment in segments:
        entry_at = segment.ai_part_at
        if entry_at is not None and entry_at not in slots:
            slots[entry_at] = len(slots) + 1
    return slots


def ai_part_blocks(segments: Sequence[SourceSegment]) -> tuple[int, ...]:
    """The positions (from 0) of the AI blocks among `segments`, in order. Pure."""
    return tuple(at for at, segment in enumerate(segments) if segment.kind == AI_PART_KIND)


def own_seconds(segments: Sequence[SourceSegment]) -> float:
    """How long the owner's OWN material lasts, at its speed: videos and photos, never an
    AI block (§13.1). Pure."""
    return sum(s.output_seconds for s in segments if s.kind != AI_PART_KIND)


def ai_children_of(media: MediaInputs) -> int:
    """The AI children a Clip has BESIDES its AI parts — the character scenes of §12
    (`character_scenes`) and the avatar blocks it still
    waits for (`clip_avatar_plan`): all take a place in `part_index` 1-6. Pure."""
    scenes = media.character_scenes
    return len(scenes) + len(media.clip_avatar_plan)


def _has_ai(parts: Sequence[PartRecipe], ai_parts: Sequence[VideoPartPlan]) -> bool:
    return bool(ai_parts) or any(ai_part_blocks(part.segments) for part in parts)


def switched_off_problems(
    parts: Sequence[PartRecipe],
    ai_parts: Sequence[VideoPartPlan] = (),
    *,
    in_clip: bool = True,
) -> tuple[RecipeProblem, ...]:
    """§13.6, first of all: with `QUALIFY_CLIP_AI_PARTS` off, one `switched_off` per AI
    block (`segments[i]`), or one on `ai_parts` when only entries came. `()` when the
    switch is on or there is no AI block at all — so a recipe without them reads nothing
    more than before. Reads only the environment. Pure otherwise."""
    if not _has_ai(parts, ai_parts) or clip_ai_parts_on():
        return ()
    found = [
        RecipeProblem(
            code="switched_off", part=None if in_clip else part.index, field=f"segments[{at}]"
        )
        for part in parts
        for at in ai_part_blocks(part.segments)
    ]
    return tuple(found) or (RecipeProblem(code="switched_off", part=None, field="ai_parts"),)


def guide_problems(
    entry: VideoPartPlan, entry_at: int, tenant_id: UUID | None = None
) -> tuple[RecipeProblem, ...]:
    """«Video o audio tuyo» (Deivid, design m-25026602): the owner's own video or audio an
    AI part follows, kept as today on the entry — `clip_video_keys` / `clip_audio_keys`
    (and its photos, `clip_image_keys`). What the type already refuses stays there (at
    most 3 of each; «Igual al original» one video — the reel's window — and no audio;
    «Sigue a la anterior» none). Here, pure: a video is `.mp4`/`.mov` and an audio
    `.mp3`/`.wav` (`ai_part_guide_type`, the types the producer sends), and with a
    `tenant_id` every file is the business's (`malformed_key`, `foreign_key`). How long
    each lasts is read from the file when the part is made, as today (the producer trims
    a reference to the model's limits; a window must last the part's seconds)."""
    where = f"ai_parts[{entry_at}]"
    found: list[RecipeProblem] = []
    for name, keys, suffixes in (
        ("clip_video_keys", entry.clip_video_keys, GUIDE_VIDEO_SUFFIXES),
        ("clip_audio_keys", entry.clip_audio_keys, GUIDE_AUDIO_SUFFIXES),
        ("clip_image_keys", entry.clip_image_keys or (), None),
    ):
        for at, key in enumerate(keys):
            field = f"{where}.{name}[{at}]"
            if suffixes is not None and not key.lower().endswith(suffixes):
                found.append(RecipeProblem(code="ai_part_guide_type", part=None, field=field))
            if tenant_id is None:
                continue
            if parse_tenant_key(key) is None:
                found.append(RecipeProblem(code="malformed_key", part=None, field=field))
            elif not owned_by(tenant_id, key):
                found.append(RecipeProblem(code="foreign_key", part=None, field=field))
    return tuple(found)


def _extend_problems(
    segments: Sequence[SourceSegment],
    ai_parts: Sequence[VideoPartPlan],
    at: int,
    entry_at: int,
) -> tuple[RecipeProblem, ...]:
    """«Sigue a la anterior» as the producer makes it today (VE-13,
    `MediaProducer._extend_brief`): Seedance continues the PREVIOUS PART'S OWN VENDOR FILE,
    byte for byte (BytePlus accepts a face only in its own unedited outputs) — never an
    owner's video or photo. And, as `parts_plan` / `check_extend_parts` allow it, only a
    part the plan split from one long take of the reel (`original_mode` `extend`) that
    starts on the last cut of the AI part right before it. Continuing any own video is
    not built: pending a measurement (PR 2)."""
    field = f"ai_parts[{entry_at}].mode"
    if at == 0:
        return (RecipeProblem(code="extend_needs_block_before", part=None, field=field),)
    before = segments[at - 1]
    previous_at = before.ai_part_at
    if previous_at is None or previous_at >= len(ai_parts):
        if before.kind == AI_PART_KIND:
            return ()  # a block naming no entry: `ai_parts_mismatch` says it
        if before.kind == "video" and clip_extend_own_video_on():
            # m-25129406: the owner's own video, continued as it plays — at ×1 and long
            # enough for ModelArk's source (2 s); a photo is never continued
            if before.speed != 1:
                return (RecipeProblem(code="extend_own_video_speed", part=None, field=field),)
            if before.output_seconds < EXTEND_OWN_MIN_S:
                return (RecipeProblem(code="extend_own_video_short", part=None, field=field),)
            return ()
        return (RecipeProblem(code="extend_after_own_media", part=None, field=field),)
    entry, previous = ai_parts[entry_at], ai_parts[previous_at]
    same_moment = (
        entry.original_mode == "extend"
        and entry.analysis_id is not None
        and entry.analysis_id == previous.analysis_id
        and bool(entry.shot_indexes)
        and bool(previous.shot_indexes)
        and entry.shot_indexes[0] == previous.shot_indexes[-1]
    )
    if not same_moment:
        return (RecipeProblem(code="extend_not_same_moment", part=None, field=field),)
    return ()


def ai_part_problems(
    part: PartRecipe,
    ai_parts: Sequence[VideoPartPlan],
    *,
    in_clip: bool,
    other_children: int = 0,
    tenant_id: UUID | None = None,
) -> tuple[RecipeProblem, ...]:
    """Every problem of the AI blocks of `part` (§13.2), in block order — `()` when it has
    none and `ai_parts` is empty. `in_clip`: `part` is a normal Clip (only there may an AI
    block go, and only if it is `local`); `other_children`: its character scenes and
    avatar blocks (`ai_children_of`); `tenant_id`: also check that each entry's guide
    files are the business's (`guide_problems`). The switch is `switched_off_problems`'.
    Pure."""
    segments = part.segments
    blocks = ai_part_blocks(segments)
    if not blocks and not ai_parts:
        return ()
    number = None if in_clip else part.index
    if not in_clip or part.mode != "local":
        found = [
            RecipeProblem(code="ai_part_outside_clip", part=number, field=f"segments[{at}]")
            for at in blocks
        ]
        if ai_parts and not found:
            found.append(RecipeProblem(code="ai_part_outside_clip", part=number, field="ai_parts"))
        return tuple(found)

    found: list[RecipeProblem] = []

    def problem(code: RecipeRefusal, field: str, duration_s: float | None = None) -> None:
        found.append(RecipeProblem(code=code, part=None, field=field, duration_s=duration_s))

    if len(segments) > SEGMENTS_MAX:
        problem("too_many_blocks", "segments")
    if len(blocks) + other_children > AI_CHILDREN_MAX:
        problem("too_many_ai_children", "ai_parts")
    placed: dict[int, int] = {}
    for at in blocks:
        entry_at = segments[at].ai_part_at
        if entry_at is None or entry_at >= len(ai_parts) or entry_at in placed:
            problem("ai_parts_mismatch", f"segments[{at}]")
        else:
            placed[entry_at] = at
    for entry_at in range(len(ai_parts)):
        if entry_at not in placed:
            problem("ai_parts_mismatch", f"ai_parts[{entry_at}]")
    for entry_at, at in placed.items():
        entry, segment = ai_parts[entry_at], segments[at]
        where = f"ai_parts[{entry_at}]"
        if segment.speed != 1:
            problem("ai_part_with_speed", f"segments[{at}].speed")
        if abs(segment.output_seconds - entry.seconds) > PART_TRIM_TOLERANCE_S:
            problem(
                "ai_part_length_mismatch", f"segments[{at}].end_s", round(segment.output_seconds, 1)
            )
        if entry.mode == "local":
            problem("ai_part_local", f"{where}.mode")
        if entry.mode == "extend":
            found.extend(_extend_problems(segments, ai_parts, at, entry_at))
        if entry.mode == "edit" and (entry.analysis_id is None or not entry.shot_indexes):
            # «Igual al original» changes a window of the analysed reel: its cuts
            problem("edit_needs_reel_window", f"{where}.shot_indexes")
        found.extend(guide_problems(entry, entry_at, tenant_id))
        if entry.effects or entry.text_layers or entry.segments or entry.transition_in:
            problem("ai_part_own_recipe", where)
    if other_children and blocks:
        # ADR 50 §14.6 (Deivid, 2026-12-17): an AI part counts as the owner's own material
        own = own_seconds(segments) + sum(segments[at].output_seconds for at in blocks)
        if own < OWN_MEDIA_MIN_S:
            problem("own_media_too_short", "segments", round(own, 1))
    return tuple(found)


# ---------------------------------------------------------------------------
# m-25142725: the reference tracks of the single editor (`MediaInputs.clip_references`)
#
# The owner lays photos, videos and audios on tracks under the Clip, in seconds of the
# final video; each AI part takes the ones under it. Pure: nothing here reads a file,
# the database or the network. Creating the children with them is PR B.

#: A reference applies to an AI part when they share MORE than this many seconds.
REFERENCE_OVERLAP_MIN_S = 0.05
#: How far past the Clip's end a reference may reach (float noise of the screen).
_OUT_OF_CLIP_SLACK_S = REFERENCE_OVERLAP_MIN_S
#: The one part mode whose child follows reference videos and audios: «Nueva». Photos
#: apply in every mode.
_TAKES_VIDEO_AND_AUDIO = "reference"
#: The file types each kind may be (`reference_type`): what the producer sends.
REFERENCE_SUFFIXES: dict[str, tuple[str, ...]] = {
    "photo": (".jpg", ".jpeg", ".png"),
    "video": GUIDE_VIDEO_SUFFIXES,
    "audio": GUIDE_AUDIO_SUFFIXES,
}
#: The old per-part reference fields a brief on the tracks (`references_version` 1) may
#: not carry (`references_and_old_fields`).
_OLD_ENTRY_FIELDS = ("clip_image_keys", "clip_video_keys", "clip_audio_keys")
#: The one old field an entry on the tracks keeps, and only in «Igual al original»
#: (`edit`): its `clip_video_keys` are the reel's window the part changes — the part's
#: source, never a reference (m-25142725, PR B).
REEL_WINDOW_ENTRY_FIELD = "clip_video_keys"
#: The same old fields on the Clip itself (its photos, videos and audios for its parts).
_OLD_CLIP_FIELDS = _OLD_ENTRY_FIELDS

#: What the owner should read about the tracks, without blocking «Crear» (Deivid,
#: 2026-11-27): `reference_mode_ignored` — a video or audio under a part that is not
#: «Nueva», which does not use it; `reference_unused` — a reference under no AI part;
#: `reference_over_scene` — a reference over a scene of the character.
ReferenceNotice = Literal["reference_mode_ignored", "reference_unused", "reference_over_scene"]
#: The notices that block instead. Empty: every notice is only a notice. To make one
#: block, append its code to `RecipeRefusal` (never reordered) and add it here —
#: `reference_problems` then also returns it as a `RecipeProblem`.
REFERENCE_NOTICES_THAT_BLOCK: frozenset[str] = frozenset()

#: What the owner reads for each refusal of the tracks (`qualify-copy-es`).
#: `too_many_references` names the cap of the part's model: `reference_text`.
REFERENCE_TEXTS: dict[str, str] = {
    "reference_type": (
        "No podemos usar ese archivo como referencia. Usa una foto JPG o PNG, un video MP4 "
        "o MOV, o un audio MP3 o WAV."
    ),
    "reference_out_of_clip": (
        "Esta referencia queda fuera del video. Muévela o acórtala para seguir."
    ),
    "references_and_old_fields": "Vuelve a abrir el editor para seguir.",
    "reference_not_for_video": (
        "Esta imagen es solo para guiar a la IA y no puede ir dentro del video. "
        "Quítala del video o usa una foto o un video tuyo."
    ),
}
_TOO_MANY_TEXTS: dict[str, str] = {
    "photo": (
        "Esta parte con IA tiene más de {cap} fotos de referencia. "
        "Quita o acorta alguna para seguir."
    ),
    "video": (
        "Esta parte con IA tiene más de {cap} videos de referencia. "
        "Quita o acorta alguno para seguir."
    ),
    "audio": (
        "Esta parte con IA tiene más de {cap} audios de referencia. "
        "Quita o acorta alguno para seguir."
    ),
}
#: m-25143472: what the owner reads when an audio's seconds do not fit the part's model
#: (`SeedanceFamily.reference_audio_seconds`): `reference_text` fills `{min}`, `{max}`
#: and `{total}` with the model's.
_AUDIO_SECONDS_TEXTS: dict[str, str] = {
    "reference_audio_too_short": (
        "Este audio dura menos de {min} segundos y la IA necesita al menos {min} segundos. "
        "Usa uno más largo para seguir."
    ),
    # a piece's sound cut for another model: choosing it again cuts it to this one's
    "reference_audio_too_long": (
        "Este audio dura más de {max} segundos. Quítalo y vuelve a elegirlo para seguir."
    ),
    # counts each audio's whole file, not its block: shortening the block does not help
    "reference_audios_too_long": (
        "Los audios de esta parte con IA suman más de {total} segundos. Quita alguno para seguir."
    ),
}
#: What the owner reads for each notice. `reference_over_scene`'s words are decided
#: with the character scenes' PR 4 (m-25129408): until then `reference_text` gives None.
REFERENCE_NOTICE_TEXTS: dict[str, str] = {
    "reference_mode_ignored": "Esta parte no usa videos ni audios de referencia.",
    "reference_unused": "Esta referencia no está debajo de ninguna parte con IA.",
}


def active_video_model() -> str:
    """The video model an AI part with references runs on today: the generator's
    `QUALIFY_SEEDANCE_REFERENCE_MODEL`, or its default (`composition`)."""
    from qualify_api.creative.composition import (  # noqa: PLC0415 — the wiring module
        DEFAULT_SEEDANCE_REFERENCE_MODEL,
        SEEDANCE_REFERENCE_MODEL_ENV,
    )

    return os.environ.get(SEEDANCE_REFERENCE_MODEL_ENV) or DEFAULT_SEEDANCE_REFERENCE_MODEL


def _caps(model: str | None) -> ReferenceCaps:
    return reference_caps_for(model or active_video_model())


def reference_caps(model: str | None = None) -> Mapping[str, int]:
    """How many photos, videos and audios one AI part may take on `model` (the active
    video model by default): `{"photo": 9, "video": 3, "audio": 3}` for Seedance. The
    same table `references_for_parts` and `too_many_references` read
    (`qualify_creative.reference_caps`). An unknown model raises `ValueError`."""
    return _caps(model).as_mapping()


def reference_audio_seconds(model: str | None = None) -> tuple[float, float, float]:
    """m-25143472: `(min, max, total)` seconds of the reference audios one AI part may
    take on `model` (the active video model by default): each audio from `min` to `max`,
    all of a part's together at most `total` — `(2, 15, 15)` on Seedance 2.0, `(2, 30,
    30)` on 2.5 (`SeedanceFamily.reference_audio_seconds`). An unknown model raises
    `ValueError`, like `reference_caps`."""
    from qualify_creative.adapters.byteplus_ark import seedance_family  # noqa: PLC0415

    return seedance_family(model or active_video_model()).reference_audio_seconds


def _seconds_text(value: float) -> str:
    """`15.0` → «15», `2.5` → «2,5» (Spanish decimals)."""
    return f"{value:g}".replace(".", ",")


def not_for_video(media: MediaInputs, key: str) -> bool:
    """m-25143472 (Deivid, 2026-11-14): a file that only guides the AI and never goes
    into the video — a stock file (by its key, `is_stock_key`) or a Pin's image (named in
    `media.source_pins`), whatever origin a reference gives it. Pure."""
    return is_stock_key(key) or any(pin.image_key == key for pin in media.source_pins)


def not_for_video_problems(
    media: MediaInputs, segments: Sequence[SourceSegment], *, part: int | None = None
) -> tuple[RecipeProblem, ...]:
    """m-25143472: `reference_not_for_video` on `segments[j].key` for every own block
    (`photo`/`video`) whose file `not_for_video` — on the tracks or not. Only checked
    before a recipe is created or made again (`validate_brief_recipe`), never when a
    stored brief is read. Pure."""
    return tuple(
        RecipeProblem(code="reference_not_for_video", part=part, field=f"segments[{at}].key")
        for at, segment in enumerate(segments)
        if segment.kind != AI_PART_KIND and not_for_video(media, segment.key)
    )


def reference_text(
    code: str, *, kind: ReferenceKind | None = None, model: str | None = None
) -> str | None:
    """The Spanish words for a refusal or a notice of the tracks, None for any other code
    (and for `reference_over_scene`, whose words are not decided yet).
    `too_many_references` needs the `kind` the part has too many of — the last piece of
    its `field`, `ai_parts[n].references.<kind>` — and names the cap of `model`."""
    if code == "too_many_references":
        if kind not in _TOO_MANY_TEXTS:
            return None
        return _TOO_MANY_TEXTS[kind].format(cap=_caps(model).of(kind))
    if code in _AUDIO_SECONDS_TEXTS:
        low, each, total = reference_audio_seconds(model)
        return _AUDIO_SECONDS_TEXTS[code].format(
            min=_seconds_text(low), max=_seconds_text(each), total=_seconds_text(total)
        )
    return REFERENCE_TEXTS.get(code) or REFERENCE_NOTICE_TEXTS.get(code)


@dataclass(frozen=True)
class ReferenceNote:
    """A notice about the tracks (`ReferenceNotice`): never blocks. `field` is the
    reference's (`clip_references[i]`); `entry_at` the AI part's entry it is about, for
    `reference_mode_ignored`; `scene_at` the character scene, for `reference_over_scene`."""

    code: ReferenceNotice
    field: str
    entry_at: int | None = None
    scene_at: int | None = None


@dataclass(frozen=True)
class PartReferences:
    """What one AI part takes from the tracks: its entry (`ai_parts[entry_at]`), its
    block (`segments[block_at]`), its span in seconds of the final video, and the
    references that apply to it by kind — in order of `(start_s, row, position)`, a key
    repeated in one kind counted once. NEVER cut to the cap: over it the part is
    refused — `problems` holds its `too_many_references`, one per kind over the cap,
    BLOCKING (Deivid, 2026-11-27: «Siguiente» and «Crear» stay off with its words,
    `reference_text`); `()` when the part may be made."""

    entry_at: int
    block_at: int
    mode: str
    start_s: float
    end_s: float
    photos: tuple[ClipReference, ...] = ()
    videos: tuple[ClipReference, ...] = ()
    audios: tuple[ClipReference, ...] = ()
    problems: tuple[RecipeProblem, ...] = ()

    def of(self, kind: ReferenceKind) -> tuple[ClipReference, ...]:
        return {"photo": self.photos, "video": self.videos, "audio": self.audios}[kind]


@dataclass(frozen=True)
class ReferencesPlan:
    """`plan_references`' answer: each AI part's references, the parts over their
    model's caps (`too_many_references`), and the notices."""

    parts: tuple[PartReferences, ...]
    problems: tuple[RecipeProblem, ...]
    notices: tuple[ReferenceNote, ...]


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _join_overlaps_s(segments: Sequence[SourceSegment | LineBlock]) -> list[float]:
    """The seconds each block overlaps the one before it at its join (0 for the first,
    a cut, or a join not drawn) — `recipe.block_overlaps`' frames at the speed step's
    rate, so the tracks' seconds are those of the video that comes out."""
    from qualify_creative.video.speed import SPEED_FPS  # noqa: PLC0415

    from qualify_api.creative.video_pipeline.recipe import transition_frames  # noqa: PLC0415

    return [
        0.0 if at == 0 else transition_frames(s.transition_in, rate=SPEED_FPS) / SPEED_FPS
        for at, s in enumerate(segments)
    ]


def _spans(segments: Sequence[SourceSegment]) -> tuple[list[tuple[int, int, float, float]], float]:
    """Each AI block's `(block_at, entry_at, start_s, end_s)` in seconds of the final
    video, and where the Clip ends (`recipe.clip_seconds`): the blocks in order, at their
    speed, as `clip_avatar.virtual_brief` lays them out, each starting where the one
    before ends minus its join's overlap. A block naming no entry, or one already named,
    is left out (`ai_parts_mismatch` says it)."""
    spans: list[tuple[int, int, float, float]] = []
    named: set[int] = set()
    clock = 0.0
    overlaps = _join_overlaps_s(segments) if any(s.transition_in for s in segments) else ()
    for at, segment in enumerate(segments):
        start = max(0.0, clock - (overlaps[at] if overlaps else 0.0))
        clock = start + segment.output_seconds
        entry_at = segment.ai_part_at
        if entry_at is not None and entry_at not in named:
            named.add(entry_at)
            spans.append((at, entry_at, start, clock))
    return spans, clock


def plan_references(
    media: MediaInputs,
    *,
    segments: Sequence[SourceSegment] | None = None,
    model: str | None = None,
) -> ReferencesPlan:
    """Which references each AI part of a Clip takes (m-25142725). Pure.

    A part's span is its `ai_part` block's (`segments`, `media.segments` by default); a
    reference applies when it overlaps it by more than `REFERENCE_OVERLAP_MIN_S`. Photos
    apply in every mode; videos and audios only to «Nueva» (`reference`) — under any
    other mode they are `reference_mode_ignored`. Order `(start_s, row, position)`; the
    same key of the same kind counts once. Over `model`'s caps (the active video model
    by default) the part is `too_many_references`, one problem per kind, never cut. A
    reference under no AI part is `reference_unused`; over a character scene,
    `reference_over_scene`."""
    refs = media.clip_references
    if not refs:
        return ReferencesPlan((), (), ())
    caps = _caps(model)
    segments = media.segments if segments is None else segments
    spans, _ = _spans(segments)
    order = sorted(range(len(refs)), key=lambda i: (refs[i].start_s, refs[i].row, i))
    under = [False] * len(refs)
    parts: list[PartReferences] = []
    problems: list[RecipeProblem] = []
    notes: list[ReferenceNote] = []
    for block_at, entry_at, start, end in spans:
        if entry_at >= len(media.ai_parts):
            continue  # `ai_parts_mismatch`
        mode = media.ai_parts[entry_at].mode
        picked: dict[str, list[ClipReference]] = {"photo": [], "video": [], "audio": []}
        seen: set[tuple[str, str]] = set()
        for i in order:
            ref = refs[i]
            if _overlap(ref.start_s, ref.end_s, start, end) <= REFERENCE_OVERLAP_MIN_S:
                continue
            under[i] = True
            if ref.kind != "photo" and mode != _TAKES_VIDEO_AND_AUDIO:
                notes.append(
                    ReferenceNote(
                        "reference_mode_ignored", f"clip_references[{i}]", entry_at=entry_at
                    )
                )
                continue
            if (ref.kind, ref.key) in seen:
                continue
            seen.add((ref.kind, ref.key))
            picked[ref.kind].append(ref)
        over = tuple(
            RecipeProblem(
                code="too_many_references",
                part=None,
                field=f"ai_parts[{entry_at}].references.{kind}",
            )
            for kind, chosen in picked.items()
            if len(chosen) > caps.of(kind)
        )
        problems.extend(over)
        parts.append(
            PartReferences(
                entry_at=entry_at,
                block_at=block_at,
                mode=mode,
                start_s=start,
                end_s=end,
                photos=tuple(picked["photo"]),
                videos=tuple(picked["video"]),
                audios=tuple(picked["audio"]),
                problems=over,
            )
        )
    for i, ref in enumerate(refs):
        if not under[i]:
            notes.append(ReferenceNote("reference_unused", f"clip_references[{i}]"))
        for scene_at, scene in enumerate(media.character_scenes):
            if _overlap(ref.start_s, ref.end_s, scene.start, scene.end) > REFERENCE_OVERLAP_MIN_S:
                notes.append(
                    ReferenceNote(
                        "reference_over_scene", f"clip_references[{i}]", scene_at=scene_at
                    )
                )
    return ReferencesPlan(tuple(parts), tuple(problems), tuple(notes))


def reference_timeline(brief: ContentBrief) -> tuple[SourceSegment, ...]:
    """The Clip's blocks its tracks, texts, effects and joins are measured on
    (`recipe.validate_recipe`'s `timeline`), as the owner sees them before «Crear»: with
    the avatar blocks it still waits for at their estimated length, in their place
    (`virtual_brief`); without any, `media.segments`."""
    media = brief.media
    if not media.clip_avatar_plan:
        return media.segments
    from qualify_api.creative.clip_avatar import virtual_brief  # noqa: PLC0415 — cycle

    # the tenant only names the placeholders' files, never read: the timing is the same
    return virtual_brief(brief, media.clip_avatar_plan, UUID(int=0)).media.segments


def references_for_parts(
    brief: ContentBrief, *, model: str | None = None
) -> tuple[PartReferences, ...]:
    """What each AI part of `brief`'s Clip takes from the tracks (`plan_references`),
    in the order of their blocks. The screen may call it before «Crear»; PR B builds each
    child's references from it. Pure."""
    return plan_references(brief.media, segments=reference_timeline(brief), model=model).parts


def reference_notices(
    brief: ContentBrief, *, model: str | None = None
) -> tuple[ReferenceNote, ...]:
    """The notices about `brief`'s tracks (`ReferenceNotice`), never blocking. Pure."""
    return plan_references(brief.media, segments=reference_timeline(brief), model=model).notices


def references_switched_off(media: MediaInputs) -> tuple[RecipeProblem, ...]:
    """§13.6: the tracks feed AI parts, so with `QUALIFY_CLIP_AI_PARTS` off a brief that
    carries them is `switched_off` on `clip_references`. `()` otherwise."""
    if not media.clip_references or clip_ai_parts_on():
        return ()
    return (RecipeProblem(code="switched_off", part=None, field="clip_references"),)


#: m-25143472: float noise allowed on an audio's seconds against the model's limits.
_AUDIO_SLACK_S = 0.01


def _audio_seconds(key: str, measured: Mapping[str, float] | None) -> float | None:
    """An audio reference's seconds: the caller's measure, else its piece-sound key's."""
    if measured is not None and key in measured:
        return float(measured[key])
    return piece_sound_seconds(key)


def reference_problems(
    media: MediaInputs,
    *,
    segments: Sequence[SourceSegment] | None = None,
    model: str | None = None,
    tenant_id: UUID | None = None,
    audio_seconds: Mapping[str, float] | None = None,
) -> tuple[RecipeProblem, ...]:
    """Every refusal of a normal `local` Clip's tracks (`part=None`), measured on `segments`
    (`media.segments` by default; with avatar blocks still to make, the caller passes
    `reference_timeline`), in this order:

    - `references_and_old_fields`: tracks on a brief that does not say
      `references_version` 1 (`references_version`), or a brief on the tracks that still
      carries the old per-part keys (the Clip's `clip_*_keys`, `ai_parts[n].clip_*_keys`);
    - per reference `i`: `reference_type` (`clip_references[i].key`), then
      `reference_not_for_video` (same field) when its file is also an own block of
      `segments` and only guides the AI (`not_for_video`: a stock file or a Pin's image,
      m-25143472), with a `tenant_id` `malformed_key` / `foreign_key` (same field), and
      `reference_out_of_clip` (`clip_references[i]`) when it ends past the Clip, and for
      an audio whose seconds are known `reference_audio_too_short` /
      `reference_audio_too_long` (`clip_references[i].key`) outside the model's
      `reference_audio_seconds`;
    - `too_many_references` (`plan_references`);
    - `reference_audios_too_long` (`ai_parts[n].references.audio`): an AI part whose
      audios (each counted once) last more than the model's total.

    An audio's seconds are `audio_seconds[key]` when the caller measured it, else what a
    piece's sound key says (`piece_sound_seconds`, m-25143472); an audio of unknown length
    is not judged here. Any other file may be both a reference and a block of `segments`.
    Pure."""
    refs = media.clip_references
    found: list[RecipeProblem] = []

    def problem(code: RecipeRefusal, field: str) -> None:
        found.append(RecipeProblem(code=code, part=None, field=field))

    if refs and media.references_version < 1:
        problem("references_and_old_fields", "references_version")
    if media.references_version >= 1:
        for name in _OLD_CLIP_FIELDS:
            if getattr(media, name):
                problem("references_and_old_fields", name)
        for entry_at, entry in enumerate(media.ai_parts):
            for name in _OLD_ENTRY_FIELDS:
                if name == REEL_WINDOW_ENTRY_FIELD and entry.mode == "edit":
                    continue  # the reel's window «Igual al original» changes, not a reference
                if getattr(entry, name):
                    problem("references_and_old_fields", f"ai_parts[{entry_at}].{name}")
    if not refs:
        return tuple(found)
    segments = media.segments if segments is None else segments
    _, total = _spans(segments)
    own_blocks = {segment.key for segment in segments if segment.kind != AI_PART_KIND}
    for i, ref in enumerate(refs):
        key_field = f"clip_references[{i}].key"
        if not ref.key.lower().endswith(REFERENCE_SUFFIXES[ref.kind]):
            problem("reference_type", key_field)
        if ref.key in own_blocks and not_for_video(media, ref.key):
            # m-25143472: «Usar también en el video» on a stock file or a Pin's image
            problem("reference_not_for_video", key_field)
        if tenant_id is not None:
            if parse_tenant_key(ref.key) is None:
                problem("malformed_key", key_field)
            elif not owned_by(tenant_id, ref.key):
                problem("foreign_key", key_field)
        if ref.end_s > total + _OUT_OF_CLIP_SLACK_S:
            problem("reference_out_of_clip", f"clip_references[{i}]")
        if ref.kind == "audio":
            seconds = _audio_seconds(ref.key, audio_seconds)
            if seconds is not None:
                low, each, _ = reference_audio_seconds(model)
                if seconds < low - _AUDIO_SLACK_S:
                    problem("reference_audio_too_short", key_field)
                elif seconds > each + _AUDIO_SLACK_S:
                    problem("reference_audio_too_long", key_field)
    plan = plan_references(media, segments=segments, model=model)
    found.extend(plan.problems)
    if any(ref.kind == "audio" for ref in refs):
        _, _, most = reference_audio_seconds(model)
        for part in plan.parts:
            known = [_audio_seconds(ref.key, audio_seconds) for ref in part.audios]
            if sum(s for s in known if s is not None) > most + _AUDIO_SLACK_S:
                problem("reference_audios_too_long", f"ai_parts[{part.entry_at}].references.audio")
    found.extend(
        RecipeProblem(code=note.code, part=None, field=note.field)  # type: ignore[arg-type]
        for note in plan.notices
        if note.code in REFERENCE_NOTICES_THAT_BLOCK
    )
    return tuple(found)


__all__ = [
    "AI_CHILDREN_MAX",
    "AI_PART_TEXTS",
    "CLIP_AI_PARTS_SWITCH",
    "CLIP_EXTEND_OWN_VIDEO_SWITCH",
    "EXTEND_OWN_MIN_S",
    "GUIDE_AUDIO_SUFFIXES",
    "GUIDE_VIDEO_SUFFIXES",
    "OWN_MEDIA_MIN_S",
    "guide_problems",
    "ai_children_of",
    "ai_part_blocks",
    "ai_part_problems",
    "ai_part_slots",
    "ai_part_text",
    "clip_ai_parts_on",
    "clip_extend_own_video_on",
    "own_seconds",
    "switched_off_problems",
    # m-25142725: the reference tracks
    "REFERENCE_NOTICES_THAT_BLOCK",
    "REFERENCE_NOTICE_TEXTS",
    "REFERENCE_OVERLAP_MIN_S",
    "REFERENCE_SUFFIXES",
    "REFERENCE_TEXTS",
    "PartReferences",
    "REEL_WINDOW_ENTRY_FIELD",
    "ReferenceNote",
    "ReferencesPlan",
    "active_video_model",
    "plan_references",
    "reference_audio_seconds",
    "reference_caps",
    "reference_notices",
    "reference_problems",
    "reference_text",
    "reference_timeline",
    "references_for_parts",
    "references_switched_off",
    # m-25143472: what only guides the AI never goes into the video
    "not_for_video",
    "not_for_video_problems",
]
