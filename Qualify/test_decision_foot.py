"""CONS-18 (m-25418622): the review of a publication keeps «Aprobar» in view: its buttons are
a foot mounted only while there is a decision and nothing is being edited, the body follows the
order of the decision, and the old words are gone (docs/design-system.md §11.12-h)."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import SQLAlchemyError

from . import creative_pages
from . import creative_state as state_module
from .creative_state import APPROVED_NEXT_ID, CreativeState
from .creative_vm import APPROVE_VERSION_LABEL
from .test_action_error_visible import _scripts
from .test_creative_state import _DRAFT_UUID, _approvable_state, _approved_vm, _gallery_with
from .test_one_filled_button_guard import _buttons, _filled


def _text(component: object) -> str:
    return str(component.render()).encode().decode("unicode_escape")  # type: ignore[attr-defined]


def test_the_foot_is_not_mounted_while_anything_is_edited() -> None:
    foot = str(creative_pages._decision_foot())
    mounted = foot[: foot.index("q-decision-foot")]
    for fact in (
        "detail_loading",
        "detail_error",
        "shot_video",
        "can_approve",
        "is_drafting",
        "is_failed",
        "show_approved_next",
        "edit_mode",
        "editing_",
        "panel_part",
    ):
        assert fact in mounted, fact


def test_the_page_mounts_the_foot_after_its_body() -> None:
    page = str(creative_pages.draft_detail_index())
    assert page.rfind("q-decision-foot") > page.rfind("q-page-body")


def test_the_body_follows_the_order_of_the_decision() -> None:
    body = _text(creative_pages._single_piece_detail())
    order = [
        body.rfind("q-rv-review-grid"),
        body.rfind("contact_sheet"),
        body.rfind("pasa al aprobar"),
        body.rfind("campaign_state"),
        body.rfind("tiktok-borrador"),
    ]
    assert -1 not in order and order == sorted(order), order


def test_the_decision_card_has_no_button_of_its_own() -> None:
    card = creative_pages._decision_bar_or_nothing()
    assert not [
        b
        for b in _buttons(card.render())
        if "approve_selected" in str(b) or ".ask_reject" in str(b)
    ]
    foot = creative_pages._decision_buttons()
    assert len(_filled(foot)) == 1
    rendered = _text(foot)
    assert "aria-live" in rendered and creative_pages.APPROVE_OFF_IMAGE_TEXT in rendered
    assert creative_pages.APPROVE_OFF_RULES in rendered


def test_the_old_words_are_not_on_the_screen() -> None:
    screen = _text(creative_pages._single_piece_detail()) + _text(
        creative_pages._decision_buttons()
    )
    for word in ("Regenerar", "Gancho", "gancho", "Variante "):
        assert word not in screen, word


def test_the_foot_takes_the_bottom_bars_place_on_a_phone() -> None:
    assets = Path(creative_pages.__file__).parent.parent / "assets"
    css = (assets / "qualify.css").read_text(encoding="utf-8")
    assert ".q-ground:has(.q-step-slot > .q-decision-foot) .q-bottom-bar { display: none; }" in css
    assert "--q-bottom-bar-h: 140px" in css
    for sheet in assets.glob("*.css"):
        assert ".q-decide-" not in sheet.read_text(encoding="utf-8"), sheet.name


def test_a_reason_does_not_bring_back_the_step_foots_columns() -> None:
    """`.q-step-foot:has(…)` outranks `.q-step-foot.q-decision-foot`: every `:has` rule of
    the decision foot sets its own columns."""
    css = (Path(creative_pages.__file__).parent.parent / "assets" / "qualify.css").read_text(
        encoding="utf-8"
    )
    selector = ".q-step-foot.q-decision-foot:has(> .q-step-reason:not(:empty))"
    rules = [part.split("}")[0] for part in css.split(selector)[1:]]
    assert len(rules) == 3
    assert "grid-template-columns: minmax(0, 1fr) auto;" in rules[0]
    assert "row-gap: 8px;" in rules[0]
    for narrow in rules[1:]:
        assert "grid-template-columns: minmax(0, 1fr);" in narrow


def _css_rules() -> list[tuple[list[str], str]]:
    """Each innermost rule of qualify.css: its selector list and its body."""
    css = (Path(creative_pages.__file__).parent.parent / "assets" / "qualify.css").read_text(
        encoding="utf-8"
    )
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [
        # Split on the list's commas only, not on those inside `:has(a, b)`.
        ([m.strip() for m in re.split(r",(?![^()]*\))", selectors)], body)
        for selectors, body in re.findall(r"([^{};]+)\{([^{}]*)\}", css)
    ]


def test_no_selector_list_of_the_step_foot_reaches_the_decision_foot() -> None:
    """The export's minifier merges a list into one `:is()`, which takes the specificity of
    its strongest selector: a step foot list with a `:has` then beats the decision foot's
    rules, only in production. So a list that lays out the step foot excludes it by name."""
    lists = [
        selectors
        for selectors, body in _css_rules()
        if len(selectors) > 1
        and "grid-template" in body
        and any(".q-step-foot" in m for m in selectors)
    ]
    assert lists
    for selectors in lists:
        for member in selectors:
            assert ":where(:not(.q-decision-foot))" in member, member


def test_a_stacked_quiet_action_is_as_wide_as_its_words_need() -> None:
    """Equal halves left «Pedir otra versión» with no padding on a phone."""
    bodies = [body for selectors, body in _css_rules() if selectors == [".q-decision-actions > *"]]
    assert len(bodies) == 2
    for body in bodies:
        assert "flex: 1 1 auto;" in body


def test_the_foots_line_says_what_approving_uses_and_the_saved_version() -> None:
    line = str(creative_pages._foot_line()).encode().decode("unicode_escape")
    for part in (
        "approve_videos_line",
        creative_pages.PREVIOUS_VERSION_PREFIX,
        creative_pages.PREVIOUS_VERSION_ONLY_LINE,
        creative_pages.APPROVE_OFF_NO_SECONDS,
        creative_pages.APPROVE_OFF_RULES,
        creative_pages.APPROVE_OFF_RULES_SAVED,
    ):
        assert part in line, part


def test_the_card_explains_approving_only_when_it_can_be_approved() -> None:
    card = _text(creative_pages._decision_bar_or_nothing())
    assert "pasa al aprobar" in card
    assert card.count("can_approve") >= 4  # the title, the subtitle and the sentence


@pytest.mark.parametrize(
    ("versions", "texts", "says"),
    [
        ((), 1, ""),
        ((), 2, "Aprobarás Texto 1"),
        (("Versión 2",), 1, "Aprobarás Versión 2"),
        (("Versión 2",), 2, "Aprobarás Versión 2 · Texto 1"),
    ],
)
def test_the_approval_names_the_text_only_when_there_are_several(
    versions: tuple[str, ...], texts: int, says: str
) -> None:
    variants = [SimpleNamespace(label=f"Texto {n + 1}") for n in range(texts)]
    state = SimpleNamespace(
        draft=SimpleNamespace(
            versions=[SimpleNamespace(version_id="v", label=label) for label in versions],
            viewed_version_id="v",
            variants=variants,
        ),
        selected_variant=variants[0],
    )
    fget = CreativeState.computed_vars["selected_approval_label"]._fget
    assert fget(state) == says


def test_approving_a_saved_version_is_named_as_such() -> None:
    fget = CreativeState.computed_vars["approve_label"]._fget
    draft = SimpleNamespace(viewing_previous_version=True, video_draft=SimpleNamespace(state=""))
    assert fget(SimpleNamespace(draft=draft)) == APPROVE_VERSION_LABEL


async def test_approving_brings_the_approved_card_into_view(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _approvable_state(monkeypatch)
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: _DRAFT_UUID)
    monkeypatch.setattr(state_module, "approve_draft", lambda *_: _approved_vm(state.draft))
    monkeypatch.setattr(state_module, "load_gallery", lambda _: _gallery_with(schedulable=True))
    events = [event async for event in CreativeState.approve_selected.fn(state)]
    [script] = _scripts([state_module._reveal_approved_next()])
    assert script in _scripts(events)
    assert "preventScroll" in script and "scrollIntoView" not in script
    for card in (creative_pages._approved_schedule_next(), creative_pages._approved_tiktok_next()):
        assert "tabIndex:-1" in str(card) and APPROVED_NEXT_ID in str(card)


async def test_a_failed_read_leaves_nothing_of_the_previous_piece_in_the_foot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _approvable_state(monkeypatch)
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: None)

    async def context(self) -> str:
        return "same"

    monkeypatch.setattr(CreativeState, "_edit_login_context", context)
    state.approve_videos_text = state.approve_videos_line = "Usa 10 de tus 40 segundos de video."
    state.approve_videos_short = True
    [_ async for _ in CreativeState.load_draft.fn(state)]
    assert state.detail_error  # the foot is not mounted with it
    assert state.approve_videos_text == state.approve_videos_line == ""
    assert state.approve_videos_short is False


@pytest.mark.parametrize("error", [ValueError("x"), SQLAlchemyError("x")])
async def test_a_refused_approval_does_not_move_to_the_approved_card(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    state = _approvable_state(monkeypatch)
    monkeypatch.setattr(CreativeState, "_route_draft_id", lambda self: _DRAFT_UUID)

    def refuse(*_: object) -> None:
        raise error

    monkeypatch.setattr(state_module, "approve_draft", refuse)
    events = [event async for event in CreativeState.approve_selected.fn(state)]
    assert state.action_error
    assert APPROVED_NEXT_ID not in "".join(_scripts(events))
