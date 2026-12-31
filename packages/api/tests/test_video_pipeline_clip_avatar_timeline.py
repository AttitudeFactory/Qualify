"""m-25460092: «Crear» counts the avatar blocks still to make when it checks a Clip's
texts, effects and joins, as it does for its reference tracks (m-25435740).

Offline: the real effects library and the in-memory worlds of `test_clip_ai_parts`; no
file is read, no database, no vendor, nothing paid."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from qualify_creative.schemas import (
    ClipAvatarSlot,
    ContentBrief,
    EffectUse,
    SourceSegment,
    VideoTextLayer,
)

from qualify_api.creative import clip_ai_parts, clip_avatar
from qualify_api.creative.video_pipeline import validate_brief_recipe
from qualify_api.creative.video_pipeline.recipe import (
    CLIP_BLOCK_TRANSITIONS_SWITCH,
    clip_seconds,
    recipe_of,
    validate_recipe,
)

from .test_clip_ai_parts import (
    _block,
    _clip,
    _entry,
    _own,
    _switches,
    _world,
    assemble_at_the_sources_size,
    assembly_files,
    no_normalize_jobs,
    queue_on,
)
from .test_clip_avatar import BOTH_ON
from .test_clip_avatar_first_create import _presenter
from .test_content_service import TENANT_ID

__all__ = [  # fixtures used by name, or autouse
    "_switches",
    "assemble_at_the_sources_size",
    "assembly_files",
    "no_normalize_jobs",
    "queue_on",
]

LAYERS = ("humo_capa", "brasas_capa", "vapor_capa")
FADE = EffectUse(effect_id="fundido", version=2, params={"duration_s": 0.5})


@pytest.fixture(autouse=True)
def _avatar_and_join_switches(monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: PT004
    for switch in (*BOTH_ON, CLIP_BLOCK_TRANSITIONS_SWITCH):
        monkeypatch.setenv(switch, "on")


def _faded(segment: SourceSegment) -> SourceSegment:
    return segment.model_copy(update={"transition_in": FADE})


def _text(start: float, end: float) -> VideoTextLayer:
    return VideoTextLayer(text="al final", start_s=start, end_s=end)


def _layer(start: float, end: float, effect_id: str = "humo_capa") -> EffectUse:
    return EffectUse(effect_id=effect_id, version=1, start_s=start, end_s=end)


def _avatar(at: int, seconds: int = 5) -> tuple[ClipAvatarSlot, ...]:
    return (ClipAvatarSlot(slot=2, at=at, seconds_estimate=seconds),)


def _asked(
    at: int = 0,
    segments: tuple[SourceSegment, ...] | None = None,
    **media: Any,
) -> ContentBrief:
    """Own video 10 s + an AI part of 5 s, with an avatar of 5 s still to make at `at`."""
    return _clip(
        segments or (_own(10.0), _block(0, 5)),
        (_entry(5),),
        clip_avatar_plan=_avatar(at),
        **media,
    )


def _codes(brief: ContentBrief) -> list[tuple[str, str]]:
    return [(p.code, p.field) for p in validate_brief_recipe(brief, tenant_id=TENANT_ID)]


@pytest.mark.parametrize(
    "media",
    [
        {"text_layers": (_text(16, 19),)},
        *({"effects": (_layer(16, 19, layer),)} for layer in LAYERS),
        {"segments": (_faded(_own(10.0)), _block(0, 5))},
    ],
)
def test_what_falls_on_the_clip_with_its_avatar_is_accepted(media: dict[str, Any]) -> None:
    assert _codes(_asked(**media)) == []


def test_a_text_past_the_end_is_still_refused() -> None:
    assert _codes(_asked(text_layers=(_text(16, 21),))) == [("span_outside_part", "text_layers[0]")]


@pytest.mark.parametrize("at", [0, 1, 2])
@pytest.mark.parametrize("faded", [False, True])
def test_the_end_counts_the_avatar_wherever_it_goes(at: int, faded: bool) -> None:
    video, part = _own(10.0), _block(0, 5)
    # a join on every block that has one before it, the avatar's placeholder included
    if faded:
        video, part = (_faded(video) if at == 0 else video), _faded(part)
    end = 20.0 - (0.5 * (2 if at == 0 else 1) if faded else 0.0)

    def asked(until: float) -> ContentBrief:
        return _asked(
            at,
            (video, part),
            text_layers=(_text(end - 3, until),),
            effects=(_layer(end - 3, until),),
        )

    assert _codes(asked(end)) == []
    assert sorted(_codes(asked(end + 0.5))) == [
        ("span_outside_part", "effects[0]"),
        ("span_outside_part", "text_layers[0]"),
    ]


def test_a_block_too_short_for_its_join_is_named_by_its_place_with_the_avatar() -> None:
    brief = _asked(segments=(_faded(_own(0.4)), _block(0, 5)))
    assert _codes(brief) == [("transitions_longer_than_block", "segments[1]")]


def test_the_length_limit_counts_the_avatar() -> None:
    brief = _clip((_own(26.0), _block(0, 5)), (_entry(5),), clip_avatar_plan=_avatar(0, 30))
    assert _codes(brief) == [("local_length_out_of_range", "segments")]


@pytest.mark.parametrize(
    ("segments", "media"),
    [
        ((_own(10.0), _block(0, 5)), {}),
        ((_own(10.0), _block(0, 5)), {"text_layers": (_text(13, 16),)}),
        ((_faded(_own(10.0)), _block(0, 5)), {}),
        ((_own(10.0), _faded(_block(0, 5))), {"effects": (_layer(13, 15),)}),
        ((_own(0.4), _faded(_block(0, 5))), {}),
    ],
)
def test_without_avatars_nothing_changes(
    segments: tuple[SourceSegment, ...], media: dict[str, Any]
) -> None:
    brief = _clip(segments, (_entry(5),), **media)
    plain = validate_recipe(
        recipe_of(brief),
        video_by_parts=False,
        tenant_id=TENANT_ID,
        ai_parts=brief.media.ai_parts,
        media=brief.media,
    )
    assert validate_brief_recipe(brief, tenant_id=TENANT_ID) == plain


def test_crear_takes_a_text_and_an_effect_on_the_end_and_no_effect_on_the_avatar() -> None:
    avatar = clip_avatar.script_seconds(_presenter().script)
    total = 15.0 + avatar

    def create(effect: EffectUse) -> Any:
        world = _world(env=BOTH_ON)
        return world.service.create_clip_with_ai_parts(
            tenant_id=TENANT_ID,
            brand_id=(brief := _clip((_own(10.0), _block(0, 5)), (_entry(5),))).brand_id,
            user_id=uuid4(),
            brief=brief.model_copy(
                update={
                    "media": brief.media.model_copy(
                        update={
                            "text_layers": (_text(total - 2, total),),
                            "effects": (effect,),
                        }
                    )
                }
            ),
            avatar_blocks=(clip_avatar.ClipAvatarPlacement(block=_presenter(), at=0),),
        )

    for layer in LAYERS:
        assert create(_layer(total - 2, total, layer)).clip_id
        with pytest.raises(clip_avatar.ClipAvatarRefused) as refused:
            create(_layer(0, 1, layer))
        assert refused.value.code == clip_avatar.AVATAR_EFFECT_CODE


def _resolved(brief: ContentBrief, seconds: float = 5.0) -> ContentBrief:
    """`resolve` with the AI part's video `seconds` long."""
    video = clip_ai_parts.AiPartVideo(
        asset_id=uuid4(),
        object_key=f"t/{TENANT_ID}/generated/{uuid4()}/video.mp4",
        seconds=seconds,
        params={"duration_seconds": seconds, "part": {"seconds": 5, "generation_seconds": 5}},
    )
    return clip_ai_parts.resolve(brief, {0: video}).brief


def _assembled(asked: ContentBrief, came_out: float | None) -> ContentBrief:
    """The Clip's assembly (`fit_plan`, then `resolve`); `came_out` None: the owner
    removed the avatar."""
    made = {}
    if came_out is not None:
        made[2] = clip_avatar.BlockVideo(
            asset_id=uuid4(),
            object_key=f"t/{TENANT_ID}/generated/{uuid4()}/avatar.mp4",
            seconds=came_out,
        )
    keep = asked.media.clip_avatar_plan if came_out is not None else ()
    fit = clip_avatar.fit_plan(asked, made, keep=keep)
    assert fit.brief is not None
    return _resolved(fit.brief)


@pytest.mark.parametrize(("came_out", "start", "end"), [(3.0, 13.5, 16.5), (7.0, 17.5, 20.5)])
def test_texts_and_effects_follow_an_avatar_that_came_out_shorter_or_longer(
    came_out: float, start: float, end: float
) -> None:
    asked = _asked(
        segments=(_faded(_own(10.0)), _block(0, 5)),
        text_layers=(_text(15.5, 18.5),),
        effects=(_layer(15.5, 18.5),),
    )
    assert _codes(asked) == []

    brief = _assembled(asked, came_out)

    (text,), (effect,) = brief.media.text_layers, brief.media.effects
    assert (text.start_s, text.end_s) == (start, end)
    assert (effect.start_s, effect.end_s) == (start, end)
    assert brief.media.segments[1].transition_in == FADE
    assert _codes(brief) == []


def test_a_removed_first_avatar_leaves_no_join_on_the_first_block() -> None:
    asked = _asked(segments=(_faded(_own(10.0)), _block(0, 5)), text_layers=(_text(2, 4),))
    assert _codes(asked) == []

    brief = _assembled(asked, None)

    assert [s.transition_in for s in brief.media.segments] == [None, None]
    assert _codes(brief) == []


def _ends(brief: ContentBrief) -> tuple[float, float, float]:
    """Where the text, the effect and the Clip itself end."""
    (text,), (effect,) = brief.media.text_layers, brief.media.effects
    (part,) = recipe_of(brief)
    return text.end_s, effect.end_s, clip_seconds(part)


@pytest.mark.parametrize("at", [0, 1, 2])
@pytest.mark.parametrize("came_out", [3.0, 7.0, None])
def test_a_text_and_an_effect_to_the_end_fit_the_joined_clip(
    at: int, came_out: float | None
) -> None:
    asked = _asked(
        at,
        (_own(10.0), _faded(_block(0, 5))),
        text_layers=(_text(8, 19.5),),
        effects=(_layer(8, 19.5),),
    )
    assert _codes(asked) == []

    brief = _assembled(asked, came_out)

    assert _codes(brief) == []
    text_end, effect_end, clip_end = _ends(brief)
    assert text_end == effect_end <= clip_end
    if came_out is None or came_out < 5:
        assert text_end == clip_end


def test_what_starts_past_the_joined_end_is_dropped() -> None:
    asked = _asked(
        2,
        (_own(10.0), _faded(_block(0, 5))),
        text_layers=(_text(14.6, 19.5),),
        effects=(_layer(14.6, 19.5),),
    )

    brief = _assembled(asked, None)

    assert brief.media.text_layers == () and brief.media.effects == ()
    assert _codes(brief) == []


def test_a_short_part_without_avatars_leaves_nothing_past_the_end() -> None:
    plain = _clip(
        (_own(10.0), _faded(_block(0, 5))),
        (_entry(5),),
        text_layers=(_text(8, 14.5),),
        effects=(_layer(8, 14.5),),
    )
    assert _codes(plain) == []

    brief = _resolved(plain, 4.0)

    assert _codes(brief) == []
    assert _ends(brief) == (13.5, 13.5, 13.5)


def test_a_clip_of_avatars_only_drops_the_join_of_a_removed_first_avatar() -> None:
    asked = _clip((_faded(_own(10.0)),), (), clip_avatar_plan=_avatar(0))
    assert _codes(asked) == []

    fit = clip_avatar.fit_plan(asked, {}, keep=())

    assert fit.brief is not None
    assert fit.brief.media.segments[0].transition_in is None
    assert _codes(fit.brief) == []
