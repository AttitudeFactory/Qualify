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
import re
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any, Final
from uuid import UUID

import reflex as rx
from qualify_api.creative.clip_ai_part_actions import SAVE_FAILED_TEXT, SAVE_MOVED_TEXT
from qualify_api.creative.local_cap import local_daily_cap
from qualify_creative.schemas import EffectUse

from . import (
    ai_block_vm,
    clip_editor_vm,
    clip_joins_vm,
    clip_logo_vm,
    clip_photos_vm,
    clip_texts_vm,
)
from . import clip_made_editor_rows_vm as rows_vm
from . import clip_made_editor_vm as vm
from . import editor_preview_contract as contract
from .auth_state import AuthState
from .clip_joins_vm import FIND_HINT
from .clip_made_edit_state import DETAIL_TITLE_ID, NO_CHANGES, SAVE_NOTE, focus_script
from .clip_made_editor_logo import (
    RENEW_EVERY_S,
    SHOW_LOGO,
    ClipMadeLogoMixin,
    read_brand_logos,
    with_logo_views,
)
from .clip_made_editor_provider import MadeClipRead, read_made_clip
from .clip_made_editor_save import (
    DAY_SPENT,
    FILES_MISSING,
    MOVED,
    OTHER,
    SaveOutcome,
    business_rubro,
    day_spent_text,
    file_paths,
    preview_look,
    save_made_clip,
)
from .connections_provider import acting_user_id
from .creative_state import _ASSETS_ROOT, _DB_ERROR, CreativeState, google_fonts_url
from .discard_dialog import freed_text, seconds_notice
from .final_video_card_state import NOT_FOUND_TEXT
from .fresh_mark import fresh_mark, mark_field
from .part_progress_state import NO_SESSION_TEXT
from .pending_state import PendingState
from .tenant import tenant_uuid
from .ui import timeline_vm
from .upload_preview_state import read_strips, strip_video_keys

logger = logging.getLogger(__name__)

#: On where `QUALIFY_CLIP_EDITOR` is: «Recortar partes» leaves the pieces it covers. Off,
#: nothing is read on the detail and the address opens the editor only outside production.
BUTTON_ON: Final = True

EDIT_PARAM: Final = "editar"
EDIT_VALUE: Final = "video"
#: An address of this app, never another site's («//otro.com», «/\\otro.com»).
_APP_PATH: Final = re.compile(r"/(?![/\\])[^\s\\]{0,500}")
_HISTORY_BACK: Final = "window.history.back()"

EDIT_VIDEO: Final = "Editar video"
EDIT_NOTE: Final = (
    "Cambia el orden, los recortes, los efectos, las palabras y el logo de tu video. Gratis."
)
HINT: Final = "Toca un bloque para cambiarlo."
HINT_AI: Final = (
    "Toca un bloque para cambiarlo. Para rehacer o sumar una parte con IA, vuelve a la publicación."
)
HINT_MOVE: Final = "Mantén pulsado un bloque y arrástralo para moverlo."
#: Beside «Agregar», which offers only texts, effects and the logo.
OTHER_FILES: Final = "Para usar otras fotos, videos o música, crea un video nuevo."
#: Back on a Clip left with changes (through «Subir logo») for another publication.
UNSAVED_BACK: Final = "Aquí están los cambios que no habías guardado."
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


def entry_offered() -> bool:
    """Whether the detail of a made Clip can offer «Editar video» here."""
    return BUTTON_ON and editor_reachable()


def _number(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _picked(value: str | list[str]) -> str:
    return (value[0] if value else "") if isinstance(value, list) else value


def _effects_offered() -> list[str]:
    """The effects that go over the video and can be drawn here."""
    return [
        effect.effect_id
        for effect in contract.effects_offered(has_own_video=True)
        if effect.preview_asset and contract.effect_available(effect, _ASSETS_ROOT)
    ]


def _plain(value: Any) -> Any:
    """What a state variable holds, without Reflex's proxy."""
    return getattr(value, "__wrapped__", value)


class ClipMadeEditorState(ClipMadeLogoMixin, rx.State):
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
    #: Where he was going when the question came up ("" = just out of the editor).
    _leave_to: str = ""
    changed: bool = False
    #: Why the video as it is cannot be saved ("" = it can).
    problem: str = ""
    #: The last save's refusal, and whether a newer version exists.
    error: str = ""
    moved: bool = False
    #: The day's changes are spent: what the server said ("" = not known).
    day_spent: str = ""
    #: The live line, what the last change did besides what he asked for, and why the last
    #: change of the chosen block was not made.
    notice: str = ""
    side_note: str = ""
    block_problem: str = ""
    #: The last «Quitar» can still be undone.
    can_undo: bool = False
    selected: str = ""
    join_open: str = ""
    has_ai: bool = False
    #: The piece whose video is being made after a save from here, and the version it was
    #: saved over.
    saved_piece: str = ""
    #: How the video saved here ended, for a screen reader on its page.
    landed_piece: str = ""
    landed: str = ""
    saved_revision: int = 0
    #: m-25389196: the detail's button, once it is on: the piece it was read for, and why
    #: this kind of video is never edited ("" = the button leads here).
    entry_piece: str = ""
    entry_note: str = ""
    #: Whether it can be offered at all, and the piece whose read ended: until then the
    #: button's place is kept empty.
    entry_on: bool = entry_offered()
    entry_read: str = ""

    # -- what the timeline and the preview draw (`_draw`) --
    media_rows: list[dict[str, str]] = []
    frames: dict[str, list[dict[str, str]]] = {}
    text_rows: list[dict[str, str]] = []
    #: The texts that say something: one left empty takes nobody's place.
    texts_written: int = 0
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
    #: The typography's name (the final video sizes a script face apart).
    font_name: str = ""
    font_path: str = ""
    font_css_url: str = ""

    #: The chosen AI part's trim panel ({} = none).
    trim: dict[str, str] = {}
    #: The chosen text's panel (`rows_vm.text_panel`), and what is wrong with it.
    text_row: dict[str, str] = {}
    text_fade: float = clip_texts_vm.FADE_DEFAULT
    text_colors: list[dict[str, str]] = []
    text_warning: str = ""
    #: «Efecto» of «Agregar»: its panel is open, the parts marked, the filter he chose and
    #: why the last effect was not put.
    effects_open: bool = False
    effect_parts: list[str] = []
    effect_filter: str = ""
    effect_error: str = ""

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
    #: Before the last «Quitar»: `(clip, missing blocks, what left, its line)`.
    _undo: Any = None
    #: The words of the text in the panel before he typed (None = he is not typing).
    _typed_from: str | None = None
    #: The last words of the text in the panel, as `(text, words)`: deleting letters does not
    #: change them, so that «Deshacer» never gives back an empty text.
    _written: tuple[str, str] = ("", "")
    #: A text just put says when it shows, in its panel.
    _fresh_text: str = ""
    #: Where the preview rests: a new text goes there.
    _playhead: float = 0.0
    #: The effects' category of the business.
    _rubro: str = ""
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
        self._leave_to = ""
        self.closed = self.problem = self.error = self.notice = self.block_problem = ""
        self.selected = self.join_open = self.side_note = self.day_spent = ""
        self.trim = {}
        self.text_row, self.text_colors, self.text_warning = {}, [], ""
        self.effects_open, self.effect_parts = False, []
        self.effect_filter = self.effect_error = self._fresh_text = ""
        self._typed_from, self._playhead, self._written = None, 0.0, ("", "")
        self._forget_undo()
        self.media_rows, self.text_rows, self.joins, self.ticks = [], [], [], []
        self.texts_written = 0
        self.effect_lanes, self.effect_names, self.frames = [], [], {}
        self.seq_json, self.seq_texts, self.seq_effects = "", [], []
        self._reset_logo()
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
        self.texts_written = sum(not text.blank for text in clip.texts)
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
        layers = [o for o in layers if o["kind"] != "text" or str(o["label"]).strip()]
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
                position=None if o.position is None else {"x": o.position[0], "y": o.position[1]},
                block=o.id,
            )
            for at, o in enumerate(shown.texts)
        ]
        self.seq_effects = [
            {"url": o.url, "index": str(at), "opacity": f"{o.opacity:g}"}
            for at, o in enumerate(shown.effects)
        ]
        clip = self._made()
        if clip is not None:
            self._draw_logo(clip, editor_href(self.piece_id))

    @rx.var
    def chosen(self) -> dict[str, str]:
        """The chosen block's row ({} = none). The logo is on the video, not on the tracks."""
        if self.selected == clip_logo_vm.BLOCK:
            name = clip_logo_vm.TITLE
            return {"id": clip_logo_vm.BLOCK, "kind": "logo", "label": name, "panel": name}
        rows = [*self.media_rows, *self.text_rows, *(r for lane in self.effect_lanes for r in lane)]
        return timeline_vm.find_block(rows, self.selected) if self.selected else {}

    @rx.var
    def chosen_kind(self) -> str:
        return self.chosen.get("kind", "")

    @rx.var
    def chosen_label(self) -> str:
        """Its short name; a text with nothing written is not on the track yet."""
        return self.chosen.get("label", "") or (clip_texts_vm.TITLE if self.text_row else "")

    @rx.var
    def text_open(self) -> bool:
        """What is chosen is a text."""
        return bool(self.text_row)

    @rx.var
    def help_lines(self) -> list[str]:
        """What helps now, under the tracks: with a join open, what it did to a text or effect
        and how long the video is; with a block chosen, nothing but what just happened (the
        timeline's own live line); else what can be touched."""
        if self.join_open:
            return [line for line in (self.side_note, self.sum_line) if line]
        if self.selected:
            return []
        lines = [HINT_AI if self.has_ai else HINT]
        clip = self._made()
        if clip is not None and len(clip.blocks) > 1:
            lines.append(HINT_MOVE)
        return [*lines, FIND_HINT] if self.joins else lines

    @rx.var
    def reason(self) -> str:
        """The line over «Guardar cambios»: why it is off, or that saving is free. Nothing
        when the last save's refusal, on screen, already says it."""
        if self.moved or (self.error and self.problem in ("", self.error)):
            return ""
        return self.day_spent or self.problem or (SAVE_NOTE if self.changed else NO_CHANGES)

    @rx.var
    def save_off(self) -> bool:
        return not self.changed or bool(self.problem) or self.moved or bool(self.day_spent)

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

    def _draw_text(self) -> None:
        """The chosen text's panel, with why it cannot stay as it is."""
        clip = self._made()
        self.text_row, self.text_warning = {}, ""
        if clip is None or not self.selected:
            return
        row, self.text_fade, self.text_colors = rows_vm.text_panel(
            clip, self.selected, self._items(), self._palette
        )
        if row and self._fresh_text == self.selected:
            text = next(t.value for t in clip.texts if t.id == self.selected)
            end = self._total() if text.end_s is None else text.end_s
            row["added_line"] = clip_texts_vm.added_line(text.start_s, end)
        self.text_row = row
        if row:
            clash = next((c for c in rows_vm.clashes(clip) if self.selected in c[:2]), None)
            self.text_warning = clip_texts_vm.clash_line(clash[2]) if clash else ""

    def _total(self) -> float:
        clip = self._made()
        return 0.0 if clip is None else clip_editor_vm.media_total(self._items())

    def _ai_room(self, length: float) -> float:
        """The most an AI part that plays `length` s may play: the video's 60 s."""
        clip = self._made()
        total = 0.0 if clip is None else vm.total_seconds(clip)
        return length + max(ai_block_vm.CLIP_MAX_SECONDS - total, 0.0)

    # -- opening, leaving and the address --------------------------------------------------

    @rx.event
    async def open_editor(self, piece_id: str) -> rx.event.EventSpec | None:
        """The detail's «Editar video»: its own address, so «atrás» comes back here. Not over
        an open text edit: the page is read again and what he typed would be lost."""
        if not editor_reachable() or tenant_uuid(piece_id) is None:
            return None
        if (await self.get_state(CreativeState)).edit_mode:
            return None
        self._opened_in_app = True
        return rx.redirect(editor_href(piece_id))

    @rx.event
    async def sync_url(self) -> list[rx.event.EventSpec]:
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
                    # a reload keeps his changes, not «Deshacer», which is of a moment ago;
                    # the page that shows the files is new
                    if self.can_undo:
                        self._forget_undo()
                        self.notice = ""
                    return [ClipMadeEditorState.renew_paths]
                self._reset(piece)
                self.loading = True
                return [ClipMadeEditorState.read]
            if self.changed or self.saving:
                self.leave_open = self.changed and not self.saving
                self._leave_to = ""
                self._opened_in_app = True
                return [rx.redirect(editor_href(piece))]
        if self.piece_id:
            clip = self._made()
            if self.changed and not self.saving and clip is not None:
                # left without being asked («Subir logo»): they come back with the Clip
                self._kept = {**self._kept, self.piece_id: (clip, SaveOutcome())}
            self._reset()
        if not piece or not wanted:
            return []
        creative = await self.get_state(CreativeState)
        if creative.edit_mode and creative.draft and creative.draft.draft_id == piece:
            creative._edit_kept = True  # back to his text, still being written
            return [rx.redirect(f"/drafts/{piece}", replace=True)]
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
        rubro = spent = ""
        logos: list[dict[str, str]] | None = []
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
                    own = [{"key": b.segment.key} for b in clip.blocks if b.kind == "video"]
                    logos = await read_brand_logos(tenant_id, clip.brief.brand_id)
                    paths = await asyncio.to_thread(file_paths, tenant_id, self._files(clip))
                    paths = with_logo_views(paths, logos)
                    look = await asyncio.to_thread(preview_look, tenant_id, clip)
                    rubro = await asyncio.to_thread(business_rubro, tenant_id, clip)
                    spent = await asyncio.to_thread(day_spent_text, tenant_id)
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
                self._brand_logos, self.logo_unread = logos or [], logos is None
                self._palette, self._rubro = list(look.palette), rubro
                self.day_spent = spent
                self.font_path, self.font_name = look.font_path, look.font_name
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
        """His unsaved changes shown again, with why when a save refused them (`outcome` is
        empty when he only went elsewhere): over the version just read when its recipe is the
        one he changed, else over a newer one, which is never written over."""
        self._forget_kept(self.piece_id)
        clip = self._made()
        if clip is not None and read.clip is not None:
            if read.clip.brief.media != clip.brief.media:
                self._refused(SaveOutcome(SAVE_MOVED_TEXT, MOVED), None)
            elif not outcome.text:
                self.notice = UNSAVED_BACK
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
            self.leave_open, self._leave_to = True, ""
            return []
        return self._leave()

    @rx.event
    def ask_leave_to(self, path: str) -> rx.event.EventSpec | None:
        """A link of the app (the menu, another publication) tapped with changes: asks first.
        `path` comes from the browser: only an address of this app is followed."""
        if not isinstance(path, str) or not _APP_PATH.fullmatch(path):
            return None
        if self.saving or not self.changed:
            return rx.redirect(path)
        self.leave_open, self._leave_to = True, path
        return None

    @rx.event
    def set_leave_open(self, value: bool) -> None:
        """The question's own close (Esc) is «Seguir editando»."""
        self.leave_open = bool(value)

    @rx.event
    def stay(self) -> None:
        self.leave_open, self._leave_to = False, ""

    @rx.event
    def discard(self) -> list[rx.event.EventSpec]:
        """«Salir sin guardar»."""
        if self.saving:
            return []
        going = self._leave_to
        if not going:
            return self._leave()
        self._reset()
        self._opened_in_app = False
        return [rx.redirect(going)]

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
        emptied = "" if block_id == self.selected else self._let_text_go()
        self.selected = block_id
        self.block_problem = self.side_note = ""
        # what the last «Quitar» did stays said while it can be undone
        self.notice = emptied or (_plain(self._undo)[3] if self.can_undo else "")
        self._before_keys = {}
        if self.join_open:
            self.join_open = ""
            self._draw_joins()
        clip = self._made()
        block = next((b for b in clip.blocks if b.id == block_id), None) if clip else None
        if block is not None and block.kind == "ai_part" and block.made is None:
            self.block_problem = rows_vm.operation_text(block.trim_code)
        self._draw_trim()
        self._draw_text()

    def _let_text_go(self) -> str:
        """The chosen text is left: one with nothing written is not kept. Its line, when it
        said something before."""
        clip = self._made()
        self._typed_from, self._fresh_text = None, ""
        texts = clip.texts if clip else ()
        blank = next((t for t in texts if t.blank and t.id == self.selected), None)
        if clip is None or blank is None:
            return ""
        self._clip = vm.drop_blank(clip)
        self._draw()
        stored = blank.id in [f"text-{n + 1}" for n in range(len(clip.brief.media.text_layers))]
        return clip_texts_vm.TEXT_REMOVED_LINE if stored else ""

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
        return self._reveal(block_id)

    @rx.event
    def done(self) -> rx.event.EventSpec | None:
        block = self.selected
        self._choose("")
        if not block:
            return None
        clip = self._made()
        left_empty = clip is not None and block.startswith("text-")
        left_empty = left_empty and all(t.id != block for t in clip.texts)
        if block == clip_logo_vm.BLOCK and clip is not None and clip.logo:
            return rx.call_script(SHOW_LOGO)  # «Toca «Listo» para verlo y moverlo»
        no_block = left_empty or block == clip_logo_vm.BLOCK
        return self._focus_block("" if no_block else block)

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
        self._forget_undo()
        self._clip = edit.clip
        if not self.moved:
            self.error = ""  # he changed it: the old refusal is old news
        self._draw()
        self._draw_trim()
        self._draw_text()
        self.side_note = rows_vm.after_line(before, edit)
        self.notice = " ".join(words for words in (line, self.side_note) if words)
        return True

    def _forget_undo(self) -> None:
        self._undo, self.can_undo = None, False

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
    def bar_action(self, label: str) -> rx.event.EventSpec | list[rx.event.EventSpec] | None:
        """The chosen block's bar: «Quitar». The focus goes to the block that took its place;
        after a text or an effect, to «Agregar»."""
        clip, gone = self._made(), self.selected
        if self._busy() or clip is None or label != clip_editor_vm.REMOVE:
            return None
        if gone == clip_logo_vm.BLOCK:
            return None  # «Quitar logo», in its panel
        missing = list(self._missing)
        items = self._items()
        at = next((n for n, i in enumerate(items) if i["id"] == gone), None)
        effect = next((e for e in clip.effects if e.id == gone), None)
        if at is not None:
            line = rows_vm.removed_line(items, gone)
            edit = vm.remove_block(clip, gone)
        elif effect is not None:
            line = clip_editor_vm.effect_removed_line(effect.value.effect_id)
            edit = vm.remove_effect(clip, gone)
        else:
            line, edit = clip_texts_vm.TEXT_REMOVED_LINE, vm.remove_text(clip, gone)
        # a text just put and left empty was never in the video
        empty = gone == self._fresh_text and any(t.id == gone and t.blank for t in clip.texts)
        if not self._take(edit, line):
            return None
        if not empty:
            self._undo = (self._with_its_words(clip, gone), missing, gone, self.notice)
            self.can_undo = True
        said = self.notice
        self._choose("")
        self.notice = "" if empty else said
        if at is None:
            return self._focus_block("")
        after = self._items()
        return self._go_on_at(str(after[min(at, len(after) - 1)]["id"]))

    @rx.event
    def undo(self) -> list[rx.event.EventSpec] | None:
        """«Deshacer»: the Clip exactly as it was before the last «Quitar»."""
        kept = _plain(self._undo)
        if self._busy() or kept is None:
            return None
        clip, self._missing, back, _line = kept
        self._forget_undo()
        self._choose("")
        self._clip = clip
        self._draw()
        self.notice = rows_vm.returned_line(clip, self._items(), back)
        if back == clip_logo_vm.BLOCK:
            return [self._focus_block("")]  # it has no block on the tracks
        return self._go_on_at(back)

    def _with_its_words(self, clip: vm.MadeClip, text_id: str) -> vm.MadeClip:
        """`clip` with the words this text had, when he deleted them before taking it out."""
        item = next((t for t in clip.texts if t.id == text_id and t.blank), None)
        if item is None:
            return clip
        written, words = self._written
        words = words if written == text_id and words.strip() else item.value.text
        return self._with_words(clip, item, words)[0].clip

    @staticmethod
    def _with_words(clip: vm.MadeClip, item: vm.MadeText, words: str) -> tuple[vm.Edit, bool]:
        """The text saying `words`, and whether its letters had to go down a size."""
        was = rows_vm.text_use(item)
        uses = clip_texts_vm.set_text([was], item.id, words)
        value = rows_vm.text_value(item.value, was, uses[0], vm.total_seconds(clip))
        smaller = clip_texts_vm.size_went_down([was], uses, item.id)
        return vm.type_text(clip, item.id, str(uses[0]["text"]), value), smaller

    def _go_on_at(self, block_id: str) -> list[rx.event.EventSpec]:
        """The focus to a block, with the line and the tracks on it: a shorter video would
        leave them past its end, over nothing."""
        events = [self._focus_block(block_id)]
        clip = self._made()
        if clip is None:
            return events
        spans = {**vm.block_spans(clip)}
        for item in rows_vm.overlays(clip, self._total()):
            spans[item["id"]] = (item["start"], item["end"])
        start, end = spans.get(block_id, (self._playhead, self._playhead + 1))
        if not start <= self._playhead < end:
            self._playhead = start
            events.append(rx.call_script(clip_editor_vm.jump_script(start)))
        return events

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
        bar ½ s; a text or an effect, or one of its ends, ½ s."""
        if self._busy():
            return None
        if key == "Escape":
            if edge == "join":
                self.join_open = ""
                self._draw_joins()
            elif self.selected:
                was = self.selected
                self._choose("")
                if was == clip_logo_vm.BLOCK:
                    return self._focus_block("")
            return None
        item = self._item(block_id)
        if key not in ("ArrowLeft", "ArrowRight"):
            return None
        step = -1 if key == "ArrowLeft" else 1
        if not item:
            self._shift(block_id, edge, step * timeline_vm.STEP_S)
            return None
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
        if self._busy() or number is None:
            return
        if not item:
            layer = self._layer(block_id)
            edge = what if what in ("start", "end") else ""
            # «time@2»: dropped on another row of «Efectos», where it only goes if it must
            if layer and (edge or what.partition("@")[0] == "time"):
                if edge == "end" and number >= self._total() - 0.02:
                    number += timeline_vm.STEP_S  # the video's own end, off the ½ s grid
                self._shift(block_id, edge, timeline_vm.snap(number) - layer[edge or "start"])
            return
        if what == "move":
            self._move(block_id, int(round(number)))
        elif item["kind"] == "ai":
            self._ai_bar(block_id, what, number)
        elif item["kind"] == "photo" and what == "end":
            self._trim_photo(block_id, clip_photos_vm.from_drag(number))
        elif item["kind"] == "video" and what in ("start", "end"):
            self._trim_video(block_id, what, number)

    # -- texts and effects -----------------------------------------------------------------

    def _layer(self, item_id: str) -> dict[str, Any]:
        """The text or effect as the timeline draws it ({} = none)."""
        clip = self._made()
        found = [] if clip is None else rows_vm.overlays(clip, self._total())
        return next((layer for layer in found if layer["id"] == item_id), {})

    def _shift(self, item_id: str, edge: str, delta: float) -> None:
        """A text or an effect `delta` s later, whole or only one of its ends."""
        layer, items = self._layer(item_id), self._items()
        if not layer or abs(delta) < 0.005:
            return
        if layer["kind"] == "effect":
            self._time_effect(item_id, edge, delta, layer)
        elif edge:
            self._change_text(
                item_id,
                lambda uses, uid: clip_texts_vm.nudge_text(uses, items, uid, edge, delta),
                clip_texts_vm.TEXT_TIME_LINE,
            )
        else:
            self._change_text(
                item_id,
                lambda uses, uid: clip_texts_vm.shift_text(uses, items, uid, delta),
                clip_texts_vm.TEXT_TIME_LINE,
            )

    def _change_text(self, text_id: str, change: Any, line: str) -> bool:
        """`change(uses, uid)` of «Crear» (`clip_texts_vm`) on one text. Whether it did."""
        clip = self._made()
        item = next((t for t in clip.texts if t.id == text_id), None) if clip else None
        if self._busy() or clip is None or item is None:
            return False
        was = rows_vm.text_use(item)
        now = change([was], text_id)[0]
        value = rows_vm.text_value(item.value, was, now, vm.total_seconds(clip))
        if value == item.value:
            return False
        self._typed_from = None  # chosen while typing: one line for both
        return self._take(vm.change_text(clip, text_id, value), line)

    def _motion_demo(self, text_id: str, which: str, *, force: bool = False) -> Any:
        """The preview shows how the text comes in or goes, once."""
        layer = self._layer(text_id)
        if not layer:
            return None
        begin, end = clip_texts_vm.motion_demo(layer, which, self._total())
        return rx.call_script(clip_texts_vm.show_motion_script(begin, end, force=force))

    @rx.event
    def hear_time(self, seconds: float, _reason: str = "") -> None:
        """Where the preview rests (a pause or a seek)."""
        self._playhead = max(_number(seconds) or 0.0, 0.0)

    @rx.event
    def add(self, what: str) -> list[rx.event.EventSpec]:
        """«Agregar»: a text, still with nothing written, where the preview rests; or the
        effects to choose from."""
        clip, items = self._made(), self._items()
        if self._busy() or clip is None:
            return []
        if what == clip_editor_vm.FLOW_LOGO:
            return self._add_logo()
        if what == clip_editor_vm.FLOW_EFFECT and not self.effects_full:
            self._choose("")
            self.effect_parts, self.effect_error = rows_vm.effect_part_ids(clip), ""
            self.effects_open = True
        if what != clip_editor_vm.FLOW_TEXT:
            return []
        self._choose("")
        # a text left with nothing written takes nobody's place
        clip = vm.drop_blank(self._made() or clip)
        uses, uid, why = clip_texts_vm.text_from_playhead(
            [rows_vm.text_use(t) for t in clip.texts], items, playhead=self._playhead
        )
        if why:
            return []
        new = next(use for use in uses if use["uid"] == uid)
        edit = vm.add_text(clip, rows_vm.new_text(new, vm.total_seconds(clip)), blank=True)
        if not self._take(edit):
            return []
        text_id = edit.clip.texts[-1].id
        self._choose(text_id)
        self._fresh_text = text_id
        self._draw_text()
        start = float(new["start"])  # type: ignore[arg-type]
        events = []
        if abs(start - timeline_vm.snap(self._playhead)) > 0.005:
            self._playhead = start
            events.append(rx.call_script(clip_editor_vm.jump_script(start)))
        # the field first: its focus would stop the panel's scroll half way
        focus = rx.call_script(clip_texts_vm.focus_field_script())
        return [*events, focus, self._reveal(text_id, after_ms=150)]

    @staticmethod
    def _reveal(block_id: str, *, after_ms: int = 0) -> rx.event.EventSpec:
        script = f"window.__qTimeline?.reveal({json.dumps(block_id)})"
        return rx.call_script(f"setTimeout(() => {script}, {after_ms})" if after_ms else script)

    @rx.var
    def texts_full(self) -> bool:
        return self.texts_written >= clip_texts_vm.TEXTS_MAX

    @rx.var
    def effects_full(self) -> bool:
        return sum(len(lane) for lane in self.effect_lanes) >= clip_editor_vm.EFFECTS_MAX

    @rx.var
    def add_note(self) -> str:
        """Why something of «Agregar» is off."""
        full = [
            clip_texts_vm.TEXTS_FULL if self.texts_full else "",
            clip_editor_vm.EFFECTS_FULL if self.effects_full else "",
        ]
        return " ".join(line for line in full if line)

    @rx.event
    def type_text(self, text_id: str, words: str) -> None:
        """Typing in «Qué dice»: the preview follows; what changed is said on leaving it."""
        clip = self._made()
        item = next((t for t in clip.texts if t.id == text_id), None) if clip else None
        if self._busy() or clip is None or item is None or not isinstance(words, str):
            return
        if self._typed_from is None:
            self._typed_from = item.words
            if not item.blank:
                self._written = (text_id, item.words)
        last = self._written[1] if self._written[0] == text_id else ""
        if words.strip() and words.strip() not in last:  # more than letters taken away
            self._written = (text_id, words)
        edit, smaller = self._with_words(clip, item, words)
        self._take(edit, clip_texts_vm.SIZE_DOWN_LINE if smaller else "")

    @rx.event
    def typed(self, text_id: str, _words: str = "") -> rx.event.EventSpec | None:
        """The field was left; a text just written comes into view on the track."""
        before, self._typed_from = self._typed_from, None
        clip = self._made()
        item = next((t for t in clip.texts if t.id == text_id), None) if clip else None
        if before is None or item is None or item.blank or item.words.strip() == before.strip():
            return None
        put = not before.strip()
        self.notice = clip_editor_vm.TEXT_PUT_LINE if put else clip_editor_vm.TEXT_CHANGED_LINE
        return rx.call_script(clip_editor_vm.reveal_new_script(text_id)) if put else None

    @rx.event
    def set_text_place(self, text_id: str, place: str | list[str]) -> None:
        self._change_text(
            text_id,
            lambda uses, uid: clip_texts_vm.set_place(uses, uid, _picked(place)),
            clip_editor_vm.TEXT_PLACE_LINE,
        )

    @rx.event
    def set_text_fade(self, text_id: str, value: list[float] | float | str) -> None:
        fade = clip_texts_vm.fade_from_slider(value)
        if fade is not None:
            self._change_text(
                text_id,
                lambda uses, uid: clip_texts_vm.set_fade(uses, uid, fade),
                clip_editor_vm.TEXT_FADE_LINE,
            )

    @rx.event
    def set_text_layout(self, text_id: str, layout: str) -> None:
        self._change_text(
            text_id,
            lambda uses, uid: clip_texts_vm.set_layout(uses, uid, layout),
            clip_editor_vm.TEXT_LAYOUT_LINE,
        )

    @rx.event
    def set_text_box_color(self, text_id: str, color: str) -> None:
        self._change_text(
            text_id,
            lambda uses, uid: clip_texts_vm.set_box_color(uses, uid, color, self._palette),
            clip_texts_vm.BOX_COLOR_CHANGED_LINE,
        )

    @rx.event
    def set_text_color(self, text_id: str, color: str) -> None:
        self._change_text(
            text_id,
            lambda uses, uid: clip_texts_vm.set_text_color(uses, uid, color, self._palette),
            clip_texts_vm.TEXT_COLOR_CHANGED_LINE,
        )

    @rx.event
    def set_text_size(self, text_id: str, size: str | list[str]) -> None:
        self._change_text(
            text_id,
            lambda uses, uid: clip_texts_vm.set_size(uses, uid, _picked(size)),
            clip_texts_vm.SIZE_CHANGED_LINE,
        )

    @rx.event
    def set_text_motion_in(self, text_id: str, motion: str) -> rx.event.EventSpec | None:
        done = self._change_text(
            text_id,
            lambda uses, uid: clip_texts_vm.set_motion_in(uses, uid, motion),
            clip_editor_vm.TEXT_MOTION_LINE,
        )
        return self._motion_demo(text_id, "in") if done else None

    @rx.event
    def set_text_motion_out(self, text_id: str, motion: str) -> rx.event.EventSpec | None:
        done = self._change_text(
            text_id,
            lambda uses, uid: clip_texts_vm.set_motion_out(uses, uid, motion),
            clip_editor_vm.TEXT_MOTION_LINE,
        )
        return self._motion_demo(text_id, "out") if done else None

    @rx.event
    def show_text_motion(self, text_id: str) -> rx.event.EventSpec | None:
        return self._motion_demo(text_id, "in", force=True)

    def _time_effect(self, effect_id: str, edge: str, delta: float, was: dict[str, Any]) -> None:
        clip = self._made()
        item = next((e for e in clip.effects if e.id == effect_id), None) if clip else None
        if clip is None or item is None:
            return
        start, end = was["start"], was["end"]
        if edge == "end":
            end = timeline_vm.snap(end + delta)
        else:
            start = timeline_vm.snap(start + delta)
            end = end if edge else start + was["end"] - was["start"]
        start, end, why = rows_vm.effect_time(clip, effect_id, start, end)
        line = clip_editor_vm.effect_time_line(item.value.effect_id)
        trimmed = why == clip_editor_vm.EFFECT_TRIMMED_TAIL
        if abs(start - was["start"]) > 0.005 or abs(end - was["end"]) > 0.005:
            bounds = rows_vm.effect_bounds(start, end, vm.total_seconds(clip))
            value = item.value.model_copy(update=bounds)
            self._take(
                vm.change_effect(clip, effect_id, value), f"{line} {why}" if trimmed else line
            )
        if why and not trimmed:
            self.notice = why
            self.block_problem = why if self.selected == effect_id else ""

    @rx.event
    def set_effects_open(self, value: bool) -> None:
        self.effects_open = bool(value)

    @rx.var
    def effect_part_rows(self) -> list[dict[str, str]]:
        clip = self._made()
        if clip is None or not self.effects_open:
            return []
        return rows_vm.effect_part_rows(clip, self._items(), self.effect_parts)

    @rx.var
    def effect_avatar_note(self) -> str:
        """Why an avatar is not one of the parts ("" = there is none)."""
        clip = self._made()
        has = clip is not None and any(block.kind == "avatar" for block in clip.blocks)
        return rows_vm.NOT_OVER_AVATAR if has and self.effects_open else ""

    @rx.event
    def toggle_effect_part(self, block_id: str) -> None:
        clip = self._made()
        if clip is None or block_id not in (ids := rows_vm.effect_part_ids(clip)):
            return
        marked = set(self.effect_parts) ^ {block_id}
        self.effect_parts = [i for i in ids if i in marked]
        self.effect_error = ""

    @rx.var
    def effect_filters(self) -> list[dict[str, str]]:
        ids = _effects_offered()
        kinds = {effect_id: clip_editor_vm.effect_categories(effect_id) for effect_id in ids}
        found = clip_editor_vm.effect_filters(ids, kinds, self._rubro)
        return [{"value": value, "text": text} for value, text in found]

    @rx.var
    def effect_filter_offered(self) -> bool:
        return len(self.effect_filters) > 2

    @rx.var
    def effect_filter_shown(self) -> str:
        """The filter he chose; else the business's own; «Todos» with nothing to filter."""
        values = [row["value"] for row in self.effect_filters]
        if len(values) <= 2:
            return clip_editor_vm.FILTER_ALL
        return next(
            (v for v in (self.effect_filter, self._rubro) if v in values), clip_editor_vm.FILTER_ALL
        )

    @rx.event
    def set_effect_filter(self, value: str | list[str]) -> None:
        if _picked(value) in [row["value"] for row in self.effect_filters]:
            self.effect_filter = _picked(value)

    @rx.var
    def effect_choices(self) -> list[dict[str, str]]:
        return rows_vm.effect_choices(_effects_offered(), self._rubro, self.effect_filter_shown)

    @rx.var
    def effect_off(self) -> str:
        """Why no effect can be put now ("" = one can)."""
        return "" if self.effect_parts else clip_editor_vm.PARTS_NONE

    @rx.event
    def add_effect(self, effect_id: str) -> list[rx.event.EventSpec]:
        """The effect on the parts marked: one for each group of parts side by side."""
        clip = self._made()
        effect = contract.effect_of(effect_id) if effect_id in _effects_offered() else None
        if self._busy() or clip is None or effect is None or not self.effects_open:
            return []
        groups = clip_editor_vm.part_groups(self._items(), self.effect_parts)
        if not groups:
            return []
        self.effect_error = rows_vm.effect_room(clip, effect_id, len(groups))
        total = vm.total_seconds(clip)
        now, put = clip, []
        for group in groups:
            span = rows_vm.group_seconds(clip, group)
            uses = rows_vm.effect_uses(clip, total)
            if not self.effect_error and clip_editor_vm.same_effect_clash(uses, effect_id, span):
                self.effect_error = clip_editor_vm.effect_same_time_line(effect.label)
            if self.effect_error:
                return []
            bounds = rows_vm.effect_bounds(*span, total)
            value = EffectUse(effect_id=effect_id, version=effect.version, **bounds)
            now = vm.add_effect(now, value).clip
            put.append(now.effects[-1].id)
        line = clip_editor_vm.effect_put_line(effect.label, len(put))
        if not self._take(vm.Edit(now), line):
            return []
        said = self.notice
        self.effects_open = False
        self._choose(put[0])
        self.notice = said
        # its panel comes into view as the drawer closes (`_EFFECTS_CLOSED` in the view)
        return [rx.call_script(clip_editor_vm.reveal_new_script(put[0]))]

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

    @staticmethod
    def _files(clip: vm.MadeClip) -> list[tuple[str, str]]:
        files = [(b.segment.key, "image" if b.kind == "photo" else "video") for b in clip.blocks]
        return [*files, (str(clip.logo["key"]), "image")] if clip.logo else files

    @rx.event(background=True)
    async def renew_paths(self) -> None:
        """New addresses for every file, after a reload that kept his changes: a photo's says
        nothing when it stops working. And whether today still has changes."""
        async with self:
            mark, clip, tenant_id = self._generation, self._made(), await self._tenant()
        if tenant_id is None or clip is None:
            return
        logos = await read_brand_logos(tenant_id, clip.brief.brand_id)  # he may have added one
        files = self._files(clip)
        paths = await asyncio.to_thread(file_paths, tenant_id, files, renew=[k for k, _ in files])
        spent = await asyncio.to_thread(day_spent_text, tenant_id)
        async with self:
            if self._generation == mark:
                self.day_spent = spent
                if logos is not None:
                    self._brand_logos, self.logo_unread = logos, False
                else:
                    self.logo_unread = not self._brand_logos  # not «he has none»
                paths = with_logo_views(paths, self._brand_logos)
                self._paths, self._renewed = {**self._paths, **paths}, []
                self._draw()

    @rx.event(background=True)
    async def renew_logo(self) -> None:
        """The logo's picture did not load: its address may have expired."""
        async with self:
            mark, clip, tenant_id = self._generation, self._made(), await self._tenant()
            key = str(clip.logo.get("key", "")) if clip else ""
            now = time.time()
            if not key or tenant_id is None or now - self._logo_asked.get(key, 0.0) < RENEW_EVERY_S:
                return
            self._logo_asked = {**self._logo_asked, key: now}
        paths = await asyncio.to_thread(file_paths, tenant_id, [(key, "image")], renew=[key])
        async with self:
            if self._generation == mark and paths.get(key):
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
                self._forget_undo()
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
                    self.landed_piece = self.landed = ""
                    self._saved_recipe = recipe
                    if not self._newer_kept(piece, recipe):
                        self._forget_kept(piece)
                    if outcome.seconds_back:  # m-25460119: shown wherever he is
                        said = freed_text(outcome.seconds_back)
                        events = [rx.toast.success(said, **seconds_notice(outcome.seconds_back))]
                    now = self._made()
                    if here and self.changed and now and vm.save_args(now) != recipe:
                        # he went on after this save was given up for lost
                        self.error, self.moved = SAVE_MOVED_TEXT, True
                    elif here:
                        events = [*events, *self._leave()]
                elif same:
                    self._refused(outcome, again)
                    if outcome.code == DAY_SPENT:
                        self.day_spent = outcome.text
                    events = [rx.call_script(focus_script(ERROR_ID))]
                else:
                    if not self._newer_kept(piece, recipe):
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

    def _newer_kept(self, piece: str, recipe: Any) -> bool:
        """Changes kept for `piece` that are not the ones sent: he went on after that save was
        given up for lost, so its late answer neither replaces nor drops them."""
        kept = self._kept.get(piece)
        return kept is not None and vm.save_args(_plain(kept[0])) != recipe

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

    @rx.event
    def say_landed(self, piece_id: str, words: str) -> None:
        self.landed_piece, self.landed = str(piece_id), str(words)

    # -- the detail's button (`BUTTON_ON`) -------------------------------------------------

    @rx.event(background=True)
    async def load_entry(self, piece_id: str) -> None:
        """Whether this piece offers «Editar video»: nothing is read with it off."""
        async with self:
            if self.entry_read != piece_id:  # read again, it stays in its place meanwhile
                self.entry_piece = self.entry_note = self.entry_read = ""
            self._entry_mark = mark = fresh_mark()
            tenant_id = await self._tenant()
            clip_id = tenant_uuid(piece_id)
            self.entry_on = entry_offered()
            if not self.entry_on or tenant_id is None or clip_id is None:
                self.entry_piece, self.entry_read = "", piece_id
                return
        read = None
        try:
            read = await asyncio.to_thread(read_made_clip, tenant_id, clip_id)
        except Exception as exc:  # noqa: BLE001 — an extra of the detail: hidden, never fatal
            logger.warning("made clip's editor not offered (%s)", type(exc).__name__)
        async with self:
            if self._entry_mark != mark:
                return  # another piece is on screen by now
            self.entry_read, self.entry_piece = piece_id, ""
            if read is None or (read.reason and read.reason not in rows_vm.NEVER_EDITABLE):
                return
            self.entry_piece = piece_id
            self.entry_note = rows_vm.closed_text(read.reason) if read.reason else ""
