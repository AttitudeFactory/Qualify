"""RF-10 (m-25119468): «Comparar cuentas» from what is stored, offline.

Pins the adapter over the in-memory twin: 2-3 accounts of ONE side the brand follows, each
measured on its own latest 12 measurable reels (cm-1 via `metrics.compare()`), «Sin dato»
never 0, «Mejor» only on the five rows where more is better, «Top 10 % de tu rubro» hidden
while nobody has it, no paid call, and two businesses never seeing each other's verdicts
or labels."""

from __future__ import annotations

import ast
import inspect
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from qualify_api.creators import account_compare as ac
from qualify_api.creators import metrics
from qualify_api.referentes import reel_badges
from qualify_api.referentes.reel_store import AccountState, PublicReel
from qualify_api.vendors import scrapecreators

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
TENANT_A, BRAND_A = uuid4(), uuid4()
TENANT_B, BRAND_B = uuid4(), uuid4()
IG = "instagram"


def _reel(
    handle: str,
    n: int,
    views: int | None,
    *,
    age_days: float | None = None,
    duration: float | None = 20.0,
    likes: int | None = 10,
    comments: int | None = 2,
    hidden: bool = False,
    read_after_days: float = 5.0,
) -> PublicReel:
    taken = NOW - timedelta(days=age_days if age_days is not None else 10 + n)
    return PublicReel(
        network=IG,
        reel_id=f"{handle}-{n}",
        handle=handle,
        taken_at=taken,
        metrics_at=min(taken + timedelta(days=read_after_days), NOW),
        parser_version=2,
        duration_s=duration,
        views=views,
        likes=likes,
        comments=comments,
        counts_hidden=hidden,
    )


def _store(**kwargs: Any) -> ac.MemoryCompareStore:
    labels = kwargs.pop(
        "labels",
        {
            (TENANT_A, BRAND_A): {
                (IG, "uno"): "referente",
                (IG, "dos"): "referente",
                (IG, "tres"): "referente",
                (IG, "cuatro"): "referente",
                (IG, "rival"): "competencia",
                (IG, "malo"): "detractor",
            }
        },
    )
    return ac.MemoryCompareStore(labels=labels, **kwargs)


def _compare(keys: list[tuple[str, str]], store: ac.MemoryCompareStore, **kw: Any) -> Any:
    return ac.compare_accounts(TENANT_A, BRAND_A, keys, store=store, now=NOW, **kw)


# --- what may be compared ----------------------------------------------------------------


@pytest.mark.parametrize(
    "keys",
    [
        [],
        [(IG, "uno")],
        [(IG, "uno"), (IG, "uno")],  # one account twice is one
        [(IG, "uno"), (IG, "dos"), (IG, "tres"), (IG, "cuatro")],
    ],
)
def test_only_two_or_three_accounts(keys: list[tuple[str, str]]) -> None:
    with pytest.raises(ac.CompareRefused) as refused:
        _compare(keys, _store())
    assert refused.value.reason == ac.REFUSED_COUNT


def test_two_and_three_are_compared() -> None:
    store = _store()
    assert len(_compare([(IG, "uno"), (IG, "dos")], store).accounts) == 2
    assert len(_compare([(IG, "uno"), (IG, "dos"), (IG, "tres")], store).accounts) == 3


def test_never_an_account_the_brand_does_not_follow_nor_a_detractor() -> None:
    for other in ("nadie", "malo"):
        with pytest.raises(ac.CompareRefused) as refused:
            _compare([(IG, "uno"), (IG, other)], _store())
        assert refused.value.reason == ac.REFUSED_UNKNOWN


def test_never_inspirations_with_competitors() -> None:
    with pytest.raises(ac.CompareRefused) as refused:
        _compare([(IG, "uno"), (IG, "rival")], _store())
    assert refused.value.reason == ac.REFUSED_MIXED


def test_another_business_labels_never_count() -> None:
    """B names A's accounts: B follows none of them, so nothing of A is compared."""
    store = _store()
    with pytest.raises(ac.CompareRefused):
        ac.compare_accounts(TENANT_B, BRAND_B, [(IG, "uno"), (IG, "dos")], store=store, now=NOW)
    # nor through A's brand id under B's session
    with pytest.raises(ac.CompareRefused):
        ac.compare_accounts(TENANT_B, BRAND_A, [(IG, "uno"), (IG, "dos")], store=store, now=NOW)


# --- the figures ---------------------------------------------------------------------------


def test_each_account_on_its_own_latest_twelve_measurable_reels() -> None:
    uno = [_reel("uno", i, 1000 + i) for i in range(20)]
    # young (read 1 day after it was taken) and hidden ones never count
    uno += [_reel("uno", 50, 999_999, age_days=1, read_after_days=1)]
    uno += [_reel("uno", 51, 999_999, age_days=2, hidden=True)]
    dos = [_reel("dos", i, 500) for i in range(5)]
    result = _compare([(IG, "uno"), (IG, "dos")], _store(reels=uno + dos))
    first, second = result.accounts
    assert first.reels_used == 12
    assert second.reels_used == 5  # never squeezed to the other's count, nor them to his
    # the 12 newest of «uno»: 1000..1011 → median 1005.5
    assert first.values[ac.ROW_VIEWS].value == pytest.approx(1005.5)
    assert second.values[ac.ROW_VIEWS].value == pytest.approx(500)


def test_few_reels_are_sin_dato_never_zero() -> None:
    reels = [_reel("uno", i, 100) for i in range(12)] + [_reel("dos", i, 10) for i in range(2)]
    result = _compare([(IG, "uno"), (IG, "dos")], _store(reels=reels))
    few = result.accounts[1]
    assert few.few_reels and few.reels_used == 2
    for row in (ac.ROW_VIEWS, ac.ROW_ENGAGEMENT, ac.ROW_RISING, ac.ROW_FITS):
        assert few.values[row].status != "ok"
        assert few.values[row].value is None
    # one comparable value: nobody is «Mejor»
    assert result.best[ac.ROW_VIEWS] == ()


def test_best_marks_the_highest_and_ties() -> None:
    reels = (
        [_reel("uno", i, 300) for i in range(6)]
        + [_reel("dos", i, 300) for i in range(6)]
        + [_reel("tres", i, 100) for i in range(6)]
    )
    result = _compare([(IG, "uno"), (IG, "dos"), (IG, "tres")], _store(reels=reels))
    assert result.best[ac.ROW_VIEWS] == (0, 1)
    assert set(result.best) == set(ac.BEST_ROWS)


def test_reach_and_engagement_are_cm1() -> None:
    reels = [_reel("uno", i, 1000, likes=40, comments=10) for i in range(6)]
    reels += [_reel("dos", i, 200, likes=50, comments=0) for i in range(6)]
    store = _store(reels=reels, followers={(IG, "uno"): 500, (IG, "dos"): None})
    uno, dos = _compare([(IG, "uno"), (IG, "dos")], store).accounts
    assert uno.values[ac.ROW_REACH].value == pytest.approx(2.0)  # 1000 / 500
    assert dos.values[ac.ROW_REACH].status == "unknown"  # no followers: never 0
    assert uno.values[ac.ROW_ENGAGEMENT].value == pytest.approx(0.05)
    assert dos.values[ac.ROW_ENGAGEMENT].value == pytest.approx(0.25)
    assert uno.values[ac.ROW_FOLLOWERS].value == 500
    assert dos.values[ac.ROW_FOLLOWERS].status == "unknown"


def test_rising_counts_reels_at_twice_the_median() -> None:
    views = [100, 100, 100, 100, 250, 300]
    reels = [_reel("uno", i, v) for i, v in enumerate(views)]
    reels += [_reel("dos", i, 100) for i in range(6)]
    uno, _ = _compare([(IG, "uno"), (IG, "dos")], _store(reels=reels)).accounts
    rising = uno.values[ac.ROW_RISING]
    assert rising.status == "ok"
    assert round(rising.value * rising.sample) == 2  # 250 and 300 ≥ 2 × 100


def test_fits_over_the_judged_reels_of_this_brand_only() -> None:
    reels = [_reel("uno", i, 100) for i in range(12)] + [_reel("dos", i, 100) for i in range(12)]
    verdicts = {
        (TENANT_A, BRAND_A): {(IG, f"uno-{i}"): i < 4 for i in range(12)},
        # B judged «dos»: never counts for A
        (TENANT_B, BRAND_B): {(IG, f"dos-{i}"): True for i in range(12)},
    }
    uno, dos = _compare([(IG, "uno"), (IG, "dos")], _store(reels=reels, verdicts=verdicts)).accounts
    fits = uno.values[ac.ROW_FITS]
    assert (round(fits.value * fits.sample), fits.sample) == (4, 12)
    assert dos.values[ac.ROW_FITS].status == "insufficient"  # A never judged them


def test_pace_from_the_covered_days() -> None:
    reels = [_reel("uno", i, 100, age_days=2 + i * 2) for i in range(14)]
    reels += [_reel("dos", i, 100) for i in range(6)]
    states = {
        (IG, "uno"): AccountState(IG, "uno", full_walk_at=NOW, covered_days=14),
        (IG, "dos"): AccountState(IG, "dos", covered_days=0),
    }
    uno, dos = _compare([(IG, "uno"), (IG, "dos")], _store(reels=reels, states=states)).accounts
    # 7 reels taken in the last 14 days → 3.5 a week
    assert uno.values[ac.ROW_PACE].value == pytest.approx(3.5)
    assert dos.values[ac.ROW_PACE].status == "unknown"


def test_best_band_is_one_of_the_duration_filter() -> None:
    reels = [_reel("uno", i, 100, duration=10) for i in range(4)]
    reels += [_reel("uno", 10 + i, 900, duration=40) for i in range(4)]
    reels += [_reel("uno", 20 + i, 5000, duration=70) for i in range(2)]  # only 2: not enough
    reels += [_reel("dos", i, 100, duration=None) for i in range(6)]
    uno, dos = _compare([(IG, "uno"), (IG, "dos")], _store(reels=reels)).accounts
    assert uno.best_duration == "30_60"
    assert dos.best_duration == ""


def test_best_reel_is_the_most_viewed_compared_one() -> None:
    reels = [_reel("uno", i, 100 * (i + 1)) for i in range(6)]
    reels += [_reel("dos", i, 100) for i in range(6)]
    uno, _ = _compare([(IG, "uno"), (IG, "dos")], _store(reels=reels)).accounts
    assert uno.best_reel is not None and uno.best_reel.reel_id == "uno-5"


def test_top_rubro_hidden_while_nobody_has_it() -> None:
    reels = [_reel("uno", i, 100) for i in range(6)] + [_reel("dos", i, 100) for i in range(6)]
    result = _compare([(IG, "uno"), (IG, "dos")], _store(reels=reels))
    assert not result.shows_top_rubro
    assert all(a.values[ac.ROW_TOP_RUBRO].status != "ok" for a in result.accounts)


def test_top_rubro_counts_reels_over_the_rubro_p90() -> None:
    reels = [_reel("uno", i, v) for i, v in enumerate([100, 100, 100, 5000, 9000])]
    reels += [_reel("dos", i, 100) for i in range(6)]
    pool = reel_badges.RubroPool("comida", threshold=4000.0, sample=40, accounts=5)
    store = _store(
        reels=reels,
        rubros={(IG, "uno"): "comida", (IG, "dos"): "otro"},
        pools={"comida": pool},
    )
    result = _compare([(IG, "uno"), (IG, "dos")], store, brand_rubros={"comida"})
    uno, dos = result.accounts
    assert result.shows_top_rubro
    assert uno.values[ac.ROW_TOP_RUBRO].value == 2
    assert dos.values[ac.ROW_TOP_RUBRO].status == "unknown"  # «otro» is never «tu rubro»
    # a brand with no rubro: the row stays hidden
    assert not _compare([(IG, "uno"), (IG, "dos")], store).shows_top_rubro


def test_no_overall_score_nor_ranking() -> None:
    fields = set(ac.AccountComparison.__dataclass_fields__)
    assert not {"score", "total", "winner", "rank"} & fields


# --- free and read-only --------------------------------------------------------------------


def test_never_pays(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_: Any, **__: Any) -> Any:
        raise AssertionError("a comparison reached a paid door")

    for name in ("metered_get", "fetch_reels", "fetch_profile"):
        monkeypatch.setattr(scrapecreators, name, forbidden)
    monkeypatch.setattr(httpx.Client, "send", forbidden)
    reels = [_reel("uno", i, 100) for i in range(6)] + [_reel("dos", i, 100) for i in range(6)]
    _compare([(IG, "uno"), (IG, "dos")], _store(reels=reels))


def test_the_module_names_no_paid_door() -> None:
    tree = ast.parse(inspect.getsource(ac))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    imported = {
        alias.name
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom | ast.Import)
        for alias in n.names
    }
    assert "metered_get" not in names | attrs | imported
    assert "scrapecreators" not in names | attrs | imported
    assert "compare_creators" not in names | attrs | imported


def test_cm1_is_the_shared_formula() -> None:
    """The adapter calls `metrics.compare()` (no formula of its own for cm-1's rows)."""
    source = inspect.getsource(ac.cm1_values)
    assert "metrics.compare(" in source
    assert (
        metrics.CREATOR_METRICS_VERSION
        == ac.AccountComparison(accounts=(), best={}, shows_top_rubro=False).metrics_version
    )


def test_pure_helpers_never_turn_unknown_into_zero() -> None:
    unknown = metrics.MetricValue("x", None, "unknown", 0)
    ok = metrics.MetricValue("x", 0.0, "ok", 5)
    assert ac.best_of([unknown, ok]) == ()
    assert ac.best_of([ok, ok]) == (0, 1)
    assert ac.fits_value([], {}).status == "insufficient"


def test_store_calls_are_scoped_to_the_tenant_and_brand() -> None:
    """The verdicts read names the brand: the twin answers per (tenant, brand)."""
    store = _store(
        reels=[_reel("uno", i, 100) for i in range(4)] + [_reel("dos", i, 100) for i in range(4)],
        verdicts={(TENANT_B, BRAND_B): {(IG, f"uno-{i}"): True for i in range(4)}},
    )
    uno, _ = _compare([(IG, "uno"), (IG, "dos")], store).accounts
    assert uno.values[ac.ROW_FITS].status == "insufficient"
    assert UUID(str(TENANT_A)) != TENANT_B
