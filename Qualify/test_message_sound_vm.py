"""The rules of the «new message» sound (m-25192045): when one read sounds, once."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from qualify_api.attention.latest_inbound import FRESH_WINDOW

from .message_sound_ui import CHIME_CSS, SCRIPT_SRC
from .message_sound_vm import (
    FRESH_MS,
    HINT_LOCKED,
    SETTINGS_DESCRIPTION,
    SoundMarker,
    next_marker,
    ring_script,
    to_us,
)

T_A = "11111111-1111-4111-8111-111111111111"
T_B = "22222222-2222-4222-8222-222222222222"
NOW_MS = 1_800_000_000_000
ID_1 = "00000000-0000-4000-8000-000000000001"
ID_2 = "00000000-0000-4000-8000-000000000002"


def _mark(ms_ago: int, message_id: str = ID_1) -> tuple[int, str]:
    return ((NOW_MS - ms_ago) * 1000, message_id)


def _primed(latest: tuple[int, str] | None, tenant: str = T_A) -> SoundMarker:
    return SoundMarker(tenant=tenant, latest=latest, primed=True)


def test_fresh_window_matches_the_backend_bound() -> None:
    assert FRESH_MS == int(FRESH_WINDOW.total_seconds() * 1000)


def test_first_read_only_takes_note_of_existing_messages() -> None:
    marker, ring = next_marker(SoundMarker(), T_A, _mark(1_000), NOW_MS)
    assert ring is False
    assert marker == _primed(_mark(1_000))


def test_first_read_with_no_recent_message_primes_too() -> None:
    assert next_marker(SoundMarker(), T_A, None, NOW_MS) == (_primed(None), False)


def test_a_later_stored_message_sounds_once() -> None:
    marker, ring = next_marker(_primed(_mark(60_000)), T_A, _mark(2_000), NOW_MS)
    assert ring is True
    again, ring_again = next_marker(marker, T_A, _mark(2_000), NOW_MS + 30_000)
    assert ring_again is False
    assert again == marker


def test_first_message_after_a_quiet_start_sounds() -> None:
    assert next_marker(_primed(None), T_A, _mark(500), NOW_MS)[1] is True


def test_same_storage_instant_another_chat_still_sounds() -> None:
    # Two chats stored in the same microsecond: the id tells them apart.
    marker, ring = next_marker(_primed(_mark(5_000, ID_1)), T_A, _mark(5_000, ID_2), NOW_MS)
    assert ring is True
    assert marker.latest == _mark(5_000, ID_2)


def test_an_earlier_or_vanished_mark_never_sounds() -> None:
    base = _primed(_mark(10_000))
    assert next_marker(base, T_A, _mark(20_000), NOW_MS) == (base, False)
    assert next_marker(base, T_A, None, NOW_MS) == (base, False)


def test_a_stale_mark_moves_the_marker_without_sound() -> None:
    marker, ring = next_marker(_primed(None), T_A, _mark(FRESH_MS + 1), NOW_MS)
    assert ring is False
    assert marker.latest == _mark(FRESH_MS + 1)


def test_switching_business_primes_again_in_silence() -> None:
    marker, ring = next_marker(_primed(_mark(60_000), T_A), T_B, _mark(1_000), NOW_MS)
    assert ring is False
    assert marker == _primed(_mark(1_000), T_B)


def test_no_tenant_forgets_everything() -> None:
    assert next_marker(_primed(_mark(0)), "", _mark(0), NOW_MS) == (SoundMarker(), False)


def test_to_us_is_exact() -> None:
    instant = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)
    assert to_us(instant) == int(instant.timestamp()) * 1_000_000
    assert to_us(instant + timedelta(microseconds=7)) == to_us(instant) + 7


def test_ring_script_is_a_guarded_json_call() -> None:
    script = ring_script(T_A, 123, 456)
    assert script.startswith("window.qualifyChime && window.qualifyChime.ring(")
    payload = json.loads(script[script.index("(") + 1 : -1])
    assert payload == {"t": T_A, "at": 123, "now": 456}


def test_notice_shows_only_when_on_locked_and_not_put_off() -> None:
    assert ".q-chime-notice, " in CHIME_CSS  # hidden by default
    assert (
        'html[data-chime-pref="on"][data-chime-audio="locked"]:not([data-chime-later])'
        " .q-chime-notice" in CHIME_CSS
    )
    assert SCRIPT_SRC == "/message-sound.js"


def test_notice_goes_above_a_visible_foot() -> None:
    # m-25463538: on a computer the card covered the main button of a wizard's foot.
    css = " ".join(CHIME_CSS.split())
    foot = ".q-step-slot:not(.q-step-frame-off *)"
    lifted = f"body:has({foot}) .q-chime-notice {{ --q-chime-lift:"
    sheet = (
        "@media (min-width: 641px) and (max-width: 899.98px), "
        "(min-width: 900px) and (max-width: 1279.98px) and (hover: none) {"
    )
    assert f"@media (min-width: 641px) {{ {lifted} 12.5rem; }} }}" in css
    assert f"@media (min-width: 1200px) {{ {lifted} 8rem; }} }}" in css
    # the sheet's rules live in the stylesheet: CHIME_CSS is inlined in every shell
    sheet_css = " ".join(
        (Path(__file__).parents[1] / "assets" / "qualify.css").read_text("utf-8").split()
    )
    assert (
        f"{sheet} body:has(.q-work {foot}) .q-chime-notice {{ --q-chime-lift: 16rem; }}"
        in sheet_css
    )
    open_sheet = (
        f'body:has(.q-work > .q-assist[data-sheet="true"]):has({foot}) .q-chime-notice '
        "{ --q-chime-lift: 1.25rem; }"
    )
    assert open_sheet in sheet_css
    # a short window keeps the card on screen
    assert "bottom: min(var(--q-chime-lift, 1.25rem), calc(100dvh - 8rem));" in css


def test_copy_from_the_ux_review() -> None:
    assert SETTINGS_DESCRIPTION.endswith("Puede tardar hasta medio minuto en sonar.")
    assert HINT_LOCKED.startswith("Tu navegador aún no tiene permiso para sonar.")
