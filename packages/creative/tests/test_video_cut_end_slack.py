"""m-25188613: `plan_window`'s `end_slack_s` — an `end_s` a few ms past the source's video
track is held to its end instead of failing; further is `out_of_source`. The default
(1 ms) keeps a reel's shots as they were. Pure: no file is read."""

from __future__ import annotations

import pytest

from qualify_creative.video.cut import END_SLACK_S, WindowUnavailable, clamp_end, plan_window

SOURCE_S = 6.0
OWN_SLACK_S = 0.05


def _tail(end_s: float, slack: float = OWN_SLACK_S) -> tuple[float, float]:
    """The last whole seconds of `[2, end_s)` of a 6 s source, as the producer asks them."""
    return plan_window(
        2.0,
        end_s,
        SOURCE_S,
        toward="previous",
        min_seconds=2,
        max_seconds=10,
        rounding="down",
        end_slack_s=slack,
    )


@pytest.mark.parametrize("over_ms", [1, 25, 50])
def test_an_end_a_few_ms_past_the_source_is_held_to_its_end(over_ms: int) -> None:
    start, end = _tail(SOURCE_S + over_ms / 1000)
    assert end == SOURCE_S
    assert end - start == pytest.approx(4.0)
    assert clamp_end(SOURCE_S + over_ms / 1000, SOURCE_S, OWN_SLACK_S) == SOURCE_S


def test_an_end_51_ms_past_the_source_is_out_of_it() -> None:
    with pytest.raises(WindowUnavailable) as refused:
        _tail(SOURCE_S + 0.051)
    assert refused.value.reason == "out_of_source"


def test_by_default_only_a_float_error_is_held() -> None:
    """A reel's shot keeps its 1 ms: 2 ms past its source is still `out_of_source`."""
    assert END_SLACK_S == 1e-3
    assert plan_window(1.0, SOURCE_S + 0.0005, SOURCE_S)[1] == SOURCE_S
    with pytest.raises(WindowUnavailable) as refused:
        plan_window(1.0, SOURCE_S + 0.002, SOURCE_S)
    assert refused.value.reason == "out_of_source"


def test_an_end_inside_the_source_is_never_moved() -> None:
    assert clamp_end(5.2, SOURCE_S, OWN_SLACK_S) == 5.2
    assert _tail(5.2) == (pytest.approx(2.2), pytest.approx(5.2))


def test_a_start_at_the_held_end_is_no_interval() -> None:
    with pytest.raises(WindowUnavailable) as refused:
        plan_window(SOURCE_S, SOURCE_S + 0.03, SOURCE_S, end_slack_s=OWN_SLACK_S)
    assert refused.value.reason == "out_of_source"
