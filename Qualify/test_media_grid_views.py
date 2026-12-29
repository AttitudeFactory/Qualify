"""The grids show the small picture (`grid_url`); what is enlarged, shared, edited or
published keeps the original."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
import reflex as rx
from qualify_api.creative.gallery_media import GalleryMedium
from qualify_api.planner.post_reader import ApprovalStatus, PostSummary

from . import (
    catalog_gallery_page,
    catalog_gallery_provider,
    create_gallery_page,
    create_gallery_provider,
    creative_pages,
    planner_drawer,
    planner_page,
    planner_provider,
    post_card,
)
from .catalog_gallery_vm import CutCardVM, GalleryItemVM, build_gallery_items
from .create_gallery_vm import ChosenVM, chosen_tiles
from .planner_vm import (
    CardInput,
    EventCardVM,
    PlanItem,
    PlanRowVM,
    PostOptionVM,
    build_card,
    build_plan_row,
)
from .test_catalog_gallery_vm import _PHOTO, _VIDEO, _url

_TENANT = UUID(int=1)
_KEY = f"t/{_TENANT}/generated/d/photo.jpg"


def _small(_tenant: UUID, key: str) -> str:
    return f"/r2media/small:{key}"


def _none(_tenant: UUID, _key: str) -> None:
    return None


def _broken(_tenant: UUID, _key: str) -> str:
    raise RuntimeError("redis down")


@pytest.fixture
def originals(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (planner_provider, catalog_gallery_provider, create_gallery_provider):
        monkeypatch.setattr(module, "issue_view_path", lambda _t, key, _k: f"/r2media/{key}")


def _post() -> PostSummary:
    return PostSummary(
        post_id=UUID(int=5),
        brand_id=UUID(int=2),
        title="Arepas",
        approval=ApprovalStatus.APPROVED,
        category="story",
        thumbnail_url=_KEY,
        media_types=("image",),
        is_publishable=True,
    )


@pytest.mark.parametrize(
    "issue, expected",
    [(_small, f"/r2media/small:{_KEY}"), (_none, "/orig"), (_broken, "/orig")],
)
def test_the_planner_grid_url_falls_back(monkeypatch, issue, expected: str) -> None:
    monkeypatch.setattr(planner_provider, "issue_thumb_path", issue)
    assert planner_provider._grid_url(_TENANT, _KEY, "/orig") == expected


def test_a_picture_outside_the_store_is_never_asked_for(monkeypatch) -> None:
    monkeypatch.setattr(planner_provider, "issue_thumb_path", _broken)
    for url in ("https://x/y.jpg", "local/y.jpg"):
        assert planner_provider._grid_url(_TENANT, url, url) == url
    assert planner_provider._grid_url(_TENANT, None, None) == ""


def test_the_publication_keeps_its_original_for_sharing(monkeypatch, originals) -> None:
    monkeypatch.setattr(planner_provider, "issue_thumb_path", _small)
    post = _post()
    thumbnails = {str(post.post_id): planner_provider._thumbnail_url(_TENANT, _KEY)}
    grid = planner_provider._grid_urls(_TENANT, [post], thumbnails)
    option = planner_provider._post_option(
        post, thumbnails=thumbnails, grid_url=grid[str(post.post_id)]
    )
    assert option.grid_url == f"/r2media/small:{_KEY}"
    assert option.thumbnail_url == f"/r2media/{_KEY}"
    assert option.story_share_url == f"/r2media/{_KEY}"
    assert planner_provider.story_share_url_of(_TENANT, post) == f"/r2media/{_KEY}"
    assert planner_provider._post_option(post, thumbnails=thumbnails).grid_url == (
        option.thumbnail_url
    )


@pytest.mark.parametrize("small, expected", [("/small", "/small"), ("", "/orig")])
def test_week_cards_and_plan_rows_carry_the_grid_url(small: str, expected: str) -> None:
    card = build_card(
        CardInput(
            event_id="e",
            post_id="p",
            scheduled_at=datetime(2026, 12, 1, tzinfo=UTC),
            status="scheduled",
            overdue=False,
            connection_id="c",
            post_title="t",
            thumbnail_url="/orig",
            grid_url=small,
        ),
        zone=ZoneInfo("UTC"),
        connections={},
    )
    assert (card.grid_url, card.thumbnail_url) == (expected, "/orig")
    option = PostOptionVM(
        post_id="p",
        title="t",
        caption_excerpt="",
        thumbnail_url="/orig",
        category_label="",
        approval_label="",
        approval_tone="neutral",
        detail_href="",
        grid_url=small,
    )
    row = build_plan_row(PlanItem(post_id="p"), post=option, connections=[])
    assert (row.grid_url, row.thumbnail_url) == (expected, "/orig")


def _grid(key: str) -> str:
    return f"/small/{key}"


def test_galeria_tiles_use_the_small_picture_and_keep_the_rest() -> None:
    items = build_gallery_items([_PHOTO, _VIDEO], [], _url, grid_url_for=_grid)
    by_type = {i.media_type: i for i in items}
    photo, video = by_type["image"], by_type["video"]
    assert photo.grid_url == f"/small/{_PHOTO.object_key}"
    assert photo.thumb_url == f"/r2media/image:{_PHOTO.object_key}"
    assert video.grid_url == f"/small/{_VIDEO.poster_key}"
    assert video.video_url == f"/r2media/video:{_VIDEO.object_key}"
    for item in build_gallery_items([_PHOTO, _VIDEO], [], _url, grid_url_for=lambda _: None):
        assert item.grid_url == item.thumb_url


@pytest.mark.parametrize("issue", [_small, _none, _broken])
def test_the_galeria_provider_fills_grid_url(monkeypatch, originals, issue) -> None:
    service = SimpleNamespace(
        list_business_media=lambda **_: (_PHOTO,),
        list_gallery_jobs=lambda **_: (),
        list_cut_jobs=lambda **_: (),
    )
    monkeypatch.setattr(catalog_gallery_provider, "_service", lambda: service)
    monkeypatch.setattr(catalog_gallery_provider, "tenant_timezone", lambda _: "UTC")
    monkeypatch.setattr(catalog_gallery_provider, "issue_thumb_path", issue)
    (item,) = catalog_gallery_provider.load_gallery(_TENANT, UUID(int=2)).items
    original = f"/r2media/{_PHOTO.object_key}"
    assert item.thumb_url == original
    small = f"/r2media/small:{_PHOTO.object_key}"
    assert item.grid_url == (small if issue is _small else original)


def test_create_tiles_use_the_small_picture_only_for_pictures() -> None:
    media = [
        GalleryMedium(
            origin="business",
            media_id=UUID(int=n),
            media_type=kind,
            object_key=f"gallery/x/{n}/{kind}",
            poster_key=poster,
            duration_ms=None,
            has_audio=False,
            product_name="",
        )
        for n, kind, poster in ((1, "image", None), (2, "video", "p.jpg"), (3, "video", None))
    ]
    photo, video, bare = chosen_tiles(media, lambda k, _: f"/v/{k}", _grid)
    assert (photo.thumb, photo.grid_url) == ("/v/gallery/x/1/image", "/small/gallery/x/1/image")
    assert (video.thumb, video.grid_url, video.video) == ("/v/p.jpg", "/small/p.jpg", "")
    # no poster: the video is its own picture, never an image
    assert (bare.thumb, bare.grid_url, bare.video) == ("", "", "/v/gallery/x/3/video")
    for tile in chosen_tiles(media, lambda k, _: f"/v/{k}", lambda _: None):
        assert tile.grid_url == tile.thumb


def _var(cls: type) -> rx.Var:
    return rx.Var(_js_expr="row", _var_type=cls).guess_type()


@pytest.mark.parametrize(
    "component",
    [
        lambda: creative_pages._gallery_card(_var(PostOptionVM)),
        lambda: post_card.post_card(_var(PostOptionVM), actions=rx.box()),
        lambda: planner_drawer._tile(_var(PostOptionVM)),
        lambda: planner_drawer._plan_card(_var(PlanRowVM)),
        lambda: planner_drawer._story_mock(_var(PlanRowVM)),
        lambda: planner_drawer._reel_mock(_var(PlanRowVM)),
        lambda: planner_drawer._feed_mock(_var(PlanRowVM)),
        lambda: planner_page._chip_detail(_var(EventCardVM)),
        lambda: planner_page._list_item(_var(EventCardVM)),
        lambda: planner_page._strip_thumb(_var(EventCardVM)),
        lambda: catalog_gallery_page._picture(_var(GalleryItemVM)),
        lambda: catalog_gallery_page._cut_card(_var(CutCardVM)),
        lambda: create_gallery_page._picture(_var(ChosenVM)),
    ],
)
def test_every_grid_reads_the_small_picture(component) -> None:
    rendered = str(component())
    found = [m[1] for m in re.finditer(r'jsx\("img",\{.*?src:(.{0,80})', rendered)]
    sources = [source for source in found if not source.startswith('""')]  # no empty ones
    assert sources
    for source in sources:
        assert 'row?.["grid_url"]' in source


def test_the_event_panel_keeps_the_original() -> None:
    assert "grid_url" not in str(planner_drawer._detail_body())
