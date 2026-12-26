"""Final-review UI: exact copy, safe returns and explicit identity-bound confirmation."""

from __future__ import annotations

from uuid import UUID

import pytest

from .creative_pages import _video_draft_notice
from .creative_vm import video_draft_vm
from .final_review_panel import final_review_panel
from .final_review_vm import (
    FinalPanelVM,
    another_version_use,
    confirmation_note,
    final_state,
    other_version_pending,
)
from .review_links import review_destination, review_href

PIECE = UUID("a0000000-0000-4000-8000-000000000001")
USER = UUID("b0000000-0000-4000-8000-000000000001")
TENANT = UUID("c0000000-0000-4000-8000-000000000001")


@pytest.mark.parametrize(
    "raw",
    [
        "https://evil.example/planner?revisar=videos",
        "//evil.example/planner?revisar=videos",
        "/planner?revisar=videos&pieza=bad",
        "/planner?revisar=videos&pieza=" + str(PIECE) + "&pieza=" + str(USER),
        "/planner?revisar=videos#confirm",
    ],
)
def test_return_refuses_external_or_ambiguous_destinations(raw: str) -> None:
    assert review_destination(raw) == ""


def test_a_review_url_that_is_not_a_review_falls_back_to_its_bare_page() -> None:
    # m-25362514: plain pages are valid return destinations; the query is dropped.
    assert review_destination("/settings?revisar=videos") == "/settings"
    assert review_destination("/planner?revisar=other") == "/planner"


def test_review_return_keeps_piece_event_and_failed_filter_only() -> None:
    assert review_destination(review_href(str(PIECE))) == review_href(str(PIECE))
    assert review_destination("/planner/?revisar=videos&pieza=" + str(PIECE)) == review_href(
        str(PIECE)
    )
    value = review_destination(
        "/planner?revisar=videos&evento=" + str(PIECE) + "&fallos=1&confirm=true"
    )
    assert "evento=" + str(PIECE) in value and "fallos=1" in value and "confirm" not in value


@pytest.mark.parametrize(
    "state,kwargs,badge,note",
    [
        (
            "final_scheduled",
            {},
            "Video final mañana",
            "Tu video final estará listo mañana temprano.",
        ),
        (
            "rendering",
            {"nightly": True, "during_night": True},
            "Video final mañana",
            "Tu video final estará listo en unas horas.",
        ),
        (
            "rendering",
            {},
            "Preparando el video final",
            "Tu video final estará listo en unos minutos. "
            "Te lo mostramos aquí para que lo confirmes.",
        ),
        (
            "final_ready",
            {},
            "Revisa el video",
            "Tu video final está listo. Míralo y confírmalo para que salga.",
        ),
        ("final", {}, "Listo para publicar", "Video confirmado."),
        (
            "failed",
            {},
            "Falta el video final",
            "No pudimos preparar el video final. "
            "Inténtalo de nuevo; no se descuentan segundos de tu mes.",
        ),
        (
            "final_ready",
            {"overdue": True, "hour": "7:00 p. m."},
            "Falta tu confirmación",
            "No salió a las 7:00 p. m. porque falta que confirmes el video.",
        ),
    ],
)
def test_exact_review_copy(state, kwargs, badge, note) -> None:
    result = final_state(state, **kwargs)
    assert result[0] == badge and result[2] == note
    for banned in ("render", "1080", "HD", "notificación"):
        assert banned not in result[0] + result[2]


def test_another_version_keeps_dates_and_says_both_counters() -> None:
    # ADR 44 F1 = (b): another version uses its own seconds when approved
    # VE-21 U3: the seconds are used when it is approved, always with their unit
    assert another_version_use(30, seconds=10) == (
        "Usa 1 vista previa y, al aprobarla, 10 segundos de video. Te quedarían 20 segundos."
    )
    assert another_version_use(11, seconds=10).endswith("Te quedaría 1 segundo.")
    assert (
        another_version_use(0, quota=40, renews="1 de noviembre")
        == "Ya usaste tus 40 segundos de video de este mes. Vuelven el 1 de noviembre."
    )
    assert another_version_use(5, seconds=10, renews="1 de noviembre") == (
        "Esta versión usa 10 segundos de video y este mes te quedan 5 segundos. "
        "Tus 40 segundos vuelven el 1 de noviembre."
    )
    assert another_version_use(25) == (
        "Usa 1 vista previa y, al aprobarla, los segundos de este video. "
        "Te quedan 25 segundos de video este mes."
    )
    stem = "Estamos creando otra versión. Cuando esté, la revisas y la apruebas."
    assert other_version_pending() == stem
    assert (
        other_version_pending(dates=1, day="jueves 30", hour="7:00 p. m.")
        == stem
        + " Sigue programada para el jueves 30 a las 7:00 p. m.: "
        "si no la confirmas antes, no se publica."
    )
    assert (
        other_version_pending(dates=1, today=True, hour="7:00 p. m.")
        == stem
        + " Sigue programada para hoy a las 7:00 p. m.: si no la confirmas antes, no se publica."
    )
    assert (
        other_version_pending(dates=2)
        == stem
        + " Sigue programada en las 2 fechas que elegiste: si no la confirmas antes, no se publica."
    )


def test_confirmation_message_is_piece_wide() -> None:
    assert confirmation_note(dates=0) == "Confirmado. Ahora elige cuándo sale."
    assert (
        confirmation_note(dates=1, day="jueves 30", hour="7:00 p. m.")
        == "Confirmado. Sale el jueves 30 a las 7:00 p. m."
    )
    assert confirmation_note(dates=2) == "Confirmado. Sale en las 2 fechas que elegiste."
    assert video_draft_vm("final_scheduled", None).rendering is False
    assert video_draft_vm("final_ready", None).can_review_final


async def test_open_only_reads_manifest_and_confirm_uses_that_exact_manifest(monkeypatch) -> None:
    from qualify_api.creative.final_review import FinalIdentity

    from . import final_review_state as module
    from .final_review_state import FinalReviewState

    async def ids(self):
        return TENANT, USER

    monkeypatch.setattr(FinalReviewState, "_identity", ids)
    expected = (FinalIdentity(PIECE, "t/tenant/video.mp4", "abc", 1),)
    panel = FinalPanelVM(
        piece_id=str(PIECE),
        state="final_ready",
        can_confirm=True,
        confirmed_note="Confirmado. Ahora elige cuándo sale.",
    )
    monkeypatch.setattr(module, "load_final_panel", lambda *a, **k: (panel, expected))
    calls = []
    monkeypatch.setattr(module, "confirm_review", lambda *args: calls.append(args))
    state = FinalReviewState()
    await FinalReviewState.open_piece.fn(state, str(PIECE))
    assert calls == []  # navigation never confirms
    assert state._manifest is expected
    await FinalReviewState.confirm.fn(state)
    assert calls == [(TENANT, PIECE, USER, expected)]
    assert state.success == panel.confirmed_note
    FinalReviewState.close.fn(state)
    assert state._manifest == () and not state.open


def test_only_panel_exposes_confirmation_and_mobile_targets() -> None:
    rendered = str(final_review_panel())
    assert "confirm_label" in rendered and "44px" in rendered
    assert "confirm" not in str(_video_draft_notice()).lower() or "FinalReviewState" not in str(
        _video_draft_notice()
    )


def test_home_counts_union_avoids_under_count_and_duplicates() -> None:
    from qualify_api.home import HomeCounts

    from .home_vm import build_home_vm

    # A failed late piece has its own card; only a ready piece asks for confirmation.
    cards = build_home_vm(
        HomeCounts(videos_to_confirm=1, videos_late=0, videos_ready_late=0, finals_failed=1)
    ).today
    review = next(card for card in cards if card.key == "final-review")
    assert review.count == 1
    assert review.label == "1 video listo para revisar"
    failed = next(card for card in cards if card.key == "final-failed")
    assert failed.count == 1
    assert failed.label == "1 video final no se pudo preparar"
    cards = build_home_vm(HomeCounts(videos_to_confirm=2, videos_late=1, videos_ready_late=1)).today
    assert next(card for card in cards if card.key == "final-review").count == 2


async def _ids(self: object) -> tuple[UUID, UUID]:
    return TENANT, USER


@pytest.mark.parametrize(
    ("status", "block", "clip_state", "verdict", "offered", "asked"),
    [
        ("approved", "failed", None, True, True, True),
        ("approved", "clip_final_failed", None, True, True, True),
        ("approved", "clip_final_pending", "failed", True, True, True),
        ("approved", "failed", None, False, False, True),  # dated, on its way…: the server
        ("approved", "final_ready", None, True, False, False),
        ("approved", "clip_final_pending", "rendering", True, False, False),
        ("rejected", "failed", None, True, False, False),
    ],
)
def test_discard_is_offered_on_the_card_rule_and_asked_only_after_a_failed_final(
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    block: str,
    clip_state: str | None,
    verdict: bool,
    offered: bool,
    asked: bool,
) -> None:
    from types import SimpleNamespace

    from . import final_review_provider as provider

    calls: list[list[UUID]] = []

    def read(*, tenant_id: UUID, draft_ids: list[UUID]) -> frozenset[UUID]:
        calls.append(draft_ids)
        return frozenset(draft_ids) if verdict else frozenset()

    monkeypatch.setattr(provider, "failed_final_discardable", read)
    clip = None if clip_state is None else SimpleNamespace(state=clip_state)
    params = [{"draft": {"status": block}}]
    assert provider._can_discard(TENANT, PIECE, status, params, clip) is offered
    assert calls == ([[PIECE]] if asked else [])


def test_a_failed_read_offers_no_discard(monkeypatch: pytest.MonkeyPatch) -> None:
    from . import final_review_provider as provider

    def broken(**_kw: object) -> frozenset[UUID]:
        raise RuntimeError("down")

    monkeypatch.setattr(provider, "failed_final_discardable", broken)
    params = [{"draft": {"status": "failed"}}]
    assert provider._can_discard(TENANT, PIECE, "approved", params, None) is False


def _panel(**kw: object) -> FinalPanelVM:
    values: dict[str, object] = {
        "piece_id": str(PIECE),
        "title": "Promo",
        "state": "failed",
        "badge": "Falta el video final",
        "can_discard": True,
        "next_count": 2,
        "next_label": "Revisar el siguiente (2 más)",
    }
    return FinalPanelVM(**{**values, **kw})


async def _open_discard(monkeypatch: pytest.MonkeyPatch, *, error: Exception | None = None):
    """A panel with its dialog open, and the calls the server receives."""
    from . import final_review_state as module

    calls: list[dict[str, object]] = []

    def discard(**kw: object) -> None:
        calls.append(kw)
        if error is not None:
            raise error

    monkeypatch.setattr(module.FinalReviewState, "_identity", _ids)
    monkeypatch.setattr(module, "acting_user_id", lambda tenant_id: USER)
    monkeypatch.setattr(module, "discard_failed_final", discard)
    monkeypatch.setattr(module, "load_final_panel", lambda *a, **k: (_panel(), ()))
    state = module.FinalReviewState()
    await module.FinalReviewState.open_piece.fn(state, str(PIECE))
    module.FinalReviewState.ask_discard.fn(state)
    assert (state.discard_id, state.discard_title) == (str(PIECE), "Promo")
    return state, calls


async def _confirm(state: object, piece: str = str(PIECE)) -> list[str]:
    from .final_review_state import FinalReviewState

    return [str(e) async for e in FinalReviewState.confirm_discard.fn(state, piece)]


async def test_discarding_leaves_only_the_way_to_the_next_video(monkeypatch) -> None:
    state, calls = await _open_discard(monkeypatch)
    events = await _confirm(state)
    assert [(c["tenant_id"], c["draft_id"], c["user_id"]) for c in calls] == [(TENANT, PIECE, USER)]
    assert state.success == "Publicación descartada." and state.error == ""
    assert state.panel == FinalPanelVM(
        title="Promo",
        state="discarded",
        date_note="",
        next_count=2,
        next_label="Revisar el siguiente (2 más)",
    )
    assert not state.busy and state.discard_id == ""
    assert "q-final-panel-success" in events[0]
    assert "refresh_now" in events[1] and "refresh_week" in events[2]
    assert await _confirm(state) == [] and len(calls) == 1  # a second tap does nothing


async def test_a_second_tap_while_it_runs_and_a_retry_in_flight_call_nothing(monkeypatch) -> None:
    state, calls = await _open_discard(monkeypatch)
    state.busy = True
    assert await _confirm(state) == [] and calls == []


async def test_a_dialog_left_open_over_another_piece_discards_nothing(monkeypatch) -> None:
    state, calls = await _open_discard(monkeypatch)
    state.panel = _panel(piece_id=str(USER))
    assert await _confirm(state) == [] and calls == []


@pytest.mark.parametrize("changed", [True, False])
async def test_a_refused_and_a_broken_discard_say_their_own_words(monkeypatch, changed) -> None:
    from qualify_api.creative.failed_final_discard import FailedFinalNotDiscardable

    error = FailedFinalNotDiscardable(str(PIECE)) if changed else RuntimeError("down")
    state, calls = await _open_discard(monkeypatch, error=error)
    events = await _confirm(state)
    assert len(calls) == 1
    assert state.error == (
        "Esta publicación cambió y no se descartó. Mira cómo está ahora."
        if changed
        else "No se pudo completar. Abre la publicación y vuelve a intentarlo."
    )
    assert state.success == "" and not state.busy
    assert state.panel.piece_id == str(PIECE)
    assert len(events) == 1 and "q-final-panel-discard" in events[0]


async def test_a_read_in_flight_does_not_overwrite_the_discard(monkeypatch) -> None:
    import asyncio
    import threading

    from . import final_review_state as module

    state, _calls = await _open_discard(monkeypatch)
    started, release = threading.Event(), threading.Event()

    def slow(*_a: object, **_k: object):
        started.set()
        release.wait(5)
        return _panel(title="Vieja"), ()

    monkeypatch.setattr(module, "load_final_panel", slow)
    reading = asyncio.create_task(module.FinalReviewState.refresh.fn(state))
    assert await asyncio.to_thread(started.wait, 5)
    await _confirm(state)
    release.set()
    await reading
    assert state.panel.state == "discarded" and state.panel.title == "Promo"
    assert state.success == "Publicación descartada." and not state.loading


async def test_next_stays_among_failed_videos_when_it_came_from_the_notice(monkeypatch) -> None:
    from types import SimpleNamespace

    from . import final_review_state as module

    reads: list[bool] = []

    def panel(_t: UUID, piece: UUID, _u: UUID, *, failed_only: bool):
        reads.append(failed_only)
        return _panel(piece_id=str(piece)), ()

    monkeypatch.setattr(module.FinalReviewState, "_identity", _ids)
    monkeypatch.setattr(module, "load_final_panel", panel)
    monkeypatch.setattr(module, "failed_candidate_ids", lambda _t: (str(PIECE), str(USER)))
    monkeypatch.setattr(module, "candidate_ids", lambda _t: (str(TENANT),))
    url = SimpleNamespace(query_parameters={})
    router = property(lambda _self: SimpleNamespace(url=url))
    monkeypatch.setattr(module.FinalReviewState, "router", router, raising=False)
    state = module.FinalReviewState()

    def came_from(query: dict[str, str]) -> None:
        url.query_parameters = query

    came_from({"revisar": "videos", "fallos": "1"})
    await module.FinalReviewState.from_route.fn(state)
    assert state.panel.piece_id == str(PIECE)
    await module.FinalReviewState.next_review.fn(state)
    assert state.panel.piece_id == str(USER) and reads == [True, True]

    module.FinalReviewState.close.fn(state)
    await module.FinalReviewState.open_piece.fn(state, str(PIECE))
    await module.FinalReviewState.next_review.fn(state)
    assert state.panel.piece_id == str(TENANT) and reads[2:] == [False, False]

    came_from({"revisar": "videos", "fallos": "1"})
    await module.FinalReviewState.from_route.fn(state)
    came_from({"revisar": "videos"})
    await module.FinalReviewState.from_route.fn(state)
    assert reads[-2:] == [True, False]


@pytest.mark.parametrize(("failed_only", "others"), [(True, 1), (False, 2)])
def test_the_panel_counts_the_list_it_walks(
    monkeypatch: pytest.MonkeyPatch, failed_only: bool, others: int
) -> None:
    from . import final_review_provider as provider

    monkeypatch.setattr(provider, "failed_candidate_ids", lambda _t: (str(PIECE), str(USER)))
    monkeypatch.setattr(provider, "candidate_ids", lambda _t: (str(PIECE), str(USER), "x"))
    assert len(provider._others(TENANT, PIECE, failed_only=failed_only)) == others


def test_the_panel_asks_with_the_shared_dialog_and_passes_the_shown_piece() -> None:
    rendered = str(final_review_panel())
    for found in ("Descartar", "can_discard", "discard_title", "var(--q-tap)"):
        assert found in rendered
    assert "confirm_discard" in rendered
    args = rendered.split("confirm_discard", 1)[1][:200]
    assert "discard_id" in args
