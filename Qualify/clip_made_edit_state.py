"""m-25367033: trimming the AI parts of a made Clip from its detail (`/drafts/<id>`), without
opening the editor. Its own state, so it never touches a Clip the owner has half made in
`/create`.

Free: every part he changed goes in ONE `trim_parts` call, which assembles the video once and
sends it back to «Por aprobar». The rules and words of the trim are `ai_block_vm`'s, the
editor's own."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Sequence
from typing import Any, Final
from uuid import UUID

import reflex as rx
from qualify_api.creative.local_cap import local_daily_cap

from . import ai_block_vm, clip_editor_vm
from .auth_state import AuthState
from .connections_provider import acting_user_id
from .creative_provider import (
    TRIM_BUSY,
    TRIM_MOVED,
    TRIM_OTHER,
    TRIMS_UNSAVED_TEXT,
    TrimOutcome,
    clip_ai_parts_read,
    trim_clip_ai_parts,
)
from .creative_state import CreativeState
from .fresh_mark import fresh_mark, mark_field
from .pending_state import PendingState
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

EDIT_BUTTON_ID: Final = "q-made-trim-open"
TITLE_ID: Final = "q-made-trim-title"
ERROR_ID: Final = "q-made-trim-error"
#: The detail's own title: it stays on screen while the piece is read again.
DETAIL_TITLE_ID: Final = "q-draft-detail-title"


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


class ClipMadeEditState(rx.State):
    """The trim of one made Clip's AI parts, from its detail."""

    #: The piece on screen ("" = none).
    draft_id: str = ""
    editing: bool = False
    saving: bool = False
    error: str = ""
    #: The part whose panel is open ("" = none): one at a time.
    open_part: str = ""
    parts: list[dict[str, Any]] = []
    #: Grows each time the screen starts over: a save from before never lands on it.
    _generation: int = mark_field()
    #: The pieces with a save in flight (kept across the screen's resets).
    _in_flight: list[str] = []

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

    def _reset_screen(self, draft_id: str = "") -> None:
        self._generation = fresh_mark()
        self.draft_id = draft_id
        self.editing = False
        self.saving = draft_id in self._in_flight
        self.error = ""
        self.open_part = ""
        self.parts = []

    async def _tenant(self) -> UUID | None:
        auth = await self.get_state(AuthState)
        return tenant_uuid(auth.session_tenant_id) if auth.session_tenant_id else None

    @rx.event(background=True)
    async def load_for(self, draft_id: str) -> None:
        """The detail mounted for this piece: read what of it can be trimmed (free, through
        the tenant's session). Nothing with a switch off."""
        piece = draft_id if isinstance(draft_id, str) else ""
        async with self:
            self._reset_screen(piece)
            tenant_id = await self._tenant()
        clip_id = tenant_uuid(piece)  # UUID-or-None parse
        if tenant_id is None or clip_id is None or not _switches_on():
            return
        try:
            reads = await asyncio.to_thread(clip_ai_parts_read, tenant_id, clip_id)
        except Exception as exc:  # noqa: BLE001 — an extra on the screen: hidden, never fatal
            logger.warning("ai parts of a made clip not read (%s)", type(exc).__name__)
            return
        async with self:
            if self.draft_id == piece:
                self.parts = _entries(reads)

    @rx.event
    def leave(self) -> None:
        self._reset_screen()

    @rx.event
    def open_edit(self) -> rx.event.EventSpec | None:
        if not self.parts or not _switches_on():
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
            if not trims or clip_id is None or tenant_id is None:
                return
            self.saving = True
            self.error = ""
            self._in_flight = [*self._in_flight, piece]
            generation = self._generation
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
                yield CreativeState.load_draft  # «armando», and the poll starts
            yield PendingState.refresh_now
        elif not here:
            return
        elif outcome.code == TRIM_BUSY or (outcome.code == TRIM_MOVED and gone):
            yield rx.toast.warning(outcome.text)
            yield rx.call_script(focus_script(DETAIL_TITLE_ID))
            yield CreativeState.load_draft
        else:
            if outcome.code == TRIM_MOVED:
                yield CreativeState.view_version("")
            yield rx.call_script(focus_script(ERROR_ID))
