"""«Por aprobar»: a Clip waiting for its avatars (m-25112921, `docs/contrato-avatar-primer-crear.md`
§1.2 and §1.6). Deivid: after «Crear» the owner comes here; the Clip's card says how its
avatars go (`clip_wait`'s `owner_text`), «Necesita tu atención» when one failed, with
«Intentar de nuevo» (`retry_block`) and «Quitar avatar» (`remove_block`).

- ONE poll (`watch`, background), only while the list is on screen: mounted with the
  publications' grid, stopped by `leave` (unmount) — a token keeps a single loop per
  client, an older one exits at its next tick. Reads run off the event loop
  (`asyncio.to_thread`); they are free (`clip_wait` reads rows through `tenant_session`).
- **Both avatar switches off** (`QUALIFY_CLIP_AVATAR_PRESENTER` / `_ANIMATED`, read as the
  server reads them): no avatar can exist, so nothing is read — the watcher is not mounted
  (`avatar_on`), `watch` returns before any read, `clip_avatar_day` and `clip_waits` are
  never called and nothing is polled.
- «Intentar de nuevo» spends one vista previa and one of today's avatars. No confirmation
  window (Deivid, D5): the button says its cost beside it («Usa 1 vista previa (te quedan
  12) y 1 de tus 3 avatares de hoy.»). With no vista previa left, today's cap spent or the
  generation queue off it is `aria-disabled`, says why on screen, and a tap never reaches
  the server (`retry_off`). `busy_block` is the in-flight guard: two taps charge once.
- The vistas previas are read with today's count when a watch starts (every action starts
  one), when an avatar fails (its vista previa came back) and when the owner taps a button
  that is off only for them (`retry_locked` False): the number read may be old — never per
  tick. That tap only reads and announces the cost (or why it is
  still off); the next one acts.
- **Stop rule** (§1.2): it reads every `POLL_SECONDS` (3 s) while some card is
  `waiting_blocks` or `assembling`; `block_failed` (only the owner's tap or the 72 h change
  it), `ready` and `failed` stop it. Also stopped past `POLL_MAX_SECONDS`, after
  `POLL_MAX_FAILURES` failed reads in a row, or when the business changed. While a paid video
  is recovered (m-25419940) it reads once a minute up to `PREVIEW_POLL_MAX_SECONDS`; any stop
  drops «sigue en camino».
- When a Clip leaves the wait (ready or failed) the screen says so as a piece that lands
  in the generator does (`creative_state.landing_events`) and the grid is read again.
- The grid's ids are its own drafting videos (`GalleryState.posts`); a screen of one Clip
  («Crear publicación»'s result, `/drafts/{id}`) names it (`watch_clip`): a UUID, read only
  while that screen still shows it; the server answers None for a Clip of another business
  (RLS). Same loop, same rules.
- **One notice per landing**, keyed by (Clip, revision) (`_claim_landing`): how it ended
  and its words are worked out in one place, `CreativeState` — the piece's live poll says
  it, else `announce_landing` (asked for by this list, by `wake_clip_poll` or by
  `load_draft`, whoever sees the end). This state only says «an avatar failed».
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import reflex as rx

from . import clip_avatar_vm
from .auth_state import AuthState
from .creative_provider import (
    PREVIEW_POLL_MAX_SECONDS,
    PREVIEW_POLL_SECONDS,
    acting_user_id,
    clip_avatar_day,
    clip_avatar_kinds,
    clip_queue_on,
    clip_retry_previews,
    clip_waits,
    remove_clip_avatar,
    retry_clip_avatar,
)
from .creative_vm import PREVIEW_RECOVERING_TEXT
from .planner_vm import VIEW_POSTS
from .tenant import tenant_uuid

logger = logging.getLogger(__name__)

POLL_SECONDS = clip_avatar_vm.POLL_SECONDS
#: The screen stays open this long at most before the poll lets go (it starts again on
#: the next visit or tap).
POLL_MAX_SECONDS = 2 * 60 * 60
POLL_MAX_FAILURES = 5
#: A card that came back unreadable this many times in a row is no longer read again.
POLL_MAX_UNREAD = 5
#: The cards of «Por aprobar» that may be a Clip waiting for its avatars.
_WAITING_CARD = "drafting"
#: The ids of each avatar's «Intentar de nuevo» and of the line that says why it is off
#: or what it costs (`aria-describedby`).
RETRY_ID_PREFIX = "q-retry-"
#: The box's state badge: the focus lands on it after «Intentar de nuevo» / «Quitar».
STATE_ID_PREFIX = "q-clip-wait-state-"
#: `clip_parts_wait_state.STATUS_ID` (that module reads this screen's state: no import).
PARTS_STATUS_ID = "q-clip-parts-status"
#: The states of a Clip that waits for its avatars.
AVATAR_WAITING = ("waiting_blocks", "block_failed")
RETRY_NOTE_ID_PREFIX = "q-retry-note-"
REMOVE_NOTE_ID_PREFIX = "q-remove-note-"
REMOVE_ID_PREFIX = "q-remove-"
#: The states a Clip arrives at that the screen says (a notice + the browser's).
LANDED_STATES = ("ready", "failed", "block_failed")


def waiting_ids(posts: list[Any]) -> list[str]:
    """The grid's videos still being made: the only cards that may wait for avatars."""
    return [
        str(getattr(p, "post_id", "") or "")
        for p in posts
        if getattr(p, "card_state", "") == _WAITING_CARD and getattr(p, "kind", "") == "video"
    ]


def landed(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """The Clips that were waiting (`waiting_blocks` / `assembling`) and now are `ready`,
    `failed` or `block_failed` (an avatar failed: it needs the owner) — said once, when it
    changes: the next read finds the Clip already out of the wait."""
    return [
        clip
        for clip, state in after.items()
        if state in LANDED_STATES and before.get(clip) in clip_avatar_vm.POLLING_STATES
    ]


async def _say(state: Any, text: str) -> None:
    """Write the polite live region (`state` is the background task's own handle): emptied
    first, in its own update, so the same words twice are announced twice."""
    async with state:
        state.announcement = ""
    await asyncio.sleep(0.05)
    async with state:
        state.announcement = text


def _recovering(card: dict[str, str]) -> bool:
    return card.get("text") == PREVIEW_RECOVERING_TEXT


class ClipWaitState(rx.State):
    #: By Clip id: `clip_avatar_vm.wait_card` (state, label, tone, text, attention, until).
    cards: dict[str, dict[str, str]] = {}
    #: Every avatar of those Clips (`clip_avatar_vm.block_row`), with its `clip_id`.
    blocks: list[dict[str, str]] = []
    #: The avatar whose action runs («Un momento…»).
    busy_block: str = ""
    #: The ONE polite live region: the last change.
    announcement: str = ""
    #: Today's avatars, read with the cards (`avatar_daily_left`): «Intentar de nuevo»
    #: counts as one (P1) and is off once none is left. -1 = not read.
    day_left: int = -1
    day_cap: int = clip_avatar_vm.server.AVATAR_DAILY_CAP
    #: The month's vistas previas (None = no quota or unread).
    _previews: clip_avatar_vm.Previews | None = None
    #: The generation queue's switch (`queue_on_or_off`): off, `retry_block` refuses.
    queue_on: bool = True
    #: The last refusal of an action, by avatar: shown in its row (besides the toast) until
    #: the owner acts on that avatar again or it leaves the card.
    refusals: dict[str, str] = {}
    #: One loop per client: a new `watch` (or `leave`) writes a new token — a uuid, never
    #: a counter that a fresh state would start again at the same number.
    _token: str = ""
    #: The Clip whose action just went through: the focus moves once a watch other than
    #: the one then running (`_focus_old`) has read it again.
    _focus_after: str = ""
    _focus_old: str = ""
    _states: dict[str, str] = {}
    #: Clips whose last read failed: the poll keeps going for them — until one fails
    #: `POLL_MAX_UNREAD` times in a row (`_misses`).
    _unread: list[str] = []
    _misses: dict[str, int] = {}
    #: The Clip the running watch follows ("" = the grid's, «Por aprobar»).
    _target: str = ""
    #: «clip:revision» seen being made and not said yet, and those already said.
    _awaited: list[str] = []
    _said: list[str] = []

    async def _ids(self) -> tuple[UUID | None, list[str]]:
        """The session's business and the grid's waiting videos (caller holds the lock)."""
        from .gallery_state import GalleryState  # noqa: PLC0415 — it renders this state

        auth = await self.get_state(AuthState)
        gallery = await self.get_state(GalleryState)
        return tenant_uuid(auth.session_tenant_id), waiting_ids(list(gallery.posts))

    def _path(self) -> str:
        return self.router.url.path.rstrip("/")

    async def _watched(self, target: str) -> tuple[UUID | None, list[str]]:
        """The session's business and what to read (caller holds the lock): the grid's
        videos, or `target` while its screen still shows it (else nothing)."""
        if not target:
            return await self._ids()
        from .creative_state import CreativeState  # noqa: PLC0415 — it imports this state

        auth = await self.get_state(AuthState)
        creative = await self.get_state(CreativeState)
        path = self._path()
        shown = path == f"/drafts/{target}" or (
            path == "/create" and creative.gen_draft_id == target
        )
        return tenant_uuid(auth.session_tenant_id), [target] if shown else []

    def _state_of(self, clip_id: str) -> str:
        """The Clip's wait as last read ("" = not read, or no avatars)."""
        return self.cards.get(clip_id, {}).get("state", "")

    def _await_landing(self, clip_id: str, revision: int) -> None:
        """This version of the Clip is being made: its end is news (a stale read of one
        already said changes nothing)."""
        key = f"{clip_id}:{revision}"
        if key not in self._said and key not in self._awaited:
            self._awaited = [*self._awaited, key]

    def _is_awaited(self, clip_id: str, revision: int) -> bool:
        return f"{clip_id}:{revision}" in self._awaited

    def _claim_landing(self, clip_id: str, revision: int) -> bool:
        """True for the first one to say how this version of the Clip landed."""
        key = f"{clip_id}:{revision}"
        if key in self._said:
            return False
        self._said = [*self._said, key]
        self._awaited = [k for k in self._awaited if k != key]
        return True

    def _knows(self, clip_id: str) -> bool:
        """Whether this Clip's avatar wait was seen in this session."""
        return clip_id in self.cards or any(
            key.startswith(f"{clip_id}:") for key in (*self._awaited, *self._said)
        )

    def _show(self, read: dict[str, dict[str, Any]]) -> list[str]:
        """Write the cards read — one that could not be read now (`{}`) keeps the card
        and the avatars it had; the Clips that just landed."""
        fresh = {clip: item for clip, item in read.items() if item}
        misses = {clip: self._misses.get(clip, 0) + 1 for clip, item in read.items() if not item}
        self._misses = misses
        # kept as it was; read again until it failed `POLL_MAX_UNREAD` times in a row
        self._unread = [clip for clip, count in misses.items() if count < POLL_MAX_UNREAD]
        kept = set(misses)
        states = {clip: str(item["card"]["state"]) for clip, item in fresh.items()}
        done = landed(self._states, states)
        self._states = {**self._states, **states}
        self.cards = {
            **{clip: card for clip, card in self.cards.items() if clip in kept},
            **{clip: dict(item["card"]) for clip, item in fresh.items()},
        }
        self.blocks = [
            *(b for b in self.blocks if b["clip_id"] in kept),
            *(dict(b) for item in fresh.values() for b in item["blocks"]),
        ]
        shown = {b["block_id"] for b in self.blocks}
        self.refusals = {k: v for k, v in self.refusals.items() if k in shown}
        return done

    def _polling(self) -> bool:
        if self._unread:
            return True  # a card that could not be read is read again
        return any(card.get("polls") == "1" for card in self.cards.values())

    @rx.var
    def avatar_on(self) -> bool:
        """Whether any avatar kind is on (the server's own switches). Off, nothing here
        reads or polls."""
        return any(clip_avatar_kinds().values())

    @rx.var
    def retry_off(self) -> str:
        """Why «Intentar de nuevo» is off ("" = on): the queue is off, no vista previa is
        left or today's avatars are spent. Off, a tap never reaches the server."""
        return clip_avatar_vm.retry_off_reason(
            day_left=self.day_left,
            queue_on=self.queue_on,
            cap=self.day_cap,
            previews=self._previews,
        )

    @rx.var
    def retry_locked(self) -> bool:
        """Off for something a tap cannot change (queue off, today's cap): the tap never
        leaves the browser. Off only for the vistas previas, the tap reads them again."""
        return not self.queue_on or self.day_left == 0

    @rx.var
    def retry_note(self) -> str:
        """Beside «Intentar de nuevo», on its row: what it costs (the server's numbers) —
        or, when it is off, why."""
        return self.retry_off or clip_avatar_vm.retry_cost(self.day_cap, self._previews)

    @rx.event(background=True)
    async def watch(self):
        """Read the list's waiting Clips now, then every 3 s while one is being made
        (§1.2)."""
        async for event in self._follow(""):
            yield event

    @rx.event(background=True)
    async def watch_clip(self, clip_id: str):
        """The same watch over the ONE Clip a screen shows."""
        try:
            target = str(UUID(clip_id))
        except (TypeError, ValueError):
            return
        async for event in self._follow(target):
            yield event

    async def _follow(self, target: str):
        if not any(clip_avatar_kinds().values()):
            return  # both switches off: no avatar exists, nothing is read or polled
        async with self:
            tenant_id, ids = await self._watched(target)
            if target and not ids:
                return  # not on screen: the watch that is running goes on
            self._token = token = str(uuid4())
            self._target = target
        if tenant_id is None:
            return
        if ids:
            day = await asyncio.to_thread(clip_avatar_day, tenant_id)
            previews = await asyncio.to_thread(clip_retry_previews, tenant_id)
            async with self:
                if self._token != token or (await self._watched(target))[0] != tenant_id:
                    return  # another watch, or another business
                self.queue_on = clip_queue_on()
                self._previews = previews
                if day is not None:
                    self.day_left, self.day_cap = max(day[1] - day[0], 0), day[1]
        started = time.monotonic()
        recovery_since: float | None = None
        failures = 0
        while True:
            async with self:
                if self._token != token:
                    return
                now_tenant, ids = await self._watched(target)
            if now_tenant != tenant_id or (target and not ids):
                return
            try:
                read = await asyncio.to_thread(clip_waits, tenant_id, ids) if ids else {}
                failures = 0
            except Exception as exc:  # noqa: BLE001 — the cards stay as they were
                logger.warning("clip waits unreadable: %s", type(exc).__name__)
                read = None
                failures += 1
            done: list[str] = []
            arrived: list[str] = []
            failed_avatar: list[str] = []
            box_offers = False
            wake = False
            focus = ""
            avatar_done = False
            async with self:
                if self._token != token:
                    return
                if target and not (await self._watched(target))[1]:
                    return  # the screen moved on while it was read
                if read is not None:
                    before = self._states.get(target, "")
                    for clip in self._show(read):
                        state = self._states.get(clip, "")
                        done.append(state)
                        if state == "block_failed":
                            failed_avatar.append(clip)
                        elif not target:  # one Clip's screen: the wake below says it
                            arrived.append(clip)
                    wake = bool(target) and self._state_of(target) in ("ready", "failed")
                    avatar_done = (
                        before in AVATAR_WAITING
                        and self._state_of(target) not in AVATAR_WAITING
                        and self._path() == f"/drafts/{target}"
                    )
                polling = self._polling()
                if failed_avatar:
                    box_offers = self._offers_buttons(await self._in_view(target, failed_avatar))
                if self._focus_after and token != self._focus_old:
                    focus, self._focus_after = self._focus_after, ""
            if failed_avatar:
                previews = await asyncio.to_thread(clip_retry_previews, tenant_id)
                async with self:
                    if self._token != token or (await self._watched(target))[0] != tenant_id:
                        return
                    self._previews = previews
                # the toast is itself a polite live region: said once, not twice
                for event in _block_failed_events(_block_failed_text(box_offers)):
                    yield event
            if avatar_done:
                from .clip_parts_wait_state import ClipPartsWaitState  # noqa: PLC0415

                # a mixed Clip's parts list must not go on saying an avatar is missing
                yield ClipPartsWaitState.resume
            if wake or arrived:
                from .creative_state import CreativeState  # noqa: PLC0415

                if wake:
                    yield CreativeState.wake_clip_poll(target)
                for clip in arrived:
                    yield CreativeState.announce_landing(clip)
            if not target and any(state != "block_failed" for state in done):
                from .gallery_state import GalleryState  # noqa: PLC0415

                yield GalleryState.reload
            if focus:
                yield _focus_state(focus)
            wait = POLL_SECONDS
            over = False
            async with self:
                recovering = [c for c in self.cards.values() if _recovering(c)]
                if recovering:
                    # m-25419940: it may take days; only the recovery's own limit counts
                    now = time.monotonic()
                    recovery_since = now if recovery_since is None else recovery_since
                    over = now - recovery_since > PREVIEW_POLL_MAX_SECONDS
                    started = now
                    if all(_recovering(c) for c in self.cards.values() if c.get("polls") == "1"):
                        wait = PREVIEW_POLL_SECONDS
            stop = not polling or failures >= POLL_MAX_FAILURES or over
            if stop or time.monotonic() - started > POLL_MAX_SECONDS:
                async with self:
                    if self._token == token:
                        self._drop_recovering()
                return
            await asyncio.sleep(wait)

    def _drop_recovering(self) -> None:
        """Nothing reads any more: no card goes on saying its video is on its way."""
        if any(map(_recovering, self.cards.values())):  # assign only what changes
            self.cards = {
                clip: {**card, "text": clip_avatar_vm.LEARNING_LINE} if _recovering(card) else card
                for clip, card in self.cards.items()
            }

    async def _in_view(self, target: str, clips: list[str]) -> list[str]:
        """Those of `clips` whose box the state knows is on screen (the caller holds the
        lock): the grid's cards under its filters and tab, or the one Clip's screen."""
        from .creative_state import CreativeState  # noqa: PLC0415 — it imports this state

        path = self._path()
        if not target:
            from .gallery_state import GalleryState  # noqa: PLC0415 — it renders this state

            gallery = await self.get_state(GalleryState)
            if path != "/drafts" or gallery.view != VIEW_POSTS:
                return []
            cards = {p.post_id for p in gallery.visible}
            return [clip for clip in clips if clip in cards]
        creative = await self.get_state(CreativeState)
        if path == "/create":
            shown = creative.gen_draft_id == target and creative.generator_view == "result"
        else:
            draft = creative.draft
            shown = (
                path == f"/drafts/{target}"
                and draft is not None
                and draft.draft_id == target
                and draft.is_drafting
            )
        return [target] if shown and target in clips else []

    def _offers_buttons(self, clips: list[str]) -> bool:
        """Whether the box of one of these Clips shows a failed avatar with a button."""
        return any(
            b["clip_id"] in clips and b["state"] == "failed" and "1" in (b["retry"], b["remove"])
            for b in self.blocks
        )

    @rx.event
    def leave(self) -> None:
        """The list left the screen: the poll stops at its next tick."""
        self._token = str(uuid4())
        self._focus_after = ""

    async def _act(self, clip_id: str, block_id: str, retry: bool):
        async with self:
            if self.busy_block:
                return
            row = next(
                (b for b in self.blocks if b["clip_id"] == clip_id and b["block_id"] == block_id),
                None,
            )
            # only what the card on screen offers (the server checks again)
            if row is None or row["retry" if retry else "remove"] != "1":
                return
            if retry and self.retry_locked:
                return  # the button is off (cap spent / queue off) and says why: no call
            # off for the vistas previas: what was read may be old — read them again
            recheck = retry and bool(self.retry_off)
            self.busy_block = block_id  # the in-flight guard: a second tap finds it set
            self.refusals = {k: v for k, v in self.refusals.items() if k != block_id}
            cap = self.day_cap
            acted_alone = bool(self._target)
            auth = await self.get_state(AuthState)
            tenant_id = tenant_uuid(auth.session_tenant_id)
        try:
            if tenant_id is None:
                raise LookupError("no tenant")
            if recheck:
                previews = await asyncio.to_thread(clip_retry_previews, tenant_id)
                async with self:
                    auth = await self.get_state(AuthState)
                    same = tenant_uuid(auth.session_tenant_id) == tenant_id
                    if same:
                        self._previews = previews
                    # this tap only reads: nothing is made until the next one, with its
                    # cost on screen
                    self.busy_block = ""
                    note = self.retry_note
                if same:
                    await _say(self, note)  # the cost, or why it is still off
                return
            user_id = await asyncio.to_thread(acting_user_id, tenant_id)
            if user_id is None:
                raise LookupError("no user")
            action = retry_clip_avatar if retry else remove_clip_avatar
            await asyncio.to_thread(action, tenant_id, user_id, UUID(clip_id), UUID(block_id))
        except Exception as exc:  # noqa: BLE001 — the server's words, else a plain line
            logger.warning(
                "clip avatar action refused: %s", getattr(exc, "code", type(exc).__name__)
            )
            async with self:
                previews = self._previews
            renews = previews.renews if previews else ""
            words = clip_avatar_vm.action_refusal_text(exc, cap, renews)
            async with self:
                self.busy_block = ""
                if getattr(exc, "missing_previews", 0) > 0 and previews and previews.counted:
                    # none left: the button is off now and its note says so, once
                    self._previews = replace(previews, left=0)
                elif getattr(exc, "code", "") == clip_avatar_vm.server.AVATAR_DAILY_CAP_CODE:
                    # the day's avatars are spent: the button is off now and its note says
                    # so (`retry_spent`) — the same words are not kept in the row twice
                    self.day_left = 0
                else:
                    self.refusals = {**self.refusals, block_id: words}
            yield rx.toast.warning(words)  # its own live region reads it
            tapped = (RETRY_ID_PREFIX if retry else REMOVE_ID_PREFIX) + block_id
            yield _focus(tapped, STATE_ID_PREFIX + clip_id, PARTS_STATUS_ID)
            async with self:
                target = self._target  # the screen may have changed meanwhile
            yield _again(target)
            return
        await _say(self, clip_avatar_vm.RETRIED_LINE if retry else clip_avatar_vm.WAIT_REMOVED_LINE)
        async with self:
            self.busy_block = ""
            # the card offers neither button again until the next read says otherwise:
            # a late second tap finds nothing to do (and never charges twice)
            self.blocks = [
                {**b, "retry": "", "remove": ""} if b["block_id"] == block_id else b
                for b in self.blocks
            ]
            if retry:
                self.day_left = max(self.day_left - 1, 0) if self.day_left > 0 else self.day_left
                if self._previews and self._previews.left > 0:
                    used = clip_avatar_vm.create_uses(1)
                    self._previews = replace(self._previews, left=self._previews.left - used)
        async with self:
            target = self._target  # the screen may have changed meanwhile
            if await self._in_view(target, [clip_id]):  # still on screen
                self._focus_after, self._focus_old = clip_id, self._token
            on_detail = bool(target) and self._path() == f"/drafts/{target}"
        yield _again(target)
        if on_detail:
            from .clip_parts_wait_state import ClipPartsWaitState  # noqa: PLC0415

            # a mixed Clip's parts list says whether an avatar is still missing
            yield ClipPartsWaitState.resume
        if acted_alone:
            from .creative_state import CreativeState  # noqa: PLC0415

            # the Clip is being made again: the piece's poll notices it from elsewhere too
            yield CreativeState.wake_clip_poll(clip_id)

    @rx.event(background=True)
    async def retry(self, clip_id: str, block_id: str):
        """«Intentar de nuevo»: the same avatar made again (it counts for today's cap). No
        confirmation window (D5); off (cap spent / queue off), it does nothing."""
        async for event in self._act(clip_id, block_id, retry=True):
            yield event

    @rx.event(background=True)
    async def remove(self, clip_id: str, block_id: str):
        """«Quitar»: the video is made with the rest; nothing is charged for it."""
        async for event in self._act(clip_id, block_id, retry=False):
            yield event


def _again(target: str) -> Any:
    """The watch started again after an action: the list's, or that one Clip's."""
    return ClipWaitState.watch_clip(target) if target else ClipWaitState.watch


def _focus_state(clip_id: str) -> Any:
    """The keyboard goes to the box's state; a box that then leaves (a mixed Clip's
    detail, its avatar made) hands it to the parts' status line."""
    return _focus(STATE_ID_PREFIX + clip_id, PARTS_STATUS_ID)


def _focus(*ids: str) -> Any:
    """Focus the first of `ids` on screen once nothing holds the focus (the tapped button
    left); what the owner focused meanwhile keeps it."""
    return rx.call_script(
        "(function () { var frames = 0; (function go() {"
        " var held = document.activeElement;"
        " if (!held || held === document.body) {"
        f" var ids = {json.dumps(ids)};"
        " for (var i = 0; i < ids.length; i++) {"
        " var el = document.getElementById(ids[i]);"
        " if (el) { el.focus(); break; } } }"
        " if (frames++ < 300) requestAnimationFrame(go); })(); })()"
    )


def _block_failed_text(box_offers: bool) -> str:
    """The toast's and the screen reader's words for a failed avatar; with its box and
    buttons on screen they say what to tap."""
    if box_offers:
        return clip_avatar_vm.LANDED_BLOCK_FAILED_HERE
    return clip_avatar_vm.LANDED_BLOCK_FAILED


def _block_failed_events(text: str) -> list[Any]:
    """A warning toast and the browser's own notification when the tab is behind."""
    from .creative_state import _notify_js  # noqa: PLC0415

    # the browser's notice is read from another tab: it keeps naming the place
    away = _notify_js("Qualify", clip_avatar_vm.LANDED_BLOCK_FAILED)
    return [rx.toast.warning(text, duration=8000), rx.call_script(away)]
