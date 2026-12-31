"""Final-review UI: exact copy, safe returns and explicit identity-bound confirmation."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
from qualify_api.creative import clip_final
from qualify_creative.queue_errors import CANCELLED_TEXT, FINAL_EXPIRED_TEXT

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
    assert failed.label == "Revisa 1 video final que no se pudo preparar"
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

    def discard(**kw: object) -> tuple[int, int]:
        calls.append(kw)
        if error is not None:
            raise error
        return 0, 0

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


def _gate():
    """A blocking server call: `started` once it runs, finishes on `release`."""
    import threading

    started, release = threading.Event(), threading.Event()

    def hold(*_a: object, **_k: object) -> None:
        started.set()
        release.wait(5)

    return hold, started, release


async def test_two_confirmations_at_once_discard_once(monkeypatch) -> None:
    import asyncio

    from . import final_review_state as module

    state, _calls = await _open_discard(monkeypatch)
    hold, started, release = _gate()
    calls: list[object] = []
    monkeypatch.setattr(
        module, "discard_failed_final", lambda **kw: (calls.append(kw), hold()) and (0, 0)
    )
    first = asyncio.create_task(_confirm(state))
    assert await asyncio.to_thread(started.wait, 5)
    assert state.discarding and state.busy  # the spinner is on «Descartar»
    assert await _confirm(state) == []
    release.set()
    assert await first and len(calls) == 1
    assert not state.busy and not state.discarding


async def test_a_retry_in_flight_keeps_the_discard_out(monkeypatch) -> None:
    import asyncio

    from . import final_review_state as module

    state, calls = await _open_discard(monkeypatch)
    state.panel = _panel(can_retry=True)
    hold, started, release = _gate()
    monkeypatch.setattr(module, "retry_review", hold)
    retrying = asyncio.create_task(module.FinalReviewState.retry.fn(state))
    assert await asyncio.to_thread(started.wait, 5)
    assert state.busy and not state.discarding
    assert await _confirm(state) == [] and calls == []
    release.set()
    await retrying


async def test_a_discard_confirmed_between_the_refresh_and_its_read_wins(monkeypatch) -> None:
    """The 30 s refresh passed its check and has not taken its token yet."""
    from . import final_review_state as module

    state, calls = await _open_discard(monkeypatch)
    reads: list[object] = []

    def read(*_a: object, **_k: object):
        reads.append(1)
        return _panel(title="Vieja"), ()

    monkeypatch.setattr(module, "load_final_panel", read)
    in_gap = True

    async def identity(self: object) -> tuple[UUID, UUID]:
        nonlocal in_gap
        if in_gap:  # `_read` asks who is here before it takes the token
            in_gap = False
            await _confirm(state)
        return TENANT, USER

    monkeypatch.setattr(module.FinalReviewState, "_identity", identity)
    await module.FinalReviewState.refresh.fn(state)
    assert len(calls) == 1 and reads == []
    assert state.panel.state == "discarded" and state.success == "Publicación descartada."


@pytest.mark.parametrize("now", [(USER, USER), None], ids=["another_business", "session_expired"])
async def test_a_business_or_session_change_during_the_discard_writes_nothing(
    monkeypatch, now: tuple[UUID, UUID] | None
) -> None:
    from . import final_review_state as module

    state, calls = await _open_discard(monkeypatch)
    session = {"ids": (TENANT, USER)}

    async def identity(self: object):
        return session["ids"]

    def discard(**kw: object) -> None:
        calls.append(kw)
        session["ids"] = now
        state.reset()  # what `AuthState` does with a change of session

    monkeypatch.setattr(module.FinalReviewState, "_identity", identity)
    monkeypatch.setattr(module, "discard_failed_final", discard)
    assert await _confirm(state) == []  # no focus, no refresh of the other business
    assert len(calls) == 1 and state.success == state.error == ""
    assert state.panel == FinalPanelVM() and not state.busy and not state.discarding


async def test_without_a_user_nothing_is_discarded(monkeypatch) -> None:
    from . import final_review_state as module

    state, calls = await _open_discard(monkeypatch)
    monkeypatch.setattr(module, "acting_user_id", lambda _tenant: None)
    await _confirm(state)
    assert calls == [] and not state.busy
    assert state.error == "No se pudo completar. Abre la publicación y vuelve a intentarlo."


async def test_after_the_last_failed_video_it_goes_to_the_week(monkeypatch) -> None:
    from . import final_review_state as module

    state, _calls = await _open_discard(monkeypatch)
    state.panel = _panel(next_count=0, next_label="Ver Tu semana")
    await _confirm(state)
    assert state.panel.next_label == "Ver Tu semana" and not state.panel.always_next
    monkeypatch.setattr(module, "candidate_ids", lambda _t: ())
    leaving = await module.FinalReviewState.next_review.fn(state)
    assert not state.open
    assert "searchParams.delete" in str(leaving)  # the address is left clean


async def test_a_dialog_left_open_over_another_piece_discards_nothing(monkeypatch) -> None:
    state, calls = await _open_discard(monkeypatch)
    state.panel = _panel(piece_id=str(USER))
    assert await _confirm(state) == [] and calls == []


@pytest.mark.parametrize(
    ("now", "words"),
    [
        (
            _panel(can_discard=False),  # it got a date meanwhile
            "Esta publicación cambió y no se descartó. Mira cómo está ahora.",
        ),
        (
            FinalPanelVM(title="Promo", state="discarded", note="Publicación descartada."),
            "",  # discarded in another tab: the panel says so and nothing contradicts it
        ),
    ],
    ids=["changed", "already_discarded"],
)
async def test_a_refused_discard_shows_what_is_true_now(monkeypatch, now, words: str) -> None:
    from qualify_api.creative.failed_final_discard import FailedFinalNotDiscardable

    from . import final_review_state as module

    state, calls = await _open_discard(monkeypatch, error=FailedFinalNotDiscardable(str(PIECE)))
    monkeypatch.setattr(module, "load_final_panel", lambda *a, **k: (now, ()))
    events = await _confirm(state)
    assert len(calls) == 1 and state.panel == now and state.error == words
    assert state.success == "" and not state.busy
    target = "q-final-panel-discard" if now.can_discard else "q-final-panel-notice"
    assert len(events) == 1 and target in events[0]


async def test_a_broken_discard_keeps_the_panel_and_says_the_usual_words(monkeypatch) -> None:
    state, calls = await _open_discard(monkeypatch, error=RuntimeError("down"))
    events = await _confirm(state)
    assert len(calls) == 1 and state.panel == _panel() and not state.busy
    assert state.error == "No se pudo completar. Abre la publicación y vuelve a intentarlo."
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


@pytest.mark.parametrize(
    ("current", "expected"),
    [(1, 2), (2, 3), (3, 1)],
    ids=["first", "middle", "last_wraps"],
)
async def test_the_failed_walk_goes_on_from_the_current_one(
    monkeypatch, current: int, expected: int
) -> None:
    """A dated one that cannot be discarded does not hold the walk."""
    from . import final_review_state as module

    def panel(_t: UUID, piece: UUID, _u: UUID, **_k: object):
        return _panel(piece_id=str(piece), can_discard=False), ()

    monkeypatch.setattr(module.FinalReviewState, "_identity", _ids)
    monkeypatch.setattr(module, "load_final_panel", panel)
    listed = tuple(str(UUID(int=n)) for n in (1, 2, 3))
    monkeypatch.setattr(module, "failed_candidate_ids", lambda _t: listed)
    state = module.FinalReviewState()
    await module.FinalReviewState._read(state, UUID(int=current))
    state._only_failed = True
    await module.FinalReviewState.next_review.fn(state)
    assert state.panel.piece_id == str(UUID(int=expected))
    # after a discard the panel names no piece, and the walk still goes on from it
    state.panel = FinalPanelVM(state="discarded")
    monkeypatch.setattr(
        module, "failed_candidate_ids", lambda _t: tuple(i for i in listed if i != state._at)
    )
    gone = expected
    await module.FinalReviewState.next_review.fn(state)
    assert state.panel.piece_id == str(UUID(int=gone % 3 + 1))


@pytest.mark.parametrize("failed_only", [True, False])
def test_a_discarded_piece_reloads_as_discarded(monkeypatch, failed_only: bool) -> None:
    from types import SimpleNamespace

    from . import final_review_provider as provider

    class _Session:
        def __enter__(self) -> _Session:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def get(self, *_a: object) -> object:
            return SimpleNamespace(title="Promo", status="rejected", brand_id=USER, revision=1)

        def scalars(self, _query: object) -> list[object]:
            return []

        def scalar(self, _query: object) -> None:
            return None

    monkeypatch.setattr(provider, "tenant_session", lambda _t: _Session())
    monkeypatch.setattr(provider, "production_content_service", lambda: None)
    monkeypatch.setattr(provider, "_others", lambda *_a, **_k: [str(USER)])
    panel, manifest = provider.load_final_panel(TENANT, PIECE, USER, failed_only=failed_only)
    assert panel == FinalPanelVM(
        title="Promo",
        state="discarded",
        note="Publicación descartada.",
        date_note="",
        next_count=1,
        next_label="Revisar el siguiente (1 más)",
        always_next=failed_only,
    )
    assert manifest == ()  # no «Descartar», no «Elegir día y hora», no new preview to review


EVENT = "e0000000-0000-4000-8000-000000000001"


def _planner(monkeypatch: pytest.MonkeyPatch, *, final_review: bool):
    """The real planner state on the month view, and the address its router reads."""
    from types import SimpleNamespace

    from . import planner_state

    async def tenant(_self: object) -> UUID:
        return TENANT

    url = SimpleNamespace(query_parameters={})
    router = property(lambda _self: SimpleNamespace(url=url))
    detail = planner_state.EventDetailVM(
        event_id=EVENT, post_id=str(PIECE), final_review=final_review
    )
    monkeypatch.setattr(planner_state.PlannerState, "router", router, raising=False)
    monkeypatch.setattr(planner_state.PlannerState, "_tenant", tenant)
    monkeypatch.setattr(planner_state, "event_detail", lambda *_a: detail)
    state = planner_state.PlannerState()
    state.monday_iso, state.view_mode = "2026-12-21", "month"
    return state, url


async def _open_card(state: object) -> list[object]:
    from .planner_state import PlannerState

    return [event async for event in PlannerState.open_detail.fn(state, EVENT)]


@pytest.mark.parametrize("arrived", [{}, {"ficha": EVENT}], ids=["tapped", "reloaded"])
async def test_a_card_that_opens_the_review_leaves_no_ficha_to_reopen(
    monkeypatch, arrived: dict[str, str]
) -> None:
    from . import final_review_state as module
    from .planner_state import PlannerState
    from .planner_vm import week_href

    state, url = _planner(monkeypatch, final_review=True)
    url.query_parameters = arrived
    pushed, review = await _open_card(state)
    assert "pushState" in str(pushed) and EVENT in str(pushed)
    replaced, opened = review  # in this order
    assert "replaceState" in str(replaced) and "ficha" not in str(replaced)
    assert week_href("2026-12-21", "month") in str(replaced)  # week and view are kept
    assert "open_piece" in str(opened) and str(PIECE) in str(opened)
    # closing the review goes back to that address: nothing reopens the card
    url.query_parameters = {}
    assert not state.detail_open
    assert PlannerState.restore_address.fn(state) is None and not state.detail_open
    url.query_parameters = {"ficha": EVENT}  # what it did with `ficha` left there
    assert "open_detail" in str(PlannerState.restore_address.fn(state))

    monkeypatch.setattr(module.FinalReviewState, "_identity", _ids)
    monkeypatch.setattr(module, "load_final_panel", lambda *a, **k: (_panel(), ()))
    review_state = module.FinalReviewState()
    review_state._only_failed = True
    await module.FinalReviewState.open_piece.fn(review_state, str(PIECE))
    assert not review_state._only_failed


async def test_any_other_card_keeps_its_ficha_in_the_address(monkeypatch) -> None:
    state, _url = _planner(monkeypatch, final_review=False)
    events = await _open_card(state)
    assert len(events) == 1 and "pushState" in str(events[0]) and EVENT in str(events[0])
    assert state.detail_open


async def test_two_taps_on_next_move_one_video(monkeypatch) -> None:
    import asyncio

    from . import final_review_state as module

    def panel(_t: UUID, piece: UUID, _u: UUID, **_k: object):
        return _panel(piece_id=str(piece)), ()

    monkeypatch.setattr(module.FinalReviewState, "_identity", _ids)
    monkeypatch.setattr(module, "load_final_panel", panel)
    state = module.FinalReviewState()
    await module.FinalReviewState._read(state, UUID(int=1))
    state._only_failed = True
    hold, started, release = _gate()
    reads: list[int] = []

    def listed(_tenant: UUID) -> tuple[str, ...]:
        reads.append(1)
        hold()
        return tuple(str(UUID(int=n)) for n in (1, 2, 3))

    monkeypatch.setattr(module, "failed_candidate_ids", listed)
    first = asyncio.create_task(module.FinalReviewState.next_review.fn(state))
    assert await asyncio.to_thread(started.wait, 5)
    assert state.loading
    assert await module.FinalReviewState.next_review.fn(state) is None
    release.set()
    await first
    assert state.panel.piece_id == str(UUID(int=2)) and len(reads) == 1
    assert not state.loading


async def test_a_list_that_cannot_be_read_frees_the_panel(monkeypatch) -> None:
    from . import final_review_state as module

    def broken(_tenant: UUID) -> tuple[str, ...]:
        raise RuntimeError("down")

    monkeypatch.setattr(module.FinalReviewState, "_identity", _ids)
    monkeypatch.setattr(module, "candidate_ids", broken)
    state = module.FinalReviewState()
    with pytest.raises(RuntimeError):
        await module.FinalReviewState.next_review.fn(state)
    assert not state.loading


def test_the_spinner_and_the_next_button_sit_where_the_action_is() -> None:
    rendered = str(final_review_panel())
    assert "discarding" in rendered and "always_next" in rendered
    assert rendered.index("always_next") < rendered.index("q-final-panel-discard")
    assert '["marginTop"] : "8px"' in rendered


# -- m-25406905 + m-25418564: what the panel offers for each outcome of a final ------------


def _child(status: str, **extra: object) -> dict[str, object]:
    return {"draft": {"status": status, "created_at": time.time(), **extra}}


_EXPIRED = {"error": FINAL_EXPIRED_TEXT}
_IN_DOUBT = {"failure_reason": "submission_uncertain"}
_CANCELLED = {"failure_reason": "cancelled", "error": CANCELLED_TEXT}

# (video | clip, its final or its AI part's, then what the server answers and what shows:
# retry, discard, «Crear otra publicación»). `discardable` is `failed_final_discardable`'s
# verdict for those rows (its own SQL is tested in `test_failed_final_discard_db.py`).
_OUTCOMES = {
    "video-retryable": ("video", _child("failed"), {}, True, (True, True, False)),
    "video-no-attempts": ("video", _child("failed"), {"closed": True}, True, (False, True, True)),
    "video-in-doubt": ("video", _child("failed", **_IN_DOUBT), {}, False, (False, False, False)),
    "video-cancelled": ("video", _child("failed", **_CANCELLED), {}, True, (False, True, True)),
    "video-expired": ("video", _child("failed", **_EXPIRED), {}, True, (False, True, True)),
    "video-wait": ("video", _child("rendering"), {}, False, (False, False, False)),
    "video-wait-lapsed": (
        "video",
        _child("rendering"),
        {"closed": True, "lapsed": True},
        False,
        (False, False, True),
    ),
    "video-ordered": ("video", _child("final_scheduled"), {}, False, (False, False, False)),
    "video-dated": ("video", _child("failed"), {"dated": True}, False, (True, False, False)),
    "clip-retryable": ("clip", _child("failed"), {}, True, (True, True, False)),
    "clip-no-attempts": ("clip", _child("failed"), {"closed": True}, True, (False, True, True)),
    "clip-in-doubt": ("clip", _child("failed", **_IN_DOUBT), {}, True, (False, True, True)),
    "clip-cancelled": ("clip", _child("failed", **_CANCELLED), {}, True, (False, True, True)),
    "clip-expired": ("clip", _child("failed", **_EXPIRED), {}, True, (False, True, True)),
    "clip-wait": ("clip", _child("rendering"), {}, False, (False, False, False)),
    "clip-dated": ("clip", _child("failed"), {"dated": True}, False, (True, False, False)),
}


@pytest.mark.parametrize("name", _OUTCOMES)
def test_the_panel_offers_what_the_outcome_and_the_server_allow(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    from . import creative_provider
    from . import final_review_provider as provider

    kind, final, facts, discardable, offered = _OUTCOMES[name]
    child_id = UUID(int=7)
    own = final
    if kind == "clip":
        own = {"draft": {"finish": clip_final.FINISH_CLIP_FINAL, "status": "clip_final_pending"}}
    events = []
    if facts.get("dated"):
        later = datetime.now(UTC) + timedelta(days=2)
        events = [SimpleNamespace(id=UUID(int=8), scheduled_at=later)]
    asked: list[list[UUID]] = []

    class _Session:
        def __enter__(self) -> _Session:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def get(self, _model: object, _id: UUID) -> SimpleNamespace:
            return SimpleNamespace(title="Promo", status="approved", brand_id=USER, revision=1)

        def scalars(self, query: object) -> list[object]:
            if "FROM image_assets" in str(query):
                return [SimpleNamespace(id=UUID(int=9), params=own, object_key="v.mp4")]
            return events if "FROM calendar_events" in str(query) else []

        def scalar(self, _query: object) -> SimpleNamespace:
            return SimpleNamespace(role="owner")

    def clip_view(**_kw: object) -> object:
        return clip_final.final_view(
            own["draft"],
            {child_id: (final,)},
            closed={child_id} if facts.get("closed") else (),
        )

    def read(*, tenant_id: UUID, draft_ids: list[UUID]) -> frozenset[UUID]:
        asked.append(draft_ids)
        return frozenset(draft_ids) if discardable else frozenset()

    service = SimpleNamespace(
        creations_balance=lambda **_kw: None,
        closed_final=lambda **_kw: "Ya no se puede." if facts.get("closed") else None,
        clip_final_view=clip_view,
    )
    lapsed = {"draft": {**final["draft"], "status": "failed", "final_lost": True}}
    monkeypatch.setattr(provider, "tenant_session", lambda _t: _Session())
    monkeypatch.setattr(provider, "tenant_timezone", lambda _t: "America/Bogota")
    monkeypatch.setattr(provider, "candidate_ids", lambda _t: ())
    monkeypatch.setattr(provider, "issue_view_path", lambda *_a: "/v")
    monkeypatch.setattr(
        provider,
        "shown_blocks",
        lambda *_a: {UUID(int=9): lapsed["draft"]} if facts.get("lapsed") else {},
    )
    monkeypatch.setattr(provider, "failed_final_discardable", read)
    monkeypatch.setattr(provider, "production_content_service", lambda: service)
    monkeypatch.setattr(creative_provider, "production_content_service", lambda: service)
    monkeypatch.setattr(creative_provider, "_clip_child_params", lambda *_a: [final])
    monkeypatch.setattr(creative_provider, "_ai_part_numbers", lambda *_a: [1])

    panel, _manifest = provider.load_final_panel(TENANT, PIECE, USER)

    assert (panel.can_retry, panel.can_discard, panel.create_another) == offered
    if name == "video-cancelled":  # no creation came back: a final gives seconds back
        assert panel.note == "Cancelamos tu video."
    assert not panel.can_confirm
    # never offered without the server's yes, and never left out when it says yes
    assert panel.can_discard is discardable
    assert asked in ([], [[PIECE]]) and (asked or not discardable)


@pytest.mark.parametrize("entry", ["open_piece", "from_route"])
async def test_opening_from_outside_shows_nothing_of_the_last_panel(
    monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    import asyncio
    from types import SimpleNamespace

    from . import final_review_state as module

    url = SimpleNamespace(query_parameters={"revisar": "videos", "pieza": str(PIECE)})
    router = property(lambda _self: SimpleNamespace(url=url))
    monkeypatch.setattr(module.FinalReviewState, "router", router, raising=False)
    monkeypatch.setattr(module.FinalReviewState, "_identity", _ids)
    hold, started, release = _gate()
    reads: list[object] = []
    writes: list[object] = []

    def slow(*_a: object, **_k: object):
        reads.append(1)
        hold()
        return _panel(), ()

    monkeypatch.setattr(module, "load_final_panel", slow)
    for name in ("confirm_review", "retry_review", "request_another", "discard_failed_final"):
        monkeypatch.setattr(module, name, lambda *a, **k: writes.append(1))
    state = module.FinalReviewState()
    # what the walk over the failed videos left behind
    state.panel = _panel(piece_id=str(USER), always_next=True, can_confirm=True, can_retry=True)
    args = (str(PIECE),) if entry == "open_piece" else ()
    opening = asyncio.create_task(getattr(module.FinalReviewState, entry).fn(state, *args))
    assert await asyncio.to_thread(started.wait, 5)

    assert state.loading and state.panel == FinalPanelVM()
    await module.FinalReviewState.refresh.fn(state)
    await module.FinalReviewState.confirm.fn(state)
    await module.FinalReviewState.retry.fn(state)
    await module.FinalReviewState.another.fn(state)
    module.FinalReviewState.ask_discard.fn(state)
    assert await _confirm(state, str(USER)) == []
    assert writes == [] and len(reads) == 1 and state.discard_id == "" and not state.busy
    release.set()
    await opening
    assert state.panel == _panel()


def _walking(monkeypatch: pytest.MonkeyPatch, listed: tuple[str, ...]):
    """A panel open on the first video, and the reads it makes from now on."""
    from . import final_review_state as module

    reads: list[UUID] = []

    def panel(_t: UUID, piece: UUID, _u: UUID, **_k: object):
        reads.append(piece)
        return _panel(piece_id=str(piece)), ()

    monkeypatch.setattr(module.FinalReviewState, "_identity", _ids)
    monkeypatch.setattr(module, "load_final_panel", panel)
    monkeypatch.setattr(module, "candidate_ids", lambda _t: listed)
    return module.FinalReviewState(), reads


async def test_a_session_lost_before_the_next_read_stops_the_loading(monkeypatch) -> None:
    from . import final_review_state as module

    state, reads = _walking(monkeypatch, (str(USER),))
    await module.FinalReviewState._read(state, PIECE)
    answers = iter([(TENANT, USER), None])  # here for the list, gone for the piece

    async def identity(_self: object):
        return next(answers)

    monkeypatch.setattr(module.FinalReviewState, "_identity", identity)
    await module.FinalReviewState.next_review.fn(state)
    assert not state.loading and reads == [PIECE]
    assert state.error == "Vuelve a iniciar sesión para revisar el video."


async def test_closing_during_a_read_stops_the_loading(monkeypatch) -> None:
    import asyncio

    from . import final_review_state as module

    hold, started, release = _gate()
    monkeypatch.setattr(module.FinalReviewState, "_identity", _ids)
    monkeypatch.setattr(module, "load_final_panel", lambda *a, **k: (hold(), (_panel(), ()))[1])
    state = module.FinalReviewState()
    reading = asyncio.create_task(module.FinalReviewState.open_piece.fn(state, str(PIECE)))
    assert await asyncio.to_thread(started.wait, 5) and state.loading
    module.FinalReviewState.close.fn(state)
    assert not state.loading
    release.set()
    await reading
    assert not state.loading and not state.open


async def test_a_route_with_nothing_to_review_stops_the_loading(monkeypatch) -> None:
    from types import SimpleNamespace

    from . import final_review_state as module

    url = SimpleNamespace(query_parameters={"revisar": "videos"})
    router = property(lambda _self: SimpleNamespace(url=url))
    monkeypatch.setattr(module.FinalReviewState, "router", router, raising=False)
    state, _reads = _walking(monkeypatch, ())
    state.loading = True
    await module.FinalReviewState.from_route.fn(state)
    assert state.open and not state.loading


@pytest.mark.parametrize("others", [(str(USER),), ()], ids=["another_video", "none_left"])
async def test_closing_while_the_next_list_is_read_keeps_the_panel_closed(
    monkeypatch, others: tuple[str, ...]
) -> None:
    import asyncio

    from . import final_review_state as module

    state, reads = _walking(monkeypatch, ())
    await module.FinalReviewState._read(state, PIECE)
    hold, started, release = _gate()
    monkeypatch.setattr(module, "candidate_ids", lambda _t: (hold(), others)[1])
    moving = asyncio.create_task(module.FinalReviewState.next_review.fn(state))
    assert await asyncio.to_thread(started.wait, 5)
    module.FinalReviewState.close.fn(state)
    release.set()
    # no second «close» script either: the address was already left clean
    assert await moving is None
    assert not state.open and not state.loading and reads == [PIECE]


async def test_closing_between_the_list_and_the_next_read_keeps_it_closed(monkeypatch) -> None:
    from . import final_review_state as module

    state, reads = _walking(monkeypatch, (str(USER),))
    await module.FinalReviewState._read(state, PIECE)
    asked = 0

    async def identity(_self: object):
        nonlocal asked
        asked += 1
        if asked == 2:  # `_read` asks who is here before it takes the token
            module.FinalReviewState.close.fn(state)
        return TENANT, USER

    monkeypatch.setattr(module.FinalReviewState, "_identity", identity)
    await module.FinalReviewState.next_review.fn(state)
    assert asked == 2 and not state.open and not state.loading and reads == [PIECE]
