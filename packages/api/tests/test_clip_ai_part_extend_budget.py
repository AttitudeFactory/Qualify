"""m-25420006: the dollar cap's estimate of a «Sigue a la anterior» part counts the video it
is sent (the part before, not there yet when it is created), and BytePlus's minimum. The four
places that check the cap say the same for the same part.

Offline only: no BytePlus, Seedance or Claude is ever called and no file is read."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.enums import ContentFormat, ContentKind
from qualify_creative.schemas import (
    ContentBrief,
    MediaInputs,
    PartRef,
    SourceSegment,
    VideoPartPlan,
)

from qualify_api.creative import parts as parts_module
from qualify_api.creative.part_extend import EXTEND_CUT_SWITCH, EXTEND_SWITCH
from qualify_api.creative.parts import (
    PartBefore,
    PartsOverBudget,
    PartsService,
    extend_input_seconds,
)
from qualify_api.creative.service import BudgetState
from qualify_api.creative.video_pipeline.ai_parts import (
    CLIP_AI_PARTS_SWITCH,
    CLIP_EXTEND_OWN_VIDEO_SWITCH,
)

from .test_clip_ai_part_actions import _actions, _Snapshot
from .test_clip_ai_part_add import _add, _follower, _split_made
from .test_clip_ai_parts import (
    OWN_VIDEO,
    World,
    _block,
    _clip,
    _create,
    _entry,
    _made,
    _nothing_written,
    _world,
    queue_on,
)
from .test_clip_avatar import BOTH_ON
from .test_content_service import BRAND_ID, TENANT_ID, USER_ID, make_brief
from .test_creative_parts import ANALYSIS_ID, analysis, shot
from .test_creative_parts import world as parts_world

__all__ = ["queue_on", "BOTH_ON"]  # fixtures used by name

REFERENCE_5S = Decimal("3.443357")  # no input video: what a 5 s part costs today
EXTEND_5_AFTER_5 = Decimal("4.106720")


@pytest.fixture(autouse=True)
def _switches(queue_on: None, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: PT004
    monkeypatch.setattr(parts_module, "check_split_parts_for_tenant", lambda **_: None)
    monkeypatch.setenv(CLIP_AI_PARTS_SWITCH, "on")
    monkeypatch.setenv(EXTEND_SWITCH, "draft")
    monkeypatch.delenv(EXTEND_CUT_SWITCH, raising=False)
    monkeypatch.delenv(CLIP_EXTEND_OWN_VIDEO_SWITCH, raising=False)


def _part(index: int, seconds: int, mode: str = "reference", **over: Any) -> ContentBrief:
    part = PartRef(index=index, seconds=seconds, mode=mode, description="x", **over)
    return make_brief(
        variants=1,
        kind=ContentKind.CLIP,
        format=ContentFormat.REELS_9_16,
        media=MediaInputs(
            part=part,
            duration_seconds=part.generation_seconds,
            clip_reference_mode=mode if mode == "extend" else "motion",
            clip_audio=False,
        ),
    )


def _usd(briefs: list[ContentBrief], **kw: Any) -> Decimal:
    service = PartsService.__new__(PartsService)
    service._weights = parts_module.load_weights()
    return service.estimated_usd(briefs, **kw)


def _share(briefs: list[ContentBrief], **kw: Any) -> Decimal:
    """What the last of `briefs` adds to the estimate."""
    return (_usd(briefs, **kw) - _usd(briefs[:-1])).quantize(Decimal("0.000001"))


@pytest.mark.parametrize(
    ("before", "out", "usd"),
    [
        (5, 5, "4.106720"),
        (10, 10, "8.145440"),
        (4, 10, "6.933824"),  # BytePlus's minimum: 17 s billed, not 14
        (10, 5, "6.126080"),
    ],
)
def test_an_extend_part_counts_the_part_before_it(before: int, out: int, usd: str) -> None:
    assert _share([_part(1, before), _part(2, out, "extend")]) == Decimal(usd)


def test_the_part_before_given_apart_counts_the_same_and_unknown_is_ten_seconds() -> None:
    extend = _part(2, 5, "extend")
    previous = PartBefore(VideoPartPlan(seconds=5), made=True)
    assert _share([extend], before={2: previous}) == EXTEND_5_AFTER_5
    assert _share([extend]) == Decimal("6.126080")  # as after 10 s
    assert extend_input_seconds(extend, None) == 10


def test_after_the_owners_own_video_it_counts_its_whole_seconds() -> None:
    own = SourceSegment(key=OWN_VIDEO, start_s=1.0, end_s=5.71)  # 4.71 s: 4 are sent
    brief = _part(2, 5, "extend", extend_own=own)
    assert extend_input_seconds(brief, None) == 4


def test_the_visible_cut_counts_what_is_seen_of_a_part_still_to_be_made(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    short, extend = _part(1, 3), _part(2, 10, "extend")  # 3 s of a part that lasts 4
    previous = short.media.part
    assert previous is not None
    # switch off: the whole file (both give the minimum for 10 s out, so read the seconds)
    five = _part(2, 5, "extend")
    assert extend_input_seconds(five, PartBefore(previous)) == 4
    monkeypatch.setenv(EXTEND_CUT_SWITCH, "on")
    assert extend_input_seconds(five, PartBefore(previous)) == 4  # 3 s: the minimum, 9 - 5
    four = _part(2, 4, "extend")
    assert extend_input_seconds(four, PartBefore(previous)) == 3  # 3 s are sent, not 4
    # trimmed to the end of its file: nothing to cut, sent whole
    late = PartBefore(VideoPartPlan(seconds=3, trim_start_s=1, trim_end_s=4))
    assert extend_input_seconds(five, late) == 4
    # it lasts what is shown: nothing to cut
    assert extend_input_seconds(five, PartBefore(VideoPartPlan(seconds=8))) == 8
    # already made: what will be cut cannot be told without its file: whole
    assert extend_input_seconds(extend, PartBefore(previous, made=True)) == 7  # 4 s: 17 - 10
    one = PartBefore(VideoPartPlan(seconds=1))
    assert extend_input_seconds(five, one) == 4  # 2 s is the least sent: the minimum


def test_parts_that_are_not_extend_are_priced_as_before() -> None:
    plain = _part(1, 5)
    assert _share([plain]) == REFERENCE_5S
    edit = plain.model_copy(
        update={"media": plain.media.model_copy(update={"clip_video_keys": ("k.mp4",)})}
    )
    weights = parts_module.load_weights()
    assert _usd([edit]) == weights.generated_video_usd(5, reference_videos=1)


# -- the four places ------------------------------------------------------


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[ContentBrief], Decimal]]:
    """What each check of the dollar cap priced and said."""
    calls: list[tuple[list[ContentBrief], Decimal]] = []
    real = PartsService.estimated_usd

    def spy(self: PartsService, briefs: Any, **kw: Any) -> Decimal:
        usd = real(self, briefs, **kw)
        calls.append((list(briefs), usd))
        return usd

    monkeypatch.setattr(PartsService, "estimated_usd", spy)
    return calls


def _extend_usd(seen: list[tuple[list[ContentBrief], Decimal]]) -> Decimal:
    """The «extend» part's share of the last check."""
    briefs, usd = seen[-1]
    plain = [b for b in briefs if b.media.part is not None and b.media.part.mode != "extend"]
    assert len(plain) + 1 == len(briefs)
    real = PartsService.__new__(PartsService)
    real._weights = parts_module.load_weights()
    others = sum(
        (
            real._weights.generated_video_usd(b.media.duration_seconds, audio=b.media.clip_audio)
            for b in plain
        ),
        Decimal(0),
    )
    return (usd - others).quantize(Decimal("0.000001"))


def _refused(world: World, ask: Callable[[], object]) -> None:
    """`ask` with a cap that pays a 5 s part without input video, never an «extend» one:
    refused with the usual text and nothing written."""
    world.repo.budget = BudgetState(remaining_usd=Decimal("3.8"), hard_stop=True)
    snap = _Snapshot(world)
    with pytest.raises(PartsOverBudget) as refused:
        ask()
    assert refused.value.text == parts_module.PARTS_OVER_BUDGET_TEXT
    assert snap.same(world)


def _take_clip() -> Any:
    take = {"analysis_id": uuid4()}
    return _clip(
        (_block(0), _block(1)),
        (
            _entry(5, shot_indexes=(0, 1), **take),
            _entry(5, mode="extend", original_mode="extend", shot_indexes=(1,), **take),
        ),
    )


def test_create_counts_it_and_refuses_before_anything(seen: list) -> None:
    world = _world()
    world.repo.budget = BudgetState(remaining_usd=Decimal("7"), hard_stop=True)
    with pytest.raises(PartsOverBudget) as refused:
        _create(world, _take_clip())  # 3.44 + 4.11: over 7; without the input, 6.89
    assert refused.value.estimated_usd.quantize(Decimal("0.000001")) == Decimal("7.550077")
    _nothing_written(world)
    assert _extend_usd(seen) == EXTEND_5_AFTER_5


def test_a_try_says_the_same_and_refuses_before_anything(seen: list) -> None:
    world = _world()
    world.repo.budget = BudgetState(remaining_usd=Decimal("7"), hard_stop=True)
    with pytest.raises(PartsOverBudget):
        world.service.try_ai_part(
            tenant_id=TENANT_ID,
            brand_id=BRAND_ID,
            user_id=USER_ID,
            brief=_take_clip(),
            entry_at=1,
            try_key=uuid4(),
        )
    _nothing_written(world)
    assert _extend_usd(seen) == EXTEND_5_AFTER_5


def test_a_try_chained_to_a_live_try_counts_it(seen: list) -> None:
    world = _world()
    brief = _take_clip()
    ask = {"tenant_id": TENANT_ID, "brand_id": BRAND_ID, "user_id": USER_ID, "brief": brief}
    world.service.try_ai_part(**ask, entry_at=0, try_key=uuid4())
    _refused(world, lambda: world.service.try_ai_part(**ask, entry_at=1, try_key=uuid4()))
    assert len(seen[-1][0]) == 1 and seen[-1][1].quantize(Decimal("0.000001")) == EXTEND_5_AFTER_5


def test_add_says_the_same_and_refuses_before_anything(seen: list) -> None:
    world = _world()
    made, analysis = _split_made(world)
    _refused(world, lambda: _add(world, made.clip_id, _follower(analysis), position=2))
    assert _extend_usd(seen) == EXTEND_5_AFTER_5


def test_redo_says_the_same_and_refuses_before_anything(seen: list) -> None:
    world = _world()
    made = _create(world, _take_clip())
    first, second = made.part_ids
    _made(world, first, 5.0)
    _made(world, second, 5.0)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    _refused(
        world,
        lambda: _actions(world).redo_part(
            tenant_id=TENANT_ID, user_id=USER_ID, clip_id=made.clip_id, part_id=second
        ),
    )
    assert _extend_usd(seen) == EXTEND_5_AFTER_5


def test_the_parts_of_a_video_count_the_part_before_made_or_not(seen: list) -> None:
    reel = analysis(shot(0, 0.0, 14.0))  # a cut too long for one generation: split in two
    cut = {"analysis_id": ANALYSIS_ID, "shot_indexes": (0,)}
    plan = (
        VideoPartPlan(seconds=5, description="a", **cut),
        VideoPartPlan(seconds=5, mode="extend", original_mode="extend", description="b", **cut),
    )
    for first_made in (False, True):
        parts, _, repo, ledger, dispatcher, _, parent = parts_world(plan=plan)
        ask = {"tenant_id": TENANT_ID, "parent_id": parent, "user_id": USER_ID}
        ask["analysis"] = reel
        if first_made:
            (made,) = parts.create_parts(**ask, part_indexes=(1,))
            repo.drafts[made] = replace(repo.drafts[made], status="generated")
        drafts: dict[UUID, Any] = dict(repo.drafts)
        rows, calls = dict(ledger.rows), list(dispatcher.calls)
        repo.budget = BudgetState(remaining_usd=Decimal("3.8"), hard_stop=True)
        with pytest.raises(PartsOverBudget):
            parts.create_parts(**ask, part_indexes=(2,) if first_made else (1, 2))
        assert repo.drafts == drafts and ledger.rows == rows and dispatcher.calls == calls
        briefs, usd = seen[-1]
        alone = usd if first_made else usd - _usd(briefs[:1])
        # sound adds nothing in this price table: the same as the parts without it
        assert alone.quantize(Decimal("0.000001")) == EXTEND_5_AFTER_5


def test_create_prices_a_new_extend_after_the_try_it_adopts(seen: list) -> None:
    world = _world()
    brief = _take_clip()
    tried = world.service.try_ai_part(
        tenant_id=TENANT_ID,
        brand_id=BRAND_ID,
        user_id=USER_ID,
        brief=brief,
        entry_at=0,
        try_key=uuid4(),
    )
    # already made: the part before is priced whole, and only the new one is priced
    world.repo.drafts[tried.draft_id] = replace(
        world.repo.drafts[tried.draft_id], status="generated"
    )
    _refused(world, lambda: _create(world, brief))
    briefs, usd = seen[-1]
    assert [b.media.part.mode for b in briefs] == ["extend"]
    assert usd.quantize(Decimal("0.000001")) == EXTEND_5_AFTER_5


def test_redo_counts_the_kept_part_before_a_removed_one(seen: list) -> None:
    world = _world()
    analysis = uuid4()
    take = {"analysis_id": analysis}
    made = _create(
        world,
        _clip(
            (_block(0, 4), _block(1), _block(2)),
            (
                _entry(4, shot_indexes=(0,), **take),
                _entry(5, shot_indexes=(1, 2), **take),
                _entry(5, mode="extend", original_mode="extend", shot_indexes=(2,), **take),
            ),
        ),
    )
    first, middle, last = made.part_ids
    for part_id, seconds in ((first, 4.0), (middle, 5.0), (last, 5.0)):
        _made(world, part_id, seconds)
    world.content.run_generation(tenant_id=TENANT_ID, draft_id=made.clip_id)
    # the middle one is out of the parts (places 1 and 3 are kept), the last one still extends
    world.repo.mark_part_removed(tenant_id=TENANT_ID, draft_id=middle, user_id=USER_ID)
    world.repo.budget = BudgetState(remaining_usd=Decimal("0.01"), hard_stop=True)
    with pytest.raises(PartsOverBudget):
        _actions(world).redo_part(
            tenant_id=TENANT_ID, user_id=USER_ID, clip_id=made.clip_id, part_id=last
        )
    briefs, usd = seen[-1]
    assert [b.media.part.index for b in briefs] == [3]
    # after the 4 s part, not the unknown 10 s: 5 + 4 billed seconds
    expected = _usd([_part(1, 4), _part(2, 5, "extend")]) - _usd([_part(1, 4)])
    assert usd.quantize(Decimal("0.000001")) == expected.quantize(Decimal("0.000001"))


def test_without_a_hard_stop_a_chained_try_reads_nothing_new(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reads(*, checked: bool) -> int:
        """The drafts read by a try chained to a live one, the cap's check on or stubbed out."""
        world = _world()
        brief = _take_clip()
        ask = {"tenant_id": TENANT_ID, "brand_id": BRAND_ID, "user_id": USER_ID, "brief": brief}
        world.service.try_ai_part(**ask, entry_at=0, try_key=uuid4())
        world.repo.budget = BudgetState(remaining_usd=Decimal("0.01"), hard_stop=False)
        calls: list[UUID] = []
        real = world.repo.get_draft

        def spy(*, tenant_id: UUID, draft_id: UUID) -> Any:
            calls.append(draft_id)
            return real(tenant_id=tenant_id, draft_id=draft_id)

        monkeypatch.setattr(world.repo, "get_draft", spy)
        if not checked:
            monkeypatch.setattr(world.service, "_refuse_try_over_budget", lambda *a: None)
        world.service.try_ai_part(**ask, entry_at=1, try_key=uuid4())
        return len(calls)

    assert reads(checked=True) == reads(checked=False)
