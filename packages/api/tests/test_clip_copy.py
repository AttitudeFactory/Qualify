"""m-25388360 (PR 1): what a copy of an approved Clip is made of (`creative.clip_copy`).
Pure: the stored shapes are built with the code that writes them (`final_write`,
`part_final_media`), no database, no storage."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import (
    ClipLogo,
    ContentBrief,
    ContentFormat,
    ContentKind,
    MediaInputs,
    PartRef,
    SourceSegment,
)
from qualify_creative.video import prepare

from qualify_api.creative import clip_copy as cc
from qualify_api.creative.clip_avatar import GeneratedSource, with_owner_rebuild
from qualify_api.creative.clip_final import ChildFinal, final_write
from qualify_api.creative.media import MediaOutcome, MediaWrite
from qualify_api.creative.part_final import part_final_media
from qualify_api.creative.piece_sound_keys import piece_sound_key, piece_sound_seconds
from qualify_api.creative.video_pipeline import local, local_sources

from .test_clip_ai_parts import _clip, _own
from .test_content_service import TENANT_ID, make_brief
from .test_video_pipeline_local import SIZE, ReadingStore, _local_clip, _stamped, _video_bytes

ATTEMPT = UUID("aaaaaaaa-0000-4000-8000-000000000001")
CLIP = UUID("c1111111-0000-4000-8000-000000000001")
FIRST = UUID("d1111111-0000-4000-8000-000000000001")
SECOND = UUID("d2222222-0000-4000-8000-000000000002")
REMOVED = UUID("e1111111-0000-4000-8000-000000000001")
OWN = f"uploads/{TENANT_ID}/mine.mp4"
STOCK = f"t/{TENANT_ID}/stock/1/video.mp4"
REEL_CUT = f"reel-windows/{TENANT_ID}/{SECOND}/source-window-{uuid4()}-0-4.mp4"


def _key(piece: UUID, name: str) -> str:
    return f"t/{TENANT_ID}/generated/{piece}/{name}"


FIRST_PREVIEW = _key(FIRST, "r1/video.mp4")
FIRST_RAW = _key(FIRST, "r1/vendor-raw.mp4")
FIRST_1080 = _key(FIRST, "r1/final-1080.mp4")
SECOND_PREVIEW = _key(SECOND, "r2/video.mp4")
CLIP_PREVIEW = _key(CLIP, "r1/local.mp4")
CLIP_FINAL = _key(CLIP, "r1/final-local.mp4")


def _write(key: str, params: dict[str, Any]) -> MediaWrite:
    return MediaWrite(
        position=0,
        media_type="video",
        media_url=key,
        object_key=key,
        width=1080,
        height=1920,
        aspect_ratio="9:16",
        model_id="m",
        provider="local",
        params=params,
    )


def _part(piece: UUID, preview: str, part: PartRef, params: dict[str, Any]) -> cc.PieceSource:
    brief = make_brief(
        variants=1,
        kind=ContentKind.CLIP,
        format=ContentFormat.REELS_9_16,
        media=MediaInputs(
            duration_seconds=5,
            part=part,
            clip_reference_mode="extend" if part.mode == "extend" else "motion",
        ),
    )
    return cc.PieceSource(piece, brief, params, preview)


def _first_part() -> cc.PieceSource:
    params = {
        "thumbnail_key": _key(FIRST, "r1/first-frame.jpg"),
        "part": {"index": 1, "raw_key": FIRST_RAW, "clean_key": FIRST_PREVIEW},
        "draft": {"finish": "clip", "status": "ready"},
    }
    asset = SimpleNamespace(
        params=params,
        object_key=FIRST_PREVIEW,
        media_url=FIRST_PREVIEW,
        position=0,
        width=480,
        height=854,
        aspect_ratio="9:16",
    )
    final = part_final_media(asset, params["draft"], {"key": FIRST_1080}, 1)
    part = PartRef(index=1, mode="reference", seconds=5)
    return _part(FIRST, FIRST_PREVIEW, part, final.params)


def _second_part(follows_try: UUID | None = None) -> cc.PieceSource:
    part = PartRef(index=2, mode="extend", seconds=5, follows_try=follows_try)
    params = {
        "thumbnail_key": _key(SECOND, "r2/first-frame.jpg"),
        "part": {
            "index": 2,
            "raw_key": _key(SECOND, "r2/vendor-raw.mp4"),
            "clean_key": SECOND_PREVIEW,
            "extend": {
                "source_draft_id": str(FIRST),
                "source_key": FIRST_RAW,  # «Sigue a la anterior»: cited between parts
                "sent_key": _key(SECOND, "r2/extend-source-x.mp4"),
            },
            "window": {"key": REEL_CUT},
        },
    }
    return _part(SECOND, SECOND_PREVIEW, part, params)


def _clip_piece(*, final: bool = True, **params_over: Any) -> cc.PieceSource:
    brief = _clip(
        segments=(_own(4.0, OWN), _own(3.0, FIRST_PREVIEW), _own(2.0, SECOND_PREVIEW)),
        entries=(),
    )
    preview = _write(
        CLIP_PREVIEW,
        {
            "thumbnail_key": _key(CLIP, "r1/first-frame.jpg"),
            "local": {"segments": [{"key": OWN}, {"key": FIRST_PREVIEW}], "cost_usd": "0"},
            **params_over,
        },
    )
    if not final:
        return cc.PieceSource(CLIP, brief, preview.params, CLIP_PREVIEW)
    written = final_write(
        _write(
            CLIP_FINAL,
            {
                "thumbnail_key": _key(CLIP, "r1/final-first-frame.jpg"),
                "local": {"segments": [{"key": OWN}, {"key": FIRST_1080}]},
            },
        ),
        block={},
        preview=preview,
        revision=1,
        digest="f" * 64,
        finals=[
            ChildFinal(
                kind="ai_part",
                draft_id=FIRST,
                slot=1,
                revision=1,
                asset_id=uuid4(),
                preview_key=FIRST_PREVIEW,
                final_key=FIRST_1080,
            )
        ],
    )
    return cc.PieceSource(CLIP, brief, written.params, written.object_key)


def _family(**over: Any) -> cc.ClipFamily:
    return replace(cc.ClipFamily(_clip_piece(), (_first_part(), _second_part())), **over)


def _plan(family: cc.ClipFamily | None = None) -> cc.ClipCopy:
    return cc.plan_clip_copy(TENANT_ID, ATTEMPT, family or _family())


def _new(piece: UUID, name: str) -> str:
    return _key(cc.copy_id(TENANT_ID, ATTEMPT, piece), name)


def _refused(family: cc.ClipFamily) -> cc.CopyRefusal:
    with pytest.raises(cc.ClipCopyRefused) as refused:
        _plan(family)
    return refused.value.reason


def test_ids_are_stable_and_differ_by_business_attempt_and_source() -> None:
    assert cc.copy_id(TENANT_ID, ATTEMPT, CLIP) == cc.copy_id(TENANT_ID, ATTEMPT, CLIP)
    others = {
        cc.copy_id(TENANT_ID, ATTEMPT, CLIP),
        cc.copy_id(uuid4(), ATTEMPT, CLIP),
        cc.copy_id(TENANT_ID, uuid4(), CLIP),
        cc.copy_id(TENANT_ID, ATTEMPT, FIRST),
    }
    assert len(others) == 4 and CLIP not in others
    assert _plan() == _plan()


def test_the_approved_final_is_left_behind_and_version_one_is_the_preview() -> None:
    copy = _plan()
    assert copy.clip.object_key == _new(CLIP, "copied-r1/local.mp4")
    assert "draft" not in copy.clip.params and "clip_final" not in copy.clip.params
    assert copy.clip.params["local"] == {
        "segments": [{"key": OWN}, {"key": _new(FIRST, "copied-r1/video.mp4")}],
        "cost_usd": "0",
    }
    assert CLIP_FINAL not in {file.source for file in copy.files}
    # the preview's poster is not recorded once the final replaced it: the final's is kept
    assert copy.clip.params["thumbnail_key"] == _new(CLIP, "copied-r1/final-first-frame.jpg")


def test_each_piece_gets_its_own_files_and_the_cross_references_follow() -> None:
    copy = _plan()
    first, second = copy.parts
    assert [s.key for s in copy.clip.brief.media.segments] == [
        OWN,
        _new(FIRST, "copied-r1/video.mp4"),
        _new(SECOND, "copied-r2/video.mp4"),
    ]
    assert first.object_key == _new(FIRST, "copied-r1/video.mp4")
    assert first.params["draft"]["status"] == "part_final"  # nothing to order again
    assert first.params["draft"]["part_final_key"] == _new(FIRST, "copied-r1/final-1080.mp4")
    extend = second.params["part"]["extend"]
    assert extend["source_key"] == _new(FIRST, "copied-r1/vendor-raw.mp4")
    assert extend["sent_key"] == _new(SECOND, "copied-r2/extend-source-x.mp4")
    assert extend["source_draft_id"] == str(FIRST)  # provenance
    moved = {file.source: file.destination for file in copy.files}
    assert moved[FIRST_1080] == _new(FIRST, "copied-r1/final-1080.mp4")
    assert len(set(moved.values())) == len(moved) == 10
    assert [p.source_id for p in (copy.clip, first, second)] == [CLIP, FIRST, SECOND]


def test_the_owners_files_and_reel_cuts_are_left_as_they_are() -> None:
    copy = _plan()
    assert copy.clip.brief.media.segments[0].key == OWN
    assert copy.parts[1].params["part"]["window"]["key"] == REEL_CUT
    assert not {OWN, STOCK, REEL_CUT} & {file.source for file in copy.files}


def test_nothing_of_the_source_folders_is_left_and_the_input_is_not_modified() -> None:
    family = _family()
    before = repr(family)
    copy = _plan(family)
    assert repr(family) == before
    result = repr((copy.clip, copy.parts))
    for piece in (CLIP, FIRST, SECOND):
        assert f"generated/{piece}/" not in result


def test_a_path_in_a_field_that_is_not_one_is_detected() -> None:
    clip = _clip_piece(final=False, note=f"see {FIRST_PREVIEW}")
    assert _refused(_family(clip=clip)) is cc.CopyRefusal.SOURCE_PATH_LEFT
    clip = _clip_piece(final=False, by_file={FIRST_PREVIEW: 1})
    assert _refused(_family(clip=clip)) is cc.CopyRefusal.SOURCE_PATH_LEFT


def test_free_text_is_never_rewritten() -> None:
    note = f"t/{TENANT_ID}/generated/{uuid4()}/not-ours.mp4"
    clip = _clip_piece(final=False, note=note)
    assert _plan(_family(clip=clip)).clip.params["note"] == note


def test_a_removed_parts_file_goes_into_the_copys_folder() -> None:
    old = _key(REMOVED, "r1/video.mp4")
    sound = piece_sound_key(TENANT_ID, FIRST, "a" * 16, 4.0, ".mp3")
    clip = _clip_piece(final=False, old_key=old, sound_key=sound)
    copy = _plan(_family(clip=clip, retired_part_ids=(REMOVED,)))
    tag = cc.copy_id(TENANT_ID, ATTEMPT, REMOVED)
    assert copy.clip.params["old_key"] == _new(CLIP, f"copied-part-{tag}-r1/video.mp4")
    # a piece sound keeps the shape its seconds are read from
    assert piece_sound_seconds(copy.clip.params["sound_key"]) == 4.0


def test_the_try_a_part_follows_is_the_copy_of_that_part() -> None:
    copy = _plan(_family(parts=(_first_part(), _second_part(follows_try=FIRST))))
    assert copy.parts[1].brief.media.part.follows_try == copy.parts[0].draft_id


def test_a_clip_whose_final_is_not_there_yet_is_refused() -> None:
    clip = _clip_piece()
    for status in ("pending", "failed"):
        params = {**clip.params, "draft": {**clip.params["draft"], "status": status}}
        family = _family(clip=replace(clip, params=params))
        assert _refused(family) is cc.CopyRefusal.FINAL_NOT_READY


def test_files_of_the_local_store_are_refused() -> None:
    clip = _clip_piece(final=False, old_key=f"generated/{TENANT_ID}/{CLIP}/video.mp4")
    assert _refused(_family(clip=clip)) is cc.CopyRefusal.LEGACY_FILES


def test_a_clip_with_an_avatar_is_refused() -> None:
    clip = _clip_piece(final=False)
    for media_over in ({"clip_avatar_block": True},):
        media = clip.brief.media.model_copy(update=media_over)
        brief = clip.brief.model_copy(update={"media": media})
        family = _family(clip=replace(clip, brief=brief))
        assert _refused(family) is cc.CopyRefusal.AVATAR
    laid = _clip_piece(local={"avatar_blocks": [{}]})  # seen in the preview under the final
    assert _refused(_family(clip=laid)) is cc.CopyRefusal.AVATAR


def test_a_clip_with_character_scenes_is_refused() -> None:
    laid = _clip_piece(final=False, local={"character_scenes": [{}]})
    assert _refused(_family(clip=laid)) is cc.CopyRefusal.CHARACTER_SCENES


def test_only_a_local_clip_is_copied() -> None:
    clip = _clip_piece(final=False)
    brief = clip.brief.model_copy(update={"kind": ContentKind.STATIC_FLYER})
    assert _refused(_family(clip=replace(clip, brief=brief))) is cc.CopyRefusal.NOT_LOCAL_CLIP


def _built(store: Any, brief: ContentBrief, piece: UUID, revision: int) -> MediaOutcome:
    """What the worker's local build writes, with the real `produce_local`."""

    def save(name: str, data: bytes, content_type: str) -> str:
        key = _key(piece, f"r{revision}/{name}")
        store.write(key, data)
        return key

    save.optional = save  # type: ignore[attr-defined]
    outcome = local.produce_local(
        tenant_id=TENANT_ID,
        draft_id=piece,
        brief=_stamped(brief),
        store=store,
        save=save,
        generated_sources={
            s.key: GeneratedSource(
                object_key=s.key,
                block_id=FIRST,
                clip_id=None,
                kind="ai_part",
                revision=1,
                asset_id=uuid4(),
                provider="seedance",
                model_id="m",
                model_revision=None,
                seconds=s.end_s,
                pipeline_version="v",
                block=False,
                ai_part={"mode": "reference", "seconds": 4},
            )
            for s in brief.media.segments
        },
    )
    assert outcome.failure is None, outcome.detail
    return outcome


def test_the_params_a_real_local_build_writes_can_be_copied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The speed step records each stretch as `segments[N]:{key}`, in the preview and in
    the final: every Clip with an AI part has it."""
    jobs = local_sources.InMemoryLocalSourceJobs()
    monkeypatch.setattr(local_sources, "default_jobs", lambda: jobs)
    monkeypatch.setattr(prepare, "TARGET_SIZE", SIZE)
    store = ReadingStore({FIRST_PREVIEW: _video_bytes(4.0), FIRST_1080: _video_bytes(4.0)})

    def brief(key: str) -> ContentBrief:
        return _local_clip(SourceSegment(key=key, start_s=0, end_s=4.0))

    preview = _built(store, brief(FIRST_PREVIEW), CLIP, 1).media[0]
    assert preview.params["local"]["speed"]["segments"][0]["source"] == (
        f"segments[0]:{FIRST_PREVIEW}"
    )
    final = _built(store, brief(FIRST_1080), CLIP, 2).media[0]
    written = final_write(final, block={}, preview=preview, revision=1, digest="f" * 64, finals=[])

    for params, object_key in (
        (preview.params, preview.object_key),
        (written.params, written.object_key),
    ):
        clip = cc.PieceSource(CLIP, brief(FIRST_PREVIEW), params, object_key)
        copy = _plan(cc.ClipFamily(clip, (_first_part(),)))
        stretch = copy.clip.params["local"]["speed"]["segments"][0]
        assert stretch["source"] == f"segments[0]:{_new(FIRST, 'copied-r1/video.mp4')}"
        assert copy.clip.object_key == _new(CLIP, "copied-r1/local.mp4")


def _copy_of(copy: cc.ClipCopy) -> cc.ClipFamily:
    pieces = [
        cc.PieceSource(p.draft_id, p.brief, p.params, p.object_key)
        for p in (copy.clip, *copy.parts)
    ]
    return cc.ClipFamily(pieces[0], tuple(pieces[1:]))


def test_copying_a_copy_never_puts_two_files_on_one_key() -> None:
    first = _plan()
    family = _copy_of(first)
    # the copy was built again: its own `r1/`, beside the `copied-r1/` it came with
    again = _key(family.clip.draft_id, "r1/local.mp4")
    clip = replace(family.clip, params={**family.clip.params, "new_key": again})
    second = cc.plan_clip_copy(TENANT_ID, uuid4(), replace(family, clip=clip))
    new = f"t/{TENANT_ID}/generated/{second.clip.draft_id}/"
    assert second.clip.object_key == f"{new}copied-copied-r1/local.mp4"
    assert second.clip.params["new_key"] == f"{new}copied-r1/local.mp4"
    destinations = [file.destination for file in second.files]
    assert len(set(destinations)) == len(destinations)


def test_two_files_that_would_share_a_destination_are_refused() -> None:
    clip = _clip_piece(
        final=False,
        a_key=_key(CLIP, "join-abc.mp4"),
        b_key=_key(REMOVED, "join-abc.mp4"),
    )
    family = _family(clip=clip, retired_part_ids=(REMOVED,))
    assert _refused(family) is cc.CopyRefusal.DESTINATION_CLASH


def test_the_owners_rebuild_mark_is_not_inherited() -> None:
    def marked(piece: cc.PieceSource) -> cc.PieceSource:
        return replace(piece, brief=with_owner_rebuild(piece.brief, 2, restore_on_failure=True))

    family = _family(
        clip=marked(_clip_piece()), parts=(marked(_first_part()), marked(_second_part()))
    )
    copy = _plan(family)
    assert [p.brief.media.owner_rebuild for p in (copy.clip, *copy.parts)] == [None] * 3


@pytest.mark.parametrize(
    "block",
    [
        {"status": "ready"},
        {"status": "failed"},
        {"status": "final_pending"},
        {"status": "part_final"},  # no file recorded
    ],
)
def test_a_part_without_its_final_kept_is_refused(block: dict[str, Any]) -> None:
    part = _first_part()
    part = replace(part, params={**part.params, "draft": block})
    family = _family(parts=(part, _second_part()))
    assert _refused(family) is cc.CopyRefusal.PART_FINAL_NOT_READY


def test_the_finals_measured_sound_is_left_behind() -> None:
    sound = {"files": [{"key": _key(CLIP, "sound-x.mp3"), "source_key": CLIP_FINAL}]}
    clip = _clip_piece()
    copy = _plan(_family(clip=replace(clip, params={**clip.params, "sound": sound})))
    assert "sound" not in copy.clip.params
    assert CLIP_FINAL not in {file.source for file in copy.files}


def test_what_can_never_be_copied_is_said_before_what_has_to_be_waited_for() -> None:
    family = _family()
    part = family.parts[0]
    unfinished = replace(part, params={**part.params, "draft": {"status": "draft"}})
    clip = family.clip
    brief = clip.brief.model_copy(
        update={"media": clip.brief.media.model_copy(update={"clip_reference_mode": "edit"})}
    )
    assert _refused(replace(family, parts=(unfinished,))) == cc.CopyRefusal.PART_FINAL_NOT_READY
    assert (
        _refused(replace(family, clip=replace(clip, brief=brief), parts=(unfinished,)))
        == cc.CopyRefusal.NOT_LOCAL_CLIP
    )


def test_a_copy_keeps_the_clips_logo() -> None:
    """m-25454614: the file is the Brand Kit's, not the piece's: named as it was."""
    key = f"t/{TENANT_ID}/brand/{uuid4()}/logo.png"
    logo = ClipLogo(x=0.5, y=0.2, width=0.3)
    clip = _clip_piece()
    media = clip.brief.media.model_copy(update={"brand_logo_key": key, "clip_logo": logo})
    clip = replace(clip, brief=clip.brief.model_copy(update={"media": media}))
    copy = _plan(_family(clip=clip))
    assert copy.clip.brief.media.clip_logo == logo
    assert copy.clip.brief.media.brand_logo_key == key
    assert key not in {file.source for file in copy.files}
