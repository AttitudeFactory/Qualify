"""What a piece drawn with the brand's style prints (m-25017300 §7), read by its recipe."""

from __future__ import annotations

from qualify_api.business_info.stale import styled_blocks

from .test_style_layer import _style


def test_the_fact_slots_of_the_recipe_are_read() -> None:
    spec = {
        "layout_id": "hours",
        "content": {"hours": {"range": "Lun a dom 4 a 11", "ticker": "x"}},
    }
    assert styled_blocks(_style(), spec) == [{"kind": "hours", "value": "Lun a dom 4 a 11"}]
    assert styled_blocks(_style(), {"layout_id": "hours", "content": {}}) == []
