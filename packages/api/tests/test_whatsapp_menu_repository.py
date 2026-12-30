"""`MemoryMenuRepository` (WA-14, persistence half) — the contract the WA-16 editor and the
WA-07 handler code against, exercised without Postgres. The Postgres implementation is
held to the same behaviour in `test_whatsapp_menus_schema_db.py`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from qualify_api.whatsapp.menus import (
    MAX_STEP_COORDINATE,
    MAX_STEP_POSITIONS,
    InvalidStepPositions,
    MemoryMenuRepository,
    MenuIsAnswering,
    MenuNotFound,
    MenuRecord,
    MenuVersionConflict,
    MenuVersionNotFound,
    MenuVersionRecord,
)
from qualify_api.whatsapp.menus.edit import AiSource
from qualify_api.whatsapp.menus.engine import ENGINE_VERSION
from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.schema import MenuDefinition

TENANT = uuid4()
PHONE = uuid4()
USER = uuid4()


@pytest.fixture
def repo() -> MemoryMenuRepository:
    return MemoryMenuRepository()


def _tiny() -> dict:
    return {
        "nodes": {"hi": {"kind": "text", "body": "Hola"}},
        "start_node": "hi",
    }


def test_versions_are_numbered_per_menu_from_one(repo: MemoryMenuRepository) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    other = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Navidad")
    v1 = repo.save_version(
        tenant_id=TENANT, menu_id=menu.id, definition=BIANKI_DEMO_MENU, expected_latest=None
    )
    v2 = repo.save_version(
        tenant_id=TENANT, menu_id=menu.id, definition=_tiny(), expected_latest=None
    )
    o1 = repo.save_version(
        tenant_id=TENANT, menu_id=other.id, definition=_tiny(), expected_latest=None
    )
    assert (v1.version, v2.version, o1.version) == (1, 2, 1)
    assert v1.engine_version == ENGINE_VERSION
    assert [v.version for v in repo.list_versions(tenant_id=TENANT, menu_id=menu.id)] == [1, 2]
    assert isinstance(v2.definition, MenuDefinition)
    assert v1.definition == BIANKI_DEMO_MENU


def test_a_definition_given_as_json_round_trips(repo: MemoryMenuRepository) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    saved = repo.save_version(
        tenant_id=TENANT,
        menu_id=menu.id,
        definition=BIANKI_DEMO_MENU.model_dump(mode="json"),
        expected_latest=None,
    )
    assert saved.definition == BIANKI_DEMO_MENU


def test_an_invalid_definition_is_refused_and_writes_nothing(repo: MemoryMenuRepository) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    bad = {"nodes": {"hi": {"kind": "text", "body": "Hola", "next": "missing"}}, "start_node": "hi"}
    with pytest.raises(ValidationError):
        repo.save_version(
            tenant_id=TENANT,
            menu_id=menu.id,
            definition=bad,
            expected_latest=None,
        )
    assert repo.list_versions(tenant_id=TENANT, menu_id=menu.id) == []


def test_publish_stamps_the_version_once_and_points_the_menu(repo: MemoryMenuRepository) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    v1 = repo.save_version(
        tenant_id=TENANT, menu_id=menu.id, definition=_tiny(), expected_latest=None
    )
    v2 = repo.save_version(
        tenant_id=TENANT, menu_id=menu.id, definition=BIANKI_DEMO_MENU, expected_latest=None
    )
    assert repo.get_published(tenant_id=TENANT, menu_id=menu.id) is None

    t1 = datetime(2026, 10, 14, 12, 0, tzinfo=UTC)
    published = repo.publish_version(
        tenant_id=TENANT, menu_id=menu.id, version_id=v2.id, user_id=USER, now=t1
    )
    assert published.published_version_id == v2.id
    assert published.updated_at == t1
    assert repo.get_published(tenant_id=TENANT, menu_id=menu.id) == BIANKI_DEMO_MENU
    stamped = {v.id: v for v in repo.list_versions(tenant_id=TENANT, menu_id=menu.id)}
    assert (stamped[v2.id].published_at, stamped[v2.id].published_by_user_id) == (t1, USER)
    assert stamped[v1.id].published_at is None

    # Rolling back to v1 and forward again keeps v2's FIRST publication stamp.
    t2 = datetime(2026, 10, 14, 13, 0, tzinfo=UTC)
    repo.publish_version(tenant_id=TENANT, menu_id=menu.id, version_id=v1.id, user_id=USER, now=t2)
    repo.publish_version(tenant_id=TENANT, menu_id=menu.id, version_id=v2.id, user_id=USER, now=t2)
    stamped = {v.id: v for v in repo.list_versions(tenant_id=TENANT, menu_id=menu.id)}
    assert stamped[v2.id].published_at == t1
    assert stamped[v1.id].published_at == t2


def test_publishing_another_menu_on_the_same_number_demotes_the_live_one(
    repo: MemoryMenuRepository,
) -> None:
    a = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="A")
    b = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="B")
    va = repo.save_version(
        tenant_id=TENANT,
        menu_id=a.id,
        definition=_tiny(),
        expected_latest=None,
    )
    vb = repo.save_version(
        tenant_id=TENANT, menu_id=b.id, definition=BIANKI_DEMO_MENU, expected_latest=None
    )
    repo.publish_version(tenant_id=TENANT, menu_id=a.id, version_id=va.id, user_id=USER)
    assert repo.load_published_menu_for_phone(PHONE) == (va.definition, va.id)

    repo.publish_version(tenant_id=TENANT, menu_id=b.id, version_id=vb.id, user_id=USER)
    live = {
        m.name: m.published_version_id
        for m in repo.list_menus(tenant_id=TENANT, phone_number_row_id=PHONE)
    }
    assert live == {"A": None, "B": vb.id}
    assert repo.load_published_menu_for_phone(PHONE) == (BIANKI_DEMO_MENU, vb.id)


def test_a_paused_menu_is_not_loaded_for_the_number(repo: MemoryMenuRepository) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    v = repo.save_version(
        tenant_id=TENANT, menu_id=menu.id, definition=_tiny(), expected_latest=None
    )
    assert repo.load_published_menu_for_phone(PHONE) is None  # nothing published yet
    repo.publish_version(tenant_id=TENANT, menu_id=menu.id, version_id=v.id, user_id=None)
    assert repo.load_published_menu_for_phone(PHONE) is not None

    paused = repo.set_paused(tenant_id=TENANT, menu_id=menu.id, paused=True)
    assert paused.is_paused is True
    assert repo.load_published_menu_for_phone(PHONE) is None
    # Still published: pausing is not unpublishing.
    assert repo.get_published(tenant_id=TENANT, menu_id=menu.id) is not None
    repo.set_paused(tenant_id=TENANT, menu_id=menu.id, paused=False)
    assert repo.load_published_menu_for_phone(PHONE) == (v.definition, v.id)


def test_unknown_menu_and_foreign_version_are_refused(repo: MemoryMenuRepository) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    other = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Otro")
    v_other = repo.save_version(
        tenant_id=TENANT, menu_id=other.id, definition=_tiny(), expected_latest=None
    )
    with pytest.raises(MenuNotFound):
        repo.save_version(
            tenant_id=TENANT, menu_id=uuid4(), definition=_tiny(), expected_latest=None
        )
    with pytest.raises(MenuNotFound):
        repo.publish_version(
            tenant_id=uuid4(), menu_id=menu.id, version_id=v_other.id, user_id=None
        )  # another tenant cannot see it
    with pytest.raises(MenuVersionNotFound):
        repo.publish_version(tenant_id=TENANT, menu_id=menu.id, version_id=v_other.id, user_id=None)
    assert repo.get_menu(tenant_id=uuid4(), menu_id=menu.id) is None


def test_menu_names_are_unique_per_number_case_insensitively(repo: MemoryMenuRepository) -> None:
    repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    with pytest.raises(ValueError):
        repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="PRINCIPAL")
    with pytest.raises(ValueError):
        repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="   ")
    # Same name on another number is fine.
    repo.create_menu(tenant_id=TENANT, phone_number_row_id=uuid4(), name="Principal")
    assert len(repo.list_menus(tenant_id=TENANT, phone_number_row_id=PHONE)) == 1


# --- «Eliminar» = archive (m-24986800, decision D1) -------------------------------------


def _published(
    repo: MemoryMenuRepository, name: str = "Principal"
) -> tuple[MenuRecord, MenuVersionRecord]:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name=name)
    version = repo.save_version(
        tenant_id=TENANT, menu_id=menu.id, definition=_tiny(), expected_latest=None
    )
    repo.publish_version(tenant_id=TENANT, menu_id=menu.id, version_id=version.id, user_id=None)
    return menu, version


def test_the_answering_menu_cannot_be_archived(repo: MemoryMenuRepository) -> None:
    menu, version = _published(repo)
    with pytest.raises(MenuIsAnswering):
        repo.archive_menu(tenant_id=TENANT, menu_id=menu.id)
    kept = repo.get_menu(tenant_id=TENANT, menu_id=menu.id)
    assert kept is not None and kept.archived_at is None and kept.is_answering
    assert repo.load_published_menu_for_phone(PHONE) is not None


def test_a_paused_published_menu_is_archived_and_unpublished(repo: MemoryMenuRepository) -> None:
    menu, version = _published(repo)
    repo.set_paused(tenant_id=TENANT, menu_id=menu.id, paused=True)
    at = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
    archived = repo.archive_menu(tenant_id=TENANT, menu_id=menu.id, now=at)
    assert (archived.archived_at, archived.published_version_id) == (at, None)
    # Out of every read and write of the editor; versions kept (provenance).
    assert repo.get_menu(tenant_id=TENANT, menu_id=menu.id) is None
    assert repo.get_menu(tenant_id=TENANT, menu_id=menu.id, include_archived=True) == archived
    assert repo.list_menus(tenant_id=TENANT, phone_number_row_id=PHONE) == []
    assert [v.id for v in repo.list_versions(tenant_id=TENANT, menu_id=menu.id)] == [version.id]
    with pytest.raises(MenuNotFound):
        repo.publish_version(tenant_id=TENANT, menu_id=menu.id, version_id=version.id, user_id=None)
    with pytest.raises(MenuNotFound):
        repo.set_paused(tenant_id=TENANT, menu_id=menu.id, paused=False)
    with pytest.raises(MenuNotFound):
        repo.save_version(
            tenant_id=TENANT, menu_id=menu.id, definition=_tiny(), expected_latest=None
        )
    # Never answers, even «reanudado».
    assert repo.load_published_menu_for_phone(PHONE) is None


def test_archiving_is_idempotent_and_frees_the_name(repo: MemoryMenuRepository) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Navidad")
    first = repo.archive_menu(tenant_id=TENANT, menu_id=menu.id)
    again = repo.archive_menu(tenant_id=TENANT, menu_id=menu.id)
    assert again == first and first.archived_at is not None
    fresh = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="NAVIDAD")
    assert [m.id for m in repo.list_menus(tenant_id=TENANT, phone_number_row_id=PHONE)] == [
        fresh.id
    ]


def test_another_tenants_menu_cannot_be_archived(repo: MemoryMenuRepository) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Mío")
    with pytest.raises(MenuNotFound):
        repo.archive_menu(tenant_id=uuid4(), menu_id=menu.id)
    with pytest.raises(MenuNotFound):
        repo.archive_menu(tenant_id=TENANT, menu_id=uuid4())
    assert repo.get_menu(tenant_id=TENANT, menu_id=menu.id) is not None


def test_a_save_over_an_unseen_version_is_refused_and_writes_nothing(
    repo: MemoryMenuRepository,
) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")

    def save(definition: object, seen: int) -> MenuVersionRecord:
        return repo.save_version(
            tenant_id=TENANT, menu_id=menu.id, definition=definition, expected_latest=seen
        )

    save(_tiny(), 0)
    other = save(BIANKI_DEMO_MENU, 1)
    mine = {"nodes": {"hi": {"kind": "text", "body": "Buenas"}}, "start_node": "hi"}
    with pytest.raises(MenuVersionConflict) as conflict:
        save(mine, 1)
    assert conflict.value.latest == 2
    assert len(repo.list_versions(tenant_id=TENANT, menu_id=menu.id)) == 2
    # the retry of a save that landed is that same version, not a conflict
    assert save(BIANKI_DEMO_MENU, 1) == other
    assert save(mine, conflict.value.latest).version == 3
    with pytest.raises(MenuNotFound):  # another business learns nothing, not even a number
        repo.save_version(tenant_id=uuid4(), menu_id=menu.id, definition=mine, expected_latest=0)


# --- where the owner put each step (m-25434838) -------------------------------------------


def test_step_positions_are_saved_by_batch_and_cleared_with_what_undo_needs(
    repo: MemoryMenuRepository,
) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    here = {"tenant_id": TENANT, "menu_id": menu.id}
    steps = {"hi", "bye"}
    assert repo.step_positions(**here) == {}
    repo.save_step_positions(**here, positions={"hi": (1, 2), "bye": (3, 4)}, step_ids=steps)
    # A step the draft no longer has is skipped; the rest of the batch is stored.
    saved = repo.save_step_positions(
        **here, positions={"hi": (-5, 0), "gone": (9, 9)}, step_ids=steps
    )
    assert saved == {"hi": (-5, 0)}
    assert repo.step_positions(**here) == {"hi": (-5, 0), "bye": (3, 4)}

    removed = repo.clear_step_positions(**here)
    assert repo.step_positions(**here) == {}
    repo.save_step_positions(**here, positions={"hi": (7, 7)}, step_ids=steps)  # another tab
    # What was placed since stays, and undo says what there is.
    now = {"hi": (7, 7), "bye": (3, 4)}
    assert repo.restore_step_positions(**here, positions=removed) == now
    assert repo.step_positions(**here) == now
    assert repo.get_menu(**here) == menu

    repo.archive_menu(**here)
    assert repo._positions == {}


@pytest.mark.parametrize(
    "value",
    [
        (True, 0),
        (0, float("nan")),
        (1.0, 2),
        ("1", "2"),
        "12",
        (1,),
        (1, 2, 3),
        None,
        {"x": 1, "y": 2},
        (MAX_STEP_COORDINATE + 1, 0),
        (0, -MAX_STEP_COORDINATE - 1),
    ],
)
def test_a_bad_position_refuses_the_whole_batch(repo: MemoryMenuRepository, value: object) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    here = {"tenant_id": TENANT, "menu_id": menu.id}
    with pytest.raises(InvalidStepPositions):
        repo.save_step_positions(
            **here, positions={"hi": (0, 0), "bad": value}, step_ids={"hi", "bad"}
        )
    assert repo.step_positions(**here) == {}


def test_the_number_of_steps_is_limited_after_dropping_the_unknown_ones(
    repo: MemoryMenuRepository,
) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    here = {"tenant_id": TENANT, "menu_id": menu.id}
    # A list, as the browser sends it, and the limits themselves are accepted.
    many = {f"s{n}": [MAX_STEP_COORDINATE, -MAX_STEP_COORDINATE] for n in range(501)}
    assert len(many) == MAX_STEP_POSITIONS + 1
    with pytest.raises(InvalidStepPositions):
        repo.save_step_positions(**here, positions=many, step_ids=set(many))
    saved = repo.save_step_positions(**here, positions=many, step_ids=set(many) - {"s0"})
    assert len(saved) == MAX_STEP_POSITIONS and saved["s1"] == (100_000, -100_000)


def test_positions_of_an_unknown_or_foreign_menu_are_refused(repo: MemoryMenuRepository) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Principal")
    for tenant_id, menu_id in ((TENANT, uuid4()), (uuid4(), menu.id)):
        where = {"tenant_id": tenant_id, "menu_id": menu_id}
        with pytest.raises(MenuNotFound):
            repo.step_positions(**where)
        with pytest.raises(MenuNotFound):
            repo.save_step_positions(**where, positions={}, step_ids=set())
        with pytest.raises(MenuNotFound):
            repo.clear_step_positions(**where)
        with pytest.raises(MenuNotFound):
            repo.restore_step_positions(**where, positions={"a": (1, 1)})


def test_a_version_says_which_ai_changed_it_or_none(repo: MemoryMenuRepository) -> None:
    menu = repo.create_menu(tenant_id=TENANT, phone_number_row_id=PHONE, name="Con IA")
    ai = AiSource("claude-sonnet-5-6", "wa-edit-1")
    for source in (ai, None):
        repo.save_version(
            tenant_id=TENANT, menu_id=menu.id, definition=_tiny(), expected_latest=None, ai=source
        )
    versions = repo.list_versions(tenant_id=TENANT, menu_id=menu.id)
    assert [v.ai for v in versions] == [ai, None]
