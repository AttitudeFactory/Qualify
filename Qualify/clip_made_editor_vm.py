"""m-25389196 «Editar video» on a made Clip, the pure half: the saved recipe (`segments`,
texts, effects, each block's `transition_in`, the owner's logo) as blocks, texts and effects
with an id of their own, the operations of the editor on them, and back to the arguments of
`ClipAiPartActions.rearrange`. No Reflex state, no database, no texts for the owner: what
an operation cannot do comes back as a code.

Nothing the owner did not touch is rebuilt: a block keeps its stored `SourceSegment`, a
text its `VideoTextLayer`, an effect its `EffectUse` (id, version and parameters), so the
round trip is identical. Times are seconds of the video that comes out (speed applied,
minus what the joins overlap), as the server reads them.

A text or effect belongs to the block where it starts and follows it. Its seconds are
always worked out from the value the owner last gave it and the geometry it was given on
(`Anchor`), never from an earlier result, so undoing a move or a trim restores it whole.
Confirmed rules:

- one that covers the whole video belongs to no block and keeps covering it;
- a trim keeps its duration; one that ended inside its block does not leave it, and a text
  of a trimmed block ends where the next one in its place starts, if it stays long enough;
- one whose own block changed length keeps at least 1 s (or what it lasted, if less),
  starting earlier inside its block when it has to; a block shorter than that leaves it the
  block's length. Moving or trimming another block never shifts it inside its own, unless
  the end of the video would leave it less than that: then it starts just early enough;
- two texts of one place that such a change leaves on top of each other: the earlier one
  ends where the later starts, if it stays long enough; else they are left so, named in
  `Edit.clashing_texts`, and `problems` says `texts_overlap`;
- a text with no end that starts in the last block lasts until its block ends, and has no
  end again when that block is last; one that starts earlier keeps none. Once saved, a
  text with no end is read by where it starts: one moved to the last block and saved is a
  text of the last block from then on;
- the join of a block that becomes the first one goes out as a cut, and comes back when
  the move is undone. A stored join beside an avatar stays; a new one is not offered.

The limits are the server's own: `problems` runs the checks `rearrange` runs before it
writes.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal
from uuid import UUID

from pydantic import ValidationError
from qualify_api.creative.clip_ai_part_actions import LogoEdit, trim_problem, trimmable
from qualify_api.creative.clip_ai_parts import (
    AiPartVideo,
    ClipAiPartsRefused,
    has_ai_part_blocks,
)
from qualify_api.creative.clip_avatar import AVATAR_EFFECT_CODE, joined_avatar_effect_problems
from qualify_api.creative.clip_final import CLIP_FINAL_FAILED, CLIP_FINAL_PENDING
from qualify_api.creative.draft_mode import (
    DRAFT_FINAL,
    DRAFT_FINAL_READY,
    DRAFT_FINAL_SCHEDULED,
    DRAFT_RENDERING,
    draft_state,
)
from qualify_api.creative.fsm import APPROVED, GENERATED, PUBLISHED, REJECTED, STAGED
from qualify_api.creative.video_pipeline.local import is_local_recipe
from qualify_api.creative.video_pipeline.recipe import (
    transition_frames,
    unbuilt_recipe_problems,
    validate_brief_recipe,
)
from qualify_creative.schemas import (
    ClipLogo,
    ContentBrief,
    EffectUse,
    SourceSegment,
    VideoTextLayer,
)
from qualify_creative.video.speed import SPEED_FPS

from . import clip_editor_vm as cevm
from . import clip_logo_vm
from . import clip_texts_vm as ctv
from . import editor_preview_contract as contract

BlockKind = Literal["photo", "video", "ai_part", "avatar"]

#: A text or effect that starts this close to 0 and ends this close to the end covers the
#: whole video.
_WHOLE_SLACK_S = 0.05
_EPS = 1e-6
#: Stored starts are rounded to the millisecond and the blocks' are not: two rounded seconds
#: this close are the same one.
_ROUNDED_S = 2e-3


# -- can it be opened ----------------------------------------------------------------------


def open_reason(
    brief: ContentBrief,
    *,
    status: str,
    made: bool,
    child: bool = False,
    has_final: bool = False,
    purged: bool = False,
    has_ai_parts: bool = False,
    ai_parts_on: bool = True,
    queue_on: bool = True,
) -> str:
    """Why this Clip cannot be opened in the editor, as a code ("" = it can):
    `not_a_clip`, `not_local_recipe`, `character_scenes`, `approved`, `discarded`,
    `not_made`, `has_final`, `purged`, `ai_parts_off`, `queue_off` (the generation queue
    is off: saving would be refused). Only what «Por aprobar» shows as
    waiting for the owner (`generated`) opens. `made`: it has a done version."""
    if child or brief.media.part is not None:
        return "not_a_clip"
    if not is_local_recipe(brief):
        return "not_local_recipe"
    media = brief.media
    if media.character_scenes or media.clip_avatar_block:
        return "character_scenes"
    if status in (APPROVED, STAGED, PUBLISHED):
        return "approved"
    if status == REJECTED:
        return "discarded"
    if status != GENERATED or not made:
        return "not_made"
    if media.clip_avatar_plan or has_ai_part_blocks(brief):
        return "not_made"
    if has_final:
        return "has_final"
    if purged:
        return "purged"
    if has_ai_parts and not ai_parts_on:
        return "ai_parts_off"
    if not queue_on:
        return "queue_off"
    return ""


def has_final(video_params: Mapping[str, Any] | None) -> bool:
    """Whether a video's asset params say it has a 1080p final, or one on its way or
    failed."""
    if "clip_final" in (video_params or {}):
        return True
    block = draft_state(video_params) or {}
    return block.get("status") in (
        CLIP_FINAL_PENDING,
        CLIP_FINAL_FAILED,
        DRAFT_RENDERING,
        DRAFT_FINAL_READY,
        DRAFT_FINAL_SCHEDULED,
        DRAFT_FINAL,
    )


# -- the model -----------------------------------------------------------------------------


@dataclass(frozen=True)
class PartFile:
    """A file of the recipe that is an AI part's: the part and its kept video."""

    part_id: UUID
    video: AiPartVideo | None


@dataclass(frozen=True)
class MadeBlock:
    """One block of the video. `segment` is the stored stretch until the owner changes
    it. An AI part may only be trimmed inside `made` (`(where its own video starts in the
    file, usable seconds)`); `trim_code` says why it has none. `logo_painted`: its video was
    made with the logo already on it."""

    id: str
    kind: BlockKind
    segment: SourceSegment
    part_id: UUID | None = None
    made: tuple[float, float] | None = None
    trim_code: str = ""
    logo_painted: bool = False


@dataclass(frozen=True)
class Anchor:
    """The geometry a text's or effect's own seconds were given on: its block's
    `(start, end)` (None for the whole video) and the video's length."""

    span: tuple[float, float] | None
    total: float


@dataclass(frozen=True)
class MadeText:
    """One text; `block_id` is the block it belongs to ("" = the whole video). `value` is
    what goes out now, `base` what the owner (or the stored recipe) gave it on `anchor`.
    `typed` is the field as he is typing it (None = nobody typed in it): with nothing
    written the text is not in the video (`blank`), and it is back, where it was, with its
    first letter."""

    id: str
    value: VideoTextLayer
    block_id: str
    base: VideoTextLayer
    anchor: Anchor
    typed: str | None = None

    @property
    def words(self) -> str:
        """What the field shows."""
        return self.value.text if self.typed is None else self.typed

    @property
    def blank(self) -> bool:
        return not self.words.strip()


@dataclass(frozen=True)
class MadeEffect:
    """One effect, as `MadeText`."""

    id: str
    value: EffectUse
    block_id: str
    base: EffectUse
    anchor: Anchor


@dataclass(frozen=True)
class MadeClip:
    """The made Clip as the editor holds it. `brief` is the stored one, never changed.
    `logo`: the one drawn over the video (`clip_logo_vm.Logo`, {} = none)."""

    brief: ContentBrief
    blocks: tuple[MadeBlock, ...]
    texts: tuple[MadeText, ...]
    effects: tuple[MadeEffect, ...]
    next_id: int = 1
    logo: clip_logo_vm.Logo = field(default_factory=dict)


@dataclass(frozen=True)
class Edit:
    """What an operation left. `problem` (a code, "" = done): refused, `clip` unchanged.
    For the screen to tell the owner: `dropped_texts` / `dropped_effects`, the ids that
    left with a removed block; `shortened_texts` / `shortened_effects`, the ids that now
    show for less time without him asking for it; `clashing_texts`, the ids this operation
    left showing on top of each other in one place; `dropped_join`, the block whose join now
    goes out as a cut because it became the first one."""

    clip: MadeClip
    problem: str = ""
    dropped_texts: tuple[str, ...] = ()
    dropped_effects: tuple[str, ...] = ()
    shortened_texts: tuple[str, ...] = ()
    shortened_effects: tuple[str, ...] = ()
    clashing_texts: tuple[str, ...] = ()
    dropped_join: str = ""


# -- the timeline --------------------------------------------------------------------------


def _join_dropped(blocks: Sequence[MadeBlock], at: int) -> bool:
    """Whether block `at`'s stored join cannot go out where it is now: the first block
    joins with nothing. The stored first block (`block-1`) is left as it was."""
    return at == 0 and blocks[0].segment.transition_in is not None and blocks[0].id != "block-1"


def _segments_of(blocks: Sequence[MadeBlock]) -> tuple[SourceSegment, ...]:
    return tuple(
        block.segment.model_copy(update={"transition_in": None})
        if _join_dropped(blocks, at)
        else block.segment
        for at, block in enumerate(blocks)
    )


def _timeline(
    blocks: Sequence[MadeBlock],
) -> tuple[dict[str, tuple[float, float]], float]:
    """Each block's `(start, end)` in the video and the video's length: a join makes the
    next block start before the one before it ends."""
    spans: dict[str, tuple[float, float]] = {}
    at = 0.0
    for index, (block, segment) in enumerate(zip(blocks, _segments_of(blocks), strict=True)):
        if index:
            at -= transition_frames(segment.transition_in, rate=SPEED_FPS) / SPEED_FPS
        spans[block.id] = (at, at + segment.output_seconds)
        at += segment.output_seconds
    return spans, at


def block_spans(clip: MadeClip) -> dict[str, tuple[float, float]]:
    """Each block's `(start, end)` seconds of the video, by block id, in order."""
    spans, _total = _timeline(clip.blocks)
    return {key: (round(a, 3), round(b, 3)) for key, (a, b) in spans.items()}


def total_seconds(clip: MadeClip) -> float:
    """How long the video comes out."""
    return round(_timeline(clip.blocks)[1], 3)


def _whole(value: VideoTextLayer | EffectUse, total: float) -> bool:
    if value.start_s is None:
        return True
    return value.start_s <= _WHOLE_SLACK_S and (
        value.end_s is None or value.end_s >= total - _WHOLE_SLACK_S
    )


def _owner(clip: MadeClip, value: VideoTextLayer | EffectUse) -> str:
    spans, total = _timeline(clip.blocks)
    if _whole(value, total):
        return ""
    found = clip.blocks[0].id
    for block in clip.blocks:
        if spans[block.id][0] <= (value.start_s or 0.0) + _WHOLE_SLACK_S:
            found = block.id
    return found


def _anchor(clip: MadeClip, block_id: str) -> Anchor:
    spans, total = _timeline(clip.blocks)
    return Anchor(spans[block_id] if block_id else None, total)


def _retimed(base: Any, start: float, end: float | None) -> Any:
    """`base` at `start`-`end`; `base` itself when those are its own seconds."""
    start, end = round(start, 3), None if end is None else round(end, 3)
    same_end = end == base.end_s or (
        end is not None and base.end_s is not None and abs(end - base.end_s) < 1e-3
    )
    if abs(start - base.start_s) < 1e-3 and same_end:
        return base
    return base.model_copy(update={"start_s": start, "end_s": end})


def _place(
    item: MadeText | MadeEffect, spans: Mapping[str, tuple[float, float]], total: float
) -> Any:
    """The item's value on this timeline, from its base and anchor alone."""
    base, anchor = item.base, item.anchor
    start, end = base.start_s, base.end_s
    if start is None:
        return base
    resized = abs(total - anchor.total) > _EPS
    if not item.block_id:
        if resized and end is not None:
            covers = end >= anchor.total - _WHOLE_SLACK_S
            end = total if covers else min(end, total)
        return _retimed(base, start, end)
    was, now = anchor.span, spans[item.block_id]
    assert was is not None
    if not resized and abs(now[0] - was[0]) <= _EPS and abs(now[1] - was[1]) <= _EPS:
        return base
    duration = None if end is None else end - start
    keep = ctv.MIN_S if duration is None else min(ctv.MIN_S, duration)
    offset = max(start - was[0], 0.0)
    if abs((now[1] - now[0]) - (was[1] - was[0])) > _EPS:  # its own block changed length
        offset = min(offset, max(now[1] - now[0] - keep, 0.0))
    begin = now[0] + offset
    finish = None
    if end is None:
        # no end, from the last block: until its block ends while another comes after it
        if was[1] >= anchor.total - _EPS and now[1] < total - _EPS:
            finish = now[1]
    else:
        finish = begin + duration
        if end <= was[1] + _EPS:  # it ended inside its block: it stays inside
            finish = min(finish, now[1])
        finish = min(finish, total)
    # the end of the video leaves it too little: it starts just early enough, in its block
    keep = min(ctv.MIN_S, anchor.total - start if duration is None else duration)
    if (finish is None or finish >= total - _EPS) and total - begin < keep - _EPS:
        begin = max(total - keep, now[0])
    return _retimed(base, begin, finish)


def _given_over(text: VideoTextLayer, other: VideoTextLayer) -> bool:
    """Whether `other`'s own seconds already start inside `text`'s own."""
    return text.end_s is None or other.start_s < text.end_s - _EPS


def _pulled_back(item: MadeText, spans: Mapping[str, tuple[float, float]]) -> bool:
    """Whether it starts earlier inside its block than its own seconds say."""
    was = item.anchor.span
    if was is None or item.base.start_s is None:
        return False
    now = spans[item.block_id][0]
    return item.value.start_s - now < item.base.start_s - was[0] - _ROUNDED_S


def _cut_clashes(
    texts: Sequence[MadeText], spans: Mapping[str, tuple[float, float]], total: float
) -> tuple[MadeText, ...]:
    """A text ends where the next one in its place starts, when its block's length changed
    or that next one had to start earlier, and it keeps the least a text lasts; else
    `problems` says they clash. Two texts given on top of each other are left so."""
    out = []
    for item in texts:
        was = item.anchor.span
        if was is not None and not item.blank and item.value.position is None:
            now = spans[item.block_id]
            resized = abs((now[1] - now[0]) - (was[1] - was[0])) > _EPS
            value = item.value
            end = total if value.end_s is None else value.end_s
            later = [
                other.value.start_s
                for other in texts
                if not other.blank
                and other.value.position is None
                and other.value.place == value.place
                and value.start_s + _EPS < other.value.start_s < end - _EPS
                and not _given_over(item.base, other.base)
                and (resized or _pulled_back(other, spans))
            ]
            if later and min(later) - value.start_s >= ctv.MIN_S - _EPS:
                item = replace(item, value=_retimed(item.base, value.start_s, min(later)))
        out.append(item)
    return tuple(out)


def _settle(clip: MadeClip) -> MadeClip:
    """Every text and effect placed again on the clip's blocks."""
    spans, total = _timeline(clip.blocks)
    texts = tuple(replace(t, value=_place(t, spans, total)) for t in clip.texts)
    effects = tuple(replace(e, value=_place(e, spans, total)) for e in clip.effects)
    return replace(clip, texts=_cut_clashes(texts, spans, total), effects=effects)


# -- loading and saving --------------------------------------------------------------------


def _logo_painted(video: AiPartVideo | None) -> bool:
    made = (video.params or {}).get("part") if video is not None else None
    return isinstance(made, Mapping) and isinstance(made.get("logo"), Mapping)


def _made_window(brief: ContentBrief, video: AiPartVideo | None) -> tuple[Any, str]:
    try:
        _at, shift, usable = trimmable(brief, video)
    except ClipAiPartsRefused as refused:
        return None, refused.code
    return (shift, usable), ""


def load(
    brief: ContentBrief,
    *,
    parts: Mapping[str, PartFile] | None = None,
    avatar_keys: Collection[str] = (),
) -> MadeClip:
    """The stored recipe as the editor holds it. `parts`: by stretch key, the files that
    are an AI part's (`AiPartsStore.played`); `avatar_keys`: the ones that are one of the
    Clip's own avatars (`generated_sources`)."""
    parts = parts or {}
    blocks = []
    for number, segment in enumerate(brief.media.segments, start=1):
        block = MadeBlock(f"block-{number}", "video", segment)
        part = parts.get(segment.key)
        if segment.kind == "photo":
            block = replace(block, kind="photo")
        elif part is not None:
            made, code = _made_window(brief, part.video)
            block = replace(
                block,
                kind="ai_part",
                part_id=part.part_id,
                made=made,
                trim_code=code,
                logo_painted=_logo_painted(part.video),
            )
        elif segment.key in avatar_keys:
            block = replace(block, kind="avatar")
        blocks.append(block)
    media = brief.media
    clip = MadeClip(brief, tuple(blocks), (), (), logo=clip_logo_vm.of_brief(media))

    def items(kind: type, prefix: str, values: Sequence[Any]) -> tuple[Any, ...]:
        found = []
        for n, value in enumerate(values, start=1):
            owner = _owner(clip, value)
            found.append(kind(f"{prefix}-{n}", value, owner, value, _anchor(clip, owner)))
        return tuple(found)

    texts = items(MadeText, "text", media.text_layers)
    effects = items(MadeEffect, "effect", media.effects)
    number = max(len(texts), len(effects)) + 1
    return replace(clip, texts=texts, effects=effects, next_id=number)


def _logo_edit(clip: MadeClip) -> LogoEdit | None:
    """What saving does with the logo; None when it is the stored one, which is left alone."""
    saved = clip_logo_vm.of_brief(clip.brief.media)
    logo = clip.logo
    if logo == saved:
        return None
    if not logo:
        return LogoEdit(None)
    key = str(logo["key"])
    spot = ClipLogo(x=logo["x"], y=logo["y"], width=logo["width"])
    return LogoEdit(spot, None if key == saved.get("key") else key)


def save_args(clip: MadeClip) -> dict[str, Any]:
    """`segments`, `text_layers`, `effects` and, only when he changed it, `logo` for
    `ClipAiPartActions.rearrange`."""
    args: dict[str, Any] = {
        "segments": _segments_of(clip.blocks),
        "text_layers": tuple(t.value for t in clip.texts if not t.blank),
        "effects": tuple(e.value for e in clip.effects),
    }
    logo = _logo_edit(clip)
    if logo is not None:
        args["logo"] = logo
    return args


def changed(clip: MadeClip) -> bool:
    """Whether saving would differ from the stored recipe."""
    media = clip.brief.media
    return save_args(clip) != {
        "segments": media.segments,
        "text_layers": media.text_layers,
        "effects": media.effects,
    }


def problems(clip: MadeClip, tenant_id: UUID | None = None) -> tuple[str, ...]:
    """The codes of every rule the recipe breaks as it is now (the server's checks of
    `rearrange`: length, joins, overlaps, counts, no smoke, embers or steam over an
    avatar); () when it can be saved."""
    media = clip.brief.media
    args = save_args(clip)
    logo = args.pop("logo", None)
    logo_change: dict[str, Any] = {}
    # as `rearrange` writes it
    if logo is not None and logo.placement is None:
        logo_change = {"clip_logo": None, "brand_logo_key": None}
    elif logo is not None:
        logo_change["clip_logo"] = logo.placement.model_dump()
        if logo.key is not None:
            logo_change["brand_logo_key"] = logo.key
            logo_change["brand_logo_reference_keys"] = tuple(
                k for k in media.brand_logo_reference_keys if k != logo.key
            )
    try:
        fresh = ContentBrief.model_validate(
            {
                **clip.brief.model_dump(),
                "media": {
                    **media.model_dump(),
                    **logo_change,
                    **{
                        name: tuple(v.model_dump() for v in values) for name, values in args.items()
                    },
                },
            }
        )
    except ValidationError as error:
        return tuple(str(found["type"]) for found in error.errors())
    found = (
        *validate_brief_recipe(fresh, tenant_id=tenant_id),
        *unbuilt_recipe_problems(fresh),
    )
    codes = tuple(problem.code for problem in found)
    avatars = [at for at, block in enumerate(clip.blocks) if block.kind == "avatar"]
    if joined_avatar_effect_problems(args["effects"], args["segments"], avatars):
        codes = (*codes, AVATAR_EFFECT_CODE)
    return codes


# -- the operations ------------------------------------------------------------------------


def set_logo(clip: MadeClip, logo: Mapping[str, object]) -> Edit:
    """The video's logo as `logo` ({} = none); the same `clip` when nothing changes."""
    if dict(logo) == clip.logo:
        return Edit(clip)
    return Edit(replace(clip, logo=dict(logo)))


def _overlaps(clip: MadeClip) -> set[tuple[str, str]]:
    """The pairs of texts of one place that show at the same time."""
    total = _timeline(clip.blocks)[1]

    def span(value: VideoTextLayer) -> tuple[float, float]:
        return (value.start_s or 0.0, total if value.end_s is None else value.end_s)

    found = set()
    shown = [text for text in clip.texts if not text.blank and text.value.position is None]
    for at, one in enumerate(shown):
        for other in shown[at + 1 :]:
            a, b = span(one.value), span(other.value)
            if one.value.place == other.value.place and a[0] < b[1] - _EPS and b[0] < a[1] - _EPS:
                found.add((one.id, other.id))
    return found


def _done(before: MadeClip, after: MadeClip, *, asked: str = "", **dropped: Any) -> Edit:
    """The `Edit` from `before` to `after`. `asked`: the text or effect the owner is
    changing."""
    old_total, new_total = _timeline(before.blocks)[1], _timeline(after.blocks)[1]

    def shortened(olds: Sequence[Any], news: Sequence[Any]) -> tuple[str, ...]:
        shown = {item.id: item.value for item in olds}
        found = []
        for item in news:
            was, now = shown.get(item.id), item.value
            if was is None or item.id == asked or not item.block_id or now.start_s is None:
                continue
            if was.end_s is None and now.end_s is None:
                continue  # still until the end of the video
            was_end = old_total if was.end_s is None else was.end_s
            now_end = new_total if now.end_s is None else now.end_s
            if now_end - now.start_s < was_end - was.start_s - 1e-3:
                found.append(item.id)
        return tuple(found)

    clashing = {key for pair in _overlaps(after) - _overlaps(before) for key in pair}
    first = after.blocks[0]
    lost = _join_dropped(after.blocks, 0) and first.id != before.blocks[0].id
    return Edit(
        after,
        shortened_texts=shortened(before.texts, after.texts),
        shortened_effects=shortened(before.effects, after.effects),
        clashing_texts=tuple(t.id for t in after.texts if t.id in clashing),
        dropped_join=first.id if lost else "",
        **dropped,
    )


def _index(clip: MadeClip, block_id: str) -> int | None:
    return next((i for i, block in enumerate(clip.blocks) if block.id == block_id), None)


def _relaid(clip: MadeClip, blocks: Sequence[MadeBlock]) -> Edit:
    """`clip` with `blocks`, its texts and effects moved with theirs; those of a block
    that left go with it."""
    present = {block.id for block in blocks}

    def split(items: Sequence[Any]) -> tuple[tuple[Any, ...], tuple[str, ...]]:
        kept = tuple(i for i in items if not i.block_id or i.block_id in present)
        return kept, tuple(i.id for i in items if i not in kept)

    texts, dropped_texts = split(clip.texts)
    effects, dropped_effects = split(clip.effects)
    fresh = _settle(replace(clip, blocks=tuple(blocks), texts=texts, effects=effects))
    return _done(clip, fresh, dropped_texts=dropped_texts, dropped_effects=dropped_effects)


def move_block(clip: MadeClip, block_id: str, to: int) -> Edit:
    """The block to place `to` (from 0); its texts and effects go with it."""
    at = _index(clip, block_id)
    if at is None:
        return Edit(clip, "unknown_block")
    blocks = list(clip.blocks)
    block = blocks.pop(at)
    blocks.insert(min(max(to, 0), len(blocks)), block)
    return _relaid(clip, blocks)


def remove_block(clip: MadeClip, block_id: str) -> Edit:
    """The block out, with its texts and effects (`dropped_*` say which); never the last
    one (`last_block`)."""
    at = _index(clip, block_id)
    if at is None:
        return Edit(clip, "unknown_block")
    if len(clip.blocks) == 1:
        return Edit(clip, "last_block")
    return _relaid(clip, [b for b in clip.blocks if b.id != block_id])


def _with_segment(clip: MadeClip, at: int, segment: SourceSegment) -> Edit:
    blocks = list(clip.blocks)
    blocks[at] = replace(blocks[at], segment=segment)
    return _relaid(clip, blocks)


def trim_block(
    clip: MadeClip,
    block_id: str,
    start_s: float,
    end_s: float,
    *,
    source_seconds: float | None = None,
) -> Edit:
    """The stretch of its file the block plays (a photo: from 0 to how long it shows).
    An AI part stays inside what was made, by the server's trim rules (`trim_*`); an
    avatar is never trimmed (`avatar_not_trimmable`). `source_seconds`: the length of an
    own video, when the screen has measured it."""
    at = _index(clip, block_id)
    if at is None:
        return Edit(clip, "unknown_block")
    block = clip.blocks[at]
    old = block.segment
    if (start_s, end_s) == (old.start_s, old.end_s):
        return Edit(clip)
    # back to the stored stretch is always allowed, even off the trim's steps
    stored = clip.brief.media.segments[int(block.id.removeprefix("block-")) - 1]
    if abs(start_s - stored.start_s) < _EPS and abs(end_s - stored.end_s) < _EPS:
        segment = old.model_copy(update={"start_s": stored.start_s, "end_s": stored.end_s})
        return _with_segment(clip, at, stored if segment == stored else segment)
    if block.kind == "avatar":
        return Edit(clip, "avatar_not_trimmable")
    if block.kind == "ai_part":
        if block.made is None:
            return Edit(clip, block.trim_code)
        shift, usable = block.made
        refused = trim_problem(round(start_s - shift, 3), round(end_s - shift, 3), usable)
        if refused is not None:
            return Edit(clip, refused[0])
    elif block.kind == "video":
        if start_s < 0 or (
            source_seconds is not None and end_s > source_seconds + cevm.SOURCE_SLACK_SECONDS
        ):
            return Edit(clip, "outside_video")
        if end_s - start_s < cevm.trim_min_source(old.speed) - _EPS:
            return Edit(clip, "too_short")
        if cevm.source_too_long(start_s, end_s):
            return Edit(clip, "segment_source_too_long")
    try:
        segment = SourceSegment.model_validate(
            {**old.model_dump(), "start_s": round(start_s, 3), "end_s": round(end_s, 3)}
        )
    except ValidationError as error:
        return Edit(clip, str(error.errors()[0]["type"]))
    return _with_segment(clip, at, segment)


def set_join(clip: MadeClip, block_id: str, use: EffectUse | None) -> Edit:
    """How the block blends with the one before it (None or «corte» = a cut). Whether it
    fits is `problems`'."""
    at = _index(clip, block_id)
    if at is None:
        return Edit(clip, "unknown_block")
    if use is not None and use.effect_id == contract.CUT_EFFECT_ID:
        use = None
    if use is not None and use != clip.blocks[at].segment.transition_in:
        if at == 0:
            return Edit(clip, "transition_on_first_block")
        if "avatar" in (clip.blocks[at - 1].kind, clip.blocks[at].kind):
            return Edit(clip, "join_beside_avatar")
    blocks = list(clip.blocks)
    block = blocks[at]
    blocks[at] = replace(block, segment=block.segment.model_copy(update={"transition_in": use}))
    return _relaid(clip, blocks)


def _added(clip: MadeClip, kind: type, prefix: str, value: Any) -> Any:
    owner = _owner(clip, value)
    return kind(f"{prefix}-{clip.next_id}", value, owner, value, _anchor(clip, owner))


def _edited(clip: MadeClip, item: Any, value: Any) -> Any:
    """`item` as the owner now wants it. Its anchor only changes when he moved it in time:
    otherwise the new words or parameters go on the seconds it already had."""
    if (value.start_s, value.end_s) == (item.value.start_s, item.value.end_s):
        base = value.model_copy(update={"start_s": item.base.start_s, "end_s": item.base.end_s})
        if (base.start_s, base.end_s) == (value.start_s, value.end_s):
            base = value
        return replace(item, base=base)
    owner = _owner(clip, value)
    return replace(item, block_id=owner, base=value, anchor=_anchor(clip, owner))


def add_text(clip: MadeClip, value: VideoTextLayer, *, blank: bool = False) -> Edit:
    """One more text, on the block where it starts. `blank`: nothing written yet."""
    item = _added(clip, MadeText, "text", value)
    if blank:
        item = replace(item, typed="")
    fresh = replace(clip, texts=(*clip.texts, item), next_id=clip.next_id + 1)
    return _done(clip, _settle(fresh))


def change_text(clip: MadeClip, text_id: str, value: VideoTextLayer) -> Edit:
    """The text as `value`."""
    if not any(t.id == text_id for t in clip.texts):
        return Edit(clip, "unknown_text")
    texts = tuple(_edited(clip, t, value) if t.id == text_id else t for t in clip.texts)
    return _done(clip, _settle(replace(clip, texts=texts)), asked=text_id)


def _credited(clip: MadeClip, text_id: str, value: VideoTextLayer) -> VideoTextLayer:
    """A stored text says it came from «Mejorar con IA» only while it says the same words."""
    stored = {f"text-{n}": t for n, t in enumerate(clip.brief.media.text_layers, start=1)}
    was = stored.get(text_id)
    if was is None or not was.suggested:
        return value
    marks = ("suggested", "prompt_version", "model_id")
    if value.text == was.text:
        return value.model_copy(update={name: getattr(was, name) for name in marks})
    return value.model_copy(update={"suggested": False, "prompt_version": None, "model_id": None})


def type_text(clip: MadeClip, text_id: str, words: str, value: VideoTextLayer) -> Edit:
    """What he is typing in the text's field, with the look it takes (`value`). Its words go
    out without the spaces around them; with none it leaves the video until he writes again."""
    if not any(t.id == text_id for t in clip.texts):
        return Edit(clip, "unknown_text")
    said = words.strip()
    if said:
        value = _credited(clip, text_id, value.model_copy(update={"text": said}))
    texts = tuple(
        replace(_edited(clip, t, value), typed=words) if t.id == text_id else t for t in clip.texts
    )
    return _done(clip, _settle(replace(clip, texts=texts)), asked=text_id)


def drop_blank(clip: MadeClip) -> MadeClip:
    """Without the texts that say nothing: one left empty is not kept."""
    texts = tuple(t for t in clip.texts if not t.blank)
    return clip if len(texts) == len(clip.texts) else _settle(replace(clip, texts=texts))


def remove_text(clip: MadeClip, text_id: str) -> Edit:
    """The text out."""
    if not any(t.id == text_id for t in clip.texts):
        return Edit(clip, "unknown_text")
    texts = tuple(t for t in clip.texts if t.id != text_id)
    return _done(clip, _settle(replace(clip, texts=texts)))


def add_effect(clip: MadeClip, value: EffectUse) -> Edit:
    """One more effect, on the block where it starts."""
    item = _added(clip, MadeEffect, "effect", value)
    fresh = replace(clip, effects=(*clip.effects, item), next_id=clip.next_id + 1)
    return _done(clip, _settle(fresh))


def change_effect(clip: MadeClip, effect_id: str, value: EffectUse) -> Edit:
    """The effect as `value`."""
    if not any(e.id == effect_id for e in clip.effects):
        return Edit(clip, "unknown_effect")
    effects = tuple(_edited(clip, e, value) if e.id == effect_id else e for e in clip.effects)
    return _done(clip, _settle(replace(clip, effects=effects)), asked=effect_id)


def remove_effect(clip: MadeClip, effect_id: str) -> Edit:
    """The effect out."""
    if not any(e.id == effect_id for e in clip.effects):
        return Edit(clip, "unknown_effect")
    effects = tuple(e for e in clip.effects if e.id != effect_id)
    return _done(clip, _settle(replace(clip, effects=effects)))
