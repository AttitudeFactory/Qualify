"""What a round of brand styles is made from: the business's own data, read once and kept on the
round (`brand_style_rounds.inputs`), and the content each sample piece draws with it (m-25042555).

- `read_material` — the logo, its colours, the sector, the products and their photos, as they
  are saved now. It decides nothing.
- `choose_inputs` — the photos a round uses, or what is missing (`MISSING_LOGO`,
  `MISSING_PHOTO`). Only photos of the catalog get here: a photo read from a social network
  never does.
- `sample_content` — the slots of one piece for one candidate. Every word that states a fact is
  the owner's: name, description and price, each one whole. A description too long for the
  candidate's own box is left out, and so is a product whose name no recipe holds; a price is
  drawn whole or the candidate is discarded.

**Which photos count** (ADR 52 F3 with its 2026-12-22 amendment). Only a photo somebody looked
at, in every round: the owner confirmed it, its cutout was approved, or the caller passes it as
reviewed. Being in the catalog is not enough: code does not recognise a text or a face over the
product (not measured). It measures at least `MIN_PHOTO_SIDE` on its short side; the automatic
round, which nobody asked for, wants `REVIEWED_PHOTO_SIDE`.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.proposals import CUTOUT_FRAMES, TAG_OF
from qualify_creative.brand_system.slots import read_recipe
from qualify_creative.brand_system.validator import BrandContext
from qualify_creative.layer_spec.text_rules import ContextSupport

from qualify_api.creative.image_pipeline.price_parts import price_value
from qualify_api.creative.image_pipeline.style_text_rules import OwnerData

MISSING_LOGO: Final = "logo"
MISSING_PHOTO: Final = "photo"

#: Under this a photo is a thumbnail: the product cannot be seen in a 1080 px piece.
MIN_PHOTO_SIDE: Final = 600
#: The automatic round's own minimum (ADR 52 F3, amendment of 2026-12-22).
REVIEWED_PHOTO_SIDE: Final = 1000
#: The story draws its photo whole, up to this many px: a narrower one may look blurred there.
_STORY_SIDE: Final = 900
_STORY_ROOM: Final = 907 / 749
#: The same without a price or a description under it.
_STORY_ROOM_ALONE: Final = 907 / 1075

LOGO_ASSET: Final = "logo"
ASSET: Final = "asset://"
_NAMES_MAX: Final = 200
_WORDS_MAX: Final = 60
_NAME_MAX: Final = 80
#: Longer than any recipe holds: a product's name cut here is never drawn.
_PRODUCT_NAME_MAX: Final = 240
_DESCRIPTION_MAX: Final = 240
_PLACE_MAX: Final = 48


class _Kept(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PhotoCut(_Kept):
    """The approved cutout of a photo: its own image, or the outline that masks the photo."""

    cutout_id: str
    object_key: str
    outline: list[list[tuple[float, float]]] | None = None
    photo_size: tuple[int, int] | None = None


class SamplePhoto(_Kept):
    """A product of the catalog with one of its photos."""

    product_id: str
    media_id: str
    object_key: str
    name: str
    description: str = ""
    #: the catalog's price as it is shown, whole; "" when it has none
    price: str = ""
    currency: str = ""
    width: int | None = None
    height: int | None = None
    cut: PhotoCut | None = None


class StyleInputs(_Kept):
    """Everything a round uses. Kept on its row: a retry never reads the business again."""

    business_name: str
    sector: str = ""
    country: str = ""
    city: str = ""
    place: str = ""
    logo_key: str
    logo_from_profile: bool = False
    #: the colours saved in «Tu marca»; empty: the ones of the logo
    palette: list[str] = []
    hero: SamplePhoto
    alt: SamplePhoto
    story: SamplePhoto
    #: every product of the catalog: no style may name one
    product_names: list[str] = []
    #: what the owner wrote about the business and its products
    owner_words: list[str] = []
    #: the styles the business was already shown (name, family, heading face, background)
    seen: list[dict[str, str]] = []
    #: the photos the owner confirmed for this round, the main one first; empty: chosen here
    confirmed: list[str] = []

    @property
    def photos(self) -> dict[str, SamplePhoto]:
        return {"product_hero": self.hero, "product_alt": self.alt, "product_story": self.story}

    def fingerprint(self) -> str:
        """The hash of what the model receives about the business (not of what it was shown)."""
        data = self.model_dump(mode="json", exclude={"seen"})
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()

    # -- what the checks need ----------------------------------------------------------

    def brand_context(self) -> BrandContext:
        places = [p for p in (self.city, self.place, self.country) if p]
        return BrandContext(
            business_name=self.business_name,
            product_names=self.product_names,
            places=places,
            has_second_price=False,
        )

    def owner_data(self) -> OwnerData:
        return OwnerData.of(
            self.owner_words,
            names=self.product_names,
            business=(self.business_name, self.sector),
            location=" ".join(p for p in (self.place, self.city) if p),
        )

    def support(self) -> ContextSupport:
        return ContextSupport.of(self.owner_words)


@dataclass(frozen=True)
class Material:
    """The business as it is saved now."""

    business_name: str
    sector: str = ""
    country: str = ""
    city: str = ""
    place: str = ""
    logo_key: str = ""
    logo_from_profile: bool = False
    palette: Sequence[str] = ()
    #: the photos of the active products, in the catalog's order
    photos: Sequence[SamplePhoto] = ()
    product_names: Sequence[str] = ()
    owner_words: Sequence[str] = ()
    seen: Sequence[Mapping[str, str]] = field(default=())


class MissingMaterial(ValueError):
    """The round cannot start: `missing` says what the business lacks."""

    def __init__(self, missing: Sequence[str]) -> None:
        self.missing = tuple(missing)
        super().__init__(", ".join(self.missing))


class PhotoNotUsable(ValueError):
    """A photo the owner confirmed cannot be used: it is not one of the active products of the
    business (`gone`), or it is too small."""

    def __init__(self, *, gone: bool) -> None:
        self.gone = gone
        super().__init__("gone" if gone else "too small")


def _big_enough(photo: SamplePhoto, side: int) -> bool:
    """A photo saved without its size (an old one) is measured by the worker, before paying."""
    if photo.width is None or photo.height is None:
        return side <= MIN_PHOTO_SIDE
    return min(photo.width, photo.height) >= side


def eligible_photos(
    material: Material, *, automatic: bool, reviewed: Collection[UUID] = ()
) -> list[SamplePhoto]:
    """The photos a round may use when the owner confirmed none for it."""
    side = REVIEWED_PHOTO_SIDE if automatic else MIN_PHOTO_SIDE
    seen = {str(media_id) for media_id in reviewed}
    return [
        p
        for p in material.photos
        if _big_enough(p, side) and (p.cut is not None or p.media_id in seen)
    ]


def missing_in(
    material: Material, *, automatic: bool, reviewed: Collection[UUID] = ()
) -> tuple[str, ...]:
    missing = [] if material.logo_key else [MISSING_LOGO]
    if not eligible_photos(material, automatic=automatic, reviewed=reviewed):
        missing.append(MISSING_PHOTO)
    return tuple(missing)


def still_usable(material: Material, media_ids: Iterable[str]) -> list[UUID]:
    """The ones of `media_ids` that are still photos of active products, and large enough."""
    usable = {p.media_id for p in material.photos if _big_enough(p, MIN_PHOTO_SIDE)}
    return [UUID(media_id) for media_id in media_ids if media_id in usable]


def confirmed_photos(material: Material, ids: Sequence[UUID]) -> list[SamplePhoto]:
    """The photos the owner confirmed, in the owner's order. Raises `PhotoNotUsable`."""
    by_id = {p.media_id: p for p in material.photos}
    found = [by_id.get(media_id) for media_id in dict.fromkeys(str(i) for i in ids)]
    photos = [p for p in found if p is not None]
    if len(photos) < len(found):
        raise PhotoNotUsable(gone=True)
    if not all(_big_enough(p, MIN_PHOTO_SIDE) for p in photos):
        raise PhotoNotUsable(gone=False)
    return photos


def is_alone(photo: SamplePhoto) -> bool:
    """A product with nothing to write under its photo."""
    return not (photo.price or photo.description)


def _for_story(photos: Iterable[SamplePhoto]) -> SamplePhoto | None:
    """The photo a story draws largest, whole: of the wide enough ones, the one whose shape is
    closest to the room it has."""

    def fills(photo: SamplePhoto) -> float:
        room = _STORY_ROOM_ALONE if is_alone(photo) else _STORY_ROOM
        shape = (photo.width or 1) / (photo.height or 1) / room
        return min(shape, 1 / shape)

    wide = [p for p in photos if p.width and p.height and p.width >= _STORY_SIDE]
    return max(wide, key=fills, default=None)


def choose_inputs(
    material: Material,
    *,
    automatic: bool,
    reviewed: Collection[UUID] = (),
    confirmed: Sequence[UUID] = (),
) -> StyleInputs:
    """The round's data. With `confirmed`, the first photo is the main one and no other photo
    of the business is used. Raises `MissingMaterial`, `PhotoNotUsable`."""
    if confirmed:
        photos = ranked = confirmed_photos(material, confirmed)
        missing: tuple[str, ...] = () if material.logo_key else (MISSING_LOGO,)
    else:
        photos = eligible_photos(material, automatic=automatic, reviewed=reviewed)
        # the catalog's order within each group: a photo already cut out, then one with a price
        ranked = sorted(photos, key=lambda p: (p.cut is None, not p.price))
        missing = missing_in(material, automatic=automatic, reviewed=reviewed)
    if missing:
        raise MissingMaterial(missing)
    hero = ranked[0]
    other = next((p for p in ranked if p.product_id != hero.product_id), None)
    alt = other or next((p for p in ranked if p.media_id != hero.media_id), hero)
    return StyleInputs(
        business_name=material.business_name,
        sector=material.sector,
        country=material.country,
        city=material.city,
        place=material.place,
        logo_key=material.logo_key,
        logo_from_profile=material.logo_from_profile,
        palette=list(material.palette),
        hero=hero,
        alt=alt,
        story=_for_story(photos) or hero,
        product_names=list(material.product_names),
        owner_words=list(material.owner_words),
        seen=[dict(s) for s in material.seen],
        confirmed=[p.media_id for p in photos] if confirmed else [],
    )


# --- what the model is told ---------------------------------------------------------------


def described(inputs: StyleInputs, *, palette: Sequence[str], logo_note: str) -> dict[str, Any]:
    """The business's data in the request. Image 1 is the logo; a photo used twice goes once."""
    images: dict[str, int] = {}
    pieces = []
    for piece, photo in inputs.photos.items():
        number = images.setdefault(photo.media_id, len(images) + 2)
        shown: dict[str, Any] = {
            "pieza": piece,
            "foto": f"imagen {number}",
            "titulo": photo.name,
            "descripcion": photo.description or "(sin descripción)",
        }
        if photo.width and photo.height:
            shown["tamano_px"] = f"{photo.width}x{photo.height}"
        shown["precio"] = "sí, lo pone el motor" if photo.price else "no tiene"
        pieces.append(shown)
    return {
        "nombre": inputs.business_name,
        "a_que_se_dedica": inputs.sector or "(no lo dijo)",
        "pais": inputs.country or "(no lo dijo)",
        "colores_de_la_marca": list(palette),
        "logo": f"imagen 1: {logo_note}",
        "piezas": pieces,
    }


def request_photos(inputs: StyleInputs) -> list[SamplePhoto]:
    """The photos of the request in the order `described` numbers them."""
    return list({p.media_id: p for p in inputs.photos.values()}.values())


def request_cuts(inputs: StyleInputs) -> list[PhotoCut]:
    """The cutouts a sample may draw as an image of its own (an outline masks its photo)."""
    cuts = [p.cut for p in inputs.photos.values() if p.cut is not None]
    return list({c.cutout_id: c for c in cuts if c.outline is None}.values())


# --- what a piece draws -------------------------------------------------------------------

_MARKUP = re.compile(r"[<>\[\]|]|\*\*|__")


def _clean(text: str) -> str:
    """A datum without the characters the template reads as markup."""
    return " ".join(_MARKUP.sub(" ", text).split())


def fit_title(name: str, line: int) -> str:
    """A product's name, always whole: a name cut short says something else («Leche para bebés
    prematuros solo»). In two lines of at most `line` characters when it fits so (`|` says where);
    otherwise the template splits it, measuring its letters."""
    words = _clean(name).split()
    cuts = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))]
    if cuts:
        first, second = min(cuts, key=lambda c: max(len(c[0]), len(c[1])))
        if max(len(first), len(second)) <= line:
            return f"{first}|{second}"
    return " ".join(words)


def fit_text(text: str, most: int) -> str:
    """A description, whole or not at all: a part of it may leave out the condition of an offer
    or of a promise."""
    clean = _clean(text)
    return clean if len(clean) <= most else ""


def _limits(document: Mapping[str, Any], piece: str) -> dict[str, int]:
    system = BrandVisualSystem.model_validate(dict(document))
    return {slot.path: slot.maximum for slot in read_recipe(system, piece).slots}


def _product_slot(photo: SamplePhoto, *, frame: str) -> dict[str, Any]:
    cut = photo.cut
    if cut is None or frame not in CUTOUT_FRAMES:
        return {"photo": f"{ASSET}{photo.media_id}", "cutout": False}
    if cut.outline is None:
        return {"photo": f"{ASSET}{cut.cutout_id}", "cutout": True}
    return {
        "photo": f"{ASSET}{photo.media_id}",
        "cutout": True,
        "outline": cut.outline,
        "photo_size": cut.photo_size,
    }


def _photo_of(inputs: StyleInputs, piece: str) -> SamplePhoto:
    """The story led by a photo tells of the same product as the other one."""
    return inputs.story if piece == "story" else inputs.photos[piece]


def stand_ins(inputs: StyleInputs, piece: str) -> list[SamplePhoto]:
    """The products of the round that may take the place of the piece's own, when no recipe holds
    its name. Only photos whose files the round already read."""
    own = _photo_of(inputs, piece)
    return [p for p in (inputs.hero, inputs.alt) if _clean(p.name) != _clean(own.name)]


def sample_content(
    inputs: StyleInputs,
    piece: str,
    *,
    doc: Mapping[str, Any],
    document: Mapping[str, Any],
    photo: SamplePhoto | None = None,
) -> dict[str, Any]:
    """The slots of one sample piece: `doc` is the proposal, `document` what it compiles to.
    `photo`: the product it draws; None: the one the round chose for the piece. Another product
    never takes the tag, which was written for the first one."""
    tone = doc["tone"]
    kicker = "" if photo else (tone.get("tags") or {}).get(TAG_OF[piece], "")
    photo = photo or _photo_of(inputs, piece)
    limits = _limits(document, piece)
    brand = {"name": inputs.business_name, "logo": f"{ASSET}{LOGO_ASSET}"}
    ticker = list(tone.get("ticker") or [])
    if piece == "story":
        story = {
            "photo": f"{ASSET}{photo.media_id}",
            "kicker": kicker,
            "title": fit_title(photo.name, limits.get("story.title", 0)),
            "place": _clean(inputs.place or inputs.city),
            "ticker": ticker,
        }
        return {"brand": brand, "story": story}
    frame = doc["components"]["product_frame"]["variant"]
    product = {
        **_product_slot(photo, frame=frame),
        "kicker": kicker,
        "title": fit_title(photo.name, limits.get("product.title", 0)),
        "description": fit_text(photo.description, limits.get("product.description", 0)),
    }
    if photo.price:
        product["price"] = price_value(photo.price, photo.currency)
    return {"brand": brand, "ticker": ticker, "product": product}


def untitled(content: Mapping[str, Any]) -> dict[str, Any]:
    """The same piece without its product's name."""
    return {
        slot: {**value, "title": ""} if slot in ("product", "story") else value
        for slot, value in content.items()
    }


def unplaced(content: Mapping[str, Any]) -> dict[str, Any]:
    """The same story without the business's place."""
    return {**content, "story": {**content["story"], "place": ""}}


def has_price(content: Mapping[str, Any]) -> bool:
    return bool((content.get("product") or {}).get("price"))


def longest_price(inputs: StyleInputs) -> str:
    """The longest price a sample may draw, as its recipe measures it; "" without prices."""
    prices = [price_value(p.price, p.currency)["amount"] for p in inputs.photos.values()]
    return max(prices, key=len)


# --- reading the business -----------------------------------------------------------------


class MaterialReader(Protocol):
    def __call__(self, tenant_id: UUID, brand_id: UUID) -> Material: ...


_COUNTRIES = {"CO": "Colombia", "VE": "Venezuela", "UY": "Uruguay"}


def read_material(tenant_id: UUID, brand_id: UUID) -> Material:
    """The business's data under its own RLS. Phones never leave it."""
    from qualify_shared.db.session import tenant_session  # noqa: PLC0415
    from sqlalchemy import select  # noqa: PLC0415

    from qualify_api.catalog.models import (  # noqa: PLC0415
        MEDIA_TYPE_IMAGE,
        BrandProduct,
        ProductMedia,
    )
    from qualify_api.catalog.read import price_label  # noqa: PLC0415
    from qualify_api.creative import models as orm  # noqa: PLC0415
    from qualify_api.creative.brand_context import strip_phones  # noqa: PLC0415
    from qualify_api.creative.brand_kit_store import _asset, main_logo_key  # noqa: PLC0415
    from qualify_api.creative.brand_style_models import BrandStyleVersion  # noqa: PLC0415
    from qualify_api.creative.layer_store import load_business_facts  # noqa: PLC0415
    from qualify_api.tenancy.models import Brand  # noqa: PLC0415

    def clean(value: Any, most: int) -> str:
        return " ".join(strip_phones(str(value or "")).split())[:most].strip()

    with tenant_session(tenant_id) as session:
        brand = session.scalar(select(Brand).where(Brand.id == brand_id))
        kit = session.scalar(select(orm.BrandKit).where(orm.BrandKit.brand_id == brand_id))
        details = session.scalar(
            select(orm.BrandKitDetails).where(orm.BrandKitDetails.brand_id == brand_id)
        )
        assets = [
            _asset(row)
            for row in session.scalars(
                select(orm.BrandKitAsset)
                .where(orm.BrandKitAsset.brand_id == brand_id)
                .order_by(orm.BrandKitAsset.position)
            )
        ]
        products = list(
            session.scalars(
                select(BrandProduct)
                .where(BrandProduct.brand_id == brand_id, BrandProduct.is_active.is_(True))
                .order_by(BrandProduct.position, BrandProduct.name)
                .limit(_NAMES_MAX)
            )
        )
        media = list(
            session.scalars(
                select(ProductMedia)
                .where(
                    ProductMedia.brand_id == brand_id, ProductMedia.media_type == MEDIA_TYPE_IMAGE
                )
                .order_by(ProductMedia.is_primary.desc(), ProductMedia.position, ProductMedia.id)
            )
        )
        cuts = _approved_cuts(session, brand_id)
        shown = list(
            session.scalars(
                select(BrandStyleVersion)
                .where(BrandStyleVersion.brand_id == brand_id)
                .order_by(BrandStyleVersion.created_at.desc())
                .limit(12)
            )
        )
        connect: dict[str, Any] = dict(details.connect or {}) if details else {}
        profile: dict[str, Any] = dict(details.profile or {}) if details else {}
        from_profile = bool((connect.get("progress") or {}).get("logo_from_profile"))
        logo = main_logo_key(assets) or (kit.logo_asset_key if kit else None) or ""
        if not logo and from_profile:
            logo = str(profile.get("pic_key") or "")
        by_product: dict[UUID, list[ProductMedia]] = {}
        for row in media:
            by_product.setdefault(row.product_id, []).append(row)
        photos = [
            SamplePhoto(
                product_id=str(product.id),
                media_id=str(row.id),
                object_key=row.object_key,
                name=clean(product.name, _PRODUCT_NAME_MAX),
                description=clean(product.description, _DESCRIPTION_MAX),
                price=price_label(product.price_amount, product.price_currency or ""),
                currency=(product.price_currency or "").upper(),
                width=row.width,
                height=row.height,
                cut=cuts.get(row.id),
            )
            for product in products
            for row in by_product.get(product.id, [])
        ]
        words = [kit.positioning if kit else "", *(p.description for p in products)]
        material = Material(
            business_name=clean(brand.name if brand else "", _NAME_MAX),
            sector=clean(connect.get("rubro_text") or connect.get("sector"), _NAME_MAX),
            country=_COUNTRIES.get(str(connect.get("country_code") or "").upper(), ""),
            city=clean(connect.get("city"), _PLACE_MAX),
            logo_key=logo,
            logo_from_profile=from_profile,
            palette=tuple(kit.palette_rgb or ()) if kit else (),
            photos=photos,
            product_names=[clean(p.name, _NAME_MAX) for p in products],
            owner_words=[text for text in (clean(w, _DESCRIPTION_MAX) for w in words) if text][
                :_WORDS_MAX
            ],
            seen=[_seen(v.doc) for v in shown],
        )
    place = clean(load_business_facts(tenant_id, brand_id).location, _DESCRIPTION_MAX)
    return replace(material, place=place if len(place) <= _PLACE_MAX else "")


def _seen(doc: Mapping[str, Any]) -> dict[str, str]:
    return {
        "nombre": str(doc.get("name", "")),
        "familia": str(doc.get("style_family", "")),
        "titular": str(doc["typography"]["display"]["family"]),
        "color_de_fondo": str(doc["colors"]["background"]),
    }


def _approved_cuts(session: Any, brand_id: UUID) -> dict[UUID, PhotoCut]:
    from sqlalchemy import text  # noqa: PLC0415

    rows = session.execute(
        text(
            "SELECT id, source_media_id, object_key, outline, photo_width, photo_height "
            "FROM product_media_cutouts WHERE brand_id = :brand AND status = 'approved' "
            "AND source_media_id IS NOT NULL"
        ),
        {"brand": brand_id},
    )
    return {
        row.source_media_id: PhotoCut(
            cutout_id=str(row.id),
            object_key=row.object_key,
            outline=row.outline,
            photo_size=(row.photo_width, row.photo_height)
            if row.outline is not None and row.photo_width
            else None,
        )
        for row in rows
    }
