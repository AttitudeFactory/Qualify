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

    PYTHONPATH=packages/api/src:packages/shared/src:packages/creative/src \
      /Users/herwin/dev/Qualify/.venv/bin/python packages/api/evals/sistema_visual/recorte002.py \
      seedream --env <.env> --out <dir> [--models pro lite] -- <photo>...
    ... recorte002.py outline --env <.env> --out <dir> [--phrasing group|objects] -- <photo>...

Local only: outputs and client photos stay in ``--out``; nothing goes to R2.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image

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


class CapExceeded(RuntimeError):
    pass


@dataclass
class Meter:
    path: Path

    def _load(self) -> dict[str, Any]:
        if self.path.exists():
            return json.loads(self.path.read_text())
        return {"cap_usd": str(CAP_USD), "spent_usd": "0", "calls": []}

    def spent(self) -> Decimal:
        return Decimal(self._load()["spent_usd"])

    def reserve(self, worst: Decimal, what: str) -> None:
        if self.spent() + worst > CAP_USD:
            raise CapExceeded(
                f"refused {what}: spent {self.spent()} + worst {worst} > cap {CAP_USD}"
            )

    def book(self, cost: Decimal, entry: dict[str, Any]) -> None:
        d = self._load()
        d["spent_usd"] = str(Decimal(d["spent_usd"]) + cost)
        d["calls"].append(
            {**entry, "cost_usd": str(cost), "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d, indent=1))


def load_env(path: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def run_seedream(a: argparse.Namespace, env: dict[str, str], meter: Meter) -> None:
    from qualify_creative.adapters.byteplus_ark import BASE_URL, SeedreamImageAdapter
    from qualify_creative.enums import GenerationTask
    from qualify_creative.pricing import JsonPricingTable, seedream_image_cost
    from qualify_creative.providers import GenerationRequest, RenderedPrompt
    from qualify_creative.seasonal.ai import first_frame_data_url
    from qualify_creative.seasonal.kawaii import CharacterError, cut_out

    from qualify_api.evals.byteplus_eval_guard import resolve_eval_key

    key = resolve_eval_key(env)
    print(f"[seedream] key: {key.describe()}")
    table = JsonPricingTable(PRICING_VERSION)
    out = Path(a.out)
    for m in a.models:
        model_id, size = SEEDREAM_MODELS[m]
        adapter = SeedreamImageAdapter(
            model=model_id,
            base_url=env.get("QUALIFY_BYTEPLUS_ARK_BASE_URL") or BASE_URL,
            request_timeout_seconds=180,
        )
        worst = seedream_image_cost(table, model_id=model_id, size=size, references=1, pieces=1)
        for p in a.photos:
            stem = Path(p).stem
            odir = out / "seedream" / m
            odir.mkdir(parents=True, exist_ok=True)
            if (odir / f"{stem}.raw.png").exists():
                print(f"skip {m} {stem}: already paid")
                continue
            meter.reserve(worst, f"{model_id} {stem}")
            photo = Image.open(p).convert("RGB")
            params = {
                "prompt": SEEDREAM_PROMPT,
                "model": model_id,
                "size": size,
                "images": [first_frame_data_url(photo)],
            }
            req = GenerationRequest(
                task=GenerationTask.PRODUCT_IMAGE,
                rendered_prompt=RenderedPrompt(
                    stable_prefix="", volatile_suffix=SEEDREAM_PROMPT, prefix_fingerprint=""
                ),
                params=params,
            )
            t0 = time.perf_counter()
            try:
                result = adapter.generate(req, api_key=key.value)
            except Exception as exc:  # noqa: BLE001 — book the worst case: it may have been billed
                meter.book(
                    worst,
                    {
                        "route": "seedream",
                        "model": model_id,
                        "photo": stem,
                        "error": type(exc).__name__,
                        "billed": "unknown, booked worst case",
                    },
                )
                print(f"FAIL {m} {stem}: {type(exc).__name__}: {str(exc)[:300]}")
                continue
            secs = time.perf_counter() - t0
            pieces = int(getattr(result.usage, "pieces", 0) or 0)
            images = (result.payload or {}).get("images") or []
            cost = seedream_image_cost(
                table,
                model_id=model_id,
                size=size,
                references=1,
                pieces=pieces or (1 if images else 0),
            )
            meter.book(
                cost,
                {
                    "route": "seedream",
                    "model": model_id,
                    "size": size,
                    "photo": stem,
                    "pieces": pieces,
                    "seconds": round(secs, 1),
                    "prompt_version": SEEDREAM_PROMPT_VERSION,
                },
            )
            if not images:
                print(f"FAIL {m} {stem}: no image")
                continue
            raw = images[0]
            Image.open(io.BytesIO(raw)).convert("RGB").save(odir / f"{stem}.raw.png")
            row: dict[str, Any] = {"seconds": round(secs, 1), "cost_usd": str(cost)}
            try:
                c = cut_out(raw)
                Image.open(io.BytesIO(c.data)).save(odir / f"{stem}.png")
                row.update(coverage=c.coverage, background=c.background, size=[c.width, c.height])
            except CharacterError as exc:
                row["cut_error"] = exc.code
            (odir / f"{stem}.json").write_text(json.dumps(row, indent=1))
            print(f"ok {m} {stem}: {row}")
    print(f"spent so far: US${meter.spent()}")


def _jpeg_b64(p: str) -> tuple[str, tuple[int, int]]:
    im = Image.open(p).convert("RGB")
    size = im.size
    im.thumbnail((CLAUDE_MAX_SIDE, CLAUDE_MAX_SIDE), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=88)
    return base64.standard_b64encode(buf.getvalue()).decode("ascii"), size


def validate_outline(data: dict[str, Any]) -> list[list[tuple[float, float]]]:
    polys = []
    for poly in data.get("polygons") or []:
        pts = [
            (min(max(float(q["x"]), 0.0), 1.0), min(max(float(q["y"]), 0.0), 1.0))
            for q in poly.get("points") or []
        ]
        if len(pts) < 3:
            continue
        area = 0.5 * abs(
            sum(
                x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1], strict=True)
            )
        )
        if area < 0.002:
            continue
        polys.append(pts)
    if not polys:
        raise ValueError("no usable polygon")
    return polys


def run_outline(a: argparse.Namespace, env: dict[str, str], meter: Meter) -> None:
    import anthropic
    from qualify_creative.pricing import JsonPricingTable

    table = JsonPricingTable(PRICING_VERSION)
    pin = table.unit_price(model_id=CLAUDE_MODEL, unit="per_mtok_in")
    pout = table.unit_price(model_id=CLAUDE_MODEL, unit="per_mtok_out")
    client = anthropic.Anthropic(api_key=env["QUALIFY_ANTHROPIC_API_KEY"])
    out = Path(a.out) / "outline" / a.phrasing
    out.mkdir(parents=True, exist_ok=True)
    for p in a.photos:
        stem = Path(p).stem
        if (out / f"{stem}.json").exists():
            print(f"skip {stem}: already paid")
            continue
        b64, size = _jpeg_b64(p)
        messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": "image/jpeg", "data": b64},
                    },
                    {"type": "text", "text": OUTLINE_PHRASING[a.phrasing] + OUTLINE_RULES},
                ],
            }
        ]
        n_in = client.messages.count_tokens(model=CLAUDE_MODEL, messages=messages).input_tokens
        worst = (Decimal(n_in) * pin + Decimal(CLAUDE_MAX_TOKENS) * pout) / Decimal(1_000_000)
        meter.reserve(worst, f"{CLAUDE_MODEL} {stem}")
        t0 = time.perf_counter()
        try:
            resp = client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=CLAUDE_MAX_TOKENS,
                output_config={
                    "effort": CLAUDE_EFFORT,
                    "format": {"type": "json_schema", "schema": OUTLINE_SCHEMA},
                },
                messages=messages,
            )
        except anthropic.APIStatusError as exc:
            meter.book(
                Decimal(0), {"route": "outline", "photo": stem, "error": f"{exc.status_code}"}
            )
            print(f"FAIL {stem}: {exc.status_code} {str(exc)[:300]}")
            continue
        secs = time.perf_counter() - t0
        u = resp.usage
        cost = (Decimal(u.input_tokens) * pin + Decimal(u.output_tokens) * pout) / Decimal(
            1_000_000
        )
        meter.book(
            cost,
            {
                "route": "outline",
                "model": CLAUDE_MODEL,
                "effort": CLAUDE_EFFORT,
                "phrasing": a.phrasing,
                "photo": stem,
                "in": u.input_tokens,
                "out": u.output_tokens,
                "seconds": round(secs, 1),
                "prompt_version": OUTLINE_PROMPT_VERSION,
                "stop": resp.stop_reason,
            },
        )
        if resp.stop_reason != "end_turn":
            print(f"FAIL {stem}: stop {resp.stop_reason}")
            continue
        text = next(b.text for b in resp.content if b.type == "text")
        (out / f"{stem}.raw.json").write_text(text)
        data = json.loads(text)
        try:
            polys = validate_outline(data)
        except ValueError as exc:
            print(f"FAIL {stem}: {exc}")
            continue
        row = {
            "photo_size": list(size),
            "product": data.get("product"),
            "polygons": [[list(q) for q in poly] for poly in polys],
            "points": sum(len(poly) for poly in polys),
            "seconds": round(secs, 1),
            "cost_usd": str(cost),
            "model": CLAUDE_MODEL,
            "effort": CLAUDE_EFFORT,
            "prompt_version": OUTLINE_PROMPT_VERSION,
            "phrasing": a.phrasing,
        }
        (out / f"{stem}.json").write_text(json.dumps(row, indent=1))
        print(
            f"ok {stem}: {len(polys)} polygon(s), {row['points']} points, {secs:.1f} s, US${cost:.4f}"
        )
    print(f"spent so far: US${meter.spent()}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("route", choices=["seedream", "outline"])
    ap.add_argument("--env", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--models", nargs="+", default=["pro", "lite"], choices=list(SEEDREAM_MODELS))
    ap.add_argument("--phrasing", default="group", choices=list(OUTLINE_PHRASING))
    ap.add_argument("photos", nargs="+")
    a = ap.parse_args()
    env = load_env(a.env)
    meter = Meter(Path(a.out) / "spend.json")
    try:
        (run_seedream if a.route == "seedream" else run_outline)(a, env, meter)
    except CapExceeded as exc:
        print(f"STOP: {exc}")


if __name__ == "__main__":
    main()
