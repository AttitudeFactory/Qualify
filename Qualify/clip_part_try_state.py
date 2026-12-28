"""«Probar esta parte» (m-25026640): the state behind the AI part's button, mixed into
`CreativeState` (the Clip's editor lives there). Words and what each answer draws:
`clip_part_try_vm`; the server calls: `creative_provider` (`clip_try_reads`,
`submit_clip_try`, `clip_try_status`, `clip_try_video`).

- The screen works out no cost and no chain: it shows `try_quote`'s answer and sends it
  back as `expected_previews`.
- Quotes are read when the editor, a part's panel or «Revisa y crea» mounts and when a field
  is left — never per keystroke. A quote counts only for the Clip it was read for
  (`_clip_try_stamp`).
- `try_key` is kept per part with what it was asked for: the same attempt asked again (a
  second tap, a resent event) is the same key, so it is made and charged once.
- Every read and call runs off the state lock, in a thread; on the way back the business,
  the brand and the session are checked again.
- ONE poll per client while a try is being made: it ends when the editor is left, the
  business changes, the try ends, after `POLL_MAX_SECONDS` or `POLL_MAX_FAILURES`.
- While its try is being made a part is locked (design 04B) and its block on the track says
  «En fila» / «Creando». Never for good: only a try the server last said is being made and a
  live poll watches locks it (`_clip_try_unwatch`), and every read asks the server again.
- «Crear» adopts a live try instead of charging its part again: `_clip_new_ai_parts` is what
  the screen counts.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.creative.clip_ai_parts import QUEUE_OFF_CODE
from qualify_api.creative.part_progress import PartState
from sqlalchemy.exc import SQLAlchemyError

from . import ai_block_vm, clip_part_try_vm, part_progress_vm
from .creative_provider import (
    ClipTryRead,
    clip_try_reads,
    clip_try_status,
    clip_try_video,
    submit_clip_try,
)

logger = logging.getLogger(__name__)

POLL_SECONDS = 3.0
#: The longest one poll runs (it starts again on the next visit or tap).
POLL_MAX_SECONDS = 2 * 60 * 60
POLL_MAX_FAILURES = 5


def _words(exc: BaseException) -> str:
    """What the owner reads for what the server raised: its own words. "" for a month that
    does not reach (the panel says it from the balance)."""
    from .creative_state import (  # noqa: PLC0415 — `creative_state` imports this module
        _BRIEF_INVALID,
        _BRIEF_NOT_READY,
        _DB_ERROR,
        route_blocked_text,
    )

    logger.warning("clip part try refused: %s", type(exc).__name__)
    kind = type(exc).__name__
    if kind == "NotEnoughCreations":
        return ""
    if kind == "BrandNotReady":
        return _BRIEF_NOT_READY
    if kind == "RouteBlockedByPolicy":
        return route_blocked_text(str(getattr(exc, "detail", "")))
    if kind == "RecipeRefused":
        said = [ai_block_vm.refusal_text(p.code) for p in getattr(exc, "problems", ())]
        return " ".join(dict.fromkeys(s for s in said if s)) or _BRIEF_INVALID
    own = getattr(exc, "owner_message", "") or getattr(exc, "text", "")
    if own:
        return str(own)
    return _DB_ERROR if isinstance(exc, SQLAlchemyError) else _BRIEF_INVALID


def _quote_of(read: ClipTryRead) -> dict[str, Any]:
    if read.error is not None:
        return {"error": _words(read.error), "code": str(getattr(read.error, "code", ""))}
    if read.refusal_code:
        return {"error": read.refusal_text, "code": read.refusal_code}
    return {
        "previews": read.previews,
        "reused": read.reused,
        "status": read.status,
        "expires": read.expires,
    }


def _expired(run: dict[str, Any]) -> bool:
    until = str(run.get("expires") or "")
    return bool(until) and datetime.fromisoformat(until) <= datetime.now(UTC)


class ClipPartTryMixin(rx.State, mixin=True):
    #: The try shown in the panel: the part's uid and its video's signed path.
    clip_try_playing: str = ""
    clip_try_video_url: str = ""
    #: By part uid — what the server answered (`_quote_of`), for `_clip_try_read_for`.
    _clip_try_quotes: dict[str, dict[str, Any]] = {}
    _clip_try_read_for: str = ""
    #: By part uid — the try known for it: `draft_id`, `status`, `detail`, `expires`.
    _clip_try_runs: dict[str, dict[str, Any]] = {}
    #: By part uid — `[what it was asked for, try_key]`.
    _clip_try_keys: dict[str, list[str]] = {}
    #: By part uid — `[stamp, words]` of the last refused touch.
    _clip_try_notes: dict[str, list[str]] = {}
    #: The part whose touch is on its way ("" = none).
    _clip_try_sending: str = ""
    #: «business:brand» everything above belongs to.
    _clip_try_owner: str = ""
    _clip_try_token: str = ""
    _clip_try_reads_made: int = 0

    # -- what the screen reads -------------------------------------------------------

    def _clip_try_stamp(self) -> str:
        """What of the Clip a quote was read for: any change to it drops the quote."""
        return json.dumps(
            [
                self.clip_edit_epoch,
                list(self.clip_sequence),
                [[p.get("uid"), p.get("plan")] for p in self.clip_ai_parts],
                self.brief_topic,
            ],
            sort_keys=True,
            default=str,
        )

    def _clip_try_chosen(self) -> tuple[str, str] | None:
        """(block id, part uid) of the chosen AI part, or None."""
        block = self.clip_edit_block
        if not block or not ai_block_vm.is_token(block) or not self._clip_ai_on():
            return None
        at = self._clip_ai_index(block)
        return (block, str(self.clip_ai_parts[at]["uid"])) if at >= 0 else None

    def _clip_try_locked(self, block_id: str) -> bool:
        """The AI part `block_id` names is being tried: its fields do not change."""
        at = self._clip_ai_index(block_id)
        if at < 0:
            return False
        uid = str(self.clip_ai_parts[at].get("uid"))
        run = self._clip_try_runs.get(uid) or {}
        return self._clip_try_sending == uid or run.get("status") == clip_part_try_vm.MAKING

    def _clip_try_state(self, block_id: str) -> str:
        """The track's `PartState` of a part being tried ("" = it is not): «En fila» while
        the touch is on its way or a «Sigue a la anterior» waits for the part before it,
        else «Creando»."""
        if not self._clip_try_locked(block_id):
            return ""
        at = self._clip_ai_index(block_id)
        if self._clip_try_sending == str(self.clip_ai_parts[at].get("uid")):
            return PartState.QUEUED.value
        if self._clip_ai_plan(block_id).get("mode") == "extend":
            order = [str(m["id"]) for m in self._clip_tl_media() if m.get("kind") == "ai"]
            spot = order.index(block_id) if block_id in order else 0
            if spot > 0 and self._clip_try_locked(order[spot - 1]):
                return PartState.QUEUED.value
        return PartState.CREATING.value

    def _clip_try_adopted(self) -> int:
        """How many AI parts «Crear» would take from a try (already paid), by the server's
        own answers for the Clip as it is now; one try serves one part."""
        if not self._clip_try_quotes or self._clip_try_read_for != self._clip_try_stamp():
            return 0
        return len(
            {
                q["reused"]
                for q in self._clip_try_quotes.values()
                if q.get("previews") == 0 and q.get("reused")
            }
        )

    def _clip_new_ai_parts(self) -> int:
        """The AI parts «Crear» would charge a vista previa for."""
        return max(len(self._clip_ai_tokens()) - self._clip_try_adopted(), 0)

    @rx.var
    def clip_try_panel(self) -> dict[str, str]:
        """The chosen AI part's «Probar esta parte» ({} = no AI part chosen)."""
        chosen = self._clip_try_chosen()
        if chosen is None:
            return {}
        block, uid = chosen
        n = self._clip_ai_number(block)
        stamp = self._clip_try_stamp()
        view = clip_part_try_vm.panel(
            self._clip_ai_plan(block),
            n=n,
            quote=self._clip_try_quotes.get(uid) if stamp == self._clip_try_read_for else None,
            run=self._clip_try_runs.get(uid),
            previews_left=self.previews_left,
            previews_quota=self.previews_quota if self.creations_left >= 0 else 0,
            renews=self.creations_renews,
            sending=self._clip_try_sending == uid,
        )
        if not ai_block_vm.AI_TRY_BUILT:
            view = {**view, "off": "1", "line": ai_block_vm.TRY_OFF_LINE}
        note = self._clip_try_notes.get(uid)
        if note and note[0] == stamp and note[1]:
            view["status"] = note[1]
        playing = self.clip_try_playing == uid and view["action"] == clip_part_try_vm.ACTION_PLAY
        state = self._clip_try_state(block)
        view["locked"] = "1" if state else ""
        view["state_word"] = part_progress_vm.STATE_WORDS[PartState(state)] if state else ""
        view["video"] = self.clip_try_video_url if playing else ""
        view["pause"] = clip_part_try_vm.pause_label(n)
        return view

    @rx.var
    def clip_try_reader_key(self) -> str:
        """The panel's hidden reader's React key: mounted again (a new quote) when another
        part is chosen or its seconds, its mode or the blocks around it change. Never the
        description: that is read when the field is left."""
        chosen = self._clip_try_chosen()
        if chosen is None:
            return ""
        plan = self._clip_ai_plan(chosen[0])
        return "|".join(
            [chosen[0], str(plan.get("mode")), str(plan.get("seconds")), *self.clip_sequence]
        )

    # -- housekeeping ------------------------------------------------------------------

    def _clip_try_reset(self) -> None:
        self._clip_try_token = ""
        self._clip_try_quotes = {}
        self._clip_try_read_for = ""
        self._clip_try_runs = {}
        self._clip_try_keys = {}
        self._clip_try_notes = {}
        self._clip_try_sending = ""
        self.clip_try_playing = ""
        self.clip_try_video_url = ""

    def _clip_try_own(self, tenant_id: UUID, brand_id: UUID) -> None:
        """Another business or brand: nothing kept is theirs."""
        owner = f"{tenant_id}:{brand_id}"
        if owner != self._clip_try_owner:
            self._clip_try_reset()
            self._clip_try_owner = owner

    @rx.event
    def stop_clip_try(self) -> None:
        """The editor is left: the poll ends at its next tick."""
        self._clip_try_token = ""
        self._clip_try_unwatch()
        self.clip_try_playing = ""
        self.clip_try_video_url = ""

    def _clip_try_unwatch(self) -> None:
        """Nobody watches the tries being made any more: forget they were being made (no
        part stays locked); the next read asks the server."""
        if not self._clip_try_pending():
            return
        self._clip_try_runs = {
            uid: {**run, "status": ""} if run.get("status") == clip_part_try_vm.MAKING else run
            for uid, run in self._clip_try_runs.items()
        }
        self._clip_try_quotes = {}
        self._clip_try_read_for = ""

    # -- reads -------------------------------------------------------------------------

    async def _clip_try_read(self) -> None:
        """Quote every described AI part, as the Clip is now (free). Also how the live
        tries are found again on coming back to the editor."""
        ids = await self._session_ids()
        if ids is None:
            return
        tenant_id, brand_id, _user = ids
        async with self:
            if not (ai_block_vm.AI_TRY_BUILT and self._clip_ai_on() and self._clip_ai_tokens()):
                return
            self._clip_try_own(tenant_id, brand_id)
            self._flush_phrase_drafts()
            form = self._generator_form()
            placements = self._clip_avatar_placements()
            uids = [str(p["uid"]) for p in self.clip_ai_parts]
            entries = [
                at
                for at, part in enumerate(self.clip_ai_parts)
                if str((part.get("plan") or {}).get("description") or "").strip()
            ]
            stamp = self._clip_try_stamp()
            self._clip_try_reads_made += 1
            mine = self._clip_try_reads_made
            if stamp != self._clip_try_read_for:
                self._clip_try_quotes = {}
            making = self._clip_try_pending()
        try:
            reads = await asyncio.to_thread(
                lambda: clip_try_reads(
                    tenant_id,
                    brand_id,
                    entries=entries,
                    avatar_blocks=placements,
                    **form,
                )
            )
        except Exception as exc:  # noqa: BLE001 — said in the panel, never breaks the editor
            reads = {at: ClipTryRead(error=exc) for at in entries}
        # what the server says of each try believed to be in the making
        statuses: dict[str, tuple[str, str]] = {}
        for _uid, draft_id in making:
            try:
                statuses[draft_id] = await asyncio.to_thread(
                    clip_try_status, tenant_id, UUID(draft_id)
                )
            except Exception as exc:  # noqa: BLE001 — unknown: never keeps a part locked
                logger.warning("clip part try unreadable: %s", type(exc).__name__)
                statuses[draft_id] = ("", "")
        await self._refresh_creations(tenant_id, brand_id)
        if await self._session_ids() != ids:
            return
        async with self:
            if mine != self._clip_try_reads_made:
                return
            self._clip_try_apply(making, statuses)
            if stamp != self._clip_try_stamp():
                return
            quotes = {uids[at]: _quote_of(read) for at, read in reads.items()}
            runs = {
                uid: {**run, "expired": _expired(run)} for uid, run in self._clip_try_runs.items()
            }
            for uid, quote in quotes.items():
                if quote.get("previews") == 0 and quote.get("reused"):
                    known = runs.get(uid, {})
                    same = known.get("draft_id") == quote["reused"]
                    runs[uid] = {
                        **(known if same else {}),
                        "draft_id": quote["reused"],
                        "status": quote["status"],
                        "expires": quote["expires"],
                        "expired": False,
                    }
            self._clip_try_quotes = quotes
            self._clip_try_runs = runs
            self._clip_try_read_for = stamp

    def _clip_try_apply(
        self, asked: list[tuple[str, str]], statuses: dict[str, tuple[str, str]]
    ) -> bool:
        """Put what the server says of the tries `asked`; whether one is no longer being
        made."""
        runs = dict(self._clip_try_runs)
        ended = False
        for uid, draft_id in asked:
            status, detail = statuses[draft_id]
            run = runs.get(uid)
            if run is None or run.get("draft_id") != draft_id:
                continue
            if status != clip_part_try_vm.MAKING:
                runs[uid] = {**run, "status": status, "detail": detail}
                ended = True
        if ended:
            self._clip_try_runs = runs
        return ended

    def _clip_try_pending(self) -> list[tuple[str, str]]:
        return [
            (uid, str(run["draft_id"]))
            for uid, run in self._clip_try_runs.items()
            if run.get("status") == clip_part_try_vm.MAKING
        ]

    async def _clip_try_follow(self) -> None:
        """Poll the tries being made, until none is (or a stop rule)."""
        ids = await self._session_ids()
        if ids is None:
            return
        async with self:
            if not self._clip_try_pending():
                return
            token = uuid4().hex
            self._clip_try_token = token
        try:
            await self._clip_try_poll(token, ids)
        finally:
            # however it ends (time, failures, another business), unless a newer poll
            # took over: no part is left locked
            async with self:
                if token == self._clip_try_token:
                    self._clip_try_unwatch()

    async def _clip_try_poll(self, token: str, ids: tuple[UUID, UUID, UUID]) -> None:
        tenant_id, brand_id, _user = ids
        started, failures = time.monotonic(), 0
        while time.monotonic() - started < POLL_MAX_SECONDS:
            await asyncio.sleep(POLL_SECONDS)
            if await self._session_ids() != ids:
                return
            async with self:
                if token != self._clip_try_token:
                    return
                if self._clip_try_owner != f"{tenant_id}:{brand_id}":
                    return
                pending = self._clip_try_pending()
            if not pending:
                return
            try:
                statuses = await asyncio.to_thread(
                    lambda: {d: clip_try_status(tenant_id, UUID(d)) for _, d in pending}
                )
                failures = 0
            except Exception as exc:  # noqa: BLE001 — read again, a few times
                logger.warning("clip part try unreadable: %s", type(exc).__name__)
                failures += 1
                if failures >= POLL_MAX_FAILURES:
                    return
                continue
            async with self:
                if token != self._clip_try_token:
                    return
                ended = self._clip_try_apply(pending, statuses)
                if ended:
                    self._clip_try_quotes = {}
            if ended:
                await self._clip_try_read()

    @rx.event(background=True)
    async def refresh_clip_try(self) -> None:
        """The editor, a part's panel or «Revisa y crea» mounted, or a field was left."""
        await self._clip_try_read()
        await self._clip_try_follow()

    # -- the tap -------------------------------------------------------------------------

    @rx.event(background=True)
    async def tap_clip_try(self) -> None:
        """The panel's one button: «Ver la prueba» shows it (again: hides it), «Probar…»
        makes it with the cost the button showed, and with no answer yet it only reads."""
        ids = await self._session_ids()
        if ids is None:
            return
        tenant_id, brand_id, user_id = ids
        async with self:
            self._clip_try_own(tenant_id, brand_id)
            chosen = self._clip_try_chosen()
            view = self.clip_try_panel
            if chosen is None or view["off"] or view["hidden"] or self._clip_try_sending:
                return
            _block, uid = chosen
            action = view["action"]
            if action == clip_part_try_vm.ACTION_PLAY:
                if self.clip_try_playing == uid:
                    self.clip_try_playing = self.clip_try_video_url = ""
                    return
                draft_id = str(self._clip_try_quotes[uid]["reused"])
            elif action == clip_part_try_vm.ACTION_SEND:
                self._flush_phrase_drafts()
                form = self._generator_form()
                placements = self._clip_avatar_placements()
                entry_at = self._clip_ai_index(chosen[0])
                expected = int(self._clip_try_quotes[uid]["previews"])
                asked = json.dumps([form, placements, entry_at], sort_keys=True, default=str)
                run = self._clip_try_runs.get(uid) or {}
                kept = self._clip_try_keys.get(uid)
                spent = run.get("status") == clip_part_try_vm.FAILED or bool(run.get("expired"))
                key = kept[1] if kept and kept[0] == asked and not spent else str(uuid4())
                self._clip_try_keys = {**self._clip_try_keys, uid: [asked, key]}
                self._clip_try_notes = {k: v for k, v in self._clip_try_notes.items() if k != uid}
                self._clip_try_sending = uid
                stamp = self._clip_try_stamp()
        if action == clip_part_try_vm.ACTION_READ:
            await self._clip_try_read()
        elif action == clip_part_try_vm.ACTION_PLAY:
            url = await asyncio.to_thread(clip_try_video, tenant_id, UUID(draft_id))
            if await self._session_ids() != ids:
                return
            async with self:
                self.clip_try_playing, self.clip_try_video_url = uid, url
            return
        else:
            made, refused = None, None
            try:
                made = await asyncio.to_thread(
                    lambda: submit_clip_try(
                        tenant_id,
                        brand_id,
                        user_id,
                        entry_at=entry_at,
                        try_key=UUID(key),
                        expected_previews=expected,
                        avatar_blocks=placements,
                        **form,
                    )
                )
            except Exception as exc:  # noqa: BLE001 — said in the panel
                refused = exc
            same = await self._session_ids() == ids
            async with self:
                self._clip_try_sending = ""
                if not same or self._clip_try_owner != f"{tenant_id}:{brand_id}":
                    return
                if made is None:
                    assert refused is not None
                    self._clip_try_notes = {
                        **self._clip_try_notes,
                        uid: [stamp, _words(refused)],
                    }
                    if getattr(refused, "code", "") != QUEUE_OFF_CODE:
                        self._clip_try_quotes = {}
                else:
                    draft = str(made.draft_id)
                    self._clip_try_runs = {
                        **self._clip_try_runs,
                        uid: {
                            "draft_id": draft,
                            "status": made.status,
                            "expires": made.expires_at.isoformat(),
                        },
                    }
                    if stamp == self._clip_try_stamp():
                        self._clip_try_quotes = {
                            **self._clip_try_quotes,
                            uid: {"previews": 0, "reused": draft, "status": made.status},
                        }
                        self._clip_try_read_for = stamp
            await self._clip_try_read()
        await self._clip_try_follow()
