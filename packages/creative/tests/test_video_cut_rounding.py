"""m-25129406: `plan_window(rounding="down")` — the tail of the owner's own video is whole
seconds rounded DOWN, never more than the file has. A 4.71 s phone video rounded up asked
for 5 s and the part failed (`source_too_short`). Pure: no file is read."""

from __future__ import annotations

import pytest

from qualify_creative.video.cut import WindowUnavailable, plan_window


def _tail(seconds: float, rounding: str = "down") -> tuple[float, float]:
    """The last whole seconds (2-10) of a source of `seconds`, as the producer asks them."""
    return plan_window(
        max(0.0, seconds - 10.0),
        seconds,
        seconds,
        toward="previous",
        min_seconds=2,
        max_seconds=10,
        rounding=rounding,  # type: ignore[arg-type]
    )


def test_a_fractional_phone_video_gives_its_whole_seconds_rounded_down() -> None:
    start, end = _tail(4.71)
    assert end == pytest.approx(4.71) and end - start == pytest.approx(4.0)


def test_rounded_up_the_same_video_asked_for_more_than_it_has() -> None:
    """The bug: 4.71 s rounded up is 5 s, which the source does not have."""
    with pytest.raises(WindowUnavailable) as refused:
        _tail(4.71, rounding="up")
    assert refused.value.reason == "source_too_short"


@pytest.mark.parametrize(("seconds", "window"), [(2.0, 2), (5.0, 5), (10.0, 10), (12.3, 10)])
def test_whole_and_long_sources(seconds: float, window: int) -> None:
    start, end = _tail(seconds)
    assert end == pytest.approx(seconds) and end - start == pytest.approx(window)


def test_a_float_error_never_loses_a_second() -> None:
    # 4.9999 s read from a container is 5 s, not 4
    start, end = _tail(4.9999)
    assert end - start == pytest.approx(4.9999)
    assert plan_window(1.0, 5.9999, 6.0, toward="previous", min_seconds=2, rounding="down") == (
        pytest.approx(0.9999),
        pytest.approx(5.9999),
    )


def test_under_the_minimum_is_refused() -> None:
    with pytest.raises(WindowUnavailable) as refused:
        _tail(1.9)
    assert refused.value.reason == "source_too_short"


def test_rounding_up_stays_the_default_for_the_shots_of_a_reel() -> None:
    assert plan_window(0.0, 4.2, 20.0) == (0.0, 5.0)
