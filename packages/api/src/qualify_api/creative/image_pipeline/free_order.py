"""What a free design is made from: the request, the business's facts, its colours and its files.

Read ONCE, before anything is paid, and kept as the decision step of the queue: every later pass
designs with the same data, whatever the owner changes meanwhile (`business_info.stale` tells them).
Files are kept by key and hash; bytes that changed end the design instead of mixing two photos.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_creative.enums import AdImageMode
from qualify_creative.render.brand_still import asset_ids
from qualify_creative.render.free_still import SAFE_ZONE, SIZE_FOR_FORMAT, bundled_families
from qualify_creative.scene_plan import product_photos
from qualify_creative.schemas import BrandKit, ContentBrief, CopyPayload

from qualify_api.creative.image_pipeline import layer_run
from qualify_api.creative.image_pipeline.free_checks import free_problems
from qualify_api.creative.image_pipeline.free_page import build_page
from qualify_api.creative.image_pipeline.free_prompt import Order, Photo
from qualify_api.creative.image_pipeline.layer import BusinessFacts
from qualify_api.creative.image_pipeline.style_check import PRICE, clean_name
from qualify_api.creative.image_pipeline.style_layer import drawable_document
from qualify_api.creative.topic_source import topic_words

if TYPE_CHECKING:
    from qualify_api.creative.media import MediaProducer

logger = logging.getLogger(__name__)

PRICE_KEY = "precio"
LOGO, PHOTO, EXAMPLE = "logo", "photo", "example"
#: when neither the style nor the kit has a family that the render service can draw
DEFAULT_FAMILY = "Archivo"

#: the saved data of the business: key in the design -> its field in `BusinessFacts`
INFO_KEYS = {
    "horario": "hours",
    "direccion": "location",
    "pago": "payment",
    "contacto": "contact",
    "web": "website",
}
_SENTENCE = re.compile(r"[^.!?\n]+(?:\.\d[^.!?\n]*)*[.!?]?")
_FIGURE = re.compile(r"[$€]?\s?\d+(?:[.,:/]\d+)*\s?%?")


class CannotOrder(Exception):
    """Something the piece needs is not there. `code` is one of the fallback's."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class Materials:
    """The frozen decision with its files read again."""

    order: Order
    #: what may prove a claim (`style_check`)
    data: Mapping[str, Any]
    #: name in the design -> its bytes: the photos and the logo
    files: Mapping[str, bytes]


def _one_line(value: Any) -> str:
    """A value the design may print: on one line, or "" when it could not be told from a key."""
    text = " ".join(str(value or "").split())
    return "" if re.search(r"[{}<>\x00-\x1f\x7f]", text) else text


def _typed_facts(typed: Sequence[str]) -> dict[str, str]:
    """The figures the owner typed for this piece: the model may only use them by key."""
    sentences = [
        said for text in typed for part in _SENTENCE.findall(text) if (said := _one_line(part))
    ]
    with_figures = [s for s in dict.fromkeys(sentences) if any(c.isdigit() for c in s)]
    figures = dict.fromkeys(f.strip() for s in with_figures for f in _FIGURE.findall(s))
    return {
        **{f"frase_{i}": said for i, said in enumerate(with_figures, 1)},
        **{f"cifra_{i}": figure for i, figure in enumerate(figures, 1)},
    }


def _evidence(
    brand_name: str,
    names: Sequence[str],
    typed: Sequence[str],
    facts: BusinessFacts,
    saved: Any,
    price: str,
) -> dict[str, Any]:
    """The same proof the brand's style accepts (`style_layer`)."""
    evidence = {
        "negocio": brand_name,
        "rubro": saved.sector,
        "productos": list(names),
        "descripcion_del_producto": saved.product_description,
        "lo_que_escribio_el_dueno": list(typed),
        "horario": facts.hours,
        "direccion": facts.location,
        "formas_de_pago": facts.payment,
        "lo_que_vende": facts.products,
        PRICE: price,
        "se_puede_escribir_al_negocio": "escríbenos por WhatsApp" if facts.contact else "",
    }
    return {key: value for key, value in evidence.items() if value}


def _request(brief: ContentBrief, copy: CopyPayload, data: Mapping[str, Any]) -> str:
    """The owner's request and, as an idea, the texts of the publication that could be printed."""
    own = brief.media.ad_mode is AdImageMode.OWN_PHOTO
    asked = [" ".join(t.split()) for t in (brief.topic, brief.media.scene_prompt)]
    lines = [" / ".join(dict.fromkeys(filter(None, asked)))]
    ideas = [
        text
        for text in dict.fromkeys(" ".join(t.split()) for t in (copy.hook, copy.cta))
        if text
        and not any(c.isdigit() for c in text)
        and not free_problems(build_page(f"<p>{html.escape(text)}</p>", {}, ()), data)
    ]
    if ideas:
        lines.append(f"Textos de la publicación, solo como idea: {' / '.join(ideas)}")
    if own:
        lines.append("El cliente quiere que su foto sea la protagonista de la pieza.")
    return "\n".join(lines)


def _look(kit: BrandKit, style: Any) -> tuple[Any, list[str]]:
    """The palette as the model reads it, and the families it may use."""
    palette = {"colores de la marca": list(kit.palette_rgb)}
    wanted: list[str] = []
    if style is not None:
        document = drawable_document(style)
        palette[f"estilo en uso «{style.name}»"] = document["colors"]
        faces = document.get("typography") or {}
        wanted = [str(face.get("family") or "") for face in faces.values() if face]
    wanted += [str(kit.typeface or ""), str(kit.font_body or "")]
    known = bundled_families()
    families = [family for family in dict.fromkeys(wanted) if family in known]
    return palette, families or [DEFAULT_FAMILY]


def _file(
    producer: MediaProducer, name: str, role: str, key: str, about: str = ""
) -> dict[str, Any]:
    return {
        "name": name,
        "role": role,
        "key": key,
        "sha256": hashlib.sha256(_read(producer, key)).hexdigest(),
        "about": about,
    }


def _read(producer: MediaProducer, key: str) -> bytes:
    try:
        data = producer._read(key)
    except Exception as exc:  # noqa: BLE001 - gone, or the store does not answer
        raise CannotOrder("file_missing", type(exc).__name__) from exc
    if not data:
        raise CannotOrder("file_missing")
    return data


def _files(
    producer: MediaProducer,
    context: Any,
    tenant_id: UUID,
    brief: ContentBrief,
    logo_key: str | None,
    product: str,
    style: Any,
) -> tuple[list[dict[str, Any]], str]:
    """(the files, where the example comes from). The photo the owner marked «Estilo» is the
    example; else the first medium of the brand's style."""
    own = brief.media.ad_mode is AdImageMode.OWN_PHOTO
    photos = product_photos(brief.media)
    files = [_file(producer, LOGO, LOGO, logo_key)] if logo_key else []
    shown = [p for p in photos if own or p.role == "product"]
    said = f"Foto del producto {product}" if product and not own else "Foto del cliente"
    for i, photo in enumerate(shown, 1):
        name = "foto" if len(shown) == 1 else f"foto_{i}"
        files.append(_file(producer, name, PHOTO, photo.key, said))
    asked = [p for p in photos if p not in shown]
    if asked:
        files += [_file(producer, f"ejemplo_{i}", EXAMPLE, p.key) for i, p in enumerate(asked, 1)]
        return files, "request"
    if style is None or not (ids := asset_ids(drawable_document(style))):
        return files, "none"
    first = list(ids)[0]
    try:
        key = context.files(tenant_id, brief.brand_id, [first])[first]
        files.append(_file(producer, "ejemplo", EXAMPLE, key))
    except Exception as exc:  # noqa: BLE001 - the design goes on without the brand's example
        logger.warning("the example of the brand's style is unreadable: %s", type(exc).__name__)
        return files, "style_unreadable"
    return files, "style"


def freeze(
    producer: MediaProducer,
    context: Any,
    *,
    tenant_id: UUID,
    brief: ContentBrief,
    copy: CopyPayload,
    kit: BrandKit,
    brand_name: str,
    logo_key: str | None,
) -> dict[str, Any]:
    """Everything the design uses, as the JSON of the decision step."""
    _writer, _claim, layer_context = layer_run._seams(producer)
    facts, found = layer_context(tenant_id, brief.brand_id, brief.product_ref)
    products, price = layer_run.resolve_piece_price(
        found,
        price_line=brief.media.price_line,
        product_ref=brief.product_ref,
        edited=brief.media.price_edited,
    )
    one = products[0] if len(products) == 1 else None
    saved = context.facts(
        tenant_id, brief.brand_id, one.product_id if one and not price.shared else None
    )
    if price.shared:  # the description is that of one of several products
        saved = replace(saved, product_description="")
    names = [name for p in products if (name := clean_name(p.name))]
    name = names[0] if one and names else ""
    typed, _unsure = topic_words(brief)
    style = context.style_in_use(tenant_id, brief.brand_id)

    info = {key: facts_value(facts, field) for key, field in INFO_KEYS.items()}
    printed = {
        PRICE_KEY: _one_line(price.label),
        "producto": _one_line(name),
        "descripcion": _one_line(saved.product_description),
        **{key: _one_line(value) for key, value in info.items()},
        **_typed_facts(typed),
    }
    if price.label and not printed[PRICE_KEY]:
        raise CannotOrder("price_unreadable")
    data = _evidence(brand_name, names, typed, facts, saved, price.label)
    palette, families = _look(kit, style)
    files, example = _files(producer, context, tenant_id, brief, logo_key, name, style)
    return {
        "request": _request(brief, copy, data),
        "format": brief.format.aspect_ratio,
        "brand": brand_name,
        "palette": palette,
        "families": families,
        "facts": {key: value for key, value in printed.items() if value},
        #: as saved, for the notice that says one of them changed
        "info": {key: value for key, value in info.items() if value},
        "data": data,
        "price": {**price.provenance(), **price.product_param()},
        "product_id": str(one.product_id) if one and not price.shared else None,
        "style_version_id": str(style.version_id) if style else None,
        "files": files,
        "example_source": example,
    }


def facts_value(facts: BusinessFacts, field: str) -> str:
    """One field as saved, which is how `business_info.stale` compares it."""
    return getattr(facts, field) or ""


def materials(producer: MediaProducer, frozen: Mapping[str, Any]) -> Materials:
    """The order of a frozen decision, with the same bytes it was decided with."""
    read: dict[str, bytes] = {}
    for file in frozen["files"]:
        data = _read(producer, file["key"])
        if hashlib.sha256(data).hexdigest() != file["sha256"]:
            raise CannotOrder("file_changed", file["role"])
        read[file["name"]] = data
    of = {role: [f for f in frozen["files"] if f["role"] == role] for role in (PHOTO, EXAMPLE)}
    facts, ratio = frozen["facts"], frozen["format"]
    order = Order(
        request=frozen["request"],
        size=SIZE_FOR_FORMAT[ratio],
        safe=SAFE_ZONE[ratio],
        brand=frozen["brand"],
        palette=frozen["palette"],
        families=tuple(frozen["families"]),
        facts=facts,
        logo=read.get(LOGO),
        photos=tuple(Photo(f["name"], read[f["name"]], f["about"]) for f in of[PHOTO]),
        examples=tuple(read[f["name"]] for f in of[EXAMPLE]),
        price_key=PRICE_KEY if PRICE_KEY in facts else None,
    )
    placed = {f["name"]: read[f["name"]] for f in frozen["files"] if f["role"] != EXAMPLE}
    return Materials(order, frozen["data"], placed)


def digest(value: Any) -> str:
    said = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(said.encode()).hexdigest()


__all__ = [
    "INFO_KEYS",
    "PRICE_KEY",
    "CannotOrder",
    "Materials",
    "digest",
    "freeze",
    "materials",
]
