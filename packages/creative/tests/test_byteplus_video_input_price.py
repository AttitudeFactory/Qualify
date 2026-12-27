"""Seedance 2.5 priced with video input (pricing v7, m-24820142): the with-video rate,
the final priced by its draft, and the estimate counting the input video — measured on
live drafts 2026-10-23 (docs/modelos-generativos/seedance-2-5.md)."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

httpx = pytest.importorskip("httpx")

from qualify_creative.adapters import SeedanceVideoAdapter  # noqa: E402
from qualify_creative.adapters.byteplus_ark import (  # noqa: E402
    MAX_REFERENCE_VIDEO_SECONDS,
    estimate_video_tokens,
    video_cost_usd,
)
from qualify_creative.enums import GenerationTask  # noqa: E402
from qualify_creative.pricing import JsonPricingTable  # noqa: E402
from qualify_creative.providers import GenerationRequest, RenderedPrompt  # noqa: E402

MODEL = "dreamina-seedance-2-5-260628"
V7 = JsonPricingTable("v7")
CLIP = "https://media.example/clip.mp4"


def request(**params: object) -> GenerationRequest:
    return GenerationRequest(
        task=GenerationTask.SCENE_VIDEO, rendered_prompt=RenderedPrompt("", "", ""), params=params
    )


def test_v7_keeps_v6_and_adds_only_the_with_video_rates() -> None:
    for older in ("v5", "v6"):
        table = JsonPricingTable(older)
        assert table.unit_price(model_id=MODEL, unit="per_mtok_video_480p") == Decimal("10.70")
        with pytest.raises(KeyError):
            table.unit_price(model_id=MODEL, unit="per_mtok_video_480p_with_video")
    assert V7.unit_price(model_id=MODEL, unit="per_mtok_video_480p_with_video") == Decimal("6.40")
    assert V7.unit_price(model_id=MODEL, unit="per_mtok_video_720p_with_video") == Decimal("6.40")
    assert V7.unit_price(model_id=MODEL, unit="per_mtok_video_1080p_with_video") == Decimal("7.00")


def test_v7_is_v6_plus_only_the_three_with_video_units() -> None:
    data = Path(__file__).resolve().parents[1] / "src" / "qualify_creative" / "pricing_data"
    v6 = json.loads((data / "v6.json").read_text(encoding="utf-8"))
    v7 = json.loads((data / "v7.json").read_text(encoding="utf-8"))
    assert v7["version"] == "v7"
    added = {f"per_mtok_video_{res}_with_video" for res in ("480p", "720p", "1080p")}
    new_models = {
        "claude-haiku-5-5",
        "claude-haiku-4-5",
        "claude-sonnet-5-5",
        "claude-sonnet-5",
        "claude-opus-5-5",
        "claude-opus-4-8",
        "claude-opus-5",
        "scrapecreators",
    }
    assert v7["entries"].keys() == v6["entries"].keys() | new_models
    for model_id, units in v7["entries"].items():
        if model_id in new_models:
            continue
        extra = units.keys() - v6["entries"][model_id].keys()
        assert extra == (added if model_id == MODEL else set()), model_id
        for unit, price in v6["entries"][model_id].items():
            assert units[unit] == price, (model_id, unit)


@pytest.mark.parametrize(
    ("resolution", "video_input", "expected"),
    [
        # the live draft cgt-20261024063856-4djtl: 115,690 tokens at 480p
        ("480p", False, "1.237883"),
        ("480p", True, "0.740416"),
        ("1080p", False, "1.353573"),
        ("1080p", True, "0.809830"),
    ],
)
def test_cost_with_and_without_video_input(
    resolution: str, video_input: bool, expected: str
) -> None:
    cost = video_cost_usd(V7, MODEL, resolution, 115_690, video_input=video_input)
    assert cost == Decimal(expected)


def test_a_family_without_a_with_video_rate_is_priced_at_its_higher_rate() -> None:
    # 2.0 carries no with-video rate yet: never zero, never a crash — the higher one
    model = "dreamina-seedance-2-0-260128"
    assert video_cost_usd(V7, model, "720p", 1_000_000, video_input=True) == Decimal("7.000000")


def test_the_estimate_counts_the_input_video_like_the_live_drafts() -> None:
    out_only = estimate_video_tokens(MODEL, "480p", "9:16", 5)
    with_input = estimate_video_tokens(MODEL, "480p", "9:16", 5, 7.33)
    two_videos = estimate_video_tokens(MODEL, "480p", "9:16", 5, 22)
    assert 47_000 < out_only < 50_000  # the no-video draft billed 49,673
    assert 113_000 < with_input < 124_000  # billed 115,690 and 118,851
    assert 255_000 < two_videos < 265_000  # billed 259,802


@pytest.mark.parametrize(
    ("resolution", "seconds", "minimum"),
    [
        # «Minimum Token Usage», Seedance 2.5, 16:9 and 9:16 (read 2026-12-27)
        *(
            ("480p", s, t)
            for s, t in (
                (4, 67253), (5, 86468), (6, 96075), (7, 115290), (8, 134505),
                (9, 144113), (10, 163328), (15, 240188), (19, 307440),
            )
        ),
        *(
            ("720p", s, t)
            for s, t in ((4, 151200), (5, 194400), (10, 367200), (15, 540000), (19, 691200))
        ),
        *(
            ("1080p", s, t)
            for s, t in ((4, 340200), (5, 437400), (10, 826200), (15, 1215000), (19, 1555200))
        ),
    ],
)  # fmt: skip
@pytest.mark.parametrize("ratio", ["9:16", "16:9"])
def test_a_short_input_is_billed_the_tables_minimum(
    ratio: str, resolution: str, seconds: int, minimum: int
) -> None:
    # within 1 token: the table rounds halves up, `round` rounds them to even
    tokens = estimate_video_tokens(MODEL, resolution, ratio, seconds, 2)
    assert abs(tokens - minimum) <= 1


def test_the_minimum_applies_only_when_it_exceeds_input_plus_output() -> None:
    def tokens(seconds: int, input_seconds: float = 0) -> int:
        return estimate_video_tokens(MODEL, "480p", "9:16", seconds, input_seconds)

    per_second = 854 * 480 * 24 / 1024
    assert abs(tokens(5, 3) - 86_468) <= 1  # EXT-002: billed 86,467, not 8 s
    assert tokens(5, 5) == round(per_second * 10)
    assert tokens(10, 3) == round(per_second * 17)
    assert tokens(5) == round(per_second * 5)  # no input video, no minimum


@pytest.mark.parametrize("input_seconds", [5, 10])
def test_an_edit_with_automatic_duration_takes_no_minimum(input_seconds: int) -> None:
    adapter = SeedanceVideoAdapter(model=MODEL)
    params = {
        "prompt": "x",
        "resolution": "480p",
        "ratio": "adaptive",
        "duration_seconds": -1,
        "reference_videos": [CLIP],
        "reference_video_seconds": input_seconds,
    }

    def cost(task_type: str, billed_seconds: int) -> None:
        tokens = round(854 * 480 * 24 * billed_seconds / 1024)
        estimate = adapter.estimate_cost_usd(
            request(**params, omni_reference_task_type=task_type), V7
        )
        assert estimate == video_cost_usd(V7, MODEL, "480p", tokens, video_input=True)

    cost("edit", 30 + input_seconds)  # the longest output, as before m-25419973
    cost("reference", 50)  # every other -1 keeps the minimum


def test_a_task_with_a_reference_video_estimates_its_seconds_at_the_with_video_rate() -> None:
    adapter = SeedanceVideoAdapter(model=MODEL)
    params = {
        "prompt": "x",
        "draft": True,
        "ratio": "9:16",
        "duration_seconds": 5,
        "reference_images": ["data:image/jpeg;base64,AAAA"],
        "reference_videos": [CLIP],
        "reference_video_seconds": 7.33,
    }
    tokens = estimate_video_tokens(MODEL, "480p", "9:16", 5, 7.33)
    expected = video_cost_usd(V7, MODEL, "480p", tokens, video_input=True)
    assert adapter.estimate_cost_usd(request(**params), V7) == expected
    without = {k: v for k, v in params.items() if k not in ("reference_videos",)}
    assert adapter.estimate_cost_usd(request(**without), V7) == video_cost_usd(
        V7, MODEL, "480p", estimate_video_tokens(MODEL, "480p", "9:16", 5)
    )


def test_an_unmeasured_reference_video_is_priced_at_the_cap() -> None:
    adapter = SeedanceVideoAdapter(model=MODEL)
    params = {"prompt": "x", "ratio": "9:16", "duration_seconds": 5, "reference_videos": [CLIP]}
    tokens = estimate_video_tokens(MODEL, "720p", "9:16", 5, MAX_REFERENCE_VIDEO_SECONDS)
    assert adapter.estimate_cost_usd(request(**params), V7) == video_cost_usd(
        V7, MODEL, "720p", tokens, video_input=True
    )


def test_reference_video_seconds_must_be_a_number() -> None:
    adapter = SeedanceVideoAdapter(model=MODEL)
    with pytest.raises(ValueError, match="reference_video_seconds"):
        adapter.spec({"prompt": "x", "reference_videos": [CLIP], "reference_video_seconds": "7"})
    with pytest.raises(ValueError, match="video_input"):
        adapter.spec({"draft_task_id": "cgt-1", "video_input": "yes"})


def test_the_final_is_estimated_by_its_drafts_video_input() -> None:
    adapter = SeedanceVideoAdapter(model=MODEL)
    final = {"draft_task_id": "cgt-1", "ratio": "9:16", "duration_seconds": 5}
    plain = adapter.estimate_cost_usd(request(**final), V7)
    assert plain == video_cost_usd(
        V7, MODEL, "1080p", estimate_video_tokens(MODEL, "1080p", "9:16", 5)
    )
    with_video = {**final, "video_input": True, "reference_video_seconds": 7.33}
    tokens = estimate_video_tokens(MODEL, "1080p", "9:16", 5, 7.33)
    assert adapter.estimate_cost_usd(request(**with_video), V7) == video_cost_usd(
        V7, MODEL, "1080p", tokens, video_input=True
    )


class _Recorder:
    def __init__(self, done: dict[str, Any]) -> None:
        self.done = done
        self.posts: list[dict[str, Any]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            self.posts.append(json.loads(req.content))
            return httpx.Response(200, json={"id": self.done["id"]})
        return httpx.Response(200, json=self.done)


def _done(**extra: Any) -> dict[str, Any]:
    return {
        "id": "cgt-x",
        "status": "succeeded",
        "model": MODEL,
        "content": {"video_url": "https://ark/x.mp4"},
        "usage": {"completion_tokens": 115_690},
        "duration": 5,
        "ratio": "9:16",
        "resolution": "480p",
        **extra,
    }


def test_the_payload_says_video_input_and_neither_field_is_sent() -> None:
    rec = _Recorder(_done(draft=True))
    adapter = SeedanceVideoAdapter(
        model=MODEL, transport=httpx.MockTransport(rec), sleep=lambda _: None
    )
    result = adapter.generate(
        request(
            prompt="x",
            draft=True,
            reference_images=["data:image/jpeg;base64,AAAA"],
            reference_videos=[CLIP],
            reference_video_seconds=7.33,
        ),
        api_key="k",
    )
    assert result.payload["video_input"] is True
    assert result.payload["reference_video_seconds"] == 7.33
    assert "reference_video_seconds" not in rec.posts[0]

    rec = _Recorder(_done(id="cgt-f", resolution="1080p", draft_task_id="cgt-x"))
    adapter = SeedanceVideoAdapter(
        model=MODEL, transport=httpx.MockTransport(rec), sleep=lambda _: None
    )
    result = adapter.generate(request(draft_task_id="cgt-x", video_input=True), api_key="k")
    assert result.payload["video_input"] is True  # the draft's, for the final's rate
    assert "video_input" not in rec.posts[0]
