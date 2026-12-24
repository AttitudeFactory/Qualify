"""m-25398265: «Tu semana»'s notice and its button, «Por programar» and the menu's number
count the same publications: the ones still waiting for their first date. The real
`PlannerService` over memory feeds both providers; no database, no network."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from qualify_api.planner.post_reader import ApprovalStatus, PostSummary
from qualify_api.planner.repository import MemoryPlannerRepository
from qualify_api.planner.service import PlannerService

from . import pending_provider, planner_provider
from .planner_state import PlannerState
from .planner_vm import (
    ALL_DATED_BODY,
    NO_APPROVED_BODY,
    ConnectionChoiceVM,
    SeasonNoticeVM,
    repeat_note,
)

TENANT, BRAND, CONN, USER = uuid4(), uuid4(), uuid4(), uuid4()


class _Posts:
    """The brand's POSTs, their history read from the events as `DraftPostReader` does."""

    def __init__(self, repo: MemoryPlannerRepository, posts: Iterable[PostSummary]) -> None:
        self._repo = repo
        self._posts = {p.post_id: p for p in posts}

    def _read(self, post: PostSummary) -> PostSummary:
        states = [
            e.status for e in self._repo.list_for_post(tenant_id=TENANT, post_id=post.post_id)
        ]
        return replace(
            post,
            times_published=states.count("published"),
            has_live_event=bool({"scheduled", "publishing"} & set(states)),
        )

    def get(self, *, tenant_id: UUID, post_id: UUID) -> PostSummary | None:
        post = self._posts.get(post_id)
        return self._read(post) if post is not None else None

    def get_many(self, *, tenant_id: UUID, post_ids: Iterable[UUID]) -> dict[UUID, PostSummary]:
        return {i: self._read(self._posts[i]) for i in post_ids}

    def list_schedulable(self, *, tenant_id: UUID, brand_id: UUID) -> list[PostSummary]:
        return [self._read(p) for p in self._posts.values()]

    list_for_brand = list_schedulable


class _Connections:
    def status(self, *, tenant_id: UUID, connection_id: UUID) -> str:
        return "active"

    def platform(self, *, tenant_id: UUID, connection_id: UUID) -> str:
        return "instagram"


class _World:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, *reuse_types: str) -> None:
        self.posts = [
            PostSummary(
                post_id=uuid4(),
                brand_id=BRAND,
                title=f"Pieza {i}",
                approval=ApprovalStatus.APPROVED,
                is_publishable=True,
                reuse_type=reuse_type,
                category="galeria",
                media_types=("IMAGE",),
                image_size=(1080, 1350),
                lifecycle_status="approved",
            )
            for i, reuse_type in enumerate(reuse_types)
        ]
        self.repo = MemoryPlannerRepository()
        self.service = PlannerService(
            repository=self.repo,
            posts=_Posts(self.repo, self.posts),
            connections=_Connections(),
        )
        account = ConnectionChoiceVM(id=str(CONN), label="@bianki", platform="instagram")
        fakes = {
            "production_planner_service": lambda: self.service,
            "default_brand_id": lambda _t: BRAND,
            "tenant_timezone": lambda _t: "America/Caracas",
            "view_zone": lambda _t, _z: "America/Caracas",
            "_connection_index": lambda _t: (
                {str(CONN): ("instagram", "@bianki")},
                [account],
            ),
            "_permalinks": lambda _t, _ids: {},
            "brand_campaign_options": lambda _t, _b: [],
            "calendar_worker": lambda: SimpleNamespace(
                status=lambda: SimpleNamespace(covers=lambda _t: True)
            ),
            "production_heartbeat_store": lambda: None,
            "season_notice": lambda _t, _b: SeasonNoticeVM(),
        }
        for name, fake in fakes.items():
            monkeypatch.setattr(planner_provider, name, fake)
        monkeypatch.setattr(pending_provider, "production_planner_service", lambda: self.service)
        monkeypatch.setattr(pending_provider, "default_brand_id", lambda _t: BRAND)

    def schedule(self, index: int, *, days: int = 1) -> UUID:
        return self.service.schedule(
            tenant_id=TENANT,
            brand_id=BRAND,
            post_id=self.posts[index].post_id,
            connection_id=CONN,
            scheduled_at=datetime.now(UTC) + timedelta(days=days),
            scheduled_tz="America/Caracas",
            user_id=USER,
        ).id

    def set_status(self, event_id: UUID, status: str) -> None:
        self.repo._rows[event_id] = replace(self.repo._rows[event_id], status=status)

    def week(self) -> PlannerState:
        data = planner_provider.load_week(TENANT, "", "all")
        state = PlannerState()
        state.unscheduled, state.schedulable = data.unscheduled, data.schedulable
        state.connections = data.connections
        state.monday_iso, state.today_iso = data.monday_iso, data.today_iso
        return state

    def assert_waiting(self, count: int) -> PlannerState:
        """The four places, read as the screen reads them, say the same number."""
        state = self.week()
        assert state.waiting_count == count  # the notice, its button, «Por programar»
        assert state.unscheduled_count == count  # the panel's title
        assert state.has_waiting is (count > 0)
        assert pending_provider.read_publications(TENANT).schedule == count  # the menu
        if count:
            state.open_assign_waiting()  # the button picks exactly those
            assert len(state.plan_items) == count
        return state


def test_a_recurring_piece_leaves_every_counter_once_it_has_its_date(monkeypatch) -> None:
    world = _World(monkeypatch, "recurrente", "recurrente", "promocional")
    world.assert_waiting(3)
    first = world.schedule(0)
    world.assert_waiting(2)
    world.schedule(1)
    world.schedule(2)
    world.assert_waiting(0)
    world.set_status(first, "published")
    world.assert_waiting(0)


def test_a_cancelled_or_failed_only_date_puts_it_back_in_every_counter(monkeypatch) -> None:
    world = _World(monkeypatch, "recurrente", "promocional")
    cancelled, failed = world.schedule(0), world.schedule(1)
    world.assert_waiting(0)
    world.service.cancel_and_delete(tenant_id=TENANT, event_id=cancelled)
    world.assert_waiting(1)
    world.set_status(failed, "failed")
    world.assert_waiting(2)


def test_the_owner_can_still_repeat_it_by_choosing_it(monkeypatch) -> None:
    world = _World(monkeypatch, "recurrente")
    post_id = str(world.posts[0].post_id)
    first = world.schedule(0)
    state = world.assert_waiting(0)
    assert state.waiting_body == ALL_DATED_BODY  # and the empty week says where
    # «Nueva publicación»: listed, choosable, and said to have its date already
    [tile] = state.form_tiles
    assert (tile.post_id, tile.schedulable, tile.repeat_note) == (post_id, True, "Ya tiene fecha")
    # «Aprobados» («Elegir día y hora») and «Volver a programar» offer it
    assert (tile.card_state, tile.card_action_label) == ("ready", "Elegir día y hora")
    assert state.schedulable_ids == [post_id]
    state.open_assign_for_post(post_id)
    assert state.form_selected_ids == [post_id]

    world.set_status(first, "published")
    [tile] = world.assert_waiting(0).form_tiles
    assert tile.repeat_note == "Ya salió"
    world.schedule(0, days=3)
    [tile] = world.assert_waiting(0).form_tiles
    assert tile.repeat_note == "Ya tiene fecha"


def test_a_one_shot_piece_keeps_its_tile_and_the_empty_text(monkeypatch) -> None:
    world = _World(monkeypatch, "promocional")
    world.schedule(0)
    state = world.assert_waiting(0)
    assert state.waiting_body == NO_APPROVED_BODY
    assert [t.repeat_note for t in state.form_tiles] == [""]


def test_the_note_waits_until_the_whole_package_has_its_dates() -> None:
    def note(state: str, port: str = "", *, live: bool = True, times: int = 0) -> str:
        return repeat_note(state, in_calendar=live, times_published=times, next_port=port)

    assert note("schedulable") == "Ya tiene fecha"
    assert note("schedulable", "story") == ""  # one output still waits for its first date
    assert note("schedulable", live=False) == ""
    assert note("schedulable", live=False, times=2) == "Ya salió"
    assert note("used") == ""


def test_the_drawers_tile_says_the_note() -> None:
    source = (Path(__file__).parent / "planner_drawer.py").read_text()
    tile = source[source.index("def _tile(") : source.index("def _legend")]
    assert "rx.text(post.repeat_note" in tile
    assert '" · " + post.repeat_note' in tile  # read aloud too
