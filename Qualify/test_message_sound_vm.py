"""The rules of the «new message» sound (m-25192045): when one read sounds, once."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from qualify_api.attention.latest_inbound import FRESH_WINDOW

from .message_sound_ui import CHIME_CSS, SCRIPT_SRC
from .message_sound_vm import (
    FRESH_MS,
    SoundMarker,
    next_marker,
    ring_script,
    to_ms,
)

T_A = "11111111-1111-4111-8111-111111111111"
T_B = "22222222-2222-4222-8222-222222222222"
NOW = 1_800_000_000_000


def _primed(latest: int | None, tenant: str = T_A) -> SoundMarker:
    return SoundMarker(tenant=tenant, latest_ms=latest, primed=True)


def test_fresh_window_matches_the_backend_bound() -> None:
    assert FRESH_MS == int(FRESH_WINDOW.total_seconds() * 1000)


def test_first_read_only_takes_note_of_existing_messages() -> None:
    marker, ring = next_marker(SoundMarker(), T_A, NOW - 1_000, NOW)
    assert ring is False
    assert marker == _primed(NOW - 1_000)


def test_first_read_with_no_recent_message_primes_too() -> None:
    marker, ring = next_marker(SoundMarker(), T_A, None, NOW)
    assert (marker, ring) == (_primed(None), False)


def test_a_newer_customer_message_sounds_once() -> None:
    marker, ring = next_marker(_primed(NOW - 60_000), T_A, NOW - 2_000, NOW)
    assert ring is True
    assert marker.latest_ms == NOW - 2_000
    # the next beat sees the same instant: silence
    again, ring_again = next_marker(marker, T_A, NOW - 2_000, NOW + 30_000)
    assert ring_again is False
    assert again == marker


def test_first_message_after_a_quiet_start_sounds() -> None:
    _, ring = next_marker(_primed(None), T_A, NOW - 500, NOW)
    assert ring is True


def test_several_messages_between_two_reads_sound_once() -> None:
    # Three customers wrote within the beat: the read only sees the newest instant.
    marker, ring = next_marker(_primed(NOW - 90_000), T_A, NOW - 1_000, NOW)
    assert ring is True
    _, second = next_marker(marker, T_A, NOW - 1_000, NOW + 30_000)
    assert second is False


def test_an_older_or_vanished_instant_never_sounds() -> None:
    base = _primed(NOW - 10_000)
    assert next_marker(base, T_A, NOW - 20_000, NOW) == (base, False)
    assert next_marker(base, T_A, None, NOW) == (base, False)


def test_a_stale_message_moves_the_marker_without_sound() -> None:
    marker, ring = next_marker(_primed(None), T_A, NOW - FRESH_MS - 1, NOW)
    assert ring is False
    assert marker.latest_ms == NOW - FRESH_MS - 1


def test_switching_business_primes_again_in_silence() -> None:
    marker, ring = next_marker(_primed(NOW - 60_000, T_A), T_B, NOW - 1_000, NOW)
    assert ring is False
    assert marker == _primed(NOW - 1_000, T_B)


def test_no_tenant_forgets_everything() -> None:
    assert next_marker(_primed(NOW), "", NOW + 1, NOW + 2) == (SoundMarker(), False)


def test_to_ms() -> None:
    instant = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)
    assert to_ms(instant) == int(instant.timestamp() * 1000)
    assert to_ms(instant + timedelta(milliseconds=250)) == to_ms(instant) + 250
    assert to_ms(None) is None


def test_ring_script_is_a_guarded_json_call() -> None:
    script = ring_script(T_A, 123, 456)
    assert script.startswith("window.qualifyChime && window.qualifyChime.ring(")
    payload = json.loads(script[script.index("(") + 1 : -1])
    assert payload == {"t": T_A, "at": 123, "now": 456}


def test_notice_shows_only_when_on_and_locked() -> None:
    assert ".q-chime-notice, " in CHIME_CSS  # hidden by default
    assert 'html[data-chime-pref="on"][data-chime-audio="locked"] .q-chime-notice' in CHIME_CSS
    assert SCRIPT_SRC == "/message-sound.js"
