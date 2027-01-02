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
from qualify_api.planner.rules import EXECUTION_WINDOW, is_expired_scheduled
from qualify_api.planner.service import PlannerService

from . import pending_provider, planner_provider
from .planner_state import PlannerState
from .planner_vm import (
    ALL_DATED_BODY,
    ALL_DATED_REPEAT_BODY,
    BLOCKED_MANY_BODY,
    BLOCKED_ONE_BODY,
    CREATE_ACTION,
    HAS_DATE_NOTE,
    NO_APPROVED_BODY,
    WENT_OUT_NOTE,
    ConnectionChoiceVM,
    SeasonNoticeVM,
)

TENANT, BRAND, CONN, USER = uuid4(), uuid4(), uuid4(), uuid4()


class _Posts:
    """The brand's POSTs, their history read from the events as `DraftPostReader` does."""

    def __init__(self, repo: MemoryPlannerRepository, posts: Iterable[PostSummary]) -> None:
        self._repo = repo
        self._posts = {p.post_id: p for p in posts}

    def _read(self, post: PostSummary) -> PostSummary:
        now = datetime.now(UTC)
        states = [
            e.status
            for e in self._repo.list_for_post(tenant_id=TENANT, post_id=post.post_id)
            if not is_expired_scheduled(status=e.status, scheduled_at=e.scheduled_at, now=now)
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
        account = ConnectionChoiceVM(id=str(CONN), label="@arepera.demo", platform="instagram")
        fakes = {
            "production_planner_service": lambda: self.service,
            "default_brand_id": lambda _t: BRAND,
            "tenant_timezone": lambda _t: "America/Caracas",
            "view_zone": lambda _t, _z: "America/Caracas",
            "_connection_index": lambda _t: (
                {str(CONN): ("instagram", "@arepera.demo")},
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

    def expire(self, event_id: UUID) -> None:
        past = datetime.now(UTC) - EXECUTION_WINDOW - timedelta(minutes=1)
        self.repo._rows[event_id] = replace(self.repo._rows[event_id], scheduled_at=past)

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


def test_loading_the_week_reads_the_schedulable_posts_once(monkeypatch) -> None:
    world = _World(monkeypatch, "recurrente", "promocional")
    reads: list[UUID] = []
    read = world.service._posts.list_schedulable

    def counted(*, tenant_id: UUID, brand_id: UUID) -> list[PostSummary]:
        reads.append(brand_id)
        return read(tenant_id=tenant_id, brand_id=brand_id)

    monkeypatch.setattr(world.service._posts, "list_schedulable", counted)
    world.week()
    assert reads == [BRAND]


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
    assert state.waiting_body == ALL_DATED_REPEAT_BODY  # and the empty week says where
    # «Programar publicación»: listed, choosable, and said to have its date already
    [tile] = state.form_tiles
    assert (tile.post_id, tile.schedulable, tile.repeat_note) == (post_id, True, HAS_DATE_NOTE)
    # «Aprobados» («Elegir día y hora») and «Volver a programar» offer it
    assert (tile.card_state, tile.card_action_label) == ("ready", "Elegir día y hora")
    assert state.schedulable_ids == [post_id]
    state.open_assign_for_post(post_id)
    assert state.form_selected_ids == [post_id]
    # «¿Cuándo sale?»: the date it has stays; a weekly series adds more than one
    [row] = state.plan_rows
    assert row.other_date_note == (
        "Ya está programada, y eso no cambia. Con esta saldrá una vez más."
    )
    state._update_item(post_id, repeat=True)
    [row] = state.plan_rows
    assert row.other_date_note == "Ya está programada, y eso no cambia."

    world.set_status(first, "published")
    [tile] = world.assert_waiting(0).form_tiles
    assert tile.repeat_note == WENT_OUT_NOTE
    world.schedule(0, days=3)
    [tile] = world.assert_waiting(0).form_tiles
    assert tile.repeat_note == HAS_DATE_NOTE


def test_a_one_shot_piece_says_it_too_and_stays_choosable(monkeypatch) -> None:
    world = _World(monkeypatch, "promocional")
    [tile] = world.assert_waiting(1).form_tiles
    assert tile.repeat_note == ""
    event = world.schedule(0)
    for status, note in (("scheduled", HAS_DATE_NOTE), ("published", WENT_OUT_NOTE)):
        world.set_status(event, status)
        state = world.assert_waiting(0)
        assert state.waiting_body == ALL_DATED_BODY  # approved, and nothing to repeat
        [tile] = state.form_tiles
        assert (tile.schedulable, tile.repeat_note) == (True, note)
        state.open_assign_for_post(tile.post_id)
        assert state.form_selected_ids == [tile.post_id]
        assert (state.plan_rows[0].other_date_note != "") is (status == "scheduled")


def test_an_expired_date_puts_back_only_the_recurring_piece_and_marks_none(monkeypatch) -> None:
    world = _World(monkeypatch, "recurrente", "promocional")
    recurring, one_shot = world.schedule(0), world.schedule(1)
    world.assert_waiting(0)
    world.expire(one_shot)
    world.assert_waiting(0)
    world.expire(recurring)
    state = world.assert_waiting(1)
    assert [p.post_id for p in state.unscheduled] == [str(world.posts[0].post_id)]
    assert [t.repeat_note for t in state.form_tiles] == ["", ""]
    world.schedule(0, days=3)  # its new date stands
    state = world.assert_waiting(0)
    assert {t.repeat_note for t in state.form_tiles} == {HAS_DATE_NOTE, ""}


def test_only_an_expired_one_shot_piece_is_not_a_repeat(monkeypatch) -> None:
    world = _World(monkeypatch, "promocional")
    world.expire(world.schedule(0))
    assert world.assert_waiting(0).waiting_body == ALL_DATED_BODY


@pytest.mark.parametrize(("blocked", "body"), [(1, BLOCKED_ONE_BODY), (2, BLOCKED_MANY_BODY)])
def test_approved_pieces_that_cannot_be_scheduled_are_not_denied(
    monkeypatch, blocked: int, body: str
) -> None:
    world = _World(monkeypatch, *["recurrente"] * (blocked + 1))
    for post in world.posts[1:]:  # the fake reads this same dict
        world.service._posts._posts[post.post_id] = replace(
            post, is_publishable=False, unpublishable_reason="Los archivos no están."
        )
    world.schedule(0)
    state = world.week()
    assert (state.waiting_count, state.unscheduled_count) == (0, blocked)
    assert state.waiting_body == body  # even with a dated one to repeat
    assert state.waiting_action == CREATE_ACTION
    # «Por programar»'s card says why
    assert [p.readiness_note for p in state.unscheduled] == ["Los archivos no están."] * blocked


def test_with_nothing_approved_the_text_stays(monkeypatch) -> None:
    assert _World(monkeypatch).assert_waiting(0).waiting_body == NO_APPROVED_BODY


def test_the_drawers_tile_says_the_note() -> None:
    source = (Path(__file__).parent / "planner_drawer.py").read_text()
    tile = source[source.index("def _tile(") : source.index("def _legend")]
    assert "rx.text(post.repeat_note" in tile
    assert '" · " + post.repeat_note' in tile  # read aloud too
    note = tile[tile.index("rx.text(post.repeat_note") :].splitlines()[0]
    assert "ONE_LINE" not in note and "CLAMP" not in note  # it wraps, never cut
