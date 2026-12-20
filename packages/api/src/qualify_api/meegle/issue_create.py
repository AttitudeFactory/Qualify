"""The Lark ticket bot's door to Meegle (m-25369456): one use-case, create an Issue.
Kept inside `meegle/` so the raw client stays private to the package."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from qualify_api.meegle.client import MeegleClient
from qualify_api.meegle.settings import MeegleSettings

IssueCreator = Callable[[str, list[dict[str, Any]]], int]


def production_issue_creator(*, work_item_type: str, template_id: int) -> IssueCreator:
    """`(name, field_value_pairs) -> work item id`. Raises `MeegleNotConfigured` while the
    engine is off."""
    client = MeegleClient(MeegleSettings.from_env())

    def create(name: str, field_value_pairs: list[dict[str, Any]]) -> int:
        return client.create_workitem(
            work_item_type=work_item_type,
            template_id=template_id,
            name=name,
            field_value_pairs=field_value_pairs,
        )

    return create
