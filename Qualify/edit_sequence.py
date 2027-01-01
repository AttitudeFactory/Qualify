"""The preview in sequence (ED-01b m-25029106): what the BROWSER needs to play a whole
video — every block in order on ONE clock, the final video's time — and nothing else.

This module never changes the recipe: it READS `editor_preview_contract` (the recipe v2
of ED-15) and the timeline's rows (`ui.timeline_vm`) and builds a `PreviewSequence`, a
plain, JSON-ready object the preview script (`assets/edit-preview.js`, sequence mode)
plays. It is never stored, never sent to the backend, and imports nothing from
`qualify_creative`.

Where each field comes from:

- From the recipe (`PartRecipe`, one part): each block in `segments` order — a video's
  `key`, `src_start`/`src_end` (`SourceSegment.start_s/end_s`), `speed` and `rotate`; a
  still photo (`SourceSegment.kind == "photo"`: from 0 to `end_s`, at speed 1) gives its
  `key`, `rotate` and `dur` (= `end_s - start_s`, 1–5 s). Its texts (`text_layers`, up to
  `TEXT_LAYERS_MAX`): `text`, `place`, `start`/`end` (`VideoTextLayer`, seconds of the
  part's output — one part, so the final video's); its effects' ids and `start`/`end`
  (`EffectUse`, `None` = the whole video).
- Browser-only (never in the recipe): each block's playable `url` (`PreviewSource.url`),
  its `poster`, and an effect's loop `url` and `blend` (`PreviewEffect`).

How `VideoRecipe.parts` and the media's parts line up is ED-07's: this module plays one
part's recipe (`from_recipe`) or the timeline's rows (`from_timeline`).

The clock: block `n` starts where block `n-1` ends (`out_start`/`out_end`, no gaps); a
video lasts `(src_end - src_start) / speed`, a photo its `dur`. Texts and effects show
while `start <= t < end`. The browser plays at most ×16 (`PREVIEW_RATE_MAX`): above it
the screen says the preview is slower (`slower`).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from . import editor_preview_contract as contract

_PHOTO = "photo"
_VIDEO = "video"
#: ED-07 (m-25026638): a «parte con IA» on the timeline (`ui.timeline_vm.AI_KIND`), timed
#: like a video at ×1 from 0 to its seconds; its name and its mark (design 01).
_AI = "ai"
_AI_NAME = "Parte con IA {n}"
_AI_MARK = "{name} · se crea al tocar «Crear»"
#: m-25112921: an avatar on the timeline (`ui.timeline_vm.AVATAR_KIND`) is not made yet
#: either: it plays as an AI block's card — its name and the same mark (a test keeps this
#: name equal to `clip_avatar_vm.NAME`).
_AVATAR = "avatar"
_AVATAR_NAME = "Avatar {n}"
_DECIMALS = 3

# -- m-25188444: what an AI part not made yet shows in the preview (design signed by
# Deivid on 2026-11-30, docs/mockups/guia-vista-previa/notas.md §3) ---------------------

#: The guide's capsule over the reel's stretch: «Igual al original» and «Sigue a la
#: anterior» follow it (D5b); «Nueva, inspirada en el original» takes it as an idea (P2-B).
GUIDE_LABEL = "Así lo hará la IA (guía del reel)"
IDEA_LABEL = "Idea del reel: la IA la hará nueva"
#: Its fixed short form in a frame under 9rem (P3-A); the whole phrase stays its name.
GUIDE_SHORT = "Guía del reel"
IDEA_SHORT = "Idea del reel"
#: Its second line, only while paused (P6-A).
GUIDE_STOP = "No es tu video final."
#: Its accessible name with the sound on: the reel never sounds (P4-A, icon `volume-x`).
GUIDE_QUIET = "{label}, sin sonido"
#: Over the owner's description (D9b), and the line after a missing one (D10).
BRIEF_KEY = "Así lo hará la IA (lo que contaste)"
BRIEF_QUOTE = "«{text}»"
BRIEF_MISSING_NEXT = "Tócala en la pista para contarlo."
#: The modes that follow the reel's stretch (the rest take it as an idea).
_GUIDE_MODES = frozenset({"edit", "extend"})


def _r(value: float) -> float:
    return round(float(value), _DECIMALS)


@dataclass(frozen=True)
class PreviewBlock:
    """One block of the «Fotos y videos» track, placed on the final video's clock.

    `kind` "video": `src_start`→`src_end` of `key`'s source at `speed`, turned `rotate`.
    `kind` "photo": `key`'s picture shown `dur` seconds, turned `rotate`. `url` "" = nothing the
    browser can load (the block is still timed: the sequence never stops on it)."""

    key: str
    kind: str
    out_start: float
    out_end: float
    url: str = ""
    poster: str = ""
    label: str = ""
    src_start: float = 0.0
    src_end: float = 0.0
    speed: float = 1.0
    rotate: int = 0
    dur: float = 0.0
    #: m-25114465: how it comes in over the block before it — "" a cut, "fade" or
    #: "wipe" (the server's `DRAWN_TRANSITIONS`) for `join_s` seconds, a wipe towards
    #: `join_dir`. The preview only approximates it (`edit-sequence-core.js` `joinFrame`).
    join: str = ""
    join_s: float = 0.0
    join_dir: str = ""
    #: ED-07 (m-25026638): a «parte con IA» not made yet shows its poster with this mark
    #: («Parte con IA 1 · se crea al tocar «Crear»», `.q-ai-mark`); "" on every other block.
    mark: str = ""
    #: m-25188444 (D1): what that AI part shows under its mark. `guide_url` the reel's
    #: stored copy, played muted from `guide_start` to `guide_end` (s of the reel), held
    #: on its last frame when the part is longer, dimmed, with its capsule
    #: `guide_label` / `guide_short` (`guide_quiet` with the sound on, `guide_stop`
    #: paused). Without it (or when it does not load) `brief` — the owner's description
    #: in «», or the missing one's sentence — over `backdrop` (D9: a picture, "" = the
    #: dark card), with `brief_key` above it ("" for a missing one). `guide_said` (its
    #: `guide_said_quiet` with the sound on) and `brief_said` are what a pause announces
    #: once. All "" on every other block.
    guide_url: str = ""
    guide_start: float = 0.0
    guide_end: float = 0.0
    guide_label: str = ""
    guide_short: str = ""
    guide_quiet: str = ""
    guide_stop: str = ""
    guide_said: str = ""
    guide_said_quiet: str = ""
    brief: str = ""
    brief_key: str = ""
    brief_said: str = ""
    backdrop: str = ""

    @property
    def seconds(self) -> float:
        return self.out_end - self.out_start


@dataclass(frozen=True)
class PreviewOverlay:
    """A text or an effect on the final video's clock: shown while
    `start <= t < end`. A text has `text`/`place`; an effect its `effect_id`, its
    loop (`url` "" = not drawn: the file does not exist yet) and its `opacity` — ED-04
    (m-25026627): the library's default intensity, which with the «screen» blend is
    what the final video's compose does (humo 0,6, brasas 0,5, vapor 0,5).

    ED-13 (m-25029108): a text also carries how it is drawn and moves — its `layout`
    (`contract.VIDEO_TEXT_LAYOUTS`), `fade` (s), `motion_in` / `motion_out` — so the
    preview's script animates it on the same clock (`edit-sequence-core.js` `textFrame`)."""

    kind: str  # "text" | "effect"
    start: float
    end: float
    text: str = ""
    place: str = "bottom"
    effect_id: str = ""
    label: str = ""
    url: str = ""
    blend: str = "screen"
    opacity: float = 1.0
    layout: str = contract.TEXT_LAYOUT_ID
    fade: float = contract.VIDEO_TEXT_FADE_DEFAULT_S
    motion_in: str = contract.VIDEO_TEXT_MOTION_IN_DEFAULT
    motion_out: str = contract.VIDEO_TEXT_MOTION_OUT_DEFAULT
    #: ED-13: the colour picked for «Franja» / «Recuadro de tu color» ("" = the default).
    box_color: str = ""
    #: ED-13 round 3: «Sin fondo»'s letters' colour ("" = white).
    text_color: str = ""
    #: ED-13 round 4: the letters' size («Mediana» = what the preview always drew).
    size: str = contract.VIDEO_TEXT_SIZE_DEFAULT
    #: Where the owner moved the text, its centre as `(x, y)` fractions (None = at `place`).
    position: tuple[float, float] | None = None
    #: The text's block on the timeline (what the preview chooses when it is taken).
    id: str = ""


@dataclass(frozen=True)
class PreviewSequence:
    """Everything the preview plays, in order. `total` = the last block's end."""

    blocks: tuple[PreviewBlock, ...] = ()
    texts: tuple[PreviewOverlay, ...] = ()
    effects: tuple[PreviewOverlay, ...] = field(default=())

    @property
    def total(self) -> float:
        return self.blocks[-1].out_end if self.blocks else 0.0

    @property
    def slower(self) -> bool:
        """Some block plays faster than a browser can show (×16)."""
        return any(contract.preview_is_slower(b.speed) for b in self.blocks)

    def block_at(self, t: float) -> int:
        """The index of the block shown at final time `t` (-1 with no blocks); `t` past
        the end is the last block."""
        if not self.blocks:
            return -1
        for index, block in enumerate(self.blocks):
            if t < block.out_end:
                return index
        return len(self.blocks) - 1

    def overlays_at(self, t: float) -> tuple[list[int], list[int]]:
        """Which texts and effects show at final time `t` (their indexes)."""
        texts = [i for i, o in enumerate(self.texts) if o.start <= t < o.end]
        effects = [i for i, o in enumerate(self.effects) if o.start <= t < o.end]
        return texts, effects

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": _r(self.total),
            "slower": self.slower,
            "blocks": [_block_dict(b) for b in self.blocks],
            "texts": [asdict(o) for o in self.texts],
            "effects": [asdict(o) for o in self.effects],
        }

    def to_json(self) -> str:
        """What the preview's `data-edit-seq` attribute carries."""
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))


def _block_dict(block: PreviewBlock) -> dict[str, Any]:
    """A block as the script reads it. ED-07 review: `mark` only on a «parte con IA» not
    made yet — a sequence with none (every one with `QUALIFY_CLIP_AI_PARTS` off) is the
    same JSON as before."""
    data = asdict(block)
    if not data["mark"]:
        del data["mark"]
    # m-25188444: the guide's fields only on an AI part that has them (a guide that
    # starts at 0:00 keeps its 0) — the switch off (no AI part) leaves the JSON as before
    kept = {"guide_": bool(data["guide_url"]), "brief": bool(data["brief"])}
    for name in _GUIDE_FIELDS:
        if not kept["guide_" if name.startswith("guide_") else "brief"]:
            del data[name]
    return data


_GUIDE_FIELDS = (
    "guide_url",
    "guide_start",
    "guide_end",
    "guide_label",
    "guide_short",
    "guide_quiet",
    "guide_stop",
    "guide_said",
    "guide_said_quiet",
    "brief",
    "brief_key",
    "brief_said",
    "backdrop",
)


def ai_part_shows(
    n: int,
    mark: str,
    *,
    mode: str,
    description: str,
    guide_url: str = "",
    guide_start: float = 0.0,
    guide_end: float = 0.0,
    backdrop: str = "",
    missing: str = "",
) -> dict[str, Any]:
    """m-25188444: the guide's fields of «Parte con IA `n`» (`PreviewBlock`): its reel's
    stretch with the capsule its `mode` asks for (D5b), and always its description (or
    the missing one's sentence, `missing` with `{n}`) over `backdrop` — what the preview
    falls back to when the stretch does not load (D12). Pure."""
    out: dict[str, Any] = {"backdrop": backdrop}
    if guide_url and guide_end > guide_start:
        follows = mode in _GUIDE_MODES
        label = GUIDE_LABEL if follows else IDEA_LABEL
        out.update(
            guide_url=guide_url,
            guide_start=_r(guide_start),
            guide_end=_r(guide_end),
            guide_label=label,
            guide_short=GUIDE_SHORT if follows else IDEA_SHORT,
            guide_quiet=GUIDE_QUIET.format(label=label),
            guide_stop=GUIDE_STOP,
            guide_said=f"{mark}. {label}. {GUIDE_STOP}",
            guide_said_quiet=f"{mark}. {GUIDE_QUIET.format(label=label)}. {GUIDE_STOP}",
        )
    text = description.strip()
    if text:
        out.update(
            brief=BRIEF_QUOTE.format(text=text),
            brief_key=BRIEF_KEY,
            brief_said=f"{mark}. {BRIEF_KEY}: {text}",
        )
    else:
        said = f"{missing.format(n=n)} {BRIEF_MISSING_NEXT}".strip()
        out.update(brief=said, brief_key="", brief_said=f"{mark}. {said}")
    return out


# -- building ---------------------------------------------------------------------------


def _url(key: str, sources: Mapping[str, Any]) -> str:
    """A key's playable address: a `PreviewSource`, a plain string, or "" (none)."""
    source = sources.get(key)
    if isinstance(source, contract.PreviewSource):
        return source.url
    return str(source or "")


def _lay_out(raw: Sequence[dict[str, Any]]) -> tuple[PreviewBlock, ...]:
    """Place raw blocks end to end from 0:00 (the track never has gaps). m-25114465: a
    block's `tail_s` (the next block's transition) comes off its end, so the next block
    starts where the video that comes out starts it."""
    blocks: list[PreviewBlock] = []
    at = 0.0
    for item in raw:
        joined: dict[str, Any] = {}
        if item.get("join") and float(item.get("join_s") or 0) > 0:
            joined = {
                "join": str(item["join"]),
                "join_s": _r(float(item["join_s"])),
                "join_dir": str(item.get("join_dir") or ""),
            }
        if item["kind"] == _PHOTO:
            dur = float(item["dur"])
            dur = min(max(dur, contract.PHOTO_SECONDS_MIN), contract.PHOTO_SECONDS_MAX)
            length = dur
            extra: dict[str, Any] = {"dur": _r(dur), "rotate": int(item.get("rotate") or 0)}
        else:
            speed = float(item.get("speed") or 1.0)
            length = max(float(item["src_end"]) - float(item["src_start"]), 0.0) / speed
            extra = {
                "src_start": _r(item["src_start"]),
                "src_end": _r(item["src_end"]),
                "speed": speed,
                "rotate": int(item.get("rotate") or 0),
            }
        length = max(length - max(float(item.get("tail_s") or 0.0), 0.0), 0.0)
        extra.update(joined)
        blocks.append(
            PreviewBlock(
                key=str(item["key"]),
                kind=str(item["kind"]),
                out_start=_r(at),
                out_end=_r(at + length),
                url=str(item.get("url") or ""),
                poster=str(item.get("poster") or ""),
                label=str(item.get("label") or ""),
                mark=str(item.get("mark") or ""),
                **{name: item[name] for name in _GUIDE_FIELDS if name in item},
                **extra,
            )
        )
        at += length
    return tuple(blocks)


def _effect_overlay(
    effect_id: str,
    start: float | None,
    end: float | None,
    total: float,
    assets: Any,
    opacity: float = 1.0,
) -> PreviewOverlay | None:
    effect = contract.effect_of(effect_id)
    if effect is None or not effect.preview_asset:
        return None  # «Cámara rápida» is the blocks' speed, not a layer
    url = contract.preview_effect_url(effect, assets) if assets is not None else ""
    begin = 0.0 if start is None else float(start)
    finish = total if end is None else min(float(end), total)
    return PreviewOverlay(
        kind="effect",
        start=_r(begin),
        end=_r(finish),
        effect_id=effect_id,
        label=effect.label,
        url=url,
        blend=effect.blend or "screen",
        opacity=_opacity(opacity),
    )


def _opacity(value: object) -> float:
    """An effect layer's opacity, 0–1 (1 when not known)."""
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 1.0
    return round(min(max(number, 0.0), 1.0), 3) if number > 0 else 1.0


def _recipe_block(seg: contract.SourceSegment, sources: Mapping[str, Any]) -> dict[str, Any]:
    """A raw block of one of the recipe's stretches: a video, or a still photo (ED-15
    `kind`), whose `dur` is how long it shows (from 0 to `end_s`)."""
    row: dict[str, Any] = {
        "key": seg.key,
        "kind": _PHOTO if seg.kind == _PHOTO else _VIDEO,
        "rotate": seg.rotate,
        "url": _url(seg.key, sources),
    }
    if row["kind"] == _PHOTO:
        row["dur"] = seg.source_seconds
    else:
        row.update(src_start=seg.start_s, src_end=seg.end_s, speed=seg.speed)
    return row


def from_recipe(
    recipe: contract.PartRecipe,
    sources: Mapping[str, Any],
    *,
    assets_root: Any = None,
    effect_opacity: Mapping[str, float] | None = None,
) -> PreviewSequence:
    """The sequence of one part's recipe: its videos and photos in order, its texts
    (`text_layers`, an empty one is not shown) and its effects. `sources` maps a block's
    `key` to its playable address; `effect_opacity` an effect's id to its layer's
    opacity (`clip_editor_vm.effect_opacity`; 1 when absent)."""
    blocks = _lay_out([_recipe_block(seg, sources) for seg in recipe.segments])
    total = blocks[-1].out_end if blocks else 0.0
    texts = tuple(
        PreviewOverlay(
            kind="text",
            start=_r(layer.start_s),
            end=_r(total if layer.end_s is None else min(float(layer.end_s), total)),
            text=layer.text.strip(),
            place=layer.place,
            layout=layer.layout_id or contract.TEXT_LAYOUT_ID,
            fade=float(layer.fade_s),
            motion_in=layer.motion_in,
            motion_out=layer.motion_out,
            box_color=layer.box_color or "",
            text_color=layer.text_color or "",
            size=layer.text_size,
            position=layer.position,
        )
        for layer in recipe.text_layers
        if layer.text.strip()
    )
    effects = tuple(
        o
        for o in (
            _effect_overlay(
                u.effect_id,
                u.start_s,
                u.end_s,
                total,
                assets_root,
                (effect_opacity or {}).get(u.effect_id, 1.0),
            )
            for u in recipe.effects
        )
        if o is not None
    )
    return PreviewSequence(blocks=blocks, texts=texts, effects=effects)


def from_timeline(
    media: Sequence[Mapping[str, Any]],
    overlays: Sequence[Mapping[str, Any]],
    sources: Mapping[str, Any],
    *,
    effect_urls: Mapping[str, str] | None = None,
    missing_text: str = "",
) -> PreviewSequence:
    """The sequence of the timeline's raw lists (`ui.timeline_vm`: «Fotos y videos» in
    the video's order, «Textos» and «Efectos» by time). A row's `key` (else its `id`)
    finds its address in `sources`; a photo row is timed by its `dur`. An
    effect's loop comes from `effect_urls` by label or id ("" = not drawn), by its
    `effect_id` too (ED-04: several blocks of one effect); its row's `opacity` is the
    layer's (1 when absent).

    m-25188444: an AI row with `ai_guide` (`mode`, `description`, and `guide_url` /
    `guide_start` / `guide_end` / `backdrop` when it has them) gets what it shows under
    its mark (`ai_part_shows`; `missing_text` is the missing description's sentence,
    with `{n}`). A row without it is as before."""
    raw: list[dict[str, Any]] = []
    ai = 0
    avatars = 0
    for n, item in enumerate(media, start=1):
        key = str(item.get("key") or item["id"])
        noun = "Foto" if item["kind"] == _PHOTO else "Video"
        label, mark = f"{noun} {n}", ""
        if item["kind"] == _AVATAR:
            # m-25112921: drawn as the card of a block not made yet, with its mark
            avatars += 1
            label = _AVATAR_NAME.format(n=avatars)
            mark = _AI_MARK.format(name=label)
            item = {**item, "kind": _AI}
        elif item["kind"] == _AI:
            # ED-07: a «parte con IA» is not made yet: its poster (or its name on the
            # card) and the mark that says when it is made — never a playable address
            ai += 1
            label = _AI_NAME.format(n=ai)
            mark = _AI_MARK.format(name=label)
        row: dict[str, Any] = {
            "key": key,
            "kind": item["kind"],
            "url": "" if item["kind"] == _AI else _url(key, sources),
            "poster": str(item.get("thumb") or ""),
            "label": label,
            "mark": mark,
            # m-25114465: its transition in, and the one into the next block
            "tail_s": item.get("tail_s", 0.0),
            "join": item.get("join_drawn", ""),
            "join_s": item.get("join_s", 0.0),
            "join_dir": item.get("join_dir", ""),
        }
        guide = item.get("ai_guide") if item["kind"] == _AI else None
        if isinstance(guide, Mapping):
            row.update(
                ai_part_shows(
                    ai,
                    mark,
                    mode=str(guide.get("mode") or "reference"),
                    description=str(guide.get("description") or ""),
                    guide_url=str(guide.get("guide_url") or ""),
                    guide_start=float(guide.get("guide_start") or 0.0),
                    guide_end=float(guide.get("guide_end") or 0.0),
                    backdrop=str(guide.get("backdrop") or ""),
                    missing=missing_text,
                )
            )
        if item["kind"] == _PHOTO:
            row.update(dur=item["dur"], rotate=item.get("rotate", 0))
        else:
            row.update(
                src_start=item["src_start"],
                src_end=item["src_end"],
                speed=item.get("speed", 1.0),
                rotate=item.get("rotate", 0),
            )
        raw.append(row)
    blocks = _lay_out(raw)
    total = blocks[-1].out_end if blocks else 0.0
    urls = effect_urls or {}
    texts: list[PreviewOverlay] = []
    effects: list[PreviewOverlay] = []
    for item in overlays:
        start, end = _r(item["start"]), _r(min(float(item["end"]), total))
        if item["kind"] == "text":
            texts.append(
                PreviewOverlay(
                    kind="text",
                    start=start,
                    end=end,
                    text=str(item["label"]),
                    place=str(item.get("place") or "bottom"),
                    layout=str(item.get("layout") or contract.TEXT_LAYOUT_ID),
                    fade=float(item.get("fade") or contract.VIDEO_TEXT_FADE_DEFAULT_S),
                    motion_in=str(item.get("motion_in") or contract.VIDEO_TEXT_MOTION_IN_DEFAULT),
                    motion_out=str(
                        item.get("motion_out") or contract.VIDEO_TEXT_MOTION_OUT_DEFAULT
                    ),
                    box_color=str(item.get("box_color") or ""),
                    text_color=str(item.get("text_color") or ""),
                    size=str(item.get("size") or contract.VIDEO_TEXT_SIZE_DEFAULT),
                    position=contract.position_of(item.get("position")),
                    id=str(item.get("id") or ""),
                )
            )
        else:
            label = str(item["label"])
            effects.append(
                PreviewOverlay(
                    kind="effect",
                    start=start,
                    end=end,
                    effect_id=str(item.get("effect_id") or item["id"]),
                    label=label,
                    url=str(
                        urls.get(label)
                        or urls.get(str(item["id"]))
                        or urls.get(str(item.get("effect_id") or ""))
                        or ""
                    ),
                    opacity=_opacity(item.get("opacity", 1.0)),
                )
            )
    return PreviewSequence(blocks=blocks, texts=tuple(texts), effects=tuple(effects))
