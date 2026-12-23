"""Making a data template piece (m-25042561): read the saved data, draw it with Remotion,
store the file and write the piece, which waits in «Por aprobar» like any generated one.

No model call, nothing charged (ADR 52, F8: no `creation_charges`, no `consumption_ledger`).
Behind `QUALIFY_BRAND_STYLE`: with it off nothing is read, drawn or written.

**Idempotency.** `request_key` names the owner's click: with the same template and format it
returns the piece already made. The piece's `content_drafts.request_key` is derived from it,
and an advisory lock on it serializes two calls.

**Provenance.** The layer's `source` is `template` (0213); the file's `params.data_template`
keeps the template, the recipes' version, the hash of the data and the row it came from.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import product
from time import monotonic
from typing import Any
from uuid import UUID, uuid4, uuid5

import httpx
from qualify_creative.brand_system.render_gate import check_render
from qualify_creative.enums import (
    BriefIntent,
    BriefObjective,
    ContentFormat,
    ContentKind,
    ContentType,
    ImageRoute,
    Platform,
    PostCategory,
    ReuseType,
)
from qualify_creative.photo.normalize import to_meta_jpeg
from qualify_creative.render.brand_still import (
    ASSET_PREFIX,
    BrandStillRefused,
    BrandStillRequest,
    ComposedBrandStill,
    asset_ids,
    canonical_json,
    compose_brand_still,
)
from qualify_creative.render.client import RemotionRenderClient, RenderServiceError
from qualify_creative.schemas import BrandKit, CopyPayload
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.gate import ObjectGate, ObjectNotFound
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from qualify_api.business_info import BusinessInfoService, PostgresBusinessInfoRepository
from qualify_api.business_info.hours import piece_hours_text
from qualify_api.catalog.order import category_key
from qualify_api.catalog.read import price_label
from qualify_api.creative import data_templates as templates
from qualify_api.creative import fsm as draft_fsm
from qualify_api.creative import models as orm
from qualify_api.creative.brand_kit_store import BrandKitStore
from qualify_api.creative.brand_names import DbBrandNames
from qualify_api.creative.brand_service import BrandKitService
from qualify_api.creative.brand_style import StyleVersion, active_style
from qualify_api.creative.brand_style_switch import brand_style_enabled
from qualify_api.creative.data_templates import ContactChoice, Template, Unavailable
from qualify_api.creative.food import is_food_business
from qualify_api.creative.image_pipeline.style_context import DbStyleContext
from qualify_api.creative.image_pipeline.style_layer import _plain, drawable_document
from qualify_api.creative.layer_store import add_template_layer, load_menu, load_public_contacts
from qualify_api.creative.media import LayerWrite
from qualify_api.tenancy.locale import read_business_locale
from qualify_api.whatsapp.payments import active_payment_methods

logger = logging.getLogger(__name__)

#: Fixed namespace of the pieces' request keys (never change it).
_NAMESPACE = UUID("5c0e8d0a-3f4b-4c39-9b0e-6a2f1d7c4e11")
_LOCK_NAMESPACE = "data_template:"
JPEG = "image/jpeg"

_SHAPES = {
    "4:5": (PostCategory.GALERIA, ContentFormat.FEED_4_5),
    "9:16": (PostCategory.STORY, ContentFormat.STORY_9_16),
}


@dataclass(frozen=True)
class TemplatePiece:
    draft_id: UUID
    created: bool  # False: this click already had its piece (nothing drawn nor written)
    #: the other publications of the same click: a long menu makes one story per page
    more: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class _Data:
    """What one template prints, as saved."""

    template: Template
    blocks: list[dict[str, str]]  # `info_blocks`: what the old-data notice compares
    hashed: Mapping[str, str]
    #: the rows it was read from (`params.data_template.sources`)
    sources: Mapping[str, Any]
    address: str = ""
    choice: Mapping[str, Any] | None = None
    rows: tuple[templates.Row, ...] = ()
    #: «1 de 3», on a page of a menu that has several
    marker: str = ""
    title: str = ""  # "": the template's own
    size: int = 0  # the menu's lines, the same on every page
    #: a product on it has a description, which the image leaves out
    described: bool = False


@dataclass(frozen=True)
class _Menu:
    """The dishes of a menu before they are dealt into pages, and their products."""

    dishes: tuple[templates.Dish, ...]
    ids: tuple[str, ...]
    title: str
    described: tuple[bool, ...]
    choice: Mapping[str, Any] | None = None  # the categories the owner picked


@dataclass(frozen=True)
class _Slide:
    object_key: str
    params: Mapping[str, Any]
    layer: LayerWrite


@dataclass(frozen=True)
class _Drawn:
    jpeg: bytes
    layer: LayerWrite
    #: what `image_assets.params` says of the drawing
    drawing: Mapping[str, Any]


class _Refused(Exception):
    def __init__(self, code: str, name: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.name = name  # what its text quotes; never logged


def piece_request_key(
    brand_id: UUID, template: Template, fmt: str, request_key: UUID, choice: str = ""
) -> UUID:
    return uuid5(_NAMESPACE, f"{brand_id}|{template.value}|{fmt}|{request_key}{choice}")


def make_template(
    *,
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    template: Template,
    fmt: str,
    request_key: UUID,
    gate: ObjectGate,
    render: RemotionRenderClient,
    categories: Sequence[str] = (),
    contact: ContactChoice | None = None,
) -> TemplatePiece | Unavailable:
    """One publication of `template` in `fmt` («4:5» or «9:16»), or why not. It raises for
    what is not the owner's to fix (a brand that is not the tenant's, the store down).

    `categories` keeps only those of the menu. A menu that takes several pages is one
    carousel in «4:5» and one story per page in «9:16»."""
    if fmt not in templates.FORMATS:
        raise ValueError(f"a template is made in {templates.FORMATS}, not {fmt!r}")
    if not brand_style_enabled(tenant_id):
        return Unavailable("off")
    choice = contact or ContactChoice()
    chosen = f"|{choice.as_params()}" if template is Template.CONTACT else ""
    wanted = sorted({category_key(name) for name in categories})
    if template is Template.MENU and wanted:
        chosen = f"|{json.dumps(wanted)}"
    key = piece_request_key(brand_id, template, fmt, request_key, chosen)
    with tenant_session(tenant_id) as session:
        existing = _made(session, key)
    if existing is not None:
        return existing

    style = active_style(tenant_id=tenant_id, brand_id=brand_id)
    if style is None:  # offered only with the brand's style: nothing is drawn nor stored
        return Unavailable("no_style")
    data = (
        _menu(tenant_id, brand_id, categories)
        if template is Template.MENU
        else _data(tenant_id, brand_id, template, choice)
    )
    if isinstance(data, Unavailable):
        return data
    # from the click alone: a repeated or crashed call draws into the same place
    draft_id = _draft_id(key)
    kit = BrandKitService().get_kit(tenant_id=tenant_id, brand_id=brand_id)
    drawings = [0]
    limit = (
        templates.menu_drawing_limit(len(data.dishes))
        if isinstance(data, _Menu)
        else templates.MAX_DRAWINGS
    )
    header: list[templates.Fit] = []  # the name and title a menu's first page settled
    deadline = monotonic() + templates.MENU_DEADLINE_SECONDS if isinstance(data, _Menu) else None

    def drawn_as(page: _Data) -> _Drawn:
        return _draw_styled(
            tenant_id,
            brand_id,
            draft_id,
            page,
            fmt,
            style,
            kit,
            gate,
            render,
            drawings,
            limit,
            header,
            deadline,
        )

    try:
        if isinstance(data, _Menu):
            pages = _menu_drawn(data, drawn_as, drawings, limit)
            if isinstance(pages, Unavailable):
                return pages
        else:
            pages = [(data, drawn_as(data))]
    except _Refused as refusal:
        return Unavailable(_owners_code(template, refusal.code, data), name=refusal.name)

    # each file in the folder of the publication that holds it: retention deletes by folder
    slides = [
        _stored_slide(
            tenant_id,
            draft_id if fmt == "4:5" else _draft_id(_page_key(key, n)),
            page,
            drawn,
            gate,
        )
        for n, (page, drawn) in enumerate(pages)
    ]
    # a carousel holds every page; a story is one page
    pieces = [slides] if fmt == "4:5" else [[slide] for slide in slides]
    return _write_pieces(
        tenant_id=tenant_id,
        brand_id=brand_id,
        user_id=user_id,
        template=template,
        fmt=fmt,
        request_key=key,
        pieces=pieces,
    )


def _owners_code(template: Template, code: str, data: _Data | _Menu) -> str:
    """The render's reason in the words of this template."""
    if template is Template.HOURS:
        return {"too_long": "hours_too_long", "missing_characters": "not_drawn"}.get(code, code)
    if template is Template.CONTACT and isinstance(data, _Data):
        web = any(block["kind"] == "website" for block in data.blocks)
        return {
            "too_long": "contact_too_long" if web else "not_drawn",
            "missing_characters": "not_drawn",  # a datum's own is named where drawn
        }.get(code, code)
    if template is Template.PAYMENTS:
        return {
            "too_long": "payments_too_long",
            "missing_characters": "payments_symbol",
        }.get(code, code)
    return code  # those words are the address's


def _stored_slide(
    tenant_id: UUID, draft_id: UUID, data: _Data, drawn: _Drawn, gate: ObjectGate
) -> _Slide:
    template = data.template
    # the render's job id is a digest of everything drawn: one drawing, one key
    digest = hashlib.sha256(str(drawn.drawing["job_id"]).encode()).hexdigest()[:16]
    object_key = f"t/{tenant_id}/generated/{draft_id}/template/{digest}/{template.value}.jpg"
    stored = _store_once(gate, tenant_id, object_key, drawn.jpeg)
    params = {
        **drawn.drawing,
        "source": templates.SOURCE,
        "pipeline_version": templates.PIPELINE_VERSION,
        "sha256": hashlib.sha256(stored).hexdigest(),
        "data_template": {
            "template": template.value,
            "recipes_version": templates.RECIPES_VERSION,
            "data_sha256": templates.data_sha256(template, data.hashed),
            "sources": dict(data.sources),
            # what the owner chose, so that a remake prints the same
            **({"choice": data.choice} if data.choice else {}),
            **({"title": data.title} if data.title else {}),
            **({"descriptions_left_out": True} if data.described else {}),
        },
    }
    return _Slide(object_key, params, drawn.layer)


def _menu(tenant_id: UUID, brand_id: UUID, categories: Sequence[str]) -> _Menu | Unavailable:
    """The products the brand offers, as saved: name and price, never a description."""
    wanted = {category_key(name) for name in categories}
    products = [
        row
        for row in load_menu(tenant_id, brand_id)
        if not wanted or category_key(row[4]) in wanted
    ]
    products = [row for row in products if _plain(row[1])]
    if not products:
        return Unavailable("no_products")
    home = _home_currency(tenant_id)
    other = [row[1] for row in products if row[2] is not None and row[3] not in ("", home)]
    if other:
        more = f" y {len(other) - 3} más" if len(other) > 3 else ""
        return Unavailable("menu_currency", name=", ".join(other[:3]) + more)
    dishes = tuple(
        templates.Dish(section, _plain(name), price_label(price, currency or home))
        for _, name, price, currency, section, _ in products
    )
    title = templates.TITLES[Template.MENU]
    if not _sells_food(tenant_id, brand_id):
        title = templates.PRODUCTS_TITLE
    ids = tuple(row[0] for row in products)
    described = tuple(row[5] for row in products)
    choice = {"categories": sorted(wanted)} if wanted else None
    return _Menu(dishes, ids, title, described, choice)


def _sells_food(tenant_id: UUID, brand_id: UUID) -> bool:
    """By «Tu marca», as the app decides it elsewhere; in doubt, no."""
    try:
        connect = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=brand_id).connect
    except Exception as exc:  # noqa: BLE001 - only the title depends on it
        logger.warning("brand's sector not read: %s", type(exc).__name__)
        return False
    connect = connect if isinstance(connect, dict) else {}
    return is_food_business(
        str(connect.get("sector") or "").strip(), str(connect.get("rubro_text") or "").strip()
    )


def _menu_drawn(
    menu: _Menu, draw: Callable[[_Data], _Drawn], drawings: list[int], limit: int
) -> list[tuple[_Data, _Drawn]] | Unavailable:
    """Every page drawn, with fewer lines each until they all fit; none is left out. Then
    with larger letters, if every page takes them."""
    least = templates.MENU_SIZES[0]
    # a line a dish, or two for a long name, at each capacity; the fewest pages first
    paginations: dict[tuple[tuple[templates.Row, ...], ...], None] = {}
    for capacity, long_names in product(templates.MENU_CAPACITIES, (False, True)):
        pages = templates.menu_pages(menu.dishes, capacity, long_names=long_names)
        evened = templates.evened_pages(menu.dishes, pages, capacity, long_names=long_names)
        if evened:  # tried before the lopsided one, which has as many pages
            paginations[evened] = None
        paginations[pages] = None
    for pages in sorted(paginations, key=len):
        if len(pages) > templates.MAX_PAGES:
            return Unavailable("menu_too_long")
        data = _menu_data(menu, pages, least)
        try:
            done = [(page, draw(page)) for page in data]
        except _Refused as refusal:
            if refusal.code != "too_long":
                raise
            continue
        for size in templates.MENU_SIZES[1:]:
            if drawings[0] + len(pages) > limit:
                break
            try:
                done = [(page, draw(page)) for page in _menu_data(menu, pages, size)]
            except _Refused:  # the drawing in hand is good: it is the piece
                break
        return done
    return Unavailable("menu_name", name=max((dish.name for dish in menu.dishes), key=len))


def _menu_data(menu: _Menu, pages: Sequence[Sequence[templates.Row]], size: int) -> list[_Data]:
    """What each page prints."""
    data: list[_Data] = []
    start = 0
    for n, rows in enumerate(pages):
        end = start + sum(len(row.lines) for row in rows)
        blocks = templates.menu_blocks(menu.dishes[start:end])
        data.append(
            _Data(
                Template.MENU,
                blocks,
                {f"{i}": block["value"] for i, block in enumerate(blocks)},
                {"brand_products": list(menu.ids[start:end])},
                rows=tuple(rows),
                marker=f"{n + 1} de {len(pages)}" if len(pages) > 1 else "",
                title=menu.title,
                size=size,
                described=any(menu.described[start:end]),
                choice=menu.choice,
            )
        )
        start = end
    return data


def _data(
    tenant_id: UUID, brand_id: UUID, template: Template, choice: ContactChoice
) -> _Data | Unavailable:
    """Only what the business saved: no number's address, nothing guessed."""
    if template is Template.PAYMENTS:
        return _payments(tenant_id, brand_id)
    info = BusinessInfoService(PostgresBusinessInfoRepository()).get(
        tenant_id=tenant_id, brand_id=brand_id
    )
    sources = {"brand_business_info": str(brand_id)}
    if template is Template.CONTACT:
        return _contact(tenant_id, brand_id, info.website or "", choice)
    if template is Template.LOCATION:
        if not templates.readable(_plain(info.address or "")):
            return Unavailable("no_address")
        return _Data(
            template,
            templates.info_blocks(info.address),
            {"address": info.address},
            sources,
            address=info.address,
        )
    if not info.shifts:
        return Unavailable("no_hours")
    locale = read_business_locale(tenant_id)
    uy = locale is not None and locale.country == "UY"  # the clock the app shows them on
    text_ = piece_hours_text(info.shifts, twenty_four_hour=uy) or ""
    rows = templates.hours_rows(info.shifts, twenty_four_hour=uy)
    hashed = {"hours": text_, "rows": repr(rows)}
    return _Data(template, templates.hours_blocks(text_), hashed, sources, rows=rows)


def _home_currency(tenant_id: UUID) -> str:
    locale = read_business_locale(tenant_id)
    return locale.currency if locale else ""


def _contact(
    tenant_id: UUID, brand_id: UUID, website: str, choice: ContactChoice
) -> _Data | Unavailable:
    """Only what the owner chose, and only if it is still theirs to show."""
    saved = load_public_contacts(tenant_id, brand_id)
    if not (saved.phones or saved.accounts or website):
        return Unavailable("no_contact")
    if not choice:
        return Unavailable("contact_choose")
    phones, accounts = dict(saved.phones), dict(saved.accounts)
    phone = phones.get(str(choice.whatsapp), "") if choice.whatsapp else ""
    user = accounts.get(str(choice.instagram), "") if choice.instagram else ""
    if (
        (choice.whatsapp and not phone)
        or (choice.instagram and not user)
        or (choice.website and not website)
    ):
        return Unavailable("contact_gone")
    web = website if choice.website else ""
    rows = templates.contact_rows(phone, user, web)
    if not all(templates.printable_value(line) for row in rows for line in row.lines):
        kind = "website" if not templates.printable_value(web) else "instagram"
        return Unavailable(f"contact_symbol_{kind}")
    blocks = templates.contact_blocks(phone, user, web)
    sources = {"brand_business_info": str(brand_id)} if web else {}
    if phone:
        sources["whatsapp_phone_numbers"] = str(choice.whatsapp)
    if user:
        sources["social_connections"] = str(choice.instagram)
    return _Data(
        Template.CONTACT,
        blocks,
        {block["label"]: block["value"] for block in blocks},
        sources,
        choice=choice.as_params(),
        rows=rows,
    )


def _payments(tenant_id: UUID, brand_id: UUID) -> _Data | Unavailable:
    """Every method the business offers to its customers (`active`), none left out. A name
    that may hold an account or a key refuses the piece; it is never logged."""
    methods = active_payment_methods(tenant_id, brand_id)
    if not methods:
        return Unavailable("no_payments")
    printed = [replace(method, name=_plain(method.name)) for method in methods]
    for method, shown in zip(methods, printed, strict=True):
        if not templates.printable_name(shown.name):
            return Unavailable("payment_name", name=method.name)
    rows = templates.payment_rows(printed, _home_currency(tenant_id))
    value = templates.payments_value(rows) or ""
    return _Data(
        Template.PAYMENTS,
        templates.payment_blocks(value),
        {"payments": value},
        {"brand_payment_methods": [str(method.id) for method in methods]},
        rows=rows,
    )


def _read(gate: ObjectGate, tenant_id: UUID, key: str) -> bytes:
    with gate.open_object(tenant_id, key) as stream:
        return stream.read()


def _store_once(gate: ObjectGate, tenant_id: UUID, key: str, data: bytes) -> bytes:
    """What is stored at `key`: `data` written now, or what an earlier or simultaneous call
    wrote there. Nothing is overwritten nor deleted (the bucket is locked)."""
    try:
        return _read(gate, tenant_id, key)
    except ObjectNotFound:
        pass
    try:
        gate.put_media(tenant_id, key, io.BytesIO(data), JPEG)
    except Exception as exc:
        try:
            return _read(gate, tenant_id, key)
        except ObjectNotFound:
            raise exc from None
    return data


def _logo(gate: ObjectGate, tenant_id: UUID, kit: BrandKit | None) -> tuple[str, bytes] | None:
    """The brand's logo, or nothing: a logo that cannot be read is not a reason to fail."""
    key = kit.logo_asset_key if kit else None
    if not key:
        return None
    try:
        return key, _read(gate, tenant_id, key)
    except Exception as exc:  # noqa: BLE001 - the store's errors are its own
        logger.warning("brand logo unreadable: %s", type(exc).__name__)
        return None


def _content_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[8:12] == b"WEBP":
        return "image/webp"
    if data.lstrip().startswith(b"<"):
        return "image/svg+xml"
    return JPEG


def _attempt[T](call: Callable[[], T]) -> T:
    try:
        return call()
    except BrandStillRefused as exc:
        logger.warning("template refused by the render: %s", exc)
        raise _Refused("not_drawn") from exc
    except (RenderServiceError, httpx.HTTPError) as exc:  # the service, or reaching it
        logger.warning("template not drawn: %s", type(exc).__name__)
        raise _Refused("not_drawn") from exc


def _draw_styled(
    tenant_id: UUID,
    brand_id: UUID,
    draft_id: UUID,
    data: _Data,
    fmt: str,
    style: StyleVersion,
    kit: BrandKit | None,
    gate: ObjectGate,
    render: RemotionRenderClient,
    drawings: list[int],
    limit: int,
    header: list[templates.Fit],
    deadline: float | None,
) -> _Drawn:
    template = data.template
    brand_look = drawable_document(style)
    address = _plain(data.address)
    if template is Template.CONTACT:  # a web address keeps its case
        brand_look = {
            **brand_look,
            "typography": {
                **brand_look["typography"],
                "body": {**brand_look["typography"]["body"], "uppercase": False},
            },
        }
    document = templates.styled_document(brand_look, template, fmt, rows=data.rows)
    files: dict[str, tuple[str, str, bytes]] = {}  # asset id -> (role, store key, bytes)
    for asset, key in DbStyleContext().files(tenant_id, brand_id, asset_ids(document)).items():
        files[asset] = ("style", key, _read(gate, tenant_id, key))
    logo = _logo(gate, tenant_id, kit)
    logo_ref = None
    if logo is not None:
        digest = hashlib.sha256(logo[1]).hexdigest()
        files[digest] = ("logo", *logo)
        logo_ref = ASSET_PREFIX + digest

    def read_asset(asset_id: str) -> tuple[bytes, str]:
        data = files[asset_id][2]
        return data, _content_type(data)

    def draw(document: Mapping[str, Any], content: Mapping[str, Any]) -> ComposedBrandStill:
        if drawings[0] >= limit:  # for the whole piece, every page
            # a menu would spend them the same way again: only fewer products changes that
            raise _Refused("menu_too_long" if template is Template.MENU else "too_long")
        client, wait = render, {}
        if deadline is not None:
            left = deadline - monotonic()
            if left <= 0:  # the render is busy or slow: another try may well do it
                raise _Refused("not_drawn")
            client, wait = render.bounded(left), {"timeout_seconds": left}
        drawings[0] += 1
        request = BrandStillRequest(
            tenant_id=str(tenant_id),
            draft_id=str(draft_id),
            style_version_id=str(style.version_id),
            recipe=templates.recipe_name(template),
            document=dict(document),
            content=dict(content),
        )
        return _attempt(
            lambda: compose_brand_still(
                client, request, read_asset=read_asset, renew_failed=True, **wait
            )
        )

    def attempt(
        fit: templates.Fit, tied: bool = True
    ) -> tuple[tuple[ComposedBrandStill, dict[str, Any], dict[str, Any]], str | None, bool]:
        look = templates.styled_document(brand_look, template, fmt, fit, data.rows)
        if data.rows:
            place = " · ".join(x for x in (fit.name, data.marker) if x)
            content = templates.rows_content(
                template, data.rows, logo_ref, place, tied=tied, title=data.title
            )
        else:
            content = templates.location_content(
                address, logo_ref, fit.name, glued=fit.glued, tied=fit.tied
            )
        still = draw(look, content)
        evened = templates.even_columns(look, still.piece_report, fmt)
        if evened:
            look, still = evened, draw(evened, content)
        if data.address and templates.NO_BREAK_DASH in still.report.get("missing_characters", ()):
            # a face without that dash: the plain one, rather than no publication
            printed = content[template.value]
            printed["address"] = printed["address"].replace(templates.NO_BREAK_DASH, "-")
            still = draw(look, content)
        if missing := still.report.get("missing_characters"):
            if template is Template.CONTACT:  # which datum holds the sign
                sign = next(
                    (block for block in data.blocks if any(c in block["value"] for c in missing)),
                    None,
                )
                if sign and sign["label"] != "WhatsApp":
                    kind = "website" if sign["kind"] == "website" else "instagram"
                    raise _Refused(f"contact_symbol_{kind}")
            if template is Template.MENU:
                section = next(
                    (row.label for row in data.rows if any(c in row.label for c in missing)),
                    None,
                )
                if section:
                    raise _Refused("menu_category_symbol", section)
                held = next(
                    (
                        block["label"]
                        for block in data.blocks
                        if any(c in block["value"] for c in missing)
                    ),
                    None,
                )
                if held:
                    raise _Refused("menu_symbol", held)
            # the name's signs cost only the name
            return (still, content, look), "missing_characters", bool(fit.name)
        recipe = look["recipes"][templates.recipe_name(template)]
        problem = templates.layout_problem(still.piece_report, fmt, recipe)
        return (still, content, look), problem, templates.name_wraps(still.piece_report)

    name = _plain(DbBrandNames()(tenant_id=tenant_id, brand_id=brand_id))
    # a name that does not fit whole is left out, never cut
    if template is Template.MENU:  # one size, never grown: its pages read alike
        # name and title are on every page: what one settled, the next starts from
        known = header[0] if header else templates.Fit(name=name)
        fit, (still, content, look), problem = templates.fit_drawing(
            known.name,
            attempt,
            start=templates.Fit(
                grow_to=1, glued=False, size=data.size, title_size=known.title_size
            ),
            sizes=(1,),
        )
        if not problem:
            header[:] = [fit]
    elif template is Template.CONTACT:  # its stacks grow each to its own ceiling
        fit, (still, content, look), problem = templates.fit_drawing(
            name,
            attempt,
            start=templates.Fit(grow_to=templates.CONTACT_SIZES[0], glued=False),
            sizes=templates.CONTACT_SIZES,
            smaller_on=("too_wide", "too_long"),
        )
    elif data.rows:
        fit, (still, content, look), problem = templates.fit_rows(name, attempt, data.rows)
    else:
        fit, (still, content, look), problem = templates.fit_drawing(
            name, attempt, lambda fit: templates.ties(address, fit)
        )
    if problem:
        logger.warning("template drawing refused: %s", problem)
        raise _Refused(problem)
    if data.rows and not data.marker:  # pages stay where the others are
        # one more drawing each, kept only if nothing is wrong with it nor got smaller
        for adjust in (
            lambda: (
                templates.even_gaps(look, still.piece_report, fmt)
                if template is Template.CONTACT
                else None
            ),
            lambda: templates.centred(look, still.piece_report, fmt),
            lambda: templates.spread(look) if template is Template.PAYMENTS else None,
        ):
            changed = adjust()
            if not changed:
                continue
            recipe = changed["recipes"][templates.recipe_name(template)]
            try:
                again = draw(changed, content)
            except _Refused:  # the drawing in hand is good: it is the piece
                continue
            if not templates.layout_problem(
                again.piece_report, fmt, recipe
            ) and templates.keeps_sizes(still.piece_report, again.piece_report):
                look, still = changed, again
    reasons = check_render(
        [still.piece_report],
        {templates.recipe_name(template): False},
        library_version=style.library_version,
    )
    if reasons:
        logger.warning("template drawing refused: %s", "; ".join(reasons)[:500])
        raise _Refused("not_drawn")
    spec = {
        "layout_id": template.value,
        "format": fmt,
        "content": content,
        "title_size": fit.title_size,
        "files": {asset: {"key": key, "role": role} for asset, (role, key, _) in files.items()},
        "info_blocks": data.blocks,
    }
    layer = LayerWrite(
        spec=spec,
        spec_sha256=hashlib.sha256(canonical_json(spec).encode()).hexdigest(),
        layout_id=template.value,
        layout_version=templates.RECIPES_VERSION,
        model_id="",  # no model: `add_template_layer` stores none
        prompt_version="",
        style_version_id=style.version_id,
        recipe_variant_id=template.value,
        recipe_library_version=style.library_version,
    )
    return _Drawn(
        to_meta_jpeg(still.png),
        layer,
        {"provider": "remotion", "template": "brand_still", "job_id": still.job_id},
    )


def _write_pieces(
    *,
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    template: Template,
    fmt: str,
    request_key: UUID,
    pieces: Sequence[Sequence[_Slide]],
) -> TemplatePiece:
    """Every publication of one click, in one transaction."""
    with tenant_session(tenant_id) as session:
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{_LOCK_NAMESPACE}{request_key}"},
        )
        existing = _made(session, request_key)
        if existing is not None:
            return existing
        keys = [_page_key(request_key, n) for n in range(len(pieces))]
        ids = [_draft_id(key) for key in keys]
        for draft_id, key, slides in zip(ids, keys, pieces, strict=True):
            _write_piece(
                session=session,
                tenant_id=tenant_id,
                brand_id=brand_id,
                user_id=user_id,
                draft_id=draft_id,
                template=template,
                fmt=fmt,
                request_key=key,
                slides=slides,
            )
    return TemplatePiece(ids[0], created=True, more=tuple(ids[1:]))


def _page_key(request_key: UUID, n: int) -> UUID:
    return uuid5(_NAMESPACE, f"{request_key}|{n}") if n else request_key


def _draft_id(request_key: UUID) -> UUID:
    return uuid5(_NAMESPACE, f"draft|{request_key}")


def _made(session: Session, request_key: UUID) -> TemplatePiece | None:
    """What this click already made."""
    keys = [_page_key(request_key, n) for n in range(templates.MAX_PAGES)]
    found = dict(
        session.execute(
            select(orm.ContentDraft.request_key, orm.ContentDraft.id).where(
                orm.ContentDraft.request_key.in_(keys)
            )
        ).all()
    )
    if request_key not in found:
        return None
    more = tuple(found[key] for key in keys[1:] if key in found)
    return TemplatePiece(found[request_key], created=False, more=more)


def _write_piece(
    *,
    session: Session,
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    draft_id: UUID,
    template: Template,
    fmt: str,
    request_key: UUID,
    slides: Sequence[_Slide],
) -> None:
    """The brief, the draft (waiting for approval), its version, an empty caption, and the
    files with their layers."""
    category, content_format = _SHAPES[fmt]
    title = slides[0].params["data_template"].get("title") or templates.TITLES[template]
    object_key = slides[0].object_key
    content_type = ContentType.MENU if template is Template.MENU else ContentType.HOURS_LOCATION
    brief = orm.ContentBrief(
        tenant_id=tenant_id,
        brand_id=brand_id,
        objective=BriefObjective.AWARENESS.value,
        topic=title,
        product_ref=None,
        platform=Platform.INSTAGRAM.value,
        format=content_format.value,
        intent=BriefIntent.ORGANIC.value,
        content_type=content_type.value,
        image_route=ImageRoute.FROM_UPLOAD.value,
        source_media_key=object_key,
        video_plan=None,
        variants_requested=1,
        constraints={},
        kind=ContentKind.STATIC_FLYER.value,
        media={},
        created_by=user_id,
    )
    session.add(brief)
    session.flush()
    draft = orm.ContentDraft(
        id=draft_id,
        tenant_id=tenant_id,
        brand_id=brand_id,
        brief_id=brief.id,
        status=draft_fsm.GENERATED,
        voice_profile_version=None,
        pipeline_version=templates.PIPELINE_VERSION,
        requires_ai_disclosure=False,
        request_key=request_key,
        title=title,
        category=category.value,
        reuse_type=ReuseType.RECURRENTE.value,
        preview_key=object_key,
        revision=1,
    )
    session.add(draft)
    session.flush()
    version = orm.PieceVersion(
        id=uuid4(),
        tenant_id=tenant_id,
        brand_id=brand_id,
        draft_id=draft.id,
        revision=1,
        status="active",
        model_id=templates.PIPELINE_VERSION,
        pipeline_version=templates.PIPELINE_VERSION,
        requires_ai_disclosure=False,
        brief_id=brief.id,
    )
    session.add(version)
    session.flush()
    variant = orm.CopyVariant(
        tenant_id=tenant_id,
        draft_id=draft.id,
        version_id=version.id,
        ordinal=0,
        copy=CopyPayload(hook="", caption="").model_dump(mode="json"),
        model_id=templates.PIPELINE_VERSION,
    )
    session.add(variant)
    for position, slide in enumerate(slides):
        session.add(
            orm.ImageAsset(
                tenant_id=tenant_id,
                draft_id=draft.id,
                version_id=version.id,
                media_url=slide.object_key,
                object_key=slide.object_key,
                content_type=JPEG,
                media_type="image",
                position=position,
                model_id="remotion_selfhost",
                provider="remotion",
                params=dict(slide.params),
            )
        )
    session.flush()
    draft.selected_variant_id = variant.id
    draft.active_version_id = version.id
    session.flush()
    for position, slide in enumerate(slides):
        add_template_layer(
            session,
            tenant_id=tenant_id,
            brand_id=brand_id,
            draft_id=draft.id,
            version_id=version.id,
            position=position,
            layer=slide.layer,
        )
