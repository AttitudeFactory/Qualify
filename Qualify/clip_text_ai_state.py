"""m-25367364: the state of «Mejorar con IA» on the words of a Clip.

The logic is a MIXIN; `ClipTextAiState` is the state the screens use. It is listed in
`auth_state.business_state_classes()`: the cards hold the business's texts and a logout or a
business switch must clear them.

Nothing here stores anything: choosing a version only hands its text to the screen's own
handler (`_write`). Every tap brings the field's live text, and what the owner typed that the
card had not seen yet is never written over. One card per text (`slot`), so a text
never shows another's versions. A tap is one request (`busy` + token); an answer that
arrives after the owner typed is dropped (their text wins). Spending only happens in
`ask`, and the server caps it (`qualify_api.creative.clip_text_ai`)."""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from functools import partial
from typing import Any, Final
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.creative.clip_text_ai import (
    REFUSAL_TEXT,
    TEXT_BUDGET_CAP,
    TEXT_BUSINESS_DAILY_CAP,
    TEXT_DAILY_CAP,
    TEXT_NOTHING_TO_USE,
    TEXT_SUGGESTION_UNAVAILABLE,
    ClipTextRefused,
)

from . import clip_text_ai_vm as vm
from . import inbox_provider
from .auth_state import AuthState
from .clip_made_edit_state import focus_script
from .connections_provider import acting_user_id
from .creative_provider import clip_text_on, default_brand_id, suggest_clip_text
from .creative_state import CreativeState
from .tenant import tenant_uuid

logger = logging.getLogger(__name__)

SUGGEST_TIMEOUT_SECONDS: Final = 60
NO_SESSION_TEXT: Final = "Tu sesión se cerró. Vuelve a entrar para seguir."

#: The requests this process is really running: a `busy` card left by a restarted server
#: does not lock its button for ever.
_RUNNING: set[str] = set()


def trigger_id(field_id: str) -> str:
    return f"{field_id}-ai"


def title_id(field_id: str) -> str:
    return f"{field_id}-ai-title"


def _focus_answer_script(field_id: str) -> str:
    """After an answer, put the keyboard back on the card (the versions, else its button),
    unless the owner is already somewhere else."""
    ids = [title_id(field_id), trigger_id(field_id)]
    return (
        "setTimeout(() => { const now = document.activeElement;"
        f" const card = document.getElementById('{ids[0]}')"
        f" || document.getElementById('{ids[1]}');"
        f" if (card && (!now || now === document.body || now.id === '{ids[1]}'))"
        " { card.focus(); } }, 60)"
    )


def _uuid_or_none(value: str) -> UUID | None:
    try:
        return UUID(value)
    except (ValueError, TypeError, AttributeError):
        return None


class ClipTextAiMixin(rx.State, mixin=True):
    #: `QUALIFY_CLIP_TEXT_AI`, read when the card mounts; False draws nothing.
    enabled: bool = False
    cards: dict[str, vm.Card] = {}
    #: The business's daily or money cap: no text may be asked until the next session.
    business_block: str = ""
    #: The Clips whose publication text used today's suggestions, in every variant.
    capped_videos: list[str] = []
    #: Random per editing session; with the slot it names the text for the server's cap.
    _session: str = ""
    #: When what was counted today stops being true (the business's next midnight).
    _day_ends: float = 0.0

    def _new_day(self) -> None:
        """The caps are daily: past the business's midnight every card may ask again."""
        if not self._day_ends or time.time() < self._day_ends:
            return
        self._day_ends = 0.0
        self.business_block = ""
        self.capped_videos = []
        self.cards = {
            slot: dataclasses.replace(card, capped=False, left_text="", error="", announcement="")
            for slot, card in self.cards.items()
        }

    @rx.event
    def load(self) -> None:
        self.enabled = clip_text_on()
        self._new_day()
        # a restarted server left a request that nobody will answer: free its button
        self.cards = {
            slot: dataclasses.replace(card, busy=False, token="")
            if card.busy and card.token not in _RUNNING
            else card
            for slot, card in self.cards.items()
        }

    @rx.event
    def forget(self) -> None:
        """Another Clip is opened in the editor: its texts start from nothing."""
        self.cards = {}
        self.business_block = ""
        self.capped_videos = []
        self._session = ""

    def _put(self, slot: str, card: vm.Card) -> None:
        self.cards = {**self.cards, slot: card}

    @rx.event
    def sync(self, slot: str, text: str) -> None:
        """The field changed: the missing data is read again, free."""
        self._new_day()
        card = self.cards.get(slot)
        if card is not None and card.current != text:
            self._put(slot, vm.seen(dataclasses.replace(card, before=None), text))

    @rx.event
    def drop(self, slot: str) -> None:
        """The text or avatar of `slot` is gone (ids are reused): its versions go with it."""
        card = self.cards.get(slot)
        if card is None:
            return
        fresh = vm.restarted(card)
        if card.busy:
            # still paid for: no second one meanwhile, and its answer is not shown
            fresh = dataclasses.replace(fresh, busy=True, token=card.token, gone=True)
        self._put(slot, fresh)

    def _write(self, slot: str, text: str) -> Any:
        """The screen's event that puts `text` in the field of `slot`."""
        raise NotImplementedError

    def _typed_unseen(self, slot: str, card: vm.Card, text: str, button: str) -> bool:
        """Whether the tap must write nothing: the field holds something typed just before
        it (the card reads it and the owner taps again), or it is a second tap that left
        before the card's own write reached the field (ignored)."""
        if vm.same_text(card.current, text):
            return False
        if text == card.before:
            return True
        stale = vm.STALE_TEXT.format(button=button)
        card = dataclasses.replace(card, error=stale, announcement=stale)
        self._put(slot, vm.seen(card, text))
        return True

    @rx.event
    def choose(self, slot: str, index: int, text: str, saved: str = "") -> Any:
        card = self.cards.get(slot)
        if card is None or card.busy or not 0 <= index < len(card.versions):
            return None
        if self._typed_unseen(slot, card, text, vm.USE_LABEL):
            return None
        card = vm.rebased(card, text, card.about)
        version = card.versions[index].text
        card = dataclasses.replace(
            card,
            used=True,
            chosen=version,
            before=text,
            saved=saved,
            # only the publication is saved by hand; in the editor it is already in place
            announcement=vm.UNSAVED_LINE if slot.split(":")[1] == vm.CAPTION else vm.USED_LABEL,
            error=card.error if card.capped else "",
        )
        self._put(slot, vm.seen(card, version))
        return self._write(slot, version)

    @rx.event
    def undo(self, slot: str, text: str) -> Any:
        """«Volver a mi texto». The versions stay, so another can still be chosen."""
        card = self.cards.get(slot)
        if card is None or card.busy or self._typed_unseen(slot, card, text, vm.RESTORE_LABEL):
            return None
        error = card.error if card.capped else ""
        card = dataclasses.replace(card, used=False, before=text, error=error, announcement="")
        self._put(slot, vm.seen(card, card.original))
        return self._write(slot, card.original)

    @rx.event
    def close(self, slot: str, field_id: str) -> Any:
        """«Cerrar las versiones»: the list goes; the field is never touched."""
        card = self.cards.get(slot)
        if card is None or card.busy:
            return None
        error = card.error if card.capped else ""
        self._put(slot, dataclasses.replace(card, versions=[], error=error, announcement=""))
        return rx.call_script(focus_script(trigger_id(field_id)))

    async def _ids(self) -> tuple[UUID, UUID, UUID] | None:
        async with self:
            auth = await self.get_state(AuthState)
            tenant = tenant_uuid(auth.session_tenant_id) if auth.session_tenant_id else None
        if tenant is None:
            return None
        brand = await asyncio.to_thread(default_brand_id, tenant)
        user = await asyncio.to_thread(acting_user_id, tenant)
        if brand is None or user is None:
            return None
        return tenant, brand, user

    @rx.event(background=True)
    async def ask(
        self,
        slot: str,
        field_id: str,
        target: str,
        text: str,
        about: str = "",
        draft_id: str = "",
        product_id: str = "",
        seconds: float | None = None,
    ) -> AsyncIterator[Any]:
        """«Mejorar con IA» / «Escribir con IA» / «Otras versiones»."""
        token = uuid4().hex
        try:
            async with self:
                self._new_day()
                if not clip_text_on() or self.business_block:
                    return
                card = self.cards.get(slot) or vm.Card()
                if card.busy and card.token in _RUNNING:  # a double tap
                    return
                if target == vm.CAPTION and draft_id in self.capped_videos:
                    return
                _RUNNING.add(token)
                self._session = self._session or str(uuid4())
                if target == vm.CAPTION and _uuid_or_none(draft_id):
                    # one a Clip, whatever the tab or the variant: a reload never restarts its cap
                    subject = vm.subject_key(draft_id, vm.CAPTION)
                else:
                    subject = vm.subject_key(self._session, slot)
                card = vm.rebased(card, text, about)
                base = card.own if vm.holds_ai(card, text) else text
                self._put(
                    slot,
                    dataclasses.replace(
                        card,
                        busy=True,
                        token=token,
                        gone=False,  # a restart may have left the mark of a removed text
                        error="",
                        announcement=vm.THINKING,
                    ),
                )
            if target == vm.AVATAR_SCRIPT and not seconds:
                seconds = vm.AVATAR_DEFAULT_SECONDS
            suggestion: Any = None
            code, message = "", ""
            day_ends = 0.0
            try:
                ids = await self._ids()
                if ids is None:
                    message = NO_SESSION_TEXT
                else:
                    call = partial(
                        suggest_clip_text,
                        *ids,
                        subject_key=subject,
                        request_key=token,  # one key a tap: the server never pays twice for it
                        target=target,
                        text=base,
                        about=about,
                        product_id=_uuid_or_none(product_id),
                        draft_id=_uuid_or_none(draft_id),
                        seconds=seconds,
                    )
                    zone = await asyncio.to_thread(inbox_provider.tenant_zone, ids[0])
                    day_ends = vm.next_midnight(datetime.now(UTC), zone)
                    suggestion = await asyncio.wait_for(
                        asyncio.to_thread(call), timeout=SUGGEST_TIMEOUT_SECONDS
                    )
            except ClipTextRefused as exc:
                logger.info("clip text suggestion refused: %s", exc.code)
                code, message = exc.code, exc.owner_message
            except Exception as exc:  # noqa: BLE001 — a timeout, the network, the database
                logger.warning("clip text suggestion failed: %s", type(exc).__name__)
                message = REFUSAL_TEXT[TEXT_SUGGESTION_UNAVAILABLE]
            async with self:
                # inside the lock: a `load` in between would take the request for a lost one
                _RUNNING.discard(token)
                card = self.cards.get(slot)
                if card is None or card.token != token:  # logged out or another Clip
                    return
                card = dataclasses.replace(card, busy=False, token="")
                self._day_ends = day_ends or self._day_ends
                if suggestion is None:
                    if code in (TEXT_BUSINESS_DAILY_CAP, TEXT_BUDGET_CAP):
                        self.business_block = message
                    error = message
                    if target == vm.CAPTION and code == TEXT_NOTHING_TO_USE:
                        message = error = vm.CAPTION_EMPTY_TEXT
                    elif code == TEXT_NOTHING_TO_USE:
                        message = error = vm.EDITOR_EMPTY_TEXT
                    elif target == vm.CAPTION and code == TEXT_DAILY_CAP:
                        # said once, for every variant of the Clip
                        message, error = vm.CAPTION_CAP_TEXT, ""
                        self._close_video(slot)
                    self._put(
                        slot,
                        dataclasses.replace(
                            card,
                            capped=card.capped or (code == TEXT_DAILY_CAP and target != vm.CAPTION),
                            # the failed tap may have been counted: an old number would lie
                            left_text="",
                            error=error,
                            announcement=message,
                        ),
                    )
                else:
                    self._answered(slot, card, suggestion, target, text)
                if card.gone:  # its text was removed meanwhile: only the count stays
                    self._put(slot, vm.restarted(self.cards[slot]))
                    return
            yield rx.call_script(_focus_answer_script(field_id))
        finally:  # cancelled anywhere, the lock's wait included
            _RUNNING.discard(token)

    def _close_video(self, slot: str) -> None:
        video = slot.split(":", 1)[0]  # a caption card's `editor_key` is its Clip
        if video not in self.capped_videos:
            self.capped_videos = [*self.capped_videos, video]

    def _answered(self, slot: str, card: vm.Card, suggestion: Any, target: str, text: str) -> None:
        """Write an answer on its card. `text`: what the field held at the tap."""
        caption = target == vm.CAPTION
        where = " para este texto" if suggestion.subject_cap_binds else ""
        if caption:
            left = vm.left_line(suggestion.left_today)
        else:  # nothing left: the server's own words
            left = vm.left_line(suggestion.left_today, where) or suggestion.left_today_text
        if suggestion.left_today <= 0:
            if not suggestion.subject_cap_binds:
                self.business_block = suggestion.left_today_text
            elif caption:
                self._close_video(slot)
            else:
                card = dataclasses.replace(card, capped=True)
        card = dataclasses.replace(card, left_text=left)
        if not vm.same_text(card.current, text):  # typed meanwhile: their words win
            button = vm.AGAIN_LABEL if card.versions else vm.button_label(card.current)
            stale = vm.STALE_TEXT.format(button=button)
            self._put(slot, dataclasses.replace(card, error=stale, announcement=stale))
            return
        versions = vm.versions_of(suggestion, target, card.facts, card.about)
        ready = vm.ready_line(len(versions))
        card = dataclasses.replace(
            card,
            versions=versions,
            announcement=ready,
            prompt_version=suggestion.prompt_version,
            model_id=suggestion.model_id,
        )
        self._put(slot, vm.seen(card, card.current))


class ClipTextAiState(ClipTextAiMixin, rx.State):
    """The cards of «Mejorar con IA» in this tab."""

    def _write(self, slot: str, text: str) -> Any:
        editor_key, target, element = slot.split(":", 2)
        if target == vm.CAPTION:
            return CreativeState.use_suggested_caption(text, editor_key, element)
        card = self.cards[slot]
        # «Volver a mi texto» (`used` off) takes the mark away with the version
        mark = (
            [card.prompt_version, card.model_id, card.facts, card.about]
            if card.used
            else ["", "", "", ""]
        )
        if target == vm.AVATAR_SCRIPT:
            return CreativeState.use_suggested_clip_script(element, text, card.used, *mark)
        return CreativeState.use_suggested_clip_text(element, text, card.used, *mark)
