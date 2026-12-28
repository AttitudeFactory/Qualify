"""m-25129410: a video by parts made before the switches is still approved with both on."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from qualify_api.creative.fsm import APPROVED

from . import test_creative_final_video_db as video_db
from . import test_creative_part_final_db as final_db
from .test_creative_part_final_db import _approve, _status, world  # noqa: F401

pytestmark = pytest.mark.db


def test_an_existing_video_by_parts_is_approved_with_the_switches_on_db(
    world: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_CLIP_EDITOR", "on")
    monkeypatch.setenv("QUALIFY_CLIP_AI_PARTS", "on")
    _, _, _, tenant, _, _, parent, ids = world
    _approve(world)
    assert _status(tenant, parent) == APPROVED
    assert [_status(tenant, child) for child in ids] == [APPROVED] * len(ids)


@pytest.mark.parametrize(
    "existing",
    [
        final_db.test_a_failed_part_final_gives_its_seconds_back_and_the_retry_charges_nothing_db,
        video_db.test_an_expired_part_blocks_approve_and_only_it_is_made_again_db,
    ],
    ids=["retry_final", "recreate_expired_parts"],
)
def test_an_existing_video_goes_on_with_the_switches_on_db(
    existing: Callable[[Any], None],
    world: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_CLIP_EDITOR", "on")
    monkeypatch.setenv("QUALIFY_CLIP_AI_PARTS", "on")
    existing(world)
