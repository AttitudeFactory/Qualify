"""`callout` with a tone that arrives as data (m-25464047)."""

from __future__ import annotations

import reflex as rx

from Qualify.creators_page import toned_callout
from Qualify.ui import callout


class _NoteProbe(rx.State):
    message: str = ""
    tone: str = "info"


_IS_EMPTY = 'message_rx_state_?.valueOf?.() === ""'


def _branches(**props) -> dict[str, str]:
    """tone -> rendered callout of each branch of the match; "default" for the fallback."""
    [rendered] = callout(_NoteProbe.message, _NoteProbe.tone, **props).render()["children"]
    cases = {
        str(conditions[0]).strip('"'): str(branch) for conditions, branch in rendered["match_cases"]
    }
    return cases | {"default": str(rendered["default"])}


def test_each_tone_has_its_own_callout() -> None:
    branches = _branches()
    colors = {"ok": "grass", "warn": "amber", "error": "tomato", "info": "blue"}
    icons = {"ok": "LucideCheck", "warn": "TriangleAlert", "error": "TriangleAlert"}
    assert set(branches) == {*colors, "default"}
    for tone, color in colors.items():
        assert f'color:"{color}"' in branches[tone]
        assert icons.get(tone, "LucideInfo") in branches[tone]
    assert 'color:"gray"' in branches["default"] and "LucideInfo" in branches["default"]


def test_only_error_is_an_alert() -> None:
    for tone, branch in _branches().items():
        role = "alert" if tone == "error" else "status"
        assert f'role:"{role}"' in branch


def test_props_icon_and_live_are_kept_in_every_branch() -> None:
    for branch in _branches(id="note", tab_index=-1).values():
        assert '"note"' in branch and "tabIndex:-1" in branch
    for branch in _branches(icon="clock", live=False).values():
        assert "LucideClock" in branch and "role:" not in branch


def test_hide_empty_draws_nothing_while_the_message_is_empty() -> None:
    for tone in ("warn", _NoteProbe.tone):
        hidden = str(callout(_NoteProbe.message, tone, hide_empty=True))
        assert _IS_EMPTY in hidden and hidden.endswith("(jsx(Fragment,{},))))")
    assert _IS_EMPTY not in str(callout(_NoteProbe.message, "warn"))


def test_a_str_message_is_never_hidden() -> None:
    assert str(callout("hola", "ok", hide_empty=True)) == str(callout("hola", "ok"))


def test_the_creators_unknown_tone_is_an_error() -> None:
    [cond] = toned_callout(_NoteProbe.message, _NoteProbe.tone).render()["children"]
    test = cond["cond_state"]
    assert '"warn"' in test and '"info"' in test
    assert 'role:"alert"' not in str(cond["true_value"]["children"][0]["match_cases"][1])
    assert str(cond["false_value"]["children"][0]) == str(
        callout(_NoteProbe.message, "error").render()
    )
