"""m-25389671: the cleanup of copies that never became a piece (`creative.copy_orphans`),
offline: a gate over the in-memory store and a stand-in for the rows. The real rows,
under RLS, are in `test_copy_orphans_db.py`."""

from __future__ import annotations

import io
import logging
from collections.abc import Collection, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from qualify_shared.objects.gate import DeleteRefused, ObjectGate, StoredObject
from qualify_shared.objects.memory import MemoryObjectStore

from qualify_api.creative import copy_orphans as co
from qualify_api.creative import retention_job

from .test_clip_copy import _plan

TENANT = UUID("a0000000-0000-4000-8000-000025389671")
OTHER = UUID("b0000000-0000-4000-8000-000025389671")
NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
OLD = NOW - timedelta(days=7, hours=1)


class DatedStore(MemoryObjectStore):
    """The in-memory bucket with a chosen date per key; `refuse` = tenants whose deletes
    the bucket lock rejects."""

    def __init__(self) -> None:
        super().__init__(locked=False)
        self.dates: dict[str, datetime | None] = {}
        self.refuse: set[UUID] = set()
        self.delete_calls = 0
        self.listed: list[str] = []

    def add(self, key: str, at: datetime | None = OLD) -> str:
        self.put(key, io.BytesIO(b"12345"), "video/mp4")
        self.dates[key] = at
        return key

    def list_prefix(self, prefix: str) -> Iterator[StoredObject]:
        self.listed.append(prefix)
        for item in super().list_prefix(prefix):
            yield StoredObject(item.key, item.size, self.dates[item.key])

    def delete_keys(self, keys: Sequence[str]) -> None:
        self.delete_calls += 1
        if any(str(tenant) in keys[0] for tenant in self.refuse):
            raise DeleteRefused(len(keys), ("ObjectLockedByBucketPolicy",))
        super().delete_keys(keys)


class Rows:
    """The pieces each business can see; the business has at least one."""

    def __init__(self, *ids: UUID) -> None:
        self.ids = set(ids)

    def __call__(self, tenant_id: UUID, draft_ids: Collection[UUID]) -> set[UUID] | None:
        return self.ids & set(draft_ids)


def _key(piece: UUID, name: str = "copied-r1/local.mp4", tenant: UUID = TENANT) -> str:
    return f"t/{tenant}/generated/{piece}/{name}"


def _run(
    store: DatedStore, rows: co.PieceRows | None = None, *, execute: bool = True
) -> co.OrphanReport:
    [report] = co.run_copy_orphans(
        [TENANT], execute=execute, now=NOW, gate=ObjectGate(store), rows=rows or Rows()
    )
    return report


def test_an_old_copy_without_a_row_is_deleted_whole_and_repeating_is_harmless() -> None:
    store, orphan = DatedStore(), uuid4()
    store.add(_key(orphan))
    store.add(_key(orphan, "sound-abc-5s.mp3"))
    report = _run(store)
    assert (report.folders, report.objects, report.bytes, report.deleted) == (1, 2, 10, 1)
    assert store.objects == {}
    again = _run(store)
    assert (again.folders, again.deleted, again.failed, again.refused) == (0, 0, False, False)


def test_a_dry_run_only_counts() -> None:
    store = DatedStore()
    store.add(_key(uuid4()))
    report = _run(store, execute=False)
    assert (report.folders, report.objects, report.deleted) == (1, 1, 0)
    assert len(store.objects) == 1 and store.delete_calls == 0


@pytest.mark.parametrize(
    "name", ["copied-r1/a.mp4", "copied-copied-r2/a.mp4", f"copied-part-{UUID(int=5)}-r1/a.mp4"]
)
def test_every_copy_folder_name_is_recognised(name: str) -> None:
    store = DatedStore()
    store.add(_key(uuid4(), name))
    assert _run(store).deleted == 1


def test_a_piece_with_a_row_is_not_touched() -> None:
    store, piece = DatedStore(), uuid4()
    store.add(_key(piece))
    assert _run(store, Rows(piece)).folders == 0
    assert len(store.objects) == 1


@pytest.mark.parametrize("name", ["r1/local.mp4", "join-x.mp4", "a/copied-r1/x.mp4"])
def test_a_folder_without_copied_files_is_only_reported(name: str) -> None:
    store = DatedStore()
    store.add(_key(uuid4(), name))
    report = _run(store)
    assert (report.unmarked, report.folders, len(store.objects)) == (1, 0, 1)


@pytest.mark.parametrize("at", [NOW - timedelta(days=6, hours=23), None])
def test_one_young_or_undated_file_keeps_the_whole_folder(at: datetime | None) -> None:
    store, piece = DatedStore(), uuid4()
    store.add(_key(piece))
    store.add(_key(piece, "copied-r1/poster.jpg"), at)
    assert _run(store).folders == 0
    assert len(store.objects) == 2


def test_folders_not_named_by_a_uuid_and_other_businesses_are_left_alone() -> None:
    store = DatedStore()
    kept = {
        store.add(f"t/{TENANT}/generated/not-a-piece/copied-r1/a.mp4"),
        store.add(_key(uuid4(), tenant=OTHER)),
        store.add(f"t/{TENANT}/stock/copied-r1/a.mp4"),
    }
    report = _run(store)
    assert (report.folders, report.failed) == (0, False)
    assert set(store.objects) == kept


def test_the_gate_itself_never_deletes_a_folder_without_copied_files() -> None:
    store, piece = DatedStore(), uuid4()
    store.add(_key(piece, "r1/local.mp4"))
    assert ObjectGate(store).delete_copy_folder(TENANT, piece, written_before=NOW) is None
    assert len(store.objects) == 1 and store.delete_calls == 0


def test_a_row_created_between_the_listing_and_the_delete_keeps_the_folder() -> None:
    store, piece = DatedStore(), uuid4()
    store.add(_key(piece))
    asked: list[list[UUID]] = []

    def rows(tenant_id: UUID, draft_ids: Collection[UUID]) -> set[UUID]:
        asked.append(list(draft_ids))
        return {piece} if len(asked) == 3 else set()

    report = _run(store, rows)
    assert asked == [[], [piece], [piece]]
    assert (report.deleted, len(store.objects)) == (0, 1)


def test_a_file_written_after_the_listing_keeps_the_folder() -> None:
    store, piece = DatedStore(), uuid4()
    store.add(_key(piece))

    def rows(tenant_id: UUID, draft_ids: Collection[UUID]) -> set[UUID]:
        if len(draft_ids) == 1 and len(store.objects) == 1:
            store.add(_key(piece, "copied-r1/b.mp4"), NOW)
        return set()

    assert _run(store, rows).deleted == 0
    assert len(store.objects) == 2


@pytest.mark.parametrize("seen", [None, RuntimeError("database down")])
def test_nothing_is_deleted_when_the_rows_cannot_be_read(seen: object) -> None:
    store = DatedStore()
    store.add(_key(uuid4()))

    def rows(tenant_id: UUID, draft_ids: Collection[UUID]) -> set[UUID] | None:
        if isinstance(seen, Exception):
            raise seen
        return None

    assert _run(store, rows).deleted == 0
    assert len(store.objects) == 1 and store.listed == []


@pytest.mark.parametrize("answer", [None, RuntimeError("database down")])
def test_nothing_is_deleted_when_the_second_read_fails(answer: object) -> None:
    store = DatedStore()
    store.add(_key(uuid4()))
    calls: list[int] = []

    def rows(tenant_id: UUID, draft_ids: Collection[UUID]) -> set[UUID] | None:
        calls.append(1)
        if len(calls) < 3:
            return set()
        if isinstance(answer, Exception):
            raise answer
        return None

    assert _run(store, rows).deleted == 0
    assert len(store.objects) == 1


def test_a_refused_delete_is_logged_once_and_the_next_business_goes_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = DatedStore()
    store.refuse.add(TENANT)
    store.add(_key(uuid4()))
    store.add(_key(uuid4()))
    store.add(_key(uuid4(), tenant=OTHER))
    with caplog.at_level(logging.WARNING, logger="qualify_api.creative.copy_orphans"):
        first, second = co.run_copy_orphans(
            [TENANT, OTHER], execute=True, now=NOW, gate=ObjectGate(store), rows=Rows()
        )
    assert first.refused and first.deleted == 0 and second.deleted == 1
    assert store.delete_calls == 2  # one refused for TENANT, one for OTHER
    assert [r.getMessage().split(" ")[0] for r in caplog.records] == ["copies.orphans.refused"]


def test_a_delete_accepted_but_not_carried_out_counts_as_refused() -> None:
    class Keeps(DatedStore):
        def delete_keys(self, keys: Sequence[str]) -> None:
            pass

    store = Keeps()
    store.add(_key(uuid4()))
    report = _run(store)
    assert report.refused and report.deleted == 0


def test_the_copied_files_go_last() -> None:
    sent: list[str] = []

    class Records(DatedStore):
        def delete_keys(self, keys: Sequence[str]) -> None:
            sent.extend(keys)
            super().delete_keys(keys)

    store, piece = Records(), uuid4()
    store.add(_key(piece))
    store.add(_key(piece, "sound-abc-5s.mp3"))
    _run(store)
    assert sent == [_key(piece, "sound-abc-5s.mp3"), _key(piece)]


def test_every_folder_a_copy_writes_is_recognised() -> None:
    copy = _plan()
    store = DatedStore()
    for file in copy.files:
        store.add(file.destination)
    tenant = UUID(copy.files[0].destination.split("/")[1])
    folders = ObjectGate(store).list_piece_folders(tenant)
    assert {f.draft_id for f in folders} == {p.draft_id for p in (copy.clip, *copy.parts)}
    assert all(f.copied for f in folders)


# -- the switches and the wiring --------------------------------------------------------


def _switches(monkeypatch: pytest.MonkeyPatch, **values: str | None) -> None:
    names = {
        "own": co.EXECUTE_ENV,
        "retention": retention_job.EXECUTE_ENV,
        "deploy": "QUALIFY_DEPLOY_ENV",
    }
    for key, name in names.items():
        value = values.get(key)
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


@pytest.mark.parametrize(
    ("own", "retention", "deploy", "expected"),
    [
        (None, None, "production", False),
        ("0", None, "production", False),
        ("maybe", None, "production", False),
        ("1", None, "production", True),
        ("true", "1", "production", True),
        ("1", "0", "production", False),
        ("1", "1", None, False),
        ("1", "1", "staging", False),
    ],
)
def test_deleting_needs_both_switches_and_production(
    monkeypatch: pytest.MonkeyPatch,
    own: str | None,
    retention: str | None,
    deploy: str | None,
    expected: bool,
) -> None:
    _switches(monkeypatch, own=own, retention=retention, deploy=deploy)
    assert co.execute_from_env() is expected


def test_the_daily_chore_runs_it_dry_by_default_and_on_the_same_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[object, bool]] = []
    monkeypatch.setattr(
        co, "run_copy_orphans", lambda scope, *, execute: calls.append((scope, execute))
    )
    _switches(monkeypatch, deploy="production")
    retention_job.run_copy_orphans_purge([TENANT])
    _switches(monkeypatch, own="1", deploy="production")
    retention_job.run_copy_orphans_purge(None)
    _switches(monkeypatch, own="1")
    retention_job.run_copy_orphans_purge(None)
    assert calls == [([TENANT], False), (None, True), (None, False)]


def test_a_failure_never_reaches_the_daily_chore(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(scope: object, *, execute: bool) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(co, "run_copy_orphans", broken)
    retention_job.run_copy_orphans_purge([TENANT])


def test_the_scope_of_production_is_every_business() -> None:
    store = DatedStore()
    store.add(_key(uuid4()))
    reports = co.run_copy_orphans(
        None,
        execute=False,
        now=NOW,
        gate=ObjectGate(store),
        rows=Rows(),
        discover=lambda now: [TENANT, OTHER],
    )
    assert [r.folders for r in reports] == [1, 0]


def test_the_command_never_deletes_without_the_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[object, bool]] = []

    def fake(scope: object, *, execute: bool) -> list[co.OrphanReport]:
        calls.append((scope, execute))
        return []

    monkeypatch.setattr(co, "run_copy_orphans", fake)
    monkeypatch.setattr("qualify_api.planner.worker._load_dotenv", lambda: None)
    _switches(monkeypatch, deploy="production")
    assert co.main(["--tenant", str(TENANT), "--execute"]) == 0
    _switches(monkeypatch, own="1")  # not production: the command cannot skip it
    assert co.main(["--tenant", str(TENANT), "--execute"]) == 0
    _switches(monkeypatch, own="1", deploy="production")
    assert co.main(["--tenant", str(TENANT)]) == 0
    assert co.main(["--all-tenants", "--execute"]) == 0
    assert calls == [([TENANT], False)] * 3 + [(None, True)]
    with pytest.raises(SystemExit):
        co.main([])
