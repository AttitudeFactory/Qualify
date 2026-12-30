"""m-25389196: «Editar video», the editor of a made Clip that waits for approval, opened over
its detail at `/drafts/<id>?editar=video`. Its own state: it never touches the Clip half made
in `/create`, nor the detail's own «Recortar partes» (`ClipMadeEditState`).

Everything here is free. The Clip is read once, changed in memory (`clip_made_editor_vm`) and
saved whole with ONE call, only over the version that was read. Every late answer is checked
against the piece and the reading it was asked for."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any, Final
from uuid import UUID

import reflex as rx
from qualify_api.creative.clip_ai_part_actions import SAVE_FAILED_TEXT, SAVE_MOVED_TEXT
from qualify_api.creative.local_cap import local_daily_cap

from . import ai_block_vm, clip_editor_vm, clip_joins_vm, clip_photos_vm, clip_texts_vm
from . import clip_made_editor_rows_vm as rows_vm
from . import clip_made_editor_vm as vm
from .auth_state import AuthState
from .clip_joins_vm import FIND_HINT
from .clip_made_edit_state import DETAIL_TITLE_ID, NO_CHANGES, SAVE_NOTE, focus_script
from .clip_made_editor_provider import MadeClipRead, read_made_clip
from .clip_made_editor_save import (
    FILES_MISSING,
    MOVED,
    OTHER,
    SaveOutcome,
    file_paths,
    preview_look,
    save_made_clip,
)
from .connections_provider import acting_user_id
from .creative_state import _ASSETS_ROOT, _DB_ERROR, CreativeState, google_fonts_url
from .final_video_card_state import NOT_FOUND_TEXT
from .fresh_mark import fresh_mark, mark_field
from .part_progress_state import NO_SESSION_TEXT
from .pending_state import PendingState
from .tenant import tenant_uuid
from .ui import timeline_vm
from .upload_preview_state import read_strips, strip_video_keys

logger = logging.getLogger(__name__)

#: Off for everybody until texts and effects can be changed too: then this is turned on and
#: «Recortar partes» leaves the pieces it covers. Off, nothing is read on the detail and the
#: address opens the editor only outside production.
BUTTON_ON: Final = False

EDIT_PARAM: Final = "editar"
EDIT_VALUE: Final = "video"
_HISTORY_BACK: Final = "window.history.back()"

EDIT_VIDEO: Final = "Editar video"
EDIT_NOTE: Final = "Cambia el orden, los recortes, los textos y los efectos. Gratis."
HINT: Final = "Toca un bloque para cambiarlo."
HINT_AI: Final = (
    "Toca un bloque para cambiarlo. Para rehacer o sumar una parte con IA, vuelve a la publicación."
)
OTHER_FILES: Final = "Para usar otras fotos, videos o música, crea un video nuevo."
WAIT_NOTE: Final = "Puedes salir: te espera en Por aprobar. Tu versión anterior queda guardada."
OPEN_NEW_VERSION: Final = "Abrir la versión nueva"
OLD_VERSION: Final = (
    "Estás viendo una versión anterior. Para editar tu video, vuelve a la más reciente."
)
LEAVE_UNSAVED: Final = "Tienes cambios en tu video que todavía no guardaste."
BACK_TO_PIECE: Final = "Volver a la publicación"

#: A save that takes longer than this was lost with the server (a restart).
SAVE_HOLD_S: Final = 180.0
#: How often «Guardando…» checks it.
SAVE_CHECK_MS: Final = 15_000

TITLE_ID: Final = "q-clip-editor-title"
ERROR_ID: Final = "q-clip-editor-error"


def editor_reachable() -> bool:
    """Whether `?editar=video` opens the editor here."""
    if not clip_editor_vm.CLIP_EDITOR_ON:
        return False
    return BUTTON_ON or os.environ.get("QUALIFY_DEPLOY_ENV", "").strip().lower() != "production"


def editor_href(piece_id: str) -> str:
    return f"/drafts/{piece_id}?{EDIT_PARAM}={EDIT_VALUE}"


def _number(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _picked(value: str | list[str]) -> str:
    return (value[0] if value else "") if isinstance(value, list) else value


def _plain(value: Any) -> Any:
    """What a state variable holds, without Reflex's proxy."""
    return getattr(value, "__wrapped__", value)


class ClipMadeEditorState(rx.State):
    """One made Clip open in the editor."""

    #: The piece in the editor ("" = closed).
    piece_id: str = ""
    loading: bool = False
    #: Why it cannot be edited ("" = it can), and whether reading it again may help.
    closed: str = ""
    closed_retry: bool = False
    ready: bool = False
    saving: bool = False
    leave_open: bool = False
    changed: bool = False
    #: Why the video as it is cannot be saved ("" = it can).
    problem: str = ""
    #: The last save's refusal, and whether a newer version exists.
    error: str = ""
    moved: bool = False
    #: The live line, and why the last change of the chosen block was not made.
    notice: str = ""
    block_problem: str = ""
    selected: str = ""
    join_open: str = ""
    has_ai: bool = False
    #: The piece whose video is being made after a save from here, and the version it was
    #: saved over.
    saved_piece: str = ""
    saved_revision: int = 0
    #: m-25389196: the detail's button, once it is on: the piece it was read for, and why
    #: this kind of video is never edited ("" = the button leads here).
    entry_piece: str = ""
    entry_note: str = ""

    # -- what the timeline and the preview draw (`_draw`) --
    media_rows: list[dict[str, str]] = []
    frames: dict[str, list[dict[str, str]]] = {}
    text_rows: list[dict[str, str]] = []
    effect_lanes: list[list[dict[str, str]]] = []
    effect_names: list[dict[str, str]] = []
    joins: list[dict[str, str]] = []
    ticks: list[dict[str, str]] = []
    total: str = "0"
    sum_line: str = ""
    seq_json: str = ""
    seq_texts: list[dict[str, str]] = []
    seq_effects: list[dict[str, str]] = []
    seq_slower: bool = False
    font_family: str = ""
    font_path: str = ""
    font_css_url: str = ""

    #: The chosen AI part's trim panel ({} = none).
    trim: dict[str, str] = {}

    _clip: Any = None
    _revision: int = 0
    _paths: dict[str, str] = {}
    _renewed: list[str] = []
    _seconds: dict[str, float] = {}
    _strips: dict[str, Any] = {}
    _palette: list[str] = []
    _missing: list[str] = []
    #: An AI part's stretch before the keys on its bars began (Escape gives it back).
    _before_keys: dict[str, list[float]] = {}
    _opened_in_app: bool = False
    #: New each time the editor starts over: an answer from before never lands on it.
    _generation: int = mark_field()
    #: The pieces with a save in flight and when it began (kept when the editor starts over).
    _in_flight: dict[str, float] = {}
    #: Changes whose save was refused with the editor closed or on another piece: by piece,
    #: `(clip, outcome)`. They come back when that piece is opened again.
    _kept: dict[str, Any] = {}
    #: The page of the editor is on screen.
    _on_page: bool = False
    #: The recipe of `saved_piece`, as it was sent.
    _saved_recipe: Any = None
    _entry_mark: int = 0

    # -- reading and drawing ---------------------------------------------------------------

    def _made(self) -> vm.MadeClip | None:
        return _plain(self._clip)

    def _reset(self, piece: str = "") -> None:
        self._generation = fresh_mark()
        self.piece_id = piece
        self.loading = self.ready = self.changed = self.moved = False
        self.saving = bool(piece) and self._saving_now(piece)
        self.leave_open = self.closed_retry = False
        self.closed = self.problem = self.error = self.notice = self.block_problem = ""
        self.selected = self.join_open = ""
        self.trim = {}
        self.media_rows, self.text_rows, self.joins, self.ticks = [], [], [], []
        self.effect_lanes, self.effect_names, self.frames = [], [], {}
        self.seq_json, self.seq_texts, self.seq_effects = "", [], []
        self._clip = None
        self._revision = 0
        self._paths, self._seconds, self._strips, self._before_keys = {}, {}, {}, {}
        self._renewed, self._missing = [], []

    async def _tenant(self) -> UUID | None:
        auth = await self.get_state(AuthState)
        return tenant_uuid(auth.session_tenant_id) if auth.session_tenant_id else None

    async def _session(self) -> tuple[str, str]:
        """The business and the person of this tab's session."""
        auth = await self.get_state(AuthState)
        return auth.session_tenant_id, auth._session_user_id

    def _address(self) -> tuple[str, bool]:
        """`(piece, whether its address asks for the editor)`."""
        try:
            url = self.router.url
            steps = [step for step in str(url.path).split("/") if step]
            wanted = dict(url.query_parameters).get(EDIT_PARAM) == EDIT_VALUE
        except Exception:  # noqa: BLE001 — no router outside a page (tests)
            return "", False
        piece = tenant_uuid(steps[1]) if len(steps) == 2 and steps[0] == "drafts" else None
        return (str(piece) if piece else ""), wanted

    def _items(self) -> rows_vm.Media:
        clip = self._made()
        return [] if clip is None else rows_vm.media(clip, self._seconds)

    def _draw(self) -> None:
        """Everything the timeline and the preview show, from the Clip as it is now."""
        clip = self._made()
        if clip is None:
            return
        items = self._items()
        total = clip_editor_vm.media_total(items)
        self._missing = [m for m in self._missing if any(i["id"] == m for i in items)]
        self.media_rows, self.frames = rows_vm.media_rows(
            clip, items, missing=self._missing, strips=self._strips, paths=self._paths
        )
        layers = rows_vm.overlays(clip, total)
        self.text_rows, self.effect_lanes, self.effect_names = rows_vm.overlay_rows(
            layers, total, clashing={i for a, b, _place in rows_vm.clashes(clip) for i in (a, b)}
        )
        self._draw_joins(items)
        joined = any(clip_joins_vm.tail_of(item) for item in items)
        self.total = timeline_vm.exact(total) if joined else timeline_vm.num(total)
        self.sum_line = clip_editor_vm.overlap_sum_line(items)
        self.ticks = timeline_vm.ticks(total)
        self.has_ai = any(block.kind == "ai_part" for block in clip.blocks)
        self._draw_preview(items, layers)
        self.changed = vm.changed(clip)
        self.problem = rows_vm.missing_text(items, self._missing) or rows_vm.codes_text(
            vm.problems(clip), clip
        )

    def _draw_joins(self, items: rows_vm.Media | None = None) -> None:
        clip = self._made()
        if clip is not None:
            items = self._items() if items is None else items
            self.joins = rows_vm.join_rows(clip, items, self.media_rows, self.join_open)

    def _draw_preview(self, items: rows_vm.Media, layers: Sequence[Mapping[str, Any]]) -> None:
        sources = {k: clip_editor_vm.SEQ_BASE + path for k, path in self._paths.items() if path}
        shown = rows_vm.preview(items, layers, sources, _ASSETS_ROOT)
        self.seq_json = shown.to_json()
        self.seq_slower = shown.slower
        self.seq_texts = [
            clip_texts_vm.preview_text_row(
                at,
                text=o.text,
                place=o.place,
                layout=o.layout,
                palette=self._palette,
                box_color=o.box_color,
                text_color=o.text_color,
                size=o.size,
            )
            for at, o in enumerate(shown.texts)
        ]
        self.seq_effects = [
            {"url": o.url, "index": str(at), "opacity": f"{o.opacity:g}"}
            for at, o in enumerate(shown.effects)
        ]

    @rx.var
    def chosen(self) -> dict[str, str]:
        """The chosen block's row ({} = none)."""
        rows = [*self.media_rows, *self.text_rows, *(r for lane in self.effect_lanes for r in lane)]
        return timeline_vm.find_block(rows, self.selected) if self.selected else {}

    @rx.var
    def chosen_kind(self) -> str:
        return self.chosen.get("kind", "")

    @rx.var
    def chosen_label(self) -> str:
        return self.chosen.get("label", "")

    @rx.var
    def help_lines(self) -> list[str]:
        """What helps now, under the tracks: with a join open, how long the video is; with a
        block chosen, nothing but what just happened (the timeline's own live line); else what
        can be touched."""
        if self.join_open:
            return [self.sum_line] if self.sum_line else []
        if self.selected:
            return []
        lines = [HINT_AI if self.has_ai else HINT, FIND_HINT if self.joins else "", OTHER_FILES]
        return [line for line in lines if line]

    @rx.var
    def reason(self) -> str:
        """The line over «Guardar cambios»: why it is off, or that saving is free. Nothing
        when the last save's refusal, on screen, already says it."""
        if self.moved or (self.error and self.problem in ("", self.error)):
            return ""
        return self.problem or (SAVE_NOTE if self.changed else NO_CHANGES)

    @rx.var
    def save_off(self) -> bool:
        return not self.changed or bool(self.problem) or self.moved

    def _draw_trim(self) -> None:
        self.trim = {}
        clip = self._made()
        if clip is None or not self.selected:
            return
        trim = rows_vm.trim_of(clip, self.selected)
        if trim is not None:
            start, end, made = trim
            self.trim = ai_block_vm.trim_panel(
                start,
                end,
                made,
                room=self._ai_room(end - start),
                cap=local_daily_cap(),
                spent=False,
                says="",
            )
            self.trim["free"] = ""  # here the day's change is spent by saving, once

    def _ai_room(self, length: float) -> float:
        """The most an AI part that plays `length` s may play: the video's 60 s."""
        clip = self._made()
        total = 0.0 if clip is None else vm.total_seconds(clip)
        return length + max(ai_block_vm.CLIP_MAX_SECONDS - total, 0.0)

    # -- opening, leaving and the address --------------------------------------------------

    @rx.event
    def open_editor(self, piece_id: str) -> rx.event.EventSpec | None:
        """The detail's «Editar video»: its own address, so «atrás» comes back here."""
        if not editor_reachable() or tenant_uuid(piece_id) is None:
            return None
        self._opened_in_app = True
        return rx.redirect(editor_href(piece_id))

    @rx.event
    def sync_url(self) -> list[rx.event.EventSpec]:
        """The detail's on_load, also run by the browser's back and forward: the address
        leads. Without `?editar=video` an open editor closes or, with changes, asks first and
        puts the address back."""
        piece, wanted = self._address()
        self._on_page = wanted
        if self.piece_id and self.piece_id == piece:
            if self.saving and not self._saving_now(piece):
                self._drop_lost_save()
            if wanted:
                if self.changed or self.saving:
                    return []  # a reload keeps his changes
                self._reset(piece)
                self.loading = True
                return [ClipMadeEditorState.read]
            if self.changed or self.saving:
                self.leave_open = self.changed and not self.saving
                self._opened_in_app = True
                return [rx.redirect(editor_href(piece))]
        if self.piece_id:
            self._reset()
        if not piece or not wanted:
            return []
        if not editor_reachable():
            return [rx.redirect(f"/drafts/{piece}", replace=True)]
        self._reset(piece)
        self.loading = True
        return [ClipMadeEditorState.read]

    @rx.event
    def retry(self) -> rx.event.EventSpec | None:
        """Read the Clip again: after a failed read, or «Abrir la versión nueva»."""
        if not self.piece_id or self.saving:
            return None
        self._reset(self.piece_id)
        self.loading = True
        return ClipMadeEditorState.read

    @rx.event(background=True)
    async def read(self) -> AsyncIterator[Any]:
        """The Clip as it is saved now, with where its files load from."""
        async with self:
            piece, mark = self.piece_id, self._generation
            tenant_id = await self._tenant()
            draft = (await self.get_state(CreativeState)).draft
            failed = bool(draft and draft.draft_id == piece and draft.is_failed)
            kept = self._kept.get(piece)
        clip_id = tenant_uuid(piece)
        if clip_id is None:
            return
        read: MadeClipRead | None = None
        clip: vm.MadeClip | None = None
        words, again = "", False
        paths: dict[str, str] = {}
        strips: dict[str, Any] = {}
        look: Any = None
        if tenant_id is None:
            words = NO_SESSION_TEXT
        else:
            try:
                read = await asyncio.to_thread(read_made_clip, tenant_id, clip_id)
                if read is None:
                    words = NOT_FOUND_TEXT
                elif read.clip is None:
                    words = rows_vm.closed_text(read.reason, failed=failed)
                    again = read.reason in ("not_made", "queue_off")
                else:
                    clip = read.clip if kept is None else _plain(kept[0])
                    files = [
                        (b.segment.key, "image" if b.kind == "photo" else "video")
                        for b in clip.blocks
                    ]
                    own = [{"key": b.segment.key} for b in clip.blocks if b.kind == "video"]
                    paths = await asyncio.to_thread(file_paths, tenant_id, files)
                    look = await asyncio.to_thread(preview_look, tenant_id, clip)
                    strips = (
                        await asyncio.to_thread(read_strips, tenant_id, strip_video_keys(own))
                    ).strips
            except Exception as exc:  # noqa: BLE001 — the boundary of the screen
                logger.warning("made clip not read (%s)", type(exc).__name__)
                words, again, read = _DB_ERROR, True, None
        async with self:
            if self._generation != mark or self.piece_id != piece:
                return
            self.loading = False
            if words or read is None or read.clip is None:
                self.closed, self.closed_retry = words, again
            else:
                self._clip = clip
                self._revision = read.revision
                self._paths, self._strips = paths, strips
                self._palette = list(look.palette)
                self.font_path = look.font_path
                self.font_family = clip_texts_vm.brand_font_family(
                    look.font_name, has_file=bool(look.font_path)
                )
                self.font_css_url = "" if look.font_path else google_fonts_url(look.font_name)
                self._draw()
                self.ready = True
                if kept is not None:
                    self._bring_back(_plain(kept[1]), read)
        yield rx.call_script(focus_script(TITLE_ID))

    def _bring_back(self, outcome: SaveOutcome, read: MadeClipRead) -> None:
        """His refused changes, shown again with why: over the version just read when its
        recipe is the one he changed, else over a newer one, which is never written over."""
        self._forget_kept(self.piece_id)
        clip = self._made()
        if clip is not None and read.clip is not None:
            if read.clip.brief.media != clip.brief.media:
                self._refused(SaveOutcome(SAVE_MOVED_TEXT, MOVED), None)
            elif outcome.code != MOVED:
                self._refused(outcome, None)

    def _leave(self) -> list[rx.event.EventSpec]:
        """Close and take the editor off the address."""
        piece, in_app = self.piece_id, self._opened_in_app
        _on_page, wanted = self._address()
        self._reset()
        self._opened_in_app = False
        events: list[rx.event.EventSpec] = [rx.call_script(focus_script(DETAIL_TITLE_ID))]
        if wanted and in_app:
            events.append(rx.call_script(_HISTORY_BACK))
        elif wanted:
            events.append(rx.redirect(f"/drafts/{piece}", replace=True))
        return events

    @rx.event
    def request_close(self) -> list[rx.event.EventSpec]:
        """«Cancelar» and «Volver a la publicación»: with changes, it asks first."""
        if self.saving:
            return []
        if self.changed:
            self.leave_open = True
            return []
        return self._leave()

    @rx.event
    def set_leave_open(self, value: bool) -> None:
        """The question's own close (Esc) is «Volver»."""
        self.leave_open = bool(value)

    @rx.event
    def stay(self) -> None:
        self.leave_open = False

    @rx.event
    def discard(self) -> list[rx.event.EventSpec]:
        """«Salir sin guardar»."""
        return [] if self.saving else self._leave()

    @rx.event
    def page_left(self) -> None:
        """Another page took over: «atrás» no longer leads to this piece's detail. His
        changes stay, for when he comes back to this address."""
        self._opened_in_app = False
        self._on_page = False

    @rx.event
    def page_shown(self) -> rx.event.EventSpec | None:
        """The page is drawn. Read before that (a slow first load), the title was not there
        yet to take the focus."""
        self._on_page = True
        return rx.call_script(focus_script(TITLE_ID)) if self.ready or self.closed else None

    # -- choosing --------------------------------------------------------------------------

    def _choose(self, block_id: str) -> None:
        self.selected = block_id
        self.block_problem = self.notice = ""
        self._before_keys = {}
        if self.join_open:
            self.join_open = ""
            self._draw_joins()
        clip = self._made()
        block = next((b for b in clip.blocks if b.id == block_id), None) if clip else None
        if block is not None and block.kind == "ai_part" and block.made is None:
            self.block_problem = rows_vm.operation_text(block.trim_code)
        self._draw_trim()

    def _busy(self) -> bool:
        return self.saving or not self.ready

    @rx.event
    def select(self, block_id: str) -> rx.event.EventSpec | None:
        """A block tapped: its panel shows and comes into view; tapped again, it lets go."""
        if self._busy():
            return None
        self._choose("" if self.selected == block_id else block_id)
        if not self.selected:
            return None
        return rx.call_script(f"window.__qTimeline?.reveal({json.dumps(block_id)})")

    @rx.event
    def done(self) -> rx.event.EventSpec | None:
        block = self.selected
        self._choose("")
        return self._focus_block(block) if block else None

    @staticmethod
    def _focus_block(block_id: str) -> rx.event.EventSpec:
        return rx.call_script(f"window.__qTimeline?.focusAfter({json.dumps(block_id)})")

    # -- changing --------------------------------------------------------------------------

    def _take(self, edit: vm.Edit, line: str = "") -> bool:
        """Keep what an operation left, with its live line. Whether it was done."""
        before = self._made()
        if before is None:
            return False
        self.block_problem = rows_vm.operation_text(edit.problem)
        if edit.problem or edit.clip is before:
            return False
        self._clip = edit.clip
        if not self.moved:
            self.error = ""  # he changed it: the old refusal is old news
        self._draw()
        self._draw_trim()
        extra = rows_vm.after_line(before, edit)
        self.notice = " ".join(words for words in (line, extra) if words)
        return True

    def _move(self, block_id: str, to: int) -> None:
        clip = self._made()
        if clip is None:
            return
        items = self._items()
        old = next((i.get("ai_n") or 0 for i in items if i["id"] == block_id), 0)
        to = min(max(to, 0), len(items) - 1)
        if not any(i["id"] == block_id for i in items) or items[to]["id"] == block_id:
            return
        if self._take(vm.move_block(clip, block_id, to)):
            moved = timeline_vm.moved_text(self._items(), block_id, was=old)
            self.notice = " ".join(words for words in (moved, self.notice) if words)

    @rx.event
    def bar_action(self, label: str) -> rx.event.EventSpec | None:
        """The chosen block's bar: «Quitar». The focus goes to the block that took its place."""
        clip = self._made()
        if self._busy() or clip is None or label != clip_editor_vm.REMOVE:
            return None
        items = self._items()
        at = next((n for n, i in enumerate(items) if i["id"] == self.selected), None)
        if at is None:
            return None
        line = rows_vm.removed_line(items, self.selected)
        if not self._take(vm.remove_block(clip, self.selected), line):
            return None
        said = self.notice
        self._choose("")
        self.notice = said
        after = self._items()
        return self._focus_block(str(after[min(at, len(after) - 1)]["id"]))

    def _item(self, block_id: str) -> dict[str, Any]:
        return next((i for i in self._items() if i["id"] == block_id), {})

    def _trim_photo(self, block_id: str, seconds: float) -> None:
        clip, items = self._made(), self._items()
        at = next((n for n, i in enumerate(items, 1) if i["id"] == block_id), 0)
        if clip is None or not at or abs(items[at - 1]["dur"] - seconds) < 0.005:
            return
        line = clip_photos_vm.changed_line(at, seconds)
        self._take(vm.trim_block(clip, block_id, 0.0, seconds), line)

    def _trim_video(self, block_id: str, edge: str, wanted: float) -> None:
        """A bar of an own video at second `wanted` of its file, inside what it may take."""
        clip, items = self._made(), self._items()
        at = next((n for n, i in enumerate(items, 1) if i["id"] == block_id), 0)
        if clip is None or not at:
            return
        item = items[at - 1]
        start, end, speed = item["src_start"], item["src_end"], item["speed"]
        low, high = clip_editor_vm.trim_bounds(
            edge=edge, start=start, end=end, length=item["src_len"], speed=speed
        )
        value = clip_editor_vm.trim_value(wanted, (low, high))
        now = start if edge == "start" else end
        if abs(value - now) >= 0.005:
            new = (value, end) if edge == "start" else (start, value)
            longer = new[1] - new[0] > end - start
            self._take(
                vm.trim_block(clip, block_id, *new, source_seconds=item["src_len"]),
                clip_editor_vm.trim_line(at, longer=longer),
            )
        shorter = wanted > high + 0.005 if edge == "start" else wanted < low - 0.005
        beyond = wanted < low - 0.005 if edge == "start" else wanted > high + 0.005
        if shorter:
            self.block_problem = clip_editor_vm.too_short_text(speed)
        elif beyond and (low > 0.005 if edge == "start" else high < item["src_len"] - 0.005):
            self.block_problem = rows_vm.SOURCE_TOO_LONG

    def _trim_ai(self, block_id: str, start: float, end: float, line: str = "") -> bool:
        """The stretch an AI part plays, counted from where its own video starts."""
        clip = self._made()
        block = next((b for b in clip.blocks if b.id == block_id), None) if clip else None
        if clip is None or block is None or block.made is None:
            return False
        shift = block.made[0]
        return self._take(
            vm.trim_block(clip, block_id, round(start + shift, 3), round(end + shift, 3)), line
        )

    def _ai_bar(self, block_id: str, what: str, number: float) -> None:
        """What a bar or the centre of an AI part sends (`ai_block_vm.HANDLE_*`): the seconds
        it plays now, its new start, or the keys' Escape and end."""
        clip = self._made()
        trim = None if clip is None else rows_vm.trim_of(clip, block_id)
        if trim is None:
            return
        start, end, made = trim
        n = int(self._item(block_id)["ai_n"])
        edge = ai_block_vm.HANDLE_TRIM_STEP.get(what, what)
        if edge in ai_block_vm.HANDLE_RELEASE:
            if what == edge:
                self._before_keys.pop(block_id, None)
            else:
                self._before_keys.setdefault(block_id, [start, end])
            length = min(number, self._ai_room(end - start))
            new = ai_block_vm.trim_with_length(start, end, made, edge, length)
            if new != (start, end):
                # with the keys, it is said once, when the focus leaves the bar
                said = ai_block_vm.trim_notice(n, new[1] - new[0]) if what == edge else ""
                self._trim_ai(block_id, *new, said)
        elif what == ai_block_vm.HANDLE_SLIDE:
            new = ai_block_vm.trim_slide(start, end, made, number - start)
            if new != (start, end):
                self._trim_ai(block_id, *new, ai_block_vm.slide_notice(*new))
        elif what == ai_block_vm.HANDLE_UNDO:
            back = self._before_keys.pop(block_id, None)
            if back is not None:
                self._trim_ai(block_id, *back, ai_block_vm.trim_notice(n, back[1] - back[0]))
        elif what in ai_block_vm.HANDLE_SETTLE:
            back = self._before_keys.pop(block_id, None)
            if back is not None and tuple(back) != (start, end):
                self.notice = ai_block_vm.trim_notice(n, end - start)

    @rx.event
    def nudge_trim(self, action: str) -> None:
        """The buttons of the chosen AI part's panel, ½ s each."""
        clip = self._made()
        trim = None if clip is None else rows_vm.trim_of(clip, self.selected)
        if self._busy() or trim is None:
            return
        start, end, made = trim
        new = ai_block_vm.trim_nudge(start, end, made, self._ai_room(end - start), action)
        if new == (start, end):
            return
        n = int(self._item(self.selected)["ai_n"])
        slid = action not in ai_block_vm.TRIM_NUDGE_ENDS
        line = (
            ai_block_vm.slide_notice(*new) if slid else ai_block_vm.trim_notice(n, new[1] - new[0])
        )
        self._trim_ai(self.selected, *new, line)

    @rx.event
    def block_key(self, block_id: str, edge: str, key: str) -> rx.event.EventSpec | None:
        """The keyboard on the timeline: Escape lets go, ←/→ move a block one place, or its
        bar ½ s. A text or effect follows its block."""
        if self._busy():
            return None
        if key == "Escape":
            if edge == "join":
                self.join_open = ""
                self._draw_joins()
            elif self.selected:
                self._choose("")
            return None
        item = self._item(block_id)
        if key not in ("ArrowLeft", "ArrowRight") or not item:
            return None
        step = -1 if key == "ArrowLeft" else 1
        if edge not in ("start", "end"):
            ids = [i["id"] for i in self._items()]
            self._move(block_id, ids.index(block_id) + step)
        elif item["kind"] == "photo" and edge == "end":
            new, why = clip_photos_vm.nudge(item["dur"], step * clip_photos_vm.NUDGE_S)
            if not why:
                self._trim_photo(block_id, new)
        elif item["kind"] == "video":
            now = item["src_start"] if edge == "start" else item["src_end"]
            moved = timeline_vm.snap(now + step * timeline_vm.STEP_S)
            if abs(moved - now) < 0.005:
                moved = now + step * timeline_vm.STEP_S
            self._trim_video(block_id, edge, moved)
        return None

    @rx.event
    def drop_block(self, block_id: str, what: str, value: float) -> None:
        """A block dropped at a new place, or a bar let go at a new second."""
        number, item = _number(value), self._item(block_id)
        if self._busy() or number is None or not item:
            return
        if what == "move":
            self._move(block_id, int(round(number)))
        elif item["kind"] == "ai":
            self._ai_bar(block_id, what, number)
        elif item["kind"] == "photo" and what == "end":
            self._trim_photo(block_id, clip_photos_vm.from_drag(number))
        elif item["kind"] == "video" and what in ("start", "end"):
            self._trim_video(block_id, what, number)

    # -- the joins -------------------------------------------------------------------------

    @rx.var
    def join_chosen(self) -> dict[str, str]:
        return next((row for row in self.joins if row["id"] == self.join_open), {})

    @rx.var
    def join_choices(self) -> list[dict[str, str]]:
        return clip_joins_vm.option_rows(self.join_chosen) if self.join_chosen else []

    @rx.var
    def join_seconds(self) -> float:
        return float(self.join_chosen.get("seconds") or 0.0)

    @rx.var
    def join_seconds_min(self) -> float:
        return float(self.join_chosen.get("seconds_min") or 0.0)

    @rx.var
    def join_seconds_max(self) -> float:
        return float(self.join_chosen.get("seconds_max") or 0.0)

    @rx.var
    def join_directions(self) -> list[dict[str, str]]:
        row = self.join_chosen
        return clip_joins_vm.direction_rows(row) if row.get("has_direction") else []

    @rx.event
    def open_join(self, block_id: str) -> rx.event.EventSpec | None:
        """A join tapped: its panel shows; tapped again, it closes."""
        if self._busy() or not any(row["id"] == block_id for row in self.joins):
            return None
        was = self.join_open
        self._choose("")
        self.join_open = "" if was == block_id else block_id
        self._draw_joins()
        if not self.join_open:
            return None
        return rx.call_script(f"window.__qTimeline?.revealJoin({json.dumps(block_id)})")

    @rx.event
    def close_join(self) -> rx.event.EventSpec | None:
        block_id, self.join_open = self.join_open, ""
        self._draw_joins()
        if not block_id:
            return None
        return rx.call_script(f"window.__qTimeline?.focusJoin({json.dumps(block_id)})")

    def _put_join(self, kind: str, seconds: float | None, way: str | None, line: str) -> None:
        clip = self._made()
        if clip is None:
            return
        use = clip_joins_vm.use_of(kind, seconds, way)
        server_use = None if use is None else clip_joins_vm._server_use(use)
        self._take(vm.set_join(clip, self.join_open, server_use), line)

    @rx.event
    def set_join(self, value: str | list[str]) -> None:
        """The open join takes a kind it offers now."""
        row, kind, clip = self.join_chosen, _picked(value), self._made()
        if self._busy() or not row or clip is None or kind == row["kind"]:
            return
        if kind not in row["offered"].split(","):
            return
        at = next(n for n, b in enumerate(clip.blocks) if b.id == row["id"])
        fit = clip_joins_vm.fit_seconds(rows_vm.contract_segments(clip), at, kind)
        seconds = clip_joins_vm.start_seconds(kind, fit)
        if kind != clip_joins_vm.CUT and seconds is None:
            return
        line = clip_joins_vm.put_line(row["before_label"], row["after_label"], kind)
        self._put_join(kind, seconds, None, line)

    @rx.event
    def set_join_seconds(self, value: list[float] | float | str) -> None:
        """The open join's duration, never past what fits."""
        row, seconds = self.join_chosen, clip_joins_vm.seconds_from_slider(value)
        if self._busy() or not row or seconds is None or not row["has_seconds"] or not row["fit"]:
            return
        low, fit = float(row["seconds_min"]), float(row["fit"])
        chosen = min(max(clip_joins_vm.snap_seconds(seconds), low), fit)
        if abs(chosen - float(row["seconds"] or 0)) < 1e-9:
            return
        line = clip_joins_vm.seconds_put_line(row["before_label"], row["after_label"], chosen)
        self._put_join(row["kind"], chosen, row["direction"] or None, line)

    @rx.event
    def set_join_direction(self, value: str | list[str]) -> None:
        row, way = self.join_chosen, _picked(value)
        if self._busy() or not row or not row["has_direction"] or way == row["direction"]:
            return
        if way not in row["directions"].split(","):
            return
        line = clip_joins_vm.direction_put_line(row["after_label"], way)
        self._put_join(row["kind"], float(row["seconds"]), way, line)

    # -- the preview -----------------------------------------------------------------------

    @rx.event
    def report_media(
        self, key: str, seconds: float, _width: int = 0, _height: int = 0
    ) -> rx.event.EventSpec | None:
        """The browser measured one of the videos, or could not play it: its address is
        asked for again, once."""
        value = _number(seconds)
        if value is None or key not in self._paths:
            return None
        if value > 0:
            self._renewed = [k for k in self._renewed if k != key]
            if self._seconds.get(key) != round(value, 2):
                self._seconds = {**self._seconds, key: round(value, 2)}
                self._draw()
            return None
        if value == 0 or not self._paths[key]:
            return None
        if key in self._renewed:
            self._paths = {**self._paths, key: ""}
            self._draw()
            return None
        self._renewed = [*self._renewed, key]
        return ClipMadeEditorState.renew_path(key)

    @rx.event(background=True)
    async def renew_path(self, key: str) -> None:
        async with self:
            mark = self._generation
            clip = self._made()
            tenant_id = await self._tenant()
            mine = clip is not None and any(s.key == key for s in clip.brief.media.segments)
        if tenant_id is None or not mine:
            return
        paths = await asyncio.to_thread(file_paths, tenant_id, [(key, "video")], renew=[key])
        async with self:
            if self._generation == mark:
                self._paths = {**self._paths, **paths}
                self._draw()

    # -- saving ----------------------------------------------------------------------------

    @rx.event(background=True)
    async def save(self) -> AsyncIterator[Any]:
        """«Guardar cambios»: one call, over the version that was read. Refused, his changes
        stay and that version is read again for the next try. Ended after a logout or in
        another business, it leaves no trace on the new session."""
        async with self:
            piece = self.piece_id
            clip = self._made()
            busy = self._busy() or self._saving_now(piece) or self.leave_open
            if busy or self.save_off or clip is None or not editor_reachable():
                return
            clip_id = tenant_uuid(piece)
            tenant_id = await self._tenant()
            mark, revision = self._generation, self._revision
            began, session = time.time(), await self._session()
            if tenant_id is None or clip_id is None:
                self.error = NO_SESSION_TEXT
            else:
                self.saving = True
                self.error = ""
                self._in_flight = {**self._in_flight, piece: began}
        if tenant_id is None or clip_id is None:
            yield rx.call_script(focus_script(ERROR_ID))
            return
        outcome = SaveOutcome(SAVE_FAILED_TEXT, OTHER)
        recipe = vm.save_args(clip)
        events: list[Any] = []
        try:
            again: MadeClipRead | None = None
            try:
                user_id = await asyncio.to_thread(acting_user_id, tenant_id)
                if user_id is not None:
                    outcome = await asyncio.to_thread(
                        save_made_clip, tenant_id, user_id, clip_id, clip, revision
                    )
            except Exception as exc:  # noqa: BLE001 — the boundary of the event
                logger.warning("made clip not saved (%s)", type(exc).__name__)
            if outcome.text and outcome.code != MOVED:
                try:
                    again = await asyncio.to_thread(read_made_clip, tenant_id, clip_id)
                except Exception as exc:  # noqa: BLE001 — the next save still says it moved
                    logger.warning("made clip not read again (%s)", type(exc).__name__)
            async with self:
                if await self._session() != session:
                    return
                if outcome.text and self._saved_already(piece, revision, recipe):
                    return  # an earlier save, given up for lost, had kept these changes
                here = self.piece_id == piece
                same = here and self._generation == mark
                if not outcome.text:
                    self.saved_piece, self.saved_revision = piece, revision
                    self._saved_recipe = recipe
                    self._forget_kept(piece)
                    now = self._made()
                    if here and self.changed and now and vm.save_args(now) != recipe:
                        # he went on after this save was given up for lost
                        self.error, self.moved = SAVE_MOVED_TEXT, True
                    elif here:
                        events = self._leave()
                elif same:
                    self._refused(outcome, again)
                    events = [rx.call_script(focus_script(ERROR_ID))]
                else:
                    self._kept = {**self._kept, piece: (clip, outcome)}
                    if here and not self.changed:  # he came back meanwhile: they come back too
                        self._reset(piece)
                        self.loading = True
                        events = [ClipMadeEditorState.read]
                if outcome.text and not (same and self._on_page):
                    events.append(rx.toast.warning(outcome.text))
        finally:
            async with self:
                if self._in_flight.get(piece) == began:
                    self._in_flight = {p: at for p, at in self._in_flight.items() if p != piece}
                    if self.piece_id == piece:
                        self.saving = False
        for event in events:
            yield event
        if not outcome.text:
            yield CreativeState.load_draft(piece)  # «armando», and the poll starts
            yield PendingState.refresh_now

    def _saved_already(self, piece: str, revision: int, recipe: Any) -> bool:
        """These same changes, over that same version, were saved from here."""
        saved = (self.saved_piece, self.saved_revision, _plain(self._saved_recipe))
        return saved == (piece, revision, recipe)

    def _forget_kept(self, piece: str) -> None:
        self._kept = {p: v for p, v in self._kept.items() if p != piece}

    def _refused(self, outcome: SaveOutcome, again: MadeClipRead | None) -> None:
        """Why the save on screen was refused; a missing file's block stays chosen."""
        clip = self._made()
        self.moved = outcome.code == MOVED
        if outcome.code == FILES_MISSING:
            self._missing = list(outcome.missing)
            self._draw()
            if self._missing:
                self._choose(self._missing[0])
        self.error = outcome.text
        # only the same recipe: another one is a newer version, never written over
        if again is not None and again.clip is not None and clip is not None:
            if again.clip.brief.media == clip.brief.media:
                self._revision = again.revision

    def _saving_now(self, piece: str) -> bool:
        """A save of `piece` is on its way: one older than `SAVE_HOLD_S` was lost with the
        server (a restart), and holds nothing back."""
        began = self._in_flight.get(piece)
        return began is not None and 0 <= time.time() - began < SAVE_HOLD_S

    @rx.event
    def check_saving(self, _tick: Any = None) -> rx.event.EventSpec | None:
        """The heartbeat of «Guardando…»: a lost save gives the screen back."""
        if not self.saving or self._saving_now(self.piece_id):
            return None
        self._drop_lost_save()
        return rx.call_script(focus_script(ERROR_ID))

    def _drop_lost_save(self) -> None:
        self.saving = False
        self._in_flight = {p: at for p, at in self._in_flight.items() if p != self.piece_id}
        if self.changed:
            self.error = SAVE_FAILED_TEXT

    @rx.event
    def forget_saved(self, piece_id: str, revision: int) -> None:
        """The detail shows `piece_id` made, at `revision`: its next wait is another one's.
        Right after saving it still shows the version saved over: that one does not count."""
        if piece_id == self.saved_piece and revision > self.saved_revision:
            self.saved_piece, self.saved_revision, self._saved_recipe = "", 0, None

    # -- the detail's button (`BUTTON_ON`) -------------------------------------------------

    @rx.event(background=True)
    async def load_entry(self, piece_id: str) -> None:
        """Whether this piece offers «Editar video»: nothing is read with it off."""
        async with self:
            self.entry_piece = self.entry_note = ""
            self._entry_mark = mark = fresh_mark()
            tenant_id = await self._tenant()
        clip_id = tenant_uuid(piece_id)
        if not BUTTON_ON or not editor_reachable() or tenant_id is None or clip_id is None:
            return
        try:
            read = await asyncio.to_thread(read_made_clip, tenant_id, clip_id)
        except Exception as exc:  # noqa: BLE001 — an extra of the detail: hidden, never fatal
            logger.warning("made clip's editor not offered (%s)", type(exc).__name__)
            return
        if read is None or (read.reason and read.reason not in rows_vm.NEVER_EDITABLE):
            return
        async with self:
            if self._entry_mark != mark:
                return  # another piece is on screen by now
            self.entry_piece = piece_id
            self.entry_note = rows_vm.closed_text(read.reason) if read.reason else ""
