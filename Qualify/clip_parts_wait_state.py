"""m-25026640 (ED-08b, delivery 1): the state of a Clip waiting for its AI parts, on its
detail (`/drafts/<id>`). The server is `ClipAiPartActions` (not the «Video por partes» one,
so none of `PartProgressState` is reused).

- ONE poll per screen (`_follow`), with a token: it ends when the screen leaves, the piece
  changes, an action starts (it starts again after it), nothing is being made and a part
  waits for the owner, or the Clip left `drafting` — then the detail is read again, so the
  made video shows without a reload. With every part made it keeps reading while the
  server assembles the video. While a paid video is recovered (m-25419940) it reads once a
  minute up to `PREVIEW_POLL_MAX_SECONDS`; any stop drops «sigue en camino».
- Every answer that arrives late is checked against the screen it was asked for
  (`_screen`, `draft_id`): it never writes over another piece.
- Spending happens only on the final button: opening «Cambiar» or «¿Cómo la hacemos?»
  reads, never writes. `busy_part` is the double-tap guard (the server also ignores a part
  that is already being made).
- With `QUALIFY_CLIP_AI_PARTS` off, or for a Clip without AI parts, the read is None and
  the screen is as before.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any, ClassVar, Final
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.creative.fsm import DRAFTING

from . import clip_parts_wait_vm as vm
from .auth_state import AuthState
from .clip_made_edit_state import DETAIL_TITLE_ID, focus_script
from .clip_part_panel_state import PartPanelMixin
from .connections_provider import acting_user_id
from .creative_provider import (
    PREVIEW_POLL_MAX_SECONDS,
    PREVIEW_POLL_SECONDS,
    ClipPartsWait,
    clip_part_action,
    clip_part_fields,
    clip_parts_wait_read,
)
from .creative_state import CreativeState
from .part_progress_state import (
    GENERIC_ERROR_TEXT,
    NO_SESSION_TEXT,
    POLL_BUDGET_SECONDS,
    POLL_MAX_FAILURES,
    POLL_MAX_SECONDS,
    POLL_SECONDS,
    POLL_SLOW_SECONDS,
    READ_FAILED_TEXT,
)
from .part_review_vm import photos_to_send
from .tenant import tenant_uuid

logger = logging.getLogger(__name__)

STATUS_ID: Final = "q-clip-parts-status"
PANEL_TITLE_ID: Final = "q-clip-parts-panel-title"
NAME_ID_PREFIX: Final = "q-clip-part-"
ERROR_ID_PREFIX: Final = "q-clip-part-error-"
CONFIRM_NO_ID: Final = "q-clip-part-keep"


class ClipPartsWaitState(PartPanelMixin, rx.State):
    UPLOAD_ID: ClassVar[str] = "q-clip-parts-upload"
    #: The piece on screen ("" = none).
    draft_id: str = ""
    #: The Clip waits for its parts (or is being assembled from them): the list shows.
    shown: bool = False
    rows: list[vm.PartRow] = []
    status_line: str = ""
    until_line: str = ""
    #: The ONE polite live region: the last change.
    announcement: str = ""
    top_error: str = ""
    removed_text: str = ""
    #: What a spending button says beside it, and whether the month has none left.
    cost_line: str = ""
    no_previews: bool = False
    #: The parts are made and an avatar of the Clip is not.
    avatar_pending: bool = False
    #: A made Clip, one of its parts being made again.
    redoing: bool = False
    #: The part whose action runs, and which one ("" while a panel is being opened).
    busy_part: str = ""
    busy_action: str = ""
    #: The last refusal, by part.
    errors: dict[str, str] = {}
    #: The part asked about before «Quitar parte» ("" = none).
    confirming: str = ""
    #: New each time the screen starts over: an answer from before never lands on it. Never
    #: a counter: a logout's `reset()` would rewind it and hand out an old value again.
    _screen: str = ""
    #: One poll at a time: a new one (or an action, or `leave`) writes a new token.
    _token: str = ""

    @rx.var
    def submit_reason(self) -> str:
        """Why the open panel's final button is off ("" = on)."""
        if self.no_previews:
            return self.cost_line
        if self.uploading:
            return vm.UPLOAD_WAIT
        if self.panel_kind == vm.CHANGE:
            row = next((r for r in self.rows if r.part_id == self.panel_part), None)
            offered = set() if row is None else {b.action for b in row.buttons}
            return vm.change_reason(
                self.description,
                self.selected,
                self._initial,
                choices=[photo["key"] for photo in self.photos],
                all_keys=self._all_keys,
                retry_offered=vm.RETRY in offered,
                remove_offered=vm.REMOVE in offered,
            )
        if self.panel_kind == vm.CHANGE_MODE and not self.chosen_mode:
            return vm.MODE_NEEDS_CHOICE
        return ""

    @rx.var
    def deciding(self) -> bool:
        """A part waits for the owner: the status line and the detail's pill say so."""
        return vm.to_decide(self.rows) > 0

    @rx.var
    def free_remove(self) -> str:
        """Under the deadline, once: taking a part out costs nothing."""
        offers = any(b.action == vm.REMOVE for row in self.rows for b in row.buttons)
        return vm.FREE_REMOVE if offers else ""

    def _reset_screen(self, draft_id: str = "") -> None:
        self._screen = str(uuid4())
        self._token = str(uuid4())
        self.draft_id = draft_id
        self.shown = False
        self.rows = []
        self.status_line = ""
        self.until_line = ""
        self.announcement = ""
        self.top_error = ""
        self.removed_text = ""
        self.cost_line = ""
        self.no_previews = False
        self.avatar_pending = False
        self.redoing = False
        self.busy_part = ""
        self.busy_action = ""
        self.errors = {}
        self.confirming = ""
        self._close_panel()

    async def _tenant(self) -> UUID | None:
        auth = await self.get_state(AuthState)
        return tenant_uuid(auth.session_tenant_id) if auth.session_tenant_id else None

    def _apply(self, read: ClipPartsWait | None) -> float | None:
        """Write what was read; the seconds until the next read, None = no more."""
        if read is None or (not (read.waiting or read.redoing) and not self.shown):
            self.shown = False
            self.rows = []
            return None
        if read.clip_status != DRAFTING:
            return None  # the piece is done: the detail replaces this list
        before = {r.part_id: r.state for r in self.rows}
        rows = vm.rows(read.parts, avatar_failed=read.avatar_failed)
        pending = read.avatar_pending
        self.shown = True
        self.rows = rows
        self.avatar_pending = pending
        self.redoing = read.redoing
        self.status_line = vm.status_line(rows, avatar_pending=pending, redoing=read.redoing)
        self.until_line = vm.until_line(read.until, added=read.added)
        self.cost_line, self.no_previews = vm.cost_line(read.previews)
        said = vm.announcement(before, rows, avatar_pending=pending)
        if said:
            self.announcement = said
        offered = {(r.part_id, b.action) for r in rows for b in r.buttons}
        if self.panel_part and (self.panel_part, self.panel_kind) not in offered:
            self._close_panel()
        if self.confirming and (self.confirming, vm.REMOVE) not in offered:
            self.confirming = ""
        self.errors = {k: v for k, v in self.errors.items() if any(r.part_id == k for r in rows)}
        if vm.waits_for_owner(rows, avatar_pending=pending):
            return POLL_SLOW_SECONDS
        return POLL_SECONDS

    def _drop_recovering(self) -> None:
        """Nothing reads any more: no row goes on saying its video is on its way."""
        if any(row.recovering for row in self.rows):  # assign only what changes
            self.rows = [
                replace(row, recovering=False, detail="") if row.recovering else row
                for row in self.rows
            ]

    async def _still_drafting(self, piece: str) -> bool:
        """The detail still shows this piece as being made (caller holds the lock)."""
        creative = await self.get_state(CreativeState)
        draft = creative.draft
        return draft is not None and draft.draft_id == piece and bool(draft.is_drafting)

    async def _follow(self, screen: str) -> AsyncIterator[Any]:
        """The poll of the screen `screen`, until there is nothing left to watch."""
        async with self:
            # no piece: left, or reset (a `resume` queued before it writes nothing)
            if self._screen != screen or not self.draft_id:
                return
            self._token = token = str(uuid4())
            piece = self.draft_id
            tenant_id = await self._tenant()
        clip_id = tenant_uuid(piece)  # UUID-or-None parse
        if tenant_id is None or clip_id is None:
            return
        started = time.monotonic()
        recovery_since: float | None = None
        failures = 0
        wait = POLL_SECONDS
        while True:
            read: ClipPartsWait | None = None
            try:
                read = await asyncio.to_thread(clip_parts_wait_read, tenant_id, clip_id)
                failed = False
            except Exception as exc:  # noqa: BLE001 — what is shown stays
                logger.warning("waiting clip parts not read (%s)", type(exc).__name__)
                failed = True
            done = False
            async with self:
                if self._token != token or self._screen != screen:
                    return
                if await self._tenant() != tenant_id:
                    return
                if failed:
                    failures += 1
                    if failures >= POLL_MAX_FAILURES:
                        self._drop_recovering()
                        self.top_error = READ_FAILED_TEXT if self.shown else ""
                        return
                else:
                    failures = 0
                    self.top_error = ""
                    next_wait = self._apply(read)
                    if read is not None and read.clip_status != DRAFTING:
                        done = await self._still_drafting(piece)
                abort = self._abort()  # the read closed the panel with a photo on its way
            if abort:
                yield abort
            if done:
                yield CreativeState.load_draft(piece)
            if not failed:
                if next_wait is None:
                    return
                wait = next_wait
            over = slow = False
            async with self:
                recovering = self._token == token and any(row.recovering for row in self.rows)
                if recovering:
                    # m-25419940: it may take days; only the recovery's own limit counts
                    now = time.monotonic()
                    recovery_since = now if recovery_since is None else recovery_since
                    over = now - recovery_since > PREVIEW_POLL_MAX_SECONDS
                    started = now
                    slow = not any(r.state == vm.CREATING and not r.recovering for r in self.rows)
            elapsed = time.monotonic() - started
            if over or elapsed > POLL_MAX_SECONDS:
                async with self:
                    if self._token == token and self.shown:
                        self._drop_recovering()
                        self.top_error = vm.STOPPED_READING_TEXT
                return
            if slow:
                wait = PREVIEW_POLL_SECONDS
            elif elapsed > POLL_BUDGET_SECONDS:
                wait = max(wait, POLL_SLOW_SECONDS)
            await asyncio.sleep(wait)
            async with self:
                if self._token != token:
                    return

    @rx.event(background=True)
    async def load_for(self, draft_id: str) -> AsyncIterator[Any]:
        """The detail mounted for this piece while it is being made."""
        async with self:
            self._reset_screen(draft_id if isinstance(draft_id, str) else "")
            # always: a `reset()` (another business, a logout) forgets an upload on its way
            self._abort_upload = True
            abort = self._abort()
            screen = self._screen
        if abort:
            yield abort
        async for event in self._follow(screen):
            yield event

    @rx.event(background=True)
    async def resume(self) -> AsyncIterator[Any]:
        """Watch again after an action."""
        async with self:
            screen = self._screen
        async for event in self._follow(screen):
            yield event

    @rx.event
    def leave(self) -> rx.event.EventSpec | None:
        self._reset_screen()
        return self._abort()

    @rx.event(background=True)
    async def tap(self, part_id: str, action: str) -> AsyncIterator[Any]:
        """A button of a failed part: only one the part on screen offers."""
        async with self:
            row = next((r for r in self.rows if r.part_id == part_id), None)
            if self.busy_part or row is None or all(b.action != action for b in row.buttons):
                return
            asks = bool(row.remove_confirm)
        if action in (vm.CHANGE, vm.CHANGE_MODE):
            async for event in self._open(part_id, action):
                yield event
            return
        if action == vm.REMOVE and asks:
            async with self:
                self._close_panel()
                abort = self._abort()
                self.confirming = part_id
            if abort:
                yield abort
            yield rx.call_script(focus_script(CONFIRM_NO_ID))
            return
        async for event in self._act(part_id, action):
            yield event

    async def _open(self, part_id: str, kind: str) -> AsyncIterator[Any]:
        """Read what the panel opens with. Nothing is written or charged."""
        async with self:
            self.confirming = ""
            self._close_panel()
            self.errors = {k: v for k, v in self.errors.items() if k != part_id}
            abort = self._abort()
            self.busy_part, self.busy_action = part_id, ""
            screen, piece = self._screen, self.draft_id
            tenant_id = await self._tenant()
        if abort:
            yield abort
        clip_id, part = tenant_uuid(piece), tenant_uuid(part_id)
        fields = None
        if tenant_id is not None and clip_id is not None and part is not None:
            try:
                fields = await asyncio.to_thread(clip_part_fields, tenant_id, clip_id, part)
            except Exception as exc:  # noqa: BLE001 — the boundary of the tap
                logger.warning("waiting clip part not opened (%s)", type(exc).__name__)
        async with self:
            if self._screen != screen or self.draft_id != piece:
                return
            self.busy_part = ""
            if fields is None:
                self.errors = {**self.errors, part_id: vm.OPEN_FAILED_TEXT}
                target = ERROR_ID_PREFIX + part_id
            else:
                self._fill_panel(part_id, kind, fields)
                target = PANEL_TITLE_ID
        yield rx.call_script(focus_script(target))

    @rx.event
    def close_panel(self) -> Any:
        part_id = self.panel_part
        if not part_id or self.busy_part:
            return None
        self._close_panel()
        return self._with_abort(rx.call_script(focus_script(NAME_ID_PREFIX + part_id)))

    @rx.event(background=True)
    async def submit(self) -> AsyncIterator[Any]:
        """The final button of the open panel."""
        async with self:
            if self.busy_part or not self.panel_part or self.submit_reason:
                return
            part_id, kind = self.panel_part, self.panel_kind
        async for event in self._act(part_id, kind):
            yield event

    @rx.event(background=True)
    async def confirm_remove(self) -> AsyncIterator[Any]:
        async with self:
            part_id = self.confirming
        if not part_id:
            return
        async for event in self._act(part_id, vm.REMOVE):
            yield event

    @rx.event
    def cancel_remove(self) -> rx.event.EventSpec | None:
        part_id = self.confirming
        if not part_id or self.busy_part:
            return None
        self.confirming = ""
        return rx.call_script(focus_script(NAME_ID_PREFIX + part_id))

    async def _act(self, part_id: str, action: str) -> AsyncIterator[Any]:
        async with self:
            row = next((r for r in self.rows if r.part_id == part_id), None)
            if self.busy_part or row is None or all(b.action != action for b in row.buttons):
                return
            if action != vm.REMOVE and self.no_previews:
                return  # the button is off and says why
            self.busy_part, self.busy_action = part_id, action
            self._token = str(uuid4())  # a read from before must not land after the action
            self.errors = {k: v for k, v in self.errors.items() if k != part_id}
            self.removed_text = ""
            screen, piece = self._screen, self.draft_id
            changes: dict[str, Any] = {}
            if action == vm.CHANGE:
                changes = {
                    "description": self.description,
                    "photo_keys": photos_to_send(self.selected, self._initial, self._all_keys),
                }
            elif action == vm.CHANGE_MODE:
                changes = {"mode": self.chosen_mode}
            removed_says = row.removed_says
            tenant_id = await self._tenant()
        clip_id, part = tenant_uuid(piece), tenant_uuid(part_id)
        generic = vm.REMOVE_FAILED_TEXT if action == vm.REMOVE else GENERIC_ERROR_TEXT
        text = NO_SESSION_TEXT if tenant_id is None else generic
        read: ClipPartsWait | None = None
        was_read = False
        if tenant_id is not None and clip_id is not None and part is not None:
            try:
                user_id = await asyncio.to_thread(acting_user_id, tenant_id)
                if user_id is not None:
                    text = await asyncio.to_thread(
                        clip_part_action, tenant_id, user_id, clip_id, part, action, **changes
                    )
            except Exception as exc:  # noqa: BLE001 — the boundary of the tap
                logger.warning("ai part action not run (%s)", type(exc).__name__)
            try:
                read = await asyncio.to_thread(clip_parts_wait_read, tenant_id, clip_id)
                was_read = True
            except Exception as exc:  # noqa: BLE001 — the poll reads again
                logger.warning("waiting clip parts not read (%s)", type(exc).__name__)
        done = False
        async with self:
            if self._screen != screen or self.draft_id != piece:
                return
            self.busy_part = self.busy_action = ""
            self.confirming = ""
            if was_read:
                self._apply(read)
                if read is not None and read.clip_status != DRAFTING:
                    done = await self._still_drafting(piece)
            if not text:
                self._close_panel()
                if action == vm.REMOVE:  # after the read, so it is what the region says
                    self.removed_text = self.announcement = removed_says
            # the list stays with this part in it: its refusal is said in line
            moved = was_read and read is not None and read.clip_status != DRAFTING
            kept = self.shown and not moved and any(r.part_id == part_id for r in self.rows)
            if text and kept:  # focused below, which reads it: never announced too
                self.errors = {**self.errors, part_id: text}
            abort = self._abort()
        if abort:
            yield abort
        if text and not kept:
            yield rx.toast.warning(text)
        if text:
            target = ERROR_ID_PREFIX + part_id if kept else DETAIL_TITLE_ID
        elif action == vm.REMOVE:
            target = STATUS_ID
        else:
            target = NAME_ID_PREFIX + part_id
        yield rx.call_script(focus_script(target))
        if done:
            yield CreativeState.load_draft(piece)
        yield ClipPartsWaitState.resume
