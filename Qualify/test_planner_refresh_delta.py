"""m-25398453 — the Planificador's 30 s refresh sends only what changed.

The real background handlers run on the state as Reflex hands it to them (read-only outside
`async with self`) over the in-memory state manager, so the deltas measured are the ones Reflex
would emit (every `async with self` exit, computed vars included). `load_week` is a fake that
builds FRESH equal objects."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import fields, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from reflex.istate.manager.memory import StateManagerMemory
from reflex.istate.manager.token import BaseStateToken
from reflex.utils import format as rx_format
from reflex_base.event import EventHandler
from reflex_base.event.context import EventContext
from reflex_base.session import SessionTokenManager

from . import planner_state
from .auth_state import AuthState
from .campaign_provider import CampaignOptionVM
from .planner_provider import WeekData
from .planner_state import PlannerState
from .planner_vm import (
    PLAN_GOALS,
    STEP_LAST,
    STEP_POST,
    CardInput,
    ConnectionChoiceVM,
    DestinationChoiceVM,
    EventDetailVM,
    PostOptionVM,
    SeasonNoticeVM,
    TagVM,
    build_week,
    month_label,
    week_label,
)

TENANT = UUID("a0000000-0000-4000-8000-000025398453")
ZONE = ZoneInfo("America/Caracas")
MONDAY = date(2026, 12, 21)
TODAY = date(2026, 12, 24)
EVENTS = 24


def _post(n: int, **changes: Any) -> PostOptionVM:
    return replace(
        PostOptionVM(
            post_id=f"00000000-0000-4000-8000-{n:012d}",
            title=f"Promo de la semana {n}",
            caption_excerpt="Pide tu shawarma mixto con ensalada y bebida por un precio especial.",
            thumbnail_url=f"/r2media/thumb-token-{n:04d}-abcdefghijklmnopqrstuvwxyz",
            category_label="Producto",
            approval_label="Listo para publicar",
            approval_tone="ok",
            detail_href=f"/creative/pieza?pieza={n}",
            schedulable=True,
            category="producto",
            destinations=[DestinationChoiceVM(key="post", label="Publicación", available=True)],
            default_destination="post",
        ),
        **changes,
    )


def make_week(statuses: dict[int, str] | None = None, **overrides: Any) -> WeekData:
    """A full week, built from scratch on every call."""
    statuses = statuses or {}
    tags = [TagVM(id=str(UUID(int=i)), name=f"Etiqueta {i}", color="amber") for i in (1, 2, 3)]
    items = []
    for n in range(EVENTS):
        # Slots 0 and 1 of each day are one published batch (a folded group).
        day, slot = n % 7, n // 7
        local = datetime(2026, 12, 21 + day, 9, 0, tzinfo=ZONE) + timedelta(
            hours=max(slot - 1, 0) * 3, minutes=min(slot, 1) * 2
        )
        items.append(
            CardInput(
                event_id=f"e{n}",
                post_id=f"p{n}",
                scheduled_at=local.astimezone(UTC),
                status=statuses.get(n, "published" if slot < 2 else "scheduled"),
                overdue=False,
                connection_id="ig1",
                post_title=f"Publicación {n}",
                caption_excerpt="Ven hoy: dos por uno en ensaladas hasta las ocho de la noche.",
                approval="approved",
                thumbnail_url=f"/r2media/card-token-{n:04d}-abcdefghijklmnopqrstuvwxyz",
                detail_href=f"/creative/pieza?pieza=p{n}",
                tags=(tags[n % 3],),
                is_publishable=True,
            )
        )
    grid = build_week(
        monday=MONDAY,
        today=TODAY,
        zone=ZONE,
        items=items,
        connections={"ig1": ("instagram", "@arepera.demo")},
    )
    data = WeekData(
        monday_iso=MONDAY.isoformat(),
        week_label=week_label(MONDAY),
        month_label=month_label(MONDAY),
        tz_name="America/Caracas",
        today_iso=TODAY.isoformat(),
        days=grid.days,
        rows=grid.rows,
        unscheduled=[_post(n) for n in range(100, 108)],
        schedulable=[_post(n) for n in range(100, 130)],
        connections=[ConnectionChoiceVM(id="ig1", label="@arepera.demo", platform="instagram")],
        total_events=EVENTS,
        tenant_tz="America/Caracas",
        now_hhmm="10:00",
        tags=tags,
        campaigns=[CampaignOptionVM(id=f"c{i}", name=f"Navidad {i}", color="pink") for i in (1, 2)],
        auto_publish="on",
        season_notice=SeasonNoticeVM(
            season_key="navidad-2026",
            text="Navidad está cerca: crea tus stickers y videos.",
            action_label="Crear para Navidad",
            action_href="/brand/kit?crear=temporada",
        ),
    )
    return replace(data, **overrides)


def _handler_name(event: Any) -> str:
    return getattr(event, "handler", event).fn.__name__


class Session:
    """One tab: the real handlers on Reflex's own state, recording each emitted delta."""

    def __init__(self) -> None:
        self.manager = StateManagerMemory()
        sessions = SessionTokenManager("Qualify", secrets=(b"k" * 32,))
        self.session = sessions.create()
        self.token = sessions.create_client_token(self.session)
        self.deltas: list[dict[str, Any]] = []
        self.events: list[Any] = []  # what the last handler yielded

    async def _emit(self, _token: str, delta: dict[str, Any]) -> None:
        self.deltas.append(delta)

    async def _enqueue(self, _token: str, *_events: Any) -> None:
        raise AssertionError("no event should be enqueued")

    async def __aenter__(self) -> Session:
        context = EventContext(
            token=self.token,
            session_token=self.session,
            state_manager=self.manager,
            enqueue_impl=self._enqueue,
            emit_delta_impl=self._emit,
        )
        self._reset = EventContext.set(context)
        # Reflex takes the state under the lock and hands it to a background task once released.
        token = BaseStateToken(ident=self.token, cls=PlannerState)
        async with context.modify_state(token) as root:
            auth = await root.get_state(AuthState)
            auth.session_tenant_id = str(TENANT)
            auth._auth_user_id = str(TENANT)
            self.state = await root.get_state(PlannerState)
            root._clean()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        EventContext.reset(self._reset)
        await self.manager.close()

    async def run(self, handler: Any, **payload: Any) -> int:
        """Run one background handler; returns the bytes of the deltas it emitted."""
        self.deltas.clear()
        self.events = [e async for e in handler.fn(self.state, **payload)]
        return sum(len(rx_format.json_dumps(d).encode()) for d in self.deltas)

    async def follow(self, name: str) -> None:
        """Run the yielded event `name` with the payload it carries, as Reflex would."""
        (event,) = [e for e in self.events if _handler_name(e) == name]
        spec = event() if isinstance(event, EventHandler) else event
        payload = {key._js_expr: value._decode() for key, value in spec.args}
        await self.run(spec.handler, **payload)

    def yielded(self) -> list[str]:
        return [_handler_name(e) for e in self.events]

    async def load(self) -> int:
        return await self.run(PlannerState.load)

    async def refresh(self) -> int:
        return await self.run(PlannerState.refresh_week)

    def sent(self) -> set[str]:
        """The var names in the last run's deltas."""
        return {
            key.removesuffix("_rx_state_") for d in self.deltas for sub in d.values() for key in sub
        }


@pytest.fixture
def week(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What the fake `load_week` answers: `make_week(**week)`, or raises `week["fail"]`."""
    spec: dict[str, Any] = {}

    def fake_load_week(*_args: Any) -> WeekData:
        args = dict(spec)
        if failure := args.pop("fail", None):
            raise failure
        return make_week(**args)

    monkeypatch.setattr(planner_state, "load_week", fake_load_week)
    return spec


@pytest.fixture
async def session(week: dict[str, Any]) -> AsyncIterator[Session]:
    async with Session() as s:
        yield s


async def test_an_idle_refresh_sends_almost_nothing(session: Session, week: dict[str, Any]) -> None:
    first = await session.load()
    assert session.state.total_events == EVENTS and len(session.state.days) == 7
    assert session.state.loading is False and first > 10_000

    week["now_hhmm"] = "10:01"
    size = await session.refresh()

    assert session.state.now_hhmm == "10:01"
    assert size < 1024, f"{size} bytes: {sorted(session.sent())}"


async def test_one_changed_event_reaches_the_screen(session: Session, week: dict[str, Any]) -> None:
    await session.load()
    week["statuses"] = {20: "published"}
    await session.refresh()

    cards = {c.event_id: c for day in session.state.days for c in day.cards}
    assert cards["e20"].status_label == "Publicado"
    assert "days" in session.sent()


async def test_the_week_remembers_the_filters_it_was_read_with(session: Session) -> None:
    await session.load()
    assert session.state.week_filtered is False
    async with session.state:
        session.state.connection_filter = "c1"
    assert session.state.week_filtered is False  # nothing read yet with it
    await session.load()
    assert session.state.week_filtered is True


def _changed_days() -> list:
    days = make_week().days
    return [replace(days[0], title="Otro título"), *days[1:]]


def _changed_rows() -> list:
    rows = make_week().rows
    return [replace(rows[0], label="otra hora"), *rows[1:]]


CHANGES: dict[str, Callable[[], Any]] = {
    "monday_iso": lambda: "2026-12-28",
    "week_label": lambda: "Otra semana",
    "month_label": lambda: "Otro mes",
    "tz_name": lambda: "America/Bogota",
    "today_iso": lambda: "2026-12-25",
    "days": _changed_days,
    "rows": _changed_rows,
    "unscheduled": lambda: [_post(100, title="Cambió")],
    "schedulable": lambda: [_post(100, title="Cambió")],
    "connections": lambda: [ConnectionChoiceVM(id="ig2", label="@otra", platform="instagram")],
    "total_events": lambda: EVENTS + 1,
    "tenant_tz": lambda: "America/Bogota",
    "now_hhmm": lambda: "23:59",
    "tags": lambda: [TagVM(id="t9", name="Nueva", color="blue")],
    "campaigns": lambda: [CampaignOptionVM(id="c9", name="Nueva", color="blue")],
    "auto_publish": lambda: "off",
    "season_notice": lambda: SeasonNoticeVM(),
}


def test_the_changes_table_lists_every_week_data_field() -> None:
    assert set(CHANGES) == {f.name for f in fields(WeekData)}


@pytest.mark.parametrize("name", sorted(CHANGES))
async def test_a_changed_field_arrives(session: Session, week: dict[str, Any], name: str) -> None:
    await session.load()
    week[name] = CHANGES[name]()
    await session.refresh()

    assert session.state.get_value(name) == week[name]
    assert name in session.sent()


async def test_groups_and_tag_filter_are_still_pruned(
    session: Session, week: dict[str, Any]
) -> None:
    await session.load()
    group = next(g.key for day in session.state.days for g in day.groups if g.is_group)
    tags = [t.id for t in make_week().tags]
    async with session.state:
        session.state.open_groups = [group]
        session.state.tag_filter = tags[:2]

    await session.refresh()
    assert session.state.open_groups == [group] and session.state.tag_filter == tags[:2]
    assert not {"open_groups", "tag_filter"} & session.sent()

    week["statuses"] = {n: "scheduled" for n in range(EVENTS)}  # no batch is left
    week["tags"] = make_week().tags[1:]
    await session.refresh()
    assert session.state.open_groups == []
    assert session.state.tag_filter == tags[1:2]
    assert {"open_groups", "tag_filter"} <= session.sent()


async def test_a_good_refresh_clears_the_error_of_a_failed_one(
    session: Session, week: dict[str, Any]
) -> None:
    await session.load()
    week["fail"] = RuntimeError("db down")
    await session.refresh()
    assert session.state.load_error != ""

    del week["fail"]
    await session.refresh()
    assert session.state.load_error == ""
    assert "load_error" in session.sent()


async def test_a_refresh_with_nothing_new_emits_no_delta(session: Session) -> None:
    await session.load()
    await session.refresh()
    assert session.deltas == []


async def test_a_persisting_failure_sends_the_error_only_once(
    session: Session, week: dict[str, Any]
) -> None:
    await session.load()
    week["fail"] = RuntimeError("db down")
    await session.refresh()
    assert "load_error" in session.sent()

    await session.refresh()
    assert session.deltas == []
    assert session.state.load_error != ""


@pytest.fixture
def scheduled(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_schedule(_tenant: UUID, rows: list, **_kwargs: Any) -> tuple:
        return len(rows), [row.post_id for row in rows], ""

    monkeypatch.setattr(planner_state, "schedule_plan_rows", fake_schedule)


async def _submit(session: Session) -> None:
    """Confirm the open drawer, then run the reload `submit_form` asks for."""
    session.state._get_root_state()._clean()
    await session.run(PlannerState.submit_form)
    assert session.state.form_error == "" and session.state.form_open is False
    await session.follow("load")


async def _assign(session: Session) -> None:
    await session.load()
    async with session.state:
        session.state._open_assign(post_id=_post(100).post_id, day_iso="2099-01-05")
        session.state._add_post(_post(101).post_id)
        session.state.form_goals = [PLAN_GOALS[0].key]
        session.state._go_to(STEP_LAST)
    await _submit(session)


async def _move(session: Session, event_id: str) -> None:
    await session.load()
    async with session.state:
        session.state.detail = EventDetailVM(
            event_id=event_id,
            post_id="p20",
            local_date="2099-01-05",
            local_time="09:00",
            connection_id="ig1",
            destination="post",
        )
        session.state.reschedule_from_detail()
    await _submit(session)


def _stale_url(monkeypatch: pytest.MonkeyPatch, **params: str) -> None:
    """The address a handler and the events it chains still see after the drawer closed."""
    monkeypatch.setattr(PlannerState, "_url_param", lambda _self, key: params.get(key, ""))


def _address(monkeypatch: pytest.MonkeyPatch, flow: str, step: int, target: str = "") -> None:
    monkeypatch.setattr(planner_state, "scalar_param", lambda *_args: flow)
    monkeypatch.setattr(planner_state, "flow_param", lambda *_args: step)
    monkeypatch.setattr(planner_state, "uuid_param", lambda *_args: target)


@pytest.mark.usefixtures("scheduled")
async def test_a_refresh_after_scheduling_sends_almost_nothing(
    session: Session, week: dict[str, Any]
) -> None:
    await _assign(session)
    week["now_hhmm"] = "10:01"
    size = await session.refresh()
    assert size < 1024, f"{size} bytes: {sorted(session.sent())}"


@pytest.mark.usefixtures("scheduled")
async def test_back_after_scheduling_opens_an_empty_drawer(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _assign(session)
    _address(monkeypatch, "programar", 3)
    async with session.state:
        session.state.restore_flow()
    assert session.state.form_open and session.state.form_step == STEP_POST
    assert session.state.plan_items == []
    assert session.state.form_goals == [] and session.state.form_reached == STEP_POST


@pytest.mark.usefixtures("scheduled")
async def test_back_after_a_move_reads_the_event_again(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    event_id = str(UUID(int=20))
    await _move(session, event_id)

    _address(monkeypatch, "reprogramar", 2, event_id)
    async with session.state:
        event = session.state.restore_flow()
    assert session.state.form_open is False
    assert "open_reschedule" in str(event) and event_id in str(event)


@pytest.mark.usefixtures("scheduled")
@pytest.mark.parametrize("flow", ["programar", "reprogramar"])
async def test_the_reload_after_scheduling_does_not_reopen_the_drawer(
    session: Session, monkeypatch: pytest.MonkeyPatch, flow: str
) -> None:
    event_id = str(UUID(int=20))
    _stale_url(monkeypatch, flujo=flow, objeto=event_id)
    if flow == "programar":
        await _assign(session)
    else:
        await _move(session, event_id)

    assert "restore_address" not in session.yielded()
    assert session.state.form_open is False


async def test_any_other_load_still_restores_the_address(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stale_url(monkeypatch, flujo="reprogramar", objeto=str(UUID(int=20)))
    session.events = [PlannerState.load]  # the bare reference the other handlers yield
    await session.follow("load")
    assert "restore_address" in session.yielded()


async def test_a_manual_load_keeps_the_error_until_the_read_succeeds(
    session: Session, week: dict[str, Any]
) -> None:
    week["fail"] = RuntimeError("db down")
    await session.load()
    assert session.state.load_error != ""

    del week["fail"]
    await session.load()
    first = {key: value for sub in session.deltas[0].values() for key, value in sub.items()}
    assert first["loading_rx_state_"] is True and "load_error_rx_state_" not in first
    assert session.state.load_error == "" and "load_error" in session.sent()
