"""What an owner's draft must be to fit in a jsonb column: the order form's
(`order_form.py`) and a menu's (`menus/repository.py`)."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any


def _deeper_than(value: Any, levels: int) -> bool:
    if not isinstance(value, (dict, list, tuple)):
        return False
    children = value.values() if isinstance(value, dict) else value
    return levels == 0 or any(_deeper_than(child, levels - 1) for child in children)


def _as_jsonb_reads(number: str) -> int | float:
    """A decimal as jsonb gives it back: `1e+22` loses its exponent and returns as a whole
    number, and zero has no sign."""
    return int(Decimal(number)) if "e+" in number else float(number) or 0.0


def same_json(one: Any, other: Any) -> bool:
    """Equal as JSON: key order does not count, and `1`, `1.0` and `true` are three different
    values (for Python they are equal)."""
    return json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)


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
    return json.loads(encoded, parse_float=_as_jsonb_reads)


__all__ = ["same_json", "storable_object"]
