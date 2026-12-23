"""The old-data warning of «Tu semana» and «Revisar publicación» (m-25042561): the rule's two
new questions, the words and the state, without a database."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from qualify_api.business_info import stale
from qualify_api.business_info.stale import StalePiece

from . import creative_pages
from . import stale_notice as module
from .planner_vm import notice_when
from .stale_notice import (
    StaleNoticeState,
    WeekRow,
    approved_notice,
    approved_text,
    new_href,
    review_notice,
    review_text,
    week_notice,
    week_rows,
    week_text,
)

_T = UUID("a0000000-0000-4000-8000-000000000001")


def _piece(
    *kinds: str, where: str = "week", from_data: bool = True, at: datetime | None = None
) -> StalePiece:
    return StalePiece(uuid4(), frozenset(kinds), where, from_data, at)


def test_each_piece_counts_once_and_both_questions_use_one_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    later = _piece("hours", "contact", at=datetime(2026, 12, 25, tzinfo=UTC))
    sooner = _piece("payment", at=datetime(2026, 12, 24, tzinfo=UTC))
    pending = _piece("payment", where="pending")
    found = [later, sooner, pending]
    asked: list[dict[str, Any]] = []

    def drafts(_t: UUID, _b: UUID, **kwargs: Any) -> list[StalePiece]:
        asked.append(kwargs)
        return found

    monkeypatch.setattr(stale, "_stale_drafts", drafts)
    assert stale.stale_scheduled(_T, _T) == [sooner, later]
    assert asked[-1] == {"scheduled_only": True}
    assert stale.stale_piece(_T, _T, pending.draft_id) == pending
    assert asked[-1] == {"only": pending.draft_id}
    assert stale.stale_piece(_T, _T, uuid4()) is None
    counts = stale.stale_pieces(_T, _T)
    assert counts.payment.total == 2 and counts.hours.week == 1


def test_the_review_says_what_is_old_and_where_to_make_a_new_one() -> None:
    web = _piece("website")
    assert review_text(web) == (
        "La imagen muestra tu página web anterior. Si la apruebas, sale así. Puedes crear una "
        "nueva con los datos de hoy y descartar esta."
    )
    assert new_href(web) == "/create/datos/contacto"
    assert new_href(_piece("location")) == "/create/datos/ubicacion"
    assert new_href(_piece("products")) == "/create/datos/menu"
    two = _piece("hours", "payment")
    assert review_text(two).startswith("La imagen muestra datos que ya cambiaste.")
    assert new_href(two) == "/create/datos"
    ai = _piece("hours", from_data=False)
    assert review_text(ai) == "La imagen muestra tu horario anterior. Si la apruebas, sale así."
    assert new_href(ai) == ""


def test_the_week_says_how_many_and_lists_them_in_the_business_zone() -> None:
    assert week_text(0) == ""
    assert week_text(1) == (
        "1 publicación programada muestra datos que ya cambiaste. Revísala antes de que salga."
    )
    assert week_text(2) == (
        "2 publicaciones programadas muestran datos que ya cambiaste. Revísalas antes de que "
        "salgan."
    )
    today = date(2026, 12, 23)
    assert notice_when(datetime(2026, 12, 24, 19), today) == "jueves 24, 7 p. m."
    assert notice_when(datetime(2027, 1, 1, 9, 30), today) == "viernes 1 de enero, 9:30 a. m."
    piece = _piece("hours", at=datetime(2026, 12, 25, 0, tzinfo=UTC))
    [row] = week_rows([piece], ZoneInfo("America/Bogota"))
    assert row.text.startswith("Tu horario · jueves 24") and row.text.endswith("7 p. m.")
    assert row.href == f"/drafts/{piece.draft_id}"


async def test_the_state_warns_and_says_nothing_with_the_style_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def tenant(_self: Any) -> UUID:
        return _T

    reads: list[str] = []
    rows = [WeekRow("a", "/drafts/1"), WeekRow("b", "/drafts/2")]
    draft_id = str(uuid4())
    monkeypatch.setattr(StaleNoticeState, "_tenant", tenant)
    monkeypatch.setattr(module, "scheduled_rows", lambda _t: reads.append("week") or rows)
    monkeypatch.setattr(module, "piece_of", lambda _t, _d: reads.append("piece") or _piece("hours"))
    monkeypatch.setattr(StaleNoticeState, "draft_id", draft_id, raising=False)
    state = StaleNoticeState(_reflex_internal_init=True)

    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    await StaleNoticeState.load_week.fn(state)
    await StaleNoticeState.load_piece.fn(state)
    assert state.week_notice.startswith("2 publicaciones") and state.piece_id == draft_id
    assert state.piece_href == "/create/datos/horario"
    StaleNoticeState.toggle_list.fn(state)
    assert state.listed

    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    await StaleNoticeState.load_week.fn(state)
    await StaleNoticeState.load_piece.fn(state)
    assert state.week_notice == "" and state.piece_text == "" and not state.listed
    assert reads == ["week", "piece"]


def test_the_components_say_their_words() -> None:
    page = str(week_notice()) + str(review_notice()) + str(approved_notice())
    for words in ("Ver cuáles", "Ocultar", "Ver publicación", "Crear una nueva"):
        assert json.dumps(words)[1:-1] in page, words


def test_an_approved_or_scheduled_piece_says_what_can_still_be_done() -> None:
    assert approved_text(_piece("hours", where="approved")) == (
        "La imagen muestra tu horario anterior. Si la publicas, sale así. Puedes crear una "
        "nueva con los datos de hoy y descartar esta en Aprobados."
    )
    assert approved_text(_piece("hours", where="week")) == (
        "La imagen muestra tu horario anterior. Está programada y va a salir así. Puedes "
        "crear una nueva con los datos de hoy y cancelar esta en Tu semana."
    )
    ai = _piece("hours", "payment", where="week", from_data=False)
    assert approved_text(ai) == (
        "La imagen muestra datos que ya cambiaste. Está programada y va a salir así. Si no la "
        "quieres así, cancélala en Tu semana."
    )
    assert approved_text(_piece("hours", where="approved", from_data=False)) == (
        "La imagen muestra tu horario anterior. Si la publicas, sale así. Si no la quieres "
        "así, descártala en Aprobados."
    )


def test_one_notice_at_a_time_above_the_campaign_or_before_the_decision() -> None:
    before, after = str(review_notice()), str(approved_notice())
    assert '=== "generated"' in before and "piece_approved_text" not in before
    assert '=== "approved"' in after and '=== "staged"' in after
    assert '=== "generated"' not in after and "piece_approved_text" in after
    assert "published" not in before + after
    page = str(creative_pages._single_piece_detail())
    first, second = page.index("piece_approved_text"), page.rindex("piece_text_rx")
    assert first < page.index("Campa\\u00f1a") < second


@pytest.mark.parametrize("where", ["approved", "week", None])
async def test_the_state_keeps_the_later_words_only_for_an_old_piece(
    monkeypatch: pytest.MonkeyPatch, where: str | None
) -> None:
    async def tenant(_self: Any) -> UUID:
        return _T

    piece = _piece("hours", where=where) if where else None  # None: published or not old
    monkeypatch.setattr(StaleNoticeState, "_tenant", tenant)
    monkeypatch.setattr(module, "piece_of", lambda _t, _d: piece)
    monkeypatch.setattr(StaleNoticeState, "draft_id", str(uuid4()), raising=False)
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    state = StaleNoticeState(_reflex_internal_init=True)
    await StaleNoticeState.load_piece.fn(state)
    assert state.piece_approved_text == (approved_text(piece) if piece else "")
    assert bool(state.piece_text) is bool(piece)
