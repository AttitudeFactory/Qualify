"""m-25129410: a video by parts made before the switches is still approved with both on."""

from __future__ import annotations

from typing import Any

import pytest

from qualify_api.creative.fsm import APPROVED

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
