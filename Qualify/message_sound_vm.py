"""Pure rules and copy of the «new message» sound (m-25192045, épica m-25192035 nivel 1).

**When it sounds.** The menu's pending heartbeat (`PendingState`, every 30 s on every
screen of the logged-in app) also reads the newest customer message Qualify STORED in a
WhatsApp or Instagram Direct chat (`qualify_api.attention.latest_inbound`): its storage
instant and its id, a total order. `next_marker` compares it with the last one this tab
saw:

- the first read after the tab's state is born, or after the business changed, only
  takes note (primes) — messages that already existed never sound;
- a later mark sounds ONCE, however many messages were stored together;
- a mark stored longer ago than `FRESH_MS` never sounds (a tab back from a long
  disconnection does not replay the past);
- the same or an earlier mark never sounds.

The browser keeps two more guards (`assets/message-sound.js`): a message stored before
the page loaded (a reload) is ignored, and two tabs of the same browser sound it once.

Nothing here touches the database or the browser: tested in `test_message_sound_vm.py`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Final

#: Mirrors `qualify_api.attention.latest_inbound.FRESH_WINDOW` (3 min), in milliseconds.
FRESH_MS: Final = 3 * 60 * 1000

#: A stored customer message: (storage instant in microseconds, message id).
Mark = tuple[int, str]


@dataclass(frozen=True)
class SoundMarker:
    """What one tab remembers: whose chats, and the latest customer message it saw."""

    tenant: str = ""
    latest: Mark | None = None
    primed: bool = False


def to_us(instant: datetime) -> int:
    """Microseconds since the epoch, exact (no float rounding)."""
    delta = instant - datetime(1970, 1, 1, tzinfo=instant.tzinfo)
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def next_marker(
    previous: SoundMarker, tenant: str, latest: Mark | None, now_ms: int
) -> tuple[SoundMarker, bool]:
    """The marker after one read, and whether this read must sound."""
    if not tenant:
        return SoundMarker(), False
    if not previous.primed or previous.tenant != tenant:
        return SoundMarker(tenant=tenant, latest=latest, primed=True), False
    if latest is None:
        return previous, False
    if previous.latest is not None and latest <= previous.latest:
        return previous, False
    marker = SoundMarker(tenant=tenant, latest=latest, primed=True)
    return marker, now_ms - latest[0] // 1000 <= FRESH_MS


def ring_script(tenant: str, stored_ms: int, now_ms: int) -> str:
    """The browser call that plays the sound (a no-op until the script has loaded)."""
    payload = json.dumps({"t": tenant, "at": stored_ms, "now": now_ms})
    return f"window.qualifyChime && window.qualifyChime.ring({payload})"


ENABLE_SCRIPT: Final = "window.qualifyChime && window.qualifyChime.enable()"
MUTE_SCRIPT: Final = "window.qualifyChime && window.qualifyChime.mute()"
LATER_SCRIPT: Final = "window.qualifyChime && window.qualifyChime.later()"
TEST_SCRIPT: Final = "window.qualifyChime && window.qualifyChime.test()"

# --- Copy (qualify-copy-es) -----------------------------------------------------------

NOTICE_TEXT: Final = "Para oír cuando un cliente te escribe, activa el sonido."
ENABLE_LABEL: Final = "Activar sonido"
MUTE_LABEL: Final = "Silenciar"
LATER_LABEL: Final = "Ahora no"
TEST_LABEL: Final = "Probar sonido"

SETTINGS_TITLE: Final = "Sonido de mensajes nuevos"
SETTINGS_DESCRIPTION: Final = (
    "Suena un aviso corto cuando un cliente te escribe por WhatsApp o Instagram, "
    "en cualquier pantalla de Qualify mientras la tengas abierta. "
    "Puede tardar hasta medio minuto en sonar."
)
STATUS_READY: Final = "Activado"
STATUS_OFF: Final = "Silenciado"
STATUS_LOCKED: Final = "Falta tu permiso"
STATUS_NONE: Final = "No disponible"
HINT_LOCKED: Final = (
    "Tu navegador aún no tiene permiso para sonar. "
    "Toca «Activar sonido» y escucharás un aviso de prueba."
)
HINT_OFF: Final = "No sonará nada cuando te escriban. Puedes activarlo cuando quieras."
HINT_NONE: Final = "Este navegador no puede sonar avisos. Prueba con otro navegador."
HINT_DEVICE: Final = (
    "Se guarda solo en este navegador. Con la pantalla bloqueada o Qualify cerrado no suena."
)
