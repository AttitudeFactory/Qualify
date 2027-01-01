"""Loads a business's existing visual style as a `ported` version and activates it (m-25042546,
ADR 52 §2.9). The team runs it for ONE brand, from a local folder that never enters the repo:

    style.json    the `ported_v0` document; its images are `asset://<name>`
    content.json  {recipe id: slot data} for the render control; images as `asset://<name>`
    assets/       <name>.png|.jpg|.jpeg|.webp

Both modes first print the target (database, bucket, environment, business, brand, the
document's hash). A dry run unless `--apply`: it runs the validator, checks the storage settings
and the room in the Galería, draws every recipe on the render service (`hours` only when it has
data) with the style's images as the Galería would store them, and writes nothing.

Applying needs `--confirm-target <db-host>/<db-name>/<bucket>` and `--confirm-business
"<business name>/<brand name>"` as the dry run prints them, and is refused for a
local database on the production bucket (nothing there can be deleted for 90 days). It saves the
images the style names as the brand's Galería media, stores the version and activates it
(`admin_load`). The same folder again finds the same media and version and moves nothing.

A recipe whose data carries a price it does not draw is refused: give each recipe only the data it
uses. Contrast is a warning for this style only (the owner's design as it is). A `price_ref` in
the data is not drawn: the catalog holds one price. Fonts come from the render service's closed
list.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shlex
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem
from qualify_creative.brand_system.validator import (
    BrandContext,
    contrast_warnings,
    validate_ported_v0,
)
from qualify_creative.render.brand_still import (
    BrandStillRequest,
    asset_ids,
    compose_brand_still,
    rewrite_assets,
)
from qualify_creative.render.client import RemotionRenderClient, RenderServiceError
from qualify_shared.db.config import app_dsn
from qualify_shared.db.session import tenant_session
from qualify_shared.objects.config import R2ConfigurationError, R2Settings
from qualify_shared.objects.gate import describe_failure
from qualify_shared.objects.s3 import storage_write_errors
from sqlalchemy import select
from sqlalchemy.engine import make_url

from qualify_api.catalog.business_media import (
    MAX_PHOTO_BYTES,
    STYLE_MEDIA_TITLE,
    BusinessMediaService,
    normalize_gallery_photo,
)
from qualify_api.catalog.business_media_models import BusinessMedia
from qualify_api.catalog.models import BrandProduct
from qualify_api.catalog.service import CatalogError
from qualify_api.creative import brand_style
from qualify_api.creative.brand_kit_store import BrandKitStore
from qualify_api.tenancy.models import Brand, Tenant

PIPELINE_VERSION = "brand-style-load-1"
#: What the owner reads on the Galería photos a load adds.
MEDIA_TITLE = STYLE_MEDIA_TITLE
#: Shared by production and every developer's `.env`; a lock keeps its files for 90 days.
PRODUCTION_BUCKET = "qualify-artifacts"
_LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1", "0.0.0.0", "host.docker.internal"}
#: The only DSN query keys allowed. The driver obeys others over the address (`host`, `dbname`,
#: `service`, `conninfo`...): with one, what we show might not be the target.
_SAFE_QUERY_KEYS = ("application_name", "connect_timeout", "sslmode")
_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
#: The one recipe that may go without data (as `brand_style.check_version` allows).
_OPTIONAL_PIECE = "hours"


class LoadRefused(ValueError):
    """Nothing was activated."""


@dataclass(frozen=True)
class Target:
    """Where a load would write. Never holds a user, a password or a key."""

    db_host: str
    db_port: int | None
    db_name: str
    bucket: str
    deploy_env: str

    @property
    def confirmation(self) -> str:
        return f"{self.db_host}/{self.db_name}/{self.bucket}"

    @property
    def local_database(self) -> bool:
        # `postgres` is the compose service name, both here and on the server
        return self.db_host in _LOCAL_HOSTS or (
            self.db_host == "postgres" and self.deploy_env != "production"
        )


def read_target() -> Target:
    """From the environment; `bucket` is empty when the storage settings are incomplete."""
    dsn = app_dsn()
    # An unescaped `@` in a password leaves part of it in the host, the database or a query key,
    # and make_url's errors can quote it: nothing of such an address is repeated.
    try:
        url = make_url(dsn) if dsn.count("@") <= 1 else None
    except Exception:  # noqa: BLE001 — its message may quote the password
        url = None
    if url is None:
        raise LoadRefused(
            "the database address cannot be read: check the port, and write an «@» of the "
            "password as %40"
        )
    overrides = sorted(set(url.query) - set(_SAFE_QUERY_KEYS))
    if overrides:
        raise LoadRefused(
            f"the database address sets {', '.join(overrides)} after «?», so the target "
            "shown would not be the one written: put it in the address itself"
        )
    # libpq takes from the environment what the address leaves unset: these move the target.
    moving = [
        name
        for name, moves in (
            ("PGSERVICE", "PGSERVICE" in os.environ),
            ("PGHOSTADDR", bool(os.environ.get("PGHOSTADDR"))),
            ("PGHOST", not url.host and bool(os.environ.get("PGHOST"))),
            ("PGPORT", not url.port and bool(os.environ.get("PGPORT"))),
            ("PGDATABASE", not url.database and bool(os.environ.get("PGDATABASE"))),
        )
        if moves
    ]
    if moving:
        raise LoadRefused(
            f"the environment sets {', '.join(moving)}, so the target shown would not be the "
            "one written: unset it"
        )
    try:
        bucket = R2Settings.from_env().bucket
    except R2ConfigurationError:
        bucket = ""
    return Target(
        db_host=url.host or "",
        db_port=url.port,
        db_name=url.database or "",
        bucket=bucket,
        deploy_env=os.environ.get("QUALIFY_DEPLOY_ENV", ""),
    )


@dataclass(frozen=True)
class Asset:
    filename: str
    data: bytes
    content_type: str


@dataclass(frozen=True)
class StyleFolder:
    doc: dict
    source_sha256: str
    content: dict
    assets: dict[str, Asset]


@dataclass(frozen=True)
class LoadResult:
    doc_sha256: str
    #: the images saved (or to be saved) as the brand's media
    images: tuple[str, ...]
    #: the recipes drawn by the render control
    drawn: tuple[str, ...]
    warnings: tuple[str, ...]
    version_id: UUID | None = None
    #: this version had already been loaded and activated: nothing moved
    already_loaded: bool = False
    active: bool = False
    #: the business's name, how many images the Galería does not hold yet, and the flags
    #: (shell-quoted) that would apply this load
    business: str = ""
    new_images: int = 0
    apply_flags: str = ""


def read_folder(folder: Path) -> StyleFolder:
    try:
        source = (folder / "style.json").read_bytes()
        doc = json.loads(source)
        content = json.loads((folder / "content.json").read_bytes())
        assets: dict[str, Asset] = {}
        for path in sorted((folder / "assets").glob("*")):
            content_type = _CONTENT_TYPES.get(path.suffix.lower())
            if content_type is None or path.name.startswith("."):
                continue
            if path.stem in assets:
                raise LoadRefused(f"two files are named {path.stem!r} in assets/")
            assets[path.stem] = Asset(path.name, path.read_bytes(), content_type)
    except (OSError, ValueError) as exc:
        if isinstance(exc, LoadRefused):
            raise
        raise LoadRefused(f"cannot read the folder: {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(content, dict):
        raise LoadRefused("style.json and content.json must each hold a JSON object")
    missing = sorted(set(asset_ids(doc, content)) - set(assets))
    if missing:
        raise LoadRefused(f"missing in assets/: {', '.join(missing)}")
    return StyleFolder(doc, hashlib.sha256(source).hexdigest(), content, assets)


def _as_stored(asset: Asset) -> Asset:
    """The image as the Galería will keep it (a JPEG): a file it cannot read, or whose
    transparency would be lost, is refused before anything is written."""
    if len(asset.data) > MAX_PHOTO_BYTES:
        raise LoadRefused(f"{asset.filename}: too large")
    try:
        data = normalize_gallery_photo(asset.data)
    except CatalogError as exc:
        raise LoadRefused(f"{asset.filename}: {exc.args[0]}") from exc
    from PIL import Image  # noqa: PLC0415

    with Image.open(io.BytesIO(asset.data)) as image:
        transparent = image.has_transparency_data and (
            image.convert("RGBA").getchannel("A").getextrema()[0] < 255
        )
    if transparent:
        raise LoadRefused(
            f"{asset.filename}: has transparency, which the brand's media cannot keep"
        )
    return Asset(asset.filename, data, "image/jpeg")


def _new_images(tenant_id: UUID, brand_id: UUID, images: list[Asset]) -> int:
    """How many of the images the Galería does not hold yet. None takes a place of the 60."""
    digests = {hashlib.sha256(a.data).hexdigest() for a in images}
    with tenant_session(tenant_id) as session:
        held = set(
            session.scalars(
                select(BusinessMedia.upload_sha256).where(
                    BusinessMedia.brand_id == brand_id,
                    BusinessMedia.deleted_at.is_(None),
                    BusinessMedia.upload_sha256.in_(digests),
                )
            )
        )
    return len(digests - held)


def _brand_facts(tenant_id: UUID, brand_id: UUID) -> tuple[str, BrandContext]:
    """(business name, what the style's own words may not say). Refuses a brand that is not
    this business's."""
    with tenant_session(tenant_id) as session:
        brand = session.get(Brand, brand_id)
        if brand is None or brand.tenant_id != tenant_id:
            raise LoadRefused("that brand is not of that business")
        name = brand.name
        business = session.get(Tenant, tenant_id).name
        products = list(
            session.scalars(select(BrandProduct.name).where(BrandProduct.brand_id == brand_id))
        )
    details = BrandKitStore().load_details(tenant_id=tenant_id, brand_id=brand_id)
    return business, BrandContext(
        business_name=name,
        product_names=products,
        places=[str(details.connect.get("city", ""))],
        has_second_price=False,
    )


def _without_second_price(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _without_second_price(v) for k, v in node.items() if k != "price_ref"}
    if isinstance(node, list):
        return [_without_second_price(v) for v in node]
    return node


def _has_price(node: Any) -> bool:
    if isinstance(node, dict):
        return bool(node.get("price")) or any(_has_price(v) for v in node.values())
    return isinstance(node, list) and any(_has_price(v) for v in node)


def _draw(
    folder: StyleFolder, *, tenant_id: UUID, client: RemotionRenderClient, out: Path | None
) -> brand_style.RenderGate:
    """Every recipe drawn with the folder's data: the render control of ADR 52 §2.3.3."""
    # named by their bytes, so a changed file is a new render job
    hashes = {name: hashlib.sha256(a.data).hexdigest()[:32] for name, a in folder.assets.items()}
    by_hash = {hashes[name]: asset for name, asset in folder.assets.items()}
    document = rewrite_assets(folder.doc, {n: f"asset://{h}" for n, h in hashes.items()})
    reports, priced = [], {}
    for recipe in folder.doc.get("recipes", {}):
        data = folder.content.get(recipe)
        if data is None:
            if recipe == _OPTIONAL_PIECE:
                continue
            raise LoadRefused(f"content.json has no data for the recipe {recipe!r}")
        data = _without_second_price(data)
        request = BrandStillRequest(
            tenant_id=str(tenant_id),
            draft_id="brand-style-load",
            style_version_id=folder.source_sha256,
            recipe=recipe,
            document=document,
            content=rewrite_assets(data, {n: f"asset://{h}" for n, h in hashes.items()}),
        )
        try:
            still = compose_brand_still(
                client,
                request,
                read_asset=lambda h: (by_hash[h].data, by_hash[h].content_type),
            )
        except (RenderServiceError, httpx.HTTPError, ValueError) as exc:
            raise LoadRefused(f"render: {recipe}: {exc}") from exc
        reports.append(still.piece_report)
        priced[recipe] = _has_price(data)
        if out is not None:
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{recipe}.png").write_bytes(still.png)
    return brand_style.RenderGate(
        doc_sha256=brand_style.doc_sha256(folder.doc),
        library_version=None,
        reports=reports,
        priced=priced,
    )


def load_style(
    *,
    tenant_id: UUID,
    brand_id: UUID,
    folder: Path,
    source: str,
    loaded_by: str,
    apply: bool,
    render_client: RemotionRenderClient,
    media_service: Callable[[], BusinessMediaService],
    out: Path | None = None,
    confirm_target: str | None = None,
    confirm_business: str | None = None,
    announce: Callable[[str], None] = print,
) -> LoadResult:
    """Raises `LoadRefused` or `brand_style.StyleRefused`; the pointer only moves once
    everything passed and the version is stored."""
    if not source.strip() or not loaded_by.strip():
        raise LoadRefused("the source label and who loads it are required")
    target = read_target()
    announce(f"database: {target.db_host}:{target.db_port or ''}/{target.db_name}")
    announce(f"bucket: {target.bucket or '(storage settings missing)'}")
    announce(f"environment: {target.deploy_env or '(not set)'}")
    business, brand = _brand_facts(tenant_id, brand_id)
    announce(f"business: {business} ({tenant_id})")
    announce(f"brand: {brand.business_name} ({brand_id})")
    style = read_folder(folder)
    announce(f"style.json sha256: {style.source_sha256}")
    if not target.bucket:
        raise LoadRefused("storage: the QUALIFY_R2_* settings are missing or incomplete")
    named = f"{business}/{brand.business_name}"
    apply_flags = (
        f"--apply --confirm-target {shlex.quote(target.confirmation)} "
        f"--confirm-business {shlex.quote(named)}"
    )
    if apply:
        if confirm_target != target.confirmation:
            raise LoadRefused(f"--apply needs --confirm-target {shlex.quote(target.confirmation)}")
        if target.local_database and target.bucket == PRODUCTION_BUCKET:
            raise LoadRefused(
                "a local database with the production bucket: files there cannot be deleted "
                "for 90 days"
            )
        if confirm_business != named:
            raise LoadRefused(f"--apply needs --confirm-business {shlex.quote(named)}")
    # before drawing anything: the validator refuses a font file, a URL or a missing image
    _, problems = validate_ported_v0(
        style.doc, replace(brand, image_ids=set(style.assets)), hand_ported=True
    )
    if problems:
        raise brand_style.StyleRefused(problems)
    images = tuple(sorted(asset_ids(style.doc)))
    stored = {name: _as_stored(style.assets[name]) for name in images}
    service, new_images = None, 0
    if images:
        try:
            with storage_write_errors():
                service = media_service()
        except (R2ConfigurationError, OSError, ValueError) as exc:
            raise LoadRefused(f"storage: cannot be set up ({type(exc).__name__})") from exc
        new_images = _new_images(tenant_id, brand_id, [style.assets[name] for name in images])
    # the render control sees the style's images as production will draw them
    drawn_folder = replace(style, assets={**style.assets, **stored})
    version = brand_style.NewStyleVersion(
        origin="ported",
        schema_version="ported_v0",
        doc=style.doc,
        brand=replace(brand, image_ids=set(images)),
        render=_draw(drawn_folder, tenant_id=tenant_id, client=render_client, out=out),
        pipeline_version=PIPELINE_VERSION,
        load={"source": source, "loaded_by": loaded_by, "source_sha256": style.source_sha256},
    )
    sha = brand_style.check_version(version)
    system = BrandVisualSystem.model_validate(style.doc)
    warnings = tuple(contrast_warnings(system, version.brand))
    drawn = tuple(version.render.priced)
    if not apply:
        return LoadResult(
            sha,
            images,
            drawn,
            warnings,
            business=business,
            new_images=new_images,
            apply_flags=apply_flags,
        )

    saved: list[str] = []
    try:
        ids: dict[str, str] = {}
        if service is not None:
            for name in images:
                asset = style.assets[name]
                try:
                    with storage_write_errors():
                        media = service.add_business_photo(
                            tenant_id=tenant_id,
                            brand_id=brand_id,
                            data=asset.data,
                            filename=asset.filename,
                            title=MEDIA_TITLE,
                        )
                except CatalogError as exc:
                    raise LoadRefused(f"{asset.filename}: {exc.args[0]}") from exc
                except OSError as exc:
                    cause = describe_failure(exc.__cause__ or exc)
                    raise LoadRefused(
                        f"storage: could not save {asset.filename} ({cause})"
                    ) from exc
                ids[name] = str(media.id)
                saved.append(asset.filename)
        # the render drew this document; only the names of its images change
        doc = rewrite_assets(style.doc, {n: f"asset://{i}" for n, i in ids.items()})
        version = replace(
            version,
            doc=doc,
            brand=replace(brand, image_ids=set(ids.values())),
            render=replace(version.render, doc_sha256=brand_style.doc_sha256(doc)),
        )
        version_id = brand_style.save_version(
            tenant_id=tenant_id, brand_id=brand_id, version=version
        )
        already = any(
            line.version_id == version_id and line.kind == "admin_load"
            for line in brand_style.style_history(tenant_id=tenant_id, brand_id=brand_id)
        )
        brand_style.activate(
            tenant_id=tenant_id,
            brand_id=brand_id,
            version_id=version_id,
            kind="admin_load",
            request_key=f"admin-load:{brand_id}:{version_id}",
            actor_user_id=None,
        )
    except Exception as exc:
        # our refusals read as they are; anything else only by its type (no SQL, no keys)
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        raise LoadRefused(
            f"{reason}. Already saved in the Galería: {', '.join(saved) or 'none'}; nothing was "
            "activated; running it again does not duplicate them"
        ) from exc
    current = brand_style.active_style(tenant_id=tenant_id, brand_id=brand_id)
    return LoadResult(
        version.render.doc_sha256,
        images,
        drawn,
        warnings,
        version_id=version_id,
        already_loaded=already,
        active=current is not None and current.version_id == version_id,
        business=business,
        new_images=new_images,
    )


def _would_add(count: int, business: str) -> str:
    if not count:
        return f"No se agregarán imágenes a la Galería de {business}."
    if count == 1:
        return (
            f"Se agregará 1 imagen a la Galería de {business}; el cliente la verá y no se "
            "podrá borrar del almacenamiento por 90 días."
        )
    return (
        f"Se agregarán {count} imágenes a la Galería de {business}; el cliente las verá y no se "
        "podrán borrar del almacenamiento por 90 días."
    )


def _report(result: LoadResult, *, apply: bool) -> str:
    lines = [f"warning: {w}" for w in result.warnings]
    lines.append(f"recipes drawn: {', '.join(result.drawn)}")
    if not apply:
        lines.append(_would_add(result.new_images, result.business))
        lines.append("DRY RUN: the style passes; nothing was written. To load it, add:")
        lines.append(f"  {result.apply_flags}")
        return "\n".join(lines)
    lines.append(f"images saved as brand media: {', '.join(result.images) or 'none'}")
    if result.already_loaded:
        state = "it is the active one" if result.active else "another one is active now"
        lines.append(f"version {result.version_id} was already loaded ({state}); nothing moved")
    else:
        lines.append(f"version {result.version_id} stored and active")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load a brand's existing style (ADR 52 §2.9).")
    parser.add_argument("--tenant", type=UUID, required=True)
    parser.add_argument("--brand", type=UUID, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--source", required=True, help="label of where the style comes from")
    parser.add_argument("--loaded-by", required=True, help="who is loading it")
    parser.add_argument("--out", type=Path, help="also write the drawn stills here")
    parser.add_argument("--apply", action="store_true", help="write (default: dry run)")
    parser.add_argument(
        "--confirm-target", help="with --apply: <db-host>/<db-name>/<bucket>, as printed"
    )
    parser.add_argument(
        "--confirm-business", help='with --apply: "<business name>/<brand name>", as printed'
    )
    args = parser.parse_args(argv)

    from qualify_api.catalog.business_media import production_business_media_service  # noqa: PLC0415
    from qualify_api.creative.composition import (  # noqa: PLC0415
        DEFAULT_RENDER_URL,
        RENDER_URL_ENV,
    )

    try:
        result = load_style(
            tenant_id=args.tenant,
            brand_id=args.brand,
            folder=args.folder,
            source=args.source,
            loaded_by=args.loaded_by,
            apply=args.apply,
            render_client=RemotionRenderClient(
                os.environ.get(RENDER_URL_ENV) or DEFAULT_RENDER_URL
            ),
            media_service=production_business_media_service,
            out=args.out,
            confirm_target=args.confirm_target,
            confirm_business=args.confirm_business,
            announce=lambda line: print(line, flush=True),
        )
    except (LoadRefused, brand_style.StyleRefused, brand_style.StyleAssetGone) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(_report(result, apply=args.apply))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
