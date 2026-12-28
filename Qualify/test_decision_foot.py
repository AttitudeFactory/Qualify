"""CONS-18 (m-25418622): the review of a publication keeps «Aprobar» in view: its buttons are
a foot mounted only while there is a decision and nothing is being edited, the body follows the
order of the decision, and the old words are gone (docs/design-system.md §11.12-h)."""

from __future__ import annotations

from pathlib import Path

from . import creative_pages
from .test_one_filled_button_guard import _buttons, _filled


def _text(component: object) -> str:
    return str(component.render()).encode().decode("unicode_escape")  # type: ignore[attr-defined]


def test_the_foot_is_not_mounted_while_anything_is_edited() -> None:
    foot = str(creative_pages._decision_foot())
    mounted = foot[: foot.index("q-decision-foot")]
    for fact in (
        "detail_loading",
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
        body.rfind("hacemos con esta"),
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
    css = (Path(creative_pages.__file__).parent.parent / "assets" / "qualify.css").read_text(
        encoding="utf-8"
    )
    assert ".q-ground:has(.q-step-slot > .q-decision-foot) .q-bottom-bar { display: none; }" in css
    assert "--q-bottom-bar-h: 140px" in css and ".q-decide-" not in css
