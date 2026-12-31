"""m-25389196 against Postgres: a made Clip read by the editor, changed with its
operations and saved with `rearrange`. `problems` and the server agree on what can be
saved, and what is saved is read back as it was sent. No vendor, no render, no R2."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from qualify_api.creative.clip_ai_part_actions import ClipAiPartActions
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.queue_dispatch import SWITCH
from qualify_api.creative.video_pipeline.recipe import RecipeRefused
from qualify_creative.schemas import EffectUse, VideoPartPlan, VideoTextLayer
from qualify_shared.db.session import tenant_session
from sqlalchemy import text

from packages.api.tests.test_clip_ai_part_actions_db import _world as _parts_world
from packages.api.tests.test_clip_ai_part_add_db import _made_clip
from packages.api.tests.test_clip_edit_save_db import _brief, _laid, _new_version_made, _save
from packages.api.tests.test_clip_mixed_db import _assembled, _made

from . import clip_editor_vm as cevm
from . import clip_made_editor_provider as provider
from . import clip_made_editor_rows_vm as rows_vm
from . import clip_made_editor_vm as vm
from . import clip_texts_vm as ctv
from . import creative_provider

pytestmark = pytest.mark.db

# The made Clip: the owner's video (0-4 s), an avatar, an AI part and another one that
# blends into it.


def _read(world: dict[str, Any]) -> provider.MadeClipRead:
    read = provider.read_made_clip(world["tenant"], world["made"].clip_id)
    assert read is not None and read.reason == "" and read.clip is not None
    return read


def _measured(world: dict[str, Any]) -> None:
    """Each part's video records how long it came out, as the worker does."""
    with tenant_session(world["tenant"]) as session:
        for part in world["made"].part_ids:
            session.execute(
                text(
                    "UPDATE image_assets SET params = jsonb_set(params, '{part,made_seconds}', "
                    "'5') WHERE draft_id = :d"
                ),
                {"d": part},
            )


def _clip_made(
    monkeypatch: pytest.MonkeyPatch, *, dressed: bool = False, measured: bool = True
) -> dict[str, Any]:
    """`dressed`: saved once with smoke over the owner's video and, on the last block, a
    text with no end."""
    world = _made(monkeypatch)
    _assembled(world)
    _laid(world)
    if measured:
        _measured(world)
    if dressed:
        last = vm.block_spans(_read(world).clip)["block-4"]
        _save(
            world,
            _brief(world).media.segments,
            text_layers=(VideoTextLayer(text="Ven", start_s=last[0] + 1),),
            effects=(EffectUse(effect_id="humo_capa", version=1, start_s=1, end_s=3),),
        )
        _new_version_made(world)
    return world


def _trim(clip: vm.MadeClip, block_id: str, seconds: float) -> vm.Edit:
    start = next(b for b in clip.blocks if b.id == block_id).segment.start_s
    return vm.trim_block(clip, block_id, start, start + seconds)


def _over_the_avatar(clip: vm.MadeClip) -> vm.Edit:
    start, _end = vm.block_spans(clip)["block-2"]
    return vm.add_effect(
        clip,
        EffectUse(effect_id="brasas_capa", version=1, start_s=start + 1, end_s=start + 2),
    )


def _only_a_second(clip: vm.MadeClip) -> vm.Edit:
    for block_id in ("block-2", "block-3", "block-4"):
        clip = vm.remove_block(clip, block_id).clip
    return _trim(clip, "block-1", 1)


def _texts_on_top(clip: vm.MadeClip) -> vm.Edit:
    for words in ("uno", "dos"):
        clip = vm.add_text(clip, VideoTextLayer(text=words, start_s=0, end_s=2)).clip
    return vm.Edit(clip)


def _join_longer_than_its_block(clip: vm.MadeClip) -> vm.Edit:
    clip = vm.remove_block(clip, "block-2").clip
    clip = _trim(clip, "block-3", 1).clip
    long = EffectUse(effect_id="fundido", version=2, params={"duration_s": 0.8})
    return vm.set_join(clip, "block-3", long)


def _moved_text(clip: vm.MadeClip) -> vm.Edit:
    """As the panel and the track do it: placed, earlier, with other words."""
    item, total = clip.texts[0], vm.total_seconds(clip)
    was = rows_vm.text_use(item)
    uses = ctv.set_place([was], item.id, "top")
    uses = ctv.shift_text(uses, rows_vm.media(clip), item.id, -1.5)
    uses = ctv.set_layout(uses, item.id, "band")
    value = rows_vm.text_value(item.value, was, uses[0], total)
    return vm.type_text(vm.change_text(clip, item.id, value).clip, item.id, "Ven hoy ", value)


def _new_text(clip: vm.MadeClip) -> vm.Edit:
    items = rows_vm.media(clip)
    uses, _uid, why = ctv.text_from_playhead(
        [rows_vm.text_use(t) for t in clip.texts], items, playhead=2.0
    )
    assert why == ""
    value = rows_vm.new_text(uses[-1], vm.total_seconds(clip))
    clip = vm.add_text(clip, value, blank=True).clip
    return vm.type_text(clip, clip.texts[-1].id, "Hola", clip.texts[-1].value)


def _new_effects(clip: vm.MadeClip) -> vm.Edit:
    """Embers on every part but the avatar: right up to it, on both sides."""
    total = vm.total_seconds(clip)
    parts = rows_vm.effect_part_ids(clip)
    for group in cevm.part_groups(rows_vm.media(clip), parts):
        bounds = rows_vm.effect_bounds(*rows_vm.group_seconds(clip, group), total)
        clip = vm.add_effect(clip, EffectUse(effect_id="brasas_capa", version=1, **bounds)).clip
    return vm.Edit(clip)


def _moved_effect(clip: vm.MadeClip) -> vm.Edit:
    """Smoke taken as far as it goes towards the avatar."""
    start, end, _why = rows_vm.effect_time(clip, "effect-1", 1.0, 30.0)
    bounds = rows_vm.effect_bounds(start, end, vm.total_seconds(clip))
    return vm.change_effect(clip, "effect-1", clip.effects[0].value.model_copy(update=bounds))


CASES: dict[str, tuple[bool, Callable[[vm.MadeClip], vm.Edit], bool]] = {
    # name: (dressed, edit, can be saved)
    "unchanged": (False, lambda c: vm.Edit(c), True),
    "moved": (False, lambda c: vm.move_block(c, "block-1", 2), True),
    "removed": (False, lambda c: vm.remove_block(c, "block-3"), True),
    "own_trimmed": (False, lambda c: _trim(c, "block-1", 3), True),
    "part_trimmed": (False, lambda c: _trim(c, "block-3", 4), True),
    "last_text_moved": (True, lambda c: vm.move_block(c, "block-4", 0), True),
    "avatar_moved": (True, lambda c: vm.move_block(c, "block-2", 3), True),
    "avatar_removed": (True, lambda c: vm.remove_block(c, "block-2"), True),
    "text_changed": (True, _moved_text, True),
    "text_added": (True, _new_text, True),
    "text_removed": (True, lambda c: vm.remove_text(c, "text-1"), True),
    "effects_added": (True, _new_effects, True),
    "effect_moved": (True, _moved_effect, True),
    "effect_removed": (True, lambda c: vm.remove_effect(c, "effect-1"), True),
    "effect_over_avatar": (False, _over_the_avatar, False),
    "too_short": (False, _only_a_second, False),
    "texts_on_top": (False, _texts_on_top, False),
    "join_longer_than_block": (False, _join_longer_than_its_block, False),
    "over_a_minute": (False, lambda c: _trim(c, "block-1", 60), False),
}


@pytest.mark.parametrize("name", CASES)
def test_the_editor_and_the_server_agree_on_what_is_saved(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    dressed, change, can_save = CASES[name]
    world = _clip_made(monkeypatch, dressed=dressed)
    tenant = world["tenant"]
    read = _read(world)
    edit = change(read.clip)
    assert edit.problem == ""
    found = vm.problems(edit.clip, tenant)
    sent = vm.save_args(edit.clip)

    try:
        ClipAiPartActions(world["content"]).rearrange(
            tenant_id=tenant,
            user_id=world["user"],
            clip_id=world["made"].clip_id,
            expected_revision=read.revision,
            **sent,
        )
        refused: tuple[str, ...] = ()
    except RecipeRefused as error:
        refused = tuple(problem.code for problem in error.problems)
    except ClipAiPartsRefused as error:
        refused = (error.code,)
    except Exception as error:  # the avatar rules raise their own
        refused = (getattr(error, "code", type(error).__name__),)

    assert (found == (), refused == ()) == (can_save, can_save), (found, refused)
    if not can_save:
        assert set(refused) <= set(found)
        return
    if name == "last_text_moved":  # no end before: now it ends with its block, moved first
        assert (sent["text_layers"][0].start_s, sent["text_layers"][0].end_s) == (1.0, 5.0)
    stored = vm.save_args(read.clip)
    if name.startswith("text"):  # what was not touched goes back as it was
        assert (sent["segments"], sent["effects"]) == (stored["segments"], stored["effects"])
    if name.startswith("effect"):
        assert sent["segments"] == stored["segments"]
        assert sent["text_layers"] == stored["text_layers"]
    if name == "effects_added":
        assert sent["effects"][0] == stored["effects"][0]
    _new_version_made(world)
    again = vm.save_args(_read(world).clip)
    assert again == sent


def test_both_refuse_to_trim_an_avatar(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _clip_made(monkeypatch)
    read = _read(world)
    avatar = read.clip.blocks[1]
    assert avatar.kind == "avatar"

    edit = vm.trim_block(read.clip, avatar.id, 0, 2)
    segments = list(vm.save_args(read.clip)["segments"])
    segments[1] = segments[1].model_copy(update={"end_s": 2.0})

    assert edit.problem == "avatar_not_trimmable"
    with pytest.raises(ClipAiPartsRefused) as refused:
        _save(world, segments, expected_revision=read.revision)
    assert refused.value.code == "avatar_trim"


def test_both_refuse_to_trim_a_part_of_unknown_length(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _clip_made(monkeypatch, measured=False)
    read = _read(world)

    edit = _trim(read.clip, "block-3", 4)
    segments = list(vm.save_args(read.clip)["segments"])
    segments[2] = segments[2].model_copy(update={"end_s": 4.0})

    assert edit.problem == "trim_unknown_length"
    with pytest.raises(ClipAiPartsRefused) as refused:
        _save(world, segments, expected_revision=read.revision)
    assert refused.value.code == "trim_unknown_length"


def test_both_refuse_with_the_queue_off(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _clip_made(monkeypatch)
    read = _read(world)
    monkeypatch.setenv(SWITCH, "inline")

    closed = provider.read_made_clip(world["tenant"], world["made"].clip_id)
    with pytest.raises(ClipAiPartsRefused) as refused:
        _save(world, vm.save_args(read.clip)["segments"], expected_revision=read.revision)

    assert closed is not None and (closed.reason, closed.clip) == ("queue_off", None)
    assert refused.value.code == "queue_off"


@pytest.mark.parametrize("taken_out", [True, False])
def test_adding_a_part_does_not_bring_back_the_one_taken_out(
    monkeypatch: pytest.MonkeyPatch, taken_out: bool
) -> None:
    """Taken out, saved, and another one added: the Clip waits for the new one, and the list
    of its parts says only what it plays or waits for."""
    world = _parts_world(monkeypatch)
    tenant = world["tenant"]
    made, _file = _made_clip(world)
    _laid({**world, "made": made, "repo": world["content"].repository})
    old = made.part_ids[0]
    edited = {**world, "made": made, "repo": world["content"].repository}
    if taken_out:
        kept = [s for s in _brief(edited).media.segments if str(old) not in s.key]
        assert len(kept) < len(_brief(edited).media.segments)
        _save(edited, kept)
        _new_version_made(edited)
    new = world["actions"].add_part(
        tenant_id=tenant,
        user_id=world["user"],
        clip_id=made.clip_id,
        entry=VideoPartPlan(mode="reference", seconds=4, description="Las manos amasando"),
        position=1,
        request_key=uuid4(),
    )
    read = creative_provider.clip_parts_wait_read(tenant, made.clip_id)
    assert read is not None and read.waiting
    listed = [new] if taken_out else [old, new]
    assert [p.part_id for p in read.parts] == [str(part) for part in listed]
