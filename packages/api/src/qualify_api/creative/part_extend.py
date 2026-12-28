"""«Sigue a la anterior»: a part that continues the previous one (ADR 44, m-24880328 +
VE-13 m-24921070).

A part in `extend` mode is a Seedance 2.5 omni task of type `extend` whose one reference
video is the PREVIOUS part's own vendor output, byte for byte (BytePlus accepts a face
in its own unedited outputs only — never re-encoded, `docs/diseno-video-por-planos.md`
§4.2, R11). This module holds the rules both the producer (`media.MediaProducer._clip`)
and the screens read:

- the switch (`QUALIFY_PARTS_EXTEND`): `off` until a paid draft test proves that an
  `extend` task takes `draft: true` (m-24880328). Off, nothing makes an `extend` part —
  `PartsService.create_parts` and the parts form refuse it, the screen says it is not
  available yet, and the producer never sends one to Seedance (a part created while it
  was on and made again after it went off fails `part_failed`, its vista previa given
  back);
- what the vendor hands back (`QUALIFY_SEEDANCE_EXTEND_OUTPUT`): only the new stretch
  (`segment`, the default: measured in EXT-001, 2026-11-14) or the input video followed
  by it (`whole`). A `segment` output whose length reads as input + asked is logged
  (`creative.extend.unexpected_whole`) and kept as `whole`; `auto` reads it from the
  length alone. The join keeps ONLY the new stretch either way (`extend_span`), so no
  frame of the previous part is shown twice;
- which part is «the previous one» and whether it has a vista previa yet
  (`pick_previous`, pure; `DbPreviousParts`, as the owning tenant). Without one the
  part's preparation waits (`waiting_previous`: its job stays queued, the reaper spares
  it) and `release_next_extend` lets it go when the previous part settles;
- «Hay que rehacerla» (`extend_is_stale`): the part continued a file the previous part
  no longer shows. It is never made again by itself.

m-25399878 (`QUALIFY_PARTS_EXTEND_VISIBLE_CUT`, `off`): a previous part trimmed at its end
is sent only up to its last visible instant (`visible_cut`), so the continuation does not
start past what the video shows. Off when the variable is missing; the example env files set
it `on` (Deivid, 2026-12-27) after EXT-002: BytePlus, which admits faces only in its own
unedited outputs (`docs/byteplus-datos-de-clientes.md` §1.4), accepted the cut with and without
a person. `cut_window` drops the sound.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from qualify_shared.db.session import tenant_session
from sqlalchemy import text
from sqlalchemy.orm import Session

from qualify_api.creative.draft_mode import draft_expired, draft_state
from qualify_api.planner.publishable import video_seconds_of

logger = logging.getLogger(__name__)

#: `off` (default) or `draft`: whether «Sigue a la anterior» parts are made, as 480p
#: drafts (the only way a part is made: vista previa first, its 1080p on approval).
EXTEND_SWITCH = "QUALIFY_PARTS_EXTEND"
#: `segment` (default, measured in EXT-001), `auto` or `whole`: what an `extend` task
#: returns.
EXTEND_OUTPUT_SWITCH = "QUALIFY_SEEDANCE_EXTEND_OUTPUT"
#: m-25399878: `off` (default) or `on`: whether a previous part trimmed at its end is sent cut
#: to what is visible instead of whole.
EXTEND_CUT_SWITCH = "QUALIFY_PARTS_EXTEND_VISIBLE_CUT"
#: How far short of what the part was made to last its visible end may be and still be read
#: as not trimmed: that file goes as it came.
EXTEND_CUT_SLACK_S = 0.1

SEGMENT = "segment"
WHOLE = "whole"
ExtendOutput = Literal["segment", "whole"]
#: m-25399878: `PreviousPart.visible` when what a Clip plays of the file cannot be told.
WHOLE_FILE: Literal["whole"] = "whole"
Visible = tuple[float, float] | Literal["whole"]

#: ModelArk's reference-video bounds on Seedance 2.5 (`byteplus_ark`, 2–30 s each and in
#: total): a previous part's file outside them is refused before any spend.
EXTEND_SOURCE_MIN_S = 2.0
EXTEND_SOURCE_MAX_S = 30.0
#: m-25129406: what of the owner's OWN video an «extend» part of a Clip continues — its
#: last seconds, at most these (the input video is billed too: fewer tokens, same idea).
EXTEND_OWN_SOURCE_MAX_S = 10.0
#: m-25188613: the only slack on the 2 s minimum — a float error, never a frame: Seedance
#: takes no reference video under 2 s, so 1.95 s is never read as 2.
EXTEND_SOURCE_MIN_SLACK_S = 1e-3
#: m-25188613: how far the editor's `end_s` may sit past the end of the owner's video
#: track and be held to it (a phone's AAC audio runs 20-46 ms past the picture; further
#: is `extend_own_video_past_end`, refused before any spend).
EXTEND_OWN_END_SLACK_S = 0.05
#: m-25188613: at most this much of a file reading longer than its picture (its audio past
#: the last frame) is credited on top of `EXTEND_OWN_END_SLACK_S` — a phone's 20-300 ms,
#: never a long audio track or a broken header hiding a stretch marked past the picture.
EXTEND_OWN_AUDIO_TAIL_MAX_S = 0.5

OwnTailRefusal = Literal["extend_own_video_short", "extend_own_video_past_end"]


class OwnTailRefused(ValueError):
    """The owner's stretch cannot be continued (m-25188613): `code` is the contract's
    refusal (`ai_parts.AI_PART_TEXTS`) the owner reads — never `part_failed`."""

    def __init__(self, code: OwnTailRefusal, detail: str) -> None:
        super().__init__(detail)
        self.code: OwnTailRefusal = code


@dataclass(frozen=True)
class OwnTail:
    """What of the owner's stretch an «extend» part sends: `[start_s, end_s)` of the file,
    `seconds` whole seconds — what is cut and what is quoted, from ONE measured end."""

    start_s: float
    end_s: float
    seconds: int


def own_tail_seconds(stretch_seconds: float) -> int:
    """m-25129406: the whole seconds of the owner's own stretch an «extend» part sends —
    its length rounded DOWN (a 4.71 s phone video gives 4 s, never 5 s the file does not
    have), at most `EXTEND_OWN_SOURCE_MAX_S`. What `cut_window(..., rounding="down")`
    cuts and what the quote is made with: one rule for both. A stretch under
    `EXTEND_SOURCE_MIN_S` (less `EXTEND_SOURCE_MIN_SLACK_S`, a float error) is a
    `ValueError` (the Clip refuses it first as `extend_own_video_short`). Pure."""
    import math  # noqa: PLC0415

    if not stretch_seconds >= EXTEND_SOURCE_MIN_S - EXTEND_SOURCE_MIN_SLACK_S:
        raise ValueError(f"own stretch of {stretch_seconds} s under {EXTEND_SOURCE_MIN_S:g} s")
    # a millisecond of slack: 4.9999 s read from a container is 5 s, not 4 (and 1.9995 s
    # is the 2 s minimum, never 1)
    whole = math.floor(stretch_seconds + EXTEND_SOURCE_MIN_SLACK_S)
    return max(int(EXTEND_SOURCE_MIN_S), min(whole, int(EXTEND_OWN_SOURCE_MAX_S)))


def own_end_slack(video_end_s: float, container_s: float | None = None) -> float:
    """m-25188613: how far past the video track's end (`video_end_s`, `probe`) the
    editor's `end_s` may sit and be held to it: `EXTEND_OWN_END_SLACK_S`, plus whatever
    the file itself reads longer than its picture (`container_s`, its header's length —
    the audio running past the last frame): a stretch the owner picked inside the file is
    never refused for the picture ending first. That credit is at most
    `EXTEND_OWN_AUDIO_TAIL_MAX_S`. Pure."""
    over = (container_s - video_end_s) if container_s is not None else 0.0
    return EXTEND_OWN_END_SLACK_S + min(max(0.0, over), EXTEND_OWN_AUDIO_TAIL_MAX_S)


def own_tail(
    start_s: float, end_s: float, *, video_end_s: float, container_s: float | None = None
) -> OwnTail:
    """m-25188613: the tail of the owner's stretch `[start_s, end_s)` an «extend» part
    sends, measured against the file's VIDEO TRACK (`video_end_s`, `probe`: last frame +
    1/fps — never the container's or the audio's length). `end_s` past it by at most
    `own_end_slack` is held to it (`cut.clamp_end`); the tail is `own_tail_seconds` of
    what is left, ending there. The producer and the bench cut and quote from this one
    result. Raises `OwnTailRefused` (`extend_own_video_past_end`,
    `extend_own_video_short`): when holding the end took off more than
    `EXTEND_OWN_END_SLACK_S` and what is left is under 2 s (or nothing), the reason is the
    end, not the length the owner sees marked. Pure."""
    from qualify_creative.video.cut import WindowUnavailable, clamp_end  # noqa: PLC0415

    try:
        end = clamp_end(end_s, video_end_s, own_end_slack(video_end_s, container_s))
    except WindowUnavailable as exc:
        raise OwnTailRefused("extend_own_video_past_end", str(exc)) from exc
    start = max(0.0, start_s)
    try:
        seconds = own_tail_seconds(end - start)
    except ValueError as exc:
        # marked long enough, short only once held to the picture: the end is the reason
        held_off = end_s - end > EXTEND_OWN_END_SLACK_S
        code: OwnTailRefusal = "extend_own_video_past_end" if held_off else "extend_own_video_short"
        raise OwnTailRefused(code, str(exc)) from exc
    return OwnTail(start_s=round(max(start, end - seconds), 4), end_s=end, seconds=seconds)


def own_video_ends(path: str | os.PathLike[str]) -> tuple[float, float | None]:
    """The owner's video file measured (m-25188613): its video track's end from its first
    frame (`probe`) and its header's length (`container_s`, None when it has none).
    Raises `VideoSourceError` for a file that cannot be read."""
    from qualify_creative.video._source import (  # noqa: PLC0415
        VideoSourceError,
        open_video,
        probe,
    )

    with open_video(path) as (container, stream):
        container_s = container.duration / 1_000_000 if container.duration is not None else None
        end = probe(container, stream).end_s
    if end is None:  # never with `need_end` (the default): a file read without its end
        raise VideoSourceError("unreadable", "the video's end could not be measured")
    return end, container_s


#: The child's own record of what it continued, next to its copied source video
#: (written once per revision before the vendor request is captured).
EXTEND_MANIFEST = "extend-source.json"

#: The statuses of a previous part whose vista previa can be continued.
_SHOWN = frozenset({"generated", "rejected", "approved"})
_MAKING = "drafting"


def extend_available() -> bool:
    """Whether «Sigue a la anterior» parts may be made now (`QUALIFY_PARTS_EXTEND`).
    An unknown value is logged and read as off: never a paid call by a typo."""
    value = os.environ.get(EXTEND_SWITCH, "off").strip().lower()
    if value in ("", "off"):
        return False
    if value == "draft":
        return True
    logger.error("%s must be off or draft, not %r: read as off", EXTEND_SWITCH, value)
    return False


def extend_visible_cut_on() -> bool:
    """Whether a trimmed previous part is sent cut (`QUALIFY_PARTS_EXTEND_VISIBLE_CUT`).
    An unknown value is logged and read as off."""
    value = os.environ.get(EXTEND_CUT_SWITCH, "off").strip().lower()
    if value in ("", "off"):
        return False
    if value == "on":
        return True
    logger.error("%s must be off or on, not %r: read as off", EXTEND_CUT_SWITCH, value)
    return False


def visible_cut(
    params: Mapping[str, Any] | None, file_s: float, visible: Visible | None = None
) -> tuple[float, float] | None:
    """m-25399878: the `(start_s, end_s)` of the previous part's file (`file_s` long) an
    «extend» part sends when that part is trimmed at its end, or None to send it whole.
    `visible`: what a Clip plays of it (`PreviousPart.visible`); None: what the join keeps
    (`part_join.part_span`). Trimmed means ending before what the part was made to last
    (`generation_seconds`, after `extend_offset`): the few frames a file runs over are not.
    The window is whole seconds (`cut_window`), at least `EXTEND_SOURCE_MIN_S`, ending at the
    last visible instant — or as early as the minimum allows — and never starting before an
    «extend» file's new stretch (`extend_offset`): older parts are never sent. Pure."""
    import math  # noqa: PLC0415

    # part_join imports this module
    from qualify_api.creative.part_join import part_span  # noqa: PLC0415

    if visible == WHOLE_FILE:
        return None
    start, visible_end = part_span(params) if visible is None else visible
    if visible_end is None:
        return None
    part = (params or {}).get("part")
    part = part if isinstance(part, Mapping) else {}
    shift = extend_offset(part)
    asked = _number(part.get("generation_seconds"))
    made_end = file_s if asked is None else min(file_s, shift + asked)
    if visible_end >= made_end - EXTEND_CUT_SLACK_S:
        return None
    end = max(visible_end, shift + EXTEND_SOURCE_MIN_S)
    seconds = min(
        math.ceil(visible_end - start - EXTEND_SOURCE_MIN_SLACK_S),
        math.floor(end - shift + EXTEND_SOURCE_MIN_SLACK_S),
        int(EXTEND_SOURCE_MAX_S),
    )
    seconds = max(int(EXTEND_SOURCE_MIN_S), seconds)
    cut_start = max(0.0, end - seconds)
    if end > file_s + EXTEND_SOURCE_MIN_SLACK_S:
        return None  # the minimum does not fit in the file
    if cut_start <= EXTEND_CUT_SLACK_S and end >= file_s - EXTEND_CUT_SLACK_S:
        return None  # the cut would be the whole file
    return round(cut_start, 4), round(end, 4)


def extend_output(*, output_s: float | None, input_s: float | None, asked_s: float) -> ExtendOutput:
    """What an `extend` task returned: `segment` (only the new stretch) or `whole` (the
    input then the new stretch). `QUALIFY_SEEDANCE_EXTEND_OUTPUT` decides:

    - `segment` (the default; EXT-001 measured 5.000 s back for 5 s asked): `segment`,
      unless the measured length sits closer to input + asked than to asked — then it is
      logged as `creative.extend.unexpected_whole` and read as `whole`, so a vendor change
      never shows the previous part twice;
    - `auto`: whichever reading the measured length is closer to;
    - `whole`: always `whole`.

    A length that cannot be read is `segment` (the join then keeps the first `asked_s`
    seconds, as for any part). An unknown value is logged and read as `segment`. Pure but
    for the switch and the log."""
    setting = os.environ.get(EXTEND_OUTPUT_SWITCH, SEGMENT).strip().lower()
    if setting == WHOLE:
        return WHOLE
    if setting not in ("", SEGMENT, "auto"):
        logger.error("%s must be segment, auto or whole, not %r", EXTEND_OUTPUT_SWITCH, setting)
        setting = SEGMENT
    if output_s is None or input_s is None or input_s <= 0:
        return SEGMENT
    reads_whole = abs(output_s - (input_s + asked_s)) < abs(output_s - asked_s)
    if not reads_whole:
        return SEGMENT
    if setting != "auto":
        logger.warning(
            "creative.extend.unexpected_whole output_s=%.3f input_s=%.3f asked_s=%.3f",
            output_s,
            input_s,
            asked_s,
        )
    return WHOLE


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def extend_offset(part: Mapping[str, Any] | None) -> float:
    """Where the NEW stretch starts in an `extend` part's file, in seconds: the input's
    length when the vendor returned the whole video, else 0. Pure."""
    if not isinstance(part, Mapping) or part.get("mode") != "extend":
        return 0.0
    extend = part.get("extend")
    if not isinstance(extend, Mapping) or extend.get("output") != WHOLE:
        return 0.0
    offset = _number(extend.get("input_seconds"))
    return offset if offset is not None and offset > 0 else 0.0


def new_stretch_end(part: Mapping[str, Any] | None, reported: float | None) -> float | None:
    """Where the new material ends inside a part's file by the length the vendor
    reported (None: nothing reported). An «extend» part that came back `whole` holds the
    previous part first: the report is the file's total length or only the new stretch's,
    whichever it is closer to (as `extend_output` reads it). Another part: the report.
    Pure."""
    offset = extend_offset(part)
    if part is None or reported is None or offset <= 0:
        return reported
    made = video_seconds_of(part.get("made_seconds"))
    if made is not None and made > offset:
        new: float | None = made - offset
    else:
        new = video_seconds_of(part.get("generation_seconds"))
    only_new = reported <= offset or (
        new is not None and abs(reported - new) < abs(reported - (offset + new))
    )
    return offset + reported if only_new else reported


def source_key(params: Mapping[str, Any] | None) -> str | None:
    """The file an `extend` part after this one continues: the part's raw vendor file
    (`params.part.raw_key`, the queue's byte-for-byte copy), else the file it kept as it
    came (`clean_key`: before the logo, never re-encoded). None when neither is known."""
    part = (params or {}).get("part")
    if not isinstance(part, Mapping):
        return None
    for name in ("raw_key", "clean_key"):
        value = part.get(name)
        if isinstance(value, str) and value:
            return value
    return None


def continued_key(params: Mapping[str, Any] | None) -> str | None:
    """The previous part's file this `extend` part continued (`params.part.extend.
    source_key`), or None for another part or one made before it was recorded."""
    part = (params or {}).get("part")
    extend = part.get("extend") if isinstance(part, Mapping) else None
    value = extend.get("source_key") if isinstance(extend, Mapping) else None
    return value if isinstance(value, str) and value else None


def extend_is_stale(
    *,
    continued: str | None,
    previous_source: str | None,
    own_made_at: float | None,
    previous_made_at: float | None,
) -> bool:
    """«Hay que rehacerla»: the part continued a file the previous part no longer shows.
    With both files known, they are compared (a restored older version of the previous
    part counts too); otherwise the previous vista previa being newer than this one
    decides, as before VE-13. Pure."""
    if continued and previous_source:
        return continued != previous_source
    if own_made_at is None or previous_made_at is None:
        return False
    return previous_made_at > own_made_at


@dataclass(frozen=True)
class SiblingPart:
    """One child of the video by parts, as the lookup needs it."""

    index: int
    draft_id: UUID
    status: str
    removed: bool = False
    purged: bool = False
    asset_id: UUID | None = None
    params: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class PreviousPart:
    """The previous part's file an `extend` part continues."""

    draft_id: UUID
    index: int
    asset_id: UUID | None
    key: str
    made_at: float | None
    #: m-25399878: its asset's params — what of the file the video shows (`visible_cut`)
    params: Mapping[str, Any] | None = None
    #: m-25399878: what a Clip plays of the file before the part that continues it
    #: (`clip_ai_parts.stretch_before`); None: no Clip, what the join keeps
    visible: Visible | None = None


@dataclass(frozen=True)
class PreviousLookup:
    """`ready` (with `source`), `waiting` (the previous part has no vista previa yet)
    or `missing` (no part before it: the plan was changed under it — a bug to log)."""

    state: Literal["ready", "waiting", "missing"]
    source: PreviousPart | None = None
    #: m-25205601 (D15): what the owner reads when the part fails for a `missing` previous
    #: part that was a try which did not come out (None: the usual text of a failed part)
    detail: str | None = None


#: m-25205601 (D15): a «Sigue a la anterior» try whose previous try failed, was purged or
#: expired fails without calling the provider; its vista previa is given back.
PREVIOUS_TRY_FAILED_TEXT = (
    "La parte anterior ya no está disponible, así que esta no se pudo hacer. "
    "No se descontó nada de tu plan."
)


def pick_previous(
    index: int,
    siblings: Sequence[SiblingPart],
    *,
    removed_indexes: Sequence[int] = (),
    parent_purged: bool = False,
    now: float | None = None,
) -> PreviousLookup:
    """The part right before `index` among the parts kept, and whether its vista previa
    can be continued now: made (`generated`/`rejected`/`approved`), not purged, its draft
    not expired, with a file. A previous index with no child yet (not created) or still
    being made is `waiting`. Pure."""
    removed = set(removed_indexes) | {s.index for s in siblings if s.removed}
    before = [i for i in range(index - 1, 0, -1) if i not in removed]
    if not before or parent_purged:
        return PreviousLookup("missing")
    wanted = before[0]
    previous = next((s for s in siblings if s.index == wanted and not s.removed), None)
    if previous is None or previous.status not in _SHOWN or previous.purged:
        return PreviousLookup("waiting")
    block = draft_state(previous.params)
    moment = time.time() if now is None else now
    if block is not None and draft_expired(block, moment):
        return PreviousLookup("waiting")
    key = source_key(previous.params)
    if key is None:
        return PreviousLookup("waiting")
    made = _number((block or {}).get("created_at"))
    return PreviousLookup(
        "ready",
        PreviousPart(
            draft_id=previous.draft_id,
            index=previous.index,
            asset_id=previous.asset_id,
            key=key,
            made_at=made,
            params=previous.params,
        ),
    )


def pick_previous_of_try(
    index: int,
    previous: SiblingPart | None,
    *,
    expired: bool = False,
    now: float | None = None,
) -> PreviousLookup:
    """m-25205601 (D14, D15): the file a «Sigue a la anterior» TRY (no Clip yet) continues —
    the try named by its `media.part.follows_try`, read as the one part right before `index`.
    Still being made: `waiting`. Made: `ready` like any previous part (`pick_previous`).
    Failed, purged, expired, removed or gone: `missing` WITH the owner's text, so the part
    fails without calling the provider and its vista previa goes back. Pure."""
    if previous is None or previous.removed or previous.purged or expired:
        return PreviousLookup("missing", detail=PREVIOUS_TRY_FAILED_TEXT)
    if previous.status == _MAKING:
        return PreviousLookup("waiting")
    if previous.status not in _SHOWN:
        return PreviousLookup("missing", detail=PREVIOUS_TRY_FAILED_TEXT)
    found = pick_previous(index, [replace(previous, index=index - 1)], now=now)
    if found.state == "waiting":
        # made, but its draft expired at the provider or it kept no file: nothing will ever
        # arrive for a try nobody can wake — it fails (and its vista previa goes back)
        return PreviousLookup("missing", detail=PREVIOUS_TRY_FAILED_TEXT)
    return found


class DbPreviousParts:
    """`media.PreviousParts` over Postgres, always as the owning tenant (`tenant_session`,
    RLS): a part of another business reads as missing.

    m-25205601 (D14): a «Sigue a la anterior» TRY has no parent yet — its previous part is the
    try its brief names (`media.part.follows_try`); once a Clip adopts both, the usual
    lookup among siblings finds the same draft and the same file."""

    def __call__(self, *, tenant_id: UUID, draft_id: UUID) -> PreviousLookup:
        with tenant_session(tenant_id) as session:
            me = (
                session.execute(
                    text("""
                    SELECT c.part_index, c.parent_draft_id,
                           p.media_purged_at IS NOT NULL AS parent_purged,
                           p.brief_id AS parent_brief_id,
                           p.active_version_id IS NOT NULL AS parent_made,
                           cb.media->'part'->>'follows_try' AS follows_try,
                           cb.media->'part'->>'index' AS own_index
                    FROM content_drafts c
                    JOIN content_briefs cb ON cb.id = c.brief_id
                    LEFT JOIN content_drafts p ON p.id = c.parent_draft_id
                    WHERE c.id = :d
                    """),
                    {"d": draft_id},
                )
                .mappings()
                .first()
            )
            if me is None:
                return PreviousLookup("missing")
            if me["parent_draft_id"] is None:
                if me["follows_try"] is None or me["own_index"] is None:
                    return PreviousLookup("missing")
                return self._of_try(session, UUID(str(me["follows_try"])), int(me["own_index"]))
            if me["part_index"] is None:
                return PreviousLookup("missing")
            rows = (
                session.execute(
                    text("""
                    SELECT c.id, c.part_index, c.status,
                           c.part_removed_at IS NOT NULL AS removed,
                           c.media_purged_at IS NOT NULL AS purged,
                           a.id AS asset_id, a.params
                    FROM content_drafts c
                    LEFT JOIN LATERAL (
                        SELECT id, params FROM image_assets a
                        WHERE a.draft_id = c.id AND a.version_id = c.active_version_id
                          AND a.media_type = 'video'
                        ORDER BY a.position, a.created_at LIMIT 1
                    ) a ON true
                    WHERE c.parent_draft_id = :p AND c.part_index < :i
                    """),
                    {"p": me["parent_draft_id"], "i": me["part_index"]},
                )
                .mappings()
                .all()
            )
        siblings = [
            SiblingPart(
                index=int(row["part_index"]),
                draft_id=row["id"],
                status=str(row["status"]),
                removed=bool(row["removed"]),
                purged=bool(row["purged"]),
                asset_id=row["asset_id"],
                params=row["params"] if isinstance(row["params"], Mapping) else None,
            )
            for row in rows
        ]
        found = pick_previous(
            int(me["part_index"]), siblings, parent_purged=bool(me["parent_purged"])
        )
        if found.source is None or not extend_visible_cut_on():
            return found
        return self._in_clip(
            tenant_id,
            me["parent_draft_id"],
            me["parent_brief_id"],
            bool(me["parent_made"]),
            draft_id,
            found,
        )

    @staticmethod
    def _in_clip(
        tenant_id: UUID,
        parent_id: UUID,
        brief_id: UUID,
        made: bool,
        draft_id: UUID,
        found: PreviousLookup,
    ) -> PreviousLookup:
        """m-25399878: under a Clip, what it plays of the previous part
        (`clip_ai_parts.stretch_before`, every read as the owning tenant); any other parent
        as it was. `brief_id`, `made`: the parent's, as the lookup read them (never
        `get_draft`, which locks the Clip's row). Never raises: what cannot be read is sent
        whole."""
        # both import this module's users
        from qualify_creative.enums import ContentKind  # noqa: PLC0415

        from qualify_api.creative.clip_ai_parts import (  # noqa: PLC0415
            PostgresAiPartsStore,
            stretch_before,
        )
        from qualify_api.creative.service import PostgresContentRepository  # noqa: PLC0415

        source = found.source
        assert source is not None
        try:
            brief = PostgresContentRepository().get_brief(tenant_id=tenant_id, brief_id=brief_id)
            if brief.kind is not ContentKind.CLIP or brief.media.part is not None:
                return found
            visible: Visible | None = stretch_before(
                tenant_id=tenant_id,
                clip_id=parent_id,
                brief=brief,
                previous_id=source.draft_id,
                follower_id=draft_id,
                store=PostgresAiPartsStore(),
                made=made,
            )
            if visible is None:
                logger.warning(
                    "part %s: what clip %s shows of the part before cannot be told: sent whole",
                    draft_id,
                    parent_id,
                )
                visible = WHOLE_FILE
        except Exception:  # noqa: BLE001 — the whole file is what was sent before
            logger.warning(
                "part %s: clip %s unreadable, previous part sent whole",
                draft_id,
                parent_id,
                exc_info=True,
            )
            visible = WHOLE_FILE
        return PreviousLookup("ready", replace(source, visible=visible))

    @staticmethod
    def _of_try(session: Session, previous_id: UUID, index: int) -> PreviousLookup:
        """The try right before a loose «Sigue a la anterior» try, read in the caller's
        session (RLS: another business's reads as gone)."""
        from qualify_api.creative.clip_ai_parts import CLIP_AI_PART_TRY_TTL  # noqa: PLC0415

        row = (
            session.execute(
                text("""
                SELECT c.id, c.status, c.created_at, c.parent_draft_id,
                       c.part_removed_at IS NOT NULL AS removed,
                       c.media_purged_at IS NOT NULL AS purged,
                       a.id AS asset_id, a.params
                FROM content_drafts c
                LEFT JOIN LATERAL (
                    SELECT id, params FROM image_assets a
                    WHERE a.draft_id = c.id AND a.version_id = c.active_version_id
                      AND a.media_type = 'video'
                    ORDER BY a.position, a.created_at LIMIT 1
                ) a ON true
                WHERE c.id = :p
                """),
                {"p": previous_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return pick_previous_of_try(index, None)
        # a try still loose has its days (D17); one a Clip adopted lives as long as the Clip
        expired = row["parent_draft_id"] is None and (
            row["created_at"] + CLIP_AI_PART_TRY_TTL < datetime.now(UTC)
        )
        previous = SiblingPart(
            index=index - 1,
            draft_id=row["id"],
            status=str(row["status"]),
            removed=bool(row["removed"]),
            purged=bool(row["purged"]),
            asset_id=row["asset_id"],
            params=row["params"] if isinstance(row["params"], Mapping) else None,
        )
        return pick_previous_of_try(index, previous, expired=expired)


def release_next_extend(session: Session, child_id: UUID) -> None:
    """VE-13 `waiting_previous`: a part settled (its vista previa made or failed, another
    version made or restored) — the «Sigue a la anterior» part right after it, still being
    made, runs its preparation again: with the previous vista previa there it is sent,
    otherwise it waits again (its job stays queued, nothing captured, nothing paid). In the
    caller's transaction. A part already made is never touched: «Hay que rehacerla» is
    the owner's to ask."""
    session.execute(
        text("""
        INSERT INTO creative_pipeline_runs AS r
            (tenant_id, draft_id, revision, phase, pipeline_version)
        SELECT n.tenant_id, n.id, n.revision, 'generation', n.pipeline_version
        FROM content_drafts c
        JOIN content_drafts n ON n.tenant_id = c.tenant_id
            AND n.parent_draft_id = c.parent_draft_id
        JOIN content_briefs nb ON nb.id = n.brief_id
        WHERE c.id = :child AND c.parent_draft_id IS NOT NULL
          AND n.status = 'drafting' AND n.part_removed_at IS NULL
          AND nb.media->'part'->>'mode' = 'extend'
          AND n.part_index = (
              SELECT min(k.part_index) FROM content_drafts k
              WHERE k.parent_draft_id = c.parent_draft_id AND k.part_removed_at IS NULL
                AND k.part_index > c.part_index
          )
        ON CONFLICT (tenant_id, draft_id, revision, phase)
        DO UPDATE SET dirty_version = r.dirty_version + 1
        """),
        {"child": child_id},
    )


def release_next_try_extend(session: Session, try_id: UUID) -> None:
    """m-25205601 (D15): a try settled (made or failed) — the «Sigue a la anterior» TRY that
    follows it (`media.part.follows_try`), still being made, runs its preparation again: with
    the previous file there it is sent, with the previous try failed it fails (no call to the
    provider) and its vista previa goes back, otherwise it waits again. The twin of
    `release_next_extend` for tries, in the caller's transaction; never touches a part
    already made."""
    session.execute(
        text("""
        INSERT INTO creative_pipeline_runs AS r
            (tenant_id, draft_id, revision, phase, pipeline_version)
        SELECT n.tenant_id, n.id, n.revision, 'generation', n.pipeline_version
        FROM content_drafts n
        JOIN content_briefs nb ON nb.id = n.brief_id
        WHERE n.status = 'drafting' AND n.part_removed_at IS NULL
          AND nb.media->'part'->>'mode' = 'extend'
          AND nb.media->'part'->>'follows_try' = :previous
        ON CONFLICT (tenant_id, draft_id, revision, phase)
        DO UPDATE SET dirty_version = r.dirty_version + 1
        """),
        {"previous": str(try_id)},
    )


def release_try_followers(session: Session, try_ids: Sequence[UUID]) -> None:
    """m-25205601 (D15): the tries in `try_ids` were failed by something other than their own
    run (the reaper, a Clip stopping its parts) — every «Sigue a la anterior» try still waiting
    for one of them runs its preparation again, finds it failed and fails with its vista
    previa given back. Idempotent: it only dirties runs of tries still `drafting`."""
    if not try_ids:
        return
    session.execute(
        text("""
        INSERT INTO creative_pipeline_runs AS r
            (tenant_id, draft_id, revision, phase, pipeline_version)
        SELECT n.tenant_id, n.id, n.revision, 'generation', n.pipeline_version
        FROM content_drafts n
        JOIN content_briefs nb ON nb.id = n.brief_id
        WHERE n.status = 'drafting' AND n.part_removed_at IS NULL AND n.try_key IS NOT NULL
          AND nb.media->'part'->>'mode' = 'extend'
          AND nb.media->'part'->>'follows_try' = ANY(CAST(:previous AS text[]))
        ON CONFLICT (tenant_id, draft_id, revision, phase)
        DO UPDATE SET dirty_version = r.dirty_version + 1
        """),
        {"previous": [str(i) for i in try_ids]},
    )


def release_followers_of_clip_parts(session: Session, clip_id: UUID) -> None:
    """m-25205601 (D15): a Clip stopped its parts (`stop_children`) — the loose «Sigue a la
    anterior» tries waiting for one of its ADOPTED tries (children with a `try_key`) are
    woken, so they fail and give their vista previa back instead of waiting for good."""
    ids = session.scalars(
        text("SELECT id FROM content_drafts WHERE parent_draft_id = :c AND try_key IS NOT NULL"),
        {"c": clip_id},
    ).all()
    release_try_followers(session, list(ids))


__all__ = [
    "EXTEND_CUT_SLACK_S",
    "EXTEND_CUT_SWITCH",
    "EXTEND_MANIFEST",
    "release_followers_of_clip_parts",
    "release_try_followers",
    "PREVIOUS_TRY_FAILED_TEXT",
    "EXTEND_OUTPUT_SWITCH",
    "EXTEND_OWN_AUDIO_TAIL_MAX_S",
    "EXTEND_OWN_END_SLACK_S",
    "EXTEND_OWN_SOURCE_MAX_S",
    "EXTEND_SOURCE_MAX_S",
    "EXTEND_SOURCE_MIN_S",
    "EXTEND_SOURCE_MIN_SLACK_S",
    "EXTEND_SWITCH",
    "SEGMENT",
    "WHOLE",
    "DbPreviousParts",
    "OwnTail",
    "OwnTailRefusal",
    "OwnTailRefused",
    "PreviousLookup",
    "PreviousPart",
    "SiblingPart",
    "continued_key",
    "extend_available",
    "extend_visible_cut_on",
    "extend_is_stale",
    "extend_offset",
    "new_stretch_end",
    "extend_output",
    "own_end_slack",
    "own_tail",
    "own_tail_seconds",
    "own_video_ends",
    "pick_previous",
    "pick_previous_of_try",
    "release_next_extend",
    "release_next_try_extend",
    "source_key",
    "visible_cut",
]
