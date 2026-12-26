"""A late answer is dropped: the marks for a wait (`fresh_mark`), and each screen's reads."""

from __future__ import annotations

import ast
import asyncio
import inspect
import threading
from dataclasses import replace
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.exc import OperationalError

from . import creative_state as creative
from . import creative_wizard_pages as wizard
from . import final_review_state as module_review
from . import final_video_card_state as module_video
from . import inbox_list_state as inbox
from . import product_sticker_state as sticker
from . import seasonal_state as seasonal
from . import state as dashboard
from . import whatsapp_menu_state as menu
from .auth_state import business_state_classes
from .creative_state import CreativeState
from .creative_wizard_pages import BrandConnectState as Connect
from .final_review_state import FinalReviewState
from .final_review_vm import FinalPanelVM
from .final_video_card_state import FinalVideoState
from .fresh_mark import fresh_mark
from .inbox_list_state import InboxListState
from .product_sticker_provider import ProductOption, ProductStep
from .product_sticker_state import ProductStickerState as Stickers
from .product_sticker_vm import STEP_DRAWING, STEP_PRODUCT, STEP_REVIEW
from .seasonal_state import SeasonalState
from .seasonal_vm import SeasonVM
from .state import DashboardState as Dashboard
from .test_dashboard_state import _report, _row
from .test_left_out import (  # noqa: F401 — fixtures
    _CARD,
    _IMPORTED,
    _TENANT,
    ANALYSIS_ID,
    _ai_ids,
    _laid,
    _proxy,
    ai_on,
    no_network,
    reads,
)
from .test_product_sticker_state import ENSALADA, SHAWARMA, FakeGateway, _cost, _ready
from .test_seasonal_state import FakeGateway as SeasonGateway
from .test_whatsapp_menu_import import FALAFEL, _proposal, _run, _state, _Upload
from .whatsapp_menu_state import WhatsAppMenuState as Menu
from .whatsapp_menu_vm import IMPORT_PHOTO, IMPORT_REVIEW

A = UUID("a0000000-0000-4000-8000-00000000000a")
B = UUID("b0000000-0000-4000-8000-00000000000b")


class Gates:
    """Holds a slow read (in its thread) until the test releases it."""

    def __init__(self) -> None:
        self._all: dict[str, tuple[threading.Event, threading.Event]] = {}

    def _of(self, key: str) -> tuple[threading.Event, threading.Event]:
        return self._all.setdefault(key, (threading.Event(), threading.Event()))

    def hold(self, key: str) -> None:
        entered, release = self._of(key)
        entered.set()
        assert release.wait(10), key

    async def entered(self, key: str) -> None:
        assert await asyncio.to_thread(self._of(key)[0].wait, 10), key

    def release(self, key: str) -> None:
        self._of(key)[1].set()


class Proxy:
    """Reflex's StateProxy: `async with self` is a no-op lock."""

    def __init__(self, state: Any) -> None:
        object.__setattr__(self, "_state", state)

    async def __aenter__(self) -> Proxy:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._state, name)

    def __setattr__(self, name: str, value: object) -> None:
        setattr(self._state, name, value)


async def drain(result: Any) -> list[Any]:
    if hasattr(result, "__aiter__"):
        return [event async for event in result]
    await result
    return []


@pytest.fixture
def gates() -> Gates:
    return Gates()


@pytest.fixture
def session() -> dict[str, UUID]:
    """The business of the session, changed by a test."""
    return {"tenant": A}


def test_a_mark_is_new_every_time_and_never_a_default() -> None:
    marks = {fresh_mark() for _ in range(1000)}
    assert len(marks) == 1000
    assert all(0 < mark < 2**53 for mark in marks)


@cache
def _tree(path: str) -> ast.Module:
    return ast.parse(Path(path).read_text(encoding="utf-8"))


def _counted_marks(tree: ast.Module) -> set[str]:
    """Fields a module counts up with `+= 1` and, in an async function, checks against a value
    taken before: `x == obj.field`, with `x` a local or an argument (never a constant)."""
    counted = {
        node.target.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.AugAssign)
        and isinstance(node.op, ast.Add)
        and isinstance(node.target, ast.Attribute)
    }
    checked: set[str] = set()
    for function in ast.walk(tree):
        if not isinstance(function, ast.AsyncFunctionDef):
            continue
        for node in ast.walk(function):
            if not isinstance(node, ast.Compare) or not isinstance(node.ops[0], ast.Eq | ast.NotEq):
                continue
            sides = [node.left, *node.comparators]
            if any(isinstance(side, ast.Name) and not side.id.isupper() for side in sides):
                checked |= {side.attr for side in sides if isinstance(side, ast.Attribute)}
    return counted & checked


def test_no_business_state_counts_up_a_field_it_checks_after_a_wait() -> None:
    classes = {
        base
        for cls in business_state_classes()
        for base in cls.__mro__  # mixins too
        if base.__module__.startswith("Qualify.")
    }
    found = {
        cls.__name__: names
        for cls in classes
        if (names := _counted_marks(_tree(inspect.getsourcefile(cls) or "")))
    }
    assert found == {}, (
        f"{found}: a counter can repeat a value. Set the field with `fresh_mark()` "
        "(Qualify/fresh_mark.py) instead of `+= 1`, and declare it with `mark_field()`."
    )


def test_the_check_sees_a_counter() -> None:
    source = "async def f(self):\n    mine = self.n\n    if mine != self.n:\n        pass\n"
    assert _counted_marks(ast.parse(source + "    self.n += 1\n")) == {"n"}


def _wire_review(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, fail: Any = None
) -> None:
    async def identity(self: Any) -> Any:
        return session["tenant"], session["tenant"]

    def load(tenant: Any, piece: Any, user: Any, **_read: Any) -> Any:
        key = "a" if tenant == A else "b"
        gates.hold(key)
        if tenant == A and fail is not None:
            raise fail
        return FinalPanelVM(piece_id=str(piece)), (key,)

    monkeypatch.setattr(FinalReviewState, "_identity", identity)
    monkeypatch.setattr(module_review, "load_final_panel", load)


@pytest.mark.parametrize("fail", [None, ValueError("text"), RuntimeError()])
async def test_a_late_review_is_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, fail: Any
) -> None:
    assert FinalReviewState in business_state_classes()
    _wire_review(monkeypatch, gates, session, fail)
    state = FinalReviewState()
    old = asyncio.create_task(FinalReviewState.open_piece.fn(state, str(A)))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    new = asyncio.create_task(FinalReviewState.open_piece.fn(state, str(B)))
    await gates.entered("b")
    gates.release("a")
    await old
    assert state.panel.piece_id == "" and state.error == "" and state.loading
    gates.release("b")
    await new
    assert state.panel.piece_id == str(B) and state._manifest == ("b",)


def _wire_video(monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any) -> None:
    async def identity(self: Any) -> Any:
        return session["tenant"], session["tenant"]

    def read_card(tenant: Any, parent: Any) -> Any:
        gates.hold("a" if tenant == A else "b")
        if tenant == A:
            raise RuntimeError("down")
        return None

    def read_review(tenant: Any, parent: Any, part: int, draft: Any) -> Any:
        if tenant == A:
            gates.hold("review-a")
        return tenant

    def view(review: Any, number: int) -> Any:
        return SimpleNamespace(
            mode_label="",
            mode_help="",
            versions=[],
            at=0,
            photos=[],
            selected=[],
            description=f"texto de {review}",
            all_photo_keys=[],
            use_text="",
            out_of_previews=False,
        )

    monkeypatch.setattr(FinalVideoState, "_identity", identity)
    monkeypatch.setattr(module_video.provider, "read_card", read_card)
    monkeypatch.setattr(module_video.review_provider, "read_review", read_review)
    monkeypatch.setattr(module_video.review_vm, "review_view", view)


async def test_a_late_card_error_is_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any
) -> None:
    assert FinalVideoState in business_state_classes()
    _wire_video(monkeypatch, gates, session)
    state = FinalVideoState()
    old = asyncio.create_task(drain(FinalVideoState.load.fn(state, str(A))))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    gates.release("b")
    await drain(FinalVideoState.load.fn(state, str(B)))
    gates.release("a")
    await old
    assert state.parent_id == str(B) and state.error == ""


async def test_a_late_card_leaves_the_spinner_on(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any
) -> None:
    _wire_video(monkeypatch, gates, session)
    monkeypatch.setattr(
        module_video.provider,
        "read_card",
        lambda tenant, parent: gates.hold("a" if tenant == A else "b"),
    )
    state = FinalVideoState()
    old = asyncio.create_task(drain(FinalVideoState.load.fn(state, str(A))))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    new = asyncio.create_task(drain(FinalVideoState.load.fn(state, str(B))))
    await gates.entered("b")
    assert state.loading
    gates.release("a")
    await old
    assert state.loading and not state.loaded and state.error == ""
    gates.release("b")
    await new


async def _choose(state: FinalVideoState, parent: Any) -> Any:
    state.parent_id = str(parent)
    state.part_options = ["1"]
    FinalVideoState.choose_part.fn(state, "1")


@pytest.mark.parametrize("fails", [True, False], ids=["error", "panel"])
async def test_a_late_part_panel_is_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, fails: bool
) -> None:
    _wire_video(monkeypatch, gates, session)
    if fails:

        def read_review(tenant: Any, *_: Any) -> Any:
            if tenant == A:
                gates.hold("review-a")
                raise RuntimeError("down")
            return tenant

        monkeypatch.setattr(module_video.review_provider, "read_review", read_review)
    state = FinalVideoState()
    await _choose(state, A)
    old = asyncio.create_task(drain(FinalVideoState.load_review.fn(state, "1")))
    await gates.entered("review-a")
    state.reset()
    session["tenant"] = B
    await _choose(state, B)
    gates.release("review-a")
    await old
    assert state.review_error == "" and state.change_text == "" and state.review_loading


@pytest.mark.parametrize("what", ["business", "video"])
async def test_a_part_panel_needs_the_same_business_and_video(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, what: str
) -> None:
    _wire_video(monkeypatch, gates, session)
    state = FinalVideoState()
    await _choose(state, A)
    old = asyncio.create_task(drain(FinalVideoState.load_review.fn(state, "1")))
    await gates.entered("review-a")
    if what == "business":
        session["tenant"] = B
    else:
        state.parent_id = str(B)
    gates.release("review-a")
    await old
    assert state.change_text == "" and not state.review_ready


def _down() -> OperationalError:
    return OperationalError("x", {}, Exception("down"))


def _wire_inbox(monkeypatch: pytest.MonkeyPatch, session: Any) -> None:
    async def who(self: Any) -> Any:
        return str(session["tenant"]), session["tenant"]

    monkeypatch.setattr(InboxListState, "_session", who)


async def test_a_late_list_error_is_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any
) -> None:
    assert InboxListState in business_state_classes()
    _wire_inbox(monkeypatch, session)

    def counts(tenant: Any, **_: Any) -> Any:
        gates.hold("a")
        raise _down()

    monkeypatch.setattr(inbox, "context", lambda t: None)
    monkeypatch.setattr(inbox, "numbers", lambda t: [])
    monkeypatch.setattr(inbox, "counts", counts)
    state = InboxListState()
    state._clear_list()
    old = asyncio.create_task(drain(InboxListState.load.fn(Proxy(state))))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    state._clear_list()  # B enters the screen
    gates.release("a")
    await old
    assert state.error == ""


async def test_a_late_older_rows_error_is_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any
) -> None:
    _wire_inbox(monkeypatch, session)

    def page(tenant: Any, **_: Any) -> Any:
        gates.hold("a")
        raise _down()

    monkeypatch.setattr(inbox, "page", page)
    state = InboxListState()
    state._clear_list()
    state.next_cursor = "c"
    old = asyncio.create_task(drain(InboxListState.load_more.fn(Proxy(state))))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    state._clear_list()
    gates.release("a")
    await old
    assert state.more_error == ""


async def test_late_older_rows_are_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any
) -> None:
    _wire_inbox(monkeypatch, session)

    def page(tenant: Any, **_: Any) -> Any:
        gates.hold("a")
        return SimpleNamespace(rows=["row of A"], next_cursor=None)

    monkeypatch.setattr(inbox, "page", page)
    state = InboxListState()
    state._clear_list()
    state.next_cursor = "c"
    old = asyncio.create_task(drain(InboxListState.load_more.fn(Proxy(state))))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    state._clear_list()
    gates.release("a")
    await old
    assert state.rows == [] and state._pages == 0


@pytest.mark.parametrize("starts_over", [True, False], ids=["new-state", "same-state"])
async def test_late_numbers_are_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, starts_over: bool
) -> None:
    _wire_inbox(monkeypatch, session)

    def counts(tenant: Any, **_: Any) -> Any:
        gates.hold("a")
        return SimpleNamespace(by_channel={}, by_connection={})

    monkeypatch.setattr(inbox, "context", lambda t: SimpleNamespace(numbers=["first"]))
    monkeypatch.setattr(inbox, "counts", counts)
    monkeypatch.setattr(inbox, "known_number", lambda asked, numbers: "")
    state = InboxListState()
    state._clear_list()
    old = asyncio.create_task(drain(InboxListState.load.fn(Proxy(state))))
    await gates.entered("a")
    if starts_over:
        state.reset()
        state._clear_list()
    session["tenant"] = B
    gates.release("a")
    await old
    assert state.numbers == []


def _wire_seasonal(monkeypatch: pytest.MonkeyPatch, session: Any) -> None:
    async def tenant(self: Any) -> Any:
        return session["tenant"]

    monkeypatch.setattr(SeasonalState, "_tenant", tenant)


def _result(tenant: Any) -> tuple[Any, ...]:
    return [], str(tenant), "CO", (f"spend of {tenant}", None), {}, None


async def test_a_late_season_load_is_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any
) -> None:
    assert SeasonalState in business_state_classes()
    _wire_seasonal(monkeypatch, session)

    async def read(self: Any, tenant: Any) -> Any:
        await asyncio.to_thread(gates.hold, "a" if tenant == A else "b")
        return _result(tenant)

    monkeypatch.setattr(SeasonalState, "_read", read)
    state = SeasonalState()
    old = asyncio.create_task(drain(SeasonalState.load.fn(Proxy(state))))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    gates.release("b")
    await drain(SeasonalState.load.fn(Proxy(state)))
    gates.release("a")
    await old
    assert state._brand == str(B) and state.month_spend == f"spend of {B}"


async def test_an_earlier_season_poll_stops(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any
) -> None:
    _wire_seasonal(monkeypatch, session)
    monkeypatch.setattr(seasonal, "POLL_SECONDS", 0.2)
    monkeypatch.setattr(seasonal, "POLL_ROUNDS", 1)
    read_for: list[Any] = []

    async def read(self: Any, tenant: Any) -> Any:
        read_for.append(tenant)
        return _result(tenant)

    monkeypatch.setattr(SeasonalState, "_read", read)
    state = SeasonalState()
    old = asyncio.create_task(SeasonalState.poll.fn(Proxy(state)))
    await asyncio.sleep(0.05)
    state.reset()
    session["tenant"] = B
    await old
    assert read_for == []


async def test_a_late_quote_is_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any
) -> None:
    _wire_seasonal(monkeypatch, session)
    a, b = SeasonGateway(), SeasonGateway()
    b.per_video = b.per_video * 4
    quote_a = a.ai_quote

    def ai_quote(tenant: Any, brand: Any) -> Any:
        if tenant == A:
            gates.hold("a")
            return quote_a(tenant, brand)
        return b.ai_quote(tenant, brand)

    a.ai_quote = ai_quote
    monkeypatch.setattr(seasonal, "gateway", lambda: a)
    state = SeasonalState()
    state._brand = str(A)
    old = asyncio.create_task(SeasonalState.quote_ai.fn(Proxy(state)))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    state._brand = str(B)
    await SeasonalState.quote_ai.fn(Proxy(state))
    shown = (state.ai_cost, list(state.ai_photos))
    gates.release("a")
    await old
    assert (state.ai_cost, list(state.ai_photos)) == shown


class Two:
    """One fake business each; `hold` names the call of A that is slow."""

    def __init__(self, gates: Any) -> None:
        self.gates, self.hold, self.fail = gates, "", None
        self.a, self.b = FakeGateway(), FakeGateway()
        self.a.products_step = ProductStep((ProductOption(SHAWARMA, "de A", ""),), 0, SHAWARMA)
        self.b.products_step = ProductStep((ProductOption(ENSALADA, "de B", ""),), 0, ENSALADA)
        self.a.quote, self.b.quote = _cost(left=99), _cost(left=3)

    def __getattr__(self, name: str) -> Any:
        def call(*args: Any, **kwargs: Any) -> Any:
            tenant = args[0] if args else None
            fake = self.a if tenant == A else self.b
            if tenant == A and name == self.hold:
                self.hold = ""
                self.gates.hold("a")
                if self.fail is not None:
                    raise self.fail
            return getattr(fake, name)(*args, **kwargs)

        return call


@pytest.fixture
def two(monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any) -> Two:
    fake = Two(gates)

    async def tenant(self: Any) -> Any:
        return session["tenant"]

    monkeypatch.setattr(Stickers, "_tenant", tenant)
    monkeypatch.setattr(sticker, "gateway", lambda: fake)
    monkeypatch.setattr(sticker, "POLL_ROUNDS", 0)
    return fake


async def _open_stickers(state: Any) -> None:
    await drain(Stickers.open_flow.fn(Proxy(state)))


async def _to_drawings(state: Any) -> None:
    state.flow_next()
    await drain(Stickers.read_drawings.fn(Proxy(state)))


async def _start_over(state: Any, session: Any) -> None:
    state.reset()
    session["tenant"] = B
    await _open_stickers(state)


async def _meanwhile(two: Two, gates: Any, session: Any, state: Any, hold: str, work: Any) -> None:
    two.hold = hold
    old = asyncio.create_task(drain(work))
    await gates.entered("a")
    await _start_over(state, session)
    gates.release("a")
    await old


async def test_late_products_are_dropped(two: Two, gates: Any, session: Any) -> None:
    assert Stickers in business_state_classes()
    state = Stickers()
    await _meanwhile(two, gates, session, state, "products", Stickers.open_flow.fn(Proxy(state)))
    assert [p.name for p in state.products] == ["de B"]


async def test_a_late_step_address_is_dropped(two: Two, gates: Any, session: Any) -> None:
    state = Stickers()
    await _meanwhile(two, gates, session, state, "characters", Stickers.open_at.fn(Proxy(state), 3))
    assert [p.name for p in state.products] == ["de B"] and state.drawings == []
    assert state.flow_step == STEP_PRODUCT


async def test_late_drawings_are_dropped(two: Two, gates: Any, session: Any) -> None:
    two.a.drawings[SHAWARMA] = [_ready(SHAWARMA)]
    state = Stickers()
    await _open_stickers(state)
    state.flow_next()
    await _meanwhile(
        two, gates, session, state, "characters", Stickers.read_drawings.fn(Proxy(state))
    )
    assert state.drawings == []


@pytest.mark.parametrize("fail", [False, True], ids=["ok", "cost-changed"])
async def test_a_late_drawing_answer_is_dropped(
    two: Two, gates: Any, session: Any, fail: bool
) -> None:
    from qualify_api.creative.product_stickers import CostChanged

    state = Stickers()
    await _open_stickers(state)
    await _to_drawings(state)
    if fail:
        two.fail = CostChanged()
    await _meanwhile(
        two, gates, session, state, "create_character", Stickers.ask_drawing.fn(Proxy(state))
    )
    assert state.drawings == [] and state.flow_error == ""
    assert state.cost_line == two.b.quote.cost_line


async def test_a_cost_needs_the_same_business(two: Two, gates: Any, session: Any) -> None:
    state = Stickers()
    await _open_stickers(state)
    await _to_drawings(state)
    shown = state.cost_line
    two.hold = "create_character"
    old = asyncio.create_task(drain(Stickers.ask_drawing.fn(Proxy(state))))
    await gates.entered("a")
    two.a.quote = _cost(left=1)
    session["tenant"] = B
    gates.release("a")
    await old
    assert state.cost_line == shown


async def test_a_late_discard_offers_nothing(two: Two, gates: Any, session: Any) -> None:
    card = _ready(SHAWARMA)
    two.a.drawings[SHAWARMA] = [card]
    state = Stickers()
    await _open_stickers(state)
    await _to_drawings(state)
    await _meanwhile(
        two,
        gates,
        session,
        state,
        "discard_character",
        Stickers.discard_drawing.fn(Proxy(state), card.id),
    )
    assert state.undo_drawing == ""


async def test_a_late_restore_error_is_dropped(two: Two, gates: Any, session: Any) -> None:
    card = _ready(SHAWARMA)
    two.a.drawings[SHAWARMA] = [card]
    state = Stickers()
    await _open_stickers(state)
    await _to_drawings(state)
    await drain(Stickers.discard_drawing.fn(Proxy(state), card.id))
    two.fail = RuntimeError("down")
    await _meanwhile(
        two, gates, session, state, "restore_character", Stickers.restore_drawing.fn(Proxy(state))
    )
    assert state.flow_error == ""


async def test_a_late_pick_moves_no_step(two: Two, gates: Any, session: Any) -> None:
    two.a.drawings[SHAWARMA] = [_ready(SHAWARMA)]
    state = Stickers()
    await _open_stickers(state)
    await _to_drawings(state)
    assert state.flow_step == STEP_DRAWING
    await _meanwhile(
        two, gates, session, state, "use_character", Stickers.use_drawing.fn(Proxy(state))
    )
    assert state.flow_step == STEP_PRODUCT and state.drawings == []


def _phase(key: str, tenant: Any) -> dict[str, Any]:
    return {"key": key, "title": f"de {tenant}", "note": "", "accounts": []}


def _wire_discovery(monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, where: str) -> None:
    """The first search is held at `where`, the second at its first step."""

    async def ids(self: Any) -> Any:
        tenant = session["tenant"]
        if tenant == B:
            await asyncio.to_thread(gates.hold, "b")
        return tenant, tenant, tenant

    async def hashtags(self: Any, who: Any, seed: Any, profile: Any) -> Any:
        if where == "seed" and who[0] == A:
            await asyncio.to_thread(gates.hold, "a")
        return seed, {}

    async def stored(self: Any, who: Any, key: str, seed: Any) -> Any:
        if where == "stored" and who[0] == A:
            await asyncio.to_thread(gates.hold, "a")
        return _phase(key, who[0]) if where in ("stored", "sort") else None

    async def stored_sort(self: Any, who: Any, run_id: int) -> Any:
        if where == "sort" and who[0] == A:
            await asyncio.to_thread(gates.hold, "a")
        return {"instagram:@de_a": "referente"}, []

    async def nothing(self: Any, *_: Any) -> Any:
        return []

    class Runner:
        pool: dict[str, Any] = {}

        def __init__(self, *_: Any, **__: Any) -> None:
            pass

        def run(self, key: str) -> Any:
            gates.hold("a")
            if where == "error":
                raise OSError("down")
            return SimpleNamespace(errors=[], key=key)

        def close(self) -> None:
            pass

    monkeypatch.setattr(Connect, "_referentes_ids", ids)
    monkeypatch.setattr(Connect, "_with_catalog_hashtags", hashtags)
    monkeypatch.setattr(Connect, "_stored_phase", stored)
    monkeypatch.setattr(Connect, "_store_phase", nothing)
    monkeypatch.setattr(Connect, "_stored_sort", stored_sort)

    async def stored_order(self: Any, who: Any, cards: Any) -> Any:
        return ["instagram:@de_a"] if who[0] == A else []

    monkeypatch.setattr(Connect, "_stored_order", stored_order)
    monkeypatch.setattr(wizard.creator_cache_provider, "cached_snapshot", lambda *a: None)
    monkeypatch.setattr(wizard.referentes_review, "make_reviewer", lambda *a, **k: None)
    monkeypatch.setattr(wizard.creator_pool_provider, "payload_cache", lambda *a, **k: None)
    monkeypatch.setattr(wizard.creator_pool_provider, "record_pool", lambda *a: None)
    monkeypatch.setattr(wizard.creator_discovery, "PhasedDiscovery", Runner)
    monkeypatch.setattr(
        wizard.creator_discovery, "phase_to_dict", lambda result: _phase(result.key, A)
    )


@pytest.mark.parametrize(
    "where",
    ["seed", "stored", "run", "error", "sort"],
    ids=["signals", "stored", "run", "error", "sort"],
)
async def test_a_late_discovery_is_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, where: str
) -> None:
    assert Connect in business_state_classes()
    _wire_discovery(monkeypatch, gates, session, where)
    state = Connect()
    state.city, state.sector, state.rubro_text = "Ciudad de A", "food", "arepas de A"
    old = asyncio.create_task(drain(Connect._discovery(Proxy(state), None)))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    new = asyncio.create_task(drain(Connect._discovery(Proxy(state), None)))
    await gates.entered("b")
    gates.release("a")
    await old
    assert [state.sector_title, state.national_title, state.local_title] == ["", "", ""]
    assert list(state.discovery_signals) == [] and state.discovery_error == ""
    assert state.account_buckets == {} and state.influence_order == []
    gates.release("b")
    new.cancel()


def _wire_mentions(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, where: str
) -> list[Any]:
    scoped: list[Any] = []
    read_for: list[Any] = []

    async def tenant(self: Any) -> Any:
        return session["tenant"]

    async def read(self: Any, **_: Any) -> None:
        read_for.append(session["tenant"])

    async def visible(who: Any, ids: Any) -> Any:
        if where == "visible":
            await asyncio.to_thread(gates.hold, "a")
        return _report()

    async def scope(who: Any, **_: Any) -> Any:
        scoped.append(who)
        if where == "scope":
            await asyncio.to_thread(gates.hold, "a")
        return _report(in_scope=77, refreshed=74, failed=3)

    monkeypatch.setattr(Dashboard, "_tenant", tenant)
    monkeypatch.setattr(Dashboard, "_read", read)
    monkeypatch.setattr(dashboard, "refresh_content", visible)
    monkeypatch.setattr(dashboard, "refresh_scope", scope)
    return [scoped, read_for]


@pytest.mark.parametrize("where", ["visible", "scope"], ids=["visible", "scope"])
async def test_an_earlier_mentions_run_tells_nothing(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, where: str
) -> None:
    assert Dashboard in business_state_classes()
    scoped, read_for = _wire_mentions(monkeypatch, gates, session, where)
    state = Dashboard()
    Dashboard.refresh_now.fn(state)
    state.mentions = [_row("m1")]
    old = asyncio.create_task(drain(Dashboard.refresh_scope.fn(Proxy(state), state.refresh_run)))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    Dashboard.refresh_now.fn(state)
    gates.release("a")
    events = await old
    assert events == [] and state.refresh_notice == "" and state.is_refreshing
    if where == "visible":
        assert read_for == [] and scoped == []  # nothing else is read for the first


@pytest.mark.usefixtures("ai_on")
@pytest.mark.parametrize("same_reel", [False, True], ids=["another-reel", "same-reel"])
async def test_a_late_swap_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    gates: Any,
    reads: SimpleNamespace,  # noqa: F811
    same_reel: bool,
) -> None:
    assert CreativeState in business_state_classes()

    async def open_list(state: CreativeState) -> str:
        second = _ai_ids(state)[1]
        CreativeState.select_clip_block.fn(state, second)
        events = CreativeState.open_clip_left_out_for_part.fn(state)
        assert events is not None
        await CreativeState.load_clip_left_out.fn(_proxy(state))
        return second

    state = await _laid()
    await open_list(state)
    swappable = [s for s in state._clip_left_out_spans if s.get("swappable")]
    assert swappable
    real = creative.left_out_provider.swap_entry

    def swap(*args: Any) -> Any:
        gates.hold("a")
        return real(*args)

    monkeypatch.setattr(creative.left_out_provider, "swap_entry", swap)

    async def run() -> None:
        async for _ in CreativeState.swap_clip_left_out.fn(_proxy(state), swappable[0]["id"]):
            pass

    old = asyncio.create_task(run())
    await gates.entered("a")
    state.reset()
    state.selected_product_id = "other"
    state.brief_product_ref = "Smash doble" if same_reel else "Pizza de B"
    if not same_reel:
        reads.reel = replace(
            reads.reel,
            shots=tuple(
                replace(s, start_s=s.start_s * 0.9, end_s=s.end_s * 0.9) for s in reads.reel.shots
            ),
        )
    state._apply_reel_reference(_CARD, _IMPORTED, str(ANALYSIS_ID), "queued")
    state._clip_session_tenant = str(_TENANT)
    await CreativeState.poll_reel_analysis.fn(_proxy(state))
    await open_list(state)
    before = [dict(p) for p in state.clip_ai_parts]
    gates.release("a")
    await old
    changed = [dict(p) for p in state.clip_ai_parts] != before
    assert not changed and state.clip_left_out_said == ""


def _load_menu(monkeypatch: pytest.MonkeyPatch, state: Any, loaded: Any, brand: Any) -> None:
    """The calls `_state` makes to load a menu, on the same state, for another brand."""
    scope, catalog, menus, detail = loaded
    state._scope = dict(scope, brand_id=str(brand))
    state._catalog = list(catalog)
    state.menus = list(menus)
    state._show_detail(detail, load_form=True)


def _record(monkeypatch: pytest.MonkeyPatch, reader: Any) -> tuple[Any, Any]:
    """`_state`, keeping what the load was made of."""
    seen: list[Any] = []
    show = Menu._show_detail

    def spy(self: Any, detail: Any, **kwargs: Any) -> Any:
        seen.append(detail)
        return show(self, detail, **kwargs)

    monkeypatch.setattr(Menu, "_show_detail", spy)
    state = _state(monkeypatch, reader)
    monkeypatch.setattr(Menu, "_show_detail", show)
    return state, (state._scope, state._catalog, state.menus, seen[0])


async def _import_ready(state: Any) -> None:
    state.open_import()
    state.choose_import_source(IMPORT_PHOTO)
    await Menu.handle_import_upload.fn(state, [_Upload(b"\xff\xd8\xff-photo")])


def _as(monkeypatch: pytest.MonkeyPatch, session: Any) -> None:
    async def who(self: Any) -> tuple[str, UUID | None, str]:
        return str(session["tenant"]), session["tenant"], "x@example.com"

    async def connection(self: Any) -> str:
        return f"conn-{session['tenant']}"

    monkeypatch.setattr(Menu, "_session", who)
    monkeypatch.setattr(Menu, "_connection_id", connection)


@pytest.mark.parametrize("fails", [False, True], ids=["answer", "error"])
async def test_a_late_file_read_is_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, fails: bool
) -> None:
    assert Menu in business_state_classes()

    def reader(source: Any, **_: Any) -> Any:
        gates.hold("a")
        if fails:
            raise RuntimeError("down")
        return _proposal(products=(FALAFEL,), label="menu de A.jpg")

    state, loaded = _record(monkeypatch, reader)
    _as(monkeypatch, session)
    await _import_ready(state)
    old = asyncio.create_task(_run(Menu.read_import_file, state))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    _load_menu(monkeypatch, state, loaded, B)
    await _import_ready(state)
    gates.release("a")
    await old
    assert state.import_error == "" and state.import_phase == IMPORT_PHOTO
    assert state._import_products == []


@pytest.mark.parametrize("fails", [True, False], ids=["error", "answer"])
async def test_a_late_menu_add_is_dropped(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, fails: bool
) -> None:
    def reader(source: Any, **_: Any) -> Any:
        return _proposal(products=(FALAFEL,))

    state, loaded = _record(monkeypatch, reader)
    _as(monkeypatch, session)
    await _import_ready(state)
    await _run(Menu.read_import_file, state)
    assert state.import_phase == IMPORT_REVIEW

    def user_id(tenant: Any, email: str) -> Any:
        gates.hold("a")
        if fails:
            raise RuntimeError("down")
        return A

    from Qualify.whatsapp_menu_provider import AddedProducts

    monkeypatch.setattr(menu, "user_id_for", user_id)
    monkeypatch.setattr(
        menu,
        "add_catalog_products",
        lambda *a, **k: AddedProducts(added=("first",), existing=(), failed=()),
    )
    monkeypatch.setattr(menu, "preview_catalog", lambda *a: [])
    monkeypatch.setattr(menu, "_notice_show_for", lambda *a: False)
    monkeypatch.setattr(menu, "_payment_options", lambda *a: None)
    old = asyncio.create_task(_run(Menu.add_import_products, state))
    await gates.entered("a")
    state.reset()
    session["tenant"] = B
    _load_menu(monkeypatch, state, loaded, B)
    await _import_ready(state)
    gates.release("a")
    await old
    assert state.import_add_error == "" and state._import_added == []


@pytest.mark.parametrize("meanwhile", ["reload", "business", "new-state", "starts-over"])
@pytest.mark.parametrize("fails", [False, True], ids=["answer", "error"])
async def test_an_archive_answers_only_where_it_was_asked(
    monkeypatch: pytest.MonkeyPatch, gates: Any, session: Any, meanwhile: str, fails: bool
) -> None:
    _wire_seasonal(monkeypatch, session)
    gateway = SeasonGateway()
    asked: list[Any] = []
    season = SeasonVM(key="navidad", label="Navidad")

    def archive(tenant: Any, brand: Any, key: str) -> None:
        gates.hold("a")
        asked.append(key)
        if fails:
            raise RuntimeError("down")

    async def read(self: Any, tenant: Any) -> Any:
        return [season], str(tenant), "CO", ("", None), {}, None

    gateway.archive = archive
    monkeypatch.setattr(seasonal, "gateway", lambda: gateway)
    monkeypatch.setattr(SeasonalState, "_read", read)
    state = SeasonalState()
    state._brand, state.seasons = str(A), [season]
    old = asyncio.create_task(drain(SeasonalState.archive.fn(Proxy(state), "navidad")))
    await gates.entered("a")
    if meanwhile == "reload":
        await drain(SeasonalState.load.fn(Proxy(state)))
    elif meanwhile == "business":
        session["tenant"] = B
    else:
        state.reset()
        state._brand, state.seasons = str(A), [season]
        if meanwhile == "new-state":
            session["tenant"] = B
    gates.release("a")
    events = await old
    assert asked == ["navidad"]  # what was asked for stays done
    if meanwhile != "reload":
        assert events == [] and state.seasons == [season] and state.action_error == ""
    elif fails:
        assert events == [] and state.action_error == seasonal.ACTION_FAILED
    else:
        assert len(events) == 1 and seasonal.UNDO_LABEL in str(events)
        assert state.action_error == ""


async def _preparing(two: Two, gates: Any, fails: bool = False) -> tuple[Any, Any]:
    """A panel on its last step, with «Preparar» on its way."""
    two.a.drawings[SHAWARMA] = [_ready(SHAWARMA)]
    state = Stickers()
    await _open_stickers(state)
    await _to_drawings(state)
    state.drawing_id = state.drawings[0].id
    state.own_on, state.own_text, state.picked = True, "Gracias", []
    state.flow_step = STEP_REVIEW

    def make(*args: Any, **kwargs: Any) -> None:
        if fails:
            raise RuntimeError("down")

    two.a.make_stickers = make
    two.hold = "make_stickers"
    old = asyncio.create_task(drain(Stickers.create.fn(Proxy(state))))
    await gates.entered("a")
    return state, old


@pytest.mark.parametrize("meanwhile", ["reopened", "closed"])
async def test_stickers_are_told_without_touching_the_panel(
    two: Two, gates: Any, session: Any, meanwhile: str
) -> None:
    state, old = await _preparing(two, gates)
    if meanwhile == "reopened":
        await _open_stickers(state)
    else:
        state._close()
    shown = (state.flow_open, state.flow_step)
    gates.release("a")
    events = await old
    assert sticker.STARTED_TOAST in str(events[0]) and len(events) == 2
    assert events[1] == SeasonalState.load
    assert (state.flow_open, state.flow_step) == shown and not state.creating


async def test_a_failure_is_told_with_the_panel_reopened(
    two: Two, gates: Any, session: Any
) -> None:
    state, old = await _preparing(two, gates, fails=True)
    await _open_stickers(state)
    gates.release("a")
    events = await old
    assert len(events) == 1 and state.flow_error == "" and not state.creating
    assert "toast" in str(events[0]) and sticker.STARTED_TOAST not in str(events[0])


@pytest.mark.parametrize("meanwhile", ["business", "starts-over", "new-state"])
@pytest.mark.parametrize("fails", [False, True], ids=["answer", "error"])
async def test_stickers_are_not_told_elsewhere(
    two: Two, gates: Any, session: Any, meanwhile: str, fails: bool
) -> None:
    state, old = await _preparing(two, gates, fails)
    if meanwhile == "business":
        session["tenant"] = B
    elif meanwhile == "starts-over":
        await _start_over(state, session)
    else:
        state.reset()
        await _open_stickers(state)  # the same business again
    gates.release("a")
    assert await old == []
    assert state.flow_open and state.flow_error == ""


@pytest.mark.parametrize(
    ("handler", "call", "needs"),
    [
        ("confirm", "confirm_review", "can_confirm"),
        ("another", "request_another", "can_another"),
        ("retry", "retry_review", "can_retry"),
    ],
)
@pytest.mark.parametrize("starts_over", [True, False], ids=["new-state", "same-state"])
@pytest.mark.parametrize("fails", [False, True], ids=["answer", "error"])
async def test_a_late_review_action_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    gates: Any,
    session: Any,
    handler: str,
    call: str,
    needs: str,
    starts_over: bool,
    fails: bool,
) -> None:
    async def identity(self: Any) -> Any:
        return session["tenant"], session["tenant"]

    asked: list[Any] = []
    read: list[Any] = []

    def action(*args: Any) -> None:
        gates.hold("a")
        asked.append(args[1])
        if fails:
            raise ValueError("text")

    monkeypatch.setattr(FinalReviewState, "_identity", identity)
    monkeypatch.setattr(module_review, call, action)
    monkeypatch.setattr(module_review, "load_final_panel", lambda *a: read.append(a))
    state = FinalReviewState()
    state.panel = FinalPanelVM(piece_id=str(A), **{needs: True})
    state._manifest = ("m",)
    old = asyncio.create_task(getattr(FinalReviewState, handler).fn(Proxy(state)))
    await gates.entered("a")
    if starts_over:
        state.reset()
    session["tenant"] = B
    gates.release("a")
    await old
    assert state.error == "" and state.success == "" and read == []
    assert asked == [A]  # what was asked for stays done
