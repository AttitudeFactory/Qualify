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
- A touch on its way is held by a mark only this process knows (`_SENDING`): one left by a
  restart is dropped at the next read.
- «Crear» adopts a live try instead of charging its part again: «Revisa y crea» takes them
  out of what it says (`_clip_try_adopted`) and out of the vistas previas «Crear» is counted
  and blocked by (`_clip_new_ai_parts`). Their seconds are still charged at approval.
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

from . import ai_block_vm, clip_part_try_vm, clip_refs_vm, part_progress_vm
from .creative_provider import (
    ClipTryRead,
    clip_try_reads,
    clip_try_status,
    clip_try_video,
    submit_clip_try,
)
from .fresh_mark import fresh_mark, mark_field

logger = logging.getLogger(__name__)

POLL_SECONDS = 3.0
#: The longest one poll runs (it starts again on the next visit or tap).
POLL_MAX_SECONDS = 2 * 60 * 60
POLL_MAX_FAILURES = 5
#: «Revisa y crea» reads again after a passing failure: until it reads, «Crear» counts the
#: tried parts too.
REVIEW_RETRIES = 2
RETRY_SECONDS = 1.0
#: Marks the note of a quote that failed in passing: the next good read takes it away.
_PASSING = "passing"
#: The touches this process is sending right now.
_SENDING: set[str] = set()
#: Refusals with no words of their own on the exception.
_REFUSALS = ("BrandNotReady", "RouteBlockedByPolicy", "RecipeRefused", "NotEnoughCreations")
#: The key's try already is part of a Clip: the key is spent.
_ADOPTED_CODE = "ai_part_try_adopted"


def _transient(exc: BaseException) -> bool:
    """A quote that failed for a passing reason: not a refusal of the part."""
    if isinstance(exc, ValueError) or type(exc).__name__ in _REFUSALS:
        return False
    return not (getattr(exc, "owner_message", "") or getattr(exc, "text", ""))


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
    _clip_try_sending_token: str = ""
    #: The read under way (0 = none), and how many times the editor was left.
    _clip_try_reading: int = 0
    _clip_try_closes: int = mark_field()
    #: «business:brand» everything above belongs to.
    _clip_try_owner: str = ""
    _clip_try_token: str = ""
    _clip_try_reads_made: int = mark_field()

    # -- what the screen reads -------------------------------------------------------

    def _clip_try_stamp(self) -> str:
        """Everything a part's fingerprint is made from, as «Crear» would send it (the form,
        with its parts, references, product and own stretches, and the avatars): any change
        drops the quote."""
        return json.dumps(
            [
                self.clip_edit_epoch,
                self._generator_form(),
                self._clip_avatar_placements(),
                [p.get("uid") for p in self.clip_ai_parts],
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
        making = run.get("status") == clip_part_try_vm.MAKING and not run.get("other")
        return self._clip_try_sending_uid() == uid or making

    def _clip_try_sending_uid(self) -> str:
        return self._clip_try_sending if self._clip_try_sending_token in _SENDING else ""

    def _clip_try_drop_orphan(self) -> None:
        if self._clip_try_sending and not self._clip_try_sending_uid():
            self._clip_try_sending = self._clip_try_sending_token = ""

    def _clip_try_any_locked(self) -> bool:
        if not self._clip_try_runs and not self._clip_try_sending:
            return False
        return any(self._clip_try_locked(block) for block in self._clip_ai_tokens())

    def _clip_try_refs_held(self, *spans: tuple[float, float]) -> bool:
        """A reference over any of `spans` is what a part being tried looks at."""
        if not self._clip_try_any_locked():
            return False
        return any(
            self._clip_try_locked(block) and clip_refs_vm.applies(start, end, lo, hi)
            for block, (lo, hi) in self._clip_ai_span_map().items()
            for start, end in spans
        )

    def _clip_try_say_locked(self) -> None:
        self._clip_say(ai_block_vm.TRY_LOCKED_LINE)

    def _clip_try_state(self, block_id: str) -> str:
        """The track's `PartState` of a part being tried ("" = it is not): «En fila» while
        the touch is on its way or a «Sigue a la anterior» waits for the part before it,
        else «Creando»."""
        if not self._clip_try_locked(block_id):
            return ""
        at = self._clip_ai_index(block_id)
        if self._clip_try_sending_uid() == str(self.clip_ai_parts[at].get("uid")):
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

    # not cached: the lock reads `_SENDING`, which lives outside the state
    @rx.var(cache=False)
    def clip_try_any_locked(self) -> bool:
        """Some part is being tried: the video's topic waits."""
        return self._clip_try_any_locked()

    # not cached: `_SENDING` lives outside the state, and the stamp reads the whole form
    @rx.var(cache=False)
    def clip_try_panel(self) -> dict[str, str]:
        """The chosen AI part's «Probar esta parte» ({} = no AI part chosen)."""
        chosen = self._clip_try_chosen()
        if chosen is None:
            return {}
        block, uid = chosen
        n = self._clip_ai_number(block)
        quote, note = self._clip_try_quotes.get(uid), self._clip_try_notes.get(uid)
        # the stamp is the whole form: made only when something was read for it
        stamp = self._clip_try_stamp() if quote or note else ""
        view = clip_part_try_vm.panel(
            self._clip_ai_plan(block),
            n=n,
            quote=quote if stamp == self._clip_try_read_for else None,
            run=self._clip_try_runs.get(uid),
            previews_left=self.previews_left,
            previews_quota=self.previews_quota if self.creations_left >= 0 else 0,
            renews=self.creations_renews,
            sending=self._clip_try_sending_uid() == uid,
            reading=self._clip_try_reading != 0,
        )
        if not ai_block_vm.AI_TRY_BUILT:
            view = {**view, "off": "1", "line": ai_block_vm.TRY_OFF_LINE}
        # «No pudimos abrir esta parte.» is about «Ver la prueba»: once the try failed or
        # expired, what happened to it is said instead
        opens = view["action"] == clip_part_try_vm.ACTION_PLAY
        if note and note[0] == stamp and note[1] not in ("", clip_part_try_vm.OPEN_FAILED_LINE):
            view["status"] = note[1]
        elif note and note[0] == stamp and note[1] and opens:
            view["status"] = note[1]
        playing = self.clip_try_playing == uid and view["action"] == clip_part_try_vm.ACTION_PLAY
        state = self._clip_try_state(block)
        view["locked"] = "1" if state else ""
        view["state_word"] = part_progress_vm.STATE_WORDS[PartState(state)] if state else ""
        view["video"] = self.clip_try_video_url if playing else ""
        view["pause"] = clip_part_try_vm.pause_label(n)
        view["play_label"] = clip_part_try_vm.play_label(n)
        play = view["action"] == clip_part_try_vm.ACTION_PLAY
        view["expanded"] = ("true" if playing else "false") if play else ""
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
        self._clip_try_sending = self._clip_try_sending_token = ""
        self._clip_try_reading = 0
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
        self._clip_try_closes = fresh_mark()
        self._clip_try_token = ""
        self._clip_try_drop_orphan()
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

    async def _clip_try_read(self) -> bool:
        """Quote every described AI part, as the Clip is now (free). Also how the live
        tries are found again on coming back to the editor. True: it failed in passing."""
        ids = await self._session_ids()
        if ids is None:
            return False
        tenant_id, brand_id, _user = ids
        async with self:
            self._clip_try_drop_orphan()
            if not (ai_block_vm.AI_TRY_BUILT and self._clip_ai_on() and self._clip_ai_tokens()):
                return False
            self._clip_try_own(tenant_id, brand_id)
            mine = self._clip_try_reads_made = fresh_mark()
            self._clip_try_reading = mine
        try:
            return await self._clip_try_quote(ids, mine)
        finally:
            async with self:
                if self._clip_try_reading == mine:
                    self._clip_try_reading = 0

    async def _clip_try_quote(self, ids: tuple[UUID, UUID, UUID], mine: int) -> bool:
        tenant_id, brand_id, _user = ids
        # the month first: reading it may refit a value of the form the stamp is made of
        await self._refresh_creations(tenant_id, brand_id)
        async with self:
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
            if stamp != self._clip_try_read_for:
                self._clip_try_quotes = {}
            known = [
                (uid, str(run["draft_id"]))
                for uid, run in self._clip_try_runs.items()
                if run.get("status") != clip_part_try_vm.FAILED
            ]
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
        # every known try the answers do not return as live: what became of it
        live = {r.reused for r in reads.values() if r.previews == 0 and r.reused}
        asked = [(uid, draft) for uid, draft in known if draft not in live]
        statuses: dict[str, tuple[str, str]] = {}
        for _uid, draft_id in asked:
            try:
                statuses[draft_id] = await asyncio.to_thread(
                    clip_try_status, tenant_id, UUID(draft_id)
                )
            except Exception as exc:  # noqa: BLE001 — unknown: never keeps a part locked
                logger.warning("clip part try unreadable: %s", type(exc).__name__)
                statuses[draft_id] = ("", "")
        if await self._session_ids() != ids:
            return False
        async with self:
            if mine != self._clip_try_reads_made:
                return False
            self._clip_try_apply(asked, statuses)
            if stamp != self._clip_try_stamp():
                return False
            quotes = {
                uids[at]: _quote_of(read)
                for at, read in reads.items()
                if read.error is None or not _transient(read.error)
            }
            before = self._clip_try_runs
            runs = {uid: {**run, "expired": _expired(run)} for uid, run in before.items()}
            for uid, quote in quotes.items():
                if quote.get("previews") == 0 and quote.get("reused"):
                    old = runs.get(uid, {})
                    same = old.get("draft_id") == quote["reused"]
                    runs[uid] = {
                        **(old if same else {}),
                        "draft_id": quote["reused"],
                        "status": quote["status"],
                        "expires": quote["expires"],
                        "expired": False,
                        "other": False,
                    }
                elif quote.get("previews") and uid in runs:
                    runs[uid]["other"] = True  # made from the part as it was before
            notes = dict(self._clip_try_notes)
            for at, read in reads.items():
                uid = uids[at]
                if read.error is not None and _transient(read.error):
                    # the button stays on to ask again; the tap is not left unanswered
                    notes[uid] = [stamp, _words(read.error), _PASSING]
                elif notes.get(uid, [])[2:] == [_PASSING]:
                    del notes[uid]  # read well now
            self._clip_try_notes = notes
            self._clip_try_quotes = quotes
            self._clip_try_runs = runs
            self._clip_try_read_for = stamp
            self._clip_try_announce(before)
            return any(r.error is not None and _transient(r.error) for r in reads.values())

    def _clip_try_apply(
        self, asked: list[tuple[str, str]], statuses: dict[str, tuple[str, str]]
    ) -> bool:
        """Put what the server says of the tries `asked`; whether one is no longer being
        made."""
        before = self._clip_try_runs
        runs = dict(before)
        changed = ended = False
        for uid, draft_id in asked:
            status, detail = statuses[draft_id]
            run = runs.get(uid)
            if run is None or run.get("draft_id") != draft_id or status == run.get("status"):
                continue
            runs[uid] = {**run, "status": status, "detail": detail}
            changed = True
            ended = ended or status != clip_part_try_vm.MAKING
        if changed:
            self._clip_try_runs = runs
            self._clip_try_announce(before)
        return ended

    def _clip_try_announce(self, before: dict[str, dict[str, Any]]) -> None:
        """A try that just came out is said on the editor's live line (the chosen part's
        panel says its own)."""
        chosen = self._clip_try_chosen()
        for uid, run in self._clip_try_runs.items():
            if (
                run.get("status") != clip_part_try_vm.MADE
                or (before.get(uid) or {}).get("status") != clip_part_try_vm.MAKING
                or (chosen is not None and chosen[1] == uid)
            ):
                continue
            block = next(
                (
                    ai_block_vm.token(str(p["uid"]))
                    for p in self.clip_ai_parts
                    if str(p.get("uid")) == uid
                ),
                "",
            )
            if block:
                self._clip_say(clip_part_try_vm.made_line(self._clip_ai_number(block)))

    def _clip_try_pending(self) -> list[tuple[str, str]]:
        return [
            (uid, str(run["draft_id"]))
            for uid, run in self._clip_try_runs.items()
            if run.get("status") == clip_part_try_vm.MAKING
        ]

    async def _clip_try_follow(self, closes: int) -> None:
        """Poll the tries being made, until none is (or a stop rule). `closes`: the
        mark of the editor's last leaving when this began — left since, nothing is watched."""
        try:
            ids = await self._session_ids()
        except Exception as exc:  # noqa: BLE001 — unwatched below
            logger.warning("clip part try not followed: %s", type(exc).__name__)
            ids = None
        async with self:
            if ids is None or closes != self._clip_try_closes:
                # let go only if no other visit is polling: these are its parts too
                if not self._clip_try_token:
                    self._clip_try_unwatch()
                return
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
                    self._clip_try_token = ""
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

    async def _clip_try_read_and_follow(self, closes: int, *, retries: int = 0) -> None:
        """A read that fails never keeps the tries being made from being watched."""
        for left in range(retries, -1, -1):
            try:
                failed = await self._clip_try_read()
            except Exception as exc:  # noqa: BLE001 — the next read says it
                logger.warning("clip part try not read: %s", type(exc).__name__)
                failed = True
            if not (failed and left) or closes != self._clip_try_closes:
                break
            await asyncio.sleep(RETRY_SECONDS)
        await self._clip_try_follow(closes)

    @rx.event(background=True)
    async def refresh_clip_try(self) -> None:
        """The editor or a part's panel mounted, or a field was left."""
        async with self:
            closes = self._clip_try_closes
        await self._clip_try_read_and_follow(closes)

    @rx.event(background=True)
    async def refresh_clip_try_review(self) -> None:
        """«Revisa y crea» mounted: there what was tried decides whether «Crear» is on."""
        async with self:
            closes = self._clip_try_closes
        await self._clip_try_read_and_follow(closes, retries=REVIEW_RETRIES)

    # -- the tap -------------------------------------------------------------------------

    @rx.event(background=True)
    async def tap_clip_try(self) -> None:
        """The panel's one button: «Ver la prueba» shows it (again: hides it), «Probar…»
        makes it with the cost the button showed, and with no answer yet it only reads."""
        ids = await self._session_ids()
        if ids is None:
            return
        tenant_id, brand_id, _user = ids
        async with self:
            self._clip_try_own(tenant_id, brand_id)
            self._clip_try_drop_orphan()
            closes = self._clip_try_closes
            chosen = self._clip_try_chosen()
            view = self.clip_try_panel
            if chosen is None or view["off"] or view["hidden"] or self._clip_try_sending:
                return
            block, uid = chosen
            action = view["action"]
            stamp = self._clip_try_stamp()
            self._clip_try_notes = {k: v for k, v in self._clip_try_notes.items() if k != uid}
            if action == clip_part_try_vm.ACTION_PLAY:
                if self.clip_try_playing == uid:
                    self.clip_try_playing = self.clip_try_video_url = ""
                    return
                draft_id = str(self._clip_try_quotes[uid]["reused"])
            elif action == clip_part_try_vm.ACTION_SEND:
                self._flush_phrase_drafts()
                form = self._generator_form()
                placements = self._clip_avatar_placements()
                entry_at = self._clip_ai_index(block)
                expected = int(self._clip_try_quotes[uid]["previews"])
                asked = json.dumps([form, placements, entry_at], sort_keys=True, default=str)
                run = self._clip_try_runs.get(uid) or {}
                kept = self._clip_try_keys.get(uid)
                spent = run.get("status") == clip_part_try_vm.FAILED or bool(run.get("expired"))
                key = kept[1] if kept and kept[0] == asked and not spent else str(uuid4())
                self._clip_try_keys = {**self._clip_try_keys, uid: [asked, key]}
                mark = uuid4().hex
                _SENDING.add(mark)
                self._clip_try_sending, self._clip_try_sending_token = uid, mark
                stamp = self._clip_try_stamp()
        if action == clip_part_try_vm.ACTION_PLAY:
            await self._clip_try_open(ids, uid, draft_id, stamp)
        elif action == clip_part_try_vm.ACTION_SEND:
            try:
                await self._clip_try_send(
                    ids,
                    uid,
                    mark,
                    stamp,
                    entry_at=entry_at,
                    try_key=UUID(key),
                    expected_previews=expected,
                    avatar_blocks=placements,
                    **form,
                )
            finally:
                # whatever happened, nothing stays «on its way»
                _SENDING.discard(mark)
                async with self:
                    if self._clip_try_sending_token == mark:
                        self._clip_try_sending = self._clip_try_sending_token = ""
                await self._clip_try_read_and_follow(closes)
        else:
            await self._clip_try_read_and_follow(closes)

    async def _clip_try_open(
        self, ids: tuple[UUID, UUID, UUID], uid: str, draft_id: str, stamp: str
    ) -> None:
        try:
            url = await asyncio.to_thread(clip_try_video, ids[0], UUID(draft_id))
        except Exception as exc:  # noqa: BLE001 — said in the panel; another tap tries again
            logger.warning("clip part try video unreadable: %s", type(exc).__name__)
            url = ""
        if await self._session_ids() != ids:
            return
        async with self:
            if url:
                self.clip_try_playing, self.clip_try_video_url = uid, url
            else:
                self._clip_try_notes = {
                    **self._clip_try_notes,
                    uid: [stamp, clip_part_try_vm.OPEN_FAILED_LINE],
                }

    async def _clip_try_send(
        self,
        ids: tuple[UUID, UUID, UUID],
        uid: str,
        mark: str,
        stamp: str,
        **asked: Any,
    ) -> None:
        tenant_id, brand_id, user_id = ids
        made, refused = None, None
        try:
            made = await asyncio.to_thread(
                lambda: submit_clip_try(tenant_id, brand_id, user_id, **asked)
            )
        except Exception as exc:  # noqa: BLE001 — said in the panel
            refused = exc
        if await self._session_ids() != ids:
            return
        async with self:
            if (
                self._clip_try_owner != f"{tenant_id}:{brand_id}"
                or self._clip_try_sending_token != mark
            ):
                return
            if made is None:
                assert refused is not None
                code = getattr(refused, "code", "")
                self._clip_try_notes = {**self._clip_try_notes, uid: [stamp, _words(refused)]}
                if code == _ADOPTED_CODE:
                    self._clip_try_keys.pop(uid, None)
                    self._clip_try_keys = dict(self._clip_try_keys)
                    self._clip_try_runs = {k: v for k, v in self._clip_try_runs.items() if k != uid}
                if code != QUEUE_OFF_CODE:
                    self._clip_try_quotes = {}
                return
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
