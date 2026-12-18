"""The reel cards play our own copy and keep their cover (m-25205412), offline.

Pins: a card's player (`card["play"]`) is the copy the shared analysis keeps in R2 — a
signed `/avatar/source/…` path the route serves by `Range` — else the CDN link while it is
under 20 h old, else "" (the network's embed, the last resort); `card["video"]` stays the
link the run read, for «Hacer uno parecido»; an idea and a reviewed reel both play their
copy after the CDN link died; a reviewed reel shows its cover from R2 after its link died
and an old one with no copy keeps the placeholder; one unreadable analysis never costs the
screen its cards; and the player picks `play`, prefixing a backend path with the
backend's origin."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from qualify_api.referentes.reel_store import Idea, PublicReel, StoredVerdict
from qualify_api.referentes.reviewed_reels import ReviewedReel

from . import avatar_proxy as ap
from . import discover_reels, reels_discovery
from . import reels_ideas_vm as vm

TENANT = UUID("a0000000-0000-4000-8000-000000000001")
READ = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)  # when the run read the links
CDN_HOST = "scontent-bog1-1.cdninstagram.com"
ANALYSIS = UUID("0a000000-0000-4000-8000-0000000000aa")
EXPIRES = int(READ.timestamp() + 86400)  # the cover's `oe`: a day after the read


def _reel(reel_id: str, *, key: str | None = None) -> PublicReel:
    return PublicReel(
        network="instagram",
        reel_id=reel_id,
        handle="devourpower",
        taken_at=READ - timedelta(days=35),
        metrics_at=READ,
        parser_version=2,
        caption="Hamburguesa doble",
        views=90_000,
        video_url=f"https://{CDN_HOST}/o1/v/t16/{reel_id}.mp4",
        video_url_at=READ,
        cover_url=f"https://{CDN_HOST}/v/t51.2885-15/{reel_id}.jpg?oe={EXPIRES:X}",
        cover_url_at=READ,
        cover_r2_key=key,
    )


def _verdict(reel: PublicReel) -> StoredVerdict:
    return StoredVerdict(
        network=reel.network,
        reel_id=reel.reel_id,
        brief_hash="b",
        input_hash="i",
        fits=True,
        model_id="claude",
        prompt_version="p",
        affinity="producto",
    )


def _idea_card(reel: PublicReel, now: datetime) -> dict[str, str]:
    return vm.idea_card(Idea(rank=1, window_days=7, reel=reel, verdict=_verdict(reel)), now=now)


def _more_card(reel: PublicReel, now: datetime) -> dict[str, str]:
    return vm.more_card(ReviewedReel(reel, _verdict(reel), "referente"), now=now)


# --------------------------------------------------------------------------------------
# what the player plays
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("build", [_idea_card, _more_card])
def test_the_cdn_link_plays_while_it_is_under_20_hours_old(build) -> None:
    reel = _reel("DecE2c8x7c_")
    card = build(reel, READ + timedelta(hours=19))
    assert card["play"] == card["video"] == reel.video_url


@pytest.mark.parametrize("build", [_idea_card, _more_card])
def test_past_20_hours_without_a_copy_the_embed_plays(build) -> None:
    reel = _reel("DecE2c8x7c_")
    card = build(reel, READ + timedelta(hours=21))
    assert card["play"] == ""  # `_reel_media` then shows the network's embed
    assert card["video"] == reel.video_url  # «Hacer uno parecido» still hands it on


@pytest.mark.parametrize("build", [_idea_card, _more_card])
def test_a_card_with_a_copy_in_r2_plays_it_after_the_cdn_link_died(build) -> None:
    later = READ + timedelta(days=3)
    card = build(_reel("DecE2c8x7c_"), later)
    (shown,) = vm.with_stored_videos([card], {("instagram", "DecE2c8x7c_"): ANALYSIS})
    assert shown["play"] == ap.reel_source_path("instagram", "DecE2c8x7c_", ANALYSIS)
    assert shown["play"].startswith(f"/avatar/source/instagram/DecE2c8x7c_/{ANALYSIS}?s=")
    assert shown["video"] == card["video"]  # the analysis contract is unchanged


def test_cards_without_a_copy_keep_their_player() -> None:
    cards = [_idea_card(_reel("A1"), READ), _idea_card(_reel("A2"), READ + timedelta(days=2))]
    out = vm.with_stored_videos(cards, {})
    assert [c["play"] for c in out] == [cards[0]["video"], ""]
    assert out is not cards and out[0] is not cards[0]


async def test_the_signed_copy_is_served_by_range(monkeypatch: pytest.MonkeyPatch) -> None:
    body = bytes(range(256)) * 4
    original = ap.reel_analysis_original
    monkeypatch.setattr(original, "source_size", lambda n, p, a: len(body))
    monkeypatch.setattr(
        original, "read_source_range", lambda n, p, a, start, end: body[start : end + 1]
    )
    path = ap.reel_source_path("instagram", "DecE2c8x7c_", ANALYSIS)
    transport = httpx.ASGITransport(app=ap.avatar_api)
    async with httpx.AsyncClient(transport=transport, base_url="http://qualify") as client:
        ok = await client.get(path, headers={"Range": "bytes=0-9"})
        forged = await client.get(path.replace("?s=", "?s=0"), headers={"Range": "bytes=0-9"})
    assert ok.status_code == 206 and ok.content == body[:10]
    assert forged.status_code == 404


# --------------------------------------------------------------------------------------
# the covers of the reviewed reels
# --------------------------------------------------------------------------------------


def test_a_reviewed_reel_shows_its_cover_from_r2_after_the_link_died() -> None:
    reel = _reel("DecE2c8x7c_", key="public/reel-covers/instagram/DecE2c8x7c_.jpg")
    card = _more_card(reel, READ + timedelta(days=6))
    assert card["cover"] == ap.stored_reel_cover_path("instagram", "DecE2c8x7c_")


def test_an_old_reviewed_reel_without_a_copy_keeps_the_placeholder() -> None:
    card = _more_card(_reel("DecE2c8x7c_"), READ + timedelta(days=6))
    assert card["cover"] == ""  # «La imagen ya no está disponible», as today


# --------------------------------------------------------------------------------------
# the screen's read
# --------------------------------------------------------------------------------------


def test_the_stored_videos_are_read_in_one_query(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[tuple[str, str]]] = []

    def read(tenant: UUID, keys: list[tuple[str, str]]) -> dict[tuple[str, str], UUID]:
        asked.append(list(keys))
        return {("instagram", "A1"): ANALYSIS}

    monkeypatch.setattr(reels_discovery.reel_analysis, "stored_sources", read)
    cards = [_idea_card(_reel("A1"), READ), _more_card(_reel("A2"), READ)]
    assert reels_discovery.stored_videos(TENANT, cards) == {("instagram", "A1"): ANALYSIS}
    assert asked == [[("instagram", "A1"), ("instagram", "A2")]]


def test_an_unreadable_analysis_never_costs_the_screen_its_cards(monkeypatch) -> None:
    def down(*args: object, **kwargs: object) -> None:
        raise RuntimeError("database down")

    monkeypatch.setattr(reels_discovery.reel_analysis, "stored_sources", down)
    card = _idea_card(_reel("A1"), READ)
    assert reels_discovery.stored_videos(TENANT, [card]) == {}
    assert vm.with_stored_videos([card], {}) == [card]


def test_the_player_plays_play_and_prefixes_a_backend_path() -> None:
    """`_reel_media` picks the embed on an empty `play` (not on `video`), and gives our
    `<video>` the copy's backend path behind the backend's origin, or the CDN link as is."""
    import reflex as rx

    keys = ("key", "cover", "video", "play", "embed", "rising", "top_rubro", "lift_views")
    reel = rx.Var.create({k: "" for k in (*keys, "lift", "cover_label", "network_label")})
    rendered = str(discover_reels._reel_media(reel).render())
    assert '"play"' in rendered and "startsWith" in rendered
    assert "getBackendURL" in rendered  # BACKEND_BASE in front of a backend path
    assert 'src:"video"' not in rendered.replace(" ", "")


def test_reels_ideas_vm_stays_pure() -> None:
    """The view model reads no database: the copies come in through `with_stored_videos`."""
    assert not hasattr(vm, "reel_analysis")
    assert not hasattr(vm, "tenant_session")
    assert uuid4() != ANALYSIS


@pytest.mark.parametrize("label", ["referente", "competidor"])
def test_a_reviewed_reel_that_is_not_an_idea_plays_our_signed_copy(label: str) -> None:
    """Criterion 7: an inspiration or competitor reel (not an idea) with its video in R2
    plays `/avatar/source/…`, never the network's embed, once the CDN link died."""
    reel = _reel("DecE2c8x7c_")
    card = vm.more_card(ReviewedReel(reel, _verdict(reel), label), now=READ + timedelta(days=3))
    (shown,) = vm.with_stored_videos([card], {("instagram", "DecE2c8x7c_"): ANALYSIS})
    assert shown["play"].startswith("/avatar/source/instagram/DecE2c8x7c_/")
    assert shown["play"] != shown["embed"]
