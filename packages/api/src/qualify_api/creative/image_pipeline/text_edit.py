"""The owner changes the words on a piece's image (m-25017288, ADR 49 §2.3): the same base
photo, a new text layer, composed again by Remotion. No image model, no Claude call, no
creation, and Pillow only converts the PNG.

- **Same version.** A child of the current leaf layer (`source='owner_edit'`, `created_by`);
  the slide's `image_assets` row points at the new still. What the owner did not type — the
  photo reading, the layout, the data blocks, the price — comes from the parent as it is.
- **Compose first, write after.** The still is drawn and stored under the new layer's id
  (`uuid5(leaf, spec)`: a retry is the same job, the same key, the same row), then ONE
  transaction writes the layer, moves the slide, voids the approval and takes the piece off
  the calendar. A compose that fails leaves the publication exactly as it was. ADR 49 §2.4's
  queued `compose` job needs a new `creative_jobs.kind`; the owner waits for the render here.
- **The price** is the one already printed (`catalog_price_label`, what the caption says),
  never typed and never read again: a text that would leave it out is refused.
- **The owner's words are never rewritten** (founder D1): a text that does not fit comes back
  to the owner, not to Claude.
- **Approval and schedule** (ADR 49 §2.3, founder D2): an approved piece goes back to «Por
  aprobar» and its `scheduled` events are cancelled, remembered on the slide
  (`params.unscheduled_events`); approving again (`schedule_restored`) puts back the ones
  whose date has not passed.
- **Not here:** a published piece (D3 makes a new version; whether publishing it again
  consumes a creation is open), a Reel (a video), a piece without a stored base (ADR 49 §8.5),
  a change of layout.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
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
    engine_revision,
)
from qualify_creative.schemas import BrandKit, ContentBrief, CopyPayload
from qualify_shared.db.session import tenant_session, tenant_unit_of_work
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
    COMPOSE_PIPELINE,
    MAX_ATTEMPTS,
    _default_composer,
    _kind,
    compose_brand,
    compose_params,
)
from qualify_api.creative.image_pipeline.layer import layer_enabled
from qualify_api.creative.layer_store import OWNER_EDIT, append_layer, leaf_of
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
SLOT_LABELS = {"title": "Título", "subtitle": "Subtítulo", "call_phrase": "Frase de llamado"}
#: The slide's params key with the calendar events its edits took off.
UNSCHEDULED_KEY = "unscheduled_events"
#: The price provenance a recomposed slide keeps from the still it replaces.
_PRICE_KEYS = ("price_status", "brief_price_line", "catalog_price_label")
#: Fixed namespace of the edited layers' ids (never change it).
_EDIT_NAMESPACE = uuid.UUID("9a3e5c10-7f42-4a8b-8d16-2b0c4e9f7a31")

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
PHOTO_GONE_TEXT = "Ya no tenemos la foto de esta imagen, así que no podemos cambiar su texto."
UNAVAILABLE_TEXT = (
    "No pudimos rehacer la imagen ahora. Tu publicación sigue como estaba. "
    "Inténtalo de nuevo en unos minutos."
)
DOES_NOT_FIT_TEXT = "El texto no cabe en la imagen. Escríbelo más corto."
PRICE_DOES_NOT_FIT_TEXT = "Con ese texto el precio no cabe en la imagen. Escríbelo más corto."
_PRICE_PROBLEM = "no escribas precios ni cifras de dinero; el precio sale de tu catálogo."
_FREE_TEXT_PROBLEMS = {
    "currency": _PRICE_PROBLEM,
    "price figure": _PRICE_PROBLEM,
    "phone number": "no escribas teléfonos.",
    "hour": "no escribas horas.",
    "hashtag": "no uses etiquetas con #.",
    "emoji": "no uses emoticones.",
    "sustained capitals": "no escribas palabras enteras en mayúsculas.",
}


class TextEditRefused(ValueError):
    """The change is not made; the message is what the owner reads."""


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
    base_key: str
    base_sha256: str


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
    """The active version's composed stills whose layer and base photo are both at hand."""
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
        if asset.media_type != "image" or params.get("composer") != COMPOSE_PIPELINE:
            continue
        leaf = leaf_of(session, version_id=version.id, position=asset.position)
        if leaf is None or leaf.layout_version != LAYOUT_VERSION:
            continue
        sha = str(params.get("base_sha256") or "")
        if leaf.base_asset_id is not None:
            base = session.get(orm.PieceBasePhoto, leaf.base_asset_id)
            key = base.object_key if base is not None and base.state == "stored" else None
        else:  # «Usar mi foto»: the owner's own photo
            key = str(params.get("own_photo_key") or "") or None
        if not key or not sha:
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
            base_key=key,
            base_sha256=sha,
        )
    return out


def _needs_title(spec: Mapping[str, Any]) -> bool:
    layout = str(spec.get("layout_id"))
    if layout in TITLED_LAYOUTS:
        return True
    return layout == LayoutId.INFO_CARD and len(spec.get("info_blocks") or ()) != 1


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
        # what the layer already says can always be kept
        out.append(
            TextSlot(
                name=name,
                label=SLOT_LABELS[name],
                value=value,
                max_chars=max(limit[0], len(value)),
                required=name == "title" and _needs_title(spec),
            )
        )
    return tuple(out)


def text_slides(brands: BrandService, *, tenant_id: UUID, draft_id: UUID) -> tuple[TextSlide, ...]:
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
    return tuple(
        TextSlide(position=position, layer_id=slide.leaf_id, slots=slots)
        for position, slide in sorted(found.items())
        if (slots := _slots(slide.spec, kit.typeface))
    )


# -- the new layer -------------------------------------------------------------------------


def _with_texts(spec: Mapping[str, Any], texts: Mapping[str, str]) -> dict[str, Any]:
    new = dict(spec)
    for name in SLOTS:
        if name in texts:
            new[name] = " ".join(str(texts[name] or "").split()) or None
    if new.get("title") != spec.get("title"):
        new["accent_word"] = None  # the accent was chosen for the words that were there
    return new


def _text_problems(new: Mapping[str, Any], old: Mapping[str, Any], kit: BrandKit) -> list[str]:
    """Why the owner's words cannot go on the image, in the owner's words. Only what changed
    is judged on its own; the brand's forbidden words are checked over all of them."""
    offered = {slot.name: slot for slot in _slots(old, kit.typeface)}
    problems: list[str] = []
    for name in SLOTS:
        text = new.get(name)
        if text == old.get(name):
            continue
        label = SLOT_LABELS[name]
        slot = offered.get(name)
        if slot is None:
            problems.append(f"{label}: este diseño no lo lleva.")
            continue
        if text is None:
            if slot.required:
                problems.append(f"{label}: este diseño lo necesita, no puede quedar vacío.")
            continue
        limit = (
            title_limit(str(old["layout_id"]), str(old["format"]), kit.typeface)
            if name == "title"
            else catalog()["layouts"][old["layout_id"]]["slots"][name][old["format"]]
        )
        if len(text) > limit[0]:
            problems.append(f"{label}: admite como máximo {limit[0]} caracteres.")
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
    if (
        new.get("layout_id") == "band"
        and new.get("format") == "1:1"
        and new.get("subtitle")
        and new.get("call_phrase")
    ):
        problems.append("En este diseño cabe el subtítulo o la frase de llamado, no los dos.")
    written = CopyPayload(
        hook="",
        caption="\n".join(str(new.get(n) or "") for n in ("title", "subtitle")),
        cta=str(new.get("call_phrase") or ""),
    )
    for failure in check_hard_rules(written, kit):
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
    except Exception as exc:  # noqa: BLE001 - gone or unreadable: nothing to compose over
        logger.warning("base photo unreadable: %s", type(exc).__name__)
        raise TextEditRefused(PHOTO_GONE_TEXT) from exc
    if hashlib.sha256(photo).hexdigest() != slide.base_sha256:
        raise TextEditRefused(PHOTO_GONE_TEXT)
    return photo


def _draw(
    composer: Callable[[LayerComposeRequest, Callable[[str], bytes]], ComposedStill],
    request: LayerComposeRequest,
    read_media: Callable[[str], bytes],
) -> tuple[ComposedStill, int]:
    """The still and the attempt that made it. A render that ran and failed is tried again
    as a new job; a refusal and an unreachable service go straight back to the owner."""
    for attempt in range(MAX_ATTEMPTS):
        try:
            return composer(replace(request, attempt=attempt), read_media), attempt
        except Exception as exc:  # noqa: BLE001 - classified right here
            kind = _kind(exc)
            logger.warning("recompose failed (%s): %s", kind, type(exc).__name__)
            if kind == "refused":
                price = getattr(exc, "slot", "") == "price"
                raise TextEditRefused(
                    PRICE_DOES_NOT_FIT_TEXT if price else DOES_NOT_FIT_TEXT
                ) from exc
            if kind != "transient":
                raise TextEditRefused(UNAVAILABLE_TEXT) from exc
    raise TextEditRefused(UNAVAILABLE_TEXT)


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

    composer = getattr(producer, "_layer_composer", None) or _default_composer(producer)
    still, attempt = _draw(composer, request, read_media)
    dropped = [str(s) for s in still.report.get("dropped_slots") or ()]
    lost = set(dropped) - set(slide.params.get("compose_dropped_slots") or ())
    if "price" in dropped:
        raise TextEditRefused(PRICE_DOES_NOT_FIT_TEXT)
    if any(layer.spec.get(name) and name in lost for name in SLOTS):
        raise TextEditRefused(DOES_NOT_FIT_TEXT)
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
        "attempt": attempt,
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


def _write(
    *,
    tenant_id: UUID,
    draft_id: UUID,
    user_id: UUID,
    slide: _Slide,
    layer: LayerWrite,
    layer_id: UUID,
    key: str,
    params: dict[str, Any],
) -> TextEditResult:
    with tenant_session(tenant_id) as session:
        events = _events(session, draft_id, lock=True)  # the calendar claim's lock order
        draft = session.get(orm.ContentDraft, draft_id, with_for_update=True)
        if why := _refusal(draft, events):
            raise TextEditRefused(why)
        if draft.active_version_id != slide.version_id:
            raise TextEditRefused(CHANGED_TEXT)
        leaf = leaf_of(session, version_id=slide.version_id, position=slide.position)
        if leaf is not None and leaf.id == layer_id:
            return TextEditResult(changed=True)  # the same change, already written
        if leaf is None or leaf.id != slide.leaf_id:
            raise TextEditRefused(CHANGED_TEXT)
        append_layer(
            session,
            parent=leaf,
            layer=layer,
            source=OWNER_EDIT,
            created_by=user_id,
            layer_id=layer_id,
        )
        asset = session.get(orm.ImageAsset, slide.asset_id, with_for_update=True)
        removed = _unschedule(events)
        # read under the lock: an approval since the compose may have used the list
        remembered = [*((asset.params or {}).get(UNSCHEDULED_KEY) or ()), *removed]
        params = {k: v for k, v in params.items() if k != UNSCHEDULED_KEY}
        if remembered:
            params[UNSCHEDULED_KEY] = remembered
        if draft.preview_key == asset.object_key:
            draft.preview_key = key
        asset.object_key = asset.media_url = key
        asset.content_type = JPEG
        asset.params = params
        asset.updated_at = datetime.now(UTC)
        voided = draft.status == APPROVED
        draft.status = apply_transition(draft.status, DraftTrigger.EDIT)
        if voided:
            draft.approved_revision = None
            draft.approved_by = None
            draft.approved_at = None
    return TextEditResult(changed=True, approval_voided=voided, unscheduled=len(removed))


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
    if slide.leaf_id != layer_id:
        wanted = _with_texts(slide.spec, texts)
        if slide.parent_id == layer_id and all(wanted.get(n) == slide.spec.get(n) for n in SLOTS):
            return TextEditResult(changed=True)  # a repeated tap: it is already there
        raise TextEditRefused(CHANGED_TEXT)
    layer = _new_layer(slide, texts, kit)
    if layer is None:
        return TextEditResult(changed=False)
    new_id = uuid.uuid5(_EDIT_NAMESPACE, f"{slide.leaf_id}|{layer.spec_sha256}")
    key, params = _compose(
        producer,
        tenant_id=tenant_id,
        draft_id=draft_id,
        slide=slide,
        layer=layer,
        layer_id=new_id,
        kit=kit,
        brief=brief,
    )
    return _write(
        tenant_id=tenant_id,
        draft_id=draft_id,
        user_id=user_id,
        slide=slide,
        layer=layer,
        layer_id=new_id,
        key=key,
        params=params,
    )


# -- approving again -----------------------------------------------------------------------


@contextmanager
def schedule_restored(tenant_id: UUID, draft_id: UUID) -> Iterator[None]:
    """Around the approval, in one transaction: once the piece is approved, the events an
    edit took off the calendar come back — those still cancelled, untouched since, whose
    date has not passed, and only if nothing else was planned for the piece meanwhile. A
    passed date is never restored: the piece stays approved without it (founder D2)."""
    with tenant_unit_of_work(tenant_id), tenant_session(tenant_id) as session:
        events = _events(session, draft_id, lock=True)
        yield
        session.flush()
        draft = session.get(orm.ContentDraft, draft_id, populate_existing=True)
        if draft is None or draft.status != APPROVED:
            return
        assets = [
            asset
            for asset in session.scalars(
                select(orm.ImageAsset).where(
                    orm.ImageAsset.draft_id == draft_id,
                    orm.ImageAsset.version_id == draft.active_version_id,
                )
            )
            if UNSCHEDULED_KEY in (asset.params or {})
        ]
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
