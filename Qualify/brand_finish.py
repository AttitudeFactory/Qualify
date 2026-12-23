"""Saving the whole Brand Kit (§ request 2026-10-01: "que se guarde todo lo que falta al
terminar el brandkit").

Finishing a wizard, or "Guardar cambios" in the editor, used to save only the kit form
(`creative_provider.save_kit`) and leave the rest in the session. Now one save keeps:

- the kit form, which also adopts the voice (`VoiceProfileService.adopt_from_kit`);
- the brandboard — each logo version, every element added with the "+" and a standalone
  logo — uploaded to R2 under the tenant's prefix and recorded with its label and
  context (`brand_kit_store.BrandKitStore.replace_assets`), the main one becoming
  `brand_kits.logo_asset_key` so it reaches the flyers;
- the wizards' answers: the logo brief, the connect flow's (network, user, account kind,
  Google Maps, rubro, location, hashtags) and the account as read with its metrics.

The save is awaited before the wizard moves on: a failure stays on screen
(`CreativeState.kit_error`) instead of being lost behind a redirect.

`load_saved` is the way back: the stored brandboard (with a short-lived view URL per R2
file) and the documents, merged into the session by the states that show them."""

from __future__ import annotations

import asyncio
import io
import logging
import mimetypes
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.creative.brand_kit_store import (
    EXTRA,
    FONT,
    LOGO,
    LOGO_VERSION,
    BrandAsset,
    BrandKitDetails,
    BrandKitStore,
    brand_asset_prefix,
)
from qualify_api.referentes.discovery_seed import NICHE_LABELS
from sqlalchemy.exc import SQLAlchemyError

from . import brand_style_auto
from .auth_state import AuthState, brand_tenant_id, reload_business_logo
from .brand_minimal_vm import MINIMAL_FLOW as _MINIMAL_FLOW
from .connections_provider import acting_user_id
from .creative_provider import brand_readiness, default_brand_id, save_kit
from .creative_vm import KitFormVM, perks_for_save
from .process_token import PROCESS
from .r2_media import is_r2_key, issue_view_path
from .tenant import tenant_uuid
from .upload_names import safe_upload_name

logger = logging.getLogger(__name__)

_SAVED = "Tu marca quedó guardada."
_NO_SESSION = "Tu sesión se cerró. Vuelve a entrar para seguir."
_KIT_FAILED = "No pudimos guardar tu marca. Inténtalo de nuevo."
_FILES_FAILED = (
    "Guardamos tu marca, pero no los archivos de tu logo y tus elementos. "
    "Inténtalo de nuevo en un momento."
)
#: An R2 object key keeps ASCII only — on top of `safe_upload_name` (basename, no
#: separators), which every upload handler shares (PR #100 review).
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass
class StagedFile:
    kind: str
    slot: str
    key: str  # a local upload key (`uploads/<tenant>/…`) or an R2 key (`t/<tenant>/…`)
    name: str
    label: str = ""
    context: str = ""
    position: int = 0


@dataclass
class KitSnapshot:
    """Everything a save needs, copied out of the states under their lock."""

    form: KitFormVM
    files: list[StagedFile] = field(default_factory=list)
    #: None = this screen did not touch that document; it keeps what is stored.
    logo_brief: dict[str, Any] | None = None
    connect: dict[str, Any] | None = None
    profile: dict[str, Any] | None = None
    #: «Lo que ofrece tu negocio»: None = this save did not edit them and the stored list
    #: stays; a tuple (even empty) replaces it. Only that section's «Guardar» sets it.
    business_perks: tuple[str, ...] | None = None
    #: Keys of `connect` this save does not own: the stored values stay
    #: (`BrandKitStore.save_details(keep=…)`). Tu marca's sections leave `RUBRO_KEYS` to
    #: «Tu rubro y tus etiquetas» (m-25029206); a wizard's save owns them all.
    connect_keep: tuple[str, ...] = ()


#: `connect`'s keys «Tu rubro y tus etiquetas» owns once the kit exists (m-25029206).
RUBRO_KEYS = ("rubro_text", "hashtags")


class FilesNotSaved(RuntimeError):
    """The kit was saved; the brandboard's files could not be (R2 or their record)."""


# ---------------------------------------------------------------------------------------
# Off the event loop


def _r2_gate() -> Any:
    from qualify_shared.objects.config import R2Settings
    from qualify_shared.objects.gate import ObjectGate
    from qualify_shared.objects.s3 import R2ObjectStore

    return ObjectGate(R2ObjectStore(R2Settings.from_env()))


def _upload(gate: Any, tenant_id: UUID, prefix: str, file: StagedFile, upload_dir: Path) -> str:
    """A staged file into the brand's own R2 folder (`prefix`); returns its key there. A
    Brand Kit object already there is kept as it is.

    CM-9 (m-24957283): a staged file is an owner upload in R2 (`t/{tenant}/uploads/…`),
    an old local file on the volume, or one the one-time copy moved (key map). Either way
    it is COPIED to a fresh key under `prefix` — the bucket lock allows that, a new key —
    so the Brand Kit keeps its per-brand folder and stays behind `/r2media` tokens."""
    from qualify_api.creative.media import owned_by  # noqa: PLC0415
    from qualify_api.creative.owner_uploads import (  # noqa: PLC0415
        moved_or_none,
        served_upload_tenant,
    )

    source = file.key
    data: bytes | None = None
    if is_r2_key(source):
        if served_upload_tenant(source) != tenant_id:
            return source  # already a Brand Kit object (or not an upload of this tenant)
    else:
        try:
            data = (upload_dir / source).read_bytes()
        except FileNotFoundError:
            moved = moved_or_none(source) if owned_by(tenant_id, source) else None
            if moved is None:
                raise
            source = moved
    if data is None:
        stream = gate.open_object(tenant_id, source)
        try:
            data = stream.read()
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                close()
    name = _SAFE_NAME.sub("_", safe_upload_name(file.name or Path(file.key).name))[-80:]
    folder = file.kind if not file.slot else f"{file.kind}/{file.slot}"
    object_key = f"{prefix}{folder}/{uuid4().hex}_{name}"
    gate.put_media(tenant_id, object_key, io.BytesIO(data), content_type_of(name))
    return object_key


#: Font files by suffix — `mimetypes` knows none of them on Windows (measured
#: 2026-10-05: `guess_type("a.ttf")` → None), and a font should not sit in R2 labelled
#: as a generic octet-stream when its type is known.
FONT_CONTENT_TYPES = {
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}


def content_type_of(name: str, default: str = "application/octet-stream") -> str:
    """The content type a brandboard file is stored and served with."""
    suffix = Path(name).suffix.lower()
    return FONT_CONTENT_TYPES.get(suffix) or mimetypes.guess_type(name)[0] or default


def persist_brand_kit(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    snapshot: KitSnapshot,
    *,
    upload_dir: Path,
    store: BrandKitStore | None = None,
    gate: Any = None,
    adopt_voice: bool = True,
) -> dict[str, str]:
    """The kit form first (it is what generation needs), then the documents, then the
    brandboard's files — last, so an R2 failure (or no R2 configured in development)
    never loses the answers or the wizard's progress (§ 2026-10-02). Returns
    `{local key: R2 key}` for what it uploaded, so the session can stop holding the
    local key and the next save does not upload it again. Raises `FilesNotSaved` when
    only the files failed."""
    save_kit(
        tenant_id,
        brand_id,
        user_id,
        snapshot.form,
        adopt_voice=adopt_voice,
        business_perks=snapshot.business_perks,
    )
    store = store or BrandKitStore()
    documents = {
        name: document
        for name, document in (
            ("logo_brief", snapshot.logo_brief),
            ("connect", snapshot.connect),
            ("profile", snapshot.profile),
        )
        if document is not None
    }
    if documents:
        keep = {"connect": snapshot.connect_keep} if snapshot.connect_keep else None
        store.save_details(
            tenant_id=tenant_id,
            brand_id=brand_id,
            user_id=user_id,
            documents=documents,
            **({"keep": keep} if keep else {}),
        )
    uploaded: dict[str, str] = {}
    try:
        prefix = brand_asset_prefix(tenant_id, brand_id)
        gate = gate if gate is not None else (_r2_gate() if _needs_upload(snapshot) else None)
        assets: list[BrandAsset] = []
        for f in snapshot.files:
            object_key = _upload(gate, tenant_id, prefix, f, upload_dir)
            if object_key != f.key:
                uploaded[f.key] = object_key
            assets.append(
                BrandAsset(
                    kind=f.kind,
                    slot=f.slot,
                    object_key=object_key,
                    filename=f.name,
                    content_type=content_type_of(f.name, ""),
                    label=f.label.strip(),
                    context=f.context.strip(),
                    position=f.position,
                )
            )
        store.replace_assets(tenant_id=tenant_id, brand_id=brand_id, assets=assets)
    except Exception as exc:
        logger.warning("brand kit files not saved: %s", type(exc).__name__)
        raise FilesNotSaved(str(exc)) from exc
    return uploaded


def _needs_upload(snapshot: KitSnapshot) -> bool:
    from qualify_api.creative.owner_uploads import served_upload_tenant  # noqa: PLC0415

    # an owner upload in R2 (CM-9) still has to be copied into the brand's folder
    return any(
        not is_r2_key(f.key) or served_upload_tenant(f.key) is not None for f in snapshot.files
    )


@dataclass
class SavedBrandKit:
    files: list[StagedFile]
    #: R2 key → `/r2media/<token>` (an hour) for showing it; "" when one cannot be issued.
    views: dict[str, str]
    details: BrandKitDetails


def load_saved(
    tenant_id: UUID, brand_id: UUID, *, store: BrandKitStore | None = None
) -> SavedBrandKit:
    store = store or BrandKitStore()
    assets = store.list_assets(tenant_id=tenant_id, brand_id=brand_id)
    views: dict[str, str] = {}
    for asset in assets:
        try:
            views[asset.object_key] = issue_view_path(
                tenant_id,
                asset.object_key,
                "font" if asset.kind == FONT else "image",
                asset.content_type or None,
            )
        except Exception as exc:  # Redis down: the file still loads, without a preview
            logger.warning("brand asset view not issued: %s", type(exc).__name__)
            views[asset.object_key] = ""
    files = [
        StagedFile(
            kind=a.kind,
            slot=a.slot,
            key=a.object_key,
            name=a.filename,
            label=a.label,
            context=a.context,
            position=a.position,
        )
        for a in assets
    ]
    return SavedBrandKit(
        files=files,
        views=views,
        details=store.load_details(tenant_id=tenant_id, brand_id=brand_id),
    )


# ---------------------------------------------------------------------------------------
# From the states


async def session_ids(state: Any) -> tuple[UUID, UUID, UUID] | None:
    """(tenant, brand, acting user) for the session; `state` is a background handler's
    state, NOT under its lock."""
    async with state:
        auth = await state.get_state(AuthState)
        session_tenant_id = brand_tenant_id(auth)
    tenant_id = tenant_uuid(session_tenant_id) if session_tenant_id else None
    if tenant_id is None:
        return None
    try:
        brand_id = await asyncio.to_thread(default_brand_id, tenant_id)
        user_id = await asyncio.to_thread(acting_user_id, tenant_id)
    except SQLAlchemyError as exc:
        logger.warning("brand not resolved: %s %s", type(exc).__name__, tenant_id)
        return None
    if brand_id is None or user_id is None:
        return None
    return tenant_id, brand_id, user_id


def hashtags_document(pills: list[dict[str, str]]) -> list[dict[str, str]]:
    """`connect.hashtags` as it is stored: the pills of Tu rubro, each as it is on screen
    (`{"tag", "origin", "reason", "model"}`, `creative_wizard_pages.add_pills`). The one
    shape the wizard's finish and «Tu rubro» in Tu marca (m-25029206) both write."""
    return [dict(item) for item in pills]


def save_rubro(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    rubro_text: str,
    pills: list[dict[str, str]],
    *,
    sector: str = "",
    store: BrandKitStore | None = None,
) -> None:
    """«Tu rubro» in Tu marca (m-25029206): ONLY `connect.rubro_text`,
    `connect.hashtags` and — once chosen there (Deivid, 2026-11-27) — the category
    `connect.sector`, the same key the connect flow writes, are written; the rest of
    `connect` and the whole kit stay as they are (`BrandKitStore.update_document_keys`).
    No search, no AI call: the stored referentes and the searches already run are left
    alone. An unknown category is never written."""
    values: dict[str, Any] = {"rubro_text": rubro_text, "hashtags": hashtags_document(pills)}
    if sector in NICHE_LABELS:
        values["sector"] = sector
    (store or BrandKitStore()).update_document_keys(
        tenant_id=tenant_id,
        brand_id=brand_id,
        user_id=user_id,
        document="connect",
        values=values,
    )


def load_rubro(tenant_id: UUID, brand_id: UUID) -> tuple[str, list[dict[str, str]]]:
    """The rubro and its pills as stored now — what Tu marca shows on every visit, so a
    session loaded earlier (another tab or phone) never shows old ones (m-25029206)."""
    connect = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=brand_id).connect
    pills = [
        {str(k): str(v) for k, v in item.items()}
        for item in connect.get("hashtags") or []
        if isinstance(item, dict)
    ]
    return str(connect.get("rubro_text") or ""), pills


def _connect_document(
    connect: Any, progress: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """The connect flow's answers; with `progress` (§ 2026-10-02) the wizard's position
    rides along under its own key, written even before there is any answer."""
    answers: dict[str, Any] = {
        "network": connect.network,
        "username": connect.username,
        "account_kind": connect.account_kind,
        "has_maps": connect.has_maps,
        "sector": connect.sector,
        "rubro_text": connect.rubro_text,
        "country_code": connect.country_code,
        "city": connect.city,
        "hashtags": hashtags_document(connect.rubro_hashtags),
        # § request 2026-10-05: the Brand Kit editor's "Guardar voz" — until it is True,
        # Tu voz y tono is the first thing the editor shows
        "voice_configured": connect.voice_configured,
    }
    if progress is not None:
        return {**answers, PROGRESS_KEY: progress}
    return answers if any(answers.values()) else None


def _profile_document(connect: Any) -> dict[str, Any] | None:
    if not connect.profile_username:
        return None
    return {
        "username": connect.profile_username,
        "fullname": connect.profile_fullname,
        "bio": connect.profile_bio,
        "category": connect.profile_category,
        "followers": connect.profile_followers,
        "followers_count": connect.profile_followers_count,
        "pic": connect.profile_pic,
        # m-24852537: the copy kept in R2 survives every save of the wizard
        **(
            {
                "pic_key": connect.profile_pic_key,
                "pic_content_type": connect.profile_pic_content_type,
            }
            if getattr(connect, "profile_pic_key", "")
            else {}
        ),
        "metrics": [
            {"label": label, "hint": hint, "suffix": suffix, "decimals": decimals, "target": target}
            for label, hint, suffix, decimals, target in zip(
                connect.metric_labels,
                connect.metric_hints,
                connect.metric_suffixes,
                connect.metric_decimals,
                connect.metric_targets,
                strict=False,
            )
        ],
    }


#: The wizard's position inside the `connect` document (§ request 2026-10-02: "lo puede
#: dejar a la mitad pero se guarda lo hecho en la db"). No migration: a JSONB key.
PROGRESS_KEY = "progress"
CONNECT_FLOW = "connect"
MANUAL_FLOW = "manual"
#: «Tu marca» in five steps (m-24848529): the one mandatory path since 2026-10-23.
MINIMAL_FLOW = _MINIMAL_FLOW
#: m-24848529: a kit left halfway in ANY flow — the five steps, or a draft from the old
#: manual or connect flow — resumes on /brand, where the five steps map an old position
#: to the step that holds the same data (`brand_minimal_vm.step_from_progress`).
MINIMAL_ROUTE = "/brand"
_FLOW_ROUTES = {
    CONNECT_FLOW: MINIMAL_ROUTE,
    MANUAL_FLOW: MINIMAL_ROUTE,
    MINIMAL_FLOW: MINIMAL_ROUTE,
}


@dataclass(frozen=True)
class KitStatus:
    """Where a brand's kit stands: finished, or a wizard left halfway (`progress`)."""

    completed: bool
    progress: dict[str, Any] | None

    @property
    def resume_route(self) -> str | None:
        """The wizard to go back to when it was left halfway; None otherwise."""
        if self.completed or not self.progress:
            return None
        return _FLOW_ROUTES.get(str(self.progress.get("flow", "")))


def kit_status(tenant_id: UUID, brand_id: UUID) -> KitStatus:
    """A kit row plus no unfinished progress = finished. A kit saved before progress was
    recorded has no `progress` key and counts as finished, as it always did."""
    from .creative_provider import load_kit_form

    form = load_kit_form(tenant_id, brand_id)
    details = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=brand_id)
    raw = (details.connect or {}).get(PROGRESS_KEY)
    progress = raw if isinstance(raw, dict) else None
    unfinished = progress is not None and progress.get("completed") is False
    return KitStatus(completed=form is not None and not unfinished, progress=progress)


def kit_voice_configured(tenant_id: UUID, brand_id: UUID) -> bool:
    """Tu voz y tono counts as configured by the same test the Brand Kit editor uses to
    open on it (`brand_kit_editor.needs_voice`): saved there, or the tone moved off its
    defaults, or a cloned voice — any one is enough (§ request 2026-10-06, the
    generator's flag)."""
    from qualify_api.creative.voice_clone import VoiceCloneService

    from .creative_provider import load_kit_form
    from .creative_state import TONE_DEFAULT

    details = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=brand_id)
    if (details.connect or {}).get("voice_configured"):
        return True
    form = load_kit_form(tenant_id, brand_id)
    if form is not None and any(
        value != TONE_DEFAULT
        for value in (
            form.tone_formal_casual,
            form.tone_sober_enthusiastic,
            form.tone_technical_plain,
            form.tone_brief_elaborate,
        )
    ):
        return True
    return VoiceCloneService().current(tenant_id=tenant_id, brand_id=brand_id) is not None


def tenant_kit_status(tenant_id: UUID) -> KitStatus:
    """`kit_status` of the tenant's brand (the eldest, like every Brand Kit screen)."""
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        return KitStatus(completed=False, progress=None)
    return kit_status(tenant_id, brand_id)


async def _flow_step(state: Any, flow: str) -> int | str:
    """The cursor of `flow` (caller holds the lock): a position in the old flows, a step
    NAME in the five-step one (m-24848529 — stored by name so a reorder never misplaces
    an owner)."""
    from .creative_wizard_pages import BrandConnectState, BrandWizardState

    if flow == MINIMAL_FLOW:
        from .brand_minimal import BrandMinimalState

        return (await state.get_state(BrandMinimalState)).step
    if flow == CONNECT_FLOW:
        return (await state.get_state(BrandConnectState)).step
    return (await state.get_state(BrandWizardState)).step


async def _progress_document(state: Any, flow: str, *, completed: bool) -> dict[str, Any]:
    """The wizard's position (caller holds the lock)."""
    from .creative_wizard_pages import BrandConnectState

    connect = await state.get_state(BrandConnectState)
    return {
        "flow": flow,
        "step": await _flow_step(state, flow),
        "completed": completed,
        "started_without_socials": connect.started_without_socials,
        "rubro_asked": connect.rubro_asked,
        "logo_from_profile": connect.logo_from_profile,
        "profile_pic_is_real": connect.profile_pic_is_real,
    }


async def snapshot_states(
    state: Any, progress: dict[str, Any] | None = None, *, with_perks: bool = False
) -> KitSnapshot:
    """Copy the kit out of `CreativeState`, `BrandWizardState` and `BrandConnectState`
    (under `state`'s lock — the caller holds it). `progress` rides in `connect`.
    `with_perks` carries «Lo que ofrece tu negocio» too — only its own section's save
    does, so no other save can wipe a list it never loaded."""
    from .creative_state import CreativeState
    from .creative_wizard_pages import (
        FONT_SLOTS,
        LOGO_VERSIONS,
        BrandConnectState,
        BrandWizardState,
    )

    creative = await state.get_state(CreativeState)
    wizard = await state.get_state(BrandWizardState)
    connect = await state.get_state(BrandConnectState)
    files: list[StagedFile] = []
    if wizard.logo_key:
        files.append(StagedFile(LOGO, "", wizard.logo_key, wizard.logo_name))
    for position, (version, _name, _blurb) in enumerate(LOGO_VERSIONS):
        key = wizard.logo_versions.get(version, "")
        if key:
            files.append(
                StagedFile(
                    LOGO_VERSION,
                    version,
                    key,
                    Path(key).name.split("_", 1)[-1],
                    context=wizard.logo_version_context.get(version, ""),
                    position=position,
                )
            )
    for position, (slot, _name, _blurb) in enumerate(FONT_SLOTS):
        key = wizard.font_files.get(slot, "")
        if key:
            files.append(
                StagedFile(FONT, slot, key, Path(key).name.split("_", 1)[-1], position=position)
            )
    for position, extra in enumerate(wizard.brand_extras):
        files.append(
            StagedFile(
                EXTRA,
                extra["id"],
                extra["key"],
                extra.get("name", ""),
                label=extra.get("label", ""),
                context=extra.get("context", ""),
                position=position,
            )
        )
    brief = {
        "style": wizard.logo_brief_1,
        "feeling": wizard.logo_brief_2,
        "references": wizard.logo_brief_3,
    }
    connect_document = _connect_document(connect, progress)
    connect_keep: tuple[str, ...] = ()
    if progress is None:
        # Tu marca (no wizard flow): the rubro and its etiquetas are «Tu rubro y tus
        # etiquetas»'s alone — a session loaded before they changed elsewhere must not
        # write its old copy back (m-25029206). A wizard's save writes them, as always.
        connect_keep = RUBRO_KEYS
        if connect_document is not None:
            connect_document = {k: v for k, v in connect_document.items() if k not in RUBRO_KEYS}
    snapshot = KitSnapshot(
        form=creative._kit_form(),
        files=files,
        logo_brief=brief if any(v.strip() for v in brief.values()) else None,
        connect=connect_document,
        profile=_profile_document(connect),
        business_perks=perks_for_save(creative.kit_business_perks) if with_perks else None,
        connect_keep=connect_keep,
    )
    return snapshot


def _view_for(tenant_id: UUID, r2_key: str, local_key: str) -> str:
    """A preview path for a file just moved to R2: a short-lived `/r2media` token, or the
    local copy it came from (still on disk) when one cannot be issued."""
    try:
        return issue_view_path(tenant_id, r2_key, "image", content_type_of(r2_key, ""))
    except Exception as exc:  # Redis down: the local copy still shows
        logger.warning("brand asset view not issued: %s", type(exc).__name__)
        return f"/_upload/{local_key}"


async def _adopt_uploaded(state: Any, tenant_id: UUID, uploaded: dict[str, str]) -> None:
    """Swap each staged local key for its R2 key in `BrandWizardState` (caller holds the
    lock), so the next save does not upload the same file again."""
    if not uploaded:
        return
    from .creative_wizard_pages import BrandWizardState

    wizard = await state.get_state(BrandWizardState)
    views = dict(wizard.asset_views)
    for local, remote in uploaded.items():
        views[remote] = _view_for(tenant_id, remote, local)
    wizard.asset_views = views
    if wizard.logo_key in uploaded:
        wizard.logo_key = uploaded[wizard.logo_key]
    wizard.logo_versions = {
        version: uploaded.get(key, key) for version, key in wizard.logo_versions.items()
    }
    wizard.photo_logo_key = uploaded.get(wizard.photo_logo_key, wizard.photo_logo_key)
    wizard.brand_extras = [
        {**extra, "key": uploaded.get(extra["key"], extra["key"])} for extra in wizard.brand_extras
    ]
    wizard.font_files = {slot: uploaded.get(key, key) for slot, key in wizard.font_files.items()}


async def save_progress(state: Any, flow: str) -> None:
    """Save-as-you-go (§ request 2026-10-02): the half-written kit, the answers and the
    wizard's position, each time the step changes. Quiet — no banner; a failure is
    logged and the next step tries again. One at a time per session (if the step moved
    while saving, it saves again); never while the final save runs; never for a
    "Crear uno nuevo" replacement, which still only replaces the kit when finished."""
    from .creative_state import CreativeState
    from .creative_wizard_pages import BrandConnectState, BrandWizardState

    async with state:
        wizard = await state.get_state(BrandWizardState)
        creative = await state.get_state(CreativeState)
        connect = await state.get_state(BrandConnectState)
        if (creative.kit_saving and creative._kit_saving_process == PROCESS) or (
            wizard._progress_saving and wizard._progress_process == PROCESS
        ):
            return  # only a LIVE flag (this process) is a save in progress
        # Until the page's loads have put the stored kit, brandboard and answers in the
        # session, a save would overwrite them with an empty one: wait for the next step.
        loaded = creative._kit_draft_loaded and wizard._assets_loaded
        if flow in (CONNECT_FLOW, MINIMAL_FLOW):
            loaded = loaded and connect._details_loaded
        if not loaded:
            return
        wizard._progress_saving, wizard._progress_process = True, PROCESS
    try:
        ids = await session_ids(state)
        if ids is None:
            return
        try:
            status = await asyncio.to_thread(kit_status, ids[0], ids[1])
        except SQLAlchemyError:
            return
        if status.completed:
            # A finished kit is only rewritten by a finish (or the editor): walking a
            # wizard over it must not turn it back into a half-written one.
            return
        saved_step: int | str | None = None
        while True:
            async with state:
                step = await _flow_step(state, flow)
                if step == saved_step:
                    return
                progress = await _progress_document(state, flow, completed=False)
                snapshot = await snapshot_states(state, progress)
            try:
                uploaded = await asyncio.to_thread(
                    persist_brand_kit,
                    *ids,
                    snapshot,
                    upload_dir=rx.get_upload_dir(),
                    adopt_voice=False,
                )
            except FilesNotSaved:
                uploaded = {}  # the answers and the step are saved; files retry next step
            except Exception as exc:
                logger.warning("brand kit progress not saved: %s", type(exc).__name__)
                return
            async with state:
                await _adopt_uploaded(state, ids[0], uploaded)
                # m-24976899: the logo may have changed — the sidebar reads it again
                # on its next mount.
                (await state.get_state(AuthState))._logo_fetched_at = 0.0
            saved_step = step
    finally:
        async with state:
            wizard = await state.get_state(BrandWizardState)
            wizard._progress_saving = False


async def save_brand_kit(
    state: Any,
    flow: str | None = None,
    *,
    with_perks: bool = False,
    on_styles: Callable[[], None] | None = None,
) -> bool:
    """Save everything from a background handler's `state`; True on success. The outcome
    lands in `CreativeState.kit_notice` / `kit_error`, and `kit_saving` drives the
    buttons' spinner. A wizard passes its `flow`: the kit is then marked finished
    (`progress.completed`, § 2026-10-02). `with_perks`: «Lo que ofrece tu negocio» is
    written too (its own section in `/brand/kit`); every other save leaves it alone.
    `on_styles`: called when this save started the first round of styles (m-25042552)."""
    from .creative_state import CreativeState

    async with state:
        creative = await state.get_state(CreativeState)
        if creative.kit_saving and creative._kit_saving_process == PROCESS:
            return False
        creative.kit_saving, creative._kit_saving_process = True, PROCESS
        creative.kit_error = ""
        creative.kit_notice = ""
    try:
        saved, ids = await _write_kit(state, flow, with_perks, on_styles=on_styles)
    except BaseException:
        # an unexpected error or a cancellation must not leave «Guardar» spinning
        async with state:
            creative = await state.get_state(CreativeState)
            if creative.kit_saving and creative._kit_saving_process == PROCESS:
                creative.kit_saving = False
        raise
    if not saved:
        return False
    # the flag is long released: what follows is not covered by the release above
    if ids is not None:
        # m-24976899: the sidebar's logo follows a saved Tu marca right away.
        await reload_business_logo(state, stale=True)
    if flow is not None and ids is not None:
        # § request 2026-10-19: a finished kit gets its «avatar animado», drawn in the
        # background — never awaited here; a no-op while QUALIFY_BRAND_AVATAR is off
        from .brand_avatar_panel import start_brand_avatar

        start_brand_avatar(ids[0], ids[1])
    return True


async def _write_kit(
    state: Any,
    flow: str | None,
    with_perks: bool,
    *,
    on_styles: Callable[[], None] | None = None,
) -> tuple[bool, Any]:
    """The write of `save_brand_kit` once it holds the flag (`kit_saving`, cleared at the
    end of the write, before the logo reload): (saved, the session's ids)."""
    from .creative_state import CreativeState

    ids = await session_ids(state)
    error = ""
    verdict = None
    if ids is None:
        error = _NO_SESSION
    else:
        async with state:
            progress = (
                await _progress_document(state, flow, completed=True) if flow is not None else None
            )
            snapshot = await snapshot_states(state, progress, with_perks=with_perks)
        logo_before = await asyncio.to_thread(brand_style_auto.logo_before_save, *ids[:2])
        try:
            uploaded = await asyncio.to_thread(
                persist_brand_kit, *ids, snapshot, upload_dir=rx.get_upload_dir()
            )
            async with state:
                await _adopt_uploaded(state, ids[0], uploaded)
            # m-25042552: a new logo may be what the first round of styles was waiting for
            if await asyncio.to_thread(brand_style_auto.after_logo_save, *ids[:2], logo_before):
                if on_styles is not None:
                    on_styles()
        except FilesNotSaved:
            error = _FILES_FAILED
        except Exception as exc:  # the kit itself (validation, database)
            logger.warning("brand kit save failed: %s", type(exc).__name__)
            error = _KIT_FAILED
        try:
            verdict = await asyncio.to_thread(brand_readiness, ids[0], ids[1])
        except SQLAlchemyError:
            verdict = None
    async with state:
        creative = await state.get_state(CreativeState)
        creative.kit_saving = False
        if verdict is not None:
            creative.readiness = verdict
        if error:
            creative.kit_error = error
            return False, ids
        creative.kit_notice = _SAVED
        if flow is not None:
            # the kit is finished now: the session may leave the Brand Kit
            # (`AuthState.require_login`, § request 2026-10-02)
            auth = await state.get_state(AuthState)
            auth.brand_kit_complete = True
    return True, ids
