"""What an owner's draft must be to fit in a jsonb column: the order form's
(`order_form.py`) and a menu's (`menus/repository.py`)."""

from __future__ import annotations

import json
from typing import Any


def _deeper_than(value: Any, levels: int) -> bool:
    if not isinstance(value, (dict, list, tuple)):
        return False
    children = value.values() if isinstance(value, dict) else value
    return levels == 0 or any(_deeper_than(child, levels - 1) for child in children)


def storable_object(value: Any, *, max_bytes: int, max_depth: int) -> dict[str, Any]:
    """`value` as it will be read back (a copy), or `ValueError`. The error never carries the
    content, not even as its cause: what the owner wrote must not reach a log."""
    # Encoding refuses lone surrogates; Postgres refuses NUL inside jsonb.
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        raise ValueError("the draft is not storable JSON") from None
    if (
        not isinstance(value, dict)
        or len(encoded) > max_bytes
        or b"\\u0000" in encoded
        or _deeper_than(value, max_depth)
    ):
        raise ValueError("the draft must be a JSON object of a reasonable size")
    return json.loads(encoded)


__all__ = ["storable_object"]
