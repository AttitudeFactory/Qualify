# ruff: noqa: E501
"""RECORTE-002 (spike m-25042530, story m-25042543): product cut-out with tools Qualify already pays for.

Founder, 2026-11-30: no self-hosted model. Two routes, hard cap US$2 for the whole test:

- **seedream**: Seedream 5.0 pro (1K) and lite (2K) redraw the client's REAL product from the
  photo, unchanged, alone on a flat key colour; then the stickers' own ``kawaii.cut_out``
  (chroma key in numpy) keys it out. Same adapter and data-URL path as the product stickers.
- **outline**: Claude Sonnet 5.5 (the model the menu reader uses for photos, effort ``low``)
  returns the product outline as polygons in normalised coordinates (structured output). The
  REAL pixels are kept; Remotion masks them (``brand_still``, ``product.outline``).

Spend meter: a ledger JSON in ``--out`` accumulates across runs. Before every paid call the
worst case is reserved from the versioned pricing table (Seedream: the image price; Claude:
counted input tokens + ``max_tokens`` at output price); a call that could pass the cap is
refused, not made. After the call the real cost (from usage) replaces the reservation.

HISTORY, CLOSED (m-25192168): the command line refuses both routes and their paid code was removed.
Its meter undercounted (US$0 on an API error or a timeout, and the Claude SDK retried on its own).
The prompts, models and schema stay as the record of what ran; the code that ran is in commit
``1ac522e8``. ``recorte003`` and ``recorte004`` import from here.

Local only: outputs and client photos stay in ``--out``; nothing goes to R2.
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

PAID_CLOSED = (
    "Corrida pagada cerrada: RECORTE-002 y RECORTE-003 son historia y su medidor cuenta de menos "
    "(US$0 en errores, cortes y reintentos). Usa recorte004.py, que anota cada envío antes de hacerlo."
)

CAP_USD = Decimal("2.00")
PRICING_VERSION = "v9"
SEEDREAM_MODELS = {
    "pro": ("dola-seedream-5-0-pro-260628", "1K"),
    "lite": ("seedream-5-0-lite-260128", "2K"),
}
SEEDREAM_PROMPT_VERSION = "recorte-foto-v1"
KEY_HEX = "#00FF00"
SEEDREAM_PROMPT = (
    "Product photo isolation. Reproduce the real product from the reference photo EXACTLY as it "
    "is: same objects, same number of items, same shapes and proportions, same colours, same "
    "labels with the same printed text and logos, same arrangement and the same viewpoint. Do not "
    "redesign, beautify, add or remove anything; do not add any text. Show only the product, whole "
    "and centred with a wide empty margin, on one flat solid pure green background "
    f"({KEY_HEX}), perfectly uniform, no gradient, no floor, no shadow and no reflection on the "
    "background, no other objects, no hands, no table."
)
CLAUDE_MODEL = "claude-sonnet-5-5"
CLAUDE_EFFORT = "low"
CLAUDE_MAX_TOKENS = 6000
OUTLINE_PROMPT_VERSION = "recorte-contorno-v1"
CLAUDE_MAX_SIDE = 1568
OUTLINE_PHRASING = {
    "group": (
        "Trace the outline of the product(s) for sale in this photo as ONE closed polygon around "
        "the whole group (all items together, following their outer silhouette, including caps, "
        "lids and toppings). Exclude the table, wall, hands, plates or trays that are not the product."
    ),
    "objects": (
        "Trace the outline of each separate product item for sale in this photo as its own closed "
        "polygon (one polygon per item: bottle, cup, cone, wrap...), following its silhouette "
        "including caps, lids and toppings. Exclude the table, wall, hands, plates or trays that are "
        "not the product."
    ),
}
OUTLINE_RULES = (
    " Coordinates are normalised: x from 0 (left edge) to 1 (right edge), y from 0 (top) to 1 "
    "(bottom). Make the outline TIGHT to the visible edge, with enough points to follow curves "
    "(roughly one point every 2% of the image along curved edges; 20 to 120 points per polygon). "
    "Points go in order around the shape, clockwise. If part of the product is cut by the photo "
    "border, run the polygon along that border."
)
OUTLINE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "product": {"type": "string"},
        "polygons": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "points": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"x": {"type": "number"}, "y": {"type": "number"}},
                            "required": ["x", "y"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["label", "points"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["product", "polygons"],
    "additionalProperties": False,
}


def load_env(path: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def main(argv: list[str] | None = None) -> int:
    """Both routes are paid and closed: see ``PAID_CLOSED``."""
    print(PAID_CLOSED, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
