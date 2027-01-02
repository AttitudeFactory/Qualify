"""m-25434919 (founder, 2026-12-29): «Tu semana» opens in the business's own zone; what was
already planned goes out at the same moment and only the hour shown changes. A form shows,
checks and saves in ONE zone, the one it opened with. The real provider and
`PlannerService` over memory; no database, no network."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from qualify_api.planner.service import InvalidSchedule

from . import planner_drawer, planner_page, planner_provider, planner_state
from .auth_state import AuthState
from .mentions_provider import DISPLAY_ZONE
from .planner_provider import event_detail, load_week, reschedule_event, schedule_post, view_zone
from .planner_state import MODE_RESCHEDULE, PlannerState
from .planner_vm import ConnectionChoiceVM, EventDetailVM, now_slot
from .test_planner_refresh_delta import (  # noqa: F401 — fixtures
    Session,
    _address,
    _post,
    session,
    week,
)
from .test_waiting_counts import CONN, TENANT, _World

BOGOTA, CARACAS, MONTEVIDEO = "America/Bogota", "America/Caracas", "America/Montevideo"
#: Monday 13 July 2099, 03:30 UTC: still Sunday 12 in Bogotá and Caracas, Monday in Montevideo
NIGHT = datetime(2099, 7, 13, 3, 30, tzinfo=UTC)
_REAL_VIEW_ZONE = view_zone


class _ZonedWorld(_World):
    """One business with two approved pieces, the first one planned at a known instant."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        super().__init__(monkeypatch, "promocional", "promocional")
        self.zone = CARACAS
        monkeypatch.setattr(planner_provider, "view_zone", _REAL_VIEW_ZONE)
        monkeypatch.setattr(planner_provider, "tenant_timezone", lambda _t: self.zone)
        monkeypatch.setattr(planner_provider, "acting_user_id", lambda _t: UUID(int=7))
        # the membership check of «Confirmar» is not what is under test
        monkeypatch.setattr(planner_state, "acting_session", lambda _login: nullcontext())
        self.event_id = self.schedule(0)
        self.put(NIGHT)

    def put(self, at: datetime) -> None:
        self.repo._rows[self.event_id] = replace(self.row, scheduled_at=at)

    @property
    def row(self) -> Any:
        return self.repo._rows[self.event_id]


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _ZonedWorld:
    return _ZonedWorld(monkeypatch)


# -- what is shown ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("zone", "monday", "day", "hour"),
    [
        (BOGOTA, "2099-07-06", "2099-07-12", "22:30"),
        (CARACAS, "2099-07-06", "2099-07-12", "23:30"),
        (MONTEVIDEO, "2099-07-13", "2099-07-13", "00:30"),
    ],
)
def test_each_business_opens_in_its_zone_and_the_stored_instant_stays(
    world: _ZonedWorld, zone: str, monday: str, day: str, hour: str
) -> None:
    world.zone = zone
    before = world.row
    data = load_week(TENANT, day, "all")
    assert (data.tz_name, data.tenant_tz) == (zone, zone)
    # near midnight the day, and here the week, are the business's too
    assert data.monday_iso == monday and data.total_events == 1
    detail = event_detail(TENANT, str(world.event_id))
    assert (detail.local_date, detail.local_time, detail.tz_name) == (day, hour, zone)
    city = {BOGOTA: "Bogotá", CARACAS: "Caracas", MONTEVIDEO: "Montevideo"}[zone]
    assert detail.when_label.endswith(f" · Hora de {city}")
    assert world.row == before


def test_a_pick_for_the_session_wins_and_an_invalid_one_is_ignored(world: _ZonedWorld) -> None:
    world.zone = BOGOTA
    assert view_zone(TENANT, "") == BOGOTA
    assert view_zone(TENANT, "Europe/Madrid") == "Europe/Madrid"
    assert view_zone(TENANT, "not/a-zone") == BOGOTA
    data = load_week(TENANT, "", "all", "Europe/Madrid")
    assert (data.tz_name, data.tenant_tz) == ("Europe/Madrid", BOGOTA)
    assert load_week(TENANT, "", "all", "not/a-zone").tz_name == BOGOTA


@pytest.mark.parametrize("stored", ["Bogotá", "America", "not/a-zone"])
def test_a_stored_text_that_is_no_zone_never_breaks_the_page(
    world: _ZonedWorld, stored: str
) -> None:
    world.zone = stored
    data = load_week(TENANT, "", "all")
    assert (data.tz_name, data.tenant_tz) == ("UTC", "UTC")


def test_mentions_keeps_the_hour_it_showed() -> None:
    assert DISPLAY_ZONE == ZoneInfo(CARACAS)


# -- what is saved ------------------------------------------------------------------------


def test_the_hour_is_saved_in_the_zone_the_form_showed(world: _ZonedWorld) -> None:
    """A tab from before the deploy shows Caracas; the business is in Bogotá."""
    world.zone = BOGOTA
    reschedule_event(TENANT, str(world.event_id), "2099-07-14", "16:35", str(CONN), CARACAS)
    assert world.row.scheduled_at == datetime(2099, 7, 14, 20, 35, tzinfo=UTC)
    assert world.row.scheduled_tz == CARACAS
    post = str(world.posts[1].post_id)
    known = set(world.repo._rows)
    schedule_post(TENANT, post, "2099-07-14", "16:35", str(CONN), CARACAS)
    schedule_post(TENANT, post, "2099-07-15", "16:35", str(CONN), "")
    new = [row for key, row in world.repo._rows.items() if key not in known]
    assert sorted(r.scheduled_at for r in new) == [
        datetime(2099, 7, 14, 20, 35, tzinfo=UTC),
        datetime(2099, 7, 15, 21, 35, tzinfo=UTC),  # no zone said: the business's own
    ]


def test_saving_in_a_zone_that_does_not_exist_is_refused(world: _ZonedWorld) -> None:
    before = dict(world.repo._rows)
    with pytest.raises(InvalidSchedule):
        reschedule_event(TENANT, str(world.event_id), "2099-07-14", "09:00", str(CONN), "not/a")
    with pytest.raises(InvalidSchedule):
        schedule_post(
            TENANT, str(world.posts[1].post_id), "2099-07-14", "09:00", str(CONN), "not/a"
        )
    assert world.repo._rows == before
    with pytest.raises(Exception, match="not/a"):  # «Ahora» guesses no zone either
        now_slot("not/a", datetime.now(UTC))


@pytest.mark.parametrize("zone", [BOGOTA, CARACAS, MONTEVIDEO, "Europe/Madrid"])
def test_a_move_without_edits_keeps_the_exact_instant(world: _ZonedWorld, zone: str) -> None:
    at = NIGHT.replace(second=41, microsecond=7)  # «Ahora» and imports leave seconds
    world.put(at)
    world.zone = zone
    shown = event_detail(TENANT, str(world.event_id))
    reschedule_event(
        TENANT, shown.event_id, shown.local_date, shown.local_time, str(CONN), shown.tz_name
    )
    assert world.row.scheduled_at == at


def test_a_zone_with_clock_changes(world: _ZonedWorld) -> None:
    """New York: the offset is each day's, the repeated hour keeps its pass, and an hour
    the clock skips is refused."""
    world.zone = "America/New_York"
    for day, hour in (("2099-07-14", 13), ("2099-01-14", 14)):  # UTC-4 and UTC-5
        reschedule_event(TENANT, str(world.event_id), day, "09:00", str(CONN), world.zone)
        assert world.row.scheduled_at.hour == hour
        assert event_detail(TENANT, str(world.event_id)).local_time == "09:00"
    second_pass = datetime(2099, 11, 1, 6, 30, tzinfo=UTC)  # 1:30 a. m. for the second time
    world.put(second_pass)
    shown = event_detail(TENANT, str(world.event_id))
    assert (shown.local_date, shown.local_time) == ("2099-11-01", "01:30")
    reschedule_event(TENANT, shown.event_id, "2099-11-01", "01:30", str(CONN), world.zone)
    assert world.row.scheduled_at == second_pass
    with pytest.raises(InvalidSchedule):
        reschedule_event(TENANT, shown.event_id, "2099-03-08", "02:30", str(CONN), world.zone)


# -- the form keeps its zone --------------------------------------------------------------


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def fake(_tenant: UUID, rows: list, **kwargs: Any) -> tuple:
        calls.append({"rows": rows, **kwargs})
        return len(rows), [row.post_id for row in rows], ""

    monkeypatch.setattr(planner_state, "schedule_plan_rows", fake)
    return calls


async def _submit(tab: Session) -> None:
    tab.state._get_root_state()._clean()
    await tab.run(PlannerState.submit_form)
    assert tab.state.form_error == ""


async def _country_changes(tab: Session, spec: dict[str, Any]) -> None:
    spec.update(tz_name=BOGOTA, tenant_tz=BOGOTA)
    await tab.load()  # `refresh_week` waits while a form is open; a full load does not
    assert tab.state.tz_name == BOGOTA


@pytest.mark.parametrize("now", [False, True])
async def test_a_form_open_while_the_week_changes_zone_saves_what_it_showed(
    session: Session,  # noqa: F811
    week: dict[str, Any],  # noqa: F811
    saved: list[dict[str, Any]],
    now: bool,
) -> None:
    await session.load()  # Caracas
    async with session.state:
        post_id = session.state.schedulable[0].post_id
        session.state._open_assign(post_id=post_id, day_iso="2099-01-05", hour=9, now=now)
    await _country_changes(session, week)
    assert session.state.form_tz_city == "Caracas" and session.state.tz_city_label == "Bogotá"
    before = datetime.now(UTC)
    await _submit(session)
    (call,) = saved
    assert call["view_tz"] == CARACAS
    row = call["rows"][0]
    if now:
        at = datetime.fromisoformat(f"{row.date}T{row.time}").replace(tzinfo=ZoneInfo(CARACAS))
        assert 0 < (at - before).total_seconds() <= 130  # minutes away, never an hour
    else:
        assert (row.date, row.time) == ("2099-01-05", "09:00")
    async with session.state:  # the next form opens in the zone now on screen
        session.state._open_assign()
    assert session.state.form_tz_city == "Bogotá"


async def test_a_quiet_refresh_already_reading_does_not_move_the_form(
    session: Session,  # noqa: F811
    week: dict[str, Any],  # noqa: F811
    saved: list[dict[str, Any]],
) -> None:
    await session.load()
    week.update(tz_name=BOGOTA, tenant_tz=BOGOTA)
    refresh = PlannerState._load_week(session.state, quiet=True)
    async with session.state:  # opened between the refresh's check and its answer
        post_id = session.state.schedulable[0].post_id
        session.state._open_assign(post_id=post_id, day_iso="2099-01-05", hour=9)
    async for _ in refresh:
        pass
    assert session.state.tz_name == BOGOTA and session.state.form_tz_city == "Caracas"
    await _submit(session)
    assert saved[0]["view_tz"] == CARACAS


async def test_a_form_saved_before_its_zone_was_kept_takes_the_one_on_screen(
    session: Session,  # noqa: F811
    week: dict[str, Any],  # noqa: F811
    saved: list[dict[str, Any]],
) -> None:
    await session.load()
    async with session.state:
        post_id = session.state.schedulable[0].post_id
        session.state._open_assign(post_id=post_id, day_iso="2099-01-05", hour=9)
        session.state._form_tz = ""  # the tab's state as the old version stored it
    assert session.state.form_tz_city == "Caracas"
    await _country_changes(session, week)
    assert session.state.form_tz_city == "Caracas"
    await _submit(session)
    assert saved[0]["view_tz"] == CARACAS


async def test_a_move_from_a_stale_tab_saves_in_the_zone_of_its_detail(
    session: Session,  # noqa: F811
    saved: list[dict[str, Any]],
) -> None:
    """The week was read in Caracas before the deploy; the event is read after it."""
    await session.load()
    async with session.state:
        session.state.detail = planner_state.EventDetailVM(
            event_id="e1",
            post_id="p1",
            local_date="2099-01-05",
            local_time="09:00",
            tz_name=BOGOTA,
            connection_id="ig1",
            destination="post",
        )
        session.state.reschedule_from_detail()
    assert session.state.tz_name == CARACAS and session.state.form_tz_city == "Bogotá"
    await _submit(session)
    assert saved[0]["mode"] == MODE_RESCHEDULE and saved[0]["view_tz"] == BOGOTA


async def test_saving_leaves_nothing_to_ask_about(
    session: Session,  # noqa: F811
    saved: list[dict[str, Any]],
) -> None:
    """m-25465482: the question and what the form opened with do not outlive «Programar»."""
    await session.run(PlannerState.load)
    async with session.state:
        session.state.detail = EventDetailVM(
            event_id="0000e000-0000-4000-8000-000000000000",
            post_id="p1",
            local_date="2099-07-14",
            local_time="09:00",
            tz_name=BOGOTA,
            connection_id="ig1",
            destination="post",
        )
        session.state.reschedule_from_detail()
        session.state.form_leave_open = True
    await _submit(session)
    assert not session.state.form_leave_open and session.state._form_start == ([], [])


async def test_no_week_ever_read_saves_nothing(
    session: Session,  # noqa: F811
    saved: list[dict[str, Any]],
) -> None:
    async with session.state:
        session.state._open_assign()
    session.state._get_root_state()._clean()
    await session.run(PlannerState.submit_form)
    assert session.state.form_error != "" and saved == []


def test_the_form_checks_the_day_and_hour_on_its_own_clock() -> None:
    state = PlannerState()
    state.tz_name, state.today_iso, state.now_hhmm = CARACAS, "2026-10-23", "15:10"
    state._reset_form()
    assert (state.form_today_iso, state._form_clock()[1]) == ("2026-10-23", "15:10")
    state.tz_name = "Pacific/Kiritimati"  # UTC+14: its today is not Caracas's half the day
    local = datetime.now(ZoneInfo(CARACAS))
    assert state._form_clock() == (local.date().isoformat(), local.strftime("%H:%M"))


# -- the picker -----------------------------------------------------------------------------


async def test_picking_the_business_zone_is_dropped_by_the_load(
    session: Session,  # noqa: F811
) -> None:
    await session.load()  # the business is in Caracas
    async with session.state:
        session.state.choose_tz(CARACAS)
        assert session.state.view_tz == CARACAS and session.state.tz_name == CARACAS
    await session.load()
    assert session.state.view_tz == "" and session.state.tz_city_label == "Caracas"


async def test_a_pick_is_kept_when_the_business_zone_on_screen_is_stale(
    session: Session,  # noqa: F811
    week: dict[str, Any],  # noqa: F811
) -> None:
    await session.load()  # Caracas, until the country changes behind the tab
    week["tenant_tz"] = BOGOTA
    async with session.state:
        session.state.choose_tz(CARACAS)
    week["tz_name"] = CARACAS
    await session.load()
    assert session.state.view_tz == CARACAS and session.state.tz_city_label == "Caracas"


def test_a_lone_suggestion_listed_below_is_hidden() -> None:
    state = PlannerState()
    assert not state.tz_suggestions_shown  # nothing read yet
    state.tenant_tz = state.tz_name = BOGOTA
    assert not state.tz_suggestions_shown and state.tz_results[0].value == BOGOTA
    state.tz_query = "bogota"
    assert not state.tz_suggestions_shown
    state.tz_query = "madrid"  # the search leaves the current zone out: it stays above
    assert state.tz_suggestions_shown and [o.value for o in state.tz_suggestions] == [BOGOTA]
    state.tz_query, state.tz_name = "", MONTEVIDEO
    assert state.tz_suggestions_shown


def test_the_drawer_says_whose_hour_it_is() -> None:
    chip = str(planner_drawer._step_schedule())
    assert chip.count('"Hora de "+') >= 2 and "form_tz_city" in chip


# -- a tab open across the deploy ---------------------------------------------------------

#: 9:00 a. m. in Caracas, 8:00 a. m. in Bogotá
MORNING = datetime(2099, 7, 14, 13, 0, tzinfo=UTC)


async def _old_tab(tab: Session, world: _ZonedWorld, spec: dict[str, Any]) -> Any:
    """A tab as the version before the deploy left it: the week read in Caracas, and the
    event's detail without its zone."""
    world.put(MORNING)
    spec.update(
        connections=[ConnectionChoiceVM(id=str(CONN), label="@demo", platform="instagram")],
        schedulable=[_post(100, post_id=str(world.posts[0].post_id))],
    )
    detail = event_detail(TENANT, str(world.event_id), CARACAS)
    await tab.load()
    async with tab.state:
        auth = await tab.state.get_state(AuthState)
        auth.session_tenant_id = auth._auth_user_id = str(TENANT)
        tab.state.detail = replace(detail, tz_name="")
    return detail


async def _business_in_bogota_after_the_deploy(world: _ZonedWorld, spec: dict[str, Any]) -> None:
    world.zone = BOGOTA
    spec.update(tz_name=BOGOTA, tenant_tz=BOGOTA)


async def test_a_move_left_with_back_and_reopened_keeps_its_instant(
    session: Session,  # noqa: F811
    week: dict[str, Any],  # noqa: F811
    world: _ZonedWorld,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _old_tab(session, world, week)
    async with session.state:
        session.state.reschedule_from_detail()
        session.state.leave_flow()
        session.state._form_tz = ""  # the old version had no such field
    await _business_in_bogota_after_the_deploy(world, week)
    await session.load()
    _address(monkeypatch, "reprogramar", 2, str(world.event_id))
    async with session.state:
        session.state.restore_flow()
    assert session.state.form_open
    await _submit(session)
    assert world.row.scheduled_at == MORNING
    assert session.state._form_tz == ""  # saved: the next form is in the zone on screen
    async with session.state:
        session.state._open_assign()
    assert session.state.form_tz_city == "Bogotá"


async def test_a_detail_open_while_the_week_changes_zone_moves_nothing(
    session: Session,  # noqa: F811
    week: dict[str, Any],  # noqa: F811
    world: _ZonedWorld,
) -> None:
    await _old_tab(session, world, week)
    async with session.state:
        session.state.detail_open = True
    await _business_in_bogota_after_the_deploy(world, week)
    await session.refresh()
    assert session.state.tz_name == BOGOTA
    async with session.state:
        session.state.reschedule_from_detail()
    assert session.state.plan_items[0].time == "09:00"
    await _submit(session)
    assert world.row.scheduled_at == MORNING


async def test_a_new_form_after_a_discarded_one_uses_the_zone_on_screen(
    session: Session,  # noqa: F811
    week: dict[str, Any],  # noqa: F811
    world: _ZonedWorld,
) -> None:
    await _old_tab(session, world, week)
    async with session.state:
        session.state.reschedule_from_detail()
        session.state.close_form()
        session.state._form_tz = ""
    await _business_in_bogota_after_the_deploy(world, week)
    await session.load()
    known = set(world.repo._rows)
    async with session.state:
        session.state._open_assign(
            post_id=str(world.posts[0].post_id), day_iso="2099-07-15", hour=9
        )
    assert session.state.form_tz_city == "Bogotá"
    await _submit(session)
    (new,) = [row for key, row in world.repo._rows.items() if key not in known]
    assert new.scheduled_at == datetime(2099, 7, 15, 14, 0, tzinfo=UTC)
    assert world.row.scheduled_at == MORNING


def test_the_city_is_named_for_any_zone_and_a_zone_is_never_a_filter() -> None:
    state = PlannerState()
    assert state.tz_city_label == ""  # nothing read yet
    state.tenant_tz = state.tz_name = BOGOTA
    state.view_tz = BOGOTA  # an old session's pick, equal to the business's zone
    assert state.tz_city_label == "Bogotá" and state.filters_active_count == 0
    state.tz_name = state.view_tz = CARACAS
    assert state.tz_city_label == "Caracas" and state.filters_active_count == 0
    state.tenant_tz = "America/Buenos_Aires"
    state.tz_name = state.view_tz = "America/Argentina/Buenos_Aires"
    assert state.tz_city_label == "Buenos Aires"
    assert state.filters_active_count == 0  # two names of one zone


def test_the_week_says_whose_hours_it_shows_in_any_zone() -> None:
    toolbar = str(planner_page._toolbar())
    line = toolbar[: toolbar.index('"Horas de "+')]
    # the only condition is having a city, never being another zone than the business's
    assert line[line.rindex("isTrue(") :].startswith(
        "isTrue(" + str(PlannerState.tz_city_label) + ")?"
    )


def test_suggestions_are_the_business_zone_then_the_one_on_screen() -> None:
    state = PlannerState()
    state.tenant_tz = state.tz_name = BOGOTA
    assert [o.value for o in state.tz_suggestions] == [BOGOTA]
    state.tz_name = MONTEVIDEO
    assert [o.value for o in state.tz_suggestions] == [BOGOTA, MONTEVIDEO]
    state.tz_query = "caracas"
    assert CARACAS in {o.value for o in state.tz_results}  # still one search away


@pytest.mark.parametrize("old_pick", [CARACAS, "not/a-zone"])
async def test_an_old_pick_that_changes_nothing_is_dropped(
    session: Session,  # noqa: F811
    old_pick: str,
) -> None:
    async with session.state:
        session.state.view_tz = old_pick
    await session.load()  # the business is in Caracas
    assert session.state.view_tz == "" and session.state.tz_city_label == "Caracas"


async def test_a_real_pick_survives_the_load(
    session: Session,  # noqa: F811
    week: dict[str, Any],  # noqa: F811
) -> None:
    week["tz_name"] = "Europe/Madrid"
    async with session.state:
        session.state.view_tz = "Europe/Madrid"
    await session.load()
    assert session.state.view_tz == "Europe/Madrid" and session.state.tz_city_label == "Madrid"
