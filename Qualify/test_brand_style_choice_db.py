"""`db`-marked (m-25042557): the proposed styles against the test Postgres — what the screen
reads of real rounds, one activation per choice, one round per request, and another business's
options refused under RLS. The rounds go through the real worker; Claude, R2 and the render are
the stubs of `packages/api/tests/test_brand_style_rounds_db.py`."""

from __future__ import annotations

import io
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image
from qualify_api.catalog.business_media import BusinessMediaService
from qualify_api.catalog.business_media_models import BusinessMedia
from qualify_api.catalog.service import CatalogService, UnknownProduct
from qualify_api.creative import brand_style
from qualify_api.creative import brand_style_rounds as rounds
from qualify_api.creative import brand_style_samples as samples
from qualify_api.creative.brand_style_load import MEDIA_TITLE
from qualify_api.creative.product_cutouts import ProductCutoutService
from qualify_api.creative.worker.store import PostgresQueueStore
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from packages.api.tests import test_brand_style_db as styles
from packages.api.tests import test_brand_style_rounds_db as rounds_db

from . import brand_style_auto, brand_style_provider, catalog_gallery_provider, catalog_provider
from . import brand_style_choice_provider as provider
from . import brand_style_choice_vm as vm

pytestmark = pytest.mark.db

TENANT = rounds_db.TENANT
brand = rounds_db.brand
_no_jobs_left = rounds_db._no_jobs_left


@pytest.fixture(autouse=True)
def _this_brand(monkeypatch: pytest.MonkeyPatch, brand: UUID) -> Iterator[None]:
    """The tests' business has one brand per test: the page would open the eldest. Its rounds
    leave the queue afterwards: the queue's own tests count what the business has waiting."""
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    monkeypatch.setattr(provider, "default_brand_id", lambda tenant: brand)
    monkeypatch.setattr(brand_style_provider, "default_brand_id", lambda tenant: brand)
    yield
    with tenant_session(TENANT) as session:
        session.execute(text("UPDATE creative_jobs SET status = 'cancelled'"))
    PostgresQueueStore().recover(now=datetime.now(UTC) + timedelta(hours=1), tenant_ids=(TENANT,))


def _round(brand: UUID) -> rounds.StyleRound:
    return rounds_db.Stand().work(rounds_db._ask(brand))


def _count(table: str, brand: UUID) -> int:
    with tenant_session(TENANT) as session:
        found = session.execute(
            text(f"SELECT count(*) FROM {table} WHERE brand_id = :b"),  # noqa: S608
            {"b": brand},
        )
        return found.scalar_one()


def _choose(version: str, *, known: str = "") -> None:
    provider.choose(TENANT, UUID(version), known_active=known, auth_user_id="")


def test_a_marked_one_and_the_new_round_are_shown_and_the_rest_is_kept(brand: UUID) -> None:
    first = _round(brand)
    marked = first.accepted[1].version_id
    provider.set_favorite(TENANT, marked, favorite=True, auth_user_id="")
    second = _round(brand)
    shown = provider.load_screen(TENANT)
    assert shown.kind == vm.OPTIONS and shown.footer == vm.MORE
    assert [r.id for r in shown.options] == [str(a.version_id) for a in second.accepted]
    assert [r.id for r in shown.liked] == [str(marked)] and shown.liked[0].favorite
    assert all(r.hero and r.alt and r.story for r in (*shown.options, *shown.liked))
    assert not any(str(TENANT) in r.hero for r in shown.options)  # an opaque link
    assert _count("brand_style_versions", brand) == 8


def test_choosing_is_one_activation_whatever_is_tapped(brand: UUID) -> None:
    _round(brand)
    chosen, other = (r.id for r in provider.load_screen(TENANT).options[:2])
    ready = threading.Barrier(2)

    def tap() -> None:
        ready.wait()
        _choose(chosen)

    with ThreadPoolExecutor(2) as pool:
        for tapped in [pool.submit(tap) for _ in range(2)]:
            tapped.result()
    _choose(chosen)  # another tab, the same style
    assert _count("brand_style_activations", brand) == 1
    with pytest.raises(provider.StyleChanged):  # another tab that never saw that choice
        _choose(other)
    assert _count("brand_style_activations", brand) == 1
    after = provider.load_screen(TENANT)
    assert after.active_id == chosen and [r.in_use for r in after.options].count(True) == 1
    _choose(other, known=chosen)
    assert provider.load_screen(TENANT).active_id == other
    current, previous = brand_style_provider.load_styles(TENANT)
    assert current["id"] == other and [row["id"] for row in previous] == [chosen]


def test_a_tab_left_open_never_opens_a_second_round(brand: UUID) -> None:
    before = provider.load_screen(TENANT)
    assert before.options == [] and before.seen == ""
    done = _round(brand)  # asked for in another tab, and finished
    with pytest.raises(rounds.RoundsMoved):
        provider.ask_round(TENANT, seen=before.seen, auth_user_id="")
    assert _count("brand_style_rounds", brand) == 1
    after = provider.load_screen(TENANT)
    assert after.kind == vm.OPTIONS and after.seen == str(done.id)
    provider.ask_round(TENANT, seen=after.seen, auth_user_id="")  # now knowing it
    provider.ask_round(TENANT, seen=after.seen, auth_user_id="")  # joins the open one
    assert _count("brand_style_rounds", brand) == 2


def test_a_round_that_opens_and_ends_during_the_tap_is_not_doubled(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worst case for two tabs: the other one's round starts and finishes after this tap
    was first checked and before it opens its own."""
    seen = str(_round(brand).id)
    read, others = samples.read_material, []

    def meanwhile(tenant: UUID, of_brand: UUID) -> samples.Material:
        found = read(tenant, of_brand)
        if not others:
            others.append(1)
            others.append(_round(brand))
        return found

    monkeypatch.setattr(
        provider, "BrandStyleRounds", lambda: rounds.BrandStyleRounds(read_material=meanwhile)
    )
    with pytest.raises(rounds.RoundsMoved):
        provider.ask_round(TENANT, seen=seen, auth_user_id="")
    assert len(others) == 2 and _count("brand_style_rounds", brand) == 2


def test_two_tabs_that_ask_at_once_get_one_round(brand: UUID) -> None:
    seen = str(_round(brand).id)
    ready = threading.Barrier(2)

    def tap() -> None:
        ready.wait()
        provider.ask_round(TENANT, seen=seen, auth_user_id="")

    with ThreadPoolExecutor(2) as pool:
        for tapped in [pool.submit(tap) for _ in range(2)]:
            tapped.result()
    assert _count("brand_style_rounds", brand) == 2


def test_a_picture_gets_a_new_address(brand: UUID) -> None:
    _round(brand)
    row = provider.load_screen(TENANT).options[0]
    assert provider.load_screen(TENANT).options[0].hero == row.hero  # reused while it lives
    new = provider.fresh_link(TENANT, UUID(row.id), "product_hero")
    assert new and new != row.hero
    assert provider.load_screen(TENANT).options[0].hero == new
    assert provider.fresh_link(TENANT, uuid4(), "product_hero") == ""


def test_the_wait_is_shown_from_when_it_was_asked(brand: UUID) -> None:
    asked = rounds_db._ask(brand)
    shown = provider.load_screen(TENANT)
    assert shown.seen == str(asked.id)
    assert shown.kind == vm.PREPARING
    assert shown.preparing_since == pytest.approx(asked.created_at.timestamp(), abs=5)


def _jobs() -> int:
    with tenant_session(TENANT) as session:
        found = session.execute(text("SELECT count(*) FROM creative_jobs WHERE status = 'queued'"))
        return found.scalar_one()


def test_a_catalogue_photo_without_a_cutout_waits_for_the_owner_and_goes_whole(
    brand: UUID,
) -> None:
    """The commonest business: its logo, photos in the catalogue, no approved cutout."""
    photos = samples.read_material(TENANT, brand).photos
    assert len(photos) == 2 and all(p.cut is None for p in photos)
    shown, jobs = provider.load_screen(TENANT), _jobs()
    assert shown.kind == vm.NO_PHOTO
    with pytest.raises(rounds.MissingMinimum) as refused:
        provider.ask_round(TENANT, seen=shown.seen, auth_user_id="")
    assert refused.value.choose_photo and refused.value.missing == (samples.MISSING_PHOTO,)
    assert _count("brand_style_rounds", brand) == 0 and _jobs() == jobs

    yes = photos[1]  # not the one the round would have put first
    asked = rounds.BrandStyleRounds().request_more(
        TENANT,
        brand,
        request_key=uuid4().hex,
        user_id=None,
        photo_ids=[UUID(yes.media_id)],
        seen=shown.seen,
    )
    assert {p.media_id for p in asked.inputs.photos.values()} == {yes.media_id}
    assert asked.inputs.confirmed == [yes.media_id]
    stand = rounds_db.Stand()
    done = stand.work(asked)
    assert len(done.accepted) == 4
    drawn = [r.content for r in stand.render.requests]
    slots = [c["product"] for c in drawn if "product" in c]  # the other story has only a photo
    assert len(slots) == 12 and {s["photo"] for s in slots} == {f"asset://{yes.media_id}"}
    assert not any(s.get("cutout") for s in slots)

    # «Preparar otras»: the same photo, without asking for it again
    provider.ask_round(TENANT, seen=str(done.id), auth_user_id="")
    more = rounds_db.REPO.get(TENANT, UUID(provider.load_screen(TENANT).seen))
    assert more is not None and more.id != done.id
    assert {p.media_id for p in more.inputs.photos.values()} == {yes.media_id}


def _jpeg(size: tuple[int, int] = (900, 1200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 80, 40)).save(buffer, format="JPEG")
    return buffer.getvalue()


def test_the_photo_of_the_page_is_the_one_the_round_draws(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With its approved cutout, when it has one: another one since the page was read is
    refused, and nothing is opened."""
    before = provider.load_screen(TENANT)
    assert before.needs is not None and before.needs.currency
    photo = before.needs.photo
    assert photo.url and photo.cut_id == photo.cut_url == ""
    card = provider.load_screen(TENANT, card=True)
    assert card.needs is None and card.kind == vm.START  # the uncut photo is not asked for
    rounds_db._cutout(brand, UUID(photo.media_id), "approved")
    with pytest.raises(rounds.PhotoChanged):
        provider.ask_round(
            TENANT, seen=before.seen, auth_user_id="", photo=(photo.media_id, photo.cut_id)
        )
    assert _count("brand_style_rounds", brand) == 0
    # a cutout that cannot be shown is not one to say yes to: the other photo is asked about
    monkeypatch.setattr(provider, "cut_view_path", lambda *_key: "")
    assert provider.read_needs(TENANT).photo.media_id not in ("", photo.media_id)
    monkeypatch.setattr(provider, "cut_view_path", lambda *_key: "/r2seasonal/cut")
    after = provider.load_screen(TENANT)
    assert after.kind == vm.START and after.needs is not None
    now = after.needs.photo
    assert now.media_id == photo.media_id and now.cut_id and now.cut_url and now.url
    provider.ask_round(TENANT, seen="", auth_user_id="", photo=(now.media_id, now.cut_id))
    asked = rounds_db.REPO.get(TENANT, UUID(provider.load_screen(TENANT).seen))
    assert asked is not None and asked.inputs.confirmed == [now.media_id]
    assert asked.inputs.hero.cut is not None and asked.inputs.hero.cut.cutout_id == now.cut_id


def test_a_retry_never_draws_what_the_owner_has_not_seen(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The confirmed photo of a failed round, with a cutout approved since, and then out of the
    catalogue: nothing is opened, and the page asks about the one there is."""
    monkeypatch.setattr(provider, "cut_view_path", lambda *_key: "/r2seasonal/cut")
    photo, other = samples.read_material(TENANT, brand).photos[:2]
    provider.ask_round(TENANT, seen="", auth_user_id="", photo=(photo.media_id, ""))
    failed = provider.load_screen(TENANT).seen
    rounds_db.REPO.settle(
        TENANT, UUID(failed), status="failed", reason=rounds.NOT_STARTED, at=datetime.now(UTC)
    )
    jobs = _jobs()
    rounds_db._cutout(brand, UUID(photo.media_id), "approved")
    rounds_db._cutout(brand, UUID(other.media_id), "approved")
    with pytest.raises(rounds.PhotoChanged) as changed:
        provider.ask_round(TENANT, seen=failed, auth_user_id="")
    assert changed.value.photo_id == photo.media_id
    assert provider.read_needs(TENANT, first=photo.media_id).photo.media_id == photo.media_id
    with tenant_session(TENANT) as session:
        session.execute(
            text("UPDATE brand_products SET is_active = false WHERE id = :p"),
            {"p": photo.product_id},
        )
    with pytest.raises(rounds.PhotoRefused) as gone:
        provider.ask_round(TENANT, seen=failed, auth_user_id="")
    assert gone.value.gone and _count("brand_style_rounds", brand) == 1 and _jobs() == jobs
    now = provider.read_needs(TENANT, first=photo.media_id).photo
    assert now.media_id == other.media_id and now.cut_id


def test_a_photo_a_round_failed_for_is_never_proposed_again(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not even when the photo chosen instead leaves the catalogue before the next try."""
    monkeypatch.setattr(provider, "cut_view_path", lambda *_key: "/r2seasonal/cut")
    bad, other = samples.read_material(TENANT, brand).photos[:2]
    assert provider.read_needs(TENANT).photo.media_id == bad.media_id
    seen = ""
    for photo, reason in ((bad, rounds.PHOTO_TOO_SMALL), (other, rounds.NOT_STARTED)):
        provider.ask_round(TENANT, seen=seen, auth_user_id="", photo=(photo.media_id, ""))
        seen = provider.load_screen(TENANT).seen
        rounds_db.REPO.settle(
            TENANT, UUID(seen), status="failed", reason=reason, at=datetime.now(UTC)
        )
        # the newest round failed for something else: the other photo is still a good one
        assert provider.read_needs(TENANT, first=bad.media_id).photo.media_id == other.media_id
    with tenant_session(TENANT) as session:
        session.execute(
            text("UPDATE brand_products SET is_active = false WHERE id = :p"),
            {"p": other.product_id},
        )
    with pytest.raises(rounds.PhotoRefused):
        provider.ask_round(TENANT, seen=seen, auth_user_id="", photo=(other.media_id, ""))
    needs = provider.read_needs(TENANT)
    assert needs.photo.media_id == "" and len(needs.products) == 1


def test_a_failed_pair_of_photos_loses_neither_on_the_photo_step(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """m-25389259: which of the two failed is not stored."""
    monkeypatch.setattr(provider, "cut_view_path", lambda *_key: "/r2seasonal/cut")
    both = [p.media_id for p in samples.read_material(TENANT, brand).photos[:2]]
    seen = [UUID(i) for i in both]
    service = rounds.BrandStyleRounds()
    first = service.request_automatic(TENANT, brand, reviewed_photos=seen)
    assert {p.media_id for p in first.inputs.photos.values()} == set(both)
    rounds_db.REPO.settle(
        TENANT, first.id, status="failed", reason=rounds.PHOTO_UNREADABLE, at=datetime.now(UTC)
    )
    for photo_id in both:
        assert provider.read_needs(TENANT, first=photo_id).photo.media_id == photo_id
    again = service.request_automatic(TENANT, brand, reviewed_photos=seen)
    assert len({p.media_id for p in again.inputs.photos.values()}) == 1


def test_a_picked_photo_becomes_a_product_and_the_main_photo_of_the_round(
    brand: UUID, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(provider.rx, "get_upload_dir", lambda: tmp_path)
    kept: dict[str, bytes] = {}
    store = SimpleNamespace(write=kept.__setitem__)
    service = CatalogService(store=store, on_new_photo=ProductCutoutService().cut_new_photo)
    monkeypatch.setattr(catalog_provider, "_service", lambda: service)
    jobs = _jobs()
    draft = provider.keep_draft(TENANT, _jpeg())
    assert str(TENANT) in draft and provider.draft_path(draft).is_file()
    assert len(provider.read_needs(TENANT).products) == 2  # nothing in the catalogue yet
    product = provider.create_product(
        TENANT, name="Shawarma", price=None, currency="COP", auth_user_id=""
    )
    # out of the catalogue until it has its photo, and with what was written last
    assert product not in {p.id for p in provider.read_needs(TENANT).products}
    media = provider.add_photo(TENANT, product, draft)
    assert product not in {p.id for p in provider.read_needs(TENANT).products}
    provider.show_product(
        TENANT, product, name="Shawarma mixto", price=Decimal(18000), currency="COP"
    )
    assert _count("product_media_cutouts", brand) == 0 and _jobs() == jobs  # no cutout by itself
    assert len(kept) == 1
    provider.ask_round(TENANT, seen="", auth_user_id="", photo=(media, ""))
    asked = rounds_db.REPO.get(TENANT, UUID(provider.load_screen(TENANT).seen))
    assert asked is not None and asked.inputs.confirmed == [media]
    assert {p.media_id for p in asked.inputs.photos.values()} == {media}
    assert asked.inputs.hero.name == "Shawarma mixto" and "18" in asked.inputs.hero.price
    needs = provider.read_needs(TENANT)
    assert product in {p.id for p in needs.products} and not needs.whatsapp


def _business_photo(tenant: UUID, brand: UUID, **row: Any) -> str:
    media_id = uuid4()
    base = {
        "media_type": "image",
        "object_key": f"gallery/{tenant}/{media_id}/photo.jpg",
        "content_type": "image/jpeg",
        "width": 1080,
        "height": 1350,
        "bytes": 1000,
        "position": 0,
        "pipeline_version": "test",
    }
    with tenant_session(tenant) as session:
        session.add(BusinessMedia(id=media_id, tenant_id=tenant, brand_id=brand, **{**base, **row}))
    return str(media_id)


def test_the_gallery_offers_only_this_business_s_own_photos_a_round_can_use(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = BusinessMediaService(gate=SimpleNamespace(), staging_root=Path("/nowhere"))
    monkeypatch.setattr(catalog_gallery_provider, "_service", lambda: media)
    files = SimpleNamespace(write=None, delete=None)
    monkeypatch.setattr(catalog_provider, "_service", lambda: CatalogService(store=files))
    bad, good = samples.read_material(TENANT, brand).photos[:2]
    own = _business_photo(TENANT, brand)
    unmeasured = _business_photo(TENANT, brand, width=None, height=None)
    refused = [
        _business_photo(TENANT, brand, height=400),
        _business_photo(TENANT, brand, title=MEDIA_TITLE),  # of a style, not of the shop
        _business_photo(TENANT, brand, deleted_at=datetime.now(UTC)),
        _business_photo(rounds_db.OTHER, rounds_db._brand(rounds_db.OTHER)),
        _business_photo(TENANT, rounds_db._brand(TENANT)),  # another brand of the same business
    ]
    provider.ask_round(TENANT, seen="", auth_user_id="", photo=(bad.media_id, ""))
    seen = provider.load_screen(TENANT).seen
    rounds_db.REPO.settle(
        TENANT, UUID(seen), status="failed", reason=rounds.PHOTO_TOO_SMALL, at=datetime.now(UTC)
    )
    found = provider.gallery(TENANT)
    assert found.tokens == {f"p:{good.media_id}", f"n:{own}", f"n:{unmeasured}"}
    assert all(one.spoken for one in (*found.business, *found.products[0].choices))
    assert provider.read_needs(TENANT).gallery
    monkeypatch.setattr(provider, "upload_path", _file_of())
    assert own in provider.gallery_photo(TENANT, own).decode()
    for one in refused:
        with pytest.raises(LookupError):
            provider.gallery_photo(TENANT, one)
    # and more options never start again with the photo that failed
    with pytest.raises(rounds.MissingMinimum):
        provider.ask_round(TENANT, seen=seen, auth_user_id="")
    assert _count("brand_style_rounds", brand) == 1


def _file_of() -> Any:
    @contextmanager
    def opened(tenant_id: UUID, key: str) -> Iterator[Any]:
        assert tenant_id == TENANT
        yield SimpleNamespace(read_bytes=key.encode)

    return opened


def test_inicio_counts_the_options_until_one_is_chosen(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert provider.options_ready(TENANT) == 0
    first = _round(brand)
    assert provider.options_ready(TENANT) == len(first.accepted) == 4
    provider.set_favorite(TENANT, first.accepted[1].version_id, favorite=True, auth_user_id="")
    _round(brand)
    assert provider.options_ready(TENANT) == 5  # what the page shows
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "off")
    assert provider.options_ready(TENANT) == 0
    monkeypatch.setenv("QUALIFY_BRAND_STYLE", "on")
    _choose(str(first.accepted[1].version_id))
    assert provider.options_ready(TENANT) == 0


def test_another_business_never_uses_a_photo_or_a_product_of_this_one(
    brand: UUID, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(provider.rx, "get_upload_dir", lambda: tmp_path)
    mine = provider.read_needs(TENANT)
    other = rounds_db._brand(rounds_db.OTHER)
    with tenant_session(rounds_db.OTHER) as session:
        session.execute(
            text("UPDATE brand_kits SET logo_asset_key = 'x' WHERE brand_id = :b"), {"b": other}
        )
    monkeypatch.setattr(provider, "default_brand_id", lambda tenant: other)
    theirs = provider.read_needs(rounds_db.OTHER)
    assert mine.products and not {p.id for p in mine.products} & {p.id for p in theirs.products}
    with pytest.raises(rounds.PhotoRefused):
        provider.ask_round(
            rounds_db.OTHER, seen="", auth_user_id="", photo=(mine.photo.media_id, "")
        )
    draft = provider.keep_draft(rounds_db.OTHER, _jpeg())
    with pytest.raises(UnknownProduct):
        provider.add_photo(rounds_db.OTHER, mine.products[0].id, draft)


def test_without_any_photo_one_is_asked_for_and_nothing_is_spent(brand: UUID) -> None:
    with tenant_session(TENANT) as session:
        session.execute(
            text("UPDATE brand_products SET is_active = false WHERE brand_id = :b"), {"b": brand}
        )
    shown, jobs = provider.load_screen(TENANT), _jobs()
    assert shown.kind == vm.NO_PHOTO and shown.options == []
    with pytest.raises(rounds.MissingMinimum) as refused:
        provider.ask_round(TENANT, seen=shown.seen, auth_user_id="")
    assert refused.value.missing == (samples.MISSING_PHOTO,) and not refused.value.choose_photo
    assert _count("brand_style_rounds", brand) == 0 and _jobs() == jobs


def test_what_is_missing_is_what_a_request_would_be_refused_for(brand: UUID) -> None:
    shown = provider.load_screen(TENANT)
    try:
        provider.ask_round(TENANT, seen=shown.seen, auth_user_id="")
        refused = False
    except rounds.MissingMinimum:
        refused = True
    assert (shown.kind == vm.NO_PHOTO) == refused and shown.kind in (vm.NO_PHOTO, vm.START)


def _loaded(brand: UUID) -> str:
    """The brand uses a style that was loaded by hand."""
    own = brand_style.save_version(
        tenant_id=TENANT, brand_id=brand, version=styles._new(styles._doc())
    )
    styles._activate(brand, own, tenant=TENANT)
    return str(own)


def _active(brand: UUID) -> Any:
    return brand_style.active_style(tenant_id=TENANT, brand_id=brand)


def test_a_loaded_style_gets_options_only_when_the_owner_asks(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    own, before = _loaded(brand), _jobs()
    monkeypatch.setattr(brand_style_auto, "_finished", lambda *_args: True)
    shown = provider.load_screen(TENANT)
    assert shown.own and shown.kind in vm.NOTHING_ASKED and shown.active_id == own
    assert provider.load_screen(TENANT, card=True).own
    # neither a new logo nor an approved cutout starts anything
    assert not brand_style_auto.after_logo_save(TENANT, brand, "")
    assert not brand_style_auto.after_cutout_approved(TENANT, brand)
    assert provider.options_ready(TENANT) == 0
    assert _count("brand_style_rounds", brand) == 0 and _jobs() == before

    photo = provider.read_needs(TENANT).photo
    provider.ask_round(
        TENANT, seen=shown.seen, auth_user_id="", photo=(photo.media_id, photo.cut_id)
    )
    assert _count("brand_style_rounds", brand) == 1
    preparing = provider.load_screen(TENANT)
    assert (
        preparing.kind == vm.PREPARING and preparing.own and str(_active(brand).version_id) == own
    )


def test_going_back_to_a_loaded_style_brings_it_back_exactly(brand: UUID) -> None:
    own = _loaded(brand)
    before = _active(brand)
    _round(brand)
    shown = provider.load_screen(TENANT)
    assert shown.own and shown.kind == vm.OPTIONS and len(shown.options) == 4
    assert _active(brand).version_id == before.version_id  # until the owner says so
    with pytest.raises(provider.StyleChanged):
        _choose(shown.options[0].id)
    _choose(shown.options[0].id, known=own)
    assert not provider.load_screen(TENANT).own
    current, previous = brand_style_provider.load_styles(TENANT)
    assert current["id"] == shown.options[0].id and [row["id"] for row in previous] == [own]

    brand_style_provider.go_back(TENANT, UUID(own), request_key=uuid4().hex, auth_user_id="")
    after = _active(brand)
    assert after.schema_version == "ported_v0" and after.library_version is None
    assert replace(after, since=before.since) == before
    again = provider.load_screen(TENANT)
    assert again.own and [r.id for r in again.options] == [r.id for r in shown.options]


def test_without_rounds_the_earlier_ones_can_be_chosen(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _round(brand)
    provider.set_favorite(TENANT, first.accepted[0].version_id, favorite=True, auth_user_id="")
    second = _round(brand)
    assert provider.load_screen(TENANT).earlier == []
    _round(brand)
    ready = provider.options_ready(TENANT)
    shown = provider.load_screen(TENANT)
    assert shown.footer == vm.NONE_LEFT and len(shown.liked) == 1
    kept = [str(a.version_id) for a in (*second.accepted, *first.accepted[1:])]
    assert [r.id for r in shown.earlier] == kept and ready == 5  # Crear's number is the same
    # one that is marked stays where it was, and only for the owner who saw it there
    provider.set_favorite(TENANT, UUID(kept[0]), favorite=True, auth_user_id="")
    places = dict.fromkeys(kept, False)
    assert [r.id for r in provider.load_screen(TENANT, places=places).earlier] == kept
    assert kept[0] in {r.id for r in provider.load_screen(TENANT).liked}
    _choose(kept[-1])
    assert str(_active(brand).version_id) == kept[-1]
    # another business, even by the brand's name and with its options as known
    monkeypatch.setattr(provider, "default_brand_id", lambda tenant: brand)
    theirs = provider.load_screen(rounds_db.OTHER, places=places)
    assert theirs.options == theirs.liked == theirs.earlier == [] and not theirs.own


def test_another_business_sees_and_chooses_nothing_of_this_one(
    brand: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    theirs = _round(brand).accepted[0].version_id
    other = rounds_db._brand(rounds_db.OTHER)
    # even asking for the first one's brand by name
    for asked in (other, brand):
        monkeypatch.setattr(provider, "default_brand_id", lambda tenant, b=asked: b)
        shown = provider.load_screen(rounds_db.OTHER)
        assert shown.options == [] and shown.liked == []
        with pytest.raises(brand_style.StyleVersionNotFound):
            provider.choose(rounds_db.OTHER, theirs, known_active="", auth_user_id="")
        with pytest.raises(brand_style.StyleVersionNotFound):
            provider.set_favorite(rounds_db.OTHER, theirs, favorite=True, auth_user_id="")
        assert provider.fresh_link(rounds_db.OTHER, theirs, "product_hero") == ""
    assert _count("brand_style_activations", brand) == 0
