"""Reflex state of the «new message» sound (m-25192045, épica m-25192035 nivel 1).

No loop of its own: it rides the menu's pending heartbeat (`PendingState`, one hidden
`rx.moment` of 30 s in the sidebar plus a read on every screen's mount, throttled to one
read per 20 s per tab). When that heartbeat reads the counts it also calls `check`, which
runs one indexed query (`qualify_api.attention.latest_inbound`) and, when a customer
wrote since the last read, yields the browser call that plays the sound.

Everything here is backend-only (underscore vars): the browser never receives the
marker, only the one-off `ring` call. Strictly per tenant: the marker remembers whose
chats it saw, a read for another business than the session's is dropped, and a business
switch primes again in silence. `AuthState.logout` resets every state, this one with them.
"""

from __future__ import annotations

import asyncio
import logging
import time
from uuid import UUID

import reflex as rx

from .message_sound_provider import read_latest_inbound
from .message_sound_vm import SoundMarker, next_marker, ring_script, to_ms

logger = logging.getLogger(__name__)


class MessageSoundState(rx.State):
    _tenant: str = ""
    _latest_ms: int | None = None
    _primed: bool = False

    def _marker(self) -> SoundMarker:
        return SoundMarker(tenant=self._tenant, latest_ms=self._latest_ms, primed=self._primed)

    def _remember(self, marker: SoundMarker) -> None:
        self._tenant = marker.tenant
        self._latest_ms = marker.latest_ms
        self._primed = marker.primed


async def check(state: rx.State, tenant_id: UUID) -> rx.event.EventSpec | None:
    """One read for `tenant_id`, from inside a background event of another state that is
    NOT holding its lock. Returns the call that sounds, or None. Never raises: the sound
    is a hint, a failed read only skips this beat."""
    try:
        latest = await asyncio.to_thread(read_latest_inbound, tenant_id)
    except Exception as exc:  # noqa: BLE001 — a hint, never an error on screen
        logger.warning("new message sound read failed: %s", type(exc).__name__)
        return None
    from .auth_state import AuthState

    async with state:
        auth = await state.get_state(AuthState)
        if str(auth.session_tenant_id or "") != str(tenant_id):
            return None  # a logout or a business switch raced this read
        sound = await state.get_state(MessageSoundState)
        now_ms = int(time.time() * 1000)
        marker, ring = next_marker(sound._marker(), str(tenant_id), to_ms(latest), now_ms)
        sound._remember(marker)
    if not ring or marker.latest_ms is None:
        return None
    return rx.call_script(ring_script(marker.tenant, marker.latest_ms, now_ms))


__all__ = ["MessageSoundState", "check"]
