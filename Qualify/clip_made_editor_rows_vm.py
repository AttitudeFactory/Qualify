"""m-25389196 «Editar video» on a made Clip: its blocks, texts and effects as what the shared
timeline and preview draw, and the codes of `clip_made_editor_vm` in the owner's words. Pure:
no Reflex state, no database.

Seconds of a made AI part are said counted from where its own video starts in the file
(`MadeBlock.made`), as «Recortar partes» says them; everything else is the file's."""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from qualify_api.creative.clip_ai_part_actions import (
    ALL_FILES_MISSING_TEXT,
    CANNOT_EDIT_TEXT,
    CLIP_BUSY_TEXT,
    CLIP_FAILED_TEXT,
    FILE_MISSING_TEXT,
    LAST_BLOCK_TEXT,
    PART_NOT_IN_VIDEO_TEXT,
    SWITCHED_OFF_TEXT,
    TRIM_SPLIT_TEXT,
    TRIM_STEP_TEXT,
    TRIM_TOO_SHORT_TEXT,
    TRIM_UNKNOWN_LENGTH_TEXT,
)
from qualify_api.creative.clip_avatar import AVATAR_EFFECT_CODE, AVATAR_EFFECT_TEXT
from qualify_creative.schemas import VideoTextLayer

from . import (
    ai_block_vm,
    clip_editor_vm,
    clip_joins_vm,
    clip_logo_vm,
    clip_photos_vm,
    clip_texts_vm,
)
from . import clip_made_editor_vm as vm
from . import editor_preview_contract as contract
from .edit_sequence import PreviewSequence, from_timeline
from .ui import timeline_vm

Media = list[dict[str, Any]]
_NAME_CHARS: Final = 24


def _first_sentence(text: str) -> str:
    """The fact of a text whose way out («Agregar», «Cortar»…) is not on this screen."""
    return text.partition(". ")[0].rstrip(".") + "."


_PHOTO_AT_MAX: Final = _first_sentence(clip_photos_vm.AT_MAX)
SOURCE_TOO_LONG: Final = _first_sentence(clip_editor_vm.SOURCE_TOO_LONG)

#: Why an operation on a block was not done, or a block has no trim (`Edit.problem`,
#: `MadeBlock.trim_code`).
_OPERATION_TEXTS: Final[Mapping[str, str]] = {
    "last_block": _first_sentence(LAST_BLOCK_TEXT),
    "part_not_in_video": PART_NOT_IN_VIDEO_TEXT,
    "trim_part_split": TRIM_SPLIT_TEXT,
    "trim_unknown_length": TRIM_UNKNOWN_LENGTH_TEXT,
    "trim_step": TRIM_STEP_TEXT,
    "trim_too_short": TRIM_TOO_SHORT_TEXT,
    "trim_out_of_range": ai_block_vm.TRIM_END_OFF,
    "too_short": clip_editor_vm.TOO_SHORT,
    "segment_source_too_long": SOURCE_TOO_LONG,
    "join_beside_avatar": clip_joins_vm.WITH_AVATAR,
}

#: Approved by the product owner on 2026-12-30.
DECIDED: Final = "Ya aprobaste o descartaste este video, así que no se puede editar."
QUEUE_OFF: Final = "Por ahora no se puede editar tu video. Vuelve a intentarlo más tarde."
LENGTHEN: Final = "Alarga un bloque para guardar tus cambios."
JOIN_GONE: Final = "Quitamos la unión del primer bloque, porque no tiene nada antes."
REFUSED: Final = (
    "No pudimos guardar tu video con estos cambios. Prueba con otros, o sal sin guardar para "
    "dejarlo como estaba."
)

#: Why the editor does not open (`MadeClipRead.reason`); any other: `CANNOT_EDIT_TEXT`.
_CLOSED_TEXTS: Final[Mapping[str, str]] = {
    "approved": DECIDED,
    "discarded": DECIDED,
    "has_final": DECIDED,
    "not_made": CLIP_BUSY_TEXT,
    "purged": ALL_FILES_MISSING_TEXT,
    "ai_parts_off": SWITCHED_OFF_TEXT,
    "queue_off": QUEUE_OFF,
}
#: Beside «¿En qué partes va?» when the video has an avatar: why it is not in the list.
NOT_OVER_AVATAR: Final = _first_sentence(AVATAR_EFFECT_TEXT)
#: The kinds of video that are never editable: the button says so instead of leading here.
NEVER_EDITABLE: Final = frozenset({"not_a_clip", "not_local_recipe", "character_scenes"})


def closed_text(reason: str, *, failed: bool = False) -> str:
    """Why this video cannot be edited, for a `MadeClipRead.reason`. `failed`: the piece on
    screen says it did not come out."""
    if reason == "not_made" and failed:
        return CLIP_FAILED_TEXT
    return _CLOSED_TEXTS.get(reason, CANNOT_EDIT_TEXT)


def operation_text(code: str) -> str:
    """Why a change was not made ("" for no code)."""
    return _OPERATION_TEXTS.get(code, clip_editor_vm.REFUSAL_GENERIC) if code else ""


# -- «Fotos y videos» ----------------------------------------------------------------------


def media(clip: vm.MadeClip, seconds: Mapping[str, float] | None = None) -> Media:
    """The blocks as the timeline's media. `seconds`: how long each own video is, by file,
    once the browser measured it (until then, as far as the saved video plays it, so a cut
    can be undone)."""
    known = dict(seconds or {})
    for saved in clip.brief.media.segments:
        known[saved.key] = max(float(known.get(saved.key) or 0.0), saved.end_s)
    out: Media = []
    counts = {"ai": 0, "avatar": 0}
    for at, (block, segment) in enumerate(
        zip(clip.blocks, vm.save_args(clip)["segments"], strict=True)
    ):
        item: dict[str, Any] = {
            "id": block.id,
            "key": segment.key,
            "speed": segment.speed,
            "rotate": segment.rotate,
        }
        if block.kind == "photo":
            item.update(kind="photo", dur=segment.end_s)
        else:
            item.update(
                kind={"ai_part": "ai", "avatar": "avatar"}.get(block.kind, "video"),
                src_start=segment.start_s,
                src_end=segment.end_s,
                src_len=max(known.get(segment.key, 0.0), segment.end_s),
            )
        if item["kind"] in counts:
            counts[item["kind"]] += 1
            item[f"{item['kind']}_n"] = counts[item["kind"]]
        use = segment.transition_in
        overlap = clip_joins_vm.overlap_s(use) if at and use is not None else 0.0
        if use is not None and overlap > 0:
            params = dict(use.params)
            spec = clip_joins_vm.specs().get(use.effect_id)
            item.update(
                join=use.effect_id,
                join_len=float(params.get("duration_s") or overlap),
                join_s=overlap,
                join_drawn=spec.drawn if spec is not None else "",
                join_dir=str(params.get("direction") or ""),
            )
            out[-1]["tail_s"] = overlap
        out.append(item)
    return out


def contract_segments(clip: vm.MadeClip) -> tuple[contract.SourceSegment, ...]:
    """The blocks as the joins' rules read them (`clip_joins_vm`)."""
    out = []
    for segment in vm.save_args(clip)["segments"]:
        use = segment.transition_in
        joined = None if use is None else contract.EffectUse(use.effect_id, use.version, use.params)
        out.append(
            contract.SourceSegment(
                segment.key,
                segment.start_s,
                segment.end_s,
                segment.speed,
                segment.rotate,
                segment.kind,
                joined,
            )
        )
    return tuple(out)


def block_name(items: Media, block_id: str) -> str:
    """«Foto 2», «Parte con IA 1», as the timeline shows it ("" when it is not there)."""
    return next(
        (timeline_vm.media_label(i, n) for n, i in enumerate(items, 1) if i["id"] == block_id), ""
    )


def trim_of(clip: vm.MadeClip, block_id: str) -> tuple[float, float, float] | None:
    """What an AI part plays, `(start, end, usable)`, counted from where its own video starts;
    None for any other block or one that cannot be trimmed."""
    block = next((b for b in clip.blocks if b.id == block_id), None)
    if block is None or block.kind != "ai_part" or block.made is None:
        return None
    shift, usable = block.made
    segment = block.segment
    start, end = round(segment.start_s - shift, 3), round(segment.end_s - shift, 3)
    return start, end, max(ai_block_vm.half_below(usable), end)


def media_rows(
    clip: vm.MadeClip,
    items: Media,
    *,
    missing: Collection[str] = (),
    strips: Mapping[str, Mapping[str, Any]] | None = None,
    paths: Mapping[str, str] | None = None,
) -> tuple[list[dict[str, str]], dict[str, list[dict[str, str]]]]:
    """`(rows, frames)` of «Fotos y videos»: each row with its bars (none on an avatar, nor on
    a part that cannot be trimmed), and each own video's frame strip by block. `missing`: the
    blocks whose file is gone, in the warning tone. `paths`: where each file loads from, for
    a photo's picture."""
    rows = timeline_vm.media_blocks(items)
    frames: dict[str, list[dict[str, str]]] = {}
    total = clip_editor_vm.media_total(items)
    for item, row in zip(items, rows, strict=True):
        row["warn"] = "1" if row["id"] in missing else ""
        row["handles"] = row["limit"] = ""
        if item["kind"] == "photo":
            row.update(clip_photos_vm.photo_row_fields(item["dur"]))
            if not row["warn"]:
                row["thumb"] = (paths or {}).get(item["key"], "")
            if item["dur"] >= timeline_vm.PHOTO_MAX_S:
                row["limit"] = _PHOTO_AT_MAX
            elif item["dur"] <= timeline_vm.PHOTO_MIN_S:
                row["limit"] = clip_photos_vm.AT_MIN
        elif item["kind"] == "video":
            piece = (item["src_start"], item["src_end"], item["speed"])
            row.update(clip_editor_vm.handle_fields(piece, item["src_len"]))
            drawn = timeline_vm.strip_draw(item, (strips or {}).get(item["key"]) or {})
            if drawn is not None:
                frames[row["id"]] = drawn[0]
                row.update(drawn[1])
        elif item["kind"] == "ai":
            # already made: its name and seconds where a part being made says its state
            secs = row["secs"]
            row.update(ai_state="ready", ai_state_word=f"{row['label']} · {secs}", ai_secs=secs)
            trim = trim_of(clip, row["id"])
            if trim is not None:
                row.update(
                    ai_block_vm.trim_handle_fields(
                        item["ai_n"],
                        *trim,
                        clip_seconds=total,
                        before_frames=clip_joins_vm.frames_of(item.get("join_s")),
                        after_frames=clip_joins_vm.frames_of(item.get("tail_s")),
                        fps=clip_joins_vm.rate(),
                        free_frames=clip_joins_vm.min_free_frames(),
                    )
                )
        if row["warn"]:  # said, not only coloured
            said = FILE_MISSING_TEXT.format(name=row["label"]).partition(". ")[0]
            row["name"] = f"{row['name']}. {said}."
    return rows, frames


def join_rows(
    clip: vm.MadeClip, items: Media, rows: Sequence[Mapping[str, str]], open_id: str
) -> list[dict[str, str]]:
    """The joins between blocks ([] with their switch off)."""
    if not clip_joins_vm.joins_enabled():
        return []
    return clip_joins_vm.join_rows(
        items,
        contract_segments(clip),
        local=True,
        open_id=open_id,
        starts=[float(row["start"]) for row in rows],
    )


# -- texts and effects ---------------------------------------------------------------------


def _position(value: VideoTextLayer) -> dict[str, float] | None:
    return None if value.position is None else value.position.model_dump()


def _texts(clip: vm.MadeClip, total: float) -> list[dict[str, Any]]:
    return [
        {
            "uid": item.id,
            "text": item.words,
            "start": item.value.start_s,
            "end": total if item.value.end_s is None else item.value.end_s,
            "place": item.value.place,
            "position": _position(item.value),
            "fade": item.value.fade_s,
            "layout": item.value.layout_id,
            "motion_in": item.value.motion_in,
            "motion_out": item.value.motion_out,
            "box_color": item.value.box_color,
            "text_color": item.value.text_color,
            "size": item.value.text_size,
        }
        for item in clip.texts
    ]


def overlays(clip: vm.MadeClip, total: float) -> list[dict[str, Any]]:
    """The texts, then the effects that show as a layer, each on the first row it fits."""
    out: list[dict[str, Any]] = [
        {**text, "id": text["uid"]}
        for text in clip_texts_vm.timeline_text_overlays(_texts(clip, total))
    ]
    lanes: list[list[tuple[float, float]]] = []
    for item in clip.effects:
        use = item.value
        effect = contract.effect_of(use.effect_id)
        if effect is None or not effect.preview_asset:
            continue
        start = 0.0 if use.start_s is None else use.start_s
        end = total if use.end_s is None else use.end_s
        lane = timeline_vm.first_free_row(lanes, (start, end))
        if lane is None:
            lane = len(lanes)
            lanes.append([])
        lanes[lane].append((start, end))
        strength = dict(use.params).get("intensity")
        out.append(
            {
                "id": item.id,
                "kind": "effect",
                "effect_id": use.effect_id,
                "label": effect.label,
                "start": start,
                "end": end,
                "lane": lane,
                "opacity": strength
                if isinstance(strength, int | float)
                else clip_editor_vm.effect_opacity(use.effect_id),
            }
        )
    return out


def clashes(clip: vm.MadeClip) -> list[tuple[str, str, str]]:
    """The texts on top of each other now, `(id, id, place)`: read from the Clip each time,
    so they stay named until he parts them (`Edit.clashing_texts` only names the new ones)."""
    return clip_texts_vm.text_clashes(_texts(clip, vm.total_seconds(clip)))


def overlay_rows(
    items: list[dict[str, Any]], total: float, *, clashing: Collection[str] = ()
) -> tuple[list[dict[str, str]], list[list[dict[str, str]]], list[dict[str, str]]]:
    """`(texts, effects by row, each row's names)`. `clashing`: the texts on top of each
    other, in the warning tone. An effect's row is only where it fits, so its help says the
    arrows that move it in time."""
    texts = [
        {**row, "warn": "1" if row["id"] in clashing else ""}
        for row in timeline_vm.overlay_blocks(items, "text", total)
    ]
    help_text = timeline_vm.TIME_HELP
    in_time = {"help": help_text, "help_id": timeline_vm.HELP_IDS[help_text]}
    effects = [{**row, **in_time} for row in timeline_vm.overlay_blocks(items, "effect", total)]
    count = max((int(row["lane"]) for row in effects), default=0) + 1
    lanes = [[row for row in effects if int(row["lane"]) == lane] for lane in range(count)]
    names = [
        {
            "index": str(lane),
            "name": clip_editor_vm.lane_name(lane + 1, count),
            "empty": clip_editor_vm.lane_empty_name(lane + 1, count),
        }
        for lane in range(count)
    ]
    return texts, lanes, names


def text_use(item: vm.MadeText) -> dict[str, object]:
    """A text as the text panel of «Crear» keeps one (`clip_texts_vm`)."""
    value = item.value
    motion_in = clip_texts_vm.normalize_motion_in(value.motion_in)
    return clip_texts_vm.normalize_text_use(
        {
            "uid": item.id,
            "text": item.words,
            "place": value.place,
            "position": _position(value),
            "start": value.start_s,
            "end": clip_texts_vm.OPEN_END if value.end_s is None else value.end_s,
            "fade": value.fade_s,
            "layout": value.layout_id,
            "motion_in": value.motion_in,
            "motion_out": value.motion_out,
            "exit_set": value.motion_out != clip_texts_vm.EXIT_WITH[motion_in],
            "box_color": value.box_color,
            "text_color": value.text_color,
            "size": value.text_size,
        }
    )


#: What the panel changes of a text, and the field of the recipe it is.
_TEXT_FIELDS: Final[Mapping[str, str]] = {
    "place": "place",
    "position": "position",
    "start": "start_s",
    "end": "end_s",
    "fade": "fade_s",
    "layout": "layout_id",
    "motion_in": "motion_in",
    "motion_out": "motion_out",
    "box_color": "box_color",
    "text_color": "text_color",
    "size": "text_size",
}


def text_value(
    value: VideoTextLayer, was: Mapping[str, object], now: Mapping[str, object], total: float
) -> VideoTextLayer:
    """`value` with only what the panel changed (`was` to `now`, both `text_use`): nothing
    else of it is written again. An end at the video's own is none."""
    new: dict[str, Any] = {
        field: now[key] for key, field in _TEXT_FIELDS.items() if now[key] != was[key]
    }
    if "layout_id" in new:
        new["layout_version"] = contract.TEXT_LAYOUT_VERSION
    for color in ("box_color", "text_color"):
        if color in new:
            new[color] = new[color] or None
    if "end_s" in new and not 0 < float(new["end_s"]) < total - 0.01:
        new["end_s"] = None
    return VideoTextLayer.model_validate({**value.model_dump(), **new}) if new else value


def new_text(use: Mapping[str, object], total: float) -> VideoTextLayer:
    """A text just put, still with nothing written (`clip_texts_vm.text_from_playhead`)."""
    plain = VideoTextLayer(
        text="·",
        layout_id=clip_texts_vm.LAYOUT_DEFAULT,
        layout_version=contract.TEXT_LAYOUT_VERSION,
    )
    blank = vm.MadeText("", plain, "", plain, vm.Anchor(None, total))
    return text_value(plain, text_use(blank), use, total)


#: Where a text's times are changed: here the tracks are over its panel, not under it.
TEXT_TIME_HOW: Final = "Para cambiarlo, arrastra las puntas de su bloque."


def text_panel(
    clip: vm.MadeClip, text_id: str, items: Media, palette: Sequence[str]
) -> tuple[dict[str, str], float, list[dict[str, str]]]:
    """`(row, fade, colours)` of the chosen text's panel, as «Crear» draws it; empty when it
    is not a text."""
    item = next((t for t in clip.texts if t.id == text_id), None)
    if item is None:
        return {}, clip_texts_vm.FADE_DEFAULT, []
    use = clip_texts_vm.resolve_text_uses([text_use(item)], items)[0]
    row = {**clip_texts_vm.text_panel_row(use, items, palette=palette), "id": item.id}
    row["time_line"] = f"{_first_sentence(row['time_line'])} {TEXT_TIME_HOW}"
    return row, item.value.fade_s, clip_texts_vm.box_color_rows(use, palette)


# -- where an effect may go ----------------------------------------------------------------


def effect_uses(clip: vm.MadeClip, total: float) -> list[dict[str, Any]]:
    """The effects as the rules of «Crear» read them (`clip_editor_vm`)."""
    layers = overlays(clip, total)
    return [{**item, "uid": item["id"]} for item in layers if item["kind"] == "effect"]


def avatar_spans(clip: vm.MadeClip) -> list[tuple[float, float]]:
    spans = vm.block_spans(clip)
    return [spans[block.id] for block in clip.blocks if block.kind == "avatar"]


def effect_part_ids(clip: vm.MadeClip) -> list[str]:
    """The blocks an effect may go on: any but an avatar."""
    return [block.id for block in clip.blocks if block.kind != "avatar"]


def effect_part_rows(
    clip: vm.MadeClip, items: Media, marked: Collection[str]
) -> list[dict[str, str]]:
    """«¿En qué partes va?»: the blocks an effect may go on, and when each plays."""
    allowed = effect_part_ids(clip)
    spans = clip_editor_vm.block_spans(items)
    rows = []
    for row in timeline_vm.media_blocks(items):
        if row["id"] not in allowed:
            continue
        start, end = spans[row["id"]]
        time = f"de {timeline_vm.clock_tenth(start)} a {timeline_vm.clock_tenth(end)}"
        rows.append(
            {
                "id": row["id"],
                "label": row["label"],
                "time": time,
                "name": f"{row['label']}, {time}",
                "on": "1" if row["id"] in marked else "",
            }
        )
    return rows


def group_seconds(clip: vm.MadeClip, group: Sequence[str]) -> tuple[float, float]:
    """When a group of blocks side by side plays, to the hundredth inside it: until the next
    block starts, so an effect on it never reaches an avatar after it."""
    spans = vm.block_spans(clip)
    ids = [block.id for block in clip.blocks]
    after = ids.index(group[-1]) + 1
    end = spans[ids[after]][0] if after < len(ids) else vm.total_seconds(clip)
    start = spans[group[0]][0]
    return math.ceil(start * 100 - 1e-6) / 100, math.floor(end * 100 + 1e-6) / 100


def effect_bounds(start: float, end: float, total: float) -> dict[str, float | None]:
    """An effect's seconds as the recipe keeps them: none when it covers the whole video."""
    last = math.floor(total * 100 + 1e-6) / 100
    if start <= 0.01 and end >= last - 0.01:
        return {"start_s": None, "end_s": None}
    return {"start_s": round(max(start, 0.0), 2), "end_s": round(min(end, last), 2)}


def effect_choices(ids: Sequence[str], category: str, chosen: str) -> list[dict[str, str]]:
    """The effects to put, the business's own first. `chosen`: the filter."""
    kinds = {effect_id: clip_editor_vm.effect_categories(effect_id) for effect_id in ids}
    rows = []
    for effect_id in clip_editor_vm.filter_effects(ids, kinds, business=category, chosen=chosen):
        mine = bool(category and category in kinds[effect_id])
        names = [clip_editor_vm.CATEGORY_LABELS.get(kind, kind) for kind in kinds[effect_id]]
        label = clip_editor_vm.effect_label(effect_id)
        rows.append(
            {
                "id": effect_id,
                "label": label,
                "category": "" if mine or chosen in kinds[effect_id] else ", ".join(names),
                "mine": "1" if mine else "",
                "put_label": clip_editor_vm.put_label(label, mine=mine),
            }
        )
    return rows


def effect_room(clip: vm.MadeClip, effect_id: str, groups: int) -> str:
    """Why `groups` more of `effect_id` do not fit ("" = they do)."""
    room = clip_editor_vm.EFFECTS_MAX - len(clip.effects)
    if room <= 0:
        return clip_editor_vm.EFFECTS_FULL
    if groups > room:
        return clip_editor_vm.effects_room_line(groups, room)
    most = clip_editor_vm.effect_max_uses(effect_id)
    if sum(1 for e in clip.effects if e.value.effect_id == effect_id) + groups > most:
        return clip_editor_vm.effect_repeat_full_line(clip_editor_vm.effect_label(effect_id), most)
    return ""


def effect_time(
    clip: vm.MadeClip, effect_id: str, start: float, end: float
) -> tuple[float, float, str]:
    """`(start, end, why)`: where an effect asked to show from `start` to `end` ends up —
    inside the video, never over an avatar nor another use of the same effect. Moved whole it
    takes the room there is; a bar stops at the edge. `why`: what stopped it ("" = nothing),
    with the seconds it had when it cannot go there at all."""
    total = vm.total_seconds(clip)
    uses = effect_uses(clip, total)
    use = next((u for u in uses if u["uid"] == effect_id), None)
    if use is None:
        return start, end, ""
    old = (float(use["start"]), float(use["end"]))
    avatars = avatar_spans(clip)
    others = [
        (float(u["start"]), float(u["end"]))
        for u in uses
        if u["uid"] != effect_id and u["effect_id"] == use["effect_id"]
    ]
    walls = [*others, *avatars]
    least = min(contract.SEGMENT_MIN_SECONDS, old[1] - old[0])

    def over(a: float, b: float) -> bool:
        return any(a < after - 1e-6 and before < b - 1e-6 for before, after in avatars)

    moved_start, moved_end = abs(start - old[0]) > 0.005, abs(end - old[1]) > 0.005
    if moved_start and moved_end:
        length = old[1] - old[0]
        start = min(max(start, 0.0), max(total - length, 0.0))
        end = start + length
        fit = clip_editor_vm.fit_in_gap((start, end), walls, total, least)
        if fit is None:
            why = AVATAR_EFFECT_TEXT if over(start, end) else clip_editor_vm.EFFECT_NO_ROOM_LINE
            return (*old, why)
        cut = fit[1] - fit[0] < length - 0.015
        return (*fit, clip_editor_vm.EFFECT_TRIMMED_TAIL if cut else "")
    if moved_start:
        wanted = min(max(start, 0.0), old[1] - least)
        start, end = clip_editor_vm.clamp_edge("start", wanted, old, walls), old[1]
        return start, end, AVATAR_EFFECT_TEXT if over(wanted, end) else ""
    if moved_end:
        wanted = max(min(end, total), old[0] + least)
        start, end = old[0], clip_editor_vm.clamp_edge("end", wanted, old, walls)
        return start, end, AVATAR_EFFECT_TEXT if over(start, wanted) else ""
    return (*old, "")


def preview(
    items: Media,
    layers: Sequence[Mapping[str, Any]],
    sources: Mapping[str, str],
    assets_root: Path,
) -> PreviewSequence:
    """The preview in sequence. A made AI part or avatar plays its own video."""
    urls = {}
    for effect_id in {str(o["effect_id"]) for o in layers if o["kind"] == "effect"}:
        effect = contract.effect_of(effect_id)
        if effect is not None:
            url = contract.preview_effect_url(effect, assets_root)
            backend = contract.is_backend_effect_url(url)
            urls[effect_id] = clip_editor_vm.SEQ_BASE + url if backend else url
    played = [i if i["kind"] == "photo" else {**i, "kind": "video"} for i in items]
    shown = from_timeline(played, layers, dict(sources), effect_urls=urls)
    # a block the browser cannot load is named as the timeline names it
    blocks = tuple(
        dataclasses.replace(block, label=timeline_vm.media_label(item, n))
        for n, (item, block) in enumerate(zip(items, shown.blocks, strict=True), start=1)
    )
    return dataclasses.replace(shown, blocks=blocks)


# -- what is said --------------------------------------------------------------------------


def _short(words: str) -> str:
    """A text as a notice names it: its first words, on one line."""
    line = " ".join(words.split())
    return line if len(line) <= _NAME_CHARS else line[: _NAME_CHARS - 1].rstrip() + "…"


def item_names(clip: vm.MadeClip, ids: Collection[str]) -> list[str]:
    """The texts («…», cut short) and effects of `ids`, as the timeline names them."""
    texts = [f"«{_short(t.value.text)}»" for t in clip.texts if t.id in ids and not t.blank]
    effects = [clip_editor_vm.effect_label(e.value.effect_id) for e in clip.effects if e.id in ids]
    return [*texts, *effects]


def shorter_line(names: Sequence[str]) -> str:
    """«Hola» ahora dura menos. / «Hola» y Vapor ahora duran menos. ("" = none)."""
    if not names:
        return ""
    if len(names) == 1:
        return f"{names[0]} ahora dura menos."
    return f"{', '.join(names[:-1])} y {names[-1]} ahora duran menos."


def after_line(before: vm.MadeClip, edit: vm.Edit) -> str:
    """What a change did besides what he asked for ("" = nothing to say): the texts and
    effects that left with a block, the ones cut to the video's new end or elsewhere, and
    the join of a block that became the first one."""
    gone = clip_editor_vm.effects_gone_line(
        item_names(before, {*edit.dropped_texts, *edit.dropped_effects})
    )
    total = vm.total_seconds(edit.clip)
    cut = {*edit.shortened_texts, *edit.shortened_effects}
    at_end = {
        item.id
        for item in (*edit.clip.texts, *edit.clip.effects)
        if item.id in cut and (item.value.end_s is None or item.value.end_s >= total - 0.05)
    }
    fitted = clip_editor_vm.fitted_line(item_names(edit.clip, at_end))
    shorter = shorter_line(item_names(edit.clip, cut - at_end))
    join = JOIN_GONE if edit.dropped_join else ""
    return " ".join(line for line in (gone, fitted, shorter, join) if line)


def removed_line(items: Media, block_id: str) -> str:
    """«Quitaste la foto 2.», said with the number it had."""
    for n, item in enumerate(items, start=1):
        if item["id"] == block_id:
            if item["kind"] == "ai":
                return ai_block_vm.removed_line(item["ai_n"])
            if item["kind"] == "avatar":
                return f"Quitaste el avatar {item['avatar_n']}."
            return clip_editor_vm.removed_line(item["kind"], n)
    return ""


def returned_line(clip: vm.MadeClip, items: Media, item_id: str) -> str:
    """«Devolvimos la foto 2.» / «Devolvimos «Ven hoy».»: what «Deshacer» brought back, named
    as «Quitaste …» named it."""
    if item_id == clip_logo_vm.BLOCK:
        return clip_logo_vm.RETURNED_LINE
    gone = _first_sentence(removed_line(items, item_id))
    name = gone.removeprefix("Quitaste ").rstrip(".")
    name = name or next(iter(item_names(clip, [item_id])), "")
    return f"Devolvimos {name}." if name else ""


def missing_text(items: Media, missing: Collection[str]) -> str:
    """The first block whose file is gone, named; all of them gone, nothing can be edited."""
    gone = [str(item["id"]) for item in items if item["id"] in missing]
    if not gone:
        return ""
    if len(gone) == len(items):
        return ALL_FILES_MISSING_TEXT
    return FILE_MISSING_TEXT.format(name=block_name(items, gone[0]))


def codes_text(codes: Sequence[str], clip: vm.MadeClip, *, refused: bool = False) -> str:
    """Why the video cannot be saved as it is, for `clip_made_editor_vm.problems` ("" = it
    can, or this screen has no words for it: the server says so on saving). `refused`: the
    server did not take the recipe, which always has words."""
    if not codes:
        return ""
    if "local_length_out_of_range" in codes:
        seconds = vm.total_seconds(clip)
        line = clip_editor_vm.length_out_of_range_line(seconds)
        if seconds < clip_editor_vm.LOCAL_MIN_SECONDS:
            # the way out it offers is not on this screen
            return f"{_first_sentence(line)} {LENGTHEN}"
        return line
    if "segment_source_too_long" in codes:
        return SOURCE_TOO_LONG
    if AVATAR_EFFECT_CODE in codes:
        return AVATAR_EFFECT_TEXT
    room = clip_joins_vm.room_problems(contract_segments(clip))
    if room:
        return room[min(room)]
    if "too_many_texts" in codes:
        return clip_texts_vm.too_many_texts_line(len(clip.texts))
    if "texts_overlap" in codes:
        found = clashes(clip)
        if found:
            return clip_texts_vm.clash_line(found[0][2])
    effects = clip_editor_vm.effects_problem(
        [
            contract.EffectUse(
                e.value.effect_id, e.value.version, start_s=e.value.start_s, end_s=e.value.end_s
            )
            for e in clip.effects
        ]
    )
    if effects:
        return effects
    said = clip_editor_vm.refusal_line(codes)
    if said != clip_editor_vm.RECIPE_REFUSED:
        return said
    return REFUSED if refused else ""
