"""m-25367033: trimming the AI parts of a made Clip from its detail (`/drafts/<id>`), without
opening the editor. Its own state, so it never touches a Clip the owner has half made in
`/create`.

Free: every part he changed goes in ONE `trim_parts` call, which assembles the video once and
sends it back to «Por aprobar». The rules and words of the trim are `ai_block_vm`'s, the
editor's own.

m-25026640 (ED-08b, delivery 2): the same section offers «Rehacer esta parte» on each part the
server lets be made again. It spends (1 vista previa and 1 of today's changes), one server
action per tap, and never while «Recortar partes» or «Editar texto» is open. Every answer
that arrives late is checked against the piece and screen it was asked for.

m-25142982: «Agregar parte con IA», on any Clip that takes one (with or without AI parts),
is the same panel (`panel_part` = `ADD_PANEL`), so only one is open at a time.

m-25367033: on an APPROVED Clip the same trim is saved as a NEW video (`as_copy`); the
approved one is only read."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
from collections.abc import AsyncIterator, Sequence
from typing import Any, ClassVar, Final
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.creative.clip_ai_part_actions import (
    ADD_NEEDS_DESCRIPTION_TEXT,
    CLIP_MOVED_TEXT,
)
from qualify_api.creative.clip_approved_edit import COPY_FAILED_TEXT, DEFECT_TEXT
from qualify_api.creative.local_cap import local_daily_cap
from qualify_creative.schemas import PART_GENERATION_MIN_SECONDS

from . import ai_block_vm, clip_editor_vm
from . import clip_parts_wait_vm as parts_vm
from .auth_state import AuthState
from .clip_part_panel_state import PartPanelMixin
from .connections_provider import acting_user_id
from .creative_provider import (
    APPROVED_CAP_TEXT,
    TRIM_BUSY,
    TRIM_MOVED,
    TRIM_OTHER,
    TRIMS_UNSAVED_TEXT,
    ApprovedSave,
    ClipAddPart,
    ClipMadeParts,
    ClipPartFields,
    TrimOutcome,
    clip_add_part,
    clip_add_part_read,
    clip_ai_parts_read,
    clip_approved_edit_read,
    clip_made_parts_read,
    clip_part_action,
    clip_part_fields,
    trim_approved_clip,
    trim_clip_ai_parts,
)
from .creative_state import CreativeState
from .fresh_mark import fresh_mark, mark_field
from .part_progress_state import GENERIC_ERROR_TEXT, NO_SESSION_TEXT
from .part_review_vm import DESCRIPTION_REQUIRED, PHOTO_REQUIRED
from .pending_state import PendingState
from .planner_provider import cancellable_date_href
from .tenant import tenant_uuid

logger = logging.getLogger(__name__)

#: The action's name (not final yet: change it here only).
EDIT_LABEL: Final = "Recortar partes"
SAVE_LABEL: Final = "Guardar cambios"
CANCEL_LABEL: Final = "Cancelar"
SAVE_NOTE: Final = "Gratis. Armamos tu video de nuevo y vuelve a Por aprobar."
NO_CHANGES: Final = "Aún no cambiaste nada."
TEXT_EDIT_OPEN: Final = "Guarda o cancela la edición del texto antes."
PART_NAME: Final = "Parte con IA {n}"

#: m-25367033: an approved Clip's trim, saved as a new video (approved words, literal).
COPY_SAVE_LABEL: Final = "Guardar como video nuevo"
COPY_SAVE_NOTE: Final = (
    "Gratis. Usa 1 de tus {cap} cambios de hoy. Creamos un video nuevo en «Por aprobar» y tu "
    "video aprobado no cambia."
)
COPY_MADE_TEXT: Final = "Creamos un video nuevo con tu recorte. Lo estamos armando."
COPY_WAITING_TEXT: Final = (
    "Ya tenías una versión editada de este video en «Por aprobar», así que no guardamos este "
    "recorte. Ábrela para seguir con ella."
)
COPY_OPEN_LABEL: Final = "Abrir"
#: Said with the new video while the approved one still has a date (approved words, literal).
COPY_SCHEDULED_TEXT: Final = (
    "Tu video aprobado sigue programado. Si prefieres el nuevo, abre «Tu semana» y toca "
    "«Cancelar publicación» en el anterior."
)
COPY_SCHEDULED_ID: Final = "q-made-copy-scheduled"
APPROVED_STATUSES: Final = ("approved", "staged", "published")
#: Reasons with which the button is not shown at all ("" = the piece is not approved).
_COPY_HIDDEN: Final = ("", "no_parts", "not_local_clip", "legacy_files", "switched_off")
#: What is said about the copy by the button, and the new video's notice.
COPY_NOTE_ID: Final = "q-made-copy-note"
COPY_NOTICE_ID: Final = "q-made-copy-notice"

EDIT_BUTTON_ID: Final = "q-made-trim-open"
TITLE_ID: Final = "q-made-trim-title"
ERROR_ID: Final = "q-made-trim-error"
#: The detail's own title: it stays on screen while the piece is read again.
DETAIL_TITLE_ID: Final = "q-draft-detail-title"

#: «Rehacer esta parte»: its panel's title, each part's button and its refusal.
REDO_TITLE_ID: Final = "q-made-redo-title"
REDO_ID_PREFIX: Final = "q-made-redo-"
REDO_ERROR_ID_PREFIX: Final = "q-made-redo-error-"

#: m-25142982 «Agregar parte con IA»: the panel's name (its words are `clip_parts_wait_vm`'s).
ADD_PANEL: Final = "add"

ADD_BUTTON_ID: Final = "q-made-add-open"
ADD_TITLE_ID: Final = "q-made-add-title"
ADD_ERROR_ID: Final = "q-made-add-error"
#: Why «Agregar parte» is off, under it in the panel.
ADD_WHY_ID: Final = "q-made-add-why"


def focus_script(element_id: str) -> str:
    """Focus `element_id` as soon as it is rendered (tried each frame, for up to ~2 s)."""
    return (
        "(function () { var tries = 0; (function go() {"
        f" var el = document.getElementById({json.dumps(element_id)});"
        " if (el) { el.focus(); } else if (tries++ < 120) { requestAnimationFrame(go); }"
        " })(); })()"
    )


def _switches_on() -> bool:
    """Both switches, read as the editor reads them."""
    return clip_editor_vm.CLIP_EDITOR_ON and ai_block_vm.switch_on()


def _entries(reads: Sequence[Any]) -> list[dict[str, Any]]:
    """The parts that can be trimmed, in the order they play and numbered as the editor
    numbers its AI blocks (`ai_block_vm.ai_numbers`): every block counts, offered or not.
    A part that is not in the video, or plays in several stretches, is not offered."""
    track = sorted(place for read in reads for place in read.places)
    out: list[dict[str, Any]] = []
    for read in sorted((r for r in reads if len(r.places) == 1), key=lambda r: r.places[0]):
        data = ai_block_vm.trim_data(
            {"made_s": read.made_s, "trim_start": read.trim_start, "trim_end": read.trim_end}
        )
        if read.state != "to_review" or data is None:
            continue
        n = track.index(read.places[0]) + 1
        start, end, made = data
        out.append(
            {
                "id": read.part_id,
                "n": n,
                "made": made,
                "start": start,
                "end": end,
                "served_start": start,
                "served_end": end,
            }
        )
    return out


def _changed(part: dict[str, Any]) -> bool:
    return (
        abs(part["start"] - part["served_start"]) > 1e-6
        or abs(part["end"] - part["served_end"]) > 1e-6
    )


def _keeping_choices(
    fresh: list[dict[str, Any]], old: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The parts read again, with the stretch the owner had chosen for each he changed."""
    chosen = {p["id"]: p for p in old if _changed(p)}
    out: list[dict[str, Any]] = []
    for part in fresh:
        mine = chosen.get(part["id"])
        if mine is None:
            out.append(part)
            continue
        data = ai_block_vm.trim_data(
            {"made_s": part["made"], "trim_start": mine["start"], "trim_end": mine["end"]}
        )
        start, end = (data[0], data[1]) if data else (part["start"], part["end"])
        out.append({**part, "start": start, "end": end})
    return out


@dataclasses.dataclass(frozen=True)
class CopyScreen:
    """What «Recortar partes» of an approved Clip offers: the button (`offered`), then either
    the parts to trim or why not (`text`, with `copy_id` when a copy already waits)."""

    offered: bool = False
    parts: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    text: str = ""
    copy_id: str = ""


def _copy_screen(tenant_id: UUID, clip_id: UUID) -> CopyScreen:
    """Read it (free, through the tenant's session). Blocking."""
    view = clip_approved_edit_read(tenant_id, clip_id)
    if view is None:
        return CopyScreen()
    if not view.can_edit:
        if view.code in _COPY_HIDDEN:
            return CopyScreen()
        words = view.owner_message
        if view.code == "local_daily_cap_reached":
            words = APPROVED_CAP_TEXT.format(cap=local_daily_cap())
        return CopyScreen(True, text=words, copy_id=str(view.open_copy_id or ""))
    usable = {str(p.part_id): p.usable_s for p in view.parts if p.usable_s}
    if not usable:
        return CopyScreen()
    # every part keeps its place in the numbering; only the usable ones have seconds
    reads = [
        dataclasses.replace(read, made_s=usable.get(read.part_id, 0.0))
        for read in clip_ai_parts_read(tenant_id, clip_id, approved=True)
    ]
    parts = _entries(reads)
    return CopyScreen(bool(parts), parts)


def _scheduled_href(tenant_id: UUID, original: str) -> str:
    """`cancellable_date_href`, "" when it cannot be read: the line is an extra. Blocking."""
    try:
        return cancellable_date_href(tenant_id, UUID(original))
    except Exception as exc:  # noqa: BLE001 — hidden, never fatal
        logger.warning("original's dates not read (%s)", type(exc).__name__)
        return ""


class ClipMadeEditState(PartPanelMixin, rx.State):
    """The trim and the remaking of one made Clip's AI parts, from its detail."""

    UPLOAD_ID: ClassVar[str] = "q-made-redo-upload"

    #: The piece on screen ("" = none).
    draft_id: str = ""
    editing: bool = False
    saving: bool = False
    error: str = ""
    #: The part whose panel is open ("" = none): one at a time.
    open_part: str = ""
    parts: list[dict[str, Any]] = []
    #: The parts that can be made again (`ClipMadePart` rows).
    redo_parts: list[dict[str, Any]] = []
    #: What «Crear otra versión» says beside it, and whether the month has none left.
    cost_line: str = ""
    no_previews: bool = False
    #: The part being opened or made again ("" = none), and the last refusal by part.
    redoing_part: str = ""
    redo_errors: dict[str, str] = {}
    #: m-25142982: «Agregar parte con IA» is offered, and why it is off ("" = on).
    add_offered: bool = False
    #: The server's own reason; the 60 s are this screen's (`add_reason`).
    _add_said: str = ""
    add_on_tracks: bool = False
    add_seconds: int = 0
    add_room: int = 0
    add_only_left: str = ""
    #: The video's blocks as he sees them, the version they are of, and the new part's
    #: `position` among them ("" = to be chosen again: the video changed).
    add_track: list[dict[str, str]] = []
    _add_revision: int = 0
    add_place: str = ""
    add_cost_line: str = ""
    add_no_previews: bool = False
    add_error: str = ""
    _add_roles: dict[str, str] = {}
    _add_new_role: str = "product"
    #: One per panel opened: the same tap again never adds a second part.
    _add_key: str = ""
    #: m-25367033: the piece is approved and offers its trim; the trim open saves a copy.
    copy_offered: bool = False
    as_copy: bool = False
    opening: bool = False
    #: What is said by the button, and the copy «Abrir» leads to ("" = none).
    copy_note: str = ""
    copy_id: str = ""
    #: The video just made from a trim: its detail says so.
    made_copy: str = ""
    #: New video -> «Tu semana» on the date its original still has (by video: a late read
    #: of one never lands on another).
    scheduled_hrefs: dict[str, str] = {}
    #: The videos made from a trim in this session: new one -> approved one.
    _made_from: dict[str, str] = {}
    #: The last save without an answer and its key: repeating it gives the same video.
    _attempt: str = ""
    _attempt_key: str = ""
    #: New each time the screen starts over: a save from before never lands on it.
    _generation: int = mark_field()
    #: The pieces with a save or a remaking in flight (kept across the screen's resets).
    _in_flight: list[str] = []

    @rx.var
    def copy_save_note(self) -> str:
        return COPY_SAVE_NOTE.format(cap=local_daily_cap())

    @rx.var
    def has_parts(self) -> bool:
        return bool(self.parts)

    @rx.var
    def changed(self) -> bool:
        return any(_changed(p) for p in self.parts)

    @rx.var
    def rows(self) -> list[dict[str, str]]:
        return [
            {
                "id": str(p["id"]),
                "name": PART_NAME.format(n=p["n"]),
                "use": ai_block_vm.trim_use(p["end"] - p["start"], p["made"]),
                "panel_id": f"q-made-trim-panel-{p['n']}",
            }
            for p in self.parts
        ]

    @rx.var
    def open_panel(self) -> dict[str, str]:
        """The open part's trim panel ({} = none open)."""
        part = self._open()
        if part is None:
            return {}
        return ai_block_vm.trim_panel(
            part["start"],
            part["end"],
            part["made"],
            # the video's 60 s are the server's to check: this screen does not know them
            room=part["made"],
            cap=local_daily_cap(),
            spent=False,
            says="",
        )

    def _open(self) -> dict[str, Any] | None:
        return next((p for p in self.parts if p["id"] == self.open_part), None)

    @rx.var
    def redo_rows(self) -> list[dict[str, str]]:
        return [
            {
                "id": str(p["id"]),
                "name": PART_NAME.format(n=p["n"]),
                "aria": parts_vm.REDO_ARIA.format(n=p["n"]),
                "notice": str(p["notice"]),
                "note": str(p["note"]),
            }
            for p in self.redo_parts
        ]

    def _redo_row(self, part_id: str) -> dict[str, Any] | None:
        return next((p for p in self.redo_parts if p["id"] == part_id), None)

    @rx.var
    def panel_can_redo(self) -> bool:
        row = self._redo_row(self.panel_part)
        return row is not None and "redo" in row["actions"]

    @rx.var
    def panel_can_mode(self) -> bool:
        """«¿Cómo la hacemos?» only with another way to offer — always where nothing else
        remakes the part."""
        row = self._redo_row(self.panel_part)
        if row is None or "change_mode" not in row["actions"]:
            return False
        if "redo" not in row["actions"]:
            return True
        return any(not m["chosen"] and not m["reason"] for m in self.modes)

    @rx.var
    def panel_trim_note(self) -> str:
        row = self._redo_row(self.panel_part)
        return parts_vm.REDO_TRIM_NOTE if row is not None and row["trimmed"] else ""

    @rx.var
    def mode_note(self) -> str:
        """What «¿Cómo la hacemos?» says about the other panel: only one of the two."""
        dropped = (
            self.description != self._initial_description
            or set(self.selected) != set(self._initial)
            or self.uploading  # the photo on its way up is left out too
        )
        return parts_vm.REDO_MODE_DROPS if dropped else parts_vm.REDO_MODE_ONLY

    @rx.var
    def left_out_note(self) -> str:
        """What «Crear otra versión» leaves out of the other panel ("" = nothing). One
        note: the one of the panel on screen."""
        if self.panel_kind == parts_vm.CHANGE:
            return parts_vm.REDO_CHANGE_DROPS if self.chosen_mode else ""
        dropped = self.mode_note == parts_vm.REDO_MODE_DROPS
        return parts_vm.REDO_MODE_DROPS if dropped else ""

    @rx.var
    def submit_reason(self) -> str:
        """Why «Crear otra versión» is off ("" = on)."""
        if not self.panel_part:
            return ""
        if self.no_previews:
            return self.cost_line
        if self.panel_kind == parts_vm.CHANGE_MODE:  # no photo is sent with it
            return "" if self.chosen_mode else parts_vm.MODE_NEEDS_CHOICE
        if self.uploading:
            return parts_vm.UPLOAD_WAIT
        if self.description != self._initial_description and not self.description.strip():
            return DESCRIPTION_REQUIRED
        if self._initial and not self.selected:
            return PHOTO_REQUIRED
        return ""

    @rx.var
    def add_reason(self) -> str:
        """Why «Agregar parte con IA» is off ("" = on)."""
        if self._add_said or not self.add_offered or self.add_room >= ai_block_vm.SECONDS_MIN:
            return self._add_said
        return parts_vm.ADD_FULL_TRIM_TEXT if self.parts else parts_vm.ADD_FULL_TEXT

    @rx.var
    def add_places(self) -> list[dict[str, str]]:
        """«¿Dónde va?»: first, after each block but the last (that is «Al final»), last."""
        after = [
            {"value": str(at), "label": parts_vm.ADD_PLACE_AFTER[b["kind"]].format(n=b["n"])}
            for at, b in enumerate(self.add_track[:-1], start=1)
        ]
        first = {"value": "0", "label": parts_vm.ADD_PLACE_FIRST}
        last = {"value": str(len(self.add_track)), "label": parts_vm.ADD_PLACE_LAST}
        return [first, *after, last]

    @rx.var
    def add_length(self) -> dict[str, str]:
        """«¿Cuánto dura?»: the value, why «− 1 s» / «+ 1 s» is off ("" = on), the «only
        n s left» line while that is the length (then it is the «+»'s reason) and the note
        of a part under the generation's minimum."""
        value = self.add_seconds
        only_left = self.add_only_left if value == self.add_room else ""
        if value >= ai_block_vm.SECONDS_MAX:
            plus = ai_block_vm.PLUS_OFF_MAX
        else:
            plus = ai_block_vm.PLUS_OFF_CLIP if value >= self.add_room else ""
        short = ""
        if value < PART_GENERATION_MIN_SECONDS:
            short = parts_vm.ADD_SHORT_NOTE.format(min=PART_GENERATION_MIN_SECONDS, n=value)
        return {
            "text": ai_block_vm.seconds_text(value),
            "minus_reason": ai_block_vm.MINUS_OFF if value <= ai_block_vm.SECONDS_MIN else "",
            "plus_reason": plus,
            "only_left": only_left,
            "short": short,
        }

    @rx.var
    def add_submit_reason(self) -> str:
        """Why «Agregar parte» is off ("" = on, or the place is to be chosen again: the
        words of the change are on screen, `add_error`)."""
        if self.panel_part != ADD_PANEL:
            return ""
        if self.add_reason:
            return self.add_reason
        if self.add_no_previews:
            return self.add_cost_line
        if self.uploading:
            return parts_vm.UPLOAD_WAIT
        if not self.description.strip():
            return ADD_NEEDS_DESCRIPTION_TEXT
        if self._initial and not self.selected:
            return PHOTO_REQUIRED
        return ""

    def _panel_edited(self) -> None:
        if self.add_place:  # without a place, the words say why the button is off
            self.add_error = ""

    def _apply_add(self, read: ClipAddPart | None) -> None:
        if read is None:
            self.add_offered = False
            if self.panel_part == ADD_PANEL:
                self._close_panel()
            return
        moved = self.panel_part == ADD_PANEL and read.clip_revision != self._add_revision
        self.add_offered = True
        self._add_said = read.reason
        self.add_on_tracks = read.on_tracks
        self.add_room = read.room
        self.add_only_left = read.only_left
        # the list and its version together, never one without the other
        self.add_track = [{"kind": kind, "n": str(n)} for kind, n in read.places]
        self._add_revision = read.clip_revision
        if moved:
            self.add_place = ""
        elif self.panel_part != ADD_PANEL:
            self.add_place = str(len(read.places))
        self.add_seconds = max(min(self.add_seconds, read.room), ai_block_vm.SECONDS_MIN)
        self.add_cost_line, self.add_no_previews = parts_vm.redo_cost_line(
            read.previews, cap=local_daily_cap()
        )
        self._add_roles = dict(read.roles)
        self._add_new_role = read.new_role

    def _apply_made(self, read: ClipMadeParts | None) -> None:
        if read is None:
            self.redo_parts = []
        else:
            self.redo_parts = [
                {
                    "id": p.part_id,
                    "n": p.n,
                    "actions": list(p.actions),
                    "notice": p.notice_text,
                    "note": p.note,
                    "trimmed": p.trimmed,
                }
                for p in read.parts
            ]
            self.cost_line, self.no_previews = parts_vm.redo_cost_line(
                read.previews, cap=local_daily_cap()
            )
        open_redo = self.panel_part not in ("", ADD_PANEL)
        if open_redo and self._redo_row(self.panel_part) is None:
            self._close_panel()

    def _reset_screen(self, draft_id: str = "") -> None:
        self._generation = fresh_mark()
        self.draft_id = draft_id
        self.editing = False
        self.saving = draft_id in self._in_flight
        self.error = ""
        self.open_part = ""
        self.parts = []
        self.redo_parts = []
        self.cost_line = ""
        self.no_previews = False
        self.redoing_part = ""
        self.redo_errors = {}
        self.add_offered = False
        self._add_said = ""
        self.add_error = ""
        self.add_track = []
        self.add_place = ""
        self.copy_offered = False
        self.as_copy = False
        self.opening = False
        self.copy_note = ""
        self.copy_id = ""
        self._close_panel()

    async def _tenant(self) -> UUID | None:
        auth = await self.get_state(AuthState)
        return tenant_uuid(auth.session_tenant_id) if auth.session_tenant_id else None

    @rx.event(background=True)
    async def load_for(self, draft_id: str) -> rx.event.EventSpec | None:
        """The detail mounted for this piece: read what of it can be trimmed and what can be
        made again (free, through the tenant's session). Each needs its switches on."""
        piece = draft_id if isinstance(draft_id, str) else ""
        async with self:
            self._reset_screen(piece)
            # always: a `reset()` (another business, a logout) forgets an upload on its way
            self._abort_upload = True
            abort = self._abort()
            screen = self._generation
            tenant_id = await self._tenant()
            # this section mounts only once a video is made: the notice of a new one is over
            self.made_copy = ""
            draft = getattr(await self.get_state(CreativeState), "draft", None)
            approved = (
                draft is not None
                and draft.draft_id == piece
                and draft.kind == "clip"
                and draft.status in APPROVED_STATUSES
            )
        clip_id = tenant_uuid(piece)  # UUID-or-None parse
        if tenant_id is None or clip_id is None:
            return abort
        reads: Sequence[Any] = ()
        if _switches_on() and not approved:
            try:
                reads = await asyncio.to_thread(clip_ai_parts_read, tenant_id, clip_id)
            except Exception as exc:  # noqa: BLE001 — an extra on the screen: hidden, never fatal
                logger.warning("ai parts of a made clip not read (%s)", type(exc).__name__)
        made: ClipMadeParts | None = None
        if not approved:
            try:
                made = await asyncio.to_thread(clip_made_parts_read, tenant_id, clip_id)
            except Exception as exc:  # noqa: BLE001 — the same: hidden, never fatal
                logger.warning("parts to remake not read (%s)", type(exc).__name__)
        add: ClipAddPart | None = None
        if ai_block_vm.switch_on() and not approved:
            try:
                add = await asyncio.to_thread(clip_add_part_read, tenant_id, clip_id)
            except Exception as exc:  # noqa: BLE001 — the same: hidden, never fatal
                logger.warning("add part not read (%s)", type(exc).__name__)
        offered = False
        if approved and _switches_on():
            try:
                offered = (await asyncio.to_thread(_copy_screen, tenant_id, clip_id)).offered
            except Exception as exc:  # noqa: BLE001 — the same: hidden, never fatal
                logger.warning("approved clip's edit not read (%s)", type(exc).__name__)
        async with self:
            if self.draft_id == piece and self._generation == screen:
                self.copy_offered = offered
                self.parts = _entries(reads)
                self._apply_made(made)
                self._apply_add(add)
        return abort

    @rx.event
    def leave(self) -> rx.event.EventSpec | None:
        self._reset_screen()
        return self._abort()

    @rx.event
    def open_edit(self) -> rx.event.EventSpec | None:
        busy = self.panel_part or self.redoing_part
        if busy or not self.parts or not _switches_on():
            return None
        self.editing = True
        self.error = ""
        self.open_part = str(self.parts[0]["id"])
        return rx.call_script(focus_script(TITLE_ID))

    @rx.event
    def cancel(self) -> rx.event.EventSpec | None:
        """Nothing is saved: every part back to what the server has."""
        if self.saving:
            return None
        self.parts = [{**p, "start": p["served_start"], "end": p["served_end"]} for p in self.parts]
        self.editing = False
        self.as_copy = False
        self.error = ""
        self.open_part = ""
        return rx.call_script(focus_script(EDIT_BUTTON_ID))

    @rx.event
    def toggle(self, part_id: str) -> None:
        self.open_part = "" if self.open_part == part_id else part_id

    @rx.event
    def nudge(self, action: str) -> None:
        """A button of the open part's panel (nothing is asked of the server)."""
        part = self._open()
        if part is None or self.saving or not self.editing:
            return
        start, end = ai_block_vm.trim_nudge(
            part["start"], part["end"], part["made"], part["made"], action
        )
        if (start, end) == (part["start"], part["end"]):
            return
        self.parts = [
            {**p, "start": start, "end": end} if p["id"] == part["id"] else p for p in self.parts
        ]
        self.error = ""  # he trims again: the old refusal is old news

    # -- an approved Clip: the trim saved as a new video (m-25367033) --------------------------

    @rx.event(background=True)
    async def open_copy_edit(self) -> AsyncIterator[Any]:
        """«Recortar partes» of an approved Clip: read it again, then the parts or why not."""
        async with self:
            busy = self.saving or self.opening or self.editing or self.draft_id in self._in_flight
            if busy or not self.copy_offered or not _switches_on():
                return
            self._attempt = ""  # a trim opened again is a new attempt, whatever was lost
            self.opening = True
            self.copy_note = ""
            self.copy_id = ""
            screen, piece = self._generation, self.draft_id
            tenant_id = await self._tenant()
        clip_id = tenant_uuid(piece)
        read = None
        if tenant_id is not None and clip_id is not None:
            try:
                read = await asyncio.to_thread(_copy_screen, tenant_id, clip_id)
            except Exception as exc:  # noqa: BLE001 — the boundary of the tap
                logger.warning("approved clip's edit not opened (%s)", type(exc).__name__)
        async with self:
            if self._generation != screen or self.draft_id != piece:
                return
            self.opening = False
            if read is None:
                self.copy_note = DEFECT_TEXT
                target = COPY_NOTE_ID
            elif not read.offered:  # the piece changed meanwhile
                self.copy_offered = False
                target = DETAIL_TITLE_ID
            elif read.parts:
                self.parts = read.parts
                self.as_copy = True
                self.editing = True
                self.error = ""
                self.open_part = str(read.parts[0]["id"])
                target = TITLE_ID
            else:
                self.copy_note = read.text
                self.copy_id = read.copy_id
                target = COPY_NOTE_ID
        yield rx.call_script(focus_script(target))
        if target == DETAIL_TITLE_ID:
            yield CreativeState.load_draft(piece)

    def _keep_scheduled(self, draft_id: str, href: str) -> None:
        kept = {key: value for key, value in self.scheduled_hrefs.items() if key != draft_id}
        self.scheduled_hrefs = {**kept, draft_id: href} if href else kept

    @rx.event(background=True)
    async def check_original(self, draft_id: str) -> None:
        """A video's detail loaded: if it was made from a trim in this session, read again
        whether the approved one still has a date."""
        async with self:
            original = self._made_from.get(draft_id) if isinstance(draft_id, str) else None
            if original is None:
                return
            tenant_id = await self._tenant()
        if tenant_id is None:
            return
        href = await asyncio.to_thread(_scheduled_href, tenant_id, original)
        async with self:
            if await self._tenant() == tenant_id:
                self._keep_scheduled(draft_id, href)

    @rx.event
    def open_made_copy(self) -> rx.event.EventSpec | None:
        """«Abrir»: the edited version already waiting for approval."""
        return rx.redirect(f"/drafts/{self.copy_id}") if self.copy_id else None

    @rx.event(background=True)
    async def save_copy(self) -> AsyncIterator[Any]:
        """«Guardar como video nuevo»: every changed part with ONE call. The approved video
        never changes. An answer for a screen no longer shown is ignored."""
        async with self:
            busy = self.saving or self.draft_id in self._in_flight
            if busy or not self.editing or not self.as_copy or not _switches_on():
                return
            creative = await self.get_state(CreativeState)
            if creative.edit_mode:  # opening the copy would lose what he typed
                return
            trims = [
                (UUID(str(p["id"])), float(p["start"]), float(p["end"]))
                for p in self.parts
                if _changed(p)
            ]
            piece = self.draft_id
            clip_id = tenant_uuid(piece)
            tenant_id = await self._tenant()
            if not trims or clip_id is None:
                return
            if tenant_id is None:
                self.error = NO_SESSION_TEXT
            else:
                attempt = f"{piece}:{trims}"
                if attempt != self._attempt:
                    self._attempt, self._attempt_key = attempt, str(uuid4())
                key = UUID(self._attempt_key)
                self.saving = True
                self.error = ""
                self._in_flight = [*self._in_flight, piece]
                generation = self._generation
        if tenant_id is None:
            yield rx.call_script(focus_script(ERROR_ID))
            return
        saved: ApprovedSave | None = None
        here = False
        href = ""
        try:
            try:
                user_id = await asyncio.to_thread(acting_user_id, tenant_id)
                if user_id is None:
                    saved = ApprovedSave("refused", text=NO_SESSION_TEXT)
                else:
                    saved = await asyncio.to_thread(
                        trim_approved_clip, tenant_id, user_id, clip_id, trims, key
                    )
            except Exception as exc:  # noqa: BLE001 — unknown outcome: the key is kept
                logger.warning("approved clip's trim not saved (%s)", type(exc).__name__)
            if saved is not None and saved.outcome == "created":
                # read before the new video opens, so its notice says it all at once
                href = await asyncio.to_thread(_scheduled_href, tenant_id, piece)
            async with self:
                if saved is not None and self._attempt == attempt:
                    self._attempt = ""  # answered: the next tap is a new attempt
                here = (
                    self.draft_id == piece
                    and self._generation == generation
                    and await self._tenant() == tenant_id
                )
                if here:
                    if saved is None:
                        self.error = COPY_FAILED_TEXT
                    elif saved.outcome == "refused":
                        self.error = saved.text
                    else:
                        self.editing = False
                        self.as_copy = False
                        self.open_part = ""
                        self.parts = []
                        if saved.outcome == "created":
                            self.made_copy = saved.draft_id
                            self._made_from = {**self._made_from, saved.draft_id: piece}
                            self._keep_scheduled(saved.draft_id, href)
                        elif saved.outcome == "open_copy":
                            self.copy_note = COPY_WAITING_TEXT
                            self.copy_id = saved.draft_id
        finally:
            async with self:
                self._in_flight = [p for p in self._in_flight if p != piece]
                if self.draft_id == piece:
                    self.saving = False
        if not here:
            if saved is not None and saved.outcome == "created":
                yield PendingState.refresh_now  # as `save`: «Por aprobar» counts it
            return
        if saved is None or saved.outcome == "refused":
            yield rx.call_script(focus_script(ERROR_ID))
        elif saved.outcome == "created":
            yield rx.redirect(f"/drafts/{saved.draft_id}")  # its notice takes the focus
            yield PendingState.refresh_now
        else:
            target = COPY_NOTE_ID if saved.outcome == "open_copy" else EDIT_BUTTON_ID
            yield rx.call_script(focus_script(target))

    # -- «Rehacer esta parte» -----------------------------------------------------------------

    @rx.event(background=True)
    async def open_redo(self, part_id: str) -> AsyncIterator[Any]:
        """Open a part's panel. Reads only: nothing is made or charged."""
        async with self:
            busy = self.saving or self.redoing_part or self.draft_id in self._in_flight
            if busy or self.editing or self._redo_row(part_id) is None:
                return
            if self.panel_part == ADD_PANEL:  # what he wrote for the new part stays
                return
            self._close_panel()
            abort = self._abort()
            self.redo_errors = {}
            self.redoing_part = part_id
            screen, piece = self._generation, self.draft_id
            tenant_id = await self._tenant()
        if abort:
            yield abort
        clip_id, part = tenant_uuid(piece), tenant_uuid(part_id)
        fields, made, was_read = None, None, False
        if tenant_id is not None and clip_id is not None and part is not None:
            try:
                fields = await asyncio.to_thread(clip_part_fields, tenant_id, clip_id, part)
                made = await asyncio.to_thread(clip_made_parts_read, tenant_id, clip_id)
                was_read = True
            except Exception as exc:  # noqa: BLE001 — the boundary of the tap
                logger.warning("made clip part not opened (%s)", type(exc).__name__)
        async with self:
            if self._generation != screen or self.draft_id != piece:
                return
            self.redoing_part = ""
            if was_read:
                self._apply_made(made)  # the cost as it is now
            row = self._redo_row(part_id)
            if row is None:  # the video changed meanwhile: its parts are not offered now
                target = DETAIL_TITLE_ID
            elif fields is None:
                self.redo_errors = {part_id: parts_vm.OPEN_FAILED_TEXT}
                target = REDO_ERROR_ID_PREFIX + part_id
            else:
                kind = parts_vm.CHANGE if "redo" in row["actions"] else parts_vm.CHANGE_MODE
                self._fill_panel(part_id, kind, fields)
                target = REDO_TITLE_ID
        yield rx.call_script(focus_script(target))
        if target == DETAIL_TITLE_ID:
            yield CreativeState.load_draft(piece)

    @rx.event
    def show_kind(self, kind: str) -> None:
        """«Descripción y fotos» or «¿Cómo la hacemos?»: one at a time, so one tap is one
        action."""
        allowed = {parts_vm.CHANGE: self.panel_can_redo, parts_vm.CHANGE_MODE: self.panel_can_mode}
        if self.panel_part and not self.saving and allowed.get(kind):
            self.panel_kind = kind

    @rx.event
    def close_redo(self) -> Any:
        part_id = self.panel_part
        if not part_id or self.saving:
            return None
        self._close_panel()
        return self._with_abort(rx.call_script(focus_script(REDO_ID_PREFIX + part_id)))

    @rx.event(background=True)
    async def redo(self) -> AsyncIterator[Any]:
        """«Crear otra versión»: ONE server action — the description and photos, or the way
        it is made, whichever panel is open."""
        async with self:
            part_id = self.panel_part
            row = self._redo_row(part_id)
            busy = self.saving or self.redoing_part or self.draft_id in self._in_flight
            if busy or self.editing or row is None or self.submit_reason:
                return
            creative = await self.get_state(CreativeState)
            if creative.edit_mode:  # reading the piece again would lose what he typed
                return
            if self.panel_kind == parts_vm.CHANGE_MODE:
                action, changes = "change_mode", {"mode": self.chosen_mode}
            else:
                action, changes = "redo", self._panel_changes()
            if action not in row["actions"]:
                return
            piece = self.draft_id
            clip_id, part = tenant_uuid(piece), tenant_uuid(part_id)
            tenant_id = await self._tenant()
            if clip_id is None or part is None:
                return
            self._drop_upload()  # «¿Cómo la hacemos?» does not wait for a photo
            abort = self._abort()
            self.saving = True
            self.redoing_part = part_id
            self.redo_errors = {}
            self._in_flight = [*self._in_flight, piece]
            generation = self._generation
        if abort:
            yield abort
        text = NO_SESSION_TEXT if tenant_id is None else GENERIC_ERROR_TEXT
        made, was_read = None, False
        try:
            if tenant_id is not None:
                try:
                    user_id = await asyncio.to_thread(acting_user_id, tenant_id)
                    if user_id is not None:
                        text = await asyncio.to_thread(
                            clip_part_action,
                            tenant_id,
                            user_id,
                            clip_id,
                            part,
                            action,
                            **changes,
                        )
                except Exception as exc:  # noqa: BLE001 — the boundary of the tap
                    logger.warning("made clip part not remade (%s)", type(exc).__name__)
                if text:
                    try:
                        made = await asyncio.to_thread(clip_made_parts_read, tenant_id, clip_id)
                        was_read = True
                    except Exception as exc:  # noqa: BLE001 — what is shown stays
                        logger.warning("parts to remake not read (%s)", type(exc).__name__)
            async with self:
                same_piece = self.draft_id == piece
                here = same_piece and self._generation == generation
                if here and not text:
                    self._close_panel()
                    self.redo_parts = []  # the video is being made: nothing to tap
                    self.parts = []
                    self.add_offered = False
                elif here:
                    if was_read:
                        self._apply_made(made)
                    if self._redo_row(part_id) is not None:
                        self.redo_errors = {part_id: text}
                kept = here and self._redo_row(part_id) is not None
                abort = self._abort()  # the panel closed with a photo picked meanwhile
        finally:
            async with self:
                self._in_flight = [p for p in self._in_flight if p != piece]
                if self.draft_id == piece:
                    self.saving = False
                    self.redoing_part = ""
        if abort:
            yield abort
        if not text:
            if here:  # the detail is replaced while it is read: the focus waits on its title
                yield rx.call_script(focus_script(DETAIL_TITLE_ID))
            if same_piece:
                yield CreativeState.load_draft(piece)  # the parts' list, and the poll starts
            yield PendingState.refresh_now
        elif not here:
            return
        elif kept:
            yield rx.call_script(focus_script(REDO_ERROR_ID_PREFIX + part_id))
        else:
            yield rx.toast.warning(text)
            yield rx.call_script(focus_script(DETAIL_TITLE_ID))
            yield CreativeState.load_draft(piece)

    # -- «Agregar parte con IA» (m-25142982) ----------------------------------------------------

    @rx.event(background=True)
    async def open_add(self) -> AsyncIterator[Any]:
        """Open the panel. Reads only: nothing is made or charged."""
        async with self:
            busy = self.saving or self.redoing_part or self.draft_id in self._in_flight
            if busy or self.editing or not self.add_offered or self.add_reason:
                return
            self._close_panel()
            abort = self._abort()
            self.redo_errors = {}
            self.redoing_part = ADD_PANEL
            screen, piece = self._generation, self.draft_id
            tenant_id = await self._tenant()
        if abort:
            yield abort
        clip_id = tenant_uuid(piece)
        read, was_read = None, False
        if tenant_id is not None and clip_id is not None:
            try:
                read = await asyncio.to_thread(clip_add_part_read, tenant_id, clip_id)
                was_read = True
            except Exception as exc:  # noqa: BLE001 — the boundary of the tap
                logger.warning("add part not opened (%s)", type(exc).__name__)
        async with self:
            if self._generation != screen or self.draft_id != piece:
                return
            self.redoing_part = ""
            if was_read:
                self._apply_add(read)
            if read is None:
                target = ADD_BUTTON_ID if not was_read else DETAIL_TITLE_ID
            elif self.add_reason:  # off meanwhile: said under the button
                target = ADD_BUTTON_ID
            else:
                fields = ClipPartFields(
                    description="",
                    photos=read.photos,
                    chosen=read.chosen,
                    all_keys=read.all_keys,
                    modes=(),
                )
                self._fill_panel(ADD_PANEL, ADD_PANEL, fields)
                self.add_seconds = min(ai_block_vm.SECONDS_DEFAULT, read.room)
                self.add_place = str(len(read.places))
                self.add_error = ""
                self._add_key = str(uuid4())
                target = ADD_TITLE_ID
        if not was_read:
            yield rx.toast.warning(parts_vm.ADD_FAILED_TEXT)
        yield rx.call_script(focus_script(target))
        if target == DETAIL_TITLE_ID:
            yield CreativeState.load_draft(piece)

    @rx.event
    def add_nudge(self, step: int) -> None:
        """«− 1 s» / «+ 1 s»."""
        if self.panel_part != ADD_PANEL or self.saving:
            return
        longest = min(self.add_room, ai_block_vm.SECONDS_MAX)
        value = max(ai_block_vm.SECONDS_MIN, min(self.add_seconds + step, longest))
        if value != self.add_seconds:
            self.add_seconds = value
            self._panel_edited()

    @rx.event
    def set_add_place(self, value: str) -> None:
        if not self.saving and value in {p["value"] for p in self.add_places}:
            self.add_place = value
            self.add_error = ""

    @rx.event
    def close_add(self) -> Any:
        if self.panel_part != ADD_PANEL or self.saving:
            return None
        self._close_panel()
        self.add_error = ""
        return self._with_abort(rx.call_script(focus_script(ADD_BUTTON_ID)))

    @rx.event(background=True)
    async def add(self) -> AsyncIterator[Any]:
        """«Agregar parte»: ONE server action. Refused: the reason in the panel, and what he
        wrote and chose stays."""
        async with self:
            busy = self.saving or self.redoing_part or self.draft_id in self._in_flight
            if busy or self.editing or self.panel_part != ADD_PANEL or self.add_submit_reason:
                return
            if not self.add_place:  # the video changed: he chooses the place again
                return
            creative = await self.get_state(CreativeState)
            if creative.edit_mode:  # reading the piece again would lose what he typed
                return
            piece = self.draft_id
            clip_id = tenant_uuid(piece)
            tenant_id = await self._tenant()
            if clip_id is None:
                return
            photos = (
                None
                if self.add_on_tracks
                else self._panel_changes()["photo_keys"]  # None: the video's own
            )
            asked = {
                "description": self.description,
                "seconds": self.add_seconds,
                "position": int(self.add_place),
                "photo_keys": photos,
                # a photo keeps the role it has; a new one is what the server makes of it
                "photo_roles": tuple(
                    self._add_roles.get(key, self._add_new_role) for key in photos or ()
                ),
                "request_key": UUID(self._add_key),
                "expected_revision": self._add_revision,
                "can_trim": bool(self.parts),
            }
            self.saving = True
            self.redoing_part = ADD_PANEL
            self.add_error = ""
            self._in_flight = [*self._in_flight, piece]
            generation = self._generation
        text = NO_SESSION_TEXT if tenant_id is None else parts_vm.ADD_FAILED_TEXT
        read, was_read = None, False
        try:
            if tenant_id is not None:
                try:
                    user_id = await asyncio.to_thread(acting_user_id, tenant_id)
                    if user_id is not None:
                        text = await asyncio.to_thread(
                            clip_add_part, tenant_id, user_id, clip_id, **asked
                        )
                except Exception as exc:  # noqa: BLE001 — the boundary of the tap
                    logger.warning("ai part not added (%s)", type(exc).__name__)
                if text:
                    try:
                        read = await asyncio.to_thread(clip_add_part_read, tenant_id, clip_id)
                        was_read = True
                    except Exception as exc:  # noqa: BLE001 — what is shown stays
                        logger.warning("add part not read again (%s)", type(exc).__name__)
            async with self:
                same_piece = self.draft_id == piece
                here = same_piece and self._generation == generation
                if here and not text:
                    self._close_panel()
                    self.add_offered = False  # the video is being made: nothing to tap
                    self.redo_parts = []
                    self.parts = []
                elif here:
                    if was_read:
                        self._apply_add(read)
                    if self.panel_part == ADD_PANEL:
                        # a reason read again is said once, under the button
                        if self.add_reason:
                            self.add_error = ""
                        else:
                            if was_read and text == CLIP_MOVED_TEXT:
                                self.add_place = ""  # he chooses it on the list read now
                            moved = not self.add_place
                            self.add_error = parts_vm.ADD_MOVED_TEXT if moved else text
                kept = here and self.panel_part == ADD_PANEL
                said = self.add_error
                abort = self._abort()  # the panel closed with a photo picked meanwhile
        finally:
            async with self:
                self._in_flight = [p for p in self._in_flight if p != piece]
                if self.draft_id == piece:
                    self.saving = False
                    self.redoing_part = ""
        if abort:
            yield abort
        if not text:
            if here:  # the detail is replaced while it is read: the focus waits on its title
                yield rx.call_script(focus_script(DETAIL_TITLE_ID))
            if same_piece:
                yield CreativeState.load_draft(piece)  # the parts' list, and the poll starts
            yield PendingState.refresh_now
        elif not here:
            return
        elif kept:
            yield rx.call_script(focus_script(ADD_ERROR_ID if said else ADD_WHY_ID))
        else:
            yield rx.toast.warning(text)
            yield rx.call_script(focus_script(DETAIL_TITLE_ID))
            yield CreativeState.load_draft(piece)

    @rx.event(background=True)
    async def save(self) -> AsyncIterator[Any]:
        """Keep every changed part with ONE call. Refused: the reason by the button and the
        choices stay. The Clip moved meanwhile: its parts and the detail are read again."""
        async with self:
            busy = self.saving or self.draft_id in self._in_flight
            if busy or not self.editing or not _switches_on():
                return
            creative = await self.get_state(CreativeState)
            if creative.edit_mode:  # reading the piece again would lose what he typed
                return
            trims = [
                (UUID(str(p["id"])), float(p["start"]), float(p["end"]))
                for p in self.parts
                if _changed(p)
            ]
            piece = self.draft_id
            clip_id = tenant_uuid(piece)
            tenant_id = await self._tenant()
            if not trims or clip_id is None:
                return
            lost = tenant_id is None
            if lost:
                self.error = NO_SESSION_TEXT
            if not lost:
                self.saving = True
                self.error = ""
                self._in_flight = [*self._in_flight, piece]
            generation = self._generation
        if lost:
            yield rx.call_script(focus_script(ERROR_ID))
            return
        try:
            try:
                user_id = await asyncio.to_thread(acting_user_id, tenant_id)
                outcome = (
                    TrimOutcome(TRIMS_UNSAVED_TEXT, TRIM_OTHER)
                    if user_id is None
                    else await asyncio.to_thread(
                        trim_clip_ai_parts, tenant_id, user_id, clip_id, trims
                    )
                )
            except Exception as exc:  # noqa: BLE001 — the boundary of the event
                logger.warning("ai part trims not saved (%s)", type(exc).__name__)
                outcome = TrimOutcome(TRIMS_UNSAVED_TEXT, TRIM_OTHER)
            reads: Sequence[Any] | None = None
            if outcome.code == TRIM_MOVED:
                try:
                    reads = await asyncio.to_thread(clip_ai_parts_read, tenant_id, clip_id)
                except Exception as exc:  # noqa: BLE001 — the boundary of the event
                    logger.warning("ai parts not read again (%s)", type(exc).__name__)
            gone = False
            async with self:
                same_piece = self.draft_id == piece
                # not when another piece is on screen, or this one was opened again
                here = same_piece and self._generation == generation
                if here:
                    if not outcome.text:
                        self.parts = [
                            {**p, "served_start": p["start"], "served_end": p["end"]}
                            for p in self.parts
                        ]
                        self.editing = False
                        self.open_part = ""
                        self.add_offered = False
                    else:
                        self.error = outcome.text
                        if outcome.code == TRIM_BUSY:  # nothing to trim as it is now
                            self.editing = False
                            self.open_part = ""
                    if reads is not None:
                        self.parts = _keeping_choices(_entries(reads), self.parts)
                        gone = not self.parts
                        if gone:
                            self.editing = False
                            self.open_part = ""
                        elif self._open() is None:
                            self.open_part = str(self.parts[0]["id"])
        finally:
            async with self:
                self._in_flight = [p for p in self._in_flight if p != piece]
                if self.draft_id == piece:
                    self.saving = False
        if not outcome.text:
            if here:  # the detail is replaced while it is read: the focus waits on its title
                yield rx.call_script(focus_script(DETAIL_TITLE_ID))
            if same_piece:
                yield CreativeState.load_draft(piece)  # «armando», and the poll starts
            yield PendingState.refresh_now
        elif not here:
            return
        elif outcome.code == TRIM_BUSY or (outcome.code == TRIM_MOVED and gone):
            yield rx.toast.warning(outcome.text)
            yield rx.call_script(focus_script(DETAIL_TITLE_ID))
            yield CreativeState.load_draft(piece)
        else:
            if outcome.code == TRIM_MOVED:
                yield CreativeState.view_version("")
            yield rx.call_script(focus_script(ERROR_ID))
