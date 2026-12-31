"""m-24854496: Claude misses 1 of 3 complaints and invents some (SENT-HAIKU-001), so a person
never reads a negative label, count or filter without «no fiable», reads «sin certeza» on a
positive or neutral of low confidence, and is never told that there are no complaints."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import reflex as rx
from qualify_api.sentiment.repository import AnalyzedComment

from Qualify import components, inbox_page, inbox_provider
from Qualify.inbox_state import InboxState
from Qualify.replies_vm import build_draft_vm
from Qualify.state import DashboardState
from Qualify.test_replies_vm import _record as _draft_record
from Qualify.ui import NEGATIVE_TOTAL_HINT, TONE_NOTICE, sentiment_badge


def _comment(label: str | None, score: float | None, uncertain: bool) -> AnalyzedComment:
    return AnalyzedComment(
        message_id=uuid4(),
        source_id="c-1",
        text="Muy rico todo",
        author_username="cliente_demo",
        posted_at=datetime(2026, 12, 1, tzinfo=UTC),
        external_thread_id="media-1",
        label=label,
        score=score,
        uncertain=uncertain,
    )


@pytest.mark.parametrize(
    ("label", "score", "uncertain"),
    [("POS", 0.55, True), ("NEU", 0.69, True), ("POS", 0.9, False), ("NEG", 0.3, False)],
)
def test_a_comment_carries_whether_its_tone_is_sure(
    label: str, score: float, uncertain: bool
) -> None:
    vm = inbox_provider._to_comment_vm(_comment(label, score, uncertain))

    assert (vm.sentiment_label, vm.sentiment_uncertain) == (label, uncertain)


def test_a_reply_carries_whether_the_tone_it_answers_is_sure() -> None:
    from zoneinfo import ZoneInfo

    record = _draft_record()
    zone = ZoneInfo("UTC")

    assert build_draft_vm(record, zone=zone).sentiment_uncertain is False
    unsure = replace(record, sentiment_uncertain=True)
    assert build_draft_vm(unsure, zone=zone).sentiment_uncertain is True


def _text(component: rx.Component) -> str:
    """What the component compiles to, with its accents readable."""
    escaped = str(component.render()).replace("\\\\u", "\\u")
    return re.sub(r"\\u([0-9a-f]{4})", lambda m: chr(int(m[1], 16)), escaped)


def test_the_badge_marks_every_negative_and_every_unsure_label() -> None:
    sure = _text(sentiment_badge(rx.Var.create("POS")))
    unsure = _text(sentiment_badge(rx.Var.create("POS"), rx.Var.create(True)))

    assert "Negativa · no fiable" in sure
    assert not re.search(r"Negativa(?! · no fiable)", sure)
    assert "Positiva · sin certeza" in unsure and "Neutra · sin certeza" in unsure


def test_no_negative_figure_or_filter_shows_without_the_notice() -> None:
    summary = _text(inbox_page._global_summary_widget())
    detail = _text(inbox_page._reel_detail_view())
    mentions = _text(components.stats_row())

    assert NEGATIVE_TOTAL_HINT in summary and TONE_NOTICE in summary
    assert "Negativos · no fiable" in detail and TONE_NOTICE in detail
    assert NEGATIVE_TOTAL_HINT in mentions and TONE_NOTICE in mentions
    assert "Negativa · no fiable" in _text(components._sentiment_select())


def test_the_notice_says_a_zero_is_not_the_truth() -> None:
    assert TONE_NOTICE == (
        "La IA pone el tono y falla con las quejas: se le escapan algunas y marca otras que no "
        "lo son. Aunque diga 0, puede haber quejas: lee los textos. Los totales incluyen las "
        "que dicen «sin certeza»."
    )
    assert NEGATIVE_TOTAL_HINT == "No fiable: puede haber más"


def test_an_empty_list_of_negatives_sends_the_person_to_read_the_rest() -> None:
    comments = _text(inbox_page._thread_comments_empty_state())
    mentions = _text(components._no_results_state())

    assert "La IA no marcó ninguno como negativo" in comments
    assert "Puede haber quejas que no vio. Lee los demás para estar seguro." in comments
    assert "La IA no marcó ninguna como negativa" in mentions
    assert "Puede haber quejas que no vio. Lee las demás para estar seguro." in mentions
    # With other filters on, only the ones on screen are known to be free of negatives.
    assert "Ninguno marcado como negativo con estos filtros" in comments
    assert "Ninguna marcada como negativa con estos filtros" in mentions
    # Any other filter keeps its own words.
    assert "Sin comentarios para este filtro" in comments
    assert "Ninguna mención coincide con estos filtros" in mentions


def test_the_plain_empty_text_needs_the_tone_to_be_the_only_filter() -> None:
    comments: Any = InboxState(_reflex_internal_init=True)
    assert not comments.only_tone_filter
    comments.sentiment_filter = "NEG"
    assert comments.only_tone_filter
    comments.search_query = "  "
    assert comments.only_tone_filter
    comments.search_query = "frío"
    assert not comments.only_tone_filter
    comments.search_query, comments.intent_filter = "", "buy"
    assert not comments.only_tone_filter

    for name, value in (
        ("account_filter", "@a"),
        ("origin_filter", "Comentario"),
        ("search_query", "frío"),
    ):
        mentions: Any = DashboardState(_reflex_internal_init=True)
        assert not mentions.has_filters
        mentions.sentiment_filter = "Negativa"
        assert mentions.only_tone_filter and mentions.has_filters
        setattr(mentions, name, value)
        assert not mentions.only_tone_filter and mentions.has_filters


def test_the_tone_menus_have_targets_a_thumb_can_hit() -> None:
    assert "q-tap-phone" in _text(components._sentiment_select())
    assert _text(inbox_page._sentiment_filter_chips()).count("var(--q-tap)") >= 3  # every chip


def test_no_screen_says_there_are_no_complaints() -> None:
    sources = [p for p in Path(__file__).parent.rglob("*.py") if not p.name.startswith("test_")]
    said = re.compile(r"(no hay|sin|ninguna|cero|0) (quejas?|negativ[oa]s?)", re.IGNORECASE)

    assert sources
    assert [p.name for p in sources if said.search(p.read_text(encoding="utf-8"))] == []
