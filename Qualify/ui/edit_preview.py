"""`edit_preview` — the editor's live preview (ED-01 m-25026605, epic «Video automático con efectos,
por pasos», D-E1 = A): the owner's video as it will come out, simulated in the browser,
free, with nothing decoded in Reflex nor on the server.

What it shows, all in one 9:16 frame:

- **the stretch** (`start`→`end`, seconds of the source): the `<video>` plays only that
  and goes back to the stretch's start at its end (a loop, unlike `clip_player`, which
  stops); `assets/edit-preview.js` keeps it there;
- **the turn** (`rotate` 0/90/180/270): a CSS `rotate()`; at 90/270 the video is laid
  out with its sides swapped so it still fills the 9:16 frame (`.q-edit-preview__video`
  in `assets/qualify-creative.css`);
- **9:16**: `object-fit: cover`, centred (EF-03's crop);
- **«Cámara rápida»**: `playbackRate` = the speed, up to ×16 (browsers' limit); above it
  the screen says the preview is slower (`slower_text`);
- **the text** over the video: an HTML layer drawn as #674's catalog `scrim` layout
  (m-25017283, `editor_preview_contract.PreviewTextDesign`) at the top / middle / bottom,
  inside the catalog's 9:16 safe zone (x 64–1016, y 270–1536 of 1080×1920)
  — to scale;
- **the effects**: each a looping, muted `<video>` with `mix-blend-mode: screen` (their
  `preview_asset`) at the library's default intensity as its `opacity` (ED-04
  m-25026627: the strength of the final video). A missing file is never rendered (the
  screen passes only addresses that exist), so nothing 404s. With
  `prefers-reduced-motion` the loops stay on a still frame (`assets/edit-preview.js`).

ONE sound: the main video (muted until the owner turns the sound on); the layers are
always muted. When the video cannot be played, the frame keeps its picture and
`broken_text` shows under it. The script reports on EVERY `loadedmetadata` the source's
length and upright size through a hidden button (`on_duration`) — the only facts the
server learns from the browser — and a failure the same way (a negative length: an
`error`, or no length after ~15 s), so «Cortar» never waits forever.

Under the frame, in the fixed zone: «{t} de {total} · Así va quedando» (the time written
by the script, in the final video's time).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import reflex as rx

from . import tokens as T
from .primitives import LoadingImg, asset_script, callout

#: The script's name under `assets/` (`edit_preview_script`).
SCRIPT = "edit-preview.js"
#: The global the script fills before pressing the hidden duration button.
REPORT_GLOBAL = "window.__qEditPreviewReport"


def edit_preview_script() -> rx.Component:
    """Mount `assets/edit-preview.js` once (its guard keeps one set of listeners)."""
    return rx.box(display="none", on_mount=rx.call_script(asset_script(SCRIPT)))


def _duration_trigger(on_duration: object) -> rx.Component:
    """The hidden button the script presses once it knows the video's length; the
    handler receives `(key, seconds, width, height)` read from `REPORT_GLOBAL` at that moment."""
    key = rx.Var(f"String(({REPORT_GLOBAL} || {{}}).key || '')", _var_type=str)
    seconds = rx.Var(f"Number(({REPORT_GLOBAL} || {{}}).seconds || 0)", _var_type=float)
    width = rx.Var(f"Math.round(Number(({REPORT_GLOBAL} || {{}}).width || 0))", _var_type=int)
    height = rx.Var(f"Math.round(Number(({REPORT_GLOBAL} || {{}}).height || 0))", _var_type=int)
    return rx.el.button(
        type="button",
        on_click=on_duration(key, seconds, width, height),  # type: ignore[operator]
        tab_index=-1,
        aria_hidden="true",
        display="none",
        custom_attrs={"data-edit-duration-trigger": ""},
    )


def _resolve_trigger(on_resolve: object) -> rx.Component:
    """The hidden button the script presses when the screen marks the video «pending»
    (`data-edit-pending`): the screen mints the address it can be played from."""
    return rx.el.button(
        type="button",
        on_click=on_resolve,
        tab_index=-1,
        aria_hidden="true",
        display="none",
        custom_attrs={"data-edit-resolve-trigger": ""},
    )


def _effect_opacities() -> dict[str, str]:
    """`{loop address: opacity}` of the Clip's layer effects (ED-04 m-25026627): the
    library's default intensity, which with the «screen» blend is what the final video
    lays (`clip_editor_vm.effect_opacity`). Read when the page is built, never at import
    (the view model imports `ui`)."""
    from .. import clip_editor_vm  # noqa: PLC0415 — `clip_editor_vm` imports `ui`
    from .. import editor_preview_contract as contract  # noqa: PLC0415

    urls = {
        effect.effect_id: "/" + effect.preview_asset
        for effect in contract.CLIP_EFFECTS
        if effect.preview_asset
    }
    return {url: f"{op:g}" for url, op in clip_editor_vm.effect_opacity_by_url(urls).items()}


def _effect_layer(src: rx.Var) -> rx.Component:
    opacity = rx.match(src, *_effect_opacities().items(), "1")
    return rx.el.video(
        src=src,
        style={"opacity": opacity},
        muted=True,
        loop=True,
        auto_play=True,
        plays_inline=True,
        preload="auto",
        tab_index=-1,
        aria_hidden="true",
        custom_attrs={"data-edit-effect": ""},
        class_name="q-edit-preview__effect",
    )


def edit_preview(
    *,
    src: rx.Var[str],
    video_key: rx.Var[str],
    poster: rx.Var[str],
    start: rx.Var[float],
    end: rx.Var[float],
    speed: rx.Var[float],
    rate: rx.Var[float],
    rotate: rx.Var[int],
    text: rx.Var[str],
    place: rx.Var[str],
    text_long: rx.Var[bool],
    text_layout: str,
    effect_srcs: rx.Var[list[str]],
    focus: rx.Var[str],
    play_nonce: rx.Var[int],
    known: rx.Var[bool],
    remote: rx.Var[bool],
    pending: rx.Var[bool],
    on_resolve: object,
    on_duration: object,
    note_text: str,
    remote_text: str,
    broken_text: str,
    slower_text: str,
    slower: rx.Var[bool],
    empty_text: str,
    play_label: str,
    pause_label: str,
    sound_label: str,
    region_label: str,
    undo: rx.Component | None = None,
    undo_on: rx.Var[bool] | bool = False,
) -> rx.Component:
    """The preview of one recipe. `src`: the owner's video ("" = none: the frame shows
    `poster`, a photo or a video's thumbnail, or `empty_text`). `video_key` names it for
    the reports. `rate`: the playbackRate the browser can use; `speed` the real one (the
    time shown is the final video's). `focus` «start»/«end»: the handle «Cortar» moves
    (the frame jumps to it); `play_nonce` changes when a handle is released (the stretch
    plays). `remote`: the screen knows this video cannot play here (`remote_text` says
    so); `broken_text` is only for a real playback error (the script's `broken`).
    `undo` takes the note's place in the fixed zone while `undo_on` (D-E6)."""
    has_video = src != ""
    picture = rx.cond(
        poster != "",
        rx.image(
            src=poster,
            alt="",
            class_name="q-edit-preview__poster",
        ),
        rx.cond(
            ~has_video & ~remote,
            rx.center(
                rx.icon("film", size=T.ICON_LG, aria_hidden="true"),
                rx.text(empty_text, size="2", text_align="center"),
                class_name="q-edit-preview__empty",
            ),
        ),
    )
    controls = rx.fragment(
        # one announcement: the label changes («Ver…» / «Pausar…»), no `aria-pressed`
        rx.el.button(
            rx.icon("play", size=22, aria_hidden="true", class_name="q-edit-preview__glyph-play"),
            rx.icon("pause", size=22, aria_hidden="true", class_name="q-edit-preview__glyph-pause"),
            type="button",
            aria_label=play_label,
            title=play_label,
            custom_attrs={"data-edit-play-btn": "", "data-pause-label": pause_label},
            class_name="q-clip__btn q-edit-preview__play",
        ),
        rx.el.button(
            rx.box(
                rx.icon("volume-x", size=T.ICON_SM, aria_hidden="true"),
                class_name="q-clip__sound-off",
            ),
            rx.box(
                rx.icon("volume-2", size=T.ICON_SM, aria_hidden="true"),
                class_name="q-clip__sound-on",
            ),
            type="button",
            aria_label=sound_label,
            title=sound_label,
            aria_pressed="false",
            custom_attrs={"data-edit-sound": ""},
            class_name="q-clip__btn q-clip__sound q-edit-preview__sound",
        ),
    )
    frame = rx.box(
        picture,
        rx.cond(
            has_video,
            rx.el.video(
                src=src,
                muted=True,
                plays_inline=True,
                preload="metadata",
                tab_index=-1,
                aria_hidden="true",
                custom_attrs={"data-edit-video": ""},
                class_name="q-edit-preview__video",
            ),
        ),
        rx.foreach(effect_srcs, _effect_layer),
        rx.cond(
            text != "",
            rx.box(
                rx.el.p(text, class_name="q-edit-preview__text-line"),
                class_name="q-edit-preview__text",
                custom_attrs={
                    "data-place": place,
                    "data-layout": text_layout,
                    "data-long": rx.cond(text_long, "true", "false"),
                },
            ),
        ),
        rx.cond(has_video, controls),
        class_name="q-edit-preview__frame",
        custom_attrs={"data-rotate": rotate.to(str)},
    )
    note = rx.hstack(
        rx.cond(
            has_video,
            rx.fragment(
                rx.el.span(
                    custom_attrs={"data-edit-time": ""},
                    class_name="q-edit-preview__time q-nums",
                ),
                rx.text("·", size="1", color=T.TEXT_MUTED, aria_hidden="true"),
            ),
        ),
        rx.text(note_text, size="1", color=T.TEXT_MUTED),
        spacing="1",
        align="center",
        justify="center",
        wrap="wrap",
        width="100%",
        class_name="q-edit-preview__note",
    )
    status_line = note if undo is None else rx.cond(undo_on, undo, note)
    return rx.box(
        frame,
        rx.vstack(
            status_line,
            rx.cond(
                has_video & slower,
                rx.text(slower_text, size="1", color=T.TEXT_MUTED, text_align="center"),
            ),
            rx.cond(
                remote,
                rx.text(remote_text, size="1", color=T.TEXT_MUTED, text_align="center"),
            ),
            # always mounted: only the script's «broken» (a real playback error) shows it;
            # a polite status, so a screen reader hears it once
            rx.el.p(broken_text, role="status", class_name="q-edit-preview__broken"),
            spacing="1",
            align_items="center",
            width="100%",
        ),
        _duration_trigger(on_duration),
        _resolve_trigger(on_resolve),
        role="region",
        aria_label=region_label,
        custom_attrs={
            "data-edit-preview": "",
            "data-edit-key": video_key,
            "data-edit-start": start.to(str),
            "data-edit-end": end.to(str),
            "data-edit-speed": speed.to(str),
            "data-edit-rate": rate.to(str),
            "data-edit-focus": focus,
            "data-edit-play": play_nonce.to(str),
            "data-edit-known": rx.cond(known, "true", "false"),
            "data-edit-pending": rx.cond(pending, "true", "false"),
        },
        class_name="q-edit-preview",
    )


# -- ED-01b m-25029106: the preview in sequence ----------------------------------------

#: The pure clock the sequence engine uses (`window.__qEditSeqCore`, tested with node).
SEQ_CORE_SCRIPT = "edit-sequence-core.js"
#: The global the script fills before pressing the hidden time button.
TIME_GLOBAL = "window.__qEditSeqTime"


#: The final video's own calculation of a text and a logo (generated from
#: `packages/render/preview/`: `just preview-layout`), what paints with it, and the drag.
LAYOUT_CALC_SCRIPT = "video-text-layout.js"
LAYOUT_SCRIPT = "preview-layout.js"
MOVE_SCRIPT = "preview-drag.js"
#: The global `preview-drag.js` fills before pressing the hidden button of a move.
MOVE_GLOBAL = "window.__qPreviewMove"


def edit_sequence_script(*, movable: bool = False) -> rx.Component:
    """Mount the sequence's clock, `assets/edit-preview.js` (sequence mode included) and
    what paints the texts and the logo where the final video puts them; all guard against
    running twice — a second run only attaches new previews. ``movable``: the drag too."""
    # The generated file declares its global with `var`, local to the function that
    # `call_script` runs it in: it goes to `window` by hand.
    calc = asset_script(LAYOUT_CALC_SCRIPT) + (
        ";window.__qVideoTextLayout = window.__qVideoTextLayout || __qVideoTextLayout"
    )
    names = [LAYOUT_SCRIPT, *([MOVE_SCRIPT] if movable else [])]
    script = ";".join(
        [asset_script(SEQ_CORE_SCRIPT), asset_script(SCRIPT), calc, *map(asset_script, names)]
    )
    return rx.box(display="none", on_mount=rx.call_script(script))


@dataclass(frozen=True)
class CoverWords:
    """What the preview says when something moved covers something else. Its marks:
    ``{text}`` the one on top, ``{other}`` the one under it, ``{when}`` one of ``range``
    (``{from}``, ``{to}``) or ``always``."""

    over_logo: str
    over_text: str
    range: str
    always: str


@dataclass(frozen=True)
class PreviewMove:
    """Moving the texts and the logo on the preview (`assets/preview-drag.js`).
    ``on_move(id, action, x, y)``: ``action`` «choose», «release» or «move» (sent once, when
    the finger lets go; the centre already inside the safe zone, fractions of the canvas).
    ``chosen``: the chosen block's id. ``logo_name``: the logo's accessible name.
    ``hint``: how to move it, for a screen reader; ``wide`` / ``wide_logo`` / ``band``: why
    it does not go sideways; ``positions``: where it is, in words, three rows of three."""

    on_move: object
    chosen: rx.Var[str]
    logo_name: str
    hint: str
    wide: str
    wide_logo: str
    band: str
    tip: str
    tip_picked: str
    positions: Sequence[Sequence[str]]


def _move_trigger(on_move: object) -> rx.Component:
    """The hidden button `preview-drag.js` presses: the handler receives
    ``(id, action, x, y)`` read from `MOVE_GLOBAL` at that moment."""
    block = rx.Var(f"String(({MOVE_GLOBAL} || {{}}).id || '')", _var_type=str)
    action = rx.Var(f"String(({MOVE_GLOBAL} || {{}}).action || '')", _var_type=str)
    x = rx.Var(f"Number(({MOVE_GLOBAL} || {{}}).x || 0)", _var_type=float)
    y = rx.Var(f"Number(({MOVE_GLOBAL} || {{}}).y || 0)", _var_type=float)
    return rx.el.button(
        type="button",
        on_click=on_move(block, action, x, y),  # type: ignore[operator]
        tab_index=-1,
        aria_hidden="true",
        display="none",
        custom_attrs={"data-vt-trigger": ""},
    )


_MOVE_HINT_ID = "q-edit-move-hint"


def _move_handle(block: rx.Var | str, name: rx.Var | str, index: rx.Var | str) -> rx.Component:
    """What takes a text or the logo: a frame over it, put there by `preview-layout.js`.
    It says itself when chosen (`aria-pressed`, by the script, ahead of the screen)."""
    return rx.box(
        role="button",
        tab_index=0,
        aria_label=name,
        aria_describedby=_MOVE_HINT_ID,
        class_name="q-edit-move",
        custom_attrs={"data-vt-handle": block, "data-vt-text": index},
    )


def _seq_logo(row: rx.Var, base: rx.Var[str] | str, on_error: object | None) -> rx.Component:
    """The logo over the effects and under the texts, during the whole video. Until
    `preview-layout.js` places it, the CSS does, from the same numbers."""
    return LoadingImg.create(
        src=base + row["view"].to(str),
        alt="",
        draggable=False,
        class_name="q-edit-seq__logo",
        style={"--q-lx": row["x"], "--q-ly": row["y"], "--q-lw": row["w"]},
        **({"on_error": on_error} if on_error is not None else {}),
        custom_attrs={
            "data-vt-logo": "",
            "data-vt-id": "logo",
            "data-x": row["x"],
            "data-y": row["y"],
            "data-w": row["w"],
        },
    )


def _move_layer(texts: rx.Var, logo: rx.Var | None, move: PreviewMove) -> list[rx.Component]:
    """Over the picture: the guides seen while something is moved, and a handle per thing
    (the logo first: a text goes over it, in the video and under the finger)."""
    logo_handle = (
        [rx.cond(logo["view"] != "", _move_handle("logo", move.logo_name, ""))]
        if logo is not None
        else []
    )
    return [
        *(
            rx.el.span(
                aria_hidden="true",
                class_name=f"q-edit-guide q-edit-guide--{name}",
            )
            for name in ("safe", "x", "y")
        ),
        *logo_handle,
        rx.foreach(texts, lambda row: _move_handle(row["id"], row["name"], row["index"])),
    ]


def _move_words(move: PreviewMove) -> rx.Component:
    """Under the frame: how it moves (screen readers), where it is now (said, not shown)
    and one visible line: what to do (nothing chosen / chosen) or, while it is tried, why
    it does not go sideways (the script writes that one). The three share a cell, so the
    page does not jump from one to another; without anything to move, none shows."""
    return rx.box(
        rx.el.span(move.hint, id=_MOVE_HINT_ID, class_name="q-edit-sr"),
        rx.el.span(
            aria_live="polite",
            class_name="q-edit-sr",
            custom_attrs={
                "data-vt-said": "",
                "data-words": json.dumps([list(r) for r in move.positions], ensure_ascii=False),
            },
        ),
        rx.el.p(
            role="status",
            class_name="q-edit-move-why",
            custom_attrs={
                "data-vt-why": "",
                "data-wide": move.wide,
                "data-logo": move.wide_logo,
                "data-band": move.band,
            },
        ),
        rx.el.p(move.tip, class_name="q-edit-move-tip q-edit-move-tip--idle"),
        rx.el.p(move.tip_picked, class_name="q-edit-move-tip q-edit-move-tip--picked"),
        class_name="q-edit-move-words",
    )


def _cover_notes(words: CoverWords) -> rx.Component:
    """What covers what, one line each: `preview-layout.js` writes them with these
    sentences. The live region is always there; the callout shows with a line in it."""
    return rx.box(
        callout(
            rx.box(
                custom_attrs={
                    "data-vt-notes": "",
                    "data-over-logo": words.over_logo,
                    "data-over-text": words.over_text,
                    "data-range": words.range,
                    "data-always": words.always,
                },
            ),
            "warn",
            live=False,
        ),
        role="status",
        class_name="q-edit-covers",
    )


def _time_trigger(on_time: object) -> rx.Component:
    """The hidden button the script presses on a PAUSE and after a SEEK (never per
    frame): the handler receives `(t, reason)` — «pause» or «seek»."""
    t = rx.Var(f"Number(({TIME_GLOBAL} || {{}}).t || 0)", _var_type=float)
    reason = rx.Var(f"String(({TIME_GLOBAL} || {{}}).reason || '')", _var_type=str)
    return rx.el.button(
        type="button",
        on_click=on_time(t, reason),  # type: ignore[operator]
        tab_index=-1,
        aria_hidden="true",
        display="none",
        custom_attrs={"data-edit-seq-time-trigger": ""},
    )


def _seq_text(row: rx.Var) -> rx.Component:
    """A text of the sequence: hidden until the script marks it on (`data-on`). ED-13:
    drawn over its own background (`data-layout`: `scrim`, `band`, `brand_fill`,
    `shadow`), the box in the brand's colour with legible letters (`--q-text-bg`,
    `--q-text-ink`), the smaller title size past 32 characters (`data-long`), scaled by
    the owner's size (`data-size`, round 4); the script
    animates it through `--q-a`, `--q-dy` and `--q-s`. «Letra por letra»: the script
    lays the whole text out, a span per character, in the empty `[data-seq-type]` line laid
    over the whole one (which keeps the box its final size, hidden meanwhile) and shows the
    letters typed so far on the final video's clock — React never renders children there,
    so the two never fight.

    m-25454613: `assets/preview-layout.js` draws the letters where the final video puts them
    in the two EMPTY boxes (`data-vt-under`, `data-vt-words`), from the `data-*` below, and
    marks this one `data-laid`; without that mark the box above is what shows."""
    return rx.box(
        rx.box(
            rx.el.p(row["text"], class_name="q-edit-preview__text-line q-edit-seq__full"),
            rx.el.p(
                class_name="q-edit-preview__text-line q-edit-seq__type",
                aria_hidden="true",
                custom_attrs={"data-seq-type": ""},
            ),
            class_name="q-edit-preview__text-box",
        ),
        rx.el.div(
            aria_hidden="true",
            class_name="q-edit-seq__under",
            custom_attrs={"data-vt-under": ""},
        ),
        rx.el.div(
            aria_hidden="true",
            class_name="q-edit-seq__words",
            custom_attrs={"data-vt-words": ""},
        ),
        class_name="q-edit-preview__text q-edit-seq__overlay",
        style={"--q-text-bg": row["bg"], "--q-text-ink": row["ink"]},
        custom_attrs={
            "data-place": row["place"],
            "data-layout": row["layout"],
            "data-long": row["long"],
            # ED-13 round 4: «Pequeña» / «Mediana» / «Grande» scale both title sizes
            "data-size": row["size"],
            "data-seq-text": row["index"],
            "data-vt-id": row["id"],
            "data-text": row["text"],
            "data-x": row["x"],
            "data-y": row["y"],
            "data-bg": row["bg"],
            "data-ink": row["ink"],
        },
    )


def _seq_effect(row: rx.Var, url_base: tuple[str, rx.Var[str]] | None = None) -> rx.Component:
    """An effect's loop (only when its file exists), shown while it is on. ``url_base``
    `(mark, origin)` puts the origin the browser sees where a row's address carries the
    mark (an effect served by the backend, m-25120474)."""
    src = row["url"].to(str)
    if url_base is not None:
        src = src.replace(url_base[0], url_base[1])
    return rx.cond(
        row["url"] != "",
        rx.el.video(
            src=src,
            muted=True,
            loop=True,
            plays_inline=True,
            preload="auto",
            tab_index=-1,
            aria_hidden="true",
            custom_attrs={"data-edit-effect": "", "data-seq-effect": row["index"]},
            class_name="q-edit-preview__effect q-edit-seq__overlay",
            # ED-04: as strong as the final video (the library's default intensity)
            style={"opacity": row["opacity"]},
        ),
    )


def edit_sequence_preview(
    *,
    sequence: rx.Var[str],
    texts: rx.Var[list[dict[str, str]]],
    effects: rx.Var[list[dict[str, str]]],
    slower: rx.Var[bool],
    on_duration: object,
    on_time: object,
    note_text: str,
    broken_text: str,
    slower_text: str,
    play_label: str,
    pause_label: str,
    sound_label: str,
    mute_label: str,
    region_label: str,
    clock: bool = True,
    effect_url_base: tuple[str, rx.Var[str]] | None = None,
    ai_mark: rx.Var[bool] | bool = False,
    heading: rx.Var[str] | str = "",
    logo: rx.Var[Mapping[str, str]] | None = None,
    logo_base: rx.Var[str] | str = "",
    on_logo_error: object | None = None,
    covers: CoverWords | None = None,
    move: PreviewMove | None = None,
) -> rx.Component:
    """The preview of a whole video in order (ED-01b): `sequence` is
    `edit_sequence.PreviewSequence.to_json()`; `texts`/`effects` its overlays as rows
    (`text`, `place`, `url`, `index` — strings), drawn here and switched on and off by
    the script on the final video's clock. Two `<video>` take turns (the next one is
    preloaded), a photo is an `<img>`, a block with nothing to show (or a failed video) a
    card with its name — and `broken_text` when it failed. Put it and a `timeline` in
    one `[data-edit-sync]` box and their clocks are one. The sound button says
    `sound_label` while muted and `mute_label` while the sound is on (the script swaps
    them, like ▶/❚❚). The single-stretch `edit_preview` is unchanged.

    ``clock`` False (ED-10's editor): no «{t} de {total}» under the frame — the linked
    timeline's clock over the tracks is the only one; with ``note_text`` "" too, the
    line under the frame is not drawn at all (the frame gets its height).

    ``effect_url_base`` `(mark, origin)`: an effect row's address carrying `mark` gets
    `origin` there (the R2 «Así se ve» videos live on the backend's origin, m-25120474).

    ``heading``: the NAME of the brand's typography (the final video sizes a script face
    apart). ``logo``: its row (``view`` its address, "" = none; ``x``, ``y``, ``w`` as
    fractions), ``logo_base`` what goes before that address and ``on_logo_error`` what is
    done when it does not load. ``covers``: say what covers what. ``move``: the texts and
    the logo can be moved here (off by default)."""
    layer = "q-edit-preview__video q-edit-seq__layer"
    frame = rx.box(
        # m-25114465: the photo of the block that goes on UNDER the next one while that
        # one fades or wipes in (a video goes on in its own player: `data-under`)
        rx.image(
            alt="",
            class_name="q-edit-preview__poster q-edit-seq__layer",
            custom_attrs={"data-edit-seq-under": ""},
        ),
        rx.image(
            alt="",
            class_name="q-edit-preview__poster q-edit-seq__layer",
            custom_attrs={"data-edit-seq-photo": ""},
        ),
        rx.el.div(
            class_name="q-edit-seq__card q-edit-seq__layer",
            custom_attrs={"data-edit-seq-card": ""},
        ),
        *(
            rx.el.video(
                muted=True,
                plays_inline=True,
                preload="auto",
                tab_index=-1,
                aria_hidden="true",
                custom_attrs={"data-edit-seq-video": name},
                class_name=layer,
            )
            for name in ("a", "b")
        ),
        rx.foreach(effects, lambda row: _seq_effect(row, effect_url_base)),
        *(
            [rx.cond(logo["view"] != "", _seq_logo(logo, logo_base, on_logo_error))]
            if logo is not None
            else []
        ),
        rx.foreach(texts, _seq_text),
        *(_move_layer(texts, logo, move) if move is not None else []),
        # ED-07 (m-25026638): over a «parte con IA» not made yet, its mark — «✦ Parte con
        # IA 1 · se crea al tocar «Crear»» (`.q-ai-mark`, docs/design-system.md §5.10.1);
        # the script writes its words and shows it only while the clock is on that part.
        # Only while ``ai_mark`` (the screen's state var) is true; a screen without AI
        # parts passes nothing and renders as before
        *(
            [
                rx.cond(
                    ai_mark,
                    rx.fragment(
                        # m-25188444 (D1): under the mark, the reel's stretch as a guide —
                        # always muted, dimmed — or the owner's description over its
                        # still backdrop (the photo layer), both under a veil
                        rx.el.video(
                            muted=True,
                            plays_inline=True,
                            preload="metadata",
                            tab_index=-1,
                            aria_hidden="true",
                            custom_attrs={"data-edit-seq-guide": ""},
                            class_name=f"{layer} q-edit-seq__guide",
                        ),
                        rx.el.span(
                            aria_hidden="true",
                            class_name="q-edit-seq__veil q-edit-seq__overlay",
                            custom_attrs={"data-edit-seq-veil": ""},
                        ),
                        rx.el.p(
                            rx.el.span(
                                class_name="q-edit-seq__brief-k",
                                custom_attrs={"data-edit-seq-brief-k": ""},
                            ),
                            rx.el.span(
                                class_name="q-edit-seq__brief-q",
                                custom_attrs={"data-edit-seq-brief-q": ""},
                            ),
                            class_name="q-edit-seq__brief q-edit-seq__overlay",
                            custom_attrs={"data-edit-seq-brief": ""},
                        ),
                        rx.el.div(
                            rx.el.span(
                                rx.icon(T.AI_ICON, size=T.ICON_SM, aria_hidden="true"),
                                # its name and the rest apart: a narrow frame shows the
                                # name alone (m-25026638, `.q-edit-seq__ai-rest`)
                                rx.el.span(
                                    rx.el.span(custom_attrs={"data-edit-seq-ai-name": ""}),
                                    rx.el.span(
                                        class_name="q-edit-seq__ai-rest",
                                        custom_attrs={"data-edit-seq-ai-rest": ""},
                                    ),
                                    custom_attrs={"data-edit-seq-ai-text": ""},
                                ),
                                class_name="q-ai-mark q-edit-seq__ai",
                                # its words may end in «…» on a narrow frame: the full ones
                                # are its name (`aria-label`, written by the script)
                                role="img",
                                custom_attrs={"data-edit-seq-ai": ""},
                            ),
                            # m-25188444 (D5): the guide's capsule under the mark — its
                            # words (long, or short under 9rem: P3-A), the «sin sonido»
                            # icon with the sound on (P4-A) and its line while paused
                            # (P6-A); all written by the script from the block
                            rx.el.span(
                                rx.icon(
                                    "volume-x",
                                    size=T.ICON_SM,
                                    aria_hidden="true",
                                    class_name="q-edit-seq__guide-quiet",
                                ),
                                rx.el.span(
                                    rx.el.span(
                                        class_name="q-edit-seq__guide-wide",
                                        custom_attrs={"data-edit-seq-guide-label": ""},
                                    ),
                                    rx.el.span(
                                        class_name="q-edit-seq__guide-narrow",
                                        custom_attrs={"data-edit-seq-guide-short": ""},
                                    ),
                                    rx.el.span(
                                        class_name="q-edit-seq__guide-stop",
                                        custom_attrs={"data-edit-seq-guide-stop": ""},
                                    ),
                                    class_name="q-edit-seq__guide-text",
                                ),
                                class_name="q-ai-mark q-edit-seq__guide-mark",
                                role="img",
                                custom_attrs={"data-edit-seq-guide-mark": ""},
                            ),
                            class_name="q-edit-seq__marks",
                        ),
                    ),
                )
            ]
            if isinstance(ai_mark, rx.Var)
            else []
        ),
        # the notice is announced when it appears: its live region is always rendered
        rx.el.div(
            rx.el.p(
                broken_text,
                class_name="q-edit-seq__broken q-edit-seq__overlay",
                custom_attrs={"data-edit-seq-broken": ""},
            ),
            # m-25188444 (design 05): paused on an AI part not made yet, what it shows is
            # said once per part (the script writes the block's `guide_said`/`brief_said`)
            rx.el.span(class_name="q-edit-sr", custom_attrs={"data-edit-seq-said": ""}),
            aria_live="polite",
            class_name="q-edit-seq__live",
        ),
        rx.el.button(
            rx.icon("play", size=22, aria_hidden="true", class_name="q-edit-preview__glyph-play"),
            rx.icon("pause", size=22, aria_hidden="true", class_name="q-edit-preview__glyph-pause"),
            type="button",
            aria_label=play_label,
            title=play_label,
            custom_attrs={"data-edit-play-btn": "", "data-pause-label": pause_label},
            class_name="q-clip__btn q-edit-preview__play",
        ),
        rx.el.button(
            rx.box(
                rx.icon("volume-x", size=T.ICON_SM, aria_hidden="true"),
                class_name="q-clip__sound-off",
            ),
            rx.box(
                rx.icon("volume-2", size=T.ICON_SM, aria_hidden="true"),
                class_name="q-clip__sound-on",
            ),
            type="button",
            aria_label=sound_label,
            title=sound_label,
            aria_pressed="false",
            custom_attrs={"data-edit-sound": "", "data-mute-label": mute_label},
            class_name="q-clip__btn q-clip__sound q-edit-preview__sound",
        ),
        class_name="q-edit-preview__frame",
    )
    time = (
        [
            rx.el.span(
                custom_attrs={"data-edit-seq-time": ""},
                class_name="q-edit-preview__time q-nums",
            ),
            # « · » only once the clock has a time (CSS: an empty time hides it)
            rx.text(
                "·", size="1", color=T.TEXT_MUTED, aria_hidden="true", class_name="q-edit-seq__dot"
            ),
        ]
        if clock
        else []
    )
    note = (
        [
            rx.hstack(
                *time,
                *([rx.text(note_text, size="1", color=T.TEXT_MUTED)] if note_text else []),
                spacing="1",
                align="center",
                justify="center",
                wrap="wrap",
                width="100%",
            )
        ]
        if clock or note_text
        else []
    )
    return rx.box(
        frame,
        *note,
        rx.cond(slower, rx.text(slower_text, size="1", color=T.TEXT_MUTED, text_align="center")),
        *([_move_words(move)] if move is not None else []),
        *([_cover_notes(covers)] if covers is not None else []),
        _duration_trigger(on_duration),
        _time_trigger(on_time),
        *([_move_trigger(move.on_move)] if move is not None else []),
        role="region",
        aria_label=region_label,
        custom_attrs={
            "data-edit-seq-host": "",
            "data-edit-seq": sequence,
            "data-vt-heading": heading,
            **({"data-vt-chosen": move.chosen} if move is not None else {}),
        },
        class_name="q-edit-preview q-edit-seq",
    )


__all__ = [
    "CoverWords",
    "PreviewMove",
    "REPORT_GLOBAL",
    "SCRIPT",
    "SEQ_CORE_SCRIPT",
    "edit_preview",
    "edit_preview_script",
    "edit_sequence_preview",
    "edit_sequence_script",
]
