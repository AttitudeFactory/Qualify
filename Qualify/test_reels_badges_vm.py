"""RF-09 UI (m-25119466): the badges «En ascenso» and «Top 10 % de tu rubro» on the reel
cards, offline — the pure card fields (`reels_badges_vm`), the app's door
(`reels_badges_provider`, over the backend's in-memory twin) and the card's overlay
(`reels_badges_view`)."""

from __future__ import annotations

import inspect
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from qualify_api.referentes import reel_badges as rb
from qualify_api.referentes.reel_store import PublicReel
from qualify_api.referentes.reviewed_reels import NO_NICHE, NicheOption

from . import reels_badges_provider as provider
from . import reels_badges_view as view
from . import reels_badges_vm as vm

NOW = datetime(2026, 11, 25, 12, tzinfo=UTC)
TENANT = uuid4()
BRAND = uuid4()


def _reel(handle: str, reel_id: str, views: int, *, network: str = "instagram") -> PublicReel:
    return PublicReel(
        network=network,
        reel_id=reel_id,
        handle=handle,
        taken_at=NOW - timedelta(days=10),
        metrics_at=NOW,
        parser_version=2,
        views=views,
        likes=1,
    )


def _card(reel: PublicReel, **extra: str) -> dict[str, str]:
    key = f"{reel.network}:{reel.reel_id}"
    return {"network": reel.network, "id": reel.reel_id, "key": key, **extra}


def _world() -> tuple[list[PublicReel], dict[tuple[str, str], str]]:
    """Three `food_drink` accounts, ten reels each (p90 of the rubro = 3 000), plus one
    account whose fourth reel is x2,5 its median («En ascenso») and has no rubro."""
    reels: list[PublicReel] = []
    for a in range(3):
        reels += [_reel(f"food{a}", f"food{a}-{i}", 1000 * (a + 1)) for i in range(10)]
    rising = [_reel("cafe", f"cafe-{i}", v) for i, v in enumerate((100, 100, 100, 250))]
    rubros = {("instagram", f"food{a}"): "food_drink" for a in range(3)}
    return [*reels, *rising], rubros


def _kit(sector: str = "", rubro_text: str = "") -> Any:
    def load(tenant: UUID, brand: UUID) -> Mapping[str, Any]:
        assert (tenant, brand) == (TENANT, BRAND)
        return {"sector": sector, "rubro_text": rubro_text}

    return load


def _badged(cards: list[dict[str, str]], reels: list[PublicReel], **kwargs: Any) -> list[Any]:
    everything, rubros = _world()
    store = kwargs.pop("store", None) or rb.MemoryReelBadgeStore(everything, rubros)
    return provider.with_reel_badges(
        TENANT, BRAND, cards, reels, now=NOW, store=store, connect=kwargs.pop("connect", _kit())
    )


# --------------------------------------------------------------------------------------
# the card fields
# --------------------------------------------------------------------------------------


def test_the_figure_reads_in_spanish() -> None:
    assert vm.lift_figure(2.0) == "x2"
    assert vm.lift_figure(2.44) == "x2,4"
    assert vm.lift_figure(9.96) == "x10"
    assert vm.lift_figure(25.4) == "x25"
    words = "2,4 veces las vistas que suele tener esta cuenta"
    assert vm.lift_words("x2,4") == words and vm.lift_words("") == ""
    assert vm.lift_views("x2,4") == "x2,4 vistas" and vm.lift_views("") == ""
    assert vm.LIFT_DETAIL == "Vistas frente a lo normal de la cuenta"
    # «Top 10 %» explains itself; its numbers are the backend's, never retyped
    assert vm.TOP_DETAIL == "Frente a tu rubro"
    assert vm.TOP_WORDS == "Entre el 10 % con más vistas de los últimos 90 días"
    assert (rb.TOP_PERCENTILE, rb.TOP_WINDOW_DAYS) == (0.90, 90)


def test_top_rubro_only_in_the_brands_catalog_rubro() -> None:
    assert vm.brand_rubros(NicheOption("food_drink", "Comida y bebida")) == {"food_drink"}
    # the owner's own words, or nothing: no known rubro → never «Top 10 %»
    assert vm.brand_rubros(NicheOption("", "Arepas")) == frozenset()
    assert vm.brand_rubros(NO_NICHE) == frozenset()


def test_the_figure_is_the_badges_own_and_a_stale_one_is_dropped() -> None:
    """Rótulo and badge are one pill: the figure is `provenance.value`, so «x… sobre su
    media» and «En ascenso» never disagree; a card without the badge shows no figure."""
    everything, rubros = _world()
    badges = rb.reel_badges(
        TENANT, everything, store=rb.MemoryReelBadgeStore(everything, rubros), now=NOW
    )
    rising = badges[("instagram", "cafe-3")][0]
    assert rising.key == rb.BADGE_RISING and rising.provenance.value == 2.5
    stale = {"lift": "x9 sobre su media"}
    cafe = _card(_reel("cafe", "cafe-3", 250), **stale)
    plain = _card(_reel("cafe", "cafe-0", 100), **stale)
    shown = vm.with_reel_badges([cafe, plain], badges)
    assert [c["key"] for c in shown] == [cafe["key"], plain["key"]]  # never reordered
    assert (shown[0]["rising"], shown[0]["lift_figure"]) == ("En ascenso", "x2,5")
    assert shown[0]["lift"] == "2,5 veces las vistas que suele tener esta cuenta"
    assert shown[0]["top_rubro"] == ""
    assert (shown[0]["lift_views"], shown[1]["lift_views"]) == ("x2,5 vistas", "")
    assert (shown[1]["rising"], shown[1]["lift_figure"], shown[1]["lift"]) == ("", "", "")
    assert all("lift_tone" not in card for card in shown)  # the old figure's tone is gone
    assert cafe["lift"] == "x9 sobre su media"  # the input is not changed in place
    # the cover is a button: its accessible name says the badges, or nobody hears them
    assert shown[0]["cover_label"] == (
        "Ver el reel aquí. En ascenso: 2,5 veces las vistas que suele tener esta cuenta."
    )
    assert shown[1]["cover_label"] == vm.COVER_LABEL == "Ver el reel aquí"
    assert vm.NO_BADGES == {
        "rising": "",
        "lift_figure": "",
        "lift_views": "",
        "lift": "",
        "top_rubro": "",
        "cover_label": "Ver el reel aquí",
    }


# --------------------------------------------------------------------------------------
# the app's door
# --------------------------------------------------------------------------------------


def test_top_rubro_goes_to_the_brands_rubro_only() -> None:
    everything, _ = _world()
    top = next(r for r in everything if r.reel_id == "food2-0")
    (card,) = _badged([_card(top)], everything, connect=_kit(sector="food_drink"))
    assert card["top_rubro"] == "Top 10 % de tu rubro" and card["rising"] == ""
    # another rubro, or only the owner's words: «tu rubro» would be false
    for kit in (_kit(sector="real_estate"), _kit(rubro_text="Comida rápida"), _kit()):
        (other,) = _badged([_card(top)], everything, connect=kit)
        assert other["top_rubro"] == ""


def test_an_account_without_a_known_rubro_never_shows_top_rubro() -> None:
    """Criterion: «Una cuenta sin rubro conocido nunca muestra Top 10 % de tu rubro» —
    `cafe` has no `creators.rubro`, even with a brand rubro and 250 views."""
    everything, _ = _world()
    cafe = next(r for r in everything if r.reel_id == "cafe-3")
    (card,) = _badged([_card(cafe)], everything, connect=_kit(sector="food_drink"))
    assert card["top_rubro"] == "" and card["rising"] == "En ascenso"
    everything_otro, rubros = _world()
    rubros[("instagram", "cafe")] = rb.RUBRO_OTHER
    store = rb.MemoryReelBadgeStore(everything_otro, rubros)
    (otro,) = _badged([_card(cafe)], everything_otro, store=store, connect=_kit("food_drink"))
    assert otro["top_rubro"] == ""


def test_only_the_shown_reels_are_measured() -> None:
    everything, rubros = _world()
    store = rb.MemoryReelBadgeStore(everything, rubros)
    asked: list[list[tuple[str, str]]] = []
    real = store.account_reels

    def account_reels(tenant: UUID, accounts: Any, **kwargs: Any) -> list[PublicReel]:
        asked.append(list(accounts))
        return real(tenant, accounts, **kwargs)

    store.account_reels = account_reels  # type: ignore[method-assign]
    cafe = next(r for r in everything if r.reel_id == "cafe-3")
    _badged([_card(cafe)], everything, store=store)
    assert asked == [[("instagram", "cafe")]]
    # no card, no read at all
    assert provider.with_reel_badges(TENANT, BRAND, [], everything, now=NOW, store=store) == []
    assert len(asked) == 1


def test_an_unreadable_badge_leaves_the_cards_plain() -> None:
    class Broken(rb.MemoryReelBadgeStore):
        def account_reels(self, *_: Any, **__: Any) -> list[PublicReel]:
            raise RuntimeError("database down")

    everything, _ = _world()
    cafe = next(r for r in everything if r.reel_id == "cafe-3")
    (card,) = _badged([_card(cafe, lift="x9 sobre su media")], everything, store=Broken())
    assert (card["rising"], card["lift"], card["top_rubro"]) == ("", "", "")


def test_showing_badges_pays_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Criterion: badges only read what is stored — no network call, no vendor door."""

    def paid(*_: Any, **__: Any) -> Any:
        raise AssertionError("a badge reached the network")

    monkeypatch.setattr(httpx.Client, "send", paid)
    monkeypatch.setattr(httpx.AsyncClient, "send", paid)
    everything, _ = _world()
    cards = [_card(r) for r in everything]
    shown = _badged(cards, everything, connect=_kit(sector="food_drink"))
    assert sum(1 for c in shown if c["rising"]) == 1
    assert sum(1 for c in shown if c["top_rubro"]) == 10
    for module in (provider, vm, view):
        source = inspect.getsource(module)
        for door in ("scrapecreators", "reels_ai", "anthropic", "metered", "vendor_usage"):
            assert door not in source, (module.__name__, door)


# --------------------------------------------------------------------------------------
# the overlay
# --------------------------------------------------------------------------------------


def test_the_overlay_stacks_the_badges_and_moves_the_network_down() -> None:
    import reflex as rx

    reel = rx.Var.create({"rising": "", "lift_views": "", "lift": "", "top_rubro": ""})
    badges = str(view.cover_badges(reel).render())
    assert "q-dr-badges" in badges and "q-dr-badge-icon" in badges
    # solid colour pills, always on the light scale (Radix's `light` class scopes it)
    assert "q-dr-badge light q-dr-badge--ok" in badges
    assert "q-dr-badge light q-dr-badge--gold" in badges
    assert "lift_views" in badges and "lift_figure" not in badges
    # the figure is its own span (large text hides it) and the gold pill says what it means
    assert "q-dr-badge-figure" in badges and 'title:"Entre el 10 % con m' in badges
    marks = str(view.cover_marks(reel).render())
    assert "q-dr-marks" in marks and "q-cr-mark" in marks
    css = Path(__file__).resolve().parent.parent / "assets" / "qualify-creative.css"
    rules = css.read_text(encoding="utf-8")
    assert ".q-dr-badge {" in rules and "white-space: nowrap" in rules
    # opaque fill + the family's step 12 for text and icon (AA over any photo)
    assert ".q-dr-badge--ok { background: var(--grass-7); color: var(--grass-12); }" in rules
    assert ".q-dr-badge--gold { background: var(--amber-9); color: var(--amber-12); }" in rules
    assert "black-a10" not in rules.split(".q-dr-badge {", 1)[1].split("}", 1)[0]
    assert ".q-dr-lift" not in rules  # the old figure pill is gone
    # large text: the green pill drops its figure rather than being cut
    assert ".q-dr-cover { container: q-dr-cover / inline-size;" in rules
    assert (
        "@container q-dr-cover (max-width: 17.5em) { .q-dr-badge-figure { display: none; } }"
        in rules
    )
    # «Detalles» explains «Top 10 %» only when the reel earned it
    from . import discover_reels

    details = inspect.getsource(discover_reels._details_panel)
    assert 'reel["top_rubro"] != ""' in details and "reels_badges_vm.TOP_WORDS" in details


def _playing_swap(node: Any) -> dict[str, Any] | None:
    """The `rx.cond` on `playing_key` that swaps the cover for the player."""
    if isinstance(node, dict):
        if "playing_key" in str(node.get("cond_state", "")):
            return node
        children: Any = node.values()
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        found = _playing_swap(child)
        if found is not None:
            return found
    return None


def _conds(node: Any, out: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every `rx.cond` under a rendered node."""
    if isinstance(node, dict):
        if "cond_state" in node:
            out.append(node)
        for child in node.values():
            _conds(child, out)
    elif isinstance(node, list):
        for child in node:
            _conds(child, out)
    return out


def test_while_the_reel_plays_the_badges_go_under_the_embed_and_stay_over_our_mp4() -> None:
    """Deivid, 2026-11-30. The same `playing_key` that swaps cover for player decides when
    the badges move, and the same `embed_only` (`failed_videos` or no `video`) that picks
    the network's embed over our own `<video>` decides where: over our MP4 (no network
    header, controls at the bottom) they stay top-left, as on the cover; nothing may sit
    over the embed (it would cover TikTok's header), so there they go to the line under
    the video, with the network and the length."""
    import reflex as rx

    from . import discover_reels

    keys = ("key", "cover", "video", "embed", "rising", "top_rubro", "lift_views", "lift")
    reel = rx.Var.create({k: "" for k in (*keys, "cover_label", "network_label", "seconds")})
    swap = _playing_swap(discover_reels._reel_media(reel).render())
    assert swap is not None
    plays, rests = str(swap["true_value"]), str(swap["false_value"])
    # not playing: the badges over the cover, no line under it
    assert "q-dr-badges" in rests and "q-dr-playing-line" not in rests
    # playing: one `embed_only` cond picks the player, one puts the badges over it only
    # when it is NOT the embed, one draws the line under it only when it IS
    on_embed = [c for c in _conds(swap["true_value"], []) if "failed_videos" in c["cond_state"]]
    picks = [c for c in on_embed if "iframe" in str(c["true_value"])]
    over = [c for c in on_embed if "q-dr-badges" in str(c["true_value"])]
    under = [c for c in on_embed if "q-dr-playing-line" in str(c["true_value"])]
    assert len(picks) == len(over) == len(under) == 1
    assert over[0]["cond_state"].startswith("!(")  # our MP4: badges over the video
    assert not under[0]["cond_state"].startswith("!")  # the embed: the line under it
    assert picks[0]["cond_state"] == under[0]["cond_state"] == over[0]["cond_state"][2:-1]
    assert "iframe" not in str(over[0]["true_value"])
    assert "q-dr-badge light q-dr-badge--ok" in plays
    assert "q-dr-badge light q-dr-badge--gold" in plays
    assert "network_label" in plays and "seconds" in plays
    line = str(view.playing_line(reel).render())
    assert line.index("q-dr-playing-badges") < line.index("q-dr-playing-meta")  # pills first
    css = Path(__file__).resolve().parent.parent / "assets" / "qualify-creative.css"
    rules = css.read_text(encoding="utf-8")
    # the pills wrap as one group; the line is the cover's container (large text hides
    # the figure here too); the network and the length never break
    assert ".q-dr-playing-line { container: q-dr-cover / inline-size;" in rules
    assert ".q-dr-playing-badges { display: flex; flex-wrap: wrap;" in rules
    assert ".q-dr-playing-meta { white-space: nowrap; }" in rules
