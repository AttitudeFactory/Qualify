"""RF-10 (m-25119468) «Comparar cuentas» on «Ideas para tus reels»: the way in, the view,
its address, the close of each account, and two businesses — offline, over the backend's
in-memory twin (`account_compare.MemoryCompareStore`). No test reaches a vendor: every
paid door is replaced by one that fails the test."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
import pytest
from qualify_api.creators import account_compare as ac
from qualify_api.referentes.reel_store import AccountState, PublicReel
from qualify_api.vendors import scrapecreators

from . import account_compare_provider as provider
from . import account_compare_view as view
from . import account_compare_vm as vm

TENANT_A = UUID("a0000000-0000-4000-8000-0000000000a1")
BRAND_A = UUID("a0000000-0000-4000-8000-0000000000b1")
TENANT_B = UUID("b0000000-0000-4000-8000-0000000000a2")
BRAND_B = UUID("b0000000-0000-4000-8000-0000000000b2")
NOW = datetime.now(UTC)
IG = "instagram"

S = view.AccountCompareState


def _reels(handle: str, n: int, views: int) -> list[PublicReel]:
    return [
        PublicReel(
            network=IG,
            reel_id=f"{handle}-{i}",
            handle=handle,
            taken_at=NOW - timedelta(days=10 + i),
            metrics_at=NOW - timedelta(days=5),
            parser_version=2,
            duration_s=20.0,
            views=views + i,
            likes=5,
            comments=1,
        )
        for i in range(n)
    ]


class _Proxy:
    """`async with state` and `get_state(AuthState)` for a background handler off the app."""

    def __init__(self, state: Any, tenant: UUID) -> None:
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "auth", SimpleNamespace(session_tenant_id=str(tenant)))

    async def __aenter__(self) -> _Proxy:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def get_state(self, cls: Any) -> Any:
        from .auth_state import AuthState

        assert cls is AuthState
        return self.auth

    def __getattr__(self, name: str) -> Any:
        return getattr(self.state, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self.state, name, value)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> ac.MemoryCompareStore:
    store = ac.MemoryCompareStore(
        labels={
            (TENANT_A, BRAND_A): {
                (IG, "uno"): "referente",
                (IG, "dos"): "referente",
                (IG, "tres"): "referente",
                (IG, "rival"): "competencia",
            },
            # B follows «dos» too, and an account of its own
            (TENANT_B, BRAND_B): {(IG, "dos"): "referente", (IG, "propia"): "referente"},
        },
        reels=_reels("uno", 14, 1000)
        + _reels("dos", 5, 400)
        + _reels("tres", 2, 50)
        + _reels("propia", 6, 70),
        followers={(IG, "uno"): 800},
        states={(IG, "uno"): AccountState(IG, "uno", full_walk_at=NOW, covered_days=30)},
        verdicts={
            (TENANT_A, BRAND_A): {(IG, f"uno-{i}"): i < 4 for i in range(12)},
            (TENANT_B, BRAND_B): {(IG, f"dos-{i}"): True for i in range(5)},
        },
    )
    monkeypatch.setattr(provider, "store", lambda: store)
    monkeypatch.setattr(provider, "load_niche", lambda tenant, brand: "")
    brands = {TENANT_A: BRAND_A, TENANT_B: BRAND_B}
    monkeypatch.setattr(view, "default_brand_id", lambda tenant: brands.get(tenant))

    def forbidden(*_: Any, **__: Any) -> Any:
        raise AssertionError("«Comparar cuentas» reached a paid door")

    for name in ("metered_get", "fetch_reels", "fetch_profile"):
        monkeypatch.setattr(scrapecreators, name, forbidden)
    monkeypatch.setattr(httpx.Client, "send", forbidden)
    monkeypatch.setattr(httpx.AsyncClient, "send", forbidden)
    return store


def _state(tenant: UUID = TENANT_A) -> tuple[Any, _Proxy]:
    state = S()
    return state, _Proxy(state, tenant)


# --- the way in ----------------------------------------------------------------------------


@pytest.mark.parametrize("count", [0, 1, 4])
def test_never_fewer_than_two_nor_more_than_three(count: int) -> None:
    state, _ = _state()
    keys = [f"instagram:c{i}" for i in range(count)]
    assert S.start.fn(state, keys, "referente") is None
    assert not state.showing


def test_two_open_it_with_its_own_address() -> None:
    state, _ = _state()
    events = S.start.fn(state, ["instagram:uno", "instagram:dos"], "referente")
    assert state.showing and state.loading
    assert state.keys == ["instagram:uno", "instagram:dos"]
    script = str(events[1])
    assert "pushState" in script and "comparar=" in script
    # the list's entry is rewritten first, so «atrás» lands on `?modo=ideas`
    assert script.index("replaceState") < script.index("pushState")
    assert "instagram:uno,instagram:dos" in script


def test_the_competitors_side_rides_in_the_address() -> None:
    state, _ = _state()
    events = S.start.fn(state, ["instagram:rival", "instagram:otro"], "competencia")
    assert "competidores" in str(events[1])
    assert "competidores" not in view._query_script(
        "instagram:a,instagram:b", "referente", push=True
    )


# --- the view ------------------------------------------------------------------------------


async def test_the_comparison_reads_what_is_stored(world: ac.MemoryCompareStore) -> None:
    state, proxy = _state()
    S.start.fn(state, ["instagram:uno", "instagram:dos", "instagram:tres"], "referente")
    await S.load.fn(proxy)
    assert not state.loading and state.load_error == ""
    assert [c["handle"] for c in state.columns] == ["@uno", "@dos", "@tres"]
    assert [c["note"] for c in state.columns] == ["", "con 5 reels", "Pocos reels guardados: 2"]
    assert state.notice == ""
    fits = next(r for r in state.rows if r.key == ac.ROW_FITS)
    assert [c.text for c in fits.cells] == ["4 de 12", "Sin dato", "Sin dato"]
    views = state.rows[0]
    assert [c.best for c in views.cells] == [True, False, False]
    assert state.tail_rows == []  # «Top 10 %» hidden: nobody has it
    assert "labels" in world.calls and "verdicts" in world.calls
    # the phone cards' copy of each best reel plays under its own key: a press never
    # starts the hidden table's player too (review, RF-09 rebase)
    table = [c["key"] for c in state.columns]
    phone = [c["key"] for c in state.phone_columns]
    assert all(table) and phone == [f"{vm.PHONE_KEY}{k}" for k in table]
    assert not set(table) & set(phone)


async def test_another_business_never_sees_the_first_ones(world: ac.MemoryCompareStore) -> None:
    """B names A's accounts in the address: B does not follow «uno», so nothing is shown;
    and comparing B's own pair never counts A's verdicts."""
    state, proxy = _state(TENANT_B)
    S.from_value.fn(state, "instagram:uno,instagram:dos")
    await S.load.fn(proxy)
    assert not state.showing and state.columns == []
    S.start.fn(state, ["instagram:dos", "instagram:propia"], "referente")
    await S.load.fn(proxy)
    assert state.showing
    fits = next(r for r in state.rows if r.key == ac.ROW_FITS)
    # «dos» judged by B (5 fits of 5), «propia» never judged — A's 4 of 12 never appear
    assert [c.text for c in fits.cells] == ["5 de 5", "Sin dato"]
    assert all("uno" not in c["handle"] for c in state.columns)


async def test_a_read_for_a_business_that_left_never_paints(world: ac.MemoryCompareStore) -> None:
    state, proxy = _state()
    S.start.fn(state, ["instagram:uno", "instagram:dos"], "referente")

    class Switch(_Proxy):
        calls = 0

        async def get_state(self, cls: Any) -> Any:
            Switch.calls += 1
            if Switch.calls > 1:  # the second look: another business logged in
                return SimpleNamespace(session_tenant_id=str(TENANT_B))
            return await super().get_state(cls)

    await S.load.fn(Switch(state, TENANT_A))
    assert state.columns == []


async def test_a_failed_read_says_what_to_do(
    world: ac.MemoryCompareStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("db down")

    monkeypatch.setattr(provider, "compare", boom)
    state, proxy = _state()
    S.start.fn(state, ["instagram:uno", "instagram:dos"], "referente")
    await S.load.fn(proxy)
    assert (
        state.load_error == "No pudimos cargar la comparación. Vuelve a intentarlo en un momento."
    )


async def test_cross_removes_one_of_three_in_place(world: ac.MemoryCompareStore) -> None:
    state, proxy = _state()
    S.start.fn(state, ["instagram:uno", "instagram:dos", "instagram:tres"], "referente")
    await S.load.fn(proxy)
    events = S.remove.fn(state, "instagram:dos")
    assert state.keys == ["instagram:uno", "instagram:tres"]
    assert "replaceState" in str(events[0])
    await S.load.fn(proxy)
    assert all(c["remove_label"] == "" for c in state.columns)  # two left: no ✕
    assert S.remove.fn(state, "instagram:uno") is None


def test_the_address_closes_and_reopens_it() -> None:
    state, _ = _state()
    S.start.fn(state, ["instagram:uno", "instagram:dos"], "referente")
    assert S.from_address.fn(state, "?modo=ideas") is None  # «atrás» from the phone
    assert not state.showing
    assert S.from_address.fn(state, "?modo=ideas&comparar=instagram:uno,instagram:dos")
    assert state.showing and state.keys == ["instagram:uno", "instagram:dos"]


def test_back_and_bar_close_it_and_leave_the_address() -> None:
    state, _ = _state()
    assert S.hide.fn(state) is None  # nothing open: nothing to do
    S.start.fn(state, ["instagram:uno", "instagram:dos"], "referente")
    script = str(S.hide.fn(state))
    assert not state.showing and "history.back" in script
    S.start.fn(state, ["instagram:uno", "instagram:dos"], "referente")
    S.back.fn(state)
    assert not state.showing and state.keys == []


def test_see_reels_puts_cuenta_on_that_account() -> None:
    state, _ = _state()
    S.start.fn(state, ["instagram:uno", "instagram:dos"], "referente")
    event = S.see_reels.fn(state, "instagram:uno")
    assert "show_followed" in str(event)
    assert S.see_reels.fn(state, "instagram:otra") is None


def test_every_bar_control_closes_it() -> None:
    from .discover_reels import DiscoverReelsState

    reels = DiscoverReelsState()
    events = reels._start_refilter()
    assert any("AccountCompareState.hide" in str(e) for e in events)


def test_leaving_the_screen_forgets_it() -> None:
    from .discover_reels import DiscoverReelsState

    reels = DiscoverReelsState()
    assert "forget" in str(DiscoverReelsState.leave.fn(reels))


# --- what is drawn -------------------------------------------------------------------------


def test_the_cuenta_filter_offers_it_with_its_line() -> None:
    from .discover_reels import discover_view

    rendered = str(discover_view().render())
    assert vm.TITLE in rendered
    assert "q-button-off" in rendered
    assert "aria-disabled" in rendered or "ariaDisabled" in rendered
    assert view.POP_ID in rendered


def _escaped(words: str) -> str:
    """How the rendered tree writes non-ASCII words (`\u00fa`)."""
    return json.dumps(words)[1:-1].replace("\\", "\\\\")


def test_the_view_has_the_head_the_table_and_the_cards() -> None:
    rendered = str(view.compare_view().render())
    for words in (vm.TITLE, vm.INTRO, vm.BEST_REEL, vm.TABLE_LABEL, vm.FIGURES_LABEL):
        assert words in rendered or _escaped(words) in rendered, words
    assert "q-compare__table" in rendered and "q-compare__cards" in rendered
    assert "Revisarla cada lunes" in rendered and "Ver sus reels" in rendered
    assert "Cambiar competidores" in rendered
    assert view.IDEAS_BACK_LABEL in rendered or _escaped(view.IDEAS_BACK_LABEL) in rendered
    assert view.BACK_ID in rendered
    # loading skeleton, never a spinner
    assert "skeleton" in rendered.lower()
    assert "me gusta" not in rendered.lower()


def test_the_phone_rule_no_sideways_scroll() -> None:
    """The table only shows from 640 px of the view (a container query); below it, the
    cards — and the handle breaks after «.» or «_», the figure and «Mejor» one unit."""
    from pathlib import Path

    css = (Path(__file__).resolve().parent.parent / "assets" / "qualify-creative.css").read_text(
        encoding="utf-8"
    )
    assert ".q-compare .q-compare__table { display: none; }" in css
    assert "@container (min-width: 640px)" in css
    assert ".q-compare__unit { display: inline-flex;" in css
    assert "minmax(0, 1fr) auto" in css


async def test_retry_after_an_error_shows_the_comparison(
    world: ac.MemoryCompareStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = provider.compare
    calls = {"n": 0}

    def flaky(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("db down")
        return real(*args, **kwargs)

    monkeypatch.setattr(provider, "compare", flaky)
    state, proxy = _state()
    S.start.fn(state, ["instagram:uno", "instagram:dos"], "referente")
    await S.load.fn(proxy)
    assert state.load_error
    assert S.retry.fn(state) is not None
    assert state.load_error == "" and state.loading
    await S.load.fn(proxy)
    assert state.load_error == ""
    assert [c["handle"] for c in state.columns] == ["@uno", "@dos"]


def test_a_live_press_closes_the_phone_sheet_and_moves_the_focus() -> None:
    state, _ = _state()
    events = S.start.fn(state, ["instagram:uno", "instagram:dos"], "referente")
    assert "close_sheet" in str(events[0])
    assert view.BACK_ID in str(events[2])
    # an off press does nothing: the sheet stays open with its line
    assert S.start.fn(state, ["instagram:uno"], "referente") is None


def test_the_ideas_history_step_keeps_the_workspace() -> None:
    """`?comparar=` is a history step on the loaded page: /create's on_load must not swap
    the ideas for «Cargando el generador» (it would remount the screen and lose its side)."""
    from .creative_state import CreativeState

    def at(params: dict[str, str]) -> Any:
        return SimpleNamespace(url=SimpleNamespace(query_parameters=params))

    warm = SimpleNamespace(
        _create_loaded_identity=("t", "b", "s"),
        create_entered=True,
        create_loading=False,
        gen_mode="discover",
        _brand_id="b",
        _create_session_id=lambda: "s",
        router=at({"modo": "ideas", "comparar": "instagram:a,instagram:b"}),
    )
    assert CreativeState._ideas_history_warm(warm)
    # back on the list (`?modo=ideas` without `comparar`): warm too
    assert CreativeState._ideas_history_warm(
        SimpleNamespace(**{**vars(warm), "router": at({"modo": "ideas"})})
    )
    for change in (
        {"gen_mode": "create"},
        {"create_loading": True},
        {"_create_session_id": lambda: "otro"},
        {"_create_loaded_identity": ()},
        # another mode of /create, or an address that is not the ideas': loads as before
        {"router": at({"modo": "variaciones"})},
        {"router": at({})},
    ):
        cold = SimpleNamespace(**{**vars(warm), **change})
        assert not CreativeState._ideas_history_warm(cold)
