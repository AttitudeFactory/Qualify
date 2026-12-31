"""Human commands for the final-review panel, including pieces without dates."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from uuid import UUID

import reflex as rx
from qualify_api.creative.failed_final_discard import (
    FailedFinalNotDiscardable,
    discard_failed_final,
)
from qualify_api.creative.final_review import FinalIdentity
from qualify_api.creative.fsm import InvalidTransition
from qualify_api.creative.part_final import VideoScheduled
from qualify_api.creative.service import DraftExpired

from .auth_state import AuthState
from .clip_refs_vm import focus_script
from .connections_provider import acting_user_id
from .creative_vm import VideoDraftVM, retry_response
from .discard_dialog import DISCARD_CHANGED, REVIEW_FAILED, discard_done_text
from .final_review_provider import (
    candidate_ids,
    confirm_review,
    event_piece,
    failed_candidate_ids,
    load_final_panel,
    request_another,
    retry_review,
)
from .final_review_vm import (
    PANEL_DISCARD_ID,
    PANEL_DISCARDED,
    PANEL_NOTICE_ID,
    PANEL_RETRY_ID,
    PANEL_SUCCESS_ID,
    REJOINING_CHARGED_TEXT,
    REJOINING_TEXT,
    FinalPanelVM,
)
from .fresh_mark import fresh_mark, mark_field
from .pending_state import PendingState
from .tenant import tenant_uuid


def _retry_events(
    panel: FinalPanelVM, outcome: str, *, stale: bool = False
) -> list[rx.event.EventSpec]:
    """m-25419928: what a tap on «Intentar de nuevo» says, from the panel read after it.
    The button may be gone: the focus stays in the panel, on the notice after a `stale` tap."""
    target = PANEL_RETRY_ID if panel.can_retry and not stale else PANEL_NOTICE_ID
    events = [rx.call_script(focus_script(target))]
    video = VideoDraftVM(
        panel.state,
        panel.badge,
        panel.tone,
        panel.clip_note or panel.note,
        rendering=panel.state in ("rendering", "final_scheduled"),
        can_retry=panel.can_retry,
    )
    if said := retry_response(video, outcome):
        # m-25434911: parts being joined again is news, not a warning
        kind = "info" if said[1] in (REJOINING_TEXT, REJOINING_CHARGED_TEXT) else said[0]
        events.append(getattr(rx.toast, kind)(said[1]))
    return events


class FinalReviewState(rx.State):
    open: bool = False
    loading: bool = False
    busy: bool = False
    error: str = ""
    success: str = ""
    panel: FinalPanelVM = FinalPanelVM()
    #: m-25434911: why the last tap on «Intentar de nuevo» could not go on ("" = it could).
    #: Kept through the panel's own refreshes, which clear `error`.
    blocked_note: str = ""
    #: The piece the «Descartar» dialog names ("" = closed), and its title.
    discard_id: str = ""
    discard_title: str = ""
    #: The running action is the discard: the spinner is on its button.
    discarding: bool = False
    #: The last piece read: where the walk among the failed videos goes on from.
    _at: str = ""
    #: Opened from Inicio's failed-final notice: the next one is another failed one.
    _only_failed: bool = False
    _manifest: tuple[FinalIdentity, ...] = ()
    _load_token: int = mark_field()

    async def _identity(self) -> tuple[UUID, UUID] | None:
        async with self:
            auth = await self.get_state(AuthState)
            tenant = tenant_uuid(auth.session_tenant_id)
            user = tenant_uuid(auth._session_user_id)
        return (tenant, user) if tenant is not None and user is not None else None

    async def _write_if_current(self, ids: tuple[UUID, UUID], token: int, **values: str) -> bool:
        """Write `values` after a wait, only for the same business, user and video on screen."""
        same = await self._identity() == ids
        async with self:
            if not same or token != self._load_token:
                return False
            for name, value in values.items():
                setattr(self, name, value)
        return True

    async def _read(
        self,
        piece_id: UUID,
        *,
        clear_success: bool = True,
        from_refresh: bool = False,
        only_if: int | None = None,
    ) -> None:
        ids = await self._identity()
        if ids is None:
            async with self:
                self.error = "Vuelve a iniciar sesión para revisar el video."
                self.loading = False
            return
        async with self:
            # asked again where the token is taken: an action may have begun since the tick
            if from_refresh and (
                self.busy or not self.open or self.panel.piece_id != str(piece_id)
            ):
                return
            # the owner closed the panel, or something else was read meanwhile
            if only_if is not None and (only_if != self._load_token or not self.open):
                return
            self._at = str(piece_id)
            self.open = True
            self.loading = True
            self.error = ""
            if clear_success:
                self.success = ""
            if not from_refresh:
                self.blocked_note = ""
            self._manifest = ()
            self._load_token = fresh_mark()
            token = self._load_token
            if self.discard_id != str(piece_id):
                self.discard_id = ""
            only_failed = self._only_failed
        try:
            panel, manifest = await asyncio.to_thread(
                load_final_panel, ids[0], piece_id, ids[1], failed_only=only_failed
            )
        except (ValueError, PermissionError) as exc:
            async with self:
                if token == self._load_token:
                    self.error = str(exc)
                    self.panel = FinalPanelVM(piece_id=str(piece_id))
        except Exception:
            async with self:
                if token == self._load_token:
                    self.error = "No pudimos abrir el video. Inténtalo de nuevo en un momento."
        else:
            async with self:
                if token == self._load_token:
                    self.panel = panel
                    self._manifest = manifest
                    if not panel.event_id:  # m-25434911: off the calendar: said no more
                        self.blocked_note = ""
        finally:
            async with self:
                if token == self._load_token:
                    self.loading = False

    @rx.event(background=True)
    async def open_piece(self, piece_id: str) -> None:
        parsed = tenant_uuid(piece_id)
        if parsed is not None:
            async with self:
                self._only_failed = False
                self.panel = FinalPanelVM()  # opened from outside: nothing of the last one
            await self._read(parsed)

    @rx.event(background=True)
    async def from_route(self) -> None:
        ids = await self._identity()
        if ids is None:
            return
        async with self:
            query = dict(self.router.url.query_parameters)
        if str(query.get("revisar", "")) != "videos":
            return
        only_failed = str(query.get("fallos", "")) == "1"
        async with self:
            self._only_failed = only_failed
            self.panel = FinalPanelVM()  # opened from outside: nothing of the last one
        raw = str(query.get("pieza", ""))
        piece = tenant_uuid(raw)
        if not raw:
            event = tenant_uuid(str(query.get("evento", "")))
            if event is not None:
                piece = await asyncio.to_thread(event_piece, ids[0], event)
            else:
                read_candidates = failed_candidate_ids if only_failed else candidate_ids
                values = await asyncio.to_thread(read_candidates, ids[0])
                piece = tenant_uuid(values[0]) if values else None
        if piece is None:
            async with self:
                self.open = True
                self.panel = FinalPanelVM()
                self.error = "No hay videos por confirmar en este negocio."
                self.loading = False
            return
        await self._read(piece)

    @rx.event(background=True)
    async def refresh(self, _tick: str = "") -> None:
        async with self:
            piece = tenant_uuid(self.panel.piece_id)
            refresh = (
                self.open
                and not self.busy
                and not self.loading
                and self.panel.state not in {"final", "final_ready"}
            )
        if refresh and piece is not None:
            await self._read(piece, clear_success=False, from_refresh=True)

    @rx.event
    def remember_history(self):
        if not self.open:
            return None
        return rx.call_script("""(()=>{
            if(!window.__qFinalBack){
                window.__qFinalBack=()=>document.getElementById('q-final-review-close')?.click();
                window.addEventListener('popstate',window.__qFinalBack);
            }
            if(!history.state?.qFinalReview){
                const review=location.href;
                const base=new URL(review);
                ['revisar','pieza','evento','fallos'].forEach(k=>base.searchParams.delete(k));
                history.replaceState(history.state,'',base.pathname+base.search);
                history.pushState({...history.state,qFinalReview:true},'',review);
            }
        })()""")

    @rx.event
    def close(self):
        self.open = False
        self.discard_id = ""
        self._only_failed = False
        self._manifest = ()
        self._load_token = fresh_mark()
        self.loading = False  # the read in flight no longer owns the panel
        return rx.call_script("""(()=>{
            window.removeEventListener('popstate',window.__qFinalBack);
            window.__qFinalBack=null;
            const clear=()=>{
                const u=new URL(location.href);
                ['revisar','pieza','evento','fallos'].forEach(k=>u.searchParams.delete(k));
                history.replaceState(history.state,'',u.pathname+u.search);
            };
            if(history.state?.qFinalReview){history.back();setTimeout(clear,0);}else clear();
        })()""")

    @rx.event
    def change_open(self, value: bool):
        if not value:
            return self.close()
        return None

    @rx.event(background=True)
    async def confirm(self) -> None:
        ids = await self._identity()
        async with self:
            piece = tenant_uuid(self.panel.piece_id)
            expected = self._manifest
            if (
                ids is None
                or piece is None
                or self.busy
                or not self.panel.can_confirm
                or not expected
            ):
                return
            self.busy = True
            token = self._load_token
            note = self.panel.confirmed_note
        try:
            await asyncio.to_thread(confirm_review, ids[0], piece, ids[1], expected)
        except (ValueError, PermissionError) as exc:
            await self._write_if_current(ids, token, error=str(exc))
        except Exception:
            await self._write_if_current(
                ids, token, error="No pudimos confirmar el video. Inténtalo de nuevo."
            )
        else:
            if await self._write_if_current(ids, token, success=note):
                await self._read(piece, clear_success=False)
        finally:
            if await self._identity() == ids:
                async with self:
                    self.busy = False

    @rx.event(background=True)
    async def another(self) -> None:
        ids = await self._identity()
        async with self:
            piece = tenant_uuid(self.panel.piece_id)
            if ids is None or piece is None or self.busy or not self.panel.can_another:
                return
            self.busy = True
            token = self._load_token
        try:
            await asyncio.to_thread(request_another, ids[0], piece, ids[1])
            if await self._write_if_current(ids, token):
                await self._read(piece)
        except (ValueError, PermissionError) as exc:
            await self._write_if_current(ids, token, error=str(exc))
        except Exception:
            await self._write_if_current(
                ids, token, error="No pudimos pedir otra versión. Inténtalo de nuevo."
            )
        finally:
            if await self._identity() == ids:
                async with self:
                    self.busy = False

    @rx.event(background=True)
    async def retry(self) -> list[rx.event.EventSpec] | None:
        ids = await self._identity()
        async with self:
            piece = tenant_uuid(self.panel.piece_id)
            if ids is None or piece is None or self.busy or not self.panel.can_retry:
                return None
            self.busy = True
            self.blocked_note = ""
            token = self._load_token
        try:
            outcome = await asyncio.to_thread(retry_review, ids[0], piece)
            if await self._write_if_current(ids, token):
                await self._read(piece)
                return _retry_events(self.panel, outcome)
        except VideoScheduled as exc:
            # m-25434911: on the calendar: the panel says what to do, and keeps saying it
            if await self._write_if_current(ids, token):
                await self._read(piece)
                async with self:
                    if self.panel.piece_id == str(piece):
                        self.blocked_note = str(exc)
                return [rx.call_script(focus_script(PANEL_NOTICE_ID))]
        except (InvalidTransition, DraftExpired):
            # m-25406905: the button was stale: the panel as it is now says why
            if await self._write_if_current(ids, token):
                await self._read(piece)
                return _retry_events(self.panel, "", stale=True)
        except Exception:
            await self._write_if_current(
                ids,
                token,
                error="No pudimos preparar el video final. "
                "Inténtalo de nuevo; no se descuentan segundos de tu mes.",
            )
        finally:
            if await self._identity() == ids:
                async with self:
                    self.busy = False
        return None

    @rx.event(background=True)
    async def next_review(self) -> rx.event.EventSpec | None:
        ids = await self._identity()
        if ids is None:
            return None
        async with self:
            if self.busy or self.loading:
                return None
            self.loading = True  # taken here, so a second tap cannot skip a video
            only_failed = self._only_failed
            token = self._load_token
        read_candidates = failed_candidate_ids if only_failed else candidate_ids
        try:
            values = await asyncio.to_thread(read_candidates, ids[0])
        except Exception:
            async with self:
                if token == self._load_token:
                    self.loading = False
            raise
        async with self:
            if token != self._load_token or not self.open:
                return None  # closed (or read again) while the list was read
            current = self._at if only_failed else self.panel.piece_id
        others = [value for value in values if value != current]
        if only_failed:  # the list goes by id: on from this one, then around
            others = [value for value in others if value > current] or others
        if others:
            await self._read(UUID(others[0]), only_if=token)
            return None
        async with self:
            self.loading = False
            return self.close()  # its script leaves the address clean

    @rx.event
    def ask_discard(self):
        if not self.busy and self.panel.can_discard:
            self.discard_id, self.discard_title = self.panel.piece_id, self.panel.title

    @rx.event
    def set_discard_open(self, value: bool):
        if not value:
            self.discard_id = ""

    @rx.event(background=True)
    async def confirm_discard(self, piece_id: str) -> AsyncIterator[rx.event.EventSpec]:
        """Discard the piece the dialog named. Who may do it is what «Aprobados» asks:
        the session's business, attributed to `acting_user_id`."""
        ids = await self._identity()
        piece = tenant_uuid(piece_id)
        async with self:
            self.discard_id = ""
            if ids is None or piece is None or self.busy or self.panel.piece_id != piece_id:
                return
            self.busy = self.discarding = True
            # a read already in flight (the 30 s refresh) must not overwrite the outcome
            self._load_token = token = fresh_mark()
            self.loading = False
            self.error = self.success = ""
        discarded = False
        focus = ""
        try:
            user_id = await asyncio.to_thread(acting_user_id, ids[0])
            if user_id is None:
                raise LookupError("no user")
            seconds = await asyncio.to_thread(
                lambda: discard_failed_final(
                    tenant_id=ids[0],
                    draft_id=piece,
                    user_id=user_id,
                    reason="rejected from the final review panel",
                )
            )
        except FailedFinalNotDiscardable:
            if await self._write_if_current(ids, token):
                await self._read(piece)
                async with self:
                    # a piece already discarded says so itself
                    if self.open and self.panel.piece_id == piece_id:
                        self.error = DISCARD_CHANGED
                    focus = PANEL_DISCARD_ID if self.panel.can_discard else PANEL_NOTICE_ID
        except Exception:
            if await self._write_if_current(ids, token, error=REVIEW_FAILED):
                focus = PANEL_DISCARD_ID
        else:
            discarded = True
            same = await self._identity() == ids
            async with self:
                if same and token == self._load_token:
                    # the other videos were already counted without this one
                    self.panel = FinalPanelVM(
                        title=self.panel.title,
                        state=PANEL_DISCARDED,
                        date_note="",
                        next_count=self.panel.next_count,
                        next_label=self.panel.next_label,
                        always_next=self.panel.always_next,
                    )
                    self._manifest = ()
                    self.success = discard_done_text(*seconds)
                    focus = PANEL_SUCCESS_ID
        finally:
            if await self._identity() == ids:
                async with self:
                    self.busy = self.discarding = False
        if focus:
            yield rx.call_script(focus_script(focus))
        if discarded and await self._identity() == ids:
            from .planner_state import PlannerState

            yield PendingState.refresh_now
            yield PlannerState.refresh_week

    @rx.event
    def choose_time(self):
        from .planner_state import PlannerState

        piece, event = self.panel.piece_id, self.panel.event_id
        cleanup = self.close()
        action = (
            PlannerState.open_reschedule(event)
            if event
            else PlannerState.open_assign_for_post(piece)
        )
        return [cleanup, action]
