"""RF-10 (m-25119468) against the live schema (`-m db`): `PostgresCompareStore` through
`tenant_session`, with two real businesses. A and B both follow one public account; each
has its own verdicts and labels. Whatever A or B asks — even naming the other's brand —
the labels and the product check of the other never count, the public figures (reels,
followers) are the same for both, and comparing writes no `vendor_usage_events` row."""

from __future__ import annotations

import random
import string
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from qualify_api.creators import account_compare as ac
from qualify_api.referentes import PostgresReferentesRepository
from qualify_api.referentes.reel_store import NewVerdict, PostgresReelRunStore, PublicReel
from qualify_api.tenancy.models import Brand, Tenant

pytestmark = pytest.mark.db

NOW = datetime.now(UTC)
IG = "instagram"
Business = tuple[UUID, UUID]


def _business(name: str) -> Business:
    tenant, brand = uuid4(), uuid4()
    with admin_session() as session:
        session.add(
            Tenant(id=tenant, name=name, country="CO", timezone="America/Bogota", currency="COP")
        )
        session.flush()
        session.add(Brand(id=brand, tenant_id=tenant, name=f"{name} brand"))
    return tenant, brand


def _usage_events() -> int:
    with admin_session() as session:
        return int(session.scalar(text("SELECT count(*) FROM vendor_usage_events")) or 0)


class Env:
    def __init__(self) -> None:
        self.token = "".join(random.choices(string.ascii_lowercase, k=8))
        self.runs = PostgresReelRunStore()
        self.labels = PostgresReferentesRepository()

    def handle(self, name: str) -> str:
        return f"rften{name}{self.token}"

    def key(self, name: str) -> tuple[str, str]:
        return (IG, self.handle(name))

    def rid(self, name: str, i: int) -> str:
        return f"rften{self.token}{name}{i}"

    def reels(self, name: str, views: list[int]) -> None:
        self.runs.upsert_reels(
            uuid4(),
            [
                PublicReel(
                    network=IG,
                    reel_id=self.rid(name, i),
                    handle=self.handle(name),
                    taken_at=NOW - timedelta(days=10 + i),
                    metrics_at=NOW - timedelta(days=2),
                    parser_version=2,
                    views=v,
                    likes=5,
                    comments=1,
                    duration_s=20.0,
                )
                for i, v in enumerate(views)
            ],
        )

    def follower_count(self, name: str, followers: int) -> None:
        # `creators` is global: qualify_app writes it
        with tenant_session(uuid4()) as session:
            session.execute(
                text(
                    "INSERT INTO creators (network, handle, seen_at, followers) "
                    "VALUES ('instagram', :h, now(), :f)"
                ),
                {"h": self.handle(name), "f": followers},
            )

    def label(self, who: Business, name: str, label: str) -> None:
        self.labels.set_label(
            tenant_id=who[0],
            brand_id=who[1],
            network=IG,
            handle=self.handle(name),
            label=label,
            labeled_by=None,
        )

    def verdicts(self, who: Business, name: str, fits: list[bool]) -> None:
        self.runs.save_verdicts(
            who[0],
            who[1],
            [
                NewVerdict(
                    network=IG,
                    reel_id=self.rid(name, i),
                    brief_hash="rf10-brief",
                    input_hash=f"in-{i}",
                    fits=fit,
                    affinity="producto" if fit else "",
                    model_id="claude-haiku",
                    prompt_version="p1",
                )
                for i, fit in enumerate(fits)
            ],
        )


@pytest.fixture
def env() -> Env:
    return Env()


def _row(result: ac.AccountComparison, row: str) -> list[tuple[str, float | None, int]]:
    return [(a.handle, a.values[row].value, a.values[row].sample) for a in result.accounts]


def test_two_businesses_never_see_each_others_labels_nor_verdicts(env: Env) -> None:
    a, b = _business("RF-10 A"), _business("RF-10 B")
    env.reels("shared", [100, 200, 300, 400, 500])
    env.reels("aonly", [50, 60, 70, 80])
    env.reels("bonly", [10, 20, 30, 40])
    env.follower_count("shared", 1000)
    env.label(a, "shared", "referente")
    env.label(a, "aonly", "referente")
    env.label(b, "shared", "referente")
    env.label(b, "bonly", "referente")
    env.verdicts(a, "shared", [True, True, True, False, False])
    env.verdicts(b, "shared", [False, False, False, False, False])
    store = ac.PostgresCompareStore()
    before = _usage_events()

    mine = ac.compare_accounts(
        a[0], a[1], [env.key("shared"), env.key("aonly")], store=store, now=NOW
    )
    theirs = ac.compare_accounts(
        b[0], b[1], [env.key("shared"), env.key("bonly")], store=store, now=NOW
    )
    assert _usage_events() == before  # free: no usage row

    # the product check is each business's own (RLS on brand_reel_verdicts)
    fits_a = _row(mine, ac.ROW_FITS)[0]
    fits_b = _row(theirs, ac.ROW_FITS)[0]
    assert (round(fits_a[1] * fits_a[2]), fits_a[2]) == (3, 5)
    assert (round(fits_b[1] * fits_b[2]), fits_b[2]) == (0, 5)
    # the public figures are the same for both
    assert _row(mine, ac.ROW_VIEWS)[0] == _row(theirs, ac.ROW_VIEWS)[0]
    assert mine.accounts[0].values[ac.ROW_FOLLOWERS].value == 1000

    # B can never compare an account only A follows — not even naming A's brand
    for brand in (b[1], a[1]):
        with pytest.raises(ac.CompareRefused):
            ac.compare_accounts(
                b[0], brand, [env.key("shared"), env.key("aonly")], store=store, now=NOW
            )
    # and B's session reads none of A's labels or verdicts through A's brand id
    assert store.labels(b[0], a[1]) == {}
    reel = (IG, env.rid("shared", 0))
    assert store.verdicts(b[0], a[1], [reel]) == {}
    assert store.verdicts(a[0], a[1], [reel]) == {reel: True}


def test_postgres_and_memory_agree(env: Env) -> None:
    a = _business("RF-10 twin")
    env.reels("uno", [100 * (i + 1) for i in range(14)])
    env.reels("dos", [500, 600, 700])
    env.label(a, "uno", "competencia")
    env.label(a, "dos", "competencia")
    pg = ac.PostgresCompareStore()
    keys = [env.key("uno"), env.key("dos")]
    got = ac.compare_accounts(a[0], a[1], keys, store=pg, now=NOW)
    twin = ac.MemoryCompareStore(
        labels={a: pg.labels(*a)},
        reels=pg.reels(a[0], keys, since=NOW - timedelta(days=ac.WINDOW_DAYS)),
    )
    assert got == ac.compare_accounts(a[0], a[1], keys, store=twin, now=NOW)
    assert [x.reels_used for x in got.accounts] == [12, 3]
    assert {x.kind for x in got.accounts} == {"competencia"}
