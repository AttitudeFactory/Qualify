"""The sanctioned door to the object plane (ADR 28c) — the R2 analogue of
`qualify_shared.db`'s three session doors.

Two operations, and deliberately only two:

- `put_media`  — a composed asset goes to durable storage before it is scheduled.
- `open_object` — the publisher streams those bytes straight to `rupload.facebook.com`
  (video) or, since QUA-68, to `GET /public/media/{token}` (image).

**`presign_get` stays absent — QUA-68 did not add it back.** The image branch (Meta cURLs
the media from a public URL) is real now, but it is served by STREAMING the existing
`open_object` through a route in `qualify_api.http.public_media_routes`, not by handing out
an R2 presigned URL. Reasoning kept from the original ADR 28(e) design: a presigned URL
leaks the bucket/key structure of R2 to whoever holds the link, and cannot be revoked before
its own expiry (deleting our own token mapping can). `open_object` needed no change to serve
this second caller — it already returns a plain seekable `IO[bytes]`.

R2 is still required even with no public hosting: scheduling that survives restarts forces a
durable store between composing and publishing (ADR 28d). What the resumable path removed is
the public hosting of the store, not the store.

Isolation is structural rather than disciplinary: every method routes its key through
`require_tenant_prefix` (`t/{tenant}/`), or — for the Galería, which lives outside `t/`
because of the bucket lock (m-24971181) — builds `gallery/{tenant}/…` itself from UUIDs (and,
for the same reason, `reel-windows/{tenant}/…` for a part's reel cuts, m-24921060), and
reads accept exactly those roots (`require_tenant_object`). A static test
(`tests/test_object_store_sanctity.py`) forbids constructing an S3/boto3 client anywhere
outside this package.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import IO, Protocol
from uuid import UUID

from qualify_shared.objects.keys import (
    TenantPrefixViolation,
    business_character_key,
    gallery_media_key,
    gallery_media_prefix,
    gallery_root,
    reel_windows_root,
    require_tenant_object,
    require_tenant_prefix,
    seasonal_brand_prefix,
    seasonal_media_key,
    source_window_key,
    tenant_prefix,
)

# Meta's ceiling for the largest video we can publish: a reel is 300 MB
# (`ig-user/media.md:86`). A video story is 100 MB (`:127`), but that limit depends on the
# media TYPE, which this layer does not know — the publisher enforces the tighter one. The
# gate enforces the absolute ceiling so an oversized object cannot reach the bucket at all.
MAX_MEDIA_BYTES = 300 * 1024 * 1024


class ObjectSizeExceeded(Exception):
    """The payload is larger than `MAX_MEDIA_BYTES`.

    Raised instead of falling back to a multipart upload. Multipart is explicitly out of
    scope, and silently switching strategies at a size boundary is how a rarely-exercised
    code path ships untested.
    """


class UnsizedStream(Exception):
    """The stream's length could not be determined, so the size cap cannot be enforced.

    Refusing is the conservative branch: uploading an unmeasurable stream means the ceiling
    silently stops applying for exactly the inputs most likely to be large.
    """


class ObjectNotFound(Exception):
    """No object exists at this key (QUA-68).

    Translated by `R2ObjectStore.open()` from the store's own not-found signal (a boto3
    `ClientError` for a missing S3 key) so callers above the store never need to know that
    detail. Exists specifically for `public_media_routes.py`: a token can outlive the object
    it names (nothing deletes R2 objects on this path today), and that case must answer with
    the SAME 404 as an unknown or expired token — never a distinguishable 500 or a bare
    `KeyError` leaking past the route.
    """


class DestinationConflict(Exception):
    """`copy_object` found a DIFFERENT object at the destination. Never overwritten."""


#: R2 error codes that mean the bucket itself will not let this delete happen: a bucket
#: lock rule (`ObjectLockedByBucketPolicy`, the code R2 gave for an OVERWRITE on
#: 2026-11-05; whether it also refuses deletes was never measured), an object lock, or a
#: token without delete rights. Unlike a transient `InternalError`, the next key will be
#: refused for the same reason, so a purge that meets one stops its pass instead of
#: trying every row (m-24921060, VE-12).
DELETE_REFUSAL_CODES: frozenset[str] = frozenset(
    {"ObjectLockedByBucketPolicy", "ObjectLocked", "AccessDenied", "InvalidObjectState"}
)


class DeleteRefused(RuntimeError):
    """The store reported that keys of a delete were NOT deleted (`codes` = the error
    codes it gave). A `RuntimeError`, as `R2ObjectStore.delete_keys` always raised, so
    existing callers keep catching it; `refused_by_bucket` tells a policy refusal (it will
    repeat) from a transient error (worth trying the next key)."""

    def __init__(self, count: int, codes: tuple[str, ...]) -> None:
        self.count = count
        self.codes = codes
        super().__init__(f"R2 refused to delete {count} object(s): {', '.join(codes)}")

    @property
    def refused_by_bucket(self) -> bool:
        return any(code in DELETE_REFUSAL_CODES for code in self.codes)


def refusal_codes(exc: BaseException) -> tuple[str, ...]:
    """The store's error codes of the first `DeleteRefused` in `exc`'s chain, or ()."""
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, DeleteRefused):
            return seen.codes
        seen = seen.__cause__
    return ()


def describe_failure(exc: BaseException) -> str:
    """A log-safe one-word description: the exception's type and, for a refused delete,
    R2's codes (`DeleteRefused[AccessDenied]`) — never the message, which may carry keys."""
    codes = refusal_codes(exc)
    name = type(exc).__name__
    return f"{name}[{','.join(codes)}]" if codes else name


def is_bucket_refusal(exc: BaseException) -> bool:
    """True when `exc` (or what it was raised from) is a delete the bucket will keep
    refusing."""
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, DeleteRefused) and seen.refused_by_bucket:
            return True
        seen = seen.__cause__
    return False


#: Below `reel-windows/{tenant}/`, the exact path of one reel cut (VE-04d,
#: `referentes.reel_analysis_window`): `{draft_id}/source-window-{analysis_id}-{s}-{e}.mp4`.
_UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_SOURCE_WINDOW_PATH = re.compile(rf"{_UUID_RE}/source-window-{_UUID_RE}-\d+-\d+\.mp4")

#: Below a piece's folder, a file only a copy of an approved Clip writes (m-25389671): a
#: revision folder renamed by `creative.clip_copy` (`copied-r{n}/`, `copied-part-{id}-r{n}/`,
#: repeated for a copy of a copy).
_COPIED_PATH = re.compile(rf"(?:copied(?:-part-{_UUID_RE})?-)+r\d+/.+")


#: The only roots under a tenant's prefix `delete_prefix` may empty (m-24828907): the
#: generator's pieces (`t/{tenant}/generated/{draft_id}/…`). The Brand Kit, the stock
#: library, first-party raw payloads and publish media are never deleted by prefix — a
#: new root here is a reviewed decision, like the gate's method set.
PURGEABLE_ROOTS: tuple[str, ...] = ("generated/",)

#: S3/R2 `DeleteObjects` takes at most 1,000 keys per request.
DELETE_BATCH = 1000
#: A grid thumbnail (ADR 28e amendment): `photo.jpg` → `photo-jpg-thumb640.webp`.
_THUMBNAIL_SUFFIX = re.compile(r"thumb\d+\.webp")
_DERIVED_NAME = r"(?:jpg|jpeg|png|webp|heic|heif)"
_THUMBNAIL_KEY = re.compile(rf".+/[^/]+-{_DERIVED_NAME}-{_THUMBNAIL_SUFFIX.pattern}")


@dataclass(frozen=True)
class StoredObject:
    """One object found under a prefix: its key, its size in bytes and, when the store
    reports it, its last modification (`LastModified`, timezone-aware). The Galería's
    reconciler needs that date to tell a folder written a minute ago from one abandoned
    a day ago (ADR 39 amendment, m-24955918); the other callers ignore it."""

    key: str
    size: int
    last_modified: datetime | None = None


@dataclass(frozen=True)
class GalleryObject:
    """One object under `gallery/{tenant}/` (`ObjectGate.list_gallery_media`).
    `media_id` is the folder's UUID, or None for a key that does not sit in a
    `gallery/{uuid}/` folder (nothing writes one; the reconciler only reports it)."""

    key: str
    media_id: UUID | None
    size: int
    last_modified: datetime | None


@dataclass(frozen=True)
class PieceFolder:
    """One `t/{tenant}/generated/{uuid}/` folder (`ObjectGate.list_piece_folders`)."""

    draft_id: UUID
    objects: int
    bytes: int
    #: At least one file sits under a `copied-…` revision folder.
    copied: bool
    #: The newest file's date; None when any file has none (its age cannot be judged).
    newest: datetime | None


def _piece_folder(draft_id: UUID, root: str, items: list[StoredObject]) -> PieceFolder:
    dates = [item.last_modified for item in items]
    return PieceFolder(
        draft_id=draft_id,
        objects=len(items),
        bytes=sum(item.size for item in items),
        copied=any(_COPIED_PATH.fullmatch(item.key[len(root) :]) for item in items),
        newest=None if not dates or None in dates else max(d for d in dates if d is not None),
    )


@dataclass(frozen=True)
class PrefixDeletion:
    """What `delete_prefix` found (and removed, unless it was a dry run)."""

    objects: int
    bytes: int
    #: How many of `objects` the caller's `last` picked (0 without it).
    last_objects: int = 0


class ObjectStore(Protocol):
    """The raw `(key, bytes)` sink. Knows nothing about tenants — key derivation and prefix
    enforcement happen above it (ADR 22, reasoning 3: if each store derived its own keys,
    each implementation would re-implement isolation and any one could get it wrong)."""

    def put(self, key: str, fileobj: IO[bytes], content_type: str) -> None: ...

    def open(self, key: str) -> IO[bytes]: ...


def _stream_length(fileobj: IO[bytes]) -> int:
    """Length of a seekable stream, leaving the position where it was found."""
    try:
        origin = fileobj.seek(0, 1)  # SEEK_CUR — do not assume the caller is at position 0
        size = fileobj.seek(0, 2)  # SEEK_END
        fileobj.seek(origin, 0)
    except (AttributeError, OSError) as exc:
        raise UnsizedStream("stream is not seekable, so its size cannot be checked") from exc
    return size - origin


class ObjectGate:
    """Tenant-scoped access to the object plane. One instance wraps one store."""

    def __init__(self, store: ObjectStore) -> None:
        self._store = store

    def put_media(
        self, tenant_id: UUID, object_key: str, fileobj: IO[bytes], content_type: str
    ) -> None:
        """Write a media asset. Single PUT, no multipart, hard size ceiling.

        `content_type` is required rather than guessed, and is stored WITH the object. It is
        load-bearing downstream: the bytes are replayed to Meta later, and an object stored
        as `application/octet-stream` is a plausible cause of a container `ERROR` that looks
        like it came from somewhere else entirely.
        """
        self._put(require_tenant_prefix(tenant_id, object_key), fileobj, content_type)

    def put_seasonal_media(
        self,
        tenant_id: UUID,
        brand_id: UUID,
        season_key: str,
        media_id: UUID,
        extension: str,
        fileobj: IO[bytes],
        content_type: str,
        attempt: int = 1,
    ) -> str:
        """Write one seasonal sticker or short video (m-24976891) at
        `seasonal/{tenant}/{brand}/{season_key}/{media_id}-{attempt}.{webp|mp4}` — built HERE
        from the UUIDs, the slug and the extension, outside `t/` and outside
        `PURGEABLE_ROOTS`. Same single PUT and size ceiling as `put_media`. Returns it."""
        key = seasonal_media_key(tenant_id, brand_id, season_key, media_id, extension, attempt)
        self._put(key, fileobj, content_type)
        return key

    def open_seasonal_media(self, tenant_id: UUID, brand_id: UUID, object_key: str) -> IO[bytes]:
        """Read one seasonal medium (a preview, a send) — bounded to THIS business's
        `seasonal/{tenant}/{brand}/` and to the exact key shape the gate writes."""
        self._require_seasonal(tenant_id, brand_id, object_key)
        return self._store.open(object_key)

    def seasonal_key_for(self, tenant_id: UUID, brand_id: UUID, object_key: str) -> str:
        """The public validator of a seasonal key (e.g. before the screen signs a preview
        token): returns `object_key` unchanged when it is exactly one of THIS business's
        `seasonal/{tenant}/{brand}/{season}/{uuid}-{attempt}.{webp|mp4}` keys; raises
        `TenantPrefixViolation` otherwise. Touches no store."""
        self._require_seasonal(tenant_id, brand_id, object_key)
        return object_key

    def _require_seasonal(self, tenant_id: UUID, brand_id: UUID, object_key: str) -> None:
        import re

        prefix = seasonal_brand_prefix(tenant_id, brand_id)
        shape = re.compile(
            r"[a-z0-9][a-z0-9-]{1,47}/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}"
            # attempt 1–99 (`SEASONAL_MAX_ATTEMPTS`, m-25016851), no leading zero
            r"-[0-9a-f]{12}-[1-9][0-9]?\.(?:webp|mp4)"
        )
        if not object_key.startswith(prefix) or not shape.fullmatch(object_key[len(prefix) :]):
            raise TenantPrefixViolation("object is not this business's seasonal medium")

    def delete_seasonal_media(
        self, tenant_id: UUID, brand_id: UUID, object_keys: list[str]
    ) -> None:
        """Delete explicit seasonal media of ONE business (the owner deleted a season or a
        medium), validating ALL keys before touching the store: each must be exactly a
        `seasonal/{tenant}/{brand}/{season}/{uuid}-{attempt}.{webp|mp4}` key."""
        keys = list(dict.fromkeys(object_keys))
        for key in keys:
            self._require_seasonal(tenant_id, brand_id, key)
        for start in range(0, len(keys), DELETE_BATCH):
            self._store.delete_keys(keys[start : start + DELETE_BATCH])  # type: ignore[attr-defined]

    def put_business_character(
        self,
        tenant_id: UUID,
        brand_id: UUID,
        character_id: UUID,
        fileobj: IO[bytes],
        content_type: str,
    ) -> str:
        """Write one business character's image (m-25129385) at
        `seasonal/{tenant}/{brand}/personajes-negocio/{character_id}.jpg` — the key is built
        HERE from the UUIDs, outside `t/` and outside `PURGEABLE_ROOTS`. Same single PUT and
        size ceiling as `put_media`. Returns the key it wrote."""
        key = business_character_key(tenant_id, brand_id, character_id)
        self._put(key, fileobj, content_type)
        return key

    def open_business_character(
        self, tenant_id: UUID, brand_id: UUID, object_key: str
    ) -> IO[bytes]:
        """Read one business character's image — bounded to THIS business and to the exact
        key shape `put_business_character` writes."""
        self._require_business_character(tenant_id, brand_id, object_key)
        return self._store.open(object_key)

    def delete_business_characters(
        self, tenant_id: UUID, brand_id: UUID, object_keys: list[str]
    ) -> None:
        """Delete explicit character images of ONE business (an option the owner did not
        keep, a character the owner deleted), validating ALL keys before touching the
        store."""
        keys = list(dict.fromkeys(object_keys))
        for key in keys:
            self._require_business_character(tenant_id, brand_id, key)
        for start in range(0, len(keys), DELETE_BATCH):
            self._store.delete_keys(keys[start : start + DELETE_BATCH])  # type: ignore[attr-defined]

    def _require_business_character(self, tenant_id: UUID, brand_id: UUID, object_key: str) -> None:
        import re

        prefix = seasonal_brand_prefix(tenant_id, brand_id)
        shape = re.compile(
            r"personajes-negocio/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}"
            r"-[0-9a-f]{12}\.jpg"
        )
        if (
            not isinstance(object_key, str)
            or not object_key.startswith(prefix)
            or not shape.fullmatch(object_key[len(prefix) :])
        ):
            raise TenantPrefixViolation("object is not this business's character image")

    def put_gallery_media(
        self,
        tenant_id: UUID,
        media_id: UUID,
        filename: str,
        fileobj: IO[bytes],
        content_type: str,
    ) -> str:
        """Write one file of a Galería medium at `gallery/{tenant}/{media_id}/{filename}`
        (m-24971181) — the key is built HERE from the UUIDs and a plain file name, outside
        the bucket lock on `t/`, so «Quitar» and the cut can really delete it. Same single
        PUT and size ceiling as `put_media`. Returns the key it wrote."""
        key = gallery_media_key(tenant_id, media_id, filename)
        self._put(key, fileobj, content_type)
        return key

    def put_source_window(
        self,
        tenant_id: UUID,
        draft_id: UUID,
        analysis_id: UUID,
        start_s: int,
        end_s: int,
        fileobj: IO[bytes],
    ) -> str:
        """Write one reel cut of a part at
        `reel-windows/{tenant}/{draft_id}/source-window-{analysis_id}-{start}-{end}.mp4`
        (VE-04d, moved out of `t/` by VE-12 m-24921060) — the key is built HERE from UUIDs
        and whole seconds, outside the bucket lock on `t/`, so the 30-day purge can really
        delete it. Always `video/mp4`; same single PUT and size ceiling as `put_media`.
        Returns the key it wrote."""
        key = source_window_key(tenant_id, draft_id, analysis_id, start_s, end_s)
        self._put(key, fileobj, "video/mp4")
        return key

    def _put(self, key: str, fileobj: IO[bytes], content_type: str) -> None:
        if not content_type:
            raise ValueError("content_type is required — it is stored with the object")
        size = _stream_length(fileobj)
        if size > MAX_MEDIA_BYTES:
            raise ObjectSizeExceeded(
                f"media is {size} bytes, over the {MAX_MEDIA_BYTES}-byte ceiling; "
                "multipart is deliberately not implemented"
            )
        self._store.put(key, fileobj, content_type)

    def copy_object(self, tenant_id: UUID, source_key: str, destination_key: str) -> None:
        """Copy one object of this tenant to a new key under `t/{tenant}/`, inside the
        store (the bytes and their content type are not re-uploaded). The source passes the
        read check, the destination the write check, both before the store is touched.

        Repeatable: a destination that already holds an object of the source's SIZE is
        taken as this copy landed earlier and nothing is written; one of another size raises
        `DestinationConflict`. Only the size is compared, as `put_once` does, and nothing is
        downloaded: the caller derives destinations from its attempt and never rewrites a
        source, so this does not prove the bytes are equal. A copy that fails (another one
        landed first and the lock refused this one, or the answer was lost) is success when
        the destination now has that size; otherwise the store's own error goes up. A
        missing source raises `ObjectNotFound`. No size ceiling is checked: nothing over
        `MAX_MEDIA_BYTES` can have entered the bucket through this gate.
        """
        source = require_tenant_object(tenant_id, source_key)
        destination = require_tenant_prefix(tenant_id, destination_key)
        size = self._store.size(source)  # type: ignore[attr-defined]
        try:
            held = self._store.size(destination)  # type: ignore[attr-defined]
        except ObjectNotFound:
            try:
                self._store.copy(source, destination)  # type: ignore[attr-defined]
            except Exception:
                with contextlib.suppress(Exception):
                    if self._store.size(destination) == size:  # type: ignore[attr-defined]
                        return
                raise
            return
        if held != size:
            raise DestinationConflict("the destination already holds a different object")

    def open_object(self, tenant_id: UUID, object_key: str) -> IO[bytes]:
        """Open a stored object for streaming — the publisher's source for the resumable
        upload body.

        The prefix is re-checked on read even though the key normally arrives from a row this
        system wrote: a key read back from a database is still input, and the cost of
        re-checking is a string comparison.
        """
        return self._store.open(require_tenant_object(tenant_id, object_key))

    def delete_brand_prefill_objects(
        self, tenant_id: UUID, brand_id: UUID, object_keys: list[str]
    ) -> None:
        """Delete only an explicit kept-image manifest for this tenant and brand.

        This is not a broad Brand Kit prefix permission. The caller excludes the
        approved logo and records a retryable manifest before invoking this method.
        Validate every key before issuing any deletion.
        """
        import re

        prefix = f"{tenant_prefix(tenant_id)}brand/{brand_id}/kept/"
        keys = list(dict.fromkeys(object_keys))
        for key in keys:
            require_tenant_prefix(tenant_id, key)
            if not key.startswith(prefix) or not re.fullmatch(
                r"(?:profile|post)/[0-9a-f]{32}\.[a-z]+", key[len(prefix) :]
            ):
                raise TenantPrefixViolation("object is outside this brand's kept-image root")
        for start in range(0, len(keys), DELETE_BATCH):
            self._store.delete_keys(keys[start : start + DELETE_BATCH])  # type: ignore[attr-defined]

    # m-24945889: the chat picker's temporary copies (`t/{tenant}/whatsapp/outbound/…`, the
    # bytes a chat send uploads to Meta) are listed with their age and deleted by exact
    # key once no queued row needs them. Nothing outside that folder is ever touched.

    def list_chat_outbound(self, tenant_id: UUID) -> list[StoredObject]:
        """Every object under this tenant's chat outbound folder, with its age."""
        root = f"{tenant_prefix(tenant_id)}whatsapp/outbound/"
        return [
            item
            for item in self._store.list_prefix(root)  # type: ignore[attr-defined]
            if item.key.startswith(root)  # a store must never answer outside the prefix
        ]

    def delete_chat_outbound(self, tenant_id: UUID, object_keys: list[str]) -> None:
        """Delete explicit chat outbound copies, validating ALL keys before touching the
        store: each must be a file under `t/{tenant}/whatsapp/outbound/` (no `..`)."""
        root = f"{tenant_prefix(tenant_id)}whatsapp/outbound/"
        keys = list(dict.fromkeys(object_keys))
        for key in keys:
            require_tenant_prefix(tenant_id, key)
            rest = key[len(root) :] if key.startswith(root) else ""
            if not rest or rest.endswith("/") or ".." in rest.split("/") or "//" in rest:
                raise TenantPrefixViolation("object is not a chat outbound copy of this tenant")
        for start in range(0, len(keys), DELETE_BATCH):
            self._store.delete_keys(keys[start : start + DELETE_BATCH])  # type: ignore[attr-defined]

    def delete_payment_qr(self, tenant_id: UUID, brand_id: UUID, object_key: str) -> None:
        """Delete ONE replaced or removed payment-method QR (m-24955648): only a key of
        the form `t/{tenant}/whatsapp/payments/{brand}/<32 hex>.jpg|png` — not a prefix,
        not another brand's, not another tenant's. A missing key is a successful retry."""
        import re

        key = require_tenant_prefix(tenant_id, object_key)
        prefix = f"{tenant_prefix(tenant_id)}whatsapp/payments/{brand_id}/"
        if not key.startswith(prefix) or not re.fullmatch(
            r"[0-9a-f]{32}\.(?:jpg|png)", key[len(prefix) :]
        ):
            raise TenantPrefixViolation("object is not this brand's payment QR")
        self._store.delete_keys([key])  # type: ignore[attr-defined]

    def delete_connection_objects(
        self, tenant_id: UUID, connection_id: UUID, platform: str, object_keys: list[str]
    ) -> None:
        """Delete an explicit manifest, validating ALL keys before touching the store.

        Only connection purge's durable, reference-checked manifest should call this.
        Missing keys are successful retries; store failures propagate to its worker.
        This deliberately grants no new prefix deletion roots.
        """
        keys = list(dict.fromkeys(object_keys))
        for key in keys:
            require_connection_object(tenant_id, connection_id, platform, key)
        for start in range(0, len(keys), DELETE_BATCH):
            self._store.delete_keys(keys[start : start + DELETE_BATCH])  # type: ignore[attr-defined]

    def list_connection_objects(
        self, tenant_id: UUID, connection_id: UUID, platform: str
    ) -> list[str]:
        """Inventory one connection's exact folders, including unreferenced uploads."""
        root = tenant_prefix(tenant_id)
        prefixes = (
            f"{root}media/{connection_id}/",
            f"{root}inbox/thumbs/{connection_id}/",
            f"{root}fp/{platform}/{connection_id}/",
        )
        found: list[str] = []
        for prefix in prefixes:
            require_connection_object(tenant_id, connection_id, platform, prefix + "probe")
            for item in self._store.list_prefix(prefix):  # type: ignore[attr-defined]
                found.append(
                    require_connection_object(tenant_id, connection_id, platform, item.key)
                )
        return found

    def list_connection_media(self, tenant_id: UUID, connection_id: UUID) -> list[StoredObject]:
        """m-25019220: the objects staged for publication on ONE connection
        (`t/{tenant}/media/{connection}/…`), with their `last_modified` — what the
        «Publicar» backfill matches old attempts against. Read-only; every key returned
        is re-checked against that exact folder."""
        if not isinstance(connection_id, UUID):
            raise TenantPrefixViolation("a connection folder is addressed by its UUID")
        prefix = f"{tenant_prefix(tenant_id)}media/{connection_id}/"
        found: list[StoredObject] = []
        for item in self._store.list_prefix(prefix):  # type: ignore[attr-defined]
            key = require_tenant_prefix(tenant_id, item.key)
            if not key.startswith(prefix) or len(key) == len(prefix):
                raise TenantPrefixViolation("listed object is outside the connection folder")
            found.append(item)
        return found

    def has_object(self, tenant_id: UUID, object_key: str) -> bool:
        """Whether this tenant's object exists (a HEAD). For write-once roots (`t/` is
        locked in the production bucket): check before writing a deterministic key."""
        key = require_tenant_object(tenant_id, object_key)
        try:
            self._store.size(key)  # type: ignore[attr-defined]
        except ObjectNotFound:
            return False
        return True

    def put_connection_media(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        object_key: str,
        fileobj: IO[bytes],
        content_type: str,
    ) -> None:
        """Serialize a connection upload against consent deletion's manifest snapshot.

        The lock covers only the bounded store PUT, not media fetching. It prevents a
        stale fetch from uploading after the purge has inventoried the folder.
        """
        from sqlalchemy import text

        from qualify_shared.db.session import tenant_session

        with tenant_session(tenant_id) as session:
            row = session.execute(
                text("""SELECT platform, purge_started_at FROM social_connections
                WHERE id=:cid FOR SHARE"""),
                {"cid": connection_id},
            ).first()
            if row is None or row.purge_started_at is not None:
                raise ValueError("connection_deletion_in_progress")
            require_connection_object(tenant_id, connection_id, row.platform, object_key)
            self.put_media(tenant_id, object_key, fileobj, content_type)

    def sha256(self, tenant_id: UUID, object_key: str) -> str:
        """Current object's digest; never cross the tenant's roots."""
        key = require_tenant_object(tenant_id, object_key)
        return self._store.sha256(key)  # type: ignore[attr-defined]

    # Ranged reads for the browser's video preview (`Qualify/r2_media.py`). Same prefix
    # check as `open_object`. Not part of the `ObjectStore` protocol: only a store that
    # can read ranges (`R2ObjectStore`) offers them, and nothing else needs to.

    def object_size(self, tenant_id: UUID, object_key: str) -> int:
        key = require_tenant_object(tenant_id, object_key)  # checked before any store call
        return self._store.size(key)  # type: ignore[attr-defined]

    def open_range(self, tenant_id: UUID, object_key: str, start: int, end: int) -> IO[bytes]:
        key = require_tenant_object(tenant_id, object_key)
        return self._store.open_range(key, start, end)  # type: ignore[attr-defined]

    # Deletion by prefix (m-24828907, ADR 39): the retention rule empties a piece's
    # folder 90 days after it was last used. Narrow on purpose — only under a root in
    # `PURGEABLE_ROOTS`, only a folder BELOW that root (never the root itself), and the
    # tenant prefix is checked like every other call. Not part of the `ObjectStore`
    # protocol: only a store that can list and delete (`R2ObjectStore`) offers it.

    def delete_prefix(
        self,
        tenant_id: UUID,
        prefix: str,
        *,
        execute: bool = False,
        last: Callable[[str], bool] | None = None,
    ) -> PrefixDeletion:
        """List every object under `prefix` and, with `execute=True`, delete them.
        Returns what was found either way, so a dry run reports what it WOULD delete.
        Idempotent: an empty (or already emptied) prefix answers `PrefixDeletion(0, 0)`.
        Keys `last` picks go in separate requests, after every other key was deleted."""
        key = _purgeable_prefix(tenant_id, prefix)
        found: list[StoredObject] = list(self._store.list_prefix(key))  # type: ignore[attr-defined]
        late = [item.key for item in found if last is not None and last(item.key)]
        if execute:
            self._delete_in_order([item.key for item in found], late)
        return PrefixDeletion(
            objects=len(found),
            bytes=sum(item.size for item in found),
            last_objects=len(late),
        )

    def _delete_in_order(self, keys: list[str], late: list[str]) -> None:
        """Delete `keys`; those also in `late` go in their own requests, after the rest."""
        picked = set(late)
        for group in ([key for key in keys if key not in picked], late):
            for start in range(0, len(group), DELETE_BATCH):
                self._store.delete_keys(group[start : start + DELETE_BATCH])  # type: ignore[attr-defined]

    def delete_derived_object(self, tenant_id: UUID, object_key: str, *, suffix: str) -> None:
        """Delete ONE thumbnail of a picture of a piece or of a Galería medium: a key inside
        one of those folders of this tenant named `<name>-<extension>-{suffix}`, where
        `suffix` is a thumbnail's (`thumb<size>.webp`). An original's key is refused."""
        key = require_tenant_object(tenant_id, object_key)
        tenant = _tenant_uuid(tenant_id)
        folders = (
            rf"(?:{re.escape(tenant_prefix(tenant))}generated/|{re.escape(gallery_root(tenant))})"
        )
        name = rf"(?:.*/)?[^/]+-{_DERIVED_NAME}-{re.escape(suffix)}"
        if not _THUMBNAIL_SUFFIX.fullmatch(suffix) or not re.fullmatch(
            rf"{folders}{_UUID_RE}/{name}", key
        ):
            raise TenantPrefixViolation("this object is not a derived copy")
        self._store.delete_keys([key])  # type: ignore[attr-defined]

    # Reel windows (RA5 of ADR 44 F9, VE-12 m-24921060): the cut of a foreign reel that a
    # part in `edit` mode keeps lives 30 days from when it was written, although the piece
    # lives 90. It sits in its own root, `reel-windows/{tenant}/{draft_id}/` (outside the
    # bucket lock on `t/`). The gate builds the folder from two UUIDs and only matches the
    # exact window name directly inside it. `PURGEABLE_ROOTS` does not change.

    def delete_source_windows(
        self, tenant_id: UUID, *, written_before: datetime, execute: bool = False
    ) -> PrefixDeletion:
        """List EVERY reel cut of this tenant (`reel-windows/{tenant}/{draft}/source-window-
        …mp4`) written at or before `written_before` and, with `execute=True`, delete them.
        The cut's own age decides, never a draft row: a cut whose part was deleted (or
        purged) meanwhile is an orphan and goes too. An object whose store reports no
        date is left alone (its age cannot be judged). Idempotent: nothing left to delete
        answers `PrefixDeletion(0, 0)`. Cuts written under `t/{tenant}/generated/` before
        2026-11-06 are never looked at: the bucket lock on `t/` refuses their delete."""
        try:
            tenant = UUID(str(tenant_id))
        except ValueError as exc:
            raise TenantPrefixViolation("a tenant is named by its UUID") from exc
        root = reel_windows_root(tenant)
        due: list[StoredObject] = [
            item
            for item in self._store.list_prefix(root)  # type: ignore[attr-defined]
            if item.key.startswith(root)
            and _SOURCE_WINDOW_PATH.fullmatch(item.key[len(root) :])
            and item.last_modified is not None
            and item.last_modified <= written_before
        ]
        if execute:
            keys = [item.key for item in due]
            for start in range(0, len(keys), DELETE_BATCH):
                self._store.delete_keys(keys[start : start + DELETE_BATCH])  # type: ignore[attr-defined]
        return PrefixDeletion(objects=len(due), bytes=sum(item.size for item in due))

    # Copies that never became a piece (m-25389671): «Editar» an approved Clip copies the
    # files to `t/{tenant}/generated/{new id}/` BEFORE the transaction that creates the
    # rows, so a refused one leaves folders no row points at. The gate lists a tenant's
    # piece folders and deletes one only if it is a copy's and old enough; whether it has
    # a row is the caller's to know. `PURGEABLE_ROOTS` does not change.

    def list_piece_folders(self, tenant_id: UUID) -> list[PieceFolder]:
        """Every folder `t/{tenant}/generated/{uuid}/` of this tenant, summed. Read-only;
        a folder not named by a canonical UUID is not reported. One listing of the whole
        root (a request per 1,000 files)."""
        root = f"{tenant_prefix(_tenant_uuid(tenant_id))}generated/"
        folders: dict[str, list[StoredObject]] = {}
        for item in self._store.list_prefix(root):  # type: ignore[attr-defined]
            if not item.key.startswith(root):
                continue  # a store must never answer outside the prefix
            folder, sep, rest = item.key[len(root) :].partition("/")
            if sep and rest and re.fullmatch(_UUID_RE, folder):
                folders.setdefault(folder, []).append(item)
        return [
            _piece_folder(UUID(folder), f"{root}{folder}/", items)
            for folder, items in folders.items()
        ]

    def delete_copy_folder(
        self, tenant_id: UUID, draft_id: UUID, *, written_before: datetime
    ) -> PrefixDeletion | None:
        """Delete one copy's folder, listed again here: None (nothing deleted) unless it
        holds a `copied-…` file and EVERY file has a date at or before `written_before`.
        Raises `DeleteRefused` when the store refuses, or keeps what it accepted."""
        if not isinstance(draft_id, UUID):
            raise TenantPrefixViolation("a piece folder is addressed by its UUID")
        prefix = f"{tenant_prefix(_tenant_uuid(tenant_id))}generated/{draft_id}/"

        def under() -> list[StoredObject]:
            listed = self._store.list_prefix(prefix)  # type: ignore[attr-defined]
            return [item for item in listed if item.key.startswith(prefix)]

        items = under()
        folder = _piece_folder(draft_id, prefix, items)
        if not folder.copied or folder.newest is None or folder.newest > written_before:
            return None
        # the `copied-…` files last: a delete cut halfway leaves the folder recognisable
        keys = sorted(
            (item.key for item in items),
            key=lambda k: _COPIED_PATH.fullmatch(k[len(prefix) :]) is not None,
        )
        for start in range(0, len(keys), DELETE_BATCH):
            self._store.delete_keys(keys[start : start + DELETE_BATCH])  # type: ignore[attr-defined]
        kept = under()
        if kept:  # R2's answer to its own lock rule was never measured
            raise DeleteRefused(len(kept), ("ObjectLocked",))
        return PrefixDeletion(objects=folder.objects, bytes=folder.bytes)

    # Galería (ADR 39 amendment 2026-11-05, ADR 47, m-24955918; root moved out of `t/` on
    # 2026-11-06, m-24971181): one folder per business medium,
    # `gallery/{tenant}/{media_id}/`. The gate builds the prefix itself from UUIDs — a
    # caller never passes text — so nothing outside one medium's folder can be emptied
    # through it. `PURGEABLE_ROOTS` does not change.

    def delete_gallery_media(self, tenant_id: UUID, media_id: UUID) -> PrefixDeletion:
        """Delete every object in one Galería medium's folder, thumbnails last in their own
        request. Idempotent: an empty (or already emptied) folder answers
        `PrefixDeletion(0, 0)`. Store failures propagate, so the caller keeps its tombstone
        and the reconciler finishes later."""
        prefix = gallery_media_prefix(tenant_id, media_id)
        found: list[StoredObject] = list(self._store.list_prefix(prefix))  # type: ignore[attr-defined]
        keys = [item.key for item in found if item.key.startswith(prefix)]
        self._delete_in_order(keys, [key for key in keys if _THUMBNAIL_KEY.fullmatch(key)])
        return PrefixDeletion(
            objects=len(keys), bytes=sum(i.size for i in found if i.key.startswith(prefix))
        )

    def list_gallery_media(self, tenant_id: UUID) -> list[GalleryObject]:
        """Every object under this tenant's `gallery/{tenant}/` root, with its folder's UUID and
        its last modification — read-only, for the daily reconciler."""
        root = gallery_root(tenant_id)
        found: list[GalleryObject] = []
        for item in self._store.list_prefix(root):  # type: ignore[attr-defined]
            if not item.key.startswith(root):
                continue  # a store must never answer outside the prefix; ignore if it does
            folder, sep, _rest = item.key[len(root) :].partition("/")
            try:
                media_id = UUID(folder) if sep else None
            except ValueError:
                media_id = None
            if media_id is not None and str(media_id) != folder:
                media_id = None  # only the canonical spelling the gate writes counts
            found.append(
                GalleryObject(
                    key=item.key,
                    media_id=media_id,
                    size=item.size,
                    last_modified=item.last_modified,
                )
            )
        return found


def _tenant_uuid(tenant_id: UUID) -> UUID:
    try:
        return UUID(str(tenant_id))
    except ValueError as exc:
        raise TenantPrefixViolation("a tenant is named by its UUID") from exc


def _purgeable_prefix(tenant_id: UUID, prefix: str) -> str:
    """`prefix` unchanged if it is a folder strictly below a purgeable root of this
    tenant (`t/{tenant}/generated/<something>/`); raise otherwise. The trailing slash is
    required so `…/generated/abc` can never also match `…/generated/abcd/…`."""
    key = require_tenant_prefix(tenant_id, prefix)
    if not key.endswith("/"):
        raise TenantPrefixViolation("a deletion prefix must end with '/'")
    rest = key[len(tenant_prefix(tenant_id)) :]
    root = next((r for r in PURGEABLE_ROOTS if rest.startswith(r)), None)
    if root is None or len(rest) <= len(root) or "//" in rest:
        raise TenantPrefixViolation("this prefix is not a purgeable folder")
    return key


def require_connection_object(
    tenant_id: UUID, connection_id: UUID, platform: str, object_key: str
) -> str:
    """Permit only one connection's media, synchronized thumbnails and raw payloads."""
    key = require_tenant_prefix(tenant_id, object_key)
    if platform not in {"instagram", "facebook", "whatsapp"}:
        raise TenantPrefixViolation("unknown connection platform")
    root = tenant_prefix(tenant_id)
    prefixes = (
        f"{root}media/{connection_id}/",
        f"{root}inbox/thumbs/{connection_id}/",
        f"{root}fp/{platform}/{connection_id}/",
    )
    if not any(key.startswith(prefix) and len(key) > len(prefix) for prefix in prefixes):
        raise TenantPrefixViolation("object does not belong to this connection")
    return key
