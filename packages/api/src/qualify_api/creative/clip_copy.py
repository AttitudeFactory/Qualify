"""m-25388360 (PR 1): what a copy of an approved Clip is made of. Pure: no database, no
storage, nothing written; `ObjectGate.copy_object` does the copying of `files`.

Editing an approved Clip leaves it untouched and makes a NEW piece: the Clip and each of
its parts under ids derived from the attempt, with its own files (retention empties each
piece's folder, so two pieces never share one). `plan_clip_copy` says which files go
where and returns every brief and `params` with the new paths.

- **What is copied**: every file a brief or `params` names under the folder of a piece of
  the family (`t/{tenant}/generated/{piece}/`). The owner's own files (uploads, Galería,
  stock) and the reel cuts (`reel-windows/`, purged by their own 30-day age) are left as
  they are.
- **Where paths are rewritten**: only in fields that hold one (`key`, `url`, `media_url`,
  `*_key`, `*_keys`, `*_url`), never in free text. The final check refuses the plan when a
  source folder is still named anywhere in the result, so a path held by another field is
  an error and not a copy that loses its file in 90 days.
- **Destinations**: a revision folder `r{n}/` becomes `copied-r{n}/`, and one already
  copied is marked again (`copied-copied-r{n}/`), so copying a copy never puts two files
  on one key; a plan where two sources would share a destination is refused. The copy
  starts its own revisions and a build reuses a key already held
  (`R2ReadingMediaStore.keep_file`), so a copied `r2/local.mp4` must not sit where the
  copy's revision 2 writes. A file at the root of a piece's folder keeps its name: it is
  named by its content or fingerprint, and code reads that shape (`piece_sound_keys`).
- **Not inherited**: `media.owner_rebuild` (a failed build of the copy would undo a
  change on the approved Clip's parts) and, going back to the preview, `params.sound`
  (measured on the final, with files cut from it).
- **Parts** must have their final kept (`part_final` with `part_final_key`), or approving
  the copy would order and charge it again.
- **Speed provenance** holds `segments[N]:{key}` (`params.local.speed`): the key after the
  prefix is rewritten.
- **The Clip's final** replaced the approved video in place; the copy's version 1 is the
  preview again (`clip_final.preview_object_key` and `preview_local`), with no `draft`
  block; the rest of `params` (poster, size, seconds) is what the final wrote. Its parts
  keep theirs, already `part_final`, so approving the copy orders nothing.
- **Ids inside `params`** (`draft_id`, `asset_id`, …) stay: they record where each file
  came from.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid5

from qualify_creative.schemas import ContentBrief, ContentKind

from qualify_api.creative.contact_sheet import CONTACT_SHEET_PARAMS_KEY
from qualify_api.creative.draft_mode import DRAFT_FINAL, DRAFT_FINAL_READY, draft_state
from qualify_api.creative.part_join import PART_FINAL

#: Never change it: the ids of a repeated attempt depend on it.
_NAMESPACE = UUID("b7d0a1c4-5388-4360-9c0e-2f6a1d9e7c35")
#: What a copied revision folder `r{n}/` is renamed with.
COPIED = "copied"
_REVISION_FOLDER = re.compile(rf"(?:{COPIED}(?:-part-[0-9a-f-]{{36}})?-)*r\d+/")
#: A stretch's reference in the speed step's record (`video_pipeline.local._reference`).
_STRETCH_REF = re.compile(r"(segments\[\d+\]:)(.+)", re.DOTALL)

_PATH_FIELDS = frozenset({"key", "keys", "url", "media_url"})
_PATH_SUFFIXES = ("_key", "_keys", "_url")


class CopyRefusal(StrEnum):
    """Why a Clip cannot be copied (the words the owner reads belong to the caller)."""

    NOT_LOCAL_CLIP = "not_local_clip"
    AVATAR = "avatar"  # a copied avatar would be charged again
    CHARACTER_SCENES = "character_scenes"
    FINAL_NOT_READY = "final_not_ready"  # the Clip's own final
    PART_FINAL_NOT_READY = "part_final_not_ready"
    DESTINATION_CLASH = "destination_clash"  # a defect: two files on one key
    LEGACY_FILES = "legacy_files"  # files of the local store, from before R2
    SOURCE_PATH_LEFT = "source_path_left"  # a defect: a path this module does not know


class ClipCopyRefused(ValueError):
    def __init__(self, reason: CopyRefusal, detail: str = "") -> None:
        self.reason = reason
        super().__init__(f"{reason.value}: {detail}" if detail else reason.value)


@dataclass(frozen=True)
class PieceSource:
    """The Clip or one of its active parts, as stored: its draft, brief and the `params`
    and file of its current video."""

    draft_id: UUID
    brief: ContentBrief
    params: Mapping[str, Any]
    object_key: str


@dataclass(frozen=True)
class ClipFamily:
    clip: PieceSource
    parts: tuple[PieceSource, ...] = ()
    #: The Clip's other children (removed parts): not copied as pieces, but a file of
    #: theirs that is still named goes into the copy's folder.
    retired_part_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class FileCopy:
    source: str
    destination: str


@dataclass(frozen=True)
class PieceCopy:
    source_id: UUID
    draft_id: UUID
    brief: ContentBrief
    params: dict[str, Any]
    object_key: str


@dataclass(frozen=True)
class ClipCopy:
    clip: PieceCopy
    parts: tuple[PieceCopy, ...]  # in the family's order
    files: tuple[FileCopy, ...]  # sorted by source


def copy_id(tenant_id: UUID, attempt_key: UUID, source_id: UUID) -> UUID:
    """The id of `source_id`'s copy in this attempt: repeating the attempt gives it again."""
    return uuid5(_NAMESPACE, f"{tenant_id}:{attempt_key}:{source_id}")


def plan_clip_copy(tenant_id: UUID, attempt_key: UUID, family: ClipFamily) -> ClipCopy:
    """The copy of `family` for this attempt, or `ClipCopyRefused`. `family` is not
    modified."""
    _refuse_unsupported(family)
    pieces = (family.clip, *family.parts)
    ids = {p.draft_id: copy_id(tenant_id, attempt_key, p.draft_id) for p in pieces}
    clip_id = ids[family.clip.draft_id]

    #: source piece → (its copy's folder owner, what a copied revision folder is named)
    targets = {source: (new, COPIED) for source, new in ids.items()}
    for retired in family.retired_part_ids:
        tag = copy_id(tenant_id, attempt_key, retired)
        targets.setdefault(retired, (clip_id, f"{COPIED}-part-{tag}"))
    moved: dict[str, str] = {}

    def move(value: str) -> str:
        for source, (owner, mark) in targets.items():
            old = f"t/{tenant_id}/generated/{source}/"
            if value.startswith(old):
                rest = value[len(old) :]
                if _REVISION_FOLDER.match(rest):
                    rest = f"{mark}-{rest}"
                return moved.setdefault(value, f"t/{tenant_id}/generated/{owner}/{rest}")
            if value.startswith(f"generated/{tenant_id}/{source}/"):
                raise ClipCopyRefused(CopyRefusal.LEGACY_FILES)
        return value

    def copied(piece: PieceSource, params: Mapping[str, Any], object_key: str) -> PieceCopy:
        brief = piece.brief.model_dump(mode="json")
        brief["media"].pop("owner_rebuild", None)
        part = brief["media"].get("part")
        if part and part.get("follows_try"):
            follows = UUID(part["follows_try"])
            part["follows_try"] = str(ids.get(follows, follows))
        rekeyed = _rekey(params, "", move)
        _rekey_speed(rekeyed, move)
        return PieceCopy(
            source_id=piece.draft_id,
            draft_id=ids[piece.draft_id],
            brief=ContentBrief.model_validate(
                _rekey(brief, "", move), context={"preserve_stored_logo_mode": True}
            ),
            params=rekeyed,
            object_key=move(object_key),
        )

    clip = copied(family.clip, *_preview_of(family.clip))
    parts = tuple(copied(p, p.params, p.object_key) for p in family.parts)
    _refuse_source_paths(tenant_id, tuple(targets), (clip, *parts))
    if len(set(moved.values())) != len(moved):
        raise ClipCopyRefused(CopyRefusal.DESTINATION_CLASH)
    return ClipCopy(
        clip=clip,
        parts=parts,
        files=tuple(FileCopy(source, moved[source]) for source in sorted(moved)),
    )


def _refuse_unsupported(family: ClipFamily) -> None:
    for piece in (family.clip, *family.parts):
        media, kind = piece.brief.media, piece.brief.kind
        final = piece.params.get("clip_final")
        built = [piece.params.get("local")]
        if isinstance(final, Mapping):
            built.append(final.get("preview_local"))
        laid = {name for local in built if isinstance(local, Mapping) for name in local}
        if (
            media.clip_avatar_block
            or media.clip_avatar_plan
            or kind in (ContentKind.AVATAR_VIDEO, ContentKind.ANIMATED_AVATAR_VIDEO)
            or "avatar_blocks" in laid
        ):
            raise ClipCopyRefused(CopyRefusal.AVATAR)
        if (
            media.character_scenes
            or kind is ContentKind.CHARACTER_SCENE
            or "character_scenes" in laid
        ):
            raise ClipCopyRefused(CopyRefusal.CHARACTER_SCENES)
    # what can never be copied, before what only has to be waited for
    brief = family.clip.brief
    if brief.kind is not ContentKind.CLIP or brief.media.clip_reference_mode != "local":
        raise ClipCopyRefused(CopyRefusal.NOT_LOCAL_CLIP)
    for part in family.parts:
        block = draft_state(part.params)
        if block is not None and (
            block.get("status") != PART_FINAL or not block.get("part_final_key")
        ):
            raise ClipCopyRefused(CopyRefusal.PART_FINAL_NOT_READY)


def _preview_of(clip: PieceSource) -> tuple[dict[str, Any], str]:
    """The Clip's `params` and file without its final: what its version 1 was."""
    params = dict(clip.params)
    block = draft_state(params)
    final = params.pop("clip_final", None)
    if block is None and final is None:
        return params, clip.object_key
    if (
        not isinstance(final, Mapping)
        or block is None
        or block.get("status") not in (DRAFT_FINAL_READY, DRAFT_FINAL)
        or not final.get("preview_object_key")
        or not isinstance(final.get("preview_local"), Mapping)
    ):
        raise ClipCopyRefused(CopyRefusal.FINAL_NOT_READY)
    del params["draft"]
    params.pop(CONTACT_SHEET_PARAMS_KEY, None)  # the final's sheet, not the preview's
    params["local"] = final["preview_local"]
    params.pop("sound", None)  # of the final: the copy measures its own when asked
    return params, str(final["preview_object_key"])


def _is_path_field(name: str) -> bool:
    return name in _PATH_FIELDS or name.endswith(_PATH_SUFFIXES)


def _rekey(value: Any, name: str, move: Callable[[str], str]) -> Any:
    """A copy of a JSON value with `move` applied to the strings of path fields (a list
    takes the name of its field)."""
    if isinstance(value, Mapping):
        return {key: _rekey(item, str(key), move) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_rekey(item, name, move) for item in value]
    if isinstance(value, str) and _is_path_field(name):
        return move(value)
    return value


def _rekey_speed(params: dict[str, Any], move: Callable[[str], str]) -> None:
    """`params.local.speed.segments[].source` (`segments[N]:{key}`), in place on the
    rekeyed copy."""
    local = params.get("local")
    speed = local.get("speed") if isinstance(local, Mapping) else None
    for stretch in (speed.get("segments") or ()) if isinstance(speed, Mapping) else ():
        found = _STRETCH_REF.fullmatch(str(stretch.get("source") or ""))
        if found:
            stretch["source"] = found[1] + move(found[2])


def _strings(value: Any, at: str) -> Iterator[tuple[str, str]]:
    """Every string of a JSON value, dict keys included, with where it is."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            yield at, str(key)
            yield from _strings(item, f"{at}.{key}")
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item, f"{at}[]")
    elif isinstance(value, str):
        yield at, value


def _refuse_source_paths(
    tenant_id: UUID, source_ids: tuple[UUID, ...], pieces: tuple[PieceCopy, ...]
) -> None:
    needles = [
        needle
        for source in source_ids
        for needle in (f"{tenant_id}/generated/{source}/", f"generated/{tenant_id}/{source}/")
    ]
    for piece in pieces:
        result = {
            "brief": piece.brief.model_dump(mode="json"),
            "params": piece.params,
            "object_key": piece.object_key,
        }
        for at, text in _strings(result, str(piece.source_id)):
            if any(needle in text for needle in needles):
                # where, never the path itself
                raise ClipCopyRefused(CopyRefusal.SOURCE_PATH_LEFT, at)
