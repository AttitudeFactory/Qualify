"""The database side of «¿Cómo se vería tu marca?» (m-25042557). Blocking calls: the state runs
them off-thread. The rounds, favourites and activations are the ones of
`qualify_api.creative.brand_style_rounds` and `brand_style`; nothing here is decided twice."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.auth.business import open_business
from qualify_api.creative import brand_style
from qualify_api.creative import brand_style_samples as samples
from qualify_api.creative.brand_style_rounds import BrandStyleRounds
from qualify_shared.db.session import tenant_session

from . import brand_style_choice_vm as vm
from . import catalog_provider
from .brand_style_provider import is_own_style
from .catalog_cutout_provider import _view_path as cut_view_path
from .creative_provider import default_brand_id
from .r2_media import issue_view_path


class StyleChanged(Exception):
    """The brand's style is not the one the screen shows (another tab): ask before replacing."""


def _brand(tenant_id: UUID) -> UUID:
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        raise LookupError("the business has no brand")
    return brand_id


def _user(tenant_id: UUID, auth_user_id: str) -> UUID | None:
    """The local user (`users.id`) of the login, as in `brand_style_provider.go_back`."""
    return open_business(UUID(auth_user_id), tenant_id).user_id if auth_user_id else None


def load_screen(tenant_id: UUID, *, card: bool = False) -> vm.Screen:
    """`card`: for the card of Tu marca, which does not show what is asked for."""
    brand_id = _brand(tenant_id)
    active = brand_style.active_style(tenant_id=tenant_id, brand_id=brand_id)
    active_id = str(active.version_id) if active is not None else ""
    if active is not None and is_own_style(active):
        return vm.Screen(vm.OWN, active_id=active_id)
    options = BrandStyleRounds().options(tenant_id, brand_id)
    missing: tuple[str, ...] = ()
    if not (options.proposals or options.preparing or options.failed or options.paused):
        # what `request_more` would refuse for, not the automatic round's larger photo
        material = samples.read_material(tenant_id, brand_id)
        missing = samples.missing_in(material, automatic=False)
    screen = vm.screen(
        options,
        active_id=active_id,
        missing=missing,
        link=lambda key: issue_view_path(tenant_id, key, "image"),
    )
    if card or not (screen.kind in vm.ASKS_PHOTO or screen.kind == vm.NO_LOGO):
        return screen
    return replace(screen, needs=read_needs(tenant_id))


def read_needs(tenant_id: UUID, *, renew: bool = False, first: str = "") -> vm.Needs:
    """The photo to ask about, the products to choose from and what a new one implies. `renew`:
    with new addresses, when the browser could not load the photo. `first`: the photo that is
    being asked about, before any other while it is there. Never one a round failed for."""
    from qualify_api.catalog.models import BrandProduct  # noqa: PLC0415
    from qualify_api.connections.models import SocialConnection  # noqa: PLC0415
    from sqlalchemy import select  # noqa: PLC0415

    brand_id = _brand(tenant_id)
    material = samples.read_material(tenant_id, brand_id)
    with tenant_session(tenant_id) as session:
        products = session.execute(
            select(BrandProduct.id, BrandProduct.name)
            .where(BrandProduct.brand_id == brand_id, BrandProduct.is_active.is_(True))
            .order_by(BrandProduct.position, BrandProduct.name)
        ).all()
        number = session.scalar(
            select(SocialConnection.id)
            .where(SocialConnection.platform == "whatsapp", SocialConnection.status == "active")
            .limit(1)
        )
    return vm.Needs(
        photo=_catalog_photo(tenant_id, brand_id, material, renew=renew, first=first),
        products=[vm.ProductChoice(str(row.id), row.name) for row in products],
        whatsapp=number is not None,
        currency=catalog_provider.business_currency(tenant_id),
    )


def _catalog_photo(
    tenant_id: UUID, brand_id: UUID, material: samples.Material, *, renew: bool, first: str
) -> vm.CatalogPhoto:
    """The photo a round would put first, if the owner says yes: one already cut out, then one
    with a price, in the catalogue's order. One saved without its size goes last."""
    usable = {str(i) for i in samples.still_usable(material, (p.media_id for p in material.photos))}
    usable -= BrandStyleRounds().failed_photos(tenant_id, brand_id)
    ranked = sorted(
        (p for p in material.photos if p.media_id in usable),
        key=lambda p: (p.media_id != first, p.width is None, p.cut is None, not p.price),
    )
    for photo in ranked:
        url = issue_view_path(tenant_id, photo.object_key, "image", renew=renew)
        cut = photo.cut
        cut_url = cut_view_path(tenant_id, brand_id, cut.object_key) if cut else ""
        if url and (cut_url or cut is None):  # the owner only confirms what can be seen
            return vm.CatalogPhoto(
                media_id=photo.media_id,
                name=photo.name,
                url=url,
                cut_url=cut_url,
                cut_id=cut.cutout_id if cut else "",
            )
    return vm.CatalogPhoto()


# --- the photo the owner picks ---------------------------------------------------------------


def keep_draft(tenant_id: UUID, data: bytes) -> str:
    """The picked photo, until the owner says which product it is: a file next to the ones the
    catalogue has waiting, deleted with them after a day. Its key in the upload folder."""
    from .catalog_state import _staging_dir, _sweep_staging  # noqa: PLC0415 — cycle

    _sweep_staging(tenant_id)
    folder = _staging_dir(tenant_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid4().hex}_estilo.jpg"
    path.write_bytes(data)
    return path.relative_to(rx.get_upload_dir()).as_posix()


def draft_path(key: str) -> Path:
    return rx.get_upload_dir() / key


def create_product(
    tenant_id: UUID, *, name: str, price: Decimal | None, currency: str, auth_user_id: str
) -> str:
    """Out of the catalogue until it has its photo (`show_product`): an owner who leaves halfway
    never has a product on sale without one. Raises `CatalogError` with the owner's message."""
    made = catalog_provider.create_product(
        tenant_id,
        _brand(tenant_id),
        _user(tenant_id, auth_user_id),
        name=name,
        description="",
        category="",
        price_amount=price,
        price_currency=currency,
        is_active=False,
    )
    return str(made)


def show_product(
    tenant_id: UUID, product_id: str, *, name: str, price: Decimal | None, currency: str
) -> None:
    catalog_provider.show_product(
        tenant_id, UUID(product_id), name=name, price_amount=price, currency=currency
    )


def add_photo(tenant_id: UUID, product_id: str, draft: str) -> str:
    """The picked photo becomes one of the product's: its id. Raises `CatalogError`,
    `UnknownProduct`."""
    data = draft_path(draft).read_bytes()
    added = catalog_provider.add_media(
        tenant_id, UUID(product_id), data=data, filename="foto-de-producto.jpg"
    )
    return str(added)


def fresh_link(tenant_id: UUID, version_id: UUID, piece: str) -> str:
    """A new address for a drawing the browser could not load; "" when it is not there."""
    proposals = BrandStyleRounds().options(tenant_id, _brand(tenant_id)).proposals
    key = next((p.samples.get(piece, "") for p in proposals if p.version_id == version_id), "")
    return issue_view_path(tenant_id, key, "image", renew=True)


def ask_round(
    tenant_id: UUID,
    *,
    seen: str,
    auth_user_id: str,
    photo: tuple[str, str] | None = None,
) -> None:
    """«Preparar otras» and the first round: raises what `request_more` raises. A round is
    paid, so `seen` is the newest one the owner's screen knew (`Screen.seen`). Never for a brand
    with its own style. `photo`: the one the owner just confirmed, and the id of the cutout it
    was shown with ("": none)."""
    brand_id = _brand(tenant_id)
    active = brand_style.active_style(tenant_id=tenant_id, brand_id=brand_id)
    if active is not None and is_own_style(active):
        raise StyleChanged()
    BrandStyleRounds().request_more(
        tenant_id,
        brand_id,
        request_key=uuid4().hex,
        user_id=_user(tenant_id, auth_user_id),
        photo_ids=(UUID(photo[0]),) if photo else (),
        shown_cuts=(photo[1],) if photo else None,
        seen=seen,
    )


def set_favorite(tenant_id: UUID, version_id: UUID, *, favorite: bool, auth_user_id: str) -> None:
    brand_style.set_favorite(
        tenant_id=tenant_id,
        brand_id=_brand(tenant_id),
        version_id=version_id,
        favorite=favorite,
        user_id=_user(tenant_id, auth_user_id),
    )


def choose(tenant_id: UUID, version_id: UUID, *, known_active: str, auth_user_id: str) -> None:
    """Makes a proposal the brand's style: returning says it is in use. One that already was
    records nothing, so a retry is safe; `StyleChanged` when the brand uses another one than
    `known_active`, the one the owner was told about."""
    brand_id = _brand(tenant_id)
    proposals = BrandStyleRounds().options(tenant_id, brand_id).proposals
    if version_id not in {p.version_id for p in proposals}:
        raise brand_style.StyleVersionNotFound(str(version_id))
    active = brand_style.active_style(tenant_id=tenant_id, brand_id=brand_id)
    if active is not None and active.version_id != version_id:
        if str(active.version_id) != known_active:
            raise StyleChanged()
    brand_style.activate(
        tenant_id=tenant_id,
        brand_id=brand_id,
        version_id=version_id,
        kind="choose",
        request_key=uuid4().hex,
        actor_user_id=_user(tenant_id, auth_user_id),
        skip_if_active=True,
    )
