"""The owner changes the words on a piece's image (m-25017288, ADR 49 §2.3): the same base
photo, a new text layer, composed again by Remotion. No image model, no Claude call, no
creation, and Pillow only converts the PNG.

- **Same version.** A child of the current leaf layer (`source='owner_edit'`, `created_by`);
  the slide's `image_assets` row points at the new still. What the owner did not type — the
  photo reading, the layout, the data blocks, the price — comes from the parent as it is.
- **Hold, compose, write.** Under the locks the piece is first held: the approval voided and
  the `scheduled` events cancelled, so nothing publishes the old words while the still is
  drawn. Then it is drawn and stored under the new layer's id (`uuid5(leaf, spec)`) and ONE
  transaction writes the layer and moves the slide. A compose that fails puts the piece back
  as it was. ADR 49 §2.4's queued `compose` job needs a new `creative_jobs.kind`; the owner
  waits for the render here, so it is one attempt, short, and few at a time (`_RENDERS`).
- **The price** is the one already printed (`catalog_price_label`, what the caption says),
  never typed and never read again: a text that would leave it out is refused.
- **The owner's words are never rewritten** (founder D1): a text that does not fit comes back
  to the owner, not to Claude.
- **Approval and schedule** (ADR 49 §2.3, founder D2): an approved piece goes back to «Por
  aprobar» and the events taken off are remembered on the slide (`params.unscheduled_events`);
  approving any version of the piece again (`approval_gate`) puts back the ones whose date has
  not passed. An approval of composed stills must carry what the owner saw (`images_seen`):
  every screen sends the value it read with the picture it painted, or a `COVER_ONLY` value
  when it painted one slide of several (m-25384385).
- **Not here:** a published piece (D3 makes a new version; whether publishing it again
  consumes a creation is open), a Reel (a video), a piece without a stored base (ADR 49 §8.5),
  a change of layout.
- **A slide drawn with the brand's style** (`_Slide.styled`) is held, written and approved as
  any other; its fields, its checks and its drawing are `style_text_edit`'s, with the version it
  pins (ADR 52 §2.7). `layer_still` never redraws it.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import unicodedata
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pydantic import ValidationError
from qualify_creative.brand.fidelity import (
    RULE_BANNED_WORD,
    RULE_FORBIDDEN_CLAIM,
    check_hard_rules,
)
from qualify_creative.layer_spec.schema import (
    LAYOUT_VERSION,
    TITLED_LAYOUTS,
    LayerSpec,
    LayoutId,
    _forbidden_title,
    catalog,
    free_text_problems,
    title_limit,
)
from qualify_creative.photo.normalize import to_meta_jpeg
from qualify_creative.render.layer_compose import (
    ComposedStill,
    LayerComposeRequest,
    compose_layer,
    engine_revision,
)
from qualify_creative.schemas import BrandKit, ContentBrief, CopyPayload
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
from qualify_shared.objects.gate import ObjectNotFound
from sqlalchemy import select
from sqlalchemy.orm import Session

from qualify_api.creative import models as orm
from qualify_api.creative.fsm import (
    APPROVED,
    EDITABLE_STATUSES,
    PUBLISHED,
    STAGED,
    DraftTrigger,
    apply_transition,
)
from qualify_api.creative.image_pipeline.compose_run import (
    COMPOSERS,
    RenderUnavailable,
    _kind,
    compose_brand,
    compose_params,
    printed_texts,
    what_it_says,
)
from qualify_api.creative.image_pipeline.layer import layer_enabled
from qualify_api.creative.image_pipeline.layer_run import PRICE_PRODUCT_PARAM, PRICE_SHARED_PARAM
from qualify_api.creative.image_pipeline.program_title import PROGRAM_TITLE_PARAM
from qualify_api.creative.image_pipeline.style_checked_texts import CHECKED_KEY
from qualify_api.creative.image_pipeline.style_known import still_known
from qualify_api.creative.image_pipeline.style_notices import (
    LEFT_OUT_PARAM,
    SAYS_PARAM,
    WARNINGS_PARAM,
)
from qualify_api.creative.image_pipeline.style_units import not_told
from qualify_api.creative.layer_store import (
    OWNER_EDIT,
    TEMPLATE_SOURCE,
    append_layer,
    leaf_of,
)
from qualify_api.creative.media import JPEG, LayerWrite, _MediaFailed, _Saver
from qualify_api.planner.fsm import EventStatus, EventTrigger
from qualify_api.planner.fsm import apply_transition as apply_event_transition
from qualify_api.planner.models import CalendarEvent

if TYPE_CHECKING:
    from qualify_api.creative.media import MediaProducer
    from qualify_api.creative.service import BrandService

logger = logging.getLogger(__name__)

#: The texts the owner may change, in the order the image reads them.
SLOTS = ("title", "subtitle", "call_phrase")
SLOT_LABELS = {
    "title": "Título",
    "subtitle": "Subtítulo",
    "call_phrase": "Invitación a comprar",
}
#: The slide's params key with the calendar events its edits took off.
UNSCHEDULED_KEY = "unscheduled_events"
#: The price provenance a recomposed slide keeps from the still it replaces.
_PRICE_KEYS = (
    "price_status",
    "brief_price_line",
    "catalog_price_label",
    PRICE_PRODUCT_PARAM,
    PRICE_SHARED_PARAM,
)
#: Fixed namespace of the edited layers' ids (never change it).
_EDIT_NAMESPACE = uuid.UUID("9a3e5c10-7f42-4a8b-8d16-2b0c4e9f7a31")
#: The slide's params key while its still is being made again: nobody approves it meanwhile.
HOLD_KEY = "text_edit_hold"
#: The render, one attempt: the wait for the job and for each request to the service.
RENDER_WAIT_SECONDS = 30.0
RENDER_REQUEST_SECONDS = 15.0
#: A hold nobody released (the process died) stops counting after this.
HOLD_SECONDS = 180
#: Edits drawing at once in this process: the owner waits on a shared thread, and the render
#: service draws one at a time. Past this the answer is immediate.
_RENDERS = threading.BoundedSemaphore(2)

#: What the owner reads (qualify-copy-es).
NOT_NOW_TEXT = "Ahora no se puede cambiar el texto de esta imagen."
PUBLISHED_TEXT = (
    "Esta publicación ya salió, así que no se puede cambiar el texto de su imagen. "
    "Para publicar algo distinto, crea una nueva."
)
PUBLISHING_TEXT = "Se está publicando ahora; espera un momento."
CHANGED_TEXT = (
    "La publicación cambió mientras escribías. Vuelve a cargar la página e inténtalo de nuevo."
)
PHOTO_GONE_TEXT = (
    "Ya no tenemos la foto de esta imagen, así que no podemos cambiar su texto. "
    "Crea una publicación nueva con otra foto."
)
BUSY_TEXT = "Estamos cambiando otras imágenes. Inténtalo en un momento."
PHOTO_UNREADABLE_TEXT = "No pudimos abrir tu foto ahora. Inténtalo de nuevo en un momento."
#: The change failed and the publication could not be put back as it was.
STUCK_TEXT = (
    "No pudimos cambiar el texto. Vuelve a cargar la página y revisa tu publicación: "
    "puede que en unos minutos tengas que aprobarla de nuevo."
)
UNAVAILABLE_TEXT = (
    "No pudimos rehacer la imagen ahora. Tu publicación sigue como estaba. "
    "Inténtalo de nuevo en unos minutos."
)
DOES_NOT_FIT_TEXT = "El texto no cabe en la imagen. Escríbelo más corto."
_NOT_DRAWN_TEXT = {
    "title": "El título no cabe en la imagen y no se vería. Escríbelo más corto.",
    "subtitle": (
        "El subtítulo no cabe en la imagen y no se vería. Escríbelo más corto o déjalo como estaba."
    ),
    "call_phrase": (
        "La invitación a comprar no cabe en la imagen y no se vería. "
        "Escríbela más corta o déjala como estaba."
    ),
}
#: Why an approval is refused (`approval_gate`).
SEEN_CHANGED_TEXT = "La imagen cambió desde que la abriste. Mírala y apruébala de nuevo."
OPEN_IT_TEXT = (
    "Cambiaste el texto de esta imagen. Abre la publicación, mírala y apruébala desde ahí."
)
HELD_TEXT = "Estamos cambiando el texto de esta imagen. Espera un momento y vuelve a mirarla."
#: how the value of a screen that paints only the cover of a carousel starts (`cover_seen`):
#: it saw no other slide, so it may approve only one nobody changed (m-25384385)
COVER_ONLY = "cover-only:"
PRICE_DOES_NOT_FIT_TEXT = "Con ese texto el precio no cabe en la imagen. Escríbelo más corto."
_PRICE_PROBLEM = "no escribas precios aquí; el precio sale de tu producto en Galería."
_FREE_TEXT_PROBLEMS = {
    "currency": _PRICE_PROBLEM,
    "price figure": _PRICE_PROBLEM,
    "phone number": "no escribas teléfonos.",
    "hour": "aquí no van horas. Escríbelas en el texto de la publicación, con «Editar texto».",
    "hashtag": "no uses etiquetas con #.",
    "emoji": "no uses emoticones.",
    "sustained capitals": "no escribas palabras enteras en mayúsculas.",
}


class TextEditRefused(ValueError):
    """The change is not made; the message is what the owner reads."""


class ApprovalUnseen(ValueError):
    """The approval is not of what the owner saw; nothing was approved."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class TextSlot:
    name: str
    label: str
    value: str
    max_chars: int
    required: bool


@dataclass(frozen=True)
class TextSlide:
    """One image whose words can be changed. `layer_id` is what the change is made over."""

    position: int
    layer_id: UUID
    slots: tuple[TextSlot, ...]
    #: the price printed on it: "" none, "product" the product's, "typed" the owner's own
    price: str = ""
    #: the design takes the subtitle or the call phrase, not both
    one_of: bool = False
    #: it prints the business's saved data (hours, address, payment methods, phone)
    facts: bool = False
    #: the warnings it was drawn with, each with the field it was in
    warnings: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class TextEditResult:
    changed: bool
    approval_voided: bool = False
    unscheduled: int = 0


@dataclass(frozen=True)
class _Slide:
    """What one editable slide is made of, as read before composing."""

    brand_id: UUID
    version_id: UUID
    revision: int
    brief_id: UUID
    position: int
    asset_id: UUID
    params: dict[str, Any]
    leaf_id: UUID
    parent_id: UUID | None
    spec: dict[str, Any]
    model_id: str
    prompt_version: str
    #: "" for a styled slide: its files are in its layer (`spec["files"]`)
    base_key: str
    base_sha256: str
    layout_version: int = LAYOUT_VERSION
    #: what a slide drawn with the brand's style pins (ADR 52 §2.7); None: `layer_still`'s
    style_version_id: UUID | None = None
    recipe_variant_id: str | None = None
    recipe_library_version: int | None = None
    cutout_id: UUID | None = None

    @property
    def styled(self) -> bool:
        return self.style_version_id is not None


@dataclass(frozen=True)
class _Hold:
    """What the piece was before it was held, to put it back."""

    id: str
    status: str
    held_status: str
    revision: int
    approved_revision: int | None
    approved_by: UUID | None
    approved_at: datetime | None
    #: the events this hold took off the calendar (`{"id", "revision"}`)
    events: tuple[dict[str, Any], ...]


# -- what the owner saw --------------------------------------------------------------------


def images_seen(media: Iterable[Any]) -> str:
    """The fingerprint of the composed stills on screen ("" = none): what an approval must
    carry, so a picture changed elsewhere is never approved unseen."""
    rows = sorted(
        (item.position, item.object_key or "")
        for item in media
        if (item.params or {}).get("composer") in COMPOSERS
    )
    if not rows:
        return ""
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def cover_seen(media: Iterable[Any]) -> tuple[str, Any | None]:
    """For a screen that paints one picture per piece: what its «Aprobar» carries, and the
    still it must paint, from these same rows, for that value to be true (None: the piece's
    usual cover). A carousel's value covers every image, composed or not."""
    items = list(media)
    if len({item.position for item in items}) > 1:
        rows = sorted((i.position, i.object_key or i.media_url or "") for i in items)
        return COVER_ONLY + hashlib.sha256(repr(rows).encode()).hexdigest(), None
    still = next((i for i in items if (i.params or {}).get("composer") in COMPOSERS), None)
    return images_seen(items), still


def _held(params: Mapping[str, Any] | None) -> bool:
    hold = (params or {}).get(HOLD_KEY)
    return bool(hold) and datetime.fromisoformat(hold["until"]) > datetime.now(UTC)


# -- reading -------------------------------------------------------------------------------


def _events(session: Session, draft_id: UUID, *, lock: bool = False) -> list[CalendarEvent]:
    stmt = select(CalendarEvent).where(CalendarEvent.post_id == draft_id).order_by(CalendarEvent.id)
    return list(session.scalars(stmt.with_for_update() if lock else stmt))


def _refusal(draft: orm.ContentDraft | None, events: list[CalendarEvent]) -> str | None:
    if draft is None or draft.media_purged_at is not None or draft.active_version_id is None:
        return NOT_NOW_TEXT
    if any(event.status == EventStatus.PUBLISHING.value for event in events):
        return PUBLISHING_TEXT
    if draft.status in (STAGED, PUBLISHED) or any(
        event.status == EventStatus.PUBLISHED.value for event in events
    ):
        return PUBLISHED_TEXT
    return None if draft.status in EDITABLE_STATUSES else NOT_NOW_TEXT


def _slides(session: Session, draft: orm.ContentDraft) -> dict[int, _Slide]:
    """The active version's composed stills whose layer and files are both at hand."""
    version = session.get(orm.PieceVersion, draft.active_version_id)
    if version is None:
        return {}
    assets = session.scalars(
        select(orm.ImageAsset)
        .where(orm.ImageAsset.draft_id == draft.id, orm.ImageAsset.version_id == version.id)
        .order_by(orm.ImageAsset.position)
    ).all()
    out: dict[int, _Slide] = {}
    for asset in assets:
        params = dict(asset.params or {})
        if asset.media_type != "image" or params.get("composer") not in COMPOSERS:
            continue
        leaf = leaf_of(session, version_id=version.id, position=asset.position)
        if leaf is None or leaf.source == TEMPLATE_SOURCE:
            continue  # a data template says what is saved: change the data and make it again
        styled = leaf.style_version_id is not None
        if not styled and leaf.layout_version != LAYOUT_VERSION:
            continue  # `LAYOUT_VERSION` is `layer_still`'s catalog, not a style's
        sha = str(params.get("base_sha256") or "")
        if leaf.base_asset_id is not None:
            base = session.get(orm.PieceBasePhoto, leaf.base_asset_id)
            key = base.object_key if base is not None and base.state == "stored" else None
        else:  # «Usar mi foto»: the owner's own photo
            key = str(params.get("own_photo_key") or "") or None
        if styled:  # it draws the files of its layer, which may not include the photo
            files = leaf.spec.get("files")
            if files is None or not all(file.get("key") for file in files.values()):
                continue
        elif not key or not sha:
            continue
        out[asset.position] = _Slide(
            brand_id=draft.brand_id,
            version_id=version.id,
            revision=version.revision,
            brief_id=version.brief_id or draft.brief_id,
            position=asset.position,
            asset_id=asset.id,
            params=params,
            leaf_id=leaf.id,
            parent_id=leaf.parent_layer_id,
            spec=dict(leaf.spec),
            model_id=leaf.model_id or str(params.get("layer_model_id") or ""),
            prompt_version=leaf.prompt_version or str(params.get("layer_prompt_version") or ""),
            base_key=key or "",
            base_sha256=sha,
            layout_version=leaf.layout_version,
            style_version_id=leaf.style_version_id,
            recipe_variant_id=leaf.recipe_variant_id,
            recipe_library_version=leaf.recipe_library_version,
            cutout_id=leaf.cutout_id,
        )
    return out


def _needs_title(spec: Mapping[str, Any]) -> bool:
    layout = str(spec.get("layout_id"))
    if layout in TITLED_LAYOUTS:
        return True
    return layout == LayoutId.INFO_CARD and len(spec.get("info_blocks") or ()) != 1


def _one_of(spec: Mapping[str, Any]) -> bool:
    return spec.get("layout_id") == "band" and spec.get("format") == "1:1"


def _price_on(slide: _Slide) -> str:
    printed = slide.params.get("catalog_price_label") if slide.styled else None
    if not (printed or slide.spec.get("price_ref")):
        return ""
    return "typed" if slide.params.get("price_status") == "edited" else "product"


def _slots(spec: Mapping[str, Any], title_family: str) -> tuple[TextSlot, ...]:
    """The text slots the layer's layout has in its format, with their limits."""
    layout = catalog()["layouts"].get(str(spec.get("layout_id")), {})
    fmt = str(spec.get("format"))
    out: list[TextSlot] = []
    for name in SLOTS:
        if name == "title":
            limit = title_limit(str(spec.get("layout_id")), fmt, title_family)
        else:
            limit = (layout.get("slots", {}).get(name) or {}).get(fmt)
        if not limit:
            continue
        value = str(spec.get(name) or "")
        out.append(
            TextSlot(
                name=name,
                label=SLOT_LABELS[name],
                value=value,
                # what saving applies to new words, even where the printed ones are longer
                max_chars=limit[0],
                required=name == "title" and _needs_title(spec),
            )
        )
    return tuple(out)


def _styled_slide(producer: MediaProducer, tenant_id: UUID, slide: _Slide) -> TextSlide | None:
    from qualify_api.creative.image_pipeline import style_text_edit  # noqa: PLC0415 - it imports us

    try:
        design = style_text_edit.read_design(producer, tenant_id, slide)
        slots = style_text_edit.fields(design, slide.spec)
        facts = style_text_edit.prints_facts(design, slide.spec)
    except Exception:  # noqa: BLE001 - one button less, never the piece's screen
        logger.warning("the texts of a styled image are unreadable", exc_info=True)
        return None
    if not slots:
        return None
    warnings = tuple((f"{w['slot']}#0", w["text"]) for w in slide.params.get(WARNINGS_PARAM) or ())
    price = _price_on(slide)
    return TextSlide(
        slide.position, slide.leaf_id, slots, price=price, facts=facts, warnings=warnings
    )


def _plain(text: str) -> str:
    """A text without its capitals, accents and spaces; the «ñ» is a letter, not an accent."""
    decomposed = unicodedata.normalize("NFD", text.casefold())
    kept = (c for c in decomposed if c == "\u0303" or not unicodedata.combining(c))
    return "".join(unicodedata.normalize("NFC", "".join(kept)).split())


def lost_warning_field(warnings: Iterable[tuple[str, str]], values: Mapping[str, str]) -> str:
    """The field of the first warning that is no longer whole in what is written, "" when all
    are. Whole: a sentence of its own, so that «No» before it does not pass."""
    slots: dict[str, list[str]] = {}
    for name, value in values.items():
        slots.setdefault(name.partition("#")[0], []).append(value)
    written = [_plain(" ".join(parts)) for parts in slots.values()]
    for name, warning in warnings:
        whole = re.escape(_plain(warning).rstrip(".!…"))
        sentence = re.compile(rf"(?:^|[.!?¡¿…;:]){whole}(?:$|[.!?¡¿…;:])")
        if not any(sentence.search(text) for text in written):
            return name if name in values else next(iter(values), "")
    return ""


def text_slides(
    producer: MediaProducer, brands: BrandService, *, tenant_id: UUID, draft_id: UUID
) -> tuple[TextSlide, ...]:
    """The images whose words can be changed now, () when none can (the screen offers
    nothing then)."""
    if not layer_enabled(tenant_id=tenant_id):
        return ()
    with tenant_session(tenant_id) as session:
        draft = session.get(orm.ContentDraft, draft_id)
        if _refusal(draft, _events(session, draft_id)) is not None:
            return ()
        found = _slides(session, draft)
    if not found:
        return ()
    kit = brands.kit(tenant_id=tenant_id, brand_id=next(iter(found.values())).brand_id)
    if kit is None:
        return ()
    out: list[TextSlide] = []
    for position, slide in sorted(found.items()):
        if slide.styled:
            if (styled := _styled_slide(producer, tenant_id, slide)) is not None:
                out.append(styled)
        elif slots := _slots(slide.spec, kit.typeface):
            price, one_of = _price_on(slide), _one_of(slide.spec)
            out.append(TextSlide(position, slide.leaf_id, slots, price=price, one_of=one_of))
    return tuple(out)


# -- the new layer -------------------------------------------------------------------------


def _with_texts(spec: Mapping[str, Any], texts: Mapping[str, str]) -> dict[str, Any]:
    new = dict(spec)
    for name in SLOTS:
        if name in texts:
            new[name] = " ".join(str(texts[name] or "").split()) or None
    if new.get("title") != spec.get("title"):
        new["accent_word"] = None  # the accent was chosen for the words that were there
    return new


def _unfit_problems(new: Mapping[str, Any], old: Mapping[str, Any], kit: BrandKit) -> list[str]:
    """The changed texts this design does not carry or that are longer than it takes. Asked
    before any rule: some of the rules take seconds over a very long text."""
    offered = {slot.name: slot.max_chars for slot in _slots(old, kit.typeface)}
    problems: list[str] = []
    for name in SLOTS:
        text = new.get(name)
        if text == old.get(name):
            continue
        if name not in offered:
            problems.append(f"{SLOT_LABELS[name]}: este diseño no lo lleva.")
        elif text is not None and len(text) > offered[name]:
            problems.append(f"{SLOT_LABELS[name]}: admite como máximo {offered[name]} caracteres.")
    return problems


def _text_problems(new: Mapping[str, Any], old: Mapping[str, Any], kit: BrandKit) -> list[str]:
    """Why the owner's words cannot go on the image, in the owner's words. Only what changed
    is judged on its own; the brand's forbidden words are checked over all of them."""
    if unfit := _unfit_problems(new, old, kit):
        return unfit
    offered = {slot.name: slot for slot in _slots(old, kit.typeface)}
    problems: list[str] = []
    for name in SLOTS:
        text = new.get(name)
        if text == old.get(name):
            continue
        label = SLOT_LABELS[name]
        if text is None:
            if offered[name].required:
                problems.append(f"{label}: este diseño lo necesita, no puede quedar vacío.")
            continue
        problems.extend(
            dict.fromkeys(
                f"{label}: {_FREE_TEXT_PROBLEMS[p]}"
                for p in free_text_problems(text)
                if p in _FREE_TEXT_PROBLEMS
            )
        )
        if name == "title" and _forbidden_title(text):
            problems.append(f"{label}: «{text}» no dice nada; escribe un título propio.")
    if sum(str(new.get(name) or "").count("¡") for name in SLOTS) > 1:
        problems.append("Usa «¡…!» una sola vez en la imagen.")
    if _one_of(new) and new.get("subtitle") and new.get("call_phrase"):
        problems.append("En este diseño cabe el subtítulo o la invitación a comprar, no los dos.")
    return problems + forbidden_words((str(new.get(name) or "") for name in SLOTS), kit)


def forbidden_words(texts: Iterable[str], kit: BrandKit) -> list[str]:
    """What the image's texts say that the brand does not allow, in the owner's words."""
    problems: list[str] = []
    for failure in check_hard_rules(CopyPayload(hook="", caption="\n".join(texts), cta=""), kit):
        if failure.rule in (RULE_BANNED_WORD, RULE_FORBIDDEN_CLAIM):
            quoted = failure.detail.split("'")[1] if "'" in failure.detail else ""
            problems.append(f"Tu marca no permite decir «{quoted}».")
    return problems


def _new_layer(slide: _Slide, texts: Mapping[str, str], kit: BrandKit) -> LayerWrite | None:
    """The owner's layer over the slide's current one; None when nothing changed."""
    new = _with_texts(slide.spec, texts)
    if all(new.get(name) == slide.spec.get(name) for name in SLOTS):
        return None
    if problems := _text_problems(new, slide.spec, kit):
        raise TextEditRefused(" ".join(problems))
    try:
        spec = LayerSpec.model_validate(new)
    except ValidationError as exc:
        logger.info("owner's text refused by the layer schema: %s", exc.error_count())
        raise TextEditRefused(DOES_NOT_FIT_TEXT) from exc
    return LayerWrite(
        spec=spec.model_dump(mode="json"),
        spec_sha256=spec.spec_sha256(),
        layout_id=spec.layout_id.value,
        layout_version=spec.layout_version,
        # the model's provenance of what the owner did not type (the row says `owner_edit`)
        model_id=slide.model_id,
        prompt_version=slide.prompt_version,
    )


# -- composing -----------------------------------------------------------------------------


def _read_base(producer: MediaProducer, slide: _Slide) -> bytes:
    try:
        photo = producer._store.read(slide.base_key)
    except (FileNotFoundError, ObjectNotFound) as exc:
        logger.warning("base photo missing: %s", type(exc).__name__)
        raise TextEditRefused(PHOTO_GONE_TEXT) from exc
    except Exception as exc:  # noqa: BLE001 - it may well be there: the owner tries again
        logger.warning("base photo unreadable: %s", type(exc).__name__)
        raise TextEditRefused(PHOTO_UNREADABLE_TEXT) from exc
    if hashlib.sha256(photo).hexdigest() != slide.base_sha256:
        raise TextEditRefused(PHOTO_GONE_TEXT)
    return photo


def _bounded_composer(
    producer: MediaProducer,
) -> Callable[[LayerComposeRequest, Callable[[str], bytes]], ComposedStill]:
    """The render service with short waits: an owner is waiting on this one."""
    remotion = getattr(producer, "_remotion", None)

    def compose(request: LayerComposeRequest, read_media: Callable[[str], bytes]) -> ComposedStill:
        if remotion is None:
            raise RenderUnavailable("no render service configured")
        return compose_layer(
            remotion.client.bounded(RENDER_REQUEST_SECONDS),
            request,
            read_media=read_media,
            timeout_seconds=RENDER_WAIT_SECONDS,
            renew_failed=True,  # «Inténtalo de nuevo» must be a new job
        )

    return compose


def _draw(
    composer: Callable[[LayerComposeRequest, Callable[[str], bytes]], ComposedStill],
    request: LayerComposeRequest,
    read_media: Callable[[str], bytes],
) -> ComposedStill:
    """The still, in one attempt: whatever fails goes straight back to the owner."""
    try:
        return composer(request, read_media)
    except Exception as exc:  # noqa: BLE001 - classified right here
        kind = _kind(exc)
        logger.warning("recompose failed (%s): %s", kind, type(exc).__name__)
        if kind == "refused":
            price = getattr(exc, "slot", "") == "price"
            raise TextEditRefused(PRICE_DOES_NOT_FIT_TEXT if price else DOES_NOT_FIT_TEXT) from exc
        raise TextEditRefused(UNAVAILABLE_TEXT) from exc


def _carries(layout_id: str, slot: str, fmt: str) -> bool:
    slots = catalog()["layouts"].get(layout_id, {}).get("slots", {})
    return bool((slots.get(slot) or {}).get(fmt))


def _require_drawn(slide: _Slide, layer: LayerWrite, still: ComposedStill) -> None:
    """Every text the owner wrote is on the picture, none that was there leaves it, and the
    price stays. A layout the render fell back to may have no room for a slot and not say it."""
    dropped = {str(s) for s in still.report.get("dropped_slots") or ()}
    if "price" in dropped:
        raise TextEditRefused(PRICE_DOES_NOT_FIT_TEXT)
    before = set(slide.params.get("compose_dropped_slots") or ())
    old_layout = str(slide.params.get("compose_layout_rendered") or slide.spec.get("layout_id"))
    fmt = str(layer.spec.get("format"))
    for name in SLOTS:
        text = layer.spec.get(name)
        if not text:
            continue
        missing = name in dropped or not _carries(still.layout_rendered, name, fmt)
        was_drawn = name not in before and _carries(old_layout, name, fmt)
        # a text that was never drawn and was left as it was is not this change's doing
        if missing and (was_drawn or text != slide.spec.get(name)):
            raise TextEditRefused(_NOT_DRAWN_TEXT[name])


def _compose(
    producer: MediaProducer,
    *,
    tenant_id: UUID,
    draft_id: UUID,
    slide: _Slide,
    layer: LayerWrite,
    layer_id: UUID,
    kit: BrandKit,
    brief: ContentBrief,
) -> tuple[str, dict[str, Any]]:
    """The recomposed still, stored: its key and the slide's new params."""
    price_text = ""
    if layer.spec.get("price_ref"):
        price_text = str(slide.params.get("catalog_price_label") or "")
        if not price_text:
            raise TextEditRefused(NOT_NOW_TEXT)  # never a priced image without its price
    photo = _read_base(producer, slide)
    logo_key = brief.media.brand_logo_key or kit.logo_asset_key
    logo = producer._logo(kit, logo_key) if logo_key else None
    request = LayerComposeRequest(
        tenant_id=str(tenant_id),
        draft_id=str(draft_id),
        version_id=f"{draft_id}/r{slide.revision}",
        layer_id=str(layer_id),
        position=slide.position,
        spec=layer.spec,
        brand=compose_brand(kit, producer._brand_name(tenant_id, slide.brand_id)),
        base_key=slide.base_key,
        base_sha256=slide.base_sha256,
        logo_key=logo_key if logo is not None else None,
        price_text=price_text,
        spec_digest=layer.spec_sha256,
    )

    def read_media(key: str) -> bytes:
        if key == slide.base_key:
            return photo
        if key == logo_key and logo is not None:
            return logo
        raise KeyError(f"compose read an unexpected key {key!r}")

    composer = getattr(producer, "_layer_composer", None) or _bounded_composer(producer)
    still = _draw(composer, request, read_media)
    _require_drawn(slide, layer, still)
    dropped = [str(s) for s in still.report.get("dropped_slots") or ()]
    jpeg = to_meta_jpeg(still.png)
    name = (
        f"compose/{layer_id}/{layer.spec_sha256[:16]}/{still.job_id}/slide-{slide.position + 1}.jpg"
    )
    try:
        key = _Saver(producer._store, tenant_id, draft_id, slide.revision)(name, jpeg, JPEG)
    except _MediaFailed as exc:
        raise TextEditRefused(UNAVAILABLE_TEXT) from exc
    result = {
        "job_id": still.job_id,
        "attempt": int(still.provenance.get("attempt") or 0),
        "layer_ref": str(layer_id),
        "engine_revision": int(still.provenance.get("engine_revision") or engine_revision()),
        "layout_requested": still.layout_requested,
        "layout_rendered": still.layout_rendered,
        "fallbacks": list(still.fallbacks),
        "dropped_slots": dropped,
        "sha256": hashlib.sha256(jpeg).hexdigest(),
        "base_sha256": slide.base_sha256,
    }
    price = {k: slide.params[k] for k in _PRICE_KEYS if k in slide.params}
    params = {**slide.params, **compose_params(result, layer, price), "layer_source": OWNER_EDIT}
    if layer.spec.get("title") != slide.spec.get("title"):
        params.pop(PROGRAM_TITLE_PARAM, None)  # now it is the owner's
    # a warning that this image did not say, once it does (`style_missed`)
    said, had = printed_texts(layer.spec, params), printed_texts(slide.spec, slide.params)
    left = (not_told(one, said) for one in params.pop(LEFT_OUT_PARAM, None) or ())
    if missing := [still_known(one, said, had) for one in left if one]:
        params[LEFT_OUT_PARAM] = missing
    if SAYS_PARAM in params:
        params[SAYS_PARAM] = what_it_says(layer.spec, params)
    return key, params


# -- the change ----------------------------------------------------------------------------


def _unschedule(events: list[CalendarEvent]) -> list[dict[str, Any]]:
    """Take the piece's `scheduled` events off the calendar, each keeping its date."""
    out: list[dict[str, Any]] = []
    for event in events:
        if event.status != EventStatus.SCHEDULED.value:
            continue
        event.status = apply_event_transition(event.status, EventTrigger.CANCEL).value
        event.updated_at = datetime.now(UTC)
        out.append({"id": str(event.id), "revision": event.revision})
    return out


def _assets(session: Session, draft_id: UUID, *, lock: bool = False) -> list[orm.ImageAsset]:
    """Every image of the piece, of every version."""
    stmt = select(orm.ImageAsset).where(orm.ImageAsset.draft_id == draft_id)
    stmt = stmt.order_by(orm.ImageAsset.id).execution_options(populate_existing=True)
    return list(session.scalars(stmt.with_for_update() if lock else stmt))


def _current(
    session: Session, draft_id: UUID, slide: _Slide, layer_id: UUID
) -> tuple[list[CalendarEvent], orm.ContentDraft, orm.PieceLayer | None]:
    """The piece, locked in the calendar claim's order and still the one the owner edited.
    The leaf is None when this same change is already written."""
    events = _events(session, draft_id, lock=True)
    draft = session.get(orm.ContentDraft, draft_id, with_for_update=True)
    if why := _refusal(draft, events):
        raise TextEditRefused(why)
    if draft.active_version_id != slide.version_id:
        raise TextEditRefused(CHANGED_TEXT)
    leaf = leaf_of(session, version_id=slide.version_id, position=slide.position)
    if leaf is not None and leaf.id == layer_id:
        return events, draft, None
    if leaf is None or leaf.id != slide.leaf_id:
        raise TextEditRefused(CHANGED_TEXT)
    return events, draft, leaf


def _clear_approval(draft: orm.ContentDraft) -> None:
    draft.approved_revision = None
    draft.approved_by = None
    draft.approved_at = None


def _hold(*, tenant_id: UUID, draft_id: UUID, slide: _Slide, layer_id: UUID) -> _Hold | None:
    """Before drawing: nothing may publish or approve the words being replaced. None = this
    change is already written."""
    with tenant_session(tenant_id) as session:
        events, draft, leaf = _current(session, draft_id, slide, layer_id)
        if leaf is None:
            return None
        assets = _assets(session, draft_id, lock=True)
        if any(_held(asset.params) for asset in assets):
            raise TextEditRefused(BUSY_TEXT)
        status, approved = draft.status, draft.status == APPROVED
        hold_id = uuid.uuid4().hex
        before = (draft.approved_revision, draft.approved_by, draft.approved_at)
        removed = _unschedule(events)
        asset = next(a for a in assets if a.id == slide.asset_id)
        params = dict(asset.params or {})
        until = datetime.now(UTC) + timedelta(seconds=HOLD_SECONDS)
        params[HOLD_KEY] = {"id": hold_id, "until": until.isoformat()}
        if removed:  # remembered now: a process that dies mid-render loses no date
            params[UNSCHEDULED_KEY] = [*(params.get(UNSCHEDULED_KEY) or ()), *removed]
        asset.params = params
        draft.status = apply_transition(draft.status, DraftTrigger.EDIT)
        if approved:
            _clear_approval(draft)
        return _Hold(
            id=hold_id,
            status=status,
            held_status=draft.status,
            revision=draft.revision,
            approved_revision=before[0],
            approved_by=before[1],
            approved_at=before[2],
            events=tuple(removed),
        )


def _release(tenant_id: UUID, draft_id: UUID, slide: _Slide, hold: _Hold) -> bool:
    """The change was not made: the piece goes back as it was — unless something else moved
    it meanwhile, and then the dates wait for the next approval. False = it was not put
    back."""
    with tenant_session(tenant_id) as session:
        events = _events(session, draft_id, lock=True)
        draft = session.get(orm.ContentDraft, draft_id, with_for_update=True)
        asset = session.get(orm.ImageAsset, slide.asset_id, with_for_update=True)
        params = dict(asset.params or {}) if asset is not None else {}
        if draft is None or (params.get(HOLD_KEY) or {}).get("id") != hold.id:
            return False
        del params[HOLD_KEY]
        untouched = (
            draft.status == hold.held_status
            and draft.revision == hold.revision
            and draft.active_version_id == slide.version_id
        )
        if untouched:
            draft.status = hold.status
            draft.approved_revision = hold.approved_revision
            draft.approved_by = hold.approved_by
            draft.approved_at = hold.approved_at
            taken = {entry["id"]: entry["revision"] for entry in hold.events}
            for event in events:
                if (
                    taken.get(str(event.id)) == event.revision
                    and event.status == EventStatus.CANCELLED.value
                ):
                    event.status = EventStatus.SCHEDULED.value
                    event.updated_at = datetime.now(UTC)
            kept = [e for e in params.get(UNSCHEDULED_KEY) or () if e not in hold.events]
            params.pop(UNSCHEDULED_KEY, None)
            if kept:
                params[UNSCHEDULED_KEY] = kept
        asset.params = params
    return untouched


def _write(
    *,
    tenant_id: UUID,
    draft_id: UUID,
    user_id: UUID,
    slide: _Slide,
    layer: LayerWrite,
    layer_id: UUID,
    hold: _Hold,
    key: str,
    params: dict[str, Any],
) -> TextEditResult:
    from qualify_api.creative.service import KEPT_PREVIOUS_PREFIX  # noqa: PLC0415 — imports us

    with tenant_session(tenant_id) as session:
        events, draft, leaf = _current(session, draft_id, slide, layer_id)
        if leaf is None:
            return TextEditResult(changed=True)
        asset = session.get(
            orm.ImageAsset, slide.asset_id, with_for_update=True, populate_existing=True
        )
        current = dict(asset.params or {})
        if (current.get(HOLD_KEY) or {}).get("id") != hold.id:
            raise TextEditRefused(CHANGED_TEXT)
        append_layer(
            session,
            parent=leaf,
            layer=layer,
            source=OWNER_EDIT,
            created_by=user_id,
            layer_id=layer_id,
        )
        removed = _unschedule(events)  # none, unless the hold ran out and it was approved
        remembered = [*(current.get(UNSCHEDULED_KEY) or ()), *removed]
        params = {k: v for k, v in params.items() if k not in (UNSCHEDULED_KEY, HOLD_KEY)}
        if CHECKED_KEY in current:  # answered after the slide was read
            params[CHECKED_KEY] = current[CHECKED_KEY]
        if remembered:
            params[UNSCHEDULED_KEY] = remembered
        # m-25397510: «La nueva versión no se pudo generar…» is over once the owner's new
        # words are saved on the version that stayed
        if (draft.failure_detail or "").startswith(KEPT_PREVIOUS_PREFIX):
            draft.failure_detail = None
        if draft.preview_key == asset.object_key:
            draft.preview_key = key
        asset.object_key = asset.media_url = key
        asset.content_type = JPEG
        asset.params = params
        asset.updated_at = datetime.now(UTC)
        voided = draft.status == APPROVED
        draft.status = apply_transition(draft.status, DraftTrigger.EDIT)
        if voided:
            _clear_approval(draft)
    return TextEditResult(
        changed=True,
        approval_voided=voided or hold.status == APPROVED,
        unscheduled=len(hold.events) + len(removed),
    )


@dataclass
class _LayerChange:
    """One image with other words: its checked layer, then its still."""

    producer: MediaProducer
    tenant_id: UUID
    draft_id: UUID
    slide: _Slide
    kit: BrandKit
    brief: ContentBrief
    layer: LayerWrite | None = None

    def already_says(self, texts: Mapping[str, str]) -> bool:
        wanted = _with_texts(self.slide.spec, texts)
        return all(wanted.get(name) == self.slide.spec.get(name) for name in SLOTS)

    def layer_for(self, texts: Mapping[str, str]) -> LayerWrite | None:
        self.layer = _new_layer(self.slide, texts, self.kit)
        return self.layer

    def draw(self, layer_id: UUID) -> tuple[str, dict[str, Any]]:
        assert self.layer is not None
        return _compose(
            self.producer,
            tenant_id=self.tenant_id,
            draft_id=self.draft_id,
            slide=self.slide,
            layer=self.layer,
            layer_id=layer_id,
            kit=self.kit,
            brief=self.brief,
        )


@dataclass
class _StyledChange(_LayerChange):
    """The same of an image drawn with the brand's style, with the version it pins."""

    def __post_init__(self) -> None:
        from qualify_api.creative.image_pipeline import style_text_edit  # noqa: PLC0415

        self.styled = style_text_edit
        self.edit: style_text_edit.Edit | None = None
        try:
            self.design = style_text_edit.read_design(self.producer, self.tenant_id, self.slide)
        except Exception as exc:  # noqa: BLE001 - its style cannot be read now
            logger.warning("the style of an image is unreadable", exc_info=True)
            raise TextEditRefused(UNAVAILABLE_TEXT) from exc

    def already_says(self, texts: Mapping[str, str]) -> bool:
        return not self.styled.with_texts(self.design, self.slide.spec, texts)[1]

    def layer_for(self, texts: Mapping[str, str]) -> LayerWrite | None:
        self.edit = self.styled.new_edit(
            self.producer,
            tenant_id=self.tenant_id,
            draft_id=self.draft_id,
            slide=self.slide,
            design=self.design,
            texts=texts,
            kit=self.kit,
            brief=self.brief,
        )
        return self.edit.layer if self.edit is not None else None

    def draw(self, layer_id: UUID) -> tuple[str, dict[str, Any]]:
        assert self.edit is not None
        return self.styled.compose_edit(
            self.producer,
            tenant_id=self.tenant_id,
            draft_id=self.draft_id,
            slide=self.slide,
            edit=self.edit,
            layer_id=layer_id,
        )


def edit_text(
    producer: MediaProducer,
    brands: BrandService,
    *,
    brief_of: Callable[[UUID], ContentBrief | None],
    tenant_id: UUID,
    draft_id: UUID,
    position: int,
    layer_id: UUID,
    texts: Mapping[str, str],
    user_id: UUID,
) -> TextEditResult:
    """Put `texts` (slot → words, "" removes an optional one) on the slide at `position`,
    over the layer `layer_id` the owner was looking at. `TextEditRefused` = nothing changed."""
    if not layer_enabled(tenant_id=tenant_id):
        raise TextEditRefused(NOT_NOW_TEXT)
    with tenant_session(tenant_id) as session:
        draft = session.get(orm.ContentDraft, draft_id)
        if why := _refusal(draft, _events(session, draft_id)):
            raise TextEditRefused(why)
        slide = _slides(session, draft).get(position)
    if slide is None:
        raise TextEditRefused(NOT_NOW_TEXT)
    kit = brands.kit(tenant_id=tenant_id, brand_id=slide.brand_id)
    brief = brief_of(slide.brief_id)
    if kit is None or brief is None:
        raise TextEditRefused(NOT_NOW_TEXT)
    change = (_StyledChange if slide.styled else _LayerChange)(
        producer, tenant_id=tenant_id, draft_id=draft_id, slide=slide, kit=kit, brief=brief
    )
    if slide.leaf_id != layer_id:
        if slide.parent_id == layer_id and change.already_says(texts):
            return TextEditResult(changed=True)  # a repeated tap: it is already there
        raise TextEditRefused(CHANGED_TEXT)
    layer = change.layer_for(texts)
    if layer is None:
        return TextEditResult(changed=False)
    new_id = uuid.uuid5(_EDIT_NAMESPACE, f"{slide.leaf_id}|{layer.spec_sha256}")
    if not _RENDERS.acquire(blocking=False):
        raise TextEditRefused(BUSY_TEXT)
    try:
        hold = _hold(tenant_id=tenant_id, draft_id=draft_id, slide=slide, layer_id=new_id)
        if hold is None:
            return TextEditResult(changed=True)
        try:
            key, params = change.draw(new_id)
            return _write(
                tenant_id=tenant_id,
                draft_id=draft_id,
                user_id=user_id,
                slide=slide,
                layer=layer,
                layer_id=new_id,
                hold=hold,
                key=key,
                params=params,
            )
        except BaseException as failure:
            try:
                restored = _release(tenant_id, draft_id, slide, hold)
            except Exception:
                logger.exception("draft %s: the held publication could not be put back", draft_id)
                restored = False
            if not restored and isinstance(failure, Exception):
                # nothing that says «sigue como estaba» is true now
                raise TextEditRefused(STUCK_TEXT) from failure
            raise
    finally:
        _RENDERS.release()


# -- approving -----------------------------------------------------------------------------


def _require_seen(draft: orm.ContentDraft, assets: list[orm.ImageAsset], seen: str | None) -> None:
    if any(_held(asset.params) for asset in assets):
        raise ApprovalUnseen(HELD_TEXT)
    shown = [a for a in assets if a.version_id in (draft.active_version_id, None)]
    current = images_seen(shown)
    cover_only = seen is not None and seen.startswith(COVER_ONLY)
    # a caller that did not see every slide never approves words the owner changed
    if seen is None or cover_only:
        if any((a.params or {}).get("layer_source") == OWNER_EDIT for a in shown):
            raise ApprovalUnseen(OPEN_IT_TEXT)
    if cover_only:
        if seen != cover_seen(shown)[0]:  # another cover or slide, or no carousel now
            raise ApprovalUnseen(SEEN_CHANGED_TEXT)
    elif seen is None:
        if current:
            raise ApprovalUnseen(SEEN_CHANGED_TEXT)
    elif seen != current:
        raise ApprovalUnseen(SEEN_CHANGED_TEXT)


@contextmanager
def approval_gate(tenant_id: UUID, draft_id: UUID, seen: str | None) -> Iterator[None]:
    """Around the approval, in one transaction with the draft locked. Before: the images are
    the ones the owner saw (`images_seen`) and none is being made again. After: the events an
    edit took off the calendar come back — whichever version is approved, those still
    cancelled, untouched since, whose date has not passed, and only if nothing else was
    planned for the piece meanwhile. A passed date is never restored: the piece stays
    approved without it (founder D2)."""
    with tenant_unit_of_work(tenant_id), tenant_session(tenant_id) as session:
        events = _events(session, draft_id, lock=True)
        draft = session.get(
            orm.ContentDraft, draft_id, with_for_update=True, populate_existing=True
        )
        if draft is not None:
            _require_seen(draft, _assets(session, draft_id), seen)
        yield
        session.flush()
        draft = session.get(orm.ContentDraft, draft_id, populate_existing=True)
        if draft is None or draft.status != APPROVED:
            return
        assets = [a for a in _assets(session, draft_id) if UNSCHEDULED_KEY in (a.params or {})]
        wanted = {
            entry["id"]: entry["revision"]
            for asset in assets
            for entry in asset.params[UNSCHEDULED_KEY]
        }
        if not wanted:
            return
        now = datetime.now(UTC)
        replanned = any(
            str(e.id) not in wanted and EventStatus(e.status).occupies_post for e in events
        )
        for event in events:
            if (
                not replanned
                and wanted.get(str(event.id)) == event.revision
                and event.status == EventStatus.CANCELLED.value
                and event.scheduled_at > now
            ):
                event.status = EventStatus.SCHEDULED.value
                event.revision += 1  # a new planned execution (`rules.idempotency_key`)
                event.updated_at = now
        for asset in assets:
            asset.params = {k: v for k, v in asset.params.items() if k != UNSCHEDULED_KEY}
