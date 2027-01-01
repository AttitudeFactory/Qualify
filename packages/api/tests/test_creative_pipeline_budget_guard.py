"""m-25419973: the price guard at the paid boundary (`PipelineExecutor.submit`) counts
Seedance's minimum tokens with video input."""

from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from qualify_creative.adapters import SeedanceVideoAdapter
from qualify_creative.enums import GenerationTask
from qualify_creative.pricing import JsonPricingTable
from qualify_creative.providers import GenerationRequest, RenderedPrompt

from qualify_api.creative import job_queue as q
from qualify_api.creative.worker.pipeline import PipelineExecutor


class _Fits(Exception):
    """The guard let the task through."""


def _submit(monkeypatch: pytest.MonkeyPatch, remaining_usd: Decimal) -> None:
    request = GenerationRequest(
        task=GenerationTask.SCENE_VIDEO,
        rendered_prompt=RenderedPrompt("", "", ""),
        params={
            "prompt": "x",
            "ratio": "9:16",
            "duration_seconds": 5,
            "resolution": "480p",
            "draft": True,
            "reference_videos": ["https://media.example/clip.mp4"],
            "reference_video_seconds": 3,
        },
    )
    budget = SimpleNamespace(remaining_usd=remaining_usd, hard_stop=True)
    service = SimpleNamespace(
        _repo=SimpleNamespace(budget_state=lambda **_: budget),
        _pricing=JsonPricingTable("v7"),
    )
    executor = PipelineExecutor(
        service,
        None,
        SeedanceVideoAdapter(model="dreamina-seedance-2-5-260628"),
        "seedance",
    )
    row = {"error": None, "brand_id": uuid4()}
    key = SimpleNamespace(api_key="k")
    monkeypatch.setattr(executor, "_request", lambda job: (row, request, key))

    def stop(job: object) -> None:
        raise _Fits

    monkeypatch.setattr(executor, "_validate_reservation", stop)
    executor.submit(SimpleNamespace(tenant_id=uuid4(), kind=q.KIND_PREVIEW))


def test_the_guard_refuses_what_only_covered_input_plus_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 8 s of tokens cost US$0.4919; the 9 s BytePlus bills cost US$0.5534
    with pytest.raises(ValueError, match="budget no longer covers"):
        _submit(monkeypatch, Decimal("0.52"))


def test_the_guard_lets_the_billed_figure_through(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(_Fits):
        _submit(monkeypatch, Decimal("0.56"))
